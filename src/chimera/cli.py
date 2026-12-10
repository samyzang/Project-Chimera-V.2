"""``chimera`` command-line entry point: run the API, workers and migrations."""

from __future__ import annotations

import subprocess
import sys

import typer

from chimera import __version__
from chimera.core.config import PROJECT_ROOT, get_settings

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
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
