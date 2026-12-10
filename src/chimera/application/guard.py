"""Honesty checks every generated application text must pass.

* **Grounding:** each :class:`Claim` cites at least one vault fact id, and
  every cited id must be a verified fact.
* **False-statement guard:** no text may deny or hide other employment
  ("I have no other employment", "this is my only job", "available
  exclusively"). Such statements are what turn a breach-of-contract question
  into fraud, so they are refused, not softened. The model also flags these
  itself (``denies_outside_work``); either signal refuses the draft.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Final

from pydantic import BaseModel, Field

from chimera.application.errors import FalseStatementError, UngroundedClaimError
from chimera.application.vault import Fact


class Claim(BaseModel):
    """One factual statement in a draft, with the vault facts it relies on."""

    text: str
    fact_ids: list[str] = Field(
        description="Ids of the verified vault facts that support this statement."
    )
    denies_outside_work: bool = Field(
        default=False,
        description="True if the statement says or implies the candidate has no other job, "
        "client or engagement, works only for this employer, or is available exclusively.",
    )


_W: Final = r"(?:employment|employer|employers|job|jobs|work|position|positions|role|roles"
_W2: Final = r"|clients?|engagements?|commitments?|contracts?|business|income)"
_WORK: Final = _W + _W2

FALSE_STATEMENT_PATTERNS: Final[tuple[re.Pattern[str], ...]] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        rf"\bno (?:other|outside|additional|concurrent|second) {_WORK}\b",
        rf"\b(?:do not|don't|does not|doesn't) (?:have|hold) (?:any )?"
        rf"(?:other|outside|another) {_WORK}",
        r"\bnot (?:currently )?(?:working|employed|engaged) (?:elsewhere|anywhere else|"
        r"for any(?:one| other)|with any other)",
        r"\bnot (?:engaged|involved) in any (?:other|outside)",
        r"\b(?:this|it) (?:is|would be|will be) my (?:only|sole|one) "
        r"(?:job|employment|employer|position|role|source of income)\b",
        r"\bmy (?:only|sole) (?:job|employment|employer|source of income)\b",
        r"\bavailable (?:exclusively|solely|only to (?:you|your))\b",
        r"\bexclusively available\b",
        r"\b(?:work|devote myself|dedicate myself|commit myself) exclusively\b",
        r"\bdedicated exclusively\b",
        rf"\bwill not (?:take on|accept|hold|have|pursue) any (?:other|outside) {_WORK}",
        r"\bsole(?:ly)? (?:employed|working) (?:by|for)\b",
    )
)


def find_false_statements(texts: Iterable[str]) -> list[str]:
    """Return every text that denies or hides other employment."""
    return [t for t in texts if any(p.search(t) for p in FALSE_STATEMENT_PATTERNS)]


def check_no_false_statements(texts: Iterable[str], claims: Iterable[Claim] = ()) -> None:
    """Refuse any text or claim that denies outside work.

    Raises:
        FalseStatementError: Listing every offending statement.
    """
    claims = list(claims)
    flagged = [c.text for c in claims if c.denies_outside_work]
    offending = flagged + [
        t for t in find_false_statements([*texts, *(c.text for c in claims)]) if t not in flagged
    ]
    if offending:
        raise FalseStatementError(offending)


def check_grounded(claims: Iterable[Claim], facts: Mapping[str, Fact]) -> None:
    """Refuse any claim that cites no verified fact, or cites anything unverified.

    A claim leaning on an unverified or unknown id is treated as unsupported,
    even if it also cites a verified one.

    Raises:
        UngroundedClaimError: Listing every unsupported claim.
    """
    bad = [c.text for c in claims if not c.fact_ids or any(f not in facts for f in c.fact_ids)]
    if bad:
        raise UngroundedClaimError(bad)
