"""SF-1449 quote drafting and validation, driven by each solicitation's own instructions.

FAR 52.212-1(b) sets the default content of a commercial quote: solicitation
number, offeror identity, price per CLIN with discount terms, remit-to address,
reps and certs (mostly in SAM), acknowledgment of every amendment, and, when
the quote is not on the SF-1449 itself, a statement of agreement with all
terms. The SF-1449 footer asks offerors to complete Blocks 12, 17, 23, 24 and
30. Addenda add more (CAGE/UEI in Block 17, SF-30 blocks per amendment,
technical or past-performance volumes), so :func:`parse_solicitation` reads
the solicitation text into :class:`QuoteInstructions` and
:func:`validate_quote` checks a :class:`QuoteDraft` against that, returning
everything still missing.

The drafter pre-fills only what is on record (LLC identity, prices you give
it). It never acknowledges amendments or signs: those stay with the user, so
a fresh draft fails validation until they do.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Final

from pydantic import BaseModel, Field

from chimera.acquisition.compliance import ComplianceDecision
from chimera.application.capability import LLCSnapshot
from chimera.core.errors import ComplianceViolationError
from chimera.core.llm import StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.core.prompts import PromptLoader, get_prompt_loader

SYSTEM_PROMPT = "application/system"
INSTRUCTIONS_PROMPT = "application/sf1449_instructions"

DEFAULT_SF1449_BLOCKS: Final = ("12", "17", "23", "24", "30")


class ChecklistItem(BaseModel):
    """One thing the quote must contain, with where the requirement comes from."""

    key: str = Field(description="Short snake_case key.")
    description: str
    source: str = Field(description="Clause citation or the sentence that requires it.")


class MissingItem(BaseModel):
    key: str
    description: str


class QuoteInstructions(BaseModel):
    """What one solicitation requires of a quote."""

    solicitation_number: str | None = None
    clins: list[str] = Field(default_factory=list)
    amendments: list[str] = Field(default_factory=list)
    requires_cage: bool = False
    requires_uei: bool = False
    sf1449_blocks: list[str] = Field(default_factory=lambda: list(DEFAULT_SF1449_BLOCKS))
    sf30_blocks: list[str] = Field(default_factory=list)
    extra_items: list[ChecklistItem] = Field(default_factory=list)

    def checklist(self) -> list[ChecklistItem]:
        """Human-readable list of every requirement, for the review screen."""
        far = "FAR 52.212-1(b)"
        sf30_note = f" (SF-30 Blocks {', '.join(self.sf30_blocks)})" if self.sf30_blocks else ""
        items = [
            ChecklistItem(
                key="solicitation_number",
                description=f"Solicitation number {self.solicitation_number or '(not found)'}",
                source=f"{far}(1)",
            ),
            ChecklistItem(
                key="offeror_identity",
                description="Offeror name, address, phone and email (Block 17a)",
                source=f"{far}(2)-(3); SF-1449 Block 17a",
            ),
            *(
                ChecklistItem(
                    key=f"clin_price:{c}",
                    description=f"Unit price and amount for CLIN {c} (Blocks 23-24)",
                    source=f"{far}(6); SF-1449 Blocks 19-24",
                )
                for c in self.clins
            ),
            ChecklistItem(
                key="discount_terms", description="Discount terms (Block 12)", source=f"{far}(6)"
            ),
            ChecklistItem(
                key="remit_to_address",
                description="Remit-to address, or a statement that it is the offeror address",
                source=f"{far}(7); SF-1449 Blocks 17b/18a",
            ),
            ChecklistItem(
                key="reps_and_certs",
                description="FAR 52.212-3 representations current in SAM (or attached)",
                source=f"{far}(8)",
            ),
            *(
                ChecklistItem(
                    key=f"amendment_ack:{a}",
                    description=f"Acknowledge amendment {a}{sf30_note}",
                    source=f"{far}(9)",
                )
                for a in self.amendments
            ),
            ChecklistItem(
                key="signature_block",
                description="Signature, name and title, and date (Blocks 30a-c)",
                source="SF-1449 Block 30",
            ),
            ChecklistItem(
                key="agreement_statement",
                description="If not on the SF-1449: agreement with all terms and provisions",
                source=f"{far}(11)",
            ),
        ]
        if self.requires_cage:
            items.append(
                ChecklistItem(key="cage_code", description="CAGE code", source="solicitation")
            )
        if self.requires_uei:
            items.append(ChecklistItem(key="uei", description="UEI", source="solicitation"))
        other = [b for b in self.sf1449_blocks if b not in DEFAULT_SF1449_BLOCKS]
        items.extend(
            ChecklistItem(key=f"block_{b}", description=f"SF-1449 Block {b}", source="solicitation")
            for b in other
        )
        items.extend(self.extra_items)
        return items


# --- Parsing ---------------------------------------------------------------------

_SOL_LABELED: Final = re.compile(
    r"solicitation\s*(?:number|no\.?|#)\s*[:.]?\s*([A-Z0-9][A-Z0-9-]{7,})", re.IGNORECASE
)
_PIID: Final = re.compile(r"\b([A-Z0-9]{6}-?\d{2}-?[A-Z]-?[A-Z0-9]{4})\b")
_CLIN: Final = re.compile(r"\bCLIN\s*(?:No\.?\s*|#\s*)?(\d{4}[A-Z]{0,2})\b", re.IGNORECASE)
_AMENDMENT: Final = re.compile(
    r"\bamendment\s*(?:no\.?|number|#)?\s*[:.]?\s*(?:A)?(\d{1,4})\b", re.IGNORECASE
)
_CAGE: Final = re.compile(r"\bCAGE\b", re.IGNORECASE)
_UEI: Final = re.compile(r"\bUEI\b|unique entity (?:identifier|id)|\bDUNS\b", re.IGNORECASE)
_SF30: Final = re.compile(r"\b(?:SF|Standard Form)[\s-]?30\b", re.IGNORECASE)
_SF1449: Final = re.compile(r"\b(?:SF|Standard Form)[\s-]?1449\b", re.IGNORECASE)
_BLOCK_TOKEN: Final = re.compile(r"\b(\d{1,2})([A-Ca-c])?(?:\s*[\u2013-]\s*([A-Ca-c]))?\b")
_EXTRA_RULES: Final = (
    (
        re.compile(r"past performance", re.IGNORECASE),
        "past_performance",
        "Past-performance information",
    ),
    (
        re.compile(r"technical (?:capability|approach|proposal|volume)", re.IGNORECASE),
        "technical_volume",
        "Technical capability / approach",
    ),
)


def _norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", number.upper())


def _blocks_after(segment: str) -> list[str]:
    """``"Blocks 12, 17 (to include CAGE), 30A-C"`` -> ``["12", "17", "30a", "30b", "30c"]``."""
    m = re.search(r"\bblocks?\b", segment, re.IGNORECASE)
    if not m:
        return []
    out: list[str] = []
    for num, start, end in _BLOCK_TOKEN.findall(segment[m.end() :]):
        if not 1 <= int(num) <= 31:
            continue
        if start and end:
            letters = [chr(c) for c in range(ord(start.lower()), ord(end.lower()) + 1)]
            out.extend(f"{num}{x}" for x in letters)
        else:
            out.append(f"{num}{start.lower()}")
    return out


def _segments(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.;])\s+|\n+", text) if s.strip()]


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def parse_solicitation(
    text: str, *, extra_items: Sequence[ChecklistItem] = ()
) -> QuoteInstructions:
    """Read a solicitation's quote instructions into :class:`QuoteInstructions`.

    Deterministic and offline. ``extra_items`` can add requirements found by
    :func:`extract_addendum_items`.
    """
    labeled = _SOL_LABELED.search(text)
    piid = _PIID.search(text)
    number = (labeled.group(1) if labeled else None) or (piid.group(1) if piid else None)

    sf1449_blocks = list(DEFAULT_SF1449_BLOCKS)
    sf30_blocks: list[str] = []
    for seg in _segments(text):
        if _SF30.search(seg):
            sf30_blocks.extend(_blocks_after(seg))
        elif _SF1449.search(seg):
            sf1449_blocks.extend(_blocks_after(seg))

    extras = [
        ChecklistItem(key=key, description=desc, source=m.group(0))
        for pattern, key, desc in _EXTRA_RULES
        if (m := pattern.search(text))
    ]
    seen = {e.key for e in extras}
    extras += [e for e in extra_items if e.key not in seen]
    return QuoteInstructions(
        solicitation_number=number,
        clins=_unique([c.upper() for c in _CLIN.findall(text)]),
        amendments=_unique([a.zfill(4) for a in _AMENDMENT.findall(text)]),
        requires_cage=bool(_CAGE.search(text)),
        requires_uei=bool(_UEI.search(text)),
        sf1449_blocks=_unique(sf1449_blocks),
        sf30_blocks=_unique(sf30_blocks),
        extra_items=extras,
    )


class AddendumItems(BaseModel):
    items: list[ChecklistItem]


async def extract_addendum_items(
    llm: StructuredLLM,
    text: str,
    *,
    solicitation_number: str,
    policy: EngagementPolicy,
    prompts: PromptLoader | None = None,
) -> list[ChecklistItem]:
    """Ask the model for addendum requirements the regex parser may miss.

    ``policy`` is required: solicitation text is at least FCI. Build one with
    :func:`chimera.application.policy.govcon_policy` before a workload exists.
    """
    prompts = prompts or get_prompt_loader()
    result = await llm.generate(
        system=prompts.render(SYSTEM_PROMPT),
        user=prompts.render(
            INSTRUCTIONS_PROMPT, solicitation_number=solicitation_number, document=text
        ),
        schema=AddendumItems,
        policy=policy,
    )
    return result.items


# --- Draft quote -----------------------------------------------------------------


class ClinPrice(BaseModel):
    clin: str
    description: str = ""
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class AmendmentAck(BaseModel):
    number: str
    dated: date | None = None
    sf30_blocks: list[str] = Field(default_factory=list, description="SF-30 blocks completed.")


class QuoteDraft(BaseModel):
    """A quote as the user will submit it. Validate before submitting."""

    solicitation_number: str | None = None
    offeror_name: str | None = None
    offeror_address: str | None = None
    offeror_phone: str | None = None
    offeror_email: str | None = None
    cage_code: str | None = None
    uei: str | None = None
    clins: list[ClinPrice] = Field(default_factory=list)
    discount_terms: str | None = Field(default=None, description="Block 12, e.g. 'None'.")
    remit_to_address: str | None = None
    remit_to_same_as_offeror: bool = False
    reps_certs_current_in_sam: bool = False
    amendment_acks: list[AmendmentAck] = Field(default_factory=list)
    submitted_on_sf1449: bool = True
    agreement_statement: str | None = None
    signed: bool = Field(default=False, description="Block 30a, signed by the user.")
    signatory_name: str | None = None
    signatory_title: str | None = None
    signed_date: date | None = None
    completed_blocks: list[str] = Field(
        default_factory=list, description="Other SF-1449 blocks completed (e.g. '8', '9')."
    )
    included_items: list[str] = Field(
        default_factory=list, description="Keys of extra checklist items included."
    )


_AGREEMENT: Final = re.compile(
    r"agree\w*\b.{0,40}\ball\b.{0,20}\bterms\b.{0,30}\bconditions\b.{0,20}\bprovisions\b",
    re.IGNORECASE | re.DOTALL,
)


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def validate_quote(draft: QuoteDraft, instructions: QuoteInstructions) -> list[MissingItem]:
    """Return every requirement the draft does not yet meet (empty list: complete)."""
    missing: list[MissingItem] = []

    def need(key: str, description: str) -> None:
        missing.append(MissingItem(key=key, description=description))

    sol = instructions.solicitation_number
    if _blank(draft.solicitation_number):
        need("solicitation_number", "Solicitation number is missing")
    elif sol and _norm(draft.solicitation_number or "") != _norm(sol):
        need("solicitation_number", f"Solicitation number does not match {sol}")

    if _blank(draft.offeror_name) or _blank(draft.offeror_address):
        need("offeror_identity", "Offeror name and address (Block 17a)")
    if _blank(draft.offeror_phone) and _blank(draft.offeror_email):
        need("offeror_contact", "Offeror point-of-contact phone or email")
    if instructions.requires_cage and _blank(draft.cage_code):
        need("cage_code", "CAGE code (requested by the solicitation, Block 17)")
    if instructions.requires_uei and _blank(draft.uei):
        need("uei", "UEI (requested by the solicitation)")

    priced = {_norm(c.clin): c for c in draft.clins}
    if not instructions.clins and not draft.clins:
        need("clin_pricing", "No prices: add at least one CLIN with unit price and amount")
    for clin in instructions.clins:
        row = priced.get(_norm(clin))
        if row is None or row.unit_price is None or row.amount is None:
            need(f"clin_price:{clin}", f"Unit price and amount for CLIN {clin} (Blocks 23-24)")
    expected = {_norm(c) for c in instructions.clins}
    for row in draft.clins:
        if expected and _norm(row.clin) not in expected:
            need(f"clin_unknown:{row.clin}", f"CLIN {row.clin} is not in the solicitation")
        if (
            row.quantity is not None
            and row.unit_price is not None
            and row.amount is not None
            and row.quantity * row.unit_price != row.amount
        ):
            need(f"clin_math:{row.clin}", f"CLIN {row.clin}: quantity x unit price != amount")

    if _blank(draft.discount_terms):
        need("discount_terms", "Discount terms, or 'None' (Block 12)")
    if _blank(draft.remit_to_address) and not draft.remit_to_same_as_offeror:
        need("remit_to_address", "Remit-to address, or state it is the offeror address")
    if not draft.reps_certs_current_in_sam:
        need("reps_and_certs", "Confirm FAR 52.212-3 reps and certs are current in SAM")

    acks = {_norm(a.number).lstrip("0"): a for a in draft.amendment_acks}
    for number in instructions.amendments:
        ack = acks.get(_norm(number).lstrip("0"))
        if ack is None:
            need(f"amendment_ack:{number}", f"Acknowledge amendment {number} (SF-30)")
            continue
        done = {b.lower() for b in ack.sf30_blocks}
        for block in instructions.sf30_blocks:
            if block.lower() not in done:
                need(f"sf30_block:{number}:{block}", f"SF-30 Block {block} for amendment {number}")

    if not draft.signed:
        need("block_30a", "Signature of offeror (Block 30a)")
    if _blank(draft.signatory_name) or _blank(draft.signatory_title):
        need("block_30b", "Name and title of signer (Block 30b)")
    if draft.signed_date is None:
        need("block_30c", "Date signed (Block 30c)")

    done_blocks = {b.lower() for b in draft.completed_blocks}
    covered = {"12", "17", "17a", "17b", "18a", "23", "24", "30", "30a", "30b", "30c"}
    for block in instructions.sf1449_blocks:
        if block.lower() not in covered and block.lower() not in done_blocks:
            need(f"block_{block}", f"SF-1449 Block {block} (required by the solicitation)")

    if not draft.submitted_on_sf1449 and not (
        draft.agreement_statement and _AGREEMENT.search(draft.agreement_statement)
    ):
        need(
            "agreement_statement",
            "Not on the SF-1449: state agreement with all terms, conditions and provisions",
        )

    included = set(draft.included_items)
    for item in instructions.extra_items:
        if item.key not in included:
            need(item.key, item.description)
    return missing


def draft_quote(
    instructions: QuoteInstructions,
    llc: LLCSnapshot,
    decision: ComplianceDecision,
    *,
    prices: list[ClinPrice],
    offeror_address: str,
    offeror_email: str | None = None,
    offeror_phone: str | None = None,
    discount_terms: str | None = None,
    remit_to_address: str | None = None,
    submitted_on_sf1449: bool = True,
) -> QuoteDraft:
    """Pre-fill a quote from the LLC record and the prices you supply.

    Requires an eligible :class:`ComplianceDecision` for this solicitation (the
    GovCon gate fails closed). Leaves amendment acknowledgments, reps-and-certs
    confirmation and the signature to the user.

    Raises:
        ComplianceViolationError: The gate did not clear this solicitation.
    """
    sol = instructions.solicitation_number or ""
    if not decision.eligible or _norm(decision.solicitation_id) != _norm(sol):
        raise ComplianceViolationError(
            sol or "*",
            decision.reasons or ["no eligible compliance decision for this solicitation"],
        )
    clins = []
    for p in prices:
        amount = p.amount
        if amount is None and p.quantity is not None and p.unit_price is not None:
            amount = p.quantity * p.unit_price
        clins.append(p.model_copy(update={"amount": amount}))
    agreement = None
    if not submitted_on_sf1449:
        agreement = (
            f"{llc.entity_name} agrees to all terms, conditions and provisions of "
            f"solicitation {sol}, including all amendments. [Review before signing; state "
            "any exceptions here.]"
        )
    return QuoteDraft(
        solicitation_number=sol,
        offeror_name=llc.entity_name,
        offeror_address=offeror_address,
        offeror_email=offeror_email,
        offeror_phone=offeror_phone,
        cage_code=llc.cage_code,
        uei=llc.uei,
        clins=clins,
        discount_terms=discount_terms,
        remit_to_address=remit_to_address,
        remit_to_same_as_offeror=remit_to_address is None,
        submitted_on_sf1449=submitted_on_sf1449,
        agreement_statement=agreement,
    )


def render_quote_markdown(draft: QuoteDraft, missing: Sequence[MissingItem] = ()) -> str:
    """Readable quote summary, with outstanding items at the top."""
    remit = "same as offeror" if draft.remit_to_same_as_offeror else draft.remit_to_address
    lines = [f"# Quote: solicitation {draft.solicitation_number or '(missing)'}", ""]
    if missing:
        lines += ["## Still missing", "", *(f"- [ ] {m.description}" for m in missing), ""]
    lines += [
        "## Offeror (Block 17a)",
        "",
        f"{draft.offeror_name or ''}  ",
        f"{draft.offeror_address or ''}  ",
        f"CAGE: {draft.cage_code or '-'} | UEI: {draft.uei or '-'}",
        "",
        f"Remit to: {remit}",
        f"Discount terms (Block 12): {draft.discount_terms or '-'}",
        "",
        "## Schedule (Blocks 19-24)",
        "",
        "| CLIN | Description | Qty | Unit | Unit price | Amount |",
        "|---|---|---|---|---|---|",
    ]
    for c in draft.clins:
        lines.append(
            f"| {c.clin} | {c.description} | {c.quantity or ''} | {c.unit or ''} "
            f"| {c.unit_price or ''} | {c.amount or ''} |"
        )
    total = sum((c.amount or Decimal(0) for c in draft.clins), Decimal(0))
    lines += ["", f"Total: {total}", ""]
    if draft.amendment_acks:
        lines += ["## Amendments acknowledged", ""]
        lines += [f"- {a.number} ({a.dated or 'date?'})" for a in draft.amendment_acks]
        lines.append("")
    if draft.agreement_statement:
        lines += ["## Statement of agreement", "", draft.agreement_statement, ""]
    return "\n".join(lines)
