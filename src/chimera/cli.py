"""``chimera`` command-line entry point: run the API, workers and migrations."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import typer

from chimera import __version__
from chimera.core.config import PROJECT_ROOT, get_settings

if TYPE_CHECKING:
    from chimera.application.vault import ProfessionalHistory

app = typer.Typer(help="Project Chimera control CLI.", no_args_is_help=True)


@app.command()
def serve(reload: bool = typer.Option(False, help="Auto-reload on code changes.")) -> None:
    """Run the HITL Command Center API."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "chimera.api.app:app", host=settings.api_host, port=settings.api_port, reload=reload
    )


@app.command()
def worker(
    queues: str = typer.Option("celery,swarm,execution,acquisition", help="Queues to consume."),
) -> None:
    """Run a Celery worker."""
    from chimera.workers.celery_app import celery_app

    celery_app.worker_main(["worker", "--loglevel=INFO", "-Q", queues])


@app.command()
def beat() -> None:
    """Run the Celery beat scheduler (approval sweeps, inbox polling)."""
    from chimera.core.config import get_settings
    from chimera.workers.celery_app import celery_app

    schedule = get_settings().beat_schedule_path
    celery_app.start(["beat", "--loglevel=INFO", f"--schedule={schedule}"])


@app.command()
def migrate(revision: str = typer.Argument("head")) -> None:
    """Apply database migrations up to ``revision``."""
    raise typer.Exit(
        subprocess.call(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-m", "alembic", "upgrade", revision], cwd=PROJECT_ROOT
        )
    )


@app.command()
def fill(
    url: str = typer.Argument(..., help="The application page to open."),
    workday: bool = typer.Option(False, help="Allow a Workday page (off by default)."),
    browser: str | None = typer.Option(None, help='Installed browser channel, e.g. "chrome".'),
) -> None:
    """Fill an application form's contact fields from your vault. You submit it.

    Opens a visible browser at URL. Sign in or move to the right page, then press
    Enter here: that keypress is the one-time "fill this page" action. Chimera fills
    empty contact fields, never clicks anything, and stops at a CAPTCHA.
    """
    import asyncio

    from chimera.application.form_filler import check_domain
    from chimera.application.vault import load_vault
    from chimera.core.errors import ChimeraError

    try:
        check_domain(url, allow_workday=workday)  # refuse excluded sites before opening
        asyncio.run(_assisted_fill(load_vault(), url, workday=workday, browser=browser))
    except ChimeraError as exc:
        typer.echo(f"Stopped: {exc}", err=True)
        raise typer.Exit(1) from exc


async def _assisted_fill(
    vault: ProfessionalHistory, url: str, *, workday: bool, browser: str | None
) -> None:
    import asyncio

    from chimera.application.form_filler import AssistedFormFiller, UserFillAction

    filler = AssistedFormFiller(vault, allow_workday=workday, browser_channel=browser)
    try:
        page = await filler.open()
        await page.goto(url)
        await asyncio.to_thread(input, "Open the form in the browser, then press Enter to fill: ")
        report = await filler.fill_page(page, UserFillAction(url=page.url, confirmed=True))
        keys = ", ".join(f.key for f in report.filled)
        lines = [f"Filled {len(report.filled)} field(s): {keys}"]
        lines += [f"Left for you: {s.description} ({s.reason})" for s in report.skipped]
        lines += [f"Warning: {w}" for w in report.warnings]
        lines.append(report.next_step)
        typer.echo("\n".join(lines))
        await asyncio.to_thread(input, "Press Enter to close the browser when you are done: ")
    finally:
        await filler.close()


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
