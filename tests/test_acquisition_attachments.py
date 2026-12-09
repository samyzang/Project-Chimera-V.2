"""SAM.gov attachment download and text extraction: limits, allowlist, parsing (no network)."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeVar, cast

import anyio
import httpx
import pytest
from pydantic import BaseModel, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.attachments import (
    AttachmentError,
    AttachmentFetcher,
    AttachmentLimits,
    extract_text,
    redact_url,
)
from chimera.acquisition.compliance import (
    ComplianceCredentials,
    SamEntityStatus,
    SolicitationRequirements,
)
from chimera.acquisition.pipeline import AcquisitionPipeline
from chimera.acquisition.scoring import FitAssessment, FitScorer
from chimera.acquisition.settings import AcquisitionSettings, FitWeights
from chimera.acquisition.sources import RawOpportunity
from chimera.acquisition.sources.sam_gov import RequestBudget
from chimera.core.enums import EmploymentType, OpportunityStatus
from chimera.core.policy import EngagementPolicy

T = TypeVar("T", bound=BaseModel)
TODAY = date(2026, 12, 9)
SETTINGS = AcquisitionSettings(_env_file=None)  # type: ignore[call-arg]
SAM_LINK = "https://sam.gov/api/prod/opps/v3/opportunities/resources/files/{id}/download?api_key=null&token="
PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# --- fixture files, generated -----------------------------------------------------


def make_pdf(*lines: str) -> bytes:
    """A minimal one-page PDF whose text layer holds ``lines``."""

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = ["BT", "/F1 11 Tf", "14 TL", "72 720 Td"]
    for line in lines:
        ops += [f"({esc(line)}) Tj", "T*"]
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()


def make_docx(body: str, header: str | None = None) -> bytes:
    import docx

    document = docx.Document()
    document.add_paragraph(body)
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Table cell text"
    if header is not None:
        document.sections[0].header.paragraphs[0].text = header
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


# --- extraction ---------------------------------------------------------------------


def test_pdf_text_is_extracted() -> None:
    text = extract_text(make_pdf("Statement of Work", "Data cleaning services."), ".pdf")
    assert "Statement of Work" in text and "Data cleaning services." in text


def test_docx_text_includes_tables_and_headers() -> None:
    text = extract_text(make_docx("Scope of work.", header="CUI"), ".docx")
    assert "Scope of work." in text
    assert "Table cell text" in text
    assert "CUI" in text  # banners live in headers; the CUI scan must see them


def test_txt_text_is_decoded() -> None:
    assert extract_text("Résumé of work".encode(), ".txt") == "Résumé of work"
    assert extract_text("caf\xe9".encode("cp1252"), ".txt") == "café"


def test_unparseable_pdf_is_an_error() -> None:
    with pytest.raises(AttachmentError, match="pdf could not be parsed"):
        extract_text(b"%PDF-1.4\n garbage that is not a pdf", ".pdf")


def test_pdf_without_text_layer_is_an_error() -> None:
    with pytest.raises(AttachmentError, match="no extractable text"):
        extract_text(make_pdf(), ".pdf")


def test_signature_mismatch_is_an_error() -> None:
    with pytest.raises(AttachmentError, match="signature mismatch"):
        extract_text(b"<html>not a pdf</html>", ".pdf")
    with pytest.raises(AttachmentError, match="signature mismatch"):
        extract_text(make_pdf("x" * 40), ".docx")


def test_binary_txt_and_unlisted_type_are_errors() -> None:
    with pytest.raises(AttachmentError, match="binary"):
        extract_text(b"abc\x00def", ".txt")
    with pytest.raises(AttachmentError, match="allowlist"):
        extract_text(b"PK\x03\x04", ".xlsx")


def test_pdf_page_and_text_limits() -> None:
    with pytest.raises(AttachmentError, match="pages"):
        extract_text(make_pdf("Some text on the page."), ".pdf", AttachmentLimits(max_pdf_pages=0))
    with pytest.raises(AttachmentError, match="characters of text"):
        extract_text(b"a" * 50, ".txt", AttachmentLimits(max_text_chars=10))


def test_redact_url_removes_credentials() -> None:
    url = "https://sam.gov/x/download?api_key=SECRET&token=T&keep=1"
    assert redact_url(url) == "https://sam.gov/x/download?keep=1"


# --- download -----------------------------------------------------------------------

Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def fetcher(
    handler: Handler, *, limits: AttachmentLimits | None = None, budget: int = 10
) -> tuple[httpx.AsyncClient, AttachmentFetcher]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, AttachmentFetcher(
        client,
        api_key=SecretStr("SECRET-KEY"),
        limits=limits or AttachmentLimits(),
        budget=RequestBudget(budget),
    )


def file_response(
    data: bytes | AsyncIterator[bytes],
    *,
    name: str = "SOW.pdf",
    content_type: str | None = PDF_TYPE,
    extra: dict[str, str] | None = None,
) -> httpx.Response:
    headers = {"content-disposition": f'attachment; filename="{name}"'}
    if content_type is not None:
        headers["content-type"] = content_type
    headers.update(extra or {})
    return httpx.Response(200, headers=headers, content=data)


async def test_download_adds_the_key_only_on_sam_and_stores_no_secret() -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return file_response(make_pdf("Section C: Statement of Work"))

    client, f = fetcher(handler)
    async with client:
        sam = await f.fetch(SAM_LINK.format(id="f1"))
        other = await f.fetch("https://files.example.gov/sow.pdf?api_key=theirs")
    assert seen[0].params["api_key"] == "SECRET-KEY"  # replaces the api_key=null placeholder
    assert seen[0].params.get_list("api_key") == ["SECRET-KEY"]
    assert seen[1].params["api_key"] == "theirs"  # our key never leaves SAM's hosts
    assert sam.name == "SOW.pdf" and "Statement of Work" in sam.text
    assert sam.url is not None and "api_key" not in sam.url and "token" not in sam.url
    assert sam.sha256 is not None and sam.size_bytes and sam.content_type == PDF_TYPE
    assert other.url == "https://files.example.gov/sow.pdf"


async def test_oversize_attachment_by_content_length_is_refused() -> None:
    client, f = fetcher(
        lambda r: file_response(make_pdf("x" * 100)), limits=AttachmentLimits(max_bytes=100)
    )
    async with client:
        with pytest.raises(AttachmentError, match=r"bytes \(limit 100\)"):
            await f.fetch(SAM_LINK.format(id="big"))


async def test_oversize_attachment_without_content_length_is_cut_off() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"%PDF-1.4\n"
        for _ in range(100):
            yield b"0" * 64

    client, f = fetcher(lambda r: file_response(chunks()), limits=AttachmentLimits(max_bytes=500))
    async with client:
        with pytest.raises(AttachmentError, match="larger than the limit of 500 bytes"):
            await f.fetch(SAM_LINK.format(id="stream"))


@pytest.mark.parametrize(
    ("name", "content_type", "message"),
    [
        ("SOW.pdf", "text/html", "content type 'text/html' is not allowed"),
        ("SOW.pdf", None, "content type 'missing' is not allowed"),
        ("Pricing.xlsx", "application/vnd.ms-excel", "'.xlsx' is not on the allowlist"),
        ("notes.txt", "application/octet-stream", "content type"),  # no signature to verify
        ("download", PDF_TYPE, "'none' is not on the allowlist"),
    ],
)
async def test_bad_content_type_or_extension_is_refused(
    name: str, content_type: str | None, message: str
) -> None:
    client, f = fetcher(
        lambda r: file_response(make_pdf("text"), name=name, content_type=content_type)
    )
    async with client:
        with pytest.raises(AttachmentError, match=message):
            await f.fetch(SAM_LINK.format(id="t"))


async def test_octet_stream_is_accepted_only_with_a_matching_signature() -> None:
    good = make_docx("Body text of the solicitation.")
    responses = iter(
        [
            file_response(good, name="SOW.docx", content_type="application/octet-stream"),
            file_response(b"<html/>", name="SOW.docx", content_type="application/octet-stream"),
        ]
    )
    client, f = fetcher(lambda r: next(responses))
    async with client:
        ok = await f.fetch(SAM_LINK.format(id="a"))
        assert "Body text" in ok.text
        with pytest.raises(AttachmentError, match="signature mismatch"):
            await f.fetch(SAM_LINK.format(id="b"))


async def test_http_error_timeout_budget_and_scheme_fail_with_a_reason() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await anyio.sleep(1)
        return file_response(make_pdf("late"))

    client, f = fetcher(slow, limits=AttachmentLimits(timeout_s=0.05))
    async with client:
        with pytest.raises(AttachmentError, match=r"longer than 0\.05s"):
            await f.fetch(SAM_LINK.format(id="slow"))

    client, f = fetcher(lambda r: httpx.Response(403), budget=1)
    async with client:
        with pytest.raises(AttachmentError, match="HTTP 403"):
            await f.fetch(SAM_LINK.format(id="forbidden"))
        with pytest.raises(AttachmentError, match="budget"):
            await f.fetch(SAM_LINK.format(id="next"))
        with pytest.raises(AttachmentError, match="not https"):
            await f.fetch("http://sam.gov/file.pdf")
        with pytest.raises(AttachmentError, match="link-out only"):
            await f.fetch("https://www.linkedin.com/file.pdf")


async def test_connection_error_does_not_echo_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    client, f = fetcher(handler)
    async with client:
        with pytest.raises(AttachmentError) as info:
            await f.fetch(SAM_LINK.format(id="down"))
    assert "SECRET-KEY" not in str(info.value)
    assert "ConnectError" in str(info.value)


async def test_collect_records_a_reason_for_every_missed_attachment() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "good" in request.url.path:
            return file_response(make_pdf("A readable attachment with enough text."))
        return file_response(b"%PDF-1.4 broken", name="bad.pdf")

    item = RawOpportunity(
        source="sam_gov",
        external_id="n1",
        title="Notice",
        employment_type=EmploymentType.GOVCON,
        attachment_links=[SAM_LINK.format(id=i) for i in ("good", "bad", "c", "d")],
    )
    client, f = fetcher(handler, limits=AttachmentLimits(max_per_notice=2))
    async with client:
        out = await f.collect(item)
    assert [a.name for a in out.attachments] == ["SOW.pdf"]
    assert any("2 of 4 attachments not downloaded" in i for i in out.document_issues)
    assert any("bad" in i and "could not be parsed" in i for i in out.document_issues)
    assert all("api_key" not in i for i in out.document_issues)


# --- pipeline: attachments feed the gate ------------------------------------------


class FakeLLM:
    def __init__(self, responses: dict[type[BaseModel], BaseModel]) -> None:
        self.responses = responses
        self.calls: list[type[BaseModel]] = []
        self.documents: list[str] = []

    async def generate(
        self, *, system: str, user: str, schema: type[T], policy: EngagementPolicy | None = None
    ) -> T:
        self.calls.append(schema)
        self.documents.append(user)
        return cast(T, self.responses[schema])


def credentials() -> ComplianceCredentials:
    return ComplianceCredentials.model_validate(
        {
            "entity_name": "Example LLC",
            "uei": "ABCDEF123456",
            "cage_code": "1AB23",
            "sam_expiration_date": TODAY + timedelta(days=365),
            "naics_codes": frozenset({"541511"}),
            "verified_set_asides": ["SMALL_BUSINESS"],
            "sam_status": SamEntityStatus(
                registration_active=True, active_exclusion=False, checked_on=TODAY
            ),
            "size": {"average_annual_receipts_usd": "2500000", "verified": True},
        }
    )


def notice(**kw: Any) -> RawOpportunity:
    base: dict[str, Any] = {
        "source": "sam_gov",
        "external_id": "abc123",
        "title": "Data Cleaning Services",
        "employment_type": EmploymentType.GOVCON,
        "text": "Data cleaning services for the program office.",
        "naics": "541511",
        "set_aside": "SBA",
        "deadline": datetime(2026, 12, 30, 22, tzinfo=UTC),
        "attachment_links": [SAM_LINK.format(id="sow")],
    }
    base.update(kw)
    return RawOpportunity.model_validate(base)


def make_pipeline(
    llm: FakeLLM, fetch: AttachmentFetcher | None, settings: AcquisitionSettings = SETTINGS
) -> AcquisitionPipeline:
    return AcquisitionPipeline(
        session=cast(AsyncSession, None),
        llm=llm,
        translator=None,
        settings=settings,
        today=TODAY,
        credentials=credentials(),
        fit_scorer=FitScorer(llm, weights=FitWeights(_env_file=None)),  # type: ignore[call-arg]
        attachment_fetcher=fetch,
    )


def good_fit() -> FitAssessment:
    return FitAssessment(
        automatability=90,
        workflow_compatibility=90,
        financial_upside=90,
        exclusivity_conflict_risk=10,
        employment_arrangement="SOW",
        rationale="ok",
    )


REQS = SolicitationRequirements(solicitation_id="x", naics_code="541511")


async def test_clean_attachment_lets_an_eligible_notice_through() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    client, f = fetcher(lambda r: file_response(make_pdf("Deliver weekly cleaned datasets.")))
    async with client:
        processed = await make_pipeline(llm, f).process(notice())
    assert processed.status is OpportunityStatus.SHORTLISTED
    assert "Attachment SOW.pdf" in llm.documents[0]


async def test_clearance_found_only_in_an_attachment_blocks() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    pdf = make_pdf(
        "Section H.", "Contractor personnel must possess an active Top Secret clearance."
    )
    client, f = fetcher(lambda r: file_response(pdf))
    async with client:
        processed = await make_pipeline(llm, f).process(notice())
    # The LLM (REQS) reported no clearance; the deterministic scan of the PDF did.
    assert processed.scan is not None and processed.scan.personnel_clearance == "Top Secret"
    assert processed.status is OpportunityStatus.DISCARDED
    assert processed.decision is not None and not processed.decision.eligible
    assert "requires TOP_SECRET clearance; verified: none" in processed.decision.reasons
    assert llm.calls == [SolicitationRequirements]  # never fit scored


async def test_set_aside_found_only_in_an_attachment_is_checked() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    pdf = make_pdf("This acquisition is a Women-Owned Small Business (WOSB) Program Set-Aside.")
    client, f = fetcher(lambda r: file_response(pdf))
    async with client:
        processed = await make_pipeline(llm, f).process(notice(set_aside=None))
    assert processed.decision is not None
    assert "set-aside 'WOSB' is not verified for the LLC" in processed.decision.reasons


@pytest.mark.parametrize(
    ("response", "issue"),
    [
        (lambda: file_response(make_pdf("x" * 80), extra={"content-length": "999999999"}), "bytes"),
        (lambda: file_response(make_pdf("text"), content_type="text/html"), "content type"),
        (lambda: file_response(b"%PDF-1.7 truncated"), "could not be parsed"),
    ],
)
async def test_attachment_failure_holds_the_notice_for_manual_review(
    response: Callable[[], httpx.Response], issue: str
) -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    client, f = fetcher(lambda r: response())
    async with client:
        processed = await make_pipeline(llm, f).process(notice())
    decision = processed.decision
    assert decision is not None and not decision.eligible and decision.manual_review
    assert processed.status is OpportunityStatus.NEW
    assert any(
        flag.startswith("not checked: attachment") and issue in flag for flag in decision.flags
    )
    assert FitAssessment not in llm.calls


async def test_unknown_attachments_or_no_fetcher_hold_the_notice() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    unknown = await make_pipeline(llm, None).process(notice(attachment_links=None))
    assert unknown.decision is not None and unknown.decision.manual_review
    assert (
        "not checked: the source does not list the notice's attachments" in unknown.decision.flags
    )
    unfetched = await make_pipeline(llm, None).process(notice())
    assert unfetched.decision is not None and unfetched.decision.manual_review
    assert any("not downloaded" in flag for flag in unfetched.decision.flags)


async def test_cui_banner_in_attachment_header_quarantines_before_the_llm() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    docx_file = make_docx("Specification body.", header="CUI")
    client, f = fetcher(
        lambda r: file_response(docx_file, name="Spec.docx", content_type=DOCX_TYPE)
    )
    async with client:
        processed = await make_pipeline(llm, f).process(notice())
    assert processed.decision is not None and processed.decision.quarantined
    assert llm.calls == []


async def test_overlong_solicitation_is_cut_for_the_llm_and_held() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_fit()})
    settings = AcquisitionSettings(_env_file=None, govcon_llm_max_chars=200)  # type: ignore[call-arg]
    client, f = fetcher(lambda r: file_response(make_pdf(*(["Deliver the dataset."] * 40))))
    async with client:
        processed = await make_pipeline(llm, f, settings).process(notice())
    assert llm.documents[0].count("Deliver the dataset.") < 10  # 40 lines, cut at 200 chars
    assert processed.decision is not None and processed.decision.manual_review
    assert any("read only the first 200" in flag for flag in processed.decision.flags)
