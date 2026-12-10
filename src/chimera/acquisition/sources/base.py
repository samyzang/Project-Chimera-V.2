"""The normalized opportunity record, the source protocol and the fetch policy."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, date, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from chimera.core.enums import EmploymentType
from chimera.core.errors import ChimeraError, ExternalToolError

# Sites whose terms forbid automated access. Surface their links; never fetch them.
LINK_OUT_ONLY: frozenset[str] = frozenset(
    {"linkedin.com", "indeed.com", "wellfound.com", "myworkdayjobs.com", "workday.com"}
)


class SourcePolicyError(ChimeraError):
    """A fetch was attempted against a link-out-only domain."""


def is_link_out_only(url: str) -> bool:
    """True if ``url`` is on a link-out-only domain or one of its subdomains."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in LINK_OUT_ONLY)


def ensure_fetch_allowed(url: str) -> None:
    """Refuse to fetch a link-out-only URL.

    Raises:
        SourcePolicyError: If the URL's domain is link-out only.
    """
    if is_link_out_only(url):
        raise SourcePolicyError(f"{urlsplit(url).hostname} is link-out only and is never fetched")


class Attachment(BaseModel):
    """Text extracted from a solicitation attachment."""

    name: str
    text: str
    url: str | None = Field(default=None, description="Download URL without credentials.")
    content_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None


class RawOpportunity(BaseModel):
    """One posting or solicitation, normalized across sources."""

    source: str
    external_id: str
    url: str | None = None
    title: str
    organization: str | None = None
    employment_type: EmploymentType
    text: str = ""
    location: str | None = None
    posted_at: datetime | None = None
    deadline: datetime | None = None
    naics: str | None = None
    set_aside: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    attachment_links: list[str] | None = Field(
        default=None,
        description="Attachment URLs the source lists. None: the source does not say which "
        "attachments exist (the GovCon gate then cannot clear the notice); []: none.",
    )
    document_issues: list[str] = Field(
        default_factory=list,
        description="Every description or attachment that could not be fetched or parsed, "
        "with the reason. The GovCon gate holds such notices for manual review.",
    )
    raw: dict[str, Any] = Field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.external_id)


class OpportunitySource(Protocol):
    """Anything that yields normalized opportunities."""

    name: str

    def fetch(self) -> AsyncIterator[RawOpportunity]:
        """Yield opportunities from the source."""
        ...


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Any:
    """GET ``url`` as JSON after the link-out check.

    Raises:
        SourcePolicyError: The URL is link-out only.
        ExternalToolError: The request failed or returned a non-2xx status.
    """
    ensure_fetch_allowed(url)
    try:
        response = await client.get(url, params=params, headers=headers)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise ExternalToolError(
            f"GET {urlsplit(url).hostname}{urlsplit(url).path} returned {exc.response.status_code}"
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        # Never echo the exception text: it can carry the URL with an api_key parameter.
        raise ExternalToolError(
            f"GET {urlsplit(url).hostname} failed: {type(exc).__name__}"
        ) from exc


_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr)\b[^>]*>", re.IGNORECASE)
_SPACE = re.compile(r"[ \t\r\f\v]+")
_NEWLINES = re.compile(r"\n\s*\n+")


def html_to_text(markup: str | None) -> str:
    """Plain text from (possibly entity-escaped) HTML."""
    if not markup:
        return ""
    text = html.unescape(markup)  # Greenhouse sends entity-escaped HTML
    text = _BLOCK.sub("\n", text)
    text = html.unescape(_TAG.sub("", text))
    text = _SPACE.sub(" ", text)
    return _NEWLINES.sub("\n\n", text).strip()


def parse_datetime(value: Any) -> datetime | None:
    """Best-effort parse of ISO strings, ``MM/DD/YYYY`` dates and epoch milliseconds."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    text = str(value).strip()
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)  # naive; UTC is assumed below
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_CONTRACT_HINTS = re.compile(
    r"\b(1099|b2b|independent contractor|contract(or)?[- ]to[- ]hire|freelance|"
    r"contract (role|position|engagement)|statement of work|\bsow\b|corp[- ]to[- ]corp|c2c)\b",
    re.IGNORECASE,
)


def infer_employment_type(*hints: str | None) -> EmploymentType:
    """CONTRACT when any hint reads as contract/1099/B2B/SOW work, else W2."""
    for hint in hints:
        if hint and (
            _CONTRACT_HINTS.search(hint) or hint.strip().lower() in {"contract", "contractor"}
        ):
            return EmploymentType.CONTRACT
    return EmploymentType.W2


def as_date(value: datetime | None) -> date | None:
    return value.date() if value else None
