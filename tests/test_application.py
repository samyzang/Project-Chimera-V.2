"""Module 2: vault, grounded drafter, false-statement guard, formats, form filler, GovCon."""

from __future__ import annotations

import random
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from chimera.acquisition.compliance import ComplianceDecision
from chimera.application.capability import (
    LLCSnapshot,
    LLMCapabilityStatement,
    generate_capability_statement,
)
from chimera.application.drafter import (
    ApplicationDrafter,
    CoverLetterDraft,
    ExperienceHighlight,
    LLMApplicationDraft,
    OpportunityBrief,
    attach_draft,
)
from chimera.application.errors import (
    FalseStatementError,
    FormFillRefusedError,
    UngroundedClaimError,
    VaultError,
)
from chimera.application.form_filler import (
    AssistedFormFiller,
    ElementInfo,
    UserFillAction,
    check_domain,
    detect_captcha,
    guard_click,
    human_delays,
    is_submit_control,
    map_field,
    plan_fill,
)
from chimera.application.formats import (
    RegionalFormat,
    choose_format,
    layout_resume,
    render_markdown,
)
from chimera.application.guard import Claim, find_false_statements
from chimera.application.policy import govcon_policy
from chimera.application.settings import ApplicationSettings
from chimera.application.sf1449 import (
    AddendumItems,
    AmendmentAck,
    ChecklistItem,
    ClinPrice,
    QuoteDraft,
    draft_quote,
    extract_addendum_items,
    parse_solicitation,
    validate_quote,
)
from chimera.application.vault import ProfessionalHistory, load_vault
from chimera.core.config import PROJECT_ROOT, Settings
from chimera.core.enums import AIUsePolicy, ApplicationStatus, DataClass, EmploymentType
from chimera.core.errors import ComplianceViolationError, DataPolicyError
from chimera.core.policy import EngagementPolicy, LLMRoute, require_llm_route_allowed
from chimera.core.prompts import PromptLoader
from chimera.db.models import ApplicationLog

FIXTURES = Path(__file__).parent / "fixtures" / "application"
T = TypeVar("T", bound=BaseModel)


class FakeLLM:
    """Returns a canned object and records every call; enforces policy like the real client."""

    def __init__(self, result: BaseModel, route: LLMRoute = LLMRoute.COMMERCIAL) -> None:
        self.result = result
        self.route = route
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        if policy is not None:
            require_llm_route_allowed(policy, self.route, tool="anthropic")
        self.calls.append({"system": system, "user": user, "schema": schema, "policy": policy})
        assert isinstance(self.result, schema)
        return self.result


@pytest.fixture
def vault() -> ProfessionalHistory:
    return load_vault(FIXTURES / "vault.json")


@pytest.fixture
def prompts() -> PromptLoader:
    return PromptLoader(PROJECT_ROOT / "prompts")


def c(text: str, *ids: str, denies: bool = False) -> Claim:
    return Claim(text=text, fact_ids=list(ids), denies_outside_work=denies)


def good_raw(**overrides: Any) -> LLMApplicationDraft:
    data: dict[str, Any] = {
        "summary": [
            c("QA automation engineer with Playwright depth.", "exp-acme", "skill-playwright")
        ],
        "experience": [
            ExperienceHighlight(
                experience_id="exp-acme",
                bullets=[c("Built a Playwright suite covering 400 flows.", "exp-acme-a1")],
            )
        ],
        "skill_ids": ["skill-playwright", "skill-python"],
        "cover_letter": CoverLetterDraft(
            opening="Your QA role matches the work I enjoy most.",
            body=[c("At Acme QA I built a 400-flow Playwright suite.", "exp-acme-a1")],
            closing="I would welcome a conversation.",
        ),
    }
    data.update(overrides)
    return LLMApplicationDraft(**data)


POSTING = OpportunityBrief(
    title="Senior QA Engineer",
    organization="Globex",
    location="Remote, USA",
    text="We need Playwright and Python.",
)

# --- vault -------------------------------------------------------------------


