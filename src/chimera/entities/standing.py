"""Good standing of one entity, for the compliance gate and the planner.

Contract
--------
``await entity_in_good_standing(session, entity_id, today=None) -> (bool, list[str])``

* Returns ``(True, [])`` only when **all** hold:

  1. the entity exists and its status is ``ACTIVE``;
  2. no :class:`~chimera.db.models.ComplianceDeadline` of the entity is overdue
     (``done_at`` is NULL and ``due_date`` is before ``today``);
  3. it has an EIN and a human verified it (``ein_verified_at`` is set).

* Otherwise returns ``(False, reasons)`` with one human-readable reason per
  failed check. It fails closed: an unknown entity is not in good standing.
* ``today`` defaults to the current UTC date. Read-only; never commits.
* Callers must not bid, quote or sign from an entity that is not in good standing.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import ComplianceDeadline, LegalEntity
from chimera.entities.enums import EntityStatus


def standing_reasons(entity: LegalEntity, overdue: list[ComplianceDeadline]) -> list[str]:
    """The reasons an entity is not in good standing (empty when it is)."""
    reasons: list[str] = []
    if entity.status is not EntityStatus.ACTIVE:
        reasons.append(f"{entity.legal_name} is {entity.status.value}, not ACTIVE")
    for deadline in overdue:
        reasons.append(
            f"{entity.legal_name}: overdue {deadline.kind.value} ({deadline.jurisdiction}) "
            f"due {deadline.due_date.isoformat()}"
        )
    if entity.ein is None:
        reasons.append(f"{entity.legal_name} has no EIN recorded")
    elif entity.ein_verified_at is None:
        reasons.append(f"{entity.legal_name}'s EIN is not verified by a human")
    return reasons


async def overdue_deadlines(
    session: AsyncSession, entity_id: uuid.UUID, today: date
) -> list[ComplianceDeadline]:
    rows = await session.scalars(
        select(ComplianceDeadline)
        .where(
            ComplianceDeadline.entity_id == entity_id,
            ComplianceDeadline.done_at.is_(None),
            ComplianceDeadline.due_date < today,
        )
        .order_by(ComplianceDeadline.due_date)
    )
    return list(rows.all())


async def entity_in_good_standing(
    session: AsyncSession, entity_id: uuid.UUID, today: date | None = None
) -> tuple[bool, list[str]]:
    """See the module docstring for the contract."""
    today = today or datetime.now(UTC).date()
    entity = await session.get(LegalEntity, entity_id)
    if entity is None:
        return False, [f"entity {entity_id} is not in the register"]
    reasons = standing_reasons(entity, await overdue_deadlines(session, entity_id, today))
    return not reasons, reasons
