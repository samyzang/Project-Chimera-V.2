"""Checklists of what only the human may do, per action kind.

Basis: ``entities_and_formation.md`` s.8 and ``banking_and_money_movement.md``
s.2 and s.6. Chimera prepares everything else. It never signs, attests or
certifies, never scripts the IRS EIN tool or SAM.gov, and never makes a size or
socio-economic representation. A step is marked done only when the human
confirms it through ``POST /entities/actions/{id}/steps/{step_id}/confirm``.
"""

from __future__ import annotations

from typing import Any

from chimera.entities.enums import EntityActionKind


def _form(ctx: dict[str, Any]) -> list[str]:
    steps = [
        "Review the filing packet and the draft operating agreement (drafts: have them "
        "reviewed before signing).",
        f"Sign the articles of organization for {ctx['name']} as organizer and member, or give "
        "your e-consent in the provider's portal. Chimera does not sign.",
        "Sign the operating agreement as the sole member.",
    ]
    if ctx.get("provider") == "manual":
        steps.append(
            f"File the articles with the {ctx['state']} Secretary of State (or any provider) "
            "and pay the state fee; keep the filing receipt."
        )
    else:
        steps.append(
            "Answer any request for information or signature from the provider in its portal "
            "(Chimera never sends your SSN; give it to the provider or IRS directly)."
        )
    steps.append(f"Confirm that {ctx['state']} approved the filing and {ctx['name']} is formed.")
    return steps


def _ein(ctx: dict[str, Any]) -> list[str]:
    return [
        f"As the responsible party, apply for {ctx['name']}'s EIN yourself on irs.gov (free; "
        "one EIN per responsible party per day; one session), or sign a third-party designee "
        "authorization for a provider. Chimera never uses the IRS tool for you.",
        "Record the EIN in Chimera (POST /entities/{id}/ein) and verify it against the IRS "
        "confirmation letter (CP 575).",
        "File the CP 575 letter with the entity's records.",
    ]


def _tax_election(ctx: dict[str, Any]) -> list[str]:
    return [
        "Decide with a tax adviser whether to elect (an S-corp must pay you reasonable "
        "compensation through payroll).",
        "Sign and file Form 2553 (every shareholder signs) or Form 8832 yourself; Form 2553 is "
        "generally due within 2 months and 15 days of the start of the tax year.",
        "Confirm the IRS acceptance letter.",
    ]


def _bank(ctx: dict[str, Any]) -> list[str]:
    return [
        f"Open {ctx['name']}'s own account in the bank's app and complete KYC/KYB yourself: "
        "your ID, any liveness check, and the beneficial-ownership certification "
        "(31 CFR 1010.230).",
        "Review the expected-activity answers Chimera drafted, correct them, and submit them "
        "yourself.",
        "Create the API token yourself in the bank: read-only for sync; for transfers a Custom "
        "token with no recipient-management scope and an IP allowlist. Put it in the "
        "environment variable you name in Chimera; never paste it anywhere else.",
        "Create any payees yourself in the bank's app, verifying bank details by phone from a "
        "number you already trust.",
        "Register the account in Chimera (POST /treasury/accounts) and verify it.",
    ]


def _sam(ctx: dict[str, Any]) -> list[str]:
    return [
        "Sign in with your own Login.gov account and act as the entity administrator in "
        "SAM.gov. Chimera never uses SAM.gov for you.",
        f"Enter {ctx['name']}'s registration yourself, with its legal name and address exactly "
        "as the IRS has them.",
        "Make every representation and certification yourself. Size must reflect every entity "
        "you control (see GET /entities/size/aggregate); a new entity claims no certification, "
        "set-aside, past performance or clearance of another entity.",
        "Send the notarized entity administrator letter if SAM asks for it.",
        "Enter the verified UEI, CAGE code and expiration in Chimera (POST /llc-profiles) and "
        "link the profile to the entity.",
    ]


def _qualify(ctx: dict[str, Any]) -> list[str]:
    return [
        "Review the foreign registration packet.",
        f"Sign the application for authority in {ctx['state']} as member; order a certificate "
        "of good standing from the formation state if it is required.",
        f"File it with {ctx['state']} and pay the fee (or approve the provider's order).",
        f"Appoint a registered agent in {ctx['state']}.",
        f"Confirm that {ctx['state']} accepted the registration.",
    ]


def _dba(ctx: dict[str, Any]) -> list[str]:
    return [
        "Check that the assumed name is available with the state or county.",
        "Sign and file the assumed-name registration; publish it if the place requires.",
        "Confirm the registration.",
    ]


def _annual(ctx: dict[str, Any]) -> list[str]:
    filing = ctx.get("filing") or "annual report"
    return [
        f"Review the prepared data for the {filing} (officers, addresses).",
        f"Attest and file the {filing} yourself and pay the fee; it contains attestations "
        "Chimera cannot make.",
        "Confirm it was accepted.",
    ]


def _agent(ctx: dict[str, Any]) -> list[str]:
    return [
        f"Choose or renew {ctx['name']}'s registered agent and approve the cost.",
        "Sign the agent's appointment or consent if required.",
        "Confirm the agent is on file with the state.",
    ]


def _dissolve(ctx: dict[str, Any]) -> list[str]:
    return [
        f"Confirm {ctx['name']} has no open contracts, invoices, SAM registration or balances.",
        "Sign the articles of dissolution or cancellation as member.",
        "File them, pay any fee, and file the final tax returns.",
        "Close the bank account yourself and withdraw the SAM registration.",
    ]


_BUILDERS = {
    EntityActionKind.FORM: _form,
    EntityActionKind.EIN: _ein,
    EntityActionKind.TAX_ELECTION: _tax_election,
    EntityActionKind.OPEN_BANK_ACCOUNT: _bank,
    EntityActionKind.SAM_REGISTRATION: _sam,
    EntityActionKind.FOREIGN_QUALIFY: _qualify,
    EntityActionKind.DBA: _dba,
    EntityActionKind.ANNUAL_REPORT: _annual,
    EntityActionKind.REGISTERED_AGENT: _agent,
    EntityActionKind.DISSOLVE: _dissolve,
}


def steps_for(
    kind: EntityActionKind,
    *,
    name: str,
    state: str | None = None,
    provider: str = "manual",
    filing: str | None = None,
) -> list[dict[str, Any]]:
    """A fresh checklist of ``{id, text, done_at, done_by}`` for one action."""
    ctx = {"name": name, "state": state or "the state", "provider": provider, "filing": filing}
    return [
        {"id": f"{kind.value.lower()}-{i}", "text": text, "done_at": None, "done_by": None}
        for i, text in enumerate(_BUILDERS[kind](ctx), start=1)
    ]


def all_done(steps: list[dict[str, Any]]) -> bool:
    return all(step.get("done_at") for step in steps)