def test_vault_only_verified_facts(vault: ProfessionalHistory) -> None:
    facts = vault.verified_facts()
    assert "exp-acme" in facts and "exp-acme-a1" in facts
    assert "exp-acme-a2" not in facts  # unverified achievement
    assert "exp-ghost" not in facts  # unverified role (verified absent -> false)
    assert "exp-ghost-a1" not in facts  # plain-string achievement inherits role flag
    assert "experience-2" in facts and "experience-2-a1" in facts  # positional ids
    assert "skills-2" not in facts  # bare-string skill is unverified
    assert "Ghost" not in vault.facts_block()


def test_example_vault_loads() -> None:
    example = load_vault(PROJECT_ROOT / "vault" / "professional_history.example.json")
    assert example.verified_facts()
    assert "exp-example-corp-a2" not in example.verified_facts()


def test_vault_errors(tmp_path: Path) -> None:
    with pytest.raises(VaultError, match="no vault"):
        load_vault(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text(
        '{"identity": {"full_name": "x", "email": "y"}, "skills": [{"id": "a", '
        '"name": "A"}, {"id": "a", "name": "B"}]}'
    )
    with pytest.raises(VaultError, match="duplicate"):
        load_vault(bad)


# --- false-statement guard ---------------------------------------------------

FALSE_STATEMENTS = [
    "I have no other employment.",
    "I am not working elsewhere.",
    "This is my only job.",
    "I am available exclusively to your company.",
    "I don't have any other clients.",
    "I am not currently employed anywhere else.",
    "I will not take on any other work while employed here.",
    "I will be dedicated exclusively to this role.",
    "I have no outside business interests.",
]


@pytest.mark.parametrize("text", FALSE_STATEMENTS)
def test_guard_catches_denials_of_outside_work(text: str) -> None:
    assert find_false_statements([text]) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "I work well with other teams.",
        "I built the only test suite the team relied on.",
        "Available to start after a two-week notice period.",
    ],
)
def test_guard_allows_ordinary_text(text: str) -> None:
    assert find_false_statements([text]) == []


async def test_drafter_refuses_false_statement_in_closing(
    vault: ProfessionalHistory, prompts: PromptLoader
) -> None:
    raw = good_raw(
        cover_letter=CoverLetterDraft(
            opening="Hello.", body=[], closing="This would be my only job, so I am all yours."
        )
    )
    drafter = ApplicationDrafter(FakeLLM(raw), vault, prompts)
    with pytest.raises(FalseStatementError, match="only job"):
        await drafter.draft(POSTING)


async def test_drafter_refuses_model_flagged_statement(
    vault: ProfessionalHistory, prompts: PromptLoader
) -> None:
    raw = good_raw(summary=[c("Fully focused on one employer.", "exp-acme", denies=True)])
    with pytest.raises(FalseStatementError):
        await ApplicationDrafter(FakeLLM(raw), vault, prompts).draft(POSTING)


# --- grounding ---------------------------------------------------------------


@pytest.mark.parametrize(
    "claim",
    [
        c("Led a team of 40 engineers.", "exp-acme-a2"),  # unverified fact
        c("Expert in everything."),  # cites nothing
        c("Built the suite and led 40 people.", "exp-acme-a1", "exp-acme-a2"),  # partly unverified
        c("Kubernetes expert.", "made-up-id"),
    ],
)
async def test_drafter_rejects_ungrounded_claims(
    vault: ProfessionalHistory, prompts: PromptLoader, claim: Claim
) -> None:
    raw = good_raw(summary=[claim])
    with pytest.raises(UngroundedClaimError):
        await ApplicationDrafter(FakeLLM(raw), vault, prompts).draft(POSTING)


