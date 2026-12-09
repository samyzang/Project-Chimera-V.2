from datetime import date, timedelta

import pytest

from chimera.acquisition.compliance import (
    ClearanceLevel,
    ComplianceCredentials,
    SolicitationRequirements,
    ensure_eligible,
    evaluate_eligibility,
    parse_clearance,
)
from chimera.acquisition.govcon_scan import scan_solicitation
from chimera.acquisition.sources import Attachment
from chimera.core.errors import ComplianceViolationError

TODAY = date(2026, 12, 9)
# Verified size figures well under the $34M standard for NAICS 541511.
SMALL = {"average_annual_receipts_usd": "2500000", "verified": True}


def creds(**overrides: object) -> ComplianceCredentials:
    base: dict[str, object] = {
        "entity_name": "Example LLC",
        "uei": "ABCDEF123456",
        "cage_code": "1AB23",
        "sam_expiration_date": TODAY + timedelta(days=200),
        "naics_codes": frozenset({"541511", "541519"}),
        "credentials": {},
        "verified_set_asides": frozenset(),
        # Verified SAM status with no exclusion; tests of that check override it.
        "sam_status": {"registration_active": True, "active_exclusion": False, "checked_on": TODAY},
    }
    base.update(overrides)
    return ComplianceCredentials.model_validate(base)


def req(**overrides: object) -> SolicitationRequirements:
    base: dict[str, object] = {"solicitation_id": "SOL-1", "naics_code": "541511"}
    base.update(overrides)
    return SolicitationRequirements.model_validate(base)


def test_eligible_when_everything_matches() -> None:
    decision = evaluate_eligibility(req(), creds(), today=TODAY)
    assert decision.eligible
    assert decision.reasons == []


def test_unregistered_naics_is_rejected() -> None:
    decision = evaluate_eligibility(req(naics_code="236220"), creds(), today=TODAY)
    assert not decision.eligible
    assert "NAICS 236220" in decision.reasons[0]


def test_expired_sam_registration_is_rejected() -> None:
    decision = evaluate_eligibility(
        req(), creds(sam_expiration_date=TODAY - timedelta(days=1)), today=TODAY
    )
    assert not decision.eligible


def test_sam_must_be_valid_at_response_deadline() -> None:
    decision = evaluate_eligibility(
        req(response_deadline=TODAY + timedelta(days=30)),
        creds(sam_expiration_date=TODAY + timedelta(days=10)),
        today=TODAY,
    )
    assert not decision.eligible


@pytest.mark.parametrize(
    ("held", "needed", "eligible"),
    [
        ({}, "Secret", False),
        ({"SECRET": {"verified": False}}, "Secret", False),
        ({"SECRET": {"verified": True}}, "Secret", True),
        ({"TOP_SECRET": {"verified": True}}, "Secret", True),
        ({"SECRET": {"verified": True}}, "TS/SCI", False),
        ({"SECRET": {"verified": True, "expires": "2026-12-01"}}, "Secret", False),
        ({"Public Trust": {"verified": True}}, "public-trust", True),
    ],
)
def test_clearance_levels(held: dict[str, object], needed: str, eligible: bool) -> None:
    decision = evaluate_eligibility(
        req(required_clearance=needed), creds(credentials=held), today=TODAY
    )
    assert decision.eligible is eligible


def test_unknown_clearance_name_requires_exact_verified_record() -> None:
    assert not evaluate_eligibility(req(required_clearance="DOE Q"), creds(), today=TODAY).eligible
    assert evaluate_eligibility(
        req(required_clearance="DOE Q"),
        creds(credentials={"DOE_Q": {"verified": True}}),
        today=TODAY,
    ).eligible


def test_unverified_set_aside_is_rejected() -> None:
    assert not evaluate_eligibility(req(set_aside="8A"), creds(), today=TODAY).eligible
    assert evaluate_eligibility(
        req(set_aside="SDVOSB"),
        creds(verified_set_asides=["sdvosb"], size=SMALL),
        today=TODAY,
    ).eligible


def test_certifications_must_be_verified() -> None:
    assert not evaluate_eligibility(
        req(required_certifications=["CMMC-L2"]), creds(), today=TODAY
    ).eligible
    assert evaluate_eligibility(
        req(required_certifications=["CMMC-L2"]),
        creds(credentials={"cmmc_l2": {"verified": True}}),
        today=TODAY,
    ).eligible


def test_unclear_requirements_fail_closed() -> None:
    decision = evaluate_eligibility(req(requirements_unclear=True), creds(), today=TODAY)
    assert not decision.eligible


