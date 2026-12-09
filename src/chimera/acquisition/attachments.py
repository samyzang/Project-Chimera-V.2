"""Download SAM.gov solicitation attachments and extract their text, within strict limits.

The Get Opportunities v2 API lists each notice's attachments in ``resourceLinks``
("Direct URL to download attachments in the opportunity", an array of strings;
https://open.gsa.gov/api/get-opportunities-public-api/). The links point at
``sam.gov``; the API key is added to the query only for SAM's own hosts, never to
any other host, and is never logged or stored.

Only PDF, DOCX and plain-text files are read. Every attachment that is too big,
too slow, of another type, or that cannot be parsed becomes a reason in
``RawOpportunity.document_issues``; the GovCon gate then holds the notice for a
human instead of clearing it on partial text.
"""

from __future__ import annotations

import hashlib
import io
import logging
import posixpath
import zipfile
from dataclasses import dataclass
from email.message import Message
from typing import Final
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import anyio
import httpx
from pydantic import SecretStr

from chimera.acquisition.settings import AcquisitionSettings
from chimera.acquisition.sources.base import (
    Attachment,
    RawOpportunity,
    SourcePolicyError,
    ensure_fetch_allowed,
)
from chimera.acquisition.sources.sam_gov import RequestBudget
from chimera.core.errors import ChimeraError

logger = logging.getLogger(__name__)

# Hosts that receive the SAM API key. Exact names only.
SAM_KEY_HOSTS: Final = frozenset({"sam.gov", "api.sam.gov"})
_SECRET_PARAMS: Final = frozenset({"api_key", "token"})
_GENERIC_TYPES: Final = frozenset({"application/octet-stream", "binary/octet-stream"})
_DOCX_TYPE: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Minimum characters of text a PDF or DOCX must yield; less suggests a scanned image.
_MIN_TEXT_CHARS: Final = 20


@dataclass(frozen=True)
class _Kind:
    name: str
    extension: str
    content_types: frozenset[str]
    magic: bytes | None


KINDS: Final = {
    ".pdf": _Kind("pdf", ".pdf", frozenset({"application/pdf", "application/x-pdf"}), b"%PDF-"),
    ".docx": _Kind("docx", ".docx", frozenset({_DOCX_TYPE}), b"PK\x03\x04"),
    ".txt": _Kind("txt", ".txt", frozenset({"text/plain"}), None),
}


class AttachmentError(ChimeraError):
    """An attachment could not be downloaded or its text extracted. The message is the reason."""


@dataclass(frozen=True)
class AttachmentLimits:
    max_bytes: int = 25 * 1024 * 1024
    timeout_s: float = 60.0
    max_per_notice: int = 15
    max_pdf_pages: int = 500
    max_text_chars: int = 2_000_000

    @classmethod
    def from_settings(cls, settings: AcquisitionSettings) -> AttachmentLimits:
        return cls(
            max_bytes=settings.sam_gov_attachment_max_bytes,
            timeout_s=settings.sam_gov_attachment_timeout_s,
            max_per_notice=settings.sam_gov_attachment_max_per_notice,
            max_pdf_pages=settings.sam_gov_attachment_max_pdf_pages,
            max_text_chars=settings.sam_gov_attachment_max_text_chars,
        )