async def test_drafter_rejects_unverified_role_and_skill(
    vault: ProfessionalHistory, prompts: PromptLoader
) -> None:
    raw = good_raw(skill_ids=["skills-2"])
    with pytest.raises(UngroundedClaimError, match="skill"):
        await ApplicationDrafter(FakeLLM(raw), vault, prompts).draft(POSTING)
    raw = good_raw(experience=[ExperienceHighlight(experience_id="exp-ghost", bullets=[])])
    with pytest.raises(UngroundedClaimError, match="role"):
        await ApplicationDrafter(FakeLLM(raw), vault, prompts).draft(POSTING)


async def test_drafter_builds_grounded_draft(
    vault: ProfessionalHistory, prompts: PromptLoader, tmp_path: Path
) -> None:
    llm = FakeLLM(good_raw())
    draft = await ApplicationDrafter(llm, vault, prompts).draft(POSTING)
    call = llm.calls[0]
    assert call["policy"] is None  # public posting + user's own vault
    assert "[exp-acme-a1]" in call["user"] and "exp-acme-a2" not in call["user"]
    assert "Ghost Corp" not in call["user"]
    assert draft.format is RegionalFormat.US_RESUME
    md = draft.resume_markdown()
    assert "Acme QA" in md and "Data Co" in md and "Ghost Corp" not in md
    assert "40 engineers" not in md
    assert "1990" not in md and "me.jpg" not in md  # DOB / photo never rendered
    assert len(draft.resume_version) == 64
    paths = draft.write_files(tmp_path)
    assert all(p.exists() for p in paths.values())

    log = ApplicationLog(workload_id=uuid.uuid4(), status=ApplicationStatus.DRAFTING)
    attach_draft(log, draft)
    assert log.status is ApplicationStatus.AWAITING_REVIEW
    assert not log.user_verified_submission and log.submitted_at is None


async def test_govcon_opportunity_needs_policy(
    vault: ProfessionalHistory, prompts: PromptLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    gov = POSTING.model_copy(update={"employment_type": EmploymentType.GOVCON})
    monkeypatch.setenv("CHIMERA_GOVCON_AI_USE_POLICY", "UNKNOWN")
    from chimera.application import settings as app_settings

    app_settings.get_application_settings.cache_clear()
    llm = FakeLLM(good_raw())
    with pytest.raises(DataPolicyError):
        await ApplicationDrafter(llm, vault, prompts).draft(gov, govcon_entity_key="ABCDEFGHJKLM")
    assert llm.calls == []
    app_settings.get_application_settings.cache_clear()


# --- formats -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "language", "expected"),
    [
        ("Austin, TX, USA", "en", RegionalFormat.US_RESUME),
        ("Remote", "en", RegionalFormat.US_RESUME),
        (None, None, RegionalFormat.US_RESUME),
        ("London, United Kingdom", "en", RegionalFormat.UK_CV),
        ("Manchester, UK", "en", RegionalFormat.UK_CV),
        (None, "en-GB", RegionalFormat.UK_CV),
        ("Berlin, Germany", "de", RegionalFormat.EUROPASS_CV),
        ("Paris, FR", "fr", RegionalFormat.EUROPASS_CV),
        ("Remote - EU", "en", RegionalFormat.EUROPASS_CV),
        (None, "es", RegionalFormat.EUROPASS_CV),
        ("No relocation, US only", "en", RegionalFormat.US_RESUME),
    ],
)
def test_choose_format(location: str | None, language: str | None, expected: Any) -> None:
    assert choose_format(location, language) is expected


async def test_regional_layouts(vault: ProfessionalHistory, prompts: PromptLoader) -> None:
    draft = await ApplicationDrafter(FakeLLM(good_raw()), vault, prompts).draft(POSTING)
    us = render_markdown(layout_resume(draft.resume, RegionalFormat.US_RESUME))
    uk = render_markdown(layout_resume(draft.resume, RegionalFormat.UK_CV))
    eu = render_markdown(layout_resume(draft.resume, RegionalFormat.EUROPASS_CV))
    assert "## Experience" in us and "Jan 2022 \u2013 Present" in us
    assert "Curriculum Vitae" not in us
    assert "## Employment History" in uk and "January 2022" in uk and "References" in uk
    assert "## Work Experience" in eu and "01/2022 \u2013 Current" in eu
    assert "Mother tongue(s): English" in eu and "German: B2" in eu
    for text in (us, uk, eu):
        assert "birth" not in text.lower() and "photo" not in text.lower()


