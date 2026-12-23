import logging
import os
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from apscheduler.schedulers.background import BackgroundScheduler
from linebot.v3.messaging import TextMessage, BroadcastRequest
from config import (
    BROADCAST_ARTICLE_COUNT, BROADCAST_CANDIDATE_COUNT, BROADCAST_CATCHUP_UNTIL_HOUR,
    BROADCAST_HOUR, CLEANUP_HOUR, CONVERSATION_RETENTION_DAYS, CRAWL_INTERVAL_HOURS,
    DB_SIZE_LIMIT_MB, TRIM_PERCENT
)
from crawler.base import run_all_crawlers, fetch_article_text
from ai.summarizer import summarize_article, select_diverse_articles
from db.database import (
    save_article, article_exists, title_exists, get_all_user_ids,
    get_articles_for_broadcast, mark_articles_broadcasted, has_broadcast_within,
    cleanup_old_conversations, get_db_size_mb, get_live_db_size_mb, trim_oldest_articles
)

log = logging.getLogger("scheduler")

TIMEZONE = ZoneInfo("Asia/Taipei")
# APScheduler 預設只容忍遲到 1 秒，超過就整個跳過；放寬到 1 小時
MISFIRE_GRACE_SECONDS = 3600

# 確保「檢查是否推過 → 推播 → 標記」不會同時跑兩份而重複發送
_broadcast_lock = threading.Lock()

def is_scheduler_enabled(run_directly: bool) -> bool:
    """
    是否啟動自動排程。gunicorn（正式環境）預設啟動；
    直接執行 python main.py（本機）預設不啟動，避免對真實用戶推播。
    可用環境變數 ENABLE_SCHEDULER=true/false 強制指定。
    """
    setting = os.getenv("ENABLE_SCHEDULER", "").strip().lower()
    if setting:
        return setting == "true"
    return not run_directly

def run_crawl_job():
    """每 3 小時執行一次，爬取新文章存入資料庫。"""
    log.info("[crawler] 開始定期爬取詐騙資訊...")
    articles = run_all_crawlers()
    new_count = 0
    for article in articles:
        # 已存在（同 URL 或同原始標題）直接跳過，省 API 又防重複累積
        if article_exists(article["url"]) or title_exists(article["title"]):
            continue
        # 抓取文章內文讓 AI 讀全文摘要；抓不到就 fallback 用標題
        content = fetch_article_text(article["url"]) or article["content"]
        result = summarize_article(article["title"], content)
        saved = save_article(
            title=result["title"],
            content=content,
            summary=result["summary"],
            url=article["url"],
            source=article.get("source", "news"),
            published_at=article.get("published_at", ""),
            original_title=article["title"]
        )
        if saved:
            new_count += 1
    log.info(f"[crawler] 新增 {new_count} 篇文章")

def run_broadcast_job(line_bot_api):
    """每天早上 9:00 執行，推播今日詐騙摘要給所有用戶。"""
    with _broadcast_lock:
        _broadcast(line_bot_api)

def _broadcast(line_bot_api):
    log.info("[broadcast] 開始每日推播...")

    # 防重複推播：每日排程、重啟補推、手動端點都可能觸發，
    # 若 12 小時內已推播過就跳過，確保一天只推一次
    if has_broadcast_within(hours=12):
        log.info("[broadcast] 12 小時內已推播，跳過")
        return

    user_ids = get_all_user_ids()
    if not user_ids:
        log.info("[broadcast] 無用戶，跳過推播")
        return

    # 多撈候選文章，用 AI 挑出主題最不重複的 5 篇
    candidates = get_articles_for_broadcast(limit=BROADCAST_CANDIDATE_COUNT)
    latest = select_diverse_articles(candidates, limit=BROADCAST_ARTICLE_COUNT)
    if not latest:
        log.info("[broadcast] 無新文章可推播（今日略過）")
        return

    # 每篇文章一則訊息，好讀且預覽卡片各歸各（LINE 單次上限 5 則）
    total = len(latest)
    messages = []
    for i, article in enumerate(latest, 1):
        text = f"🚨 今日詐騙資訊宣導【{i}/{total}】\n\n"
        text += f"📌 {article['title']}\n\n"
        text += f"📋 {article['summary']}\n\n"
        text += f"🔗 {article['url']}"
        if i == total:
            text += "\n\n⚠️ 如有疑問請撥打 165 反詐騙諮詢專線"
        messages.append(TextMessage(text=text))

    try:
        line_bot_api.broadcast(BroadcastRequest(messages=messages))
        # 推播成功才標記已推，避免發送失敗卻被記為已推導致漏推
        mark_articles_broadcasted([a["id"] for a in latest])
        log.info(f"[broadcast] 推播完成（{total} 則）")
    except Exception as e:
        log.error(f"[broadcast] 推播失敗: {e}")

def run_cleanup_job():
    """每天凌晨 4:00 執行：清除 30 天前舊對話 + 容量超標時刪最舊文章。"""
    try:
        deleted = cleanup_old_conversations(days=CONVERSATION_RETENTION_DAYS)
        log.info(f"[cleanup] 清除 {deleted} 筆舊對話")
    except Exception as e:
        log.error(f"[cleanup] 對話清理失敗: {e}")

    # 容量保護：超過門檻才動作，每次只刪最舊的 20%
    try:
        size_mb, live_mb = get_db_size_mb(), get_live_db_size_mb()
        log.info("[cleanup] 資料庫檔案 %s MB，實際資料 %s MB", size_mb, live_mb)
        # 以實際資料量判斷：刪除後檔案不會變小，看檔案大小會每天一直刪
        if live_mb >= DB_SIZE_LIMIT_MB:
            trimmed = trim_oldest_articles(percent=TRIM_PERCENT)
            log.warning("[cleanup] 容量超標，刪除最舊 %s 篇文章", trimmed)
    except Exception as e:
        log.error(f"[cleanup] 容量檢查失敗: {e}")

def get_scheduler(line_bot_api, now: datetime = None):
    now = now or datetime.now(TIMEZONE)
    scheduler = BackgroundScheduler(
        timezone=TIMEZONE,
        job_defaults={"misfire_grace_time": MISFIRE_GRACE_SECONDS}
    )

    # 每 3 小時爬取一次
    scheduler.add_job(
        func=run_crawl_job,
        trigger="interval",
        hours=CRAWL_INTERVAL_HOURS,
        id="crawl_job"
    )

    # 每天早上 9:00 推播
    scheduler.add_job(
        func=lambda: run_broadcast_job(line_bot_api),
        trigger="cron",
        hour=BROADCAST_HOUR,
        minute=0,
        id="broadcast_job"
    )

    # 重啟補推：排程只存在記憶體，09:00 當下若服務沒開就會漏掉。
    # 已推過時 run_broadcast_job 會自行跳過；延後 2 分鐘讓啟動爬蟲先抓新文章
    if BROADCAST_HOUR <= now.hour < BROADCAST_CATCHUP_UNTIL_HOUR:
        scheduler.add_job(
            func=lambda: run_broadcast_job(line_bot_api),
            trigger="date",
            run_date=now + timedelta(minutes=2),
            id="broadcast_catchup"
        )

    # 每天凌晨 4:00 清理舊對話
    scheduler.add_job(
        func=run_cleanup_job,
        trigger="cron",
        hour=CLEANUP_HOUR,
        minute=0,
        id="cleanup_job"
    )

    return scheduler
