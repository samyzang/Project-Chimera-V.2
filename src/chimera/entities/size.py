"""Aggregate SBA size across the affiliation register (13 CFR 121.103(a)(6)).

Contract
--------
``await aggregate_size(session, today=None, settings=None) -> AggregateSize | None``

* Sums ``annual_receipts`` and ``employee_count`` over **every** entity in the
  register whose status is ``ACTIVE`` (and also ``FORMED`` and ``DISSOLVING``:
  an entity that legally exists is an affiliate whether or not Chimera uses it).
  Origin does not matter: entities the user formed elsewhere count the same.
* Returns ``None`` (fail closed: no size representation may be made) when:

  - no counted entity exists;
  - any counted entity has no human-verified figures (``size_verified_at`` NULL);
  - any counted entity's ``size_figures_as_of`` is older than
    ``CHIMERA_ENTITIES_SIZE_MAX_AGE_DAYS``;
  - any counted entity's ``register_reviewed_at`` is NULL or older than
    ``CHIMERA_ENTITIES_REGISTER_REVIEW_MAX_AGE_DAYS`` (the human has not
    confirmed recently that the register is complete).

* The figures are the human's verified inputs, summed; this function does not
  compute SBA's averaging periods (13 CFR 121.104) or compare with a size
  standard. The SBA size check owns that and must treat ``None`` as "not small
  / cannot represent".
* Read-only; never commits. ``today`` defaults to the current UTC date.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import LegalEntity
from chimera.entities.enums import EntityStatus
from chimera.entities.settings import EntitiesSettings, get_entities_settings

COUNTED_STATUSES = (EntityStatus.FORMED, EntityStatus.ACTIVE, EntityStatus.DISSOLVING)


class AggregateSize(BaseModel):
    model_config = ConfigDict(frozen=True)

    annual_receipts: Decimal
    employee_count: int
    entity_ids: list[uuid.UUID]
    oldest_figures_as_of: date
    register_reviewed_at: datetime


async def size_blockers(
    session: AsyncSession, today: date | None = None, settings: EntitiesSettings | None = None
) -> tuple[list[LegalEntity], list[str]]:
    """The counted entities, and why their sum cannot be used (empty when it can)."""
    settings = settings or get_entities_settings()
    today = today or datetime.now(UTC).date()
    entities = list(
        (
            await session.scalars(
                select(LegalEntity)
                .where(LegalEntity.status.in_(COUNTED_STATUSES))
                .order_by(LegalEntity.legal_name)
            )
        ).all()
    )
    if not entities:
        return entities, ["the affiliation register has no existing entity"]
    problems: list[str] = []
    oldest_figures = today - timedelta(days=settings.size_max_age_days)
    review_cutoff = datetime.combine(
        today - timedelta(days=settings.register_review_max_age_days), datetime.min.time(), UTC
    )
    for e in entities:
        if e.size_verified_at is None or e.size_figures_as_of is None:
            problems.append(f"{e.legal_name}: size figures are not verified by a human")
        elif e.size_figures_as_of < oldest_figures:
            problems.append(
                f"{e.legal_name}: size figures as of {e.size_figures_as_of} are older than "
                f"{settings.size_max_age_days} days"
            )
        if e.register_reviewed_at is None or e.register_reviewed_at < review_cutoff:
            problems.append(f"{e.legal_name}: the register has not been reviewed recently")
    return entities, problems


async def aggregate_size(
    session: AsyncSession, today: date | None = None, settings: EntitiesSettings | None = None
) -> AggregateSize | None:
    """See the module docstring for the contract."""
    entities, problems = await size_blockers(session, today, settings)
    if problems:
        return None
    receipts = sum((e.annual_receipts or Decimal(0) for e in entities), Decimal(0))
    return AggregateSize(
        annual_receipts=receipts.quantize(Decimal("0.01")),
        employee_count=sum(e.employee_count or 0 for e in entities),
        entity_ids=[e.id for e in entities],
        oldest_figures_as_of=min(e.size_figures_as_of for e in entities if e.size_figures_as_of),
        register_reviewed_at=min(
            e.register_reviewed_at for e in entities if e.register_reviewed_at
        ),
    )