# --- form filler (pure logic, no browser) ------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/jobs/view/1",
        "https://linkedin.com/jobs",
        "https://uk.indeed.com/viewjob?jk=1",
        "https://wellfound.com/jobs/1",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs/1",
        "https://api.lever.co/v0/postings/acme/1",
        "file:///etc/passwd",
    ],
)
def test_domain_refused(url: str) -> None:
    with pytest.raises(FormFillRefusedError):
        check_domain(url)


def test_workday_needs_explicit_flag() -> None:
    url = "https://acme.wd5.myworkdayjobs.com/en-US/careers/job/1/apply"
    with pytest.raises(FormFillRefusedError, match="allow_workday"):
        check_domain(url)
    warnings = check_domain(url, allow_workday=True)
    assert warnings and "terms" in warnings[0]


def test_ordinary_domain_allowed() -> None:
    assert check_domain("https://boards.greenhouse.io/acme/jobs/1") == []
    assert check_domain("https://jobs.lever.co/acme/1/apply") == []
    assert check_domain("https://notlinkedin.com.example.org/apply") == []


@pytest.mark.parametrize(
    "el",
    [
        ElementInfo(tag="button", text="Submit application"),
        ElementInfo(tag="input", type="submit", value="Go"),
        ElementInfo(tag="button", text="Apply now", type="button"),
        ElementInfo(tag="a", text="Send"),
        ElementInfo(tag="button", text="Finish"),
        ElementInfo(tag="button", text="Next", name="submitForm", type="button"),
        ElementInfo(tag="button", text="Continue", in_form=True),  # default type=submit
        ElementInfo(tag="div", aria_label="Apply for this job"),
        ElementInfo(tag="button", text="Bewerbung absenden"),
    ],
)
def test_submit_controls_are_never_clicked(el: ElementInfo) -> None:
    assert is_submit_control(el)
    with pytest.raises(FormFillRefusedError):
        guard_click(el)


def test_non_submit_control_passes_guard() -> None:
    el = ElementInfo(tag="button", type="button", text="Add another education", in_form=True)
    assert not is_submit_control(el)
    guard_click(el)


def test_captcha_detection() -> None:
    assert detect_captcha(["https://www.google.com/recaptcha/api2/anchor?k=x"])
    assert detect_captcha(["https://newassets.hcaptcha.com/captcha/v1/x"])
    assert detect_captcha(["https://challenges.cloudflare.com/cdn-cgi/challenge-platform/x"])
    assert detect_captcha([], ["cf-turnstile  "])
    assert not detect_captcha(["https://boards.greenhouse.io/acme"], ["   https://cdn.x/video"])


def field(**kw: Any) -> ElementInfo:
    kw.setdefault("tag", "input")
    kw.setdefault("selector", f"#{kw.get('id') or kw.get('name') or 'f'}")
    return ElementInfo(**kw)


def test_field_mapping() -> None:
    assert map_field(field(autocomplete="given-name")) == "first_name"
    assert map_field(field(label="Last name")) == "last_name"
    assert map_field(field(name="email", type="email")) == "email"
    assert map_field(field(id="phone", type="tel")) == "phone"
    assert map_field(field(label="LinkedIn Profile")) == "linkedin_url"
    assert map_field(field(label="Are you legally authorized to work in the US?")) is None
    assert map_field(field(label="Do you require visa sponsorship?")) is None
    assert map_field(field(label="Are you currently employed?")) is None
    assert map_field(field(label="Desired salary")) is None
    assert map_field(field(type="password", label="Password")) is None
    assert map_field(field(tag="button", text="Submit")) is None


