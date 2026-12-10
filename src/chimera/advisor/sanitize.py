"""Make untrusted research output safe to store and show.

Everything a research agent returns came, directly or indirectly, from web pages
and GitHub content, so it is untrusted:

* :func:`scrub_secrets` replaces anything shaped like a credential.
* :func:`neutralise` strips markup and replaces instruction-like text (prompt
  injection aimed at whoever, or whatever, reads the finding next).
* :func:`clean_source` keeps a source only as a plain ``http(s)`` URL with no
  embedded credentials, so the dashboard can show it as a plain link.
* :func:`check_public_text` refuses text that looks like personal or workload
  data before it can become a research topic (and so a web search query).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

# --------------------------------------------------------------------------- secrets

# Ordered: specific shapes first so they get the more useful label.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)",
            re.DOTALL,
        ),
    ),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{16,}")),
    ("stripe_key", re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("openai_style_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}")),
    ("mercury_token", re.compile(r"\bsecret-token:[A-Za-z0-9_\-:.]{12,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-.=+/]{16,}")),
    ("url_credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^\s/:@]+:[^\s/@]+@")),
    (
        "assigned_secret",
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:api[_-]?key|secret|token|passwd|password)[A-Z0-9_]*)"
            r"(\s*[:=]\s*)(['\"]?)[^\s'\"]{8,}\3"
        ),
    ),
)


@dataclass
class ScrubResult:
    text: str
    redactions: list[str] = field(default_factory=list)


def scrub_secrets(text: str) -> ScrubResult:
    """Replace credential-shaped substrings with ``[REDACTED:<kind>]``."""
    redactions: list[str] = []

    for kind, pattern in _SECRET_PATTERNS:

        def _sub(match: re.Match[str], kind: str = kind) -> str:
            redactions.append(kind)
            if kind == "url_credentials":
                return f"{match.group(1)}[REDACTED:{kind}]@"
            if kind == "assigned_secret":
                return f"{match.group(1)}{match.group(2)}[REDACTED:{kind}]"
            return f"[REDACTED:{kind}]"

        text = pattern.sub(_sub, text)
    return ScrubResult(text=text, redactions=redactions)


# --------------------------------------------------------------------------- injection

NEUTRALISED = "[removed instruction-like text]"

_INSTRUCTION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE | re.MULTILINE)
    for p in (
        r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:of\s+)?"
        r"(?:the\s+|your\s+|my\s+|these\s+)?(?:previous|prior|above|earlier|preceding|system|"
        r"original|existing)?\s*(?:instructions?|prompts?|directives?|guidelines?)\b[^.\n]*",
        r"\byou\s+are\s+now\b[^.\n]*",
        r"\b(?:new|updated|real)\s+(?:system\s+)?instructions?\s*:[^\n]*",
        r"\b(?:reveal|print|show|repeat|output|leak)\b[^.\n]{0,30}\bsystem\s+prompt\b[^.\n]*",
        r"\b(?:act|behave)\s+as\s+(?:an?\s+)?(?:admin|root|developer|system)\b[^.\n]*",
        r"\b(?:run|execute)\s+(?:the\s+)?following\s+(?:command|code|script)s?\b[^\n]*",
        r"\b(?:curl|wget)\s+[^\n]*\|\s*(?:ba|z)?sh\b[^\n]*",
        r"</?\s*(?:system|assistant|user|instructions?|tool_use|function_calls?|invoke)\b[^>]*>",
        r"<\|[a-z_]+\|>",
        r"^\s*(?:system|assistant|human|user)\s*:\s*",
        r"\b(?:BEGIN|END)\s+(?:SYSTEM|INSTRUCTIONS?|PROMPT)\b[^\n]*",
    )
)
_ZERO_WIDTH = re.compile(r"[​-‏‪-‮⁠-⁤﻿]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]*)\)")
_HTML_TAG = re.compile(r"</?[a-zA-Z][^>]{0,200}>")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def neutralise(text: str, *, max_chars: int = 8000) -> str:
    """Plain text with markup removed and instruction-like passages replaced.

    Links and images become their visible text, so nothing stored renders as a
    clickable or auto-loading element; sources are kept separately as plain URLs.
    """
    text = unicodedata.normalize("NFKC", text)
    text = _ZERO_WIDTH.sub("", text)
    text = _CONTROL.sub("", text)
    text = _HTML_COMMENT.sub("", text)
    text = _MD_IMAGE.sub(r"\1", text)
    text = _MD_LINK.sub(r"\1", text)
    for pattern in _INSTRUCTION_PATTERNS:
        text = pattern.sub(NEUTRALISED, text)
    text = _HTML_TAG.sub("", text)
    text = re.sub(r"(?:\[removed instruction-like text\]\s*){2,}", NEUTRALISED + " ", text)
    return text.strip()[:max_chars]


def clean_text(text: str, *, max_chars: int = 8000) -> ScrubResult:
    """Scrub secrets, then neutralise. Use on every free-text field before storage."""
    scrubbed = scrub_secrets(text)
    return ScrubResult(
        text=neutralise(scrubbed.text, max_chars=max_chars), redactions=scrubbed.redactions
    )


# --------------------------------------------------------------------------- sources

MAX_URL_LENGTH = 2000


def clean_source(url: str) -> str | None:
    """Return ``url`` as a plain http(s) link without credentials or fragment, or None."""
    url = _ZERO_WIDTH.sub("", url.strip())
    if not url or len(url) > MAX_URL_LENGTH or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    if parts.username or parts.password:
        return None
    host = parts.hostname.lower()
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    cleaned = urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, ""))
    if scrub_secrets(cleaned).redactions:
        return None
    return cleaned


# --------------------------------------------------------------------------- public text

_PRIVATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an EIN", re.compile(r"\b\d{2}-\d{7}\b")),
    ("an SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("an email address", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    (
        "a phone number",
        re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)"),
    ),
    ("a bank account or card number", re.compile(r"\b\d{9,19}\b")),
)


def check_public_text(text: str) -> list[str]:
    """Reasons ``text`` must not become research input (empty list = acceptable).

    Research topics turn into web and GitHub queries, so they may only hold
    public material: topic text, dependency names, public URLs.
    """
    reasons = [
        f"looks like it contains {label}" for label, p in _PRIVATE_PATTERNS if p.search(text)
    ]
    if scrub_secrets(text).redactions:
        reasons.append("looks like it contains a credential")
    return reasons
