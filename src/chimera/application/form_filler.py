"""Assisted application-form filling under the user's hand.

Rules (each enforced in code here and covered by tests):

* Runs only on an explicit, single-use, per-page :class:`UserFillAction`.
* Headed browser only; a headless launch is refused.
* Fills only visible, empty contact fields mapped from the vault, with random
  human-paced pauses. Passwords, file uploads and legal questions (work
  authorization, sponsorship, current employment, demographics, salary) are
  left to the user.
* Never clicks anything that looks like submit/apply/send/finish. In fact the
  filler never clicks at all; :func:`guard_click` exists so any future click
  path has to pass the same check.
* Refuses linkedin.com, indeed.com and wellfound.com outright. Workday is
  refused unless ``allow_workday=True``, and even then a warning is returned.
  The Greenhouse and Lever application APIs are never called: the filler only
  works on pages, and their API hosts are refused.
* Never solves or bypasses a CAPTCHA: if one is detected the run stops and
  hands control back to the user. Never creates accounts or stores passwords.

Playwright is an optional extra (``chimera[automation]``) imported lazily, so
this module imports without it.
"""

from __future__ import annotations

import asyncio
import importlib
import random
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from chimera.application.errors import CaptchaDetectedError, FormFillRefusedError
from chimera.application.vault import ProfessionalHistory
from chimera.core.config import Settings, get_settings

# --- Domain policy -----------------------------------------------------------

