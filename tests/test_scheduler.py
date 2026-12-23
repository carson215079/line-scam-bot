"""排程：遲到不漏推、重啟會補推、本機執行不會動到正式排程。"""
import runpy
import time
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


def test_app_starts_and_keeps_retrying_when_database_is_down(mocker):
    """資料庫暫時斷線時服務仍要能啟動，並在背景重試到成功"""
    init_db = mocker.patch("db.database.init_db", side_effect=[Exception("down"), Exception("down"), None])
    mocker.patch("time.sleep")
    mocker.patch("linebot.v3.messaging.MessagingApi.get_bot_info")
    mocker.patch("scheduler.daily_job.run_crawl_job")
    mocker.patch("scheduler.daily_job.get_scheduler")
    app = runpy.run_path("main.py", run_name="main")["app"]
    assert app.test_client().get("/").status_code == 200
    deadline = time.monotonic() + 5
    while init_db.call_count < 3 and time.monotonic() < deadline:
        pass
    assert init_db.call_count == 3


def test_crawler_dedup_uses_original_title(mocker):
    """AI 會改寫標題，所以要用原始標題比對，否則同標題新聞永遠擋不掉"""
    seen = []
    mocker.patch.object(daily_job, "run_all_crawlers", return_value=[
        {"title": "原標題", "content": "原標題", "url": f"https://x/{i}"} for i in range(2)])
    mocker.patch.object(daily_job, "article_exists", return_value=False)
    mocker.patch.object(daily_job, "title_exists", side_effect=lambda t: t in seen)
    mocker.patch.object(daily_job, "fetch_article_text", return_value="內文")
    mocker.patch.object(daily_job, "summarize_article", return_value={"title": "AI 標題", "summary": "s"})
    save = mocker.patch.object(daily_job, "save_article",
                               side_effect=lambda **k: seen.append(k.get("original_title")) or True)
    daily_job.run_crawl_job()
    assert save.call_count == 1


@pytest.mark.parametrize("live_mb,expected", [(320, False), (400, True)])
def test_articles_are_trimmed_by_live_size(mocker, live_mb, expected):
    """刪除後檔案不會變小；以實際資料量判斷，才不會每天一直刪"""
    mocker.patch.object(daily_job, "cleanup_old_conversations", return_value=0)
    mocker.patch.object(daily_job, "get_db_size_mb", return_value=450)
    mocker.patch.object(daily_job, "get_live_db_size_mb", return_value=live_mb, create=True)
    trim = mocker.patch.object(daily_job, "trim_oldest_articles", return_value=1)
    daily_job.run_cleanup_job()
    assert trim.called is expected