def test_every_failure_is_reported() -> None:
    decision = evaluate_eligibility(
        req(naics_code="999999", required_clearance="Secret", set_aside="WOSB"),
        creds(),
        today=TODAY,
    )
    # NAICS not registered, clearance, set-aside not verified, no size standard for 999999.
    assert len(decision.reasons) == 4


def test_ensure_eligible_raises() -> None:
    with pytest.raises(ComplianceViolationError) as info:
        ensure_eligible(req(required_clearance="Secret"), creds(), today=TODAY)
    assert info.value.solicitation_id == "SOL-1"


def test_parse_clearance_aliases() -> None:
    assert parse_clearance("TS") is ClearanceLevel.TOP_SECRET
    assert parse_clearance("Top Secret/SCI") is ClearanceLevel.TS_SCI
    assert parse_clearance("unknown") is None


# --- Extended gate: SAM status/exclusions, FCL, CMMC/SPRS, text scan -----------


def test_unknown_sam_status_fails_closed() -> None:
    decision = evaluate_eligibility(req(), creds(sam_status=None), today=TODAY)
    assert not decision.eligible
    assert "not verified" in decision.reasons[0]


@pytest.mark.parametrize(
    ("status", "fragment"),
    [
        ({"registration_active": False, "active_exclusion": False}, "not active"),
        ({"registration_active": True, "active_exclusion": True}, "active exclusion"),
    ],
)
def test_inactive_or_excluded_entity_is_rejected(status: dict[str, object], fragment: str) -> None:
    decision = evaluate_eligibility(
        req(), creds(sam_status={**status, "checked_on": TODAY}), today=TODAY
    )
    assert not decision.eligible
    assert any(fragment in r for r in decision.reasons)


def test_stale_exclusion_check_is_rejected() -> None:
    stale = {
        "registration_active": True,
        "active_exclusion": False,
        "checked_on": TODAY - timedelta(days=31),
    }
    assert not evaluate_eligibility(req(), creds(sam_status=stale), today=TODAY).eligible
    assert evaluate_eligibility(
        req(), creds(sam_status=stale), today=TODAY, exclusion_max_age_days=60
    ).eligible


def test_from_profile_reads_sam_status_from_clearances_json() -> None:
    from chimera.db.models import LLCComplianceProfile

    def profile(clearances: dict[str, object]) -> LLCComplianceProfile:
        return LLCComplianceProfile(
            entity_name="Example LLC",
            uei="ABCDEF123456",
            cage_code="1AB23",
            sam_expiration_date=TODAY + timedelta(days=200),
            naics_codes=["541511"],
            verified_set_asides=[],
            active_clearances=clearances,
        )

    c = ComplianceCredentials.from_profile(
        profile(
            {
                "SAM_ENTITY_STATUS": {
                    "registration_active": True,
                    "active_exclusion": False,
                    "checked_on": TODAY.isoformat(),
                },
                "FCL_SECRET": {"verified": True},
            }
        )
    )
    assert c.sam_status is not None and c.sam_status.registration_active
    assert "SAM_ENTITY_STATUS" not in c.credentials
    broken = profile({"SAM_ENTITY_STATUS": {"registration_active": "maybe"}})
    assert ComplianceCredentials.from_profile(broken).sam_status is None


@pytest.mark.parametrize(
    ("held", "level", "eligible"),
    [
        ({}, None, False),
        ({}, "Secret", False),
        ({"SECRET": {"verified": True}}, "Secret", False),  # personnel clearance is not an FCL
        ({"FCL_SECRET": {"verified": False}}, "Secret", False),
        ({"FCL_SECRET": {"verified": True}}, "Secret", True),
        ({"FCL_SECRET": {"verified": True}}, "Top Secret", False),
        ({"FCL_TOP_SECRET": {"verified": True}}, "Secret", True),
        ({"FCL_TOP_SECRET": {"verified": True}}, None, False),  # undetermined level
    ],
)
def test_facility_clearance_is_a_hard_stop(
    held: dict[str, object], level: str | None, eligible: bool
) -> None:
    decision = evaluate_eligibility(
        req(facility_clearance_required=True, facility_clearance_level=level),
        creds(credentials=held),
        today=TODAY,
    )
    assert decision.eligible is eligible
    if not eligible:
        assert decision.reasons[0].startswith("HARD STOP")


SPRS = {"SPRS": {"verified": True, "expires": "2027-06-01"}}


