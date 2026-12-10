"""Regional resume/CV conventions and rendering to Markdown and ``.docx``.

* ``US_RESUME``: name as title, no photo, date of birth, marital status or
  nationality (US anti-discrimination practice), "Experience" headings.
* ``UK_CV``: "Curriculum Vitae", personal profile, employment history, long
  month names, no photo or date of birth (Equality Act practice).
* ``EUROPASS_CV``: Europass section order (personal information, work
  experience, education and training, language skills with CEFR levels),
  ``MM/YYYY`` dates. Europass allows a photo and birth date, but Chimera never
  renders them.

Renderers only read the named fields of :class:`ResumeDocument`; nothing else
from the vault can reach the output.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Final

from pydantic import BaseModel, Field


class RegionalFormat(StrEnum):
    US_RESUME = "US_RESUME"
    UK_CV = "UK_CV"
    EUROPASS_CV = "EUROPASS_CV"


_UK_TERMS: Final = (
    "united kingdom",
    "uk",
    "u.k.",
    "great britain",
    "england",
    "scotland",
    "wales",
    "northern ireland",
    "london",
    "manchester",
    "edinburgh",
)
_EU_COUNTRIES: Final = {
    "austria": "at",
    "belgium": "be",
    "bulgaria": "bg",
    "croatia": "hr",
    "cyprus": "cy",
    "czechia": "cz",
    "czech republic": "cz",
    "denmark": "dk",
    "estonia": "ee",
    "finland": "fi",
    "france": "fr",
    "germany": "de",
    "deutschland": "de",
    "greece": "gr",
    "hungary": "hu",
    "ireland": "ie",
    "italy": "it",
    "latvia": "lv",
    "lithuania": "lt",
    "luxembourg": "lu",
    "malta": "mt",
    "netherlands": "nl",
    "poland": "pl",
    "portugal": "pt",
    "romania": "ro",
    "slovakia": "sk",
    "slovenia": "si",
    "spain": "es",
    "sweden": "se",
    "norway": "no",
    "iceland": "is",
    "liechtenstein": "li",
    "switzerland": "ch",
}
_EU_TERMS: Final = ("european union", "europe", "emea", "eu", "eea")
_EU_LANGUAGES: Final = frozenset(
    "de fr es it nl pt pl sv da fi el cs sk sl hu ro bg hr et lv lt mt ga nb no is".split()
)


def _mentions(text: str, terms: Iterable[str]) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", text) for t in terms)


def _codes(text: str) -> set[str]:
    """Comma- or dash-separated parts that are exactly two letters (``"Paris, FR"``)."""
    return {p.strip() for p in re.split(r"[,;/()|]| - | \u2013 ", text) if len(p.strip()) == 2}


def choose_format(location: str | None, language: str | None) -> RegionalFormat:
    """Pick the CV convention for an opportunity from its location and language.

    Location wins over language; a non-English EU language with no recognised
    location picks Europass. Anything else defaults to a US resume.
    """
    loc = (location or "").lower()
    lang = (language or "en").lower().replace("_", "-")
    codes = _codes(loc)
    if _mentions(loc, _UK_TERMS) or codes & {"uk", "gb"} or lang == "en-gb":
        return RegionalFormat.UK_CV
    if _mentions(loc, (*_EU_COUNTRIES, *_EU_TERMS)) or codes & set(_EU_COUNTRIES.values()):
        return RegionalFormat.EUROPASS_CV
    if _mentions(loc, ("us", "usa", "u.s.", "united states", "america")):
        return RegionalFormat.US_RESUME
    if lang.split("-")[0] in _EU_LANGUAGES or lang == "en-ie":
        return RegionalFormat.EUROPASS_CV
    return RegionalFormat.US_RESUME


# --- Document model ---------------------------------------------------------


class ExperienceEntry(BaseModel):
    title: str
    company: str
    start: str
    end: str | None = None
    location: str | None = None
    bullets: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    degree: str
    institution: str
    year: int | None = None


class LanguageEntry(BaseModel):
    language: str
    level: str


class ResumeDocument(BaseModel):
    """Everything a resume may show. Built only from verified vault data."""

    full_name: str
    email: str
    phone: str | None = None
    location: str | None = None
    links: list[str] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[LanguageEntry] = Field(default_factory=list)


class CoverLetterDocument(BaseModel):
    full_name: str
    email: str
    phone: str | None = None
    organization: str | None = None
    role: str
    paragraphs: list[str]


class Item(BaseModel):
    """A block inside a section: optional heading lines, then text or bullets."""

    heading: str | None = None
    subheading: str | None = None
    text: str | None = None
    bullets: list[str] = Field(default_factory=list)


class Section(BaseModel):
    heading: str
    items: list[Item]


class Layout(BaseModel):
    title: str
    subtitle: str | None = None
    header_lines: list[str] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    footer: str | None = None


_MONTHS: Final = (
    "January February March April May June July August September October November December"
).split()


def format_period(start: str, end: str | None, fmt: RegionalFormat) -> str:
    def one(value: str) -> str:
        m = re.fullmatch(r"(\d{4})-(\d{2})", value)
        if not m:
            return value
        year, month = m.group(1), int(m.group(2))
        if fmt is RegionalFormat.EUROPASS_CV:
            return f"{month:02d}/{year}"
        name = _MONTHS[month - 1]
        return f"{name} {year}" if fmt is RegionalFormat.UK_CV else f"{name[:3]} {year}"

    present = "Current" if fmt is RegionalFormat.EUROPASS_CV else "Present"
    return f"{one(start)} \u2013 {one(end) if end else present}"


def _contact(doc: ResumeDocument) -> list[str]:
    return [x for x in (doc.location, doc.email, doc.phone, *doc.links) if x]


def layout_resume(doc: ResumeDocument, fmt: RegionalFormat) -> Layout:
    """Arrange a resume under the conventions of ``fmt``."""
    exp_items = [
        Item(
            heading=f"{e.title}, {e.company}",
            subheading=" | ".join(x for x in (format_period(e.start, e.end, fmt), e.location) if x),
            bullets=e.bullets,
        )
        for e in doc.experience
    ]
    edu_items = [
        Item(heading=e.degree, subheading=f"{e.institution}{f', {e.year}' if e.year else ''}")
        for e in doc.education
    ]
    sections: list[Section] = []

    def add(heading: str, items: list[Item]) -> None:
        if items:
            sections.append(Section(heading=heading, items=items))

    summary = [Item(text=" ".join(doc.summary))] if doc.summary else []
    skills = [Item(text=", ".join(doc.skills))] if doc.skills else []
    certs = [Item(bullets=doc.certifications)] if doc.certifications else []

    if fmt is RegionalFormat.EUROPASS_CV:
        personal = [Item(text=f"{label}: {v}") for label, v in _europass_personal(doc) if v]
        add("Personal Information", personal)
        add("About Me", summary)
        add("Work Experience", exp_items)
        add("Education and Training", edu_items)
        native = [lang.language for lang in doc.languages if lang.level.lower() == "native"]
        other = [f"{lg.language}: {lg.level}" for lg in doc.languages if lg not in _natives(doc)]
        lang_items = []
        if native:
            lang_items.append(Item(text=f"Mother tongue(s): {', '.join(native)}"))
        if other:
            lang_items.append(Item(heading="Other language(s) (CEFR)", bullets=other))
        add("Language Skills", lang_items)
        add("Digital and Professional Skills", skills)
        add("Certifications", certs)
        return Layout(title="Curriculum Vitae", subtitle=doc.full_name, sections=sections)

    languages = (
        [Item(text=", ".join(f"{lg.language} ({lg.level})" for lg in doc.languages))]
        if doc.languages
        else []
    )
    if fmt is RegionalFormat.UK_CV:
        add("Personal Profile", summary)
        add("Employment History", exp_items)
        add("Education", edu_items)
        add("Key Skills", skills)
        add("Certifications", certs)
        add("Languages", languages)
        return Layout(
            title=doc.full_name,
            subtitle="Curriculum Vitae",
            header_lines=[" | ".join(_contact(doc))],
            sections=sections,
            footer="References available on request.",
        )

    add("Summary", summary)
    add("Experience", exp_items)
    add("Education", edu_items)
    add("Skills", skills)
    add("Certifications", certs)
    add("Languages", languages)
    return Layout(title=doc.full_name, header_lines=[" | ".join(_contact(doc))], sections=sections)


def _natives(doc: ResumeDocument) -> list[LanguageEntry]:
    return [lang for lang in doc.languages if lang.level.lower() == "native"]


def _europass_personal(doc: ResumeDocument) -> list[tuple[str, str | None]]:
    return [
        ("Name", doc.full_name),
        ("Address", doc.location),
        ("Email", doc.email),
        ("Telephone", doc.phone),
        *(("Website", link) for link in doc.links),
    ]


def layout_cover_letter(doc: CoverLetterDocument, fmt: RegionalFormat) -> Layout:
    salutation, closing = {
        RegionalFormat.US_RESUME: ("Dear Hiring Manager,", "Sincerely,"),
        RegionalFormat.UK_CV: ("Dear Hiring Manager,", "Yours faithfully,"),
        RegionalFormat.EUROPASS_CV: ("Dear Hiring Team,", "Kind regards,"),
    }[fmt]
    items = [Item(text=salutation), *(Item(text=p) for p in doc.paragraphs)]
    items.append(Item(text=f"{closing}\n{doc.full_name}"))
    subject = f"Application: {doc.role}" + (f", {doc.organization}" if doc.organization else "")
    return Layout(
        title=doc.full_name,
        header_lines=[" | ".join(x for x in (doc.email, doc.phone) if x)],
        sections=[Section(heading=subject, items=items)],
    )


# --- Renderers --------------------------------------------------------------


def render_markdown(layout: Layout) -> str:
    out = [f"# {layout.title}"]
    if layout.subtitle:
        out.append(f"_{layout.subtitle}_")
    out.extend(layout.header_lines)
    for section in layout.sections:
        out.append(f"\n## {section.heading}")
        for item in section.items:
            if item.heading:
                out.append(f"\n**{item.heading}**")
            if item.subheading:
                out.append(f"_{item.subheading}_")
            if item.text:
                out.append(f"\n{item.text}")
            if item.bullets:
                out.append("")
                out.extend(f"- {b}" for b in item.bullets)
    if layout.footer:
        out.append(f"\n{layout.footer}")
    return "\n".join(out).strip() + "\n"


def render_docx(layout: Layout, path: Path) -> Path:
    """Write ``layout`` as a Word document and return ``path``."""
    from docx import Document

    document = Document()
    document.add_heading(layout.title, level=0)
    if layout.subtitle:
        document.add_paragraph().add_run(layout.subtitle).italic = True
    for line in layout.header_lines:
        document.add_paragraph(line)
    for section in layout.sections:
        document.add_heading(section.heading, level=1)
        for item in section.items:
            if item.heading:
                document.add_paragraph().add_run(item.heading).bold = True
            if item.subheading:
                document.add_paragraph().add_run(item.subheading).italic = True
            if item.text:
                document.add_paragraph(item.text)
            for bullet in item.bullets:
                document.add_paragraph(bullet, style="List Bullet")
    if layout.footer:
        document.add_paragraph(layout.footer)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
    return path