def redact_url(url: str) -> str:
    """``url`` without credential query parameters (safe to log and store)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)]
    kept = [(k, v) for k, v in query if k.lower() not in _SECRET_PARAMS]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def _with_key(url: str, api_key: SecretStr | None) -> str:
    parts = urlsplit(url)
    if api_key is None or (parts.hostname or "").lower() not in SAM_KEY_HOSTS:
        return url
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() != "api_key"  # SAM links can carry a placeholder such as api_key=null
    ]
    query.append(("api_key", api_key.get_secret_value()))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _filename(response: httpx.Response) -> str:
    header = response.headers.get("content-disposition")
    name: str | None = None
    if header:
        message = Message()
        message["content-disposition"] = header
        name = message.get_filename()
    if not name:
        name = unquote(posixpath.basename(response.url.path))
    # Keep the last path component only; names come from the remote side.
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:255] or "attachment"


def _kind_for(name: str) -> _Kind:
    extension = posixpath.splitext(name.lower())[1]
    kind = KINDS.get(extension)
    if kind is None:
        allowed = ", ".join(sorted(KINDS))
        raise AttachmentError(
            f"file type '{extension or 'none'}' is not on the allowlist ({allowed})"
        )
    return kind


def _check_content_type(kind: _Kind, header: str | None) -> str:
    content_type = (header or "").split(";", 1)[0].strip().lower()
    if content_type in kind.content_types:
        return content_type
    if content_type in _GENERIC_TYPES and kind.magic is not None:
        return content_type  # accepted only if the file's signature matches (checked later)
    raise AttachmentError(
        f"content type '{content_type or 'missing'}' is not allowed for a {kind.name} file"
    )


def _check_signature(kind: _Kind, data: bytes) -> None:
    if kind.magic is not None and not data.startswith(kind.magic):
        raise AttachmentError(f"content is not a {kind.name} file (signature mismatch)")


def _pdf_text(data: bytes, limits: AttachmentLimits) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise AttachmentError("PDF is encrypted")
    if len(reader.pages) > limits.max_pdf_pages:
        raise AttachmentError(f"PDF has {len(reader.pages)} pages (limit {limits.max_pdf_pages})")
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes, limits: AttachmentLimits) -> str:
    import docx
    from docx.oxml.ns import qn

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        unpacked = sum(info.file_size for info in archive.infolist())
    if unpacked > limits.max_bytes * 10:
        raise AttachmentError("DOCX expands to more than ten times the size limit")
    document = docx.Document(io.BytesIO(data))
    # Body, headers, footers, footnotes and endnotes: CUI banners sit in headers/footers.
    lines: list[str] = []
    for part in document.part.package.iter_parts():
        name = str(part.partname)
        if not name.startswith("/word/") or not name.endswith(".xml"):
            continue
        stem = posixpath.basename(name)
        if not stem.startswith(("document", "header", "footer", "footnotes", "endnotes")):
            continue
        element = getattr(part, "element", None)
        if element is None:
            continue
        for paragraph in element.iter(qn("w:p")):
            text = "".join(t.text or "" for t in paragraph.iter(qn("w:t")))
            if text.strip():
                lines.append(text)
    return "\n".join(lines)


def _txt_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise AttachmentError("text file contains binary data")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def extract_text(data: bytes, kind_extension: str, limits: AttachmentLimits | None = None) -> str:
    """Text of a PDF, DOCX or TXT file.

    Raises:
        AttachmentError: The type is not allowed, the content does not match it, it
            cannot be parsed, or it yields no (or too much) text.
    """
    limits = limits or AttachmentLimits()
    kind = KINDS.get(kind_extension.lower())
    if kind is None:
        raise AttachmentError(f"file type '{kind_extension}' is not on the allowlist")
    _check_signature(kind, data)
    try:
        if kind.name == "pdf":
            text = _pdf_text(data, limits)
        elif kind.name == "docx":
            text = _docx_text(data, limits)
        else:
            text = _txt_text(data)
    except AttachmentError:
        raise
    except Exception as exc:  # any parser failure is a reason to hold, never to pass
        raise AttachmentError(f"{kind.name} could not be parsed ({type(exc).__name__})") from exc
    if kind.name != "txt" and len(text.strip()) < _MIN_TEXT_CHARS:
        raise AttachmentError(f"{kind.name} has no extractable text (a scanned image?)")
    if len(text) > limits.max_text_chars:
        raise AttachmentError(
            f"{kind.name} yields {len(text)} characters of text (limit {limits.max_text_chars})"
        )
    return text


class AttachmentFetcher:
    """Downloads attachments listed on an opportunity and extracts their text.

    Args:
        client: HTTP client.
        api_key: SAM API key, added only to links on :data:`SAM_KEY_HOSTS`.
        limits: Size, time, count and parsing limits.
        budget: Downloads allowed this run across all notices.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr | None,
        limits: AttachmentLimits | None = None,
        budget: RequestBudget | None = None,
    ) -> None:
        self._client = client
        self._key = api_key
        self.limits = limits or AttachmentLimits()
        self.budget = budget or RequestBudget(25)

    async def collect(self, item: RawOpportunity) -> RawOpportunity:
        """``item`` with its listed attachments downloaded, or a reason for each one missed."""
        links = list(dict.fromkeys(item.attachment_links or []))
        attachments = list(item.attachments)
        issues = list(item.document_issues)
        limit = self.limits.max_per_notice
        if len(links) > limit:
            issues.append(
                f"{len(links) - limit} of {len(links)} attachments not downloaded "
                f"(limit {limit} per notice)"
            )
            links = links[:limit]
        for url in links:
            try:
                attachments.append(await self.fetch(url))
            except AttachmentError as exc:
                logger.warning("attachment %s not scanned: %s", redact_url(url), exc)
                issues.append(f"attachment {redact_url(url)}: {exc}")
        return item.model_copy(update={"attachments": attachments, "document_issues": issues})

    async def fetch(self, url: str) -> Attachment:
        """Download one attachment and extract its text.

        Raises:
            AttachmentError: With the reason, for any failure.
        """
        if urlsplit(url).scheme != "https":
            raise AttachmentError("link is not https")
        try:
            ensure_fetch_allowed(url)
        except SourcePolicyError as exc:
            raise AttachmentError(str(exc)) from exc
        if not self.budget.take():
            raise AttachmentError("the attachment download budget for this run is used up")
        try:
            with anyio.fail_after(self.limits.timeout_s):
                name, kind, content_type, data = await self._download(url)
        except TimeoutError as exc:
            raise AttachmentError(f"download took longer than {self.limits.timeout_s:g}s") from exc
        except httpx.HTTPStatusError as exc:
            raise AttachmentError(f"download returned HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            # Never echo the exception text: it can carry the URL with the api_key.
            raise AttachmentError(f"download failed ({type(exc).__name__})") from exc
        text = await anyio.to_thread.run_sync(extract_text, data, kind.extension, self.limits)
        return Attachment(
            name=name,
            text=text,
            url=redact_url(url),
            content_type=content_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    async def _download(self, url: str) -> tuple[str, _Kind, str, bytes]:
        async with self._client.stream(
            "GET", _with_key(url, self._key), follow_redirects=True
        ) as response:
            response.raise_for_status()
            final = str(response.url)
            if response.url.scheme != "https":
                raise AttachmentError("download was redirected off https")
            try:
                ensure_fetch_allowed(final)
            except SourcePolicyError as exc:
                raise AttachmentError(str(exc)) from exc
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > self.limits.max_bytes:
                raise AttachmentError(
                    f"file is {int(declared)} bytes (limit {self.limits.max_bytes})"
                )
            name = _filename(response)
            kind = _kind_for(name)
            content_type = _check_content_type(kind, response.headers.get("content-type"))
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > self.limits.max_bytes:
                    raise AttachmentError(
                        f"file is larger than the limit of {self.limits.max_bytes} bytes"
                    )
        data = bytes(buffer)
        _check_signature(kind, data)
        return name, kind, content_type, data
