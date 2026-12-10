"""Read-only access to the public parts of the repository the Advisor may use.

This is the only way the Advisor reads files. It reads an allowlist (README,
CLAUDE.md, ``.env.example``, ``research_notes/``, module docstrings, and the two
lockfiles for dependency names) and nothing else: no vault, no workspaces, no
reports, no database. It never writes.
"""

from __future__ import annotations

import ast
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from chimera.core.config import PROJECT_ROOT

DOC_FILES = ("README.md", "CLAUDE.md", ".env.example")
RESEARCH_NOTES_DIR = "research_notes"
SOURCE_DIR = "src/chimera"
PYPROJECT = "pyproject.toml"
UV_LOCK = "uv.lock"
NPM_LOCK = "frontend/package-lock.json"
NPM_MANIFEST = "frontend/package.json"
WATCHED_PACKAGES = ("langgraph", "anthropic", "fastapi", "sqlalchemy", "celery", "vue")

_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


@dataclass(frozen=True)
class Doc:
    path: str  # repository-relative, used as the citation ref
    text: str


@dataclass(frozen=True)
class Dependency:
    name: str
    version: str | None
    ecosystem: str  # "pip" or "npm"
    watched: bool


@dataclass(frozen=True)
class Gap:
    path: str
    section: str
    text: str


class RepoReader:
    def __init__(self, root: Path = PROJECT_ROOT) -> None:
        self._root = root.resolve()

    def _read(self, rel: str) -> str | None:
        path = (self._root / rel).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            return None
        return path.read_text(encoding="utf-8", errors="replace")

    # ------------------------------------------------------------------ docs

    def research_note_paths(self) -> list[str]:
        base = (self._root / RESEARCH_NOTES_DIR).resolve()
        if not base.is_dir() or not base.is_relative_to(self._root):
            return []
        return sorted(
            str(p.relative_to(self._root))
            for p in base.rglob("*.md")
            if p.resolve().is_relative_to(base)
        )

    def docs(self) -> list[Doc]:
        """Every allowlisted document, in a stable order."""
        out: list[Doc] = []
        for rel in (*DOC_FILES, *self.research_note_paths()):
            text = self._read(rel)
            if text:
                out.append(Doc(rel, text))
        out.extend(self.module_docstrings())
        return out

    def module_docstrings(self) -> list[Doc]:
        """Only each module's own docstring, never its code."""
        base = (self._root / SOURCE_DIR).resolve()
        if not base.is_dir():
            return []
        out: list[Doc] = []
        for path in sorted(base.rglob("*.py")):
            if not path.resolve().is_relative_to(base):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            doc = ast.get_docstring(tree)
            if doc:
                out.append(Doc(f"{path.relative_to(self._root)} (docstring)", doc))
        return out

    # ------------------------------------------------------------------ dependencies

    def python_dependencies(self) -> list[Dependency]:
        pyproject = self._read(PYPROJECT)
        lock = self._read(UV_LOCK)
        if pyproject is None:
            return []
        direct: list[str] = []
        for req in tomllib.loads(pyproject).get("project", {}).get("dependencies", []):
            match = _REQ_NAME.match(req)
            if match:
                direct.append(match.group(1).lower())
        versions: dict[str, str] = {}
        if lock is not None:
            for package in tomllib.loads(lock).get("package", []):
                name = str(package.get("name", "")).lower()
                if name and "version" in package:
                    versions[name] = str(package["version"])
        return [
            Dependency(name, versions.get(name), "pip", name in WATCHED_PACKAGES)
            for name in sorted(set(direct))
        ]

    def npm_dependencies(self) -> list[Dependency]:
        manifest = self._read(NPM_MANIFEST)
        lock = self._read(NPM_LOCK)
        if manifest is None:
            return []
        data = json.loads(manifest)
        direct = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
        packages = json.loads(lock).get("packages", {}) if lock is not None else {}
        out = []
        for name in sorted(direct):
            entry = packages.get(f"node_modules/{name}", {})
            version = entry.get("version") if isinstance(entry, dict) else None
            out.append(Dependency(name, version, "npm", name in WATCHED_PACKAGES))
        return out

    # ------------------------------------------------------------------ research gaps

    def research_gaps(self) -> list[Gap]:
        """Bullets under each ``### Gaps`` heading in the research notes."""
        gaps: list[Gap] = []
        for rel in self.research_note_paths():
            text = self._read(rel) or ""
            section = ""
            in_gaps = False
            for line in text.splitlines():
                if line.startswith("## "):
                    section = line[3:].strip()
                    in_gaps = False
                elif line.startswith("### "):
                    in_gaps = line[4:].strip().lower().startswith("gaps")
                elif in_gaps and line.lstrip().startswith(("- ", "* ")):
                    gaps.append(Gap(rel, section, line.strip()[2:].strip()))
        return gaps
