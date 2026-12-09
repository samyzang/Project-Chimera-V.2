"""Loads the user's professional-history vault (``settings.vault_path``).

Every item that can appear as a claim in an application carries an ``id`` and
a ``verified`` flag. Only verified items are offered to the drafter, and a
draft may only cite verified ids (see :mod:`chimera.application.drafter`).
Items without an ``id`` get a positional one (``experience-0``); give stable
ids in the file so drafts stay traceable after edits.

Contact details in ``identity`` are the user's own data, not claims, and are
used for document headers and form filling. Extra identity keys (photo, date of
birth, ...) are accepted but never rendered or filled.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from chimera.application.errors import VaultError

FactKind = Literal["experience", "achievement", "education", "skill", "certification", "language"]


class Fact(BaseModel):
    """One verified, citable statement derived from the vault."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: FactKind
    text: str


class Identity(BaseModel):
    """Contact details. Unknown keys are kept but never used."""

    model_config = ConfigDict(extra="allow")

    full_name: str
    email: str
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    website: str | None = None
    work_authorization: list[str] = Field(default_factory=list)

    @property
    def first_name(self) -> str:
        return self.full_name.split()[0] if self.full_name.split() else ""

    @property
    def last_name(self) -> str:
        parts = self.full_name.split()
        return " ".join(parts[1:]) if len(parts) > 1 else ""


class _Item(BaseModel):
    id: str
    verified: bool = False


class Achievement(_Item):
    text: str


class Experience(_Item):
    company: str
    title: str
    start: str = Field(description="YYYY-MM")
    end: str | None = Field(default=None, description="YYYY-MM, or null if current")
    location: str | None = None
    achievements: list[Achievement] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _achievement_ids(cls, data: Any) -> Any:
        """Accept plain-string achievements; they inherit the role's ``verified`` flag."""
        if not isinstance(data, dict):
            return data
        parent = data.get("id", "experience")
        items = []
        for i, a in enumerate(data.get("achievements") or []):
            if isinstance(a, str):
                a = {"text": a, "verified": data.get("verified", False)}
            if isinstance(a, dict) and "id" not in a:
                a = {**a, "id": f"{parent}-a{i + 1}"}
            items.append(a)
        return {**data, "achievements": items}

    @property
    def is_current(self) -> bool:
        return self.end is None


class Education(_Item):
    institution: str
    degree: str
    year: int | None = None


class Skill(_Item):
    name: str


class Certification(_Item):
    name: str
    issuer: str | None = None
    year: int | None = None
    expires: str | None = None


class LanguageSkill(_Item):
    language: str
    level: str = Field(description="'native' or a CEFR level such as 'C1'")


_SECTIONS = ("experience", "education", "skills", "certifications", "languages")


class ProfessionalHistory(BaseModel):
    """The whole vault file."""

    identity: Identity
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    languages: list[LanguageSkill] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _assign_ids(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for section in _SECTIONS:
            items = []
            for i, item in enumerate(out.get(section) or []):
                if isinstance(item, str):  # bare skill name
                    item = {"name": item}
                if isinstance(item, dict) and "id" not in item:
                    item = {**item, "id": f"{section}-{i}"}
                items.append(item)
            out[section] = items
        return out

    @model_validator(mode="after")
    def _unique_ids(self) -> ProfessionalHistory:
        seen: set[str] = set()
        for item in self._all_items():
            if item.id in seen:
                raise ValueError(f"duplicate vault id {item.id!r}")
            seen.add(item.id)
        return self

    def _all_items(self) -> list[_Item]:
        items: list[_Item] = []
        for exp in self.experience:
            items.append(exp)
            items.extend(exp.achievements)
        items.extend(self.education)
        items.extend(self.skills)
        items.extend(self.certifications)
        items.extend(self.languages)
        return items

    def verified_facts(self) -> dict[str, Fact]:
        """Every citable fact, keyed by id. Unverified items are left out.

        An achievement is citable only if both it and its role are verified.
        """
        facts: dict[str, Fact] = {}
        for exp in self.experience:
            if not exp.verified:
                continue
            end = exp.end or "present"
            facts[exp.id] = Fact(
                id=exp.id,
                kind="experience",
                text=f"{exp.title} at {exp.company}, {exp.start} to {end}",
            )
            for a in exp.achievements:
                if a.verified:
                    facts[a.id] = Fact(
                        id=a.id, kind="achievement", text=f"At {exp.company}: {a.text}"
                    )
        for ed in self.education:
            if ed.verified:
                year = f", {ed.year}" if ed.year else ""
                facts[ed.id] = Fact(
                    id=ed.id, kind="education", text=f"{ed.degree}, {ed.institution}{year}"
                )
        for s in self.skills:
            if s.verified:
                facts[s.id] = Fact(id=s.id, kind="skill", text=s.name)
        for c in self.certifications:
            if c.verified:
                issuer = f" ({c.issuer})" if c.issuer else ""
                facts[c.id] = Fact(id=c.id, kind="certification", text=f"{c.name}{issuer}")
        for lang in self.languages:
            if lang.verified:
                facts[lang.id] = Fact(
                    id=lang.id, kind="language", text=f"{lang.language}: {lang.level}"
                )
        return facts

    def verified_experience(self) -> list[Experience]:
        return [e for e in self.experience if e.verified]

    def facts_block(self) -> str:
        """Verified facts as ``[id] text`` lines, for prompts."""
        return "\n".join(f"[{f.id}] ({f.kind}) {f.text}" for f in self.verified_facts().values())


def load_vault(path: Path | None = None) -> ProfessionalHistory:
    """Read and validate the vault.

    Args:
        path: Defaults to ``settings.vault_path``.

    Raises:
        VaultError: The file is missing, not JSON, or does not match the schema.
    """
    if path is None:
        from chimera.core.config import get_settings

        path = get_settings().vault_path
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise VaultError(
            f"no vault at {path}; copy vault/professional_history.example.json"
        ) from exc
    except json.JSONDecodeError as exc:
        raise VaultError(f"vault {path} is not valid JSON: {exc}") from exc
    try:
        return ProfessionalHistory.model_validate(raw)
    except ValidationError as exc:
        raise VaultError(f"vault {path} is invalid: {exc}") from exc
