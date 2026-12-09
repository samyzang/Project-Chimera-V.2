"""Document drafts rendered from ``string.Template`` Markdown in ``entities/templates/``.

These are document templates, not LLM prompts. Every rendered draft starts with
"DRAFT: have it reviewed before signing"; the human signs, Chimera never does.
"""

from __future__ import annotations

from datetime import date
from functools import cache
from pathlib import Path
from string import Template

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
DRAFT_BANNER = "DRAFT: have it reviewed before signing"


@cache
def _template(name: str) -> Template:
    return Template((TEMPLATES_DIR / f"{name}.md").read_text(encoding="utf-8"))


def render(name: str, **values: str) -> str:
    """Render a template; a missing value raises ``KeyError`` instead of leaving a gap."""
    text = _template(name).substitute(values)
    if DRAFT_BANNER not in text:
        raise ValueError(f"template {name} lacks the draft banner")
    return text


def operating_agreement(
    *,
    entity_name: str,
    formation_state: str,
    member_name: str,
    business_purpose: str,
    effective_date: date,
    initial_contribution: str = "to be decided by the member",
) -> str:
    return render(
        "operating_agreement_smllc",
        entity_name=entity_name,
        formation_state=formation_state,
        member_name=member_name,
        business_purpose=business_purpose,
        effective_date=effective_date.isoformat(),
        initial_contribution=initial_contribution,
    )


def intercompany_services_agreement(
    *,
    provider_name: str,
    provider_state: str,
    recipient_name: str,
    recipient_state: str,
    services: str,
    fee_basis: str,
    signer_name: str,
    effective_date: date,
    provider_type: str = "limited liability company",
    recipient_type: str = "limited liability company",
    invoice_frequency: str = "monthly",
    notice_days: int = 30,
) -> str:
    return render(
        "intercompany_services_agreement",
        provider_name=provider_name,
        provider_state=provider_state,
        provider_type=provider_type,
        recipient_name=recipient_name,
        recipient_state=recipient_state,
        recipient_type=recipient_type,
        services=services,
        fee_basis=fee_basis,
        signer_name=signer_name,
        effective_date=effective_date.isoformat(),
        invoice_frequency=invoice_frequency,
        notice_days=str(notice_days),
    )
