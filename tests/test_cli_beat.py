import pytest

from chimera import cli
from chimera.core.config import get_settings
from chimera.workers.celery_app import celery_app


def test_beat_keeps_its_schedule_where_settings_say(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []
    monkeypatch.setenv("CHIMERA_BEAT_SCHEDULE_PATH", "/app/state/celerybeat-schedule")
    get_settings.cache_clear()
    monkeypatch.setattr(celery_app, "start", lambda argv: started.append(argv))
    try:
        cli.beat()
    finally:
        get_settings.cache_clear()
    assert started == [["beat", "--loglevel=INFO", "--schedule=/app/state/celerybeat-schedule"]]