def test_plan_fill_only_visible_empty_contact_fields(vault: ProfessionalHistory) -> None:
    els = [
        field(id="fn", label="First name"),
        field(id="ln", label="Last name"),
        field(id="em", type="email", label="Email"),
        field(id="hidden_email", type="email", label="Email", visible=False),
        field(id="ph", type="tel", label="Phone", current_value="+1 555 9999"),
        field(id="pw", type="password", label="Create password"),
        field(id="cv", type="file", label="Resume"),
        field(id="auth", label="Are you authorized to work in the US?"),
        field(id="dob", label="Date of birth"),
        field(tag="button", id="go", text="Submit application", type="submit"),
    ]
    plan = plan_fill(els, vault)
    filled = {f.selector: f.value for f in plan.fills}
    assert filled == {"#fn": "Alex", "#ln": "Rivera", "#em": "alex@example.com"}
    reasons = {s.selector: s.reason for s in plan.skipped}
    assert "#hidden_email" not in reasons and "#go" not in reasons
    assert reasons["#ph"] == "already filled"
    assert "password" in reasons["#pw"]
    assert "file" in reasons["#cv"]
    assert "yourself" in reasons["#auth"] and "yourself" in reasons["#dob"]


def test_human_delays_within_bounds() -> None:
    delays = human_delays(50, 0.4, 1.2, random.Random(1))
    assert all(0.4 <= d <= 1.2 for d in delays)
    assert len(set(delays)) > 1
    with pytest.raises(ValueError):
        human_delays(1, 2.0, 1.0)


async def test_filler_refuses_headless_and_foreign_pages(vault: ProfessionalHistory) -> None:
    filler = AssistedFormFiller(vault, settings=Settings())
    with pytest.raises(FormFillRefusedError, match="headed"):
        await filler.open(headless=True)

    class Page:
        url = "https://boards.greenhouse.io/acme/jobs/1"

    with pytest.raises(FormFillRefusedError, match="headed assisted browser"):
        await filler.fill_page(Page(), UserFillAction(url=Page.url, confirmed=True))


def test_fill_action_rules(vault: ProfessionalHistory) -> None:
    filler = AssistedFormFiller(vault, settings=Settings())
    url = "https://boards.greenhouse.io/acme/jobs/1"
    with pytest.raises(FormFillRefusedError, match="click"):
        filler._check_action(UserFillAction(url=url, confirmed=False), url)
    with pytest.raises(FormFillRefusedError, match="different page"):
        filler._check_action(UserFillAction(url="https://other.example/x", confirmed=True), url)


# --- GovCon: policy ------------------------------------------------------------


def test_govcon_policy_fails_closed() -> None:
    with pytest.raises(DataPolicyError, match="GOVCON_AI_USE_POLICY"):
        govcon_policy(entity_key="X", settings=ApplicationSettings(govcon_ai_use_policy="UNKNOWN"))
    with pytest.raises(DataPolicyError):
        govcon_policy(
            entity_key="X", settings=ApplicationSettings(govcon_ai_use_policy="PROHIBITED")
        )
    pol = govcon_policy(
        entity_key="X", settings=ApplicationSettings(govcon_ai_use_policy="ALLOWED")
    )
    assert pol.data_class is DataClass.FCI and not pol.allow_cloud_llm
    assert pol.employment_type is EmploymentType.GOVCON
    public = EngagementPolicy(workload_id=uuid.uuid4(), employment_type=EmploymentType.GOVCON)
    with pytest.raises(DataPolicyError, match="FCI or CUI"):
        govcon_policy(entity_key="X", workload_policy=public)


# --- GovCon: capability statement ---------------------------------------------

LLC = LLCSnapshot(
    entity_name="Rivera QA LLC",
    uei="ABCDEFGHJKLM",
    cage_code="1A2B3",
    sam_expiration_date=date(2027, 6, 30),
    naics_codes=["541511", "541519"],
    verified_set_asides=["SDVOSB"],
)


