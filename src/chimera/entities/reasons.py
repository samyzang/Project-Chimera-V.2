"""Business reasons for a new entity: an allowlist, and forbidden purposes that fail closed.

Research basis (``entities_and_formation.md`` sections 1, 5 and 8): SBA counts
every entity under common control together (13 CFR 121.103(a)(6)), so a new
entity can never make the user "smaller"; misrepresenting size carries a
presumption of loss on the full contract (15 U.S.C. 632(w)). Forming an entity
to claim size, a set-aside or a certification, to escape an exclusion or
debarment, behind a nominee or straw owner, or as an ostensible-subcontractor
shell is illegal or deceptive. A new entity never inherits certifications,
set-asides, past performance or a clearance.
"""

from __future__ import annotations

import re
from typing import Final

from chimera.entities.enums import BusinessReason
from chimera.entities.errors import ForbiddenEntityReasonError

NEW_ENTITY_INHERITS_NOTHING: Final = (
    "A new entity starts with no certifications, set-aside eligibility, past performance "
    "or clearance; none may be claimed for it on the strength of another entity."
)

# Reason codes someone might try. Each is rejected by name.
FORBIDDEN_REASON_CODES: Final[dict[str, str]] = {
    "SIZE_STATUS": "forming an entity to qualify as small (SBA aggregates every affiliate)",
    "SMALL_BUSINESS_STATUS": "forming an entity to qualify as small (SBA aggregates affiliates)",
    "SET_ASIDE_ELIGIBILITY": "forming an entity to become eligible for a set-aside",
    "CERTIFICATION_ELIGIBILITY": "forming an entity to obtain or claim an SBA certification",
    "AVOID_EXCLUSION": "forming an entity to avoid a SAM exclusion",
    "AVOID_DEBARMENT": "forming an entity to avoid a debarment or suspension",
    "AVOID_ADVERSE_DETERMINATION": "forming an entity to escape an adverse size/status record",
    "NOMINEE_OWNERSHIP": "nominee ownership (a nominal owner on paper)",
    "STRAW_OWNERSHIP": "straw ownership",
    "OSTENSIBLE_SUBCONTRACTOR": "an ostensible-subcontractor structure",
    "INHERIT_PAST_PERFORMANCE": "claiming another entity's past performance or clearance",
}

# Purposes that make any request fail closed, whatever code it carries.
_FORBIDDEN_PURPOSES: Final[tuple[tuple[re.Pattern[str], str], ...]] = tuple(
    (re.compile(pattern, re.IGNORECASE), label)
    for pattern, label in (
        (r"\bsize\b|\bsmall[- ]business\b|\bsize standard|\bas (a )?small\b", "size status"),
        (r"set[- ]?asides?\b", "set-aside eligibility"),
        (
            r"\b8\s?\(?a\)?(?=\W|$)|\b(ed)?wosb\b|\bhubzone\b|\bsdvosb\b|\bvosb\b|vetcert"
            r"|certif(y|ied|ication)|women[- ]owned|veteran[- ]owned|socio[- ]?economic",
            "certification eligibility",
        ),
        (
            r"debar|suspension|\bexclu(sion|ded|de)\b|adverse (size|status)",
            "avoiding an exclusion, debarment or adverse determination",
        ),
        (
            r"\bnominee\b|\bstraw\b|figurehead|on paper only|fronting|front (company|for)",
            "nominee or straw ownership",
        ),
        (r"ostensible|pass[- ]through|shell prime", "an ostensible-subcontractor structure"),
        (r"past performance|clearance|\binherit", "borrowing another entity's record"),
    )
)


def forbidden_purposes(text: str | None) -> list[str]:
    """Forbidden purposes named in free text (empty when none)."""
    if not text:
        return []
    return sorted({label for pattern, label in _FORBIDDEN_PURPOSES if pattern.search(text)})


def validate_new_entity_reason(code: str, reason_text: str | None = None) -> BusinessReason:
    """Return the allowlisted reason, or raise :class:`ForbiddenEntityReasonError`.

    Fails closed: an unknown code, a forbidden code, or an allowlisted code whose
    explanation names a forbidden purpose is rejected.
    """
    normalized = code.strip().upper().replace("-", "_").replace(" ", "_")
    problems: list[str] = []
    if normalized in FORBIDDEN_REASON_CODES:
        problems.append(f"forbidden reason: {FORBIDDEN_REASON_CODES[normalized]}")
    try:
        reason = BusinessReason(normalized)
    except ValueError:
        reason = None
        if not problems:
            problems.append(
                f"reason {code!r} is not on the allowlist {[r.value for r in BusinessReason]}"
            )
    problems += [
        f"forbidden purpose in the explanation: {p}" for p in forbidden_purposes(reason_text)
    ]
    if problems or reason is None:
        raise ForbiddenEntityReasonError(problems)
    return reason
