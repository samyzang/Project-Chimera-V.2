"""Module 2 against PostgreSQL: draft lifecycle and user-verified submission."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chimera.application.drafter import mark_submitted_by_user
from chimera.application.errors import FalseStatementError, SubmissionNotConfirmedError
from chimera.application.jobs import draft_application
from chimera.application.vault import load_vault
from chimera.core.enums import ApplicationStatus, EmploymentType, WorkloadStatus
from chimera.db.models import ApplicationLog, Opportunity, WorkloadProfile
from test_application import FIXTURES, CoverLetterDraft, FakeLLM, good_raw

pytestmark = pytest.mark.postgres


async def _seed(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    workload = WorkloadProfile(
        company="Globex",
        role="QA Engineer",
        employment_type=EmploymentType.W2,
        status=WorkloadStatus.APPLYING,
    )
    opp = Opportunity(
        source="greenhouse",
        external_id="123",
        url="https://boards.greenhouse.io/globex/jobs/123",
        title="Senior QA Engineer",
        organization="Globex",
        employment_type=EmploymentType.W2,
        original_text="Playwright and Python.",
        location="London, United Kingdom",
    )
    session.add_all([workload, opp])
    await session.commit()
    return workload.id, opp.id


async def _draft(
    maker: async_sessionmaker[AsyncSession], tmp_path: Path, **kw: Any
) -> dict[str, str]:
    async with maker() as s:
        workload_id, opp_id = await _seed(s)
    return await draft_application(
        workload_id,
        opp_id,
        llm=FakeLLM(kw.get("raw", good_raw())),
        vault=load_vault(FIXTURES / "vault.json"),
        sessionmaker=maker,
        output_dir=tmp_path,
    )


async def test_draft_then_user_verified_submission(
    db_sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    result = await _draft(db_sessionmaker, tmp_path)
    log_id = uuid.UUID(result["application_id"])
    assert result["status"] == "AWAITING_REVIEW"
    assert (tmp_path / str(log_id) / "resume.docx").exists()
    assert "Employment History" in (tmp_path / str(log_id) / "resume.md").read_text()

    async with db_sessionmaker() as s:
        log = await s.get(ApplicationLog, log_id)
        assert log is not None
        assert log.status is ApplicationStatus.AWAITING_REVIEW
        assert not log.user_verified_submission and log.submitted_at is None
        assert log.resume_version and len(log.resume_version) == 64

        with pytest.raises(SubmissionNotConfirmedError):
            await mark_submitted_by_user(s, log_id, confirmed=False)
        log = await mark_submitted_by_user(s, log_id, confirmed=True)
        await s.commit()
        assert log.status is ApplicationStatus.SUBMITTED
        assert log.user_verified_submission and log.submitted_at is not None

        with pytest.raises(ValueError, match="not awaiting review"):
            await mark_submitted_by_user(s, log_id, confirmed=True)
        with pytest.raises(LookupError):
            await mark_submitted_by_user(s, uuid.uuid4(), confirmed=True)


async def test_refused_draft_stays_drafting_with_reason(
    db_sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    raw = good_raw(
        cover_letter=CoverLetterDraft(opening="Hi.", body=[], closing="I have no other employment.")
    )
    with pytest.raises(FalseStatementError):
        await _draft(db_sessionmaker, tmp_path, raw=raw)
    async with db_sessionmaker() as s:
        from sqlalchemy import select

        logs = (await s.scalars(select(ApplicationLog))).all()
        assert len(logs) == 1
        assert logs[0].status is ApplicationStatus.DRAFTING
        assert logs[0].notes and "refused" in logs[0].notes
        with pytest.raises(ValueError, match="not awaiting review"):
            await mark_submitted_by_user(s, logs[0].id, confirmed=True)
