"""Loads LLM prompt templates from the top-level ``prompts/`` directory.

Prompts never live in Python source. Each template is a Markdown file using
``string.Template`` placeholders (``$name``), so literal braces in JSON examples
need no escaping.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from string import Template

from chimera.core.config import get_settings
from chimera.core.errors import PromptNotFoundError


class PromptLoader:
    """Reads and renders prompt templates relative to a root directory."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def path_for(self, name: str) -> Path:
        """Resolve ``name`` (e.g. ``'acquisition/volume_scorer'``) to a file inside the root."""
        path = (self._root / f"{name}.md").resolve()
        if not path.is_relative_to(self._root):
            raise PromptNotFoundError(f"prompt name escapes prompts dir: {name!r}")
        if not path.is_file():
            raise PromptNotFoundError(f"no prompt at {path}")
        return path

    @lru_cache(maxsize=128)  # noqa: B019 - loader instances are long-lived singletons
    def raw(self, name: str) -> str:
        return self.path_for(name).read_text(encoding="utf-8")

    def render(self, name: str, **values: str) -> str:
        """Render a template; a missing placeholder value raises ``KeyError``."""
        return Template(self.raw(name)).substitute(values)


@lru_cache(maxsize=1)
def get_prompt_loader() -> PromptLoader:
    return PromptLoader(get_settings().prompts_dir)
