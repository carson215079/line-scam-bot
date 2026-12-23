"""排程：遲到不漏推、重啟會補推、本機執行不會動到正式排程。"""
import runpy
from datetime import datetime
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

import scheduler.daily_job as daily_job


def _jobs(hour, minute=0):
    now = datetime(2026, 12, 23, hour, minute, tzinfo=ZoneInfo("Asia/Taipei"))
    sched = daily_job.get_scheduler(MagicMock(), now=now)
    sched.start(paused=True)
    try:
        return {job.id: job for job in sched.get_jobs()}
    finally:
        sched.shutdown(wait=False)


def test_jobs_tolerate_being_late():
    assert all(job.misfire_grace_time >= 600 for job in _jobs(8).values())


@pytest.mark.parametrize("hour,minute,expected", [
    (8, 59, False), (9, 0, True), (11, 59, True), (12, 0, False), (20, 0, False),
])
def test_restart_after_nine_catches_up_only_in_the_morning(hour, minute, expected):
    assert ("broadcast_catchup" in _jobs(hour, minute)) is expected


def test_broadcast_skips_when_already_sent(mocker):
    mocker.patch.object(daily_job, "has_broadcast_within", return_value=True)
    line = MagicMock()
    daily_job.run_broadcast_job(line)
    assert not line.broadcast.called


@pytest.mark.parametrize("run_name,env,expected", [
    ("main", None, True),           # 正式環境：gunicorn main:app
    ("__main__", None, False),      # 本機：python main.py
    ("__main__", "true", True),
    ("main", "false", False),
])
def test_scheduler_only_starts_automatically_under_gunicorn(mocker, monkeypatch, run_name, env, expected):
    if env is not None:
        monkeypatch.setenv("ENABLE_SCHEDULER", env)
    mocker.patch("db.database.init_db")
    mocker.patch("linebot.v3.messaging.MessagingApi.get_bot_info")
    mocker.patch("flask.Flask.run")
    crawl = mocker.patch("scheduler.daily_job.run_crawl_job")
    get_scheduler = mocker.patch("scheduler.daily_job.get_scheduler")
    runpy.run_path("main.py", run_name=run_name)
    assert get_scheduler.called is expected
    assert crawl.called is expected
