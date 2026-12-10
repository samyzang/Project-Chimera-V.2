"""``chimera fill``: user-started, one fill per keypress, never submits."""

from typing import Any, ClassVar

import pytest
from typer.testing import CliRunner

from chimera import cli
from chimera.application import form_filler, vault
from chimera.application.form_filler import FillReport, PlannedFill, SkippedField


class _Page:
    url = "https://boards.greenhouse.io/acme/jobs/1"

    async def goto(self, url: str) -> None:
        self.url = url


class _Filler:
    instances: ClassVar[list["_Filler"]] = []

    def __init__(self, _vault: object, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.actions: list[form_filler.UserFillAction] = []
        self.closed = False
        _Filler.instances.append(self)

    async def open(self) -> _Page:
        return _Page()

    async def fill_page(self, page: _Page, action: form_filler.UserFillAction) -> FillReport:
        self.actions.append(action)
        return FillReport(
            url=page.url,
            filled=[PlannedFill(selector="#e", key="email", value="x")],
            skipped=[
                SkippedField(selector="#s", description="Sponsorship", reason="legal question")
            ],
            warnings=[],
        )

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> type[_Filler]:
    _Filler.instances.clear()
    monkeypatch.setattr(form_filler, "AssistedFormFiller", _Filler)
    monkeypatch.setattr(vault, "load_vault", lambda: object())
    return _Filler


def test_excluded_sites_are_refused_before_a_browser_opens(fake: type[_Filler]) -> None:
    result = CliRunner().invoke(cli.app, ["fill", "https://www.linkedin.com/jobs/view/1"])
    assert result.exit_code == 1
    assert "linkedin.com" in result.output
    assert fake.instances == []


def test_fill_runs_once_on_the_users_keypress_and_closes(fake: type[_Filler]) -> None:
    url = "https://boards.greenhouse.io/acme/jobs/1"
    result = CliRunner().invoke(cli.app, ["fill", url], input="\n\n")
    assert result.exit_code == 0, result.output
    (filler,) = fake.instances
    assert len(filler.actions) == 1 and filler.actions[0].confirmed
    assert filler.closed
    assert "Filled 1 field(s): email" in result.output
    assert "Sponsorship (legal question)" in result.output
    assert "submit the form yourself" in result.output