def _cap_raw(**kw: Any) -> LLMCapabilityStatement:
    data: dict[str, Any] = {
        "core_competencies": [c("Playwright test automation.", "skill-playwright")],
        "differentiators": [c("400-flow regression suites in production.", "exp-acme-a1")],
        "past_performance": [c("QA automation at Acme QA since 2022.", "exp-acme")],
    }
    data.update(kw)
    return LLMCapabilityStatement(**data)


async def test_capability_statement(
    vault: ProfessionalHistory, prompts: PromptLoader, tmp_path: Path
) -> None:
    workload = EngagementPolicy(
        workload_id=uuid.uuid4(),
        employment_type=EmploymentType.GOVCON,
        data_class=DataClass.FCI,
        ai_use_policy=AIUsePolicy.ALLOWED,
        allow_cloud_llm=True,
    )
    llm = FakeLLM(_cap_raw())
    stmt = await generate_capability_statement(
        llm, LLC, vault, workload_policy=workload, prompts=prompts
    )
    assert llm.calls[0]["policy"] == workload
    md = stmt.markdown()
    assert "ABCDEFGHJKLM" in md and "1A2B3" in md and "541511" in md and "SDVOSB" in md
    assert stmt.write_docx(tmp_path / "cap.docx").exists()

    bad = FakeLLM(_cap_raw(past_performance=[c("Prime on a $5M Army contract.", "exp-ghost")]))
    with pytest.raises(UngroundedClaimError):
        await generate_capability_statement(
            bad, LLC, vault, workload_policy=workload, prompts=prompts
        )


async def test_capability_statement_cui_never_commercial(
    vault: ProfessionalHistory, prompts: PromptLoader
) -> None:
    cui = EngagementPolicy(
        workload_id=uuid.uuid4(),
        employment_type=EmploymentType.GOVCON,
        data_class=DataClass.CUI,
        ai_use_policy=AIUsePolicy.ALLOWED,
    )
    llm = FakeLLM(_cap_raw())
    with pytest.raises(DataPolicyError, match="CUI"):
        await generate_capability_statement(llm, LLC, vault, workload_policy=cui, prompts=prompts)
    assert llm.calls == []


# --- GovCon: SF-1449 ------------------------------------------------------------


@pytest.fixture
def instructions() -> Any:
    return parse_solicitation((FIXTURES / "solicitation.txt").read_text())


def test_parse_solicitation(instructions: Any) -> None:
    assert instructions.solicitation_number == "W912DY-26-Q-0042"
    assert instructions.clins == ["0001", "0002"]
    assert instructions.amendments == ["0001", "0002"]
    assert instructions.requires_cage and instructions.requires_uei
    assert {"12", "17", "23", "24", "30", "30a", "30b", "30c"} <= set(instructions.sf1449_blocks)
    assert instructions.sf30_blocks == ["8", "15a", "15b", "15c"]
    assert [e.key for e in instructions.extra_items] == ["past_performance"]
    keys = {i.key for i in instructions.checklist()}
    assert {"amendment_ack:0002", "clin_price:0001", "agreement_statement", "cage_code"} <= keys


def complete_quote() -> QuoteDraft:
    return QuoteDraft(
        solicitation_number="W912DY26Q0042",
        offeror_name="Rivera QA LLC",
        offeror_address="1 Main St, Austin, TX",
        offeror_email="alex@example.com",
        cage_code="1A2B3",
        uei="ABCDEFGHJKLM",
        clins=[
            ClinPrice(
                clin="0001",
                quantity=Decimal(12),
                unit="MO",
                unit_price=Decimal("10000"),
                amount=Decimal("120000"),
            ),
            ClinPrice(clin="0002", quantity=Decimal(1), unit_price=Decimal(5000), amount=5000),
        ],
        discount_terms="None",
        remit_to_same_as_offeror=True,
        reps_certs_current_in_sam=True,
        amendment_acks=[
            AmendmentAck(number="0001", sf30_blocks=["8", "15A", "15B", "15C"]),
            AmendmentAck(number="2", sf30_blocks=["8", "15a", "15b", "15c"]),
        ],
        signed=True,
        signatory_name="Alex Rivera",
        signatory_title="Managing Member",
        signed_date=date(2026, 12, 9),
        included_items=["past_performance"],
    )