BLOCKED_DOMAINS: Final = ("linkedin.com", "indeed.com", "wellfound.com")
WORKDAY_DOMAINS: Final = ("myworkdayjobs.com", "workday.com", "myworkdaysite.com")
# Application-submission APIs need the employer's secret key; a candidate tool must not call them.
BLOCKED_API_HOSTS: Final = ("boards-api.greenhouse.io", "api.lever.co", "api.eu.lever.co")
WORKDAY_WARNING: Final = (
    "Workday's site terms prohibit robots and applications that interact with its sites "
    "without written consent; filling this form may breach them and put your account at "
    "risk. You chose to proceed."
)


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def check_domain(url: str, *, allow_workday: bool = False) -> list[str]:
    """Decide whether the filler may act on ``url``.

    Returns:
        Warnings to show the user (empty for an unremarkable page).

    Raises:
        FormFillRefusedError: The site is excluded.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise FormFillRefusedError(f"refusing non-web URL {url!r}")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise FormFillRefusedError(f"refusing URL without a host: {url!r}")
    for domain in BLOCKED_DOMAINS:
        if _host_matches(host, domain):
            raise FormFillRefusedError(f"{domain} forbids automated tools; apply there by hand")
    for api_host in BLOCKED_API_HOSTS:
        if _host_matches(host, api_host):
            raise FormFillRefusedError(
                f"{api_host} is an ATS API host; applications go through the employer's form"
            )
    for domain in WORKDAY_DOMAINS:
        if _host_matches(host, domain):
            if not allow_workday:
                raise FormFillRefusedError(
                    "Workday pages are off by default: its terms bar tools that interact "
                    "with its sites. Pass allow_workday=True only if you accept that risk."
                )
            return [WORKDAY_WARNING]
    return []


# --- Element inspection ------------------------------------------------------


@dataclass(frozen=True)
class ElementInfo:
    """What the page tells us about one element (from a DOM snapshot)."""

    tag: str
    type: str | None = None
    name: str | None = None
    id: str | None = None
    text: str | None = None
    value: str | None = None
    aria_label: str | None = None
    label: str | None = None
    placeholder: str | None = None
    autocomplete: str | None = None
    visible: bool = True
    disabled: bool = False
    current_value: str | None = None
    selector: str | None = None
    in_form: bool = False


_SUBMIT_WORDS: Final = re.compile(
    r"submit|apply|send|finish|complete application|bewerb|postuler|enviar|absenden|envoyer",
    re.IGNORECASE,
)


def is_submit_control(el: ElementInfo) -> bool:
    """True if clicking ``el`` could submit or send the application."""
    tag = el.tag.lower()
    typ = (el.type or "").lower()
    if typ in ("submit", "image"):
        return True
    if tag == "button" and not typ and el.in_form:  # a <button> in a form defaults to submit
        return True
    signals = (el.text, el.value, el.name, el.id, el.aria_label, el.label)
    return any(s and _SUBMIT_WORDS.search(s) for s in signals)


def guard_click(el: ElementInfo) -> None:
    """Raise if ``el`` may submit; every click path must call this first."""
    if is_submit_control(el):
        raise FormFillRefusedError(
            "refusing to click a submit/apply/send/finish control; submit it yourself"
        )


_CAPTCHA: Final = re.compile(
    r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare\.com|arkoselabs|funcaptcha|captcha",
    re.IGNORECASE,
)


def detect_captcha(frame_urls: Sequence[str], markers: Sequence[str] = ()) -> bool:
    """True if any frame URL or DOM marker (class, id, title) points at a CAPTCHA."""
    return any(_CAPTCHA.search(s) for s in (*frame_urls, *markers) if s)


# --- Field mapping -----------------------------------------------------------

_NEVER_FILL_TYPES: Final = frozenset(
    {"password", "file", "hidden", "submit", "button", "image", "reset", "checkbox", "radio"}
)
# Questions the user must answer personally, even if the vault "knows" the answer.
_LEGAL_QUESTION: Final = re.compile(
    r"authori[sz]|sponsor|visa|citizen|clearance|currently employed|current employer|"
    r"other employment|notice period|salary|compensation|gender|race|ethnic|veteran|"
    r"disabilit|pronoun|birth|age\b|marital|religio|criminal|convict",
    re.IGNORECASE,
)
_AUTOCOMPLETE_MAP: Final = {
    "given-name": "first_name",
    "family-name": "last_name",
    "name": "full_name",
    "email": "email",
    "tel": "phone",
    "tel-national": "phone",
    "address-level2": "location",
    "url": "website",
}
_LABEL_RULES: Final[tuple[tuple[re.Pattern[str], str], ...]] = tuple(
    (re.compile(p, re.IGNORECASE), key)
    for p, key in (
        (r"first[\s_-]?name|given[\s_-]?name|forename|vorname|pr[eé]nom", "first_name"),
        (r"last[\s_-]?name|family[\s_-]?name|surname|nachname|nom de famille", "last_name"),
        (r"full[\s_-]?name|^name$|your name|legal name", "full_name"),
        (r"e-?mail", "email"),
        (r"phone|mobile|telephone|tel\b|telefon", "phone"),
        (r"linkedin", "linkedin_url"),
        (r"website|portfolio|personal (?:site|url)|github", "website"),
        (r"\bcity\b|location|current location|wohnort|ville", "location"),
    )
)


def vault_values(vault: ProfessionalHistory) -> dict[str, str]:
    """Contact values the filler may type. Nothing else from the vault is fillable."""
    ident = vault.identity
    values = {
        "first_name": ident.first_name,
        "last_name": ident.last_name,
        "full_name": ident.full_name,
        "email": ident.email,
        "phone": ident.phone,
        "location": ident.location,
        "linkedin_url": ident.linkedin_url,
        "website": ident.website,
    }
    return {k: v for k, v in values.items() if v}


def map_field(el: ElementInfo) -> str | None:
    """Return the vault key for a form field, or ``None`` if it is not ours to fill."""
    tag = el.tag.lower()
    typ = (el.type or "text").lower()
    if tag not in ("input", "textarea") or typ in _NEVER_FILL_TYPES:
        return None
    descriptors = " ".join(
        x for x in (el.label, el.name, el.id, el.placeholder, el.aria_label) if x
    )
    if _LEGAL_QUESTION.search(descriptors):
        return None
    auto = (el.autocomplete or "").lower().split()
    for token in reversed(auto):
        if token in _AUTOCOMPLETE_MAP:
            return _AUTOCOMPLETE_MAP[token]
    for pattern, key in _LABEL_RULES:
        if any(
            pattern.search(d)
            for d in (el.label, el.name, el.id, el.placeholder, el.aria_label)
            if d
        ):
            return key
    if typ == "email":
        return "email"
    if typ == "tel":
        return "phone"
    return None


class PlannedFill(BaseModel):
    selector: str
    key: str
    value: str


class SkippedField(BaseModel):
    selector: str | None
    description: str
    reason: str


class FillPlan(BaseModel):
    fills: list[PlannedFill] = Field(default_factory=list)
    skipped: list[SkippedField] = Field(default_factory=list)


def _describe(el: ElementInfo) -> str:
    return el.label or el.name or el.id or el.placeholder or el.tag


def plan_fill(elements: Sequence[ElementInfo], vault: ProfessionalHistory) -> FillPlan:
    """Decide which fields to fill and with what. Pure; touches no browser."""
    values = vault_values(vault)
    plan = FillPlan()
    for el in elements:
        if el.tag.lower() not in ("input", "textarea", "select"):
            continue
        typ = (el.type or "").lower()
        if typ in ("submit", "button", "image", "reset", "hidden"):
            continue
        desc = _describe(el)

        def skip(reason: str, el: ElementInfo = el, desc: str = desc) -> None:
            plan.skipped.append(SkippedField(selector=el.selector, description=desc, reason=reason))

        if not el.visible:
            continue  # invisible fields are never touched, not even reported
        if el.disabled:
            skip("disabled")
        elif typ == "password":
            skip("password: Chimera never handles ATS passwords or creates accounts")
        elif typ == "file":
            skip("file upload: attach your reviewed resume yourself")
        elif el.current_value:
            skip("already filled")
        elif (key := map_field(el)) is None:
            skip("not a contact field from the vault; answer it yourself")
        elif key not in values:
            skip(f"vault has no {key}")
        elif el.selector is None:
            skip("no stable selector")
        else:
            plan.fills.append(PlannedFill(selector=el.selector, key=key, value=values[key]))
    return plan


def human_delays(
    count: int, min_s: float, max_s: float, rng: random.Random | None = None
) -> list[float]:
    """Random pauses between keystroke batches, within the configured bounds."""
    if min_s < 0 or max_s < min_s:
        raise ValueError("delay bounds must satisfy 0 <= min <= max")
    rng = rng or random.SystemRandom()
    return [rng.uniform(min_s, max_s) for _ in range(count)]


# --- User action -------------------------------------------------------------


@dataclass
class UserFillAction:
    """One click of "fill this page" by the user. Valid for one page, once."""

    url: str
    confirmed: bool
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    requested_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class FillReport(BaseModel):
    url: str
    filled: list[PlannedFill]
    skipped: list[SkippedField]
    warnings: list[str]
    next_step: str = "Review every field, complete the rest, and submit the form yourself."


# --- Browser session (Playwright, lazy) --------------------------------------

_SNAPSHOT_JS: Final = """
() => {
  const out = [];
  const els = document.querySelectorAll('input, textarea, select, button');
  els.forEach((el, i) => {
    const id = 'chimera-' + i;
    el.setAttribute('data-chimera-field', id);
    const r = el.getBoundingClientRect();
    const st = window.getComputedStyle(el);
    const visible = r.width > 0 && r.height > 0 && st.visibility !== 'hidden'
      && st.display !== 'none' && el.offsetParent !== null;
    let label = null;
    if (el.labels && el.labels.length) label = el.labels[0].innerText;
    out.push({
      tag: el.tagName.toLowerCase(), type: el.getAttribute('type'), name: el.name || null,
      id: el.id || null, text: el.innerText || null, value: el.getAttribute('value'),
      aria_label: el.getAttribute('aria-label'), label: label,
      placeholder: el.getAttribute('placeholder'), autocomplete: el.getAttribute('autocomplete'),
      visible: visible, disabled: !!el.disabled, current_value: el.value || null,
      selector: '[data-chimera-field="' + id + '"]', in_form: !!el.form,
    });
  });
  return out;
}
"""
_CAPTCHA_MARKERS_JS: Final = """
() => Array.from(document.querySelectorAll(
  '.g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey], iframe'
)).map(e => [e.className, e.id, e.getAttribute('title'), e.getAttribute('src')].join(' '))
"""


def _playwright() -> Any:
    try:
        return importlib.import_module("playwright.async_api")
    except ImportError as exc:
        raise FormFillRefusedError(
            "assisted form filling needs the automation extra: "
            "uv sync --extra automation && uv run playwright install chromium"
        ) from exc


class AssistedFormFiller:
    """Fills contact fields on pages the user opened in a headed browser it controls."""

    def __init__(
        self,
        vault: ProfessionalHistory,
        *,
        allow_workday: bool = False,
        settings: Settings | None = None,
        rng: random.Random | None = None,
        browser_channel: str | None = None,
    ) -> None:
        """``browser_channel`` (e.g. ``"chrome"``) uses an installed browser instead of
        Playwright's bundled Chromium."""
        settings = settings or get_settings()
        self._channel = browser_channel
        self._vault = vault
        self._allow_workday = allow_workday
        self._min_delay = settings.form_fill_min_delay_s
        self._max_delay = settings.form_fill_max_delay_s
        self._rng = rng
        self._used_actions: set[uuid.UUID] = set()
        self._pw: Any = None
        self._browser: Any = None
        self._pages: list[Any] = []

    async def open(self, *, headless: bool = False) -> Any:
        """Launch a visible browser and return a new page for the user to navigate.

        Raises:
            FormFillRefusedError: ``headless`` was requested, or Playwright is missing.
        """
        if headless:
            raise FormFillRefusedError("the form filler only runs in a visible (headed) browser")
        if self._browser is None:
            self._pw = await _playwright().async_playwright().start()
            self._browser = await self._pw.chromium.launch(headless=False, channel=self._channel)
        page = await self._browser.new_page()
        self._pages.append(page)
        return page

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
        if self._pw is not None:
            await self._pw.stop()
        self._browser = self._pw = None
        self._pages.clear()

    def _check_action(self, action: UserFillAction, page_url: str) -> None:
        if not action.confirmed:
            raise FormFillRefusedError("fill runs only when you click 'fill this page'")
        if action.id in self._used_actions:
            raise FormFillRefusedError("each fill action is single-use; click again to refill")
        if urlparse(action.url)[:3] != urlparse(page_url)[:3]:
            raise FormFillRefusedError("the fill action was for a different page")

    async def fill_page(self, page: Any, action: UserFillAction) -> FillReport:
        """Fill the visible contact fields on ``page``. Never submits.

        Raises:
            FormFillRefusedError: Not a user action for this page, not a headed page from
                :meth:`open`, or an excluded site.
            CaptchaDetectedError: A CAPTCHA is present; the user takes over.
        """
        if page not in self._pages:
            raise FormFillRefusedError("only pages opened in the headed assisted browser")
        url: str = page.url
        self._check_action(action, url)
        self._used_actions.add(action.id)
        warnings = check_domain(url, allow_workday=self._allow_workday)
        await self._stop_on_captcha(page)

        snapshot = await page.evaluate(_SNAPSHOT_JS)
        elements = [ElementInfo(**item) for item in snapshot]
        plan = plan_fill(elements, self._vault)
        delays = human_delays(len(plan.fills), self._min_delay, self._max_delay, self._rng)
        filled: list[PlannedFill] = []
        for fill, delay in zip(plan.fills, delays, strict=True):
            await asyncio.sleep(delay)
            await self._stop_on_captcha(page)
            await page.fill(fill.selector, fill.value)  # types only; never clicks
            filled.append(fill)
        return FillReport(url=url, filled=filled, skipped=plan.skipped, warnings=warnings)

    async def _stop_on_captcha(self, page: Any) -> None:
        frame_urls = [f.url for f in page.frames]
        markers = await page.evaluate(_CAPTCHA_MARKERS_JS)
        if detect_captcha(frame_urls, markers):
            raise CaptchaDetectedError(
                "CAPTCHA detected: Chimera stopped. Complete it yourself, then continue by hand."
            )
