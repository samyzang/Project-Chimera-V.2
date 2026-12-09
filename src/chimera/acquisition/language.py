"""Language detection (local, ``langdetect``) and translation to English.

Translation sends text to a third-party service, so callers must never pass
quarantined (CUI-marked) text; the pipeline checks for CUI markings first.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

from langdetect import DetectorFactory, LangDetectException, detect
from pydantic import BaseModel

DetectorFactory.seed = 0  # deterministic results

_MIN_CHARS = 20
_CHUNK = 4500  # GoogleTranslator rejects inputs over 5000 characters


class Translator(Protocol):
    """Translates text into English."""

    def translate(self, text: str, *, source: str) -> str: ...


class GoogleTranslatorAdapter:
    """:class:`Translator` backed by ``deep_translator.GoogleTranslator``."""

    def translate(self, text: str, *, source: str) -> str:
        from deep_translator import GoogleTranslator

        translator = GoogleTranslator(source=source if source != "und" else "auto", target="en")
        return "\n\n".join(str(translator.translate(chunk)) for chunk in _chunks(text))


def _chunks(text: str, size: int = _CHUNK) -> list[str]:
    chunks: list[str] = []
    current = ""
    for para in text.split("\n\n"):
        while len(para) > size:
            chunks.append(para[:size])
            para = para[size:]
        if current and len(current) + len(para) + 2 > size:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks


def detect_language(text: str) -> str:
    """ISO 639-1 code of ``text``; ``'en'`` for text too short to classify."""
    if len(text.strip()) < _MIN_CHARS:
        return "en"
    try:
        return str(detect(text))
    except LangDetectException:
        return "en"


class LanguageResult(BaseModel):
    language: str
    original_text: str
    translated_text: str | None = None
    translation_error: str | None = None

    @property
    def english_text(self) -> str:
        return self.translated_text or self.original_text


async def normalize_language(
    text: str, translator: Translator | None, *, translate: bool = True
) -> LanguageResult:
    """Detect the language and translate non-English text, keeping the original."""
    language = detect_language(text)
    if language == "en" or translator is None or not translate:
        return LanguageResult(language=language, original_text=text)
    try:
        translated = await asyncio.to_thread(translator.translate, text, source=language)
    except Exception as exc:  # third-party library raises assorted errors
        return LanguageResult(
            language=language, original_text=text, translation_error=type(exc).__name__
        )
    return LanguageResult(language=language, original_text=text, translated_text=translated)