def test_complete_quote_passes(instructions: Any) -> None:
    assert validate_quote(complete_quote(), instructions) == []


SEEDED_OMISSIONS = [
    ({"solicitation_number": None}, "solicitation_number"),
    ({"solicitation_number": "W912DY-26-Q-0099"}, "solicitation_number"),
    ({"cage_code": None}, "cage_code"),
    ({"uei": ""}, "uei"),
    ({"discount_terms": None}, "discount_terms"),
    ({"remit_to_same_as_offeror": False}, "remit_to_address"),
    ({"reps_certs_current_in_sam": False}, "reps_and_certs"),
    ({"signed": False}, "block_30a"),
    ({"signatory_title": None}, "block_30b"),
    ({"signed_date": None}, "block_30c"),
    ({"offeror_address": " "}, "offeror_identity"),
    ({"included_items": []}, "past_performance"),
    ({"submitted_on_sf1449": False}, "agreement_statement"),
    (
        {"submitted_on_sf1449": False, "agreement_statement": "We like this solicitation."},
        "agreement_statement",
    ),
]


@pytest.mark.parametrize(("change", "key"), SEEDED_OMISSIONS)
def test_validator_catches_seeded_omission(
    instructions: Any, change: dict[str, Any], key: str
) -> None:
    draft = complete_quote().model_copy(update=change)
    missing = [m.key for m in validate_quote(draft, instructions)]
    assert missing == [key]


def test_validator_catches_clin_and_amendment_gaps(instructions: Any) -> None:
    draft = complete_quote()
    draft.clins = [
        draft.clins[0].model_copy(update={"amount": Decimal("100000")}),  # 12 x 10000 != 100000
        ClinPrice(clin="0003", unit_price=Decimal(1), amount=Decimal(1)),
    ]
    draft.amendment_acks = [AmendmentAck(number="0001", sf30_blocks=["8", "15a", "15b"])]
    keys = {m.key for m in validate_quote(draft, instructions)}
    assert keys == {
        "clin_math:0001",
        "clin_price:0002",
        "clin_unknown:0003",
        "amendment_ack:0002",
        "sf30_block:0001:15c",
    }


def test_agreement_statement_accepted_off_form(instructions: Any) -> None:
    draft = complete_quote().model_copy(
        update={
            "submitted_on_sf1449": False,
            "agreement_statement": "Rivera QA LLC agrees to all terms, conditions and "
            "provisions of the solicitation.",
        }
    )
    assert validate_quote(draft, instructions) == []


def test_extra_blocks_from_addendum() -> None:
    ins = parse_solicitation("Solicitation No. 47QSWA26Q0001. Complete SF 1449 Blocks 9 and 12.")
    assert ins.solicitation_number == "47QSWA26Q0001"
    draft = complete_quote().model_copy(
        update={"solicitation_number": "47QSWA26Q0001", "included_items": []}
    )
    draft.amendment_acks = []
    keys = {m.key for m in validate_quote(draft, ins)}
    assert keys == {"block_9"}


def test_draft_quote_requires_gate_and_leaves_signature(instructions: Any) -> None:
    eligible = ComplianceDecision(solicitation_id="W912DY-26-Q-0042", eligible=True)
    prices = [
        ClinPrice(clin="0001", quantity=Decimal(12), unit_price=Decimal(10000)),
        ClinPrice(clin="0002", quantity=Decimal(1), unit_price=Decimal(5000)),
    ]
    draft = draft_quote(
        instructions, LLC, eligible, prices=prices, offeror_address="1 Main St", offeror_email="a@b"
    )
    assert draft.clins[0].amount == Decimal(120000)
    keys = {m.key for m in validate_quote(draft, instructions)}
    assert {"amendment_ack:0001", "amendment_ack:0002", "block_30a", "discount_terms"} <= keys
    assert "cage_code" not in keys and "uei" not in keys and "clin_price:0001" not in keys

    rejected = ComplianceDecision(
        solicitation_id="W912DY-26-Q-0042", eligible=False, reasons=["NAICS"]
    )
    with pytest.raises(ComplianceViolationError):
        draft_quote(instructions, LLC, rejected, prices=prices, offeror_address="x")
    other = ComplianceDecision(solicitation_id="OTHER-1", eligible=True)
    with pytest.raises(ComplianceViolationError):
        draft_quote(instructions, LLC, other, prices=prices, offeror_address="x")


