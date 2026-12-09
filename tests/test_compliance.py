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
from chimera.core.errors import ComplianceViolationError

TODAY = date(2026, 12, 9)


def creds(**overrides: object) -> ComplianceCredentials:
    base: dict[str, object] = {
        "entity_name": "Example LLC",
        "uei": "ABCDEF123456",
        "cage_code": "1AB23",
        "sam_expiration_date": TODAY + timedelta(days=200),
        "naics_codes": frozenset({"541511", "541519"}),
        "credentials": {},
        "verified_set_asides": frozenset(),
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
        req(set_aside="SDVOSB"), creds(verified_set_asides=["sdvosb"]), today=TODAY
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
    assert len(decision.reasons) == 3


def test_ensure_eligible_raises() -> None:
    with pytest.raises(ComplianceViolationError) as info:
        ensure_eligible(req(required_clearance="Secret"), creds(), today=TODAY)
    assert info.value.solicitation_id == "SOL-1"


def test_parse_clearance_aliases() -> None:
    assert parse_clearance("TS") is ClearanceLevel.TOP_SECRET
    assert parse_clearance("Top Secret/SCI") is ClearanceLevel.TS_SCI
    assert parse_clearance("unknown") is None