@pytest.mark.parametrize(
    ("held", "level", "c3pao", "eligible", "manual"),
    [
        ({}, 1, False, False, False),
        ({"CMMC_L1_SELF": {"verified": True}}, 1, False, False, False),  # SPRS missing
        ({**SPRS, "CMMC_L1_SELF": {"verified": True}}, 1, False, True, False),
        ({**SPRS, "CMMC_L1_SELF": {"verified": True}}, 2, False, False, False),
        ({**SPRS, "CMMC_L2_SELF": {"verified": True}}, 2, False, True, False),
        ({**SPRS, "CMMC_L2_C3PAO": {"verified": True}}, 2, True, True, False),
        ({**SPRS, "CMMC_L2_SELF": {"verified": True}}, 2, True, False, True),
        ({**SPRS}, 2, True, False, False),
        ({**SPRS, "CMMC_L2_C3PAO": {"verified": True}}, 3, False, False, False),
    ],
)
def test_cmmc_levels(
    held: dict[str, object], level: int, c3pao: bool, eligible: bool, manual: bool
) -> None:
    decision = evaluate_eligibility(
        req(cmmc_level=level, cmmc_c3pao=c3pao), creds(credentials=held), today=TODAY
    )
    assert decision.eligible is eligible
    assert decision.manual_review is manual


def test_c3pao_requirement_is_flagged_not_silently_passed_or_dropped() -> None:
    held = {**SPRS, "CMMC_L2_SELF": {"verified": True}}
    decision = evaluate_eligibility(
        req(cmmc_level=2, cmmc_c3pao=True), creds(credentials=held), today=TODAY
    )
    assert not decision.eligible
    assert decision.manual_review
    assert decision.reasons == []
    assert "Phase II suspended since 2026-07-13" in decision.flags[0]
    assert "contracting officer" in decision.flags[0]
    with pytest.raises(ComplianceViolationError):
        ensure_eligible(req(cmmc_level=2, cmmc_c3pao=True), creds(credentials=held), today=TODAY)


def test_expired_sprs_affirmation_fails() -> None:
    held = {"SPRS": {"verified": True, "expires": "2026-12-01"}, "CMMC_L1_SELF": {"verified": True}}
    decision = evaluate_eligibility(req(cmmc_level=1), creds(credentials=held), today=TODAY)
    assert not decision.eligible
    assert "SPRS" in decision.reasons[0]


def test_scan_adds_requirements_the_llm_missed() -> None:
    scan = scan_solicitation(
        "The contractor shall possess a Secret facility clearance (FCL). "
        "DFARS 252.204-7021 applies: CMMC Level 2 self-assessment required."
    )
    assert scan.facility_clearance and scan.facility_clearance_level == "Secret"
    assert scan.dfars_7021 and scan.cmmc_level == 2 and not scan.cmmc_c3pao
    decision = evaluate_eligibility(req(), creds(), today=TODAY, scan=scan)
    assert not decision.eligible
    assert any(r.startswith("HARD STOP") for r in decision.reasons)
    assert any("CMMC Level 2" in r for r in decision.reasons)


def test_dfars_7021_without_a_level_fails_closed() -> None:
    scan = scan_solicitation("Clause 252.204-7021 is incorporated by reference.")
    decision = evaluate_eligibility(req(), creds(credentials=SPRS), today=TODAY, scan=scan)
    assert not decision.eligible
    assert any("could not be determined" in r for r in decision.reasons)


def test_ai_clauses_are_flagged_not_discarded() -> None:
    scan = scan_solicitation(
        "GSAR 552.239-7001 applies to this order. "
        "Offerors shall not use generative AI tools to prepare proposals. "
        "We value large language models research."
    )
    decision = evaluate_eligibility(req(), creds(), today=TODAY, scan=scan)
    assert decision.eligible
    assert any("552.239-7001" in f for f in decision.flags)
    assert any("shall not use generative AI" in f for f in decision.flags)
    assert len(decision.flags) == 2


@pytest.mark.parametrize(
    "text",
    [
        "CUI\nDrawing package for part 123",
        "CUI//SP-CTI",
        "Distribution: //SP-EXPT",
        "CONTROLLED UNCLASSIFIED INFORMATION",
        "Dissemination: FEDCON",
    ],
)
def test_cui_markings_quarantine(text: str) -> None:
    scan = scan_solicitation("Public synopsis.", [Attachment(name="att1.pdf", text=text)])
    assert scan.quarantined
    assert scan.cui_markings[0].startswith("att1.pdf: ")
    decision = evaluate_eligibility(req(), creds(), today=TODAY, scan=scan)
    assert decision.quarantined and decision.manual_review and not decision.eligible


def test_prose_about_cui_is_not_a_marking() -> None:
    scan = scan_solicitation(
        "The contractor must safeguard controlled unclassified information per DFARS 7012. "
        "Cuisine services are excluded."
    )
    assert not scan.quarantined