async def test_addendum_extraction_passes_policy(prompts: PromptLoader) -> None:
    llm = FakeLLM(
        AddendumItems(
            items=[ChecklistItem(key="page_limit", description="10 pages max", source="...")]
        )
    )
    pol = govcon_policy(
        entity_key=LLC.uei,
        settings=ApplicationSettings(govcon_ai_use_policy="ALLOWED", govcon_allow_cloud_llm=True),
    )
    items = await extract_addendum_items(
        llm, "text", solicitation_number="X", policy=pol, prompts=prompts
    )
    assert llm.calls[0]["policy"] is pol
    ins = parse_solicitation("Solicitation No. 47QSWA26Q0001", extra_items=items)
    assert "page_limit" in {i.key for i in ins.checklist()}

    blocked = govcon_policy(
        entity_key=LLC.uei, settings=ApplicationSettings(govcon_ai_use_policy="ALLOWED")
    )
    with pytest.raises(DataPolicyError, match="cloud"):
        await extract_addendum_items(
            llm, "text", solicitation_number="X", policy=blocked, prompts=prompts
        )


# --- prompts and jobs ----------------------------------------------------------

APP_PROMPTS = {
    "application/system": set(),
    "application/drafter": {
        "role",
        "organization",
        "location",
        "language",
        "region_format",
        "posting",
        "facts",
    },
    "application/capability_statement": {"entity_name", "naics_codes", "target", "facts"},
    "application/sf1449_instructions": {"solicitation_number", "document"},
}


@pytest.mark.parametrize(("name", "fields"), APP_PROMPTS.items())
def test_application_prompts_render(prompts: PromptLoader, name: str, fields: set[str]) -> None:
    rendered = prompts.render(name, **{f: f"<{f}>" for f in fields})
    assert all(f"<{f}>" in rendered for f in fields)
    if fields:
        with pytest.raises(KeyError):
            prompts.render(name)


def test_celery_task_registered() -> None:
    from chimera.application import jobs  # noqa: F401
    from chimera.workers.celery_app import celery_app

    assert "chimera.application.draft_application" in celery_app.tasks


# --- optional real-browser test ------------------------------------------------


def _browser_ready() -> bool:
    import importlib.util
    import os

    if importlib.util.find_spec("playwright") is None:
        return False
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


@pytest.mark.skipif(not _browser_ready(), reason="Playwright or a display is not available")
async def test_fill_real_page_headed(vault: ProfessionalHistory) -> None:
    import functools
    import http.server
    import threading

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(FIXTURES))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/form.html"
    filler = AssistedFormFiller(
        vault, settings=Settings(form_fill_min_delay_s=0, form_fill_max_delay_s=0.01)
    )
    try:
        try:
            page = await filler.open()
        except Exception as exc:  # browsers not installed
            pytest.skip(f"cannot launch browser: {exc}")
        await page.goto(url)
        action = UserFillAction(url=page.url, confirmed=True)
        report = await filler.fill_page(page, action)
        assert {f.key for f in report.filled} == {"first_name", "last_name", "email"}
        assert await page.input_value("#fn") == "Alex"
        assert await page.input_value("#secret") == ""
        assert await page.input_value("#auth") == ""
        assert await page.input_value("#pw") == ""
        assert await page.evaluate("window.submitted === undefined")
        with pytest.raises(FormFillRefusedError, match="single-use"):
            await filler.fill_page(page, action)
    finally:
        await filler.close()
        server.shutdown()
