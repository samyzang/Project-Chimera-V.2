"""SBA size check, the packaged size table, and the clearance / set-aside text scans."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from chimera.acquisition.compliance import (
    ComplianceCredentials,
    SolicitationRequirements,
    evaluate_eligibility,
)
from chimera.acquisition.govcon_scan import (
    find_personnel_clearance,
    find_set_asides,
    scan_solicitation,
)
from chimera.acquisition.size_standards import (
    SIZE_KEY,
    SizeFigures,
    SizeStandardTable,
    check_size,
    load_size_standards,
)
from chimera.acquisition.sources import Attachment
from chimera.db.models import LLCComplianceProfile

TODAY = date(2026, 12, 9)


def table(**overrides: Any) -> SizeStandardTable:
    base: dict[str, Any] = {
        "regulation": "13 CFR 121.201",
        "effective": date(2023, 3, 17),
        "source_url": "https://example.test/table.xlsx",
        "landing_page": "https://example.test/",
        "source_sha256": "0" * 64,
        "verified_current_on": TODAY,
        "footnotes": {"9": "Leasing footnote."},
        "standards": {
            "541511": {"description": "Programming", "receipts_millions": "34"},
            "311111": {"description": "Dog food", "employees": 1000},
            "541519": {
                "description": "Other computer services",
                "receipts_millions": "34",
                "exceptions": [{"label": "Exception 1", "description": "ITVAR", "employees": 150}],
            },
            "541330": {
                "description": "Engineering",
                "receipts_millions": "25.5",
                "exceptions": [
                    {"label": "Exception 1", "description": "Military", "receipts_millions": "47"}
                ],
            },
            "531110": {"description": "Lessors", "receipts_millions": "34", "footnotes": ["9"]},
            "522110": {"description": "Banking", "assets_millions": "850"},
        },
    }
    base.update(overrides)
    return SizeStandardTable.model_validate(base)


def figures(**overrides: Any) -> SizeFigures:
    base: dict[str, Any] = {"average_annual_receipts_usd": "2500000", "verified": True}
    base.update(overrides)
    return SizeFigures.model_validate(base)


def check(naics: str | None, size: SizeFigures | None, **kw: Any) -> Any:
    return check_size(
        program=kw.pop("program", "SMALL_BUSINESS"),
        naics=naics,
        figures=size,
        on=kw.pop("on", TODAY),
        table=kw.pop("tbl", table()),
        **kw,
    )


# --- packaged table -----------------------------------------------------------------


def test_packaged_table_is_the_official_march_2023_table() -> None:
    t = load_size_standards()
    assert t.regulation == "13 CFR 121.201"
    assert t.effective == date(2023, 3, 17)
    assert t.source_url.startswith("https://data.sba.gov/")
    assert len(t.standards) == 978
    assert t.standards["541511"].receipts_millions == Decimal("34")
    assert t.standards["541330"].receipts_millions == Decimal("25.5")
    assert t.standards["541519"].exceptions[0].employees == 150
    assert t.standards["522110"].assets_millions == Decimal("850")
    every = [s for s in t.standards.values()] + [
        x for s in t.standards.values() for x in s.exceptions
    ]
    for s in every:  # exactly one measure per standard
        measures = (s.receipts_millions, s.employees, s.assets_millions)
        assert sum(m is not None for m in measures) == 1, s
        assert all(f in t.footnotes for f in s.footnotes)


# --- check_size ---------------------------------------------------------------------


def test_small_llc_passes_and_the_limit_is_inclusive() -> None:
    assert check("541511", figures()).passed
    assert check("541511", figures(average_annual_receipts_usd="34000000")).passed
    assert check("311111", figures(average_employees="1000")).passed


@pytest.mark.parametrize("naics", [None, "", "999999"])
def test_unknown_naics_blocks(naics: str | None) -> None:
    result = check(naics, figures())
    assert result.reasons and not result.passed


@pytest.mark.parametrize(
    "size",
    [
        None,
        figures(verified=False),
        figures(expires=TODAY - timedelta(days=1)),
        figures(average_annual_receipts_usd=None, average_employees="3"),
    ],
)
def test_unverified_size_figures_block(size: SizeFigures | None) -> None:
    result = check("541511", size)
    assert not result.passed
    assert "average annual receipts are not verified" in result.reasons[0]


def test_unverified_employee_count_blocks() -> None:
    result = check("311111", figures())  # receipts only; the standard counts employees
    assert "average employee count is not verified" in result.reasons[0]


def test_llc_over_the_size_standard_blocks() -> None:
    result = check("541511", figures(average_annual_receipts_usd="34000001"))
    assert result.reasons == [
        "SMALL_BUSINESS set-aside, NAICS 541511 ($34 million average annual receipts): "
        "the LLC exceeds the size standard"
    ]
    assert not check("311111", figures(average_employees="1001")).passed


def test_standard_missing_on_the_offer_date_blocks() -> None:
    result = check("541511", figures(), on=date(2023, 3, 16))
    assert result.reasons and "no SBA size standard on record" in result.reasons[0]


def test_exceptions_footnotes_and_assets_go_to_manual_review() -> None:
    # Small under the $34M base, but the ITVAR exception counts employees (unverified).
    itvar = check("541519", figures())
    assert itvar.manual_review and not itvar.reasons
    # Over the $25.5M base, small only under the $47M exception.
    over_base = check("541330", figures(average_annual_receipts_usd="30000000"))
    assert over_base.manual_review and not over_base.reasons
    # Over every variant: blocked.
    assert check("541330", figures(average_annual_receipts_usd="50000000")).reasons
    footnote = check("531110", figures())
    assert footnote.manual_review and "footnote 9" in footnote.flags[0]
    assets = check("522110", figures())
    assert assets.manual_review and not assets.passed


def test_stale_table_goes_to_manual_review() -> None:
    old = table(verified_current_on=TODAY - timedelta(days=181))
    result = check("541511", figures(), tbl=old, table_max_age_days=180)
    assert result.manual_review and not result.passed
    assert check("541511", figures(), tbl=old, table_max_age_days=365).passed


def test_programs_without_a_size_rule_are_not_size_checked() -> None:
    assert check(None, None, program="LAS").passed
    # A program name the code does not recognize is still size-checked (fails closed).
    assert not check("541511", None, program="8(A)").passed


# --- gate integration -------------------------------------------------------------------


def creds(**overrides: Any) -> ComplianceCredentials:
    base: dict[str, Any] = {
        "entity_name": "Example LLC",
        "uei": "ABCDEF123456",
        "cage_code": "1AB23",
        "sam_expiration_date": TODAY + timedelta(days=200),
        "naics_codes": frozenset({"541511", "541519"}),
        "verified_set_asides": ["SMALL_BUSINESS", "WOSB"],
        "sam_status": {"registration_active": True, "active_exclusion": False, "checked_on": TODAY},
        "size": {"average_annual_receipts_usd": "2500000", "verified": True},
    }
    base.update(overrides)
    return ComplianceCredentials.model_validate(base)


def req(**overrides: Any) -> SolicitationRequirements:
    base: dict[str, Any] = {
        "solicitation_id": "SOL-1",
        "naics_code": "541511",
        "set_aside": "SMALL_BUSINESS",
    }
    base.update(overrides)
    return SolicitationRequirements.model_validate(base)


def test_gate_passes_a_verified_small_llc() -> None:
    assert evaluate_eligibility(req(), creds(), today=TODAY).eligible


def test_gate_blocks_unknown_naics_unverified_size_and_oversize() -> None:
    unknown = evaluate_eligibility(req(naics_code=None), creds(), today=TODAY)
    assert not unknown.eligible
    assert any("NAICS code is unknown" in r for r in unknown.reasons)
    unverified = evaluate_eligibility(req(), creds(size=None), today=TODAY)
    assert not unverified.eligible
    oversize = evaluate_eligibility(
        req(),
        creds(size={"average_annual_receipts_usd": "90000000", "verified": True}),
        today=TODAY,
    )
    assert not oversize.eligible
    assert any("exceeds the size standard" in r for r in oversize.reasons)


def test_gate_holds_size_exceptions_for_review() -> None:
    decision = evaluate_eligibility(req(naics_code="541519"), creds(), today=TODAY)
    assert not decision.eligible and decision.manual_review and not decision.reasons


def test_size_figures_load_from_the_profile() -> None:
    profile = LLCComplianceProfile(
        entity_name="Example LLC",
        uei="ABCDEF123456",
        cage_code="1AB23",
        sam_expiration_date=TODAY + timedelta(days=200),
        naics_codes=["541511"],
        verified_set_asides=["SMALL_BUSINESS"],
        active_clearances={
            SIZE_KEY: {"average_annual_receipts_usd": "1000000", "verified": True},
            "SECRET": {"verified": True},
        },
    )
    loaded = ComplianceCredentials.from_profile(profile)
    assert loaded.size is not None and loaded.size.is_valid_on(TODAY)
    assert SIZE_KEY not in loaded.credentials
    profile.active_clearances = {SIZE_KEY: {"average_annual_receipts_usd": "lots"}}
    assert ComplianceCredentials.from_profile(profile).size is None  # malformed: unverified


# --- deterministic scans --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Personnel must hold an active Secret clearance.", "Secret"),
        ("Key personnel require TS/SCI.", "TS/SCI"),
        ("Top Secret/SCI eligibility is required.", "TS/SCI"),
        ("clearance at the Top Secret level", "Top Secret"),
        ("Secret-level clearance; some staff need a Top Secret clearance", "Top Secret"),
        ("This is a Public Trust position.", "Public Trust"),
        ("The offeror must hold a Top Secret facility clearance.", None),  # FCL check's job
        ("No security clearance is required.", None),
    ],
)
def test_personnel_clearance_scan(text: str, level: str | None) -> None:
    assert find_personnel_clearance(text) == level


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Total Small Business Set-Aside (FAR 19.5)", ["SMALL_BUSINESS"]),
        ("Women-Owned Small Business (WOSB) Program Set-Aside (FAR 19.15)", ["WOSB"]),
        ("Economically Disadvantaged WOSB (EDWOSB) Program Set-Aside", ["EDWOSB"]),
        ("set aside exclusively for HUBZone small business concerns", ["HUBZONE"]),
        ("Service-Disabled Veteran-Owned Small Business (SDVOSB) Set-Aside", ["SDVOSB"]),
        ("This is an 8(a) sole source award.", ["8A"]),
        # A clause list names every set-aside clause whether or not it applies.
        ("(i) 52.219-6, Notice of Total Small Business Set-Aside (NOV 2020)", []),
        ("Full and open competition; small businesses are encouraged to respond.", []),
    ],
)
def test_set_aside_scan(text: str, found: list[str]) -> None:
    assert find_set_asides(text) == (found, [])


def test_negated_set_aside_goes_to_manual_review() -> None:
    scan = scan_solicitation("This acquisition is not a small business set-aside.")
    assert scan.set_asides == [] and scan.ambiguous_set_asides
    decision = evaluate_eligibility(req(set_aside=None), creds(), today=TODAY, scan=scan)
    assert not decision.eligible and decision.manual_review
    assert decision.flags[0].startswith("set-aside language to confirm")


def test_clearance_in_text_blocks_even_when_extraction_missed_it() -> None:
    scan = scan_solicitation("Description.", [])
    assert scan.personnel_clearance is None
    attachment = Attachment(name="SOW.pdf", text="All staff need an active Secret clearance.")
    scan = scan_solicitation("Data work.", [attachment])
    decision = evaluate_eligibility(req(), creds(), today=TODAY, scan=scan)
    assert "requires SECRET clearance; verified: none" in decision.reasons
    held = creds(credentials={"SECRET": {"verified": True}})
    assert evaluate_eligibility(req(), held, today=TODAY, scan=scan).eligible
