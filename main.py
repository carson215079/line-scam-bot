import logging
import os
import threading
import time
from flask import Flask, request, jsonify
from dotenv import load_dotenv
from linebot.v3 import WebhookParser
from linebot.v3.messaging import Configuration, ApiClient, MessagingApi

from config import MAX_REQUEST_BYTES
from db.database import init_db
from bot.handler import create_handler
from scheduler.daily_job import (
    get_scheduler, is_scheduler_enabled,
    run_crawl_job, run_broadcast_job, run_cleanup_job
)

load_dotenv()

# 用 logging 而非 print：會立即寫出，systemd 的 journalctl 才能即時看到
logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
for noisy in ("httpx", "httpx2"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("main")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES  # 防超大請求耗盡 VM 記憶體

configuration = Configuration(access_token=os.getenv("LINE_CHANNEL_ACCESS_TOKEN"))
api_client = ApiClient(configuration)
line_bot_api = MessagingApi(api_client)
parser = WebhookParser(os.getenv("LINE_CHANNEL_SECRET"))

def _run_background(func, *args):
    threading.Thread(target=func, args=args, daemon=True).start()

def _retry_init_db():
    while True:
        time.sleep(60)
        try:
            init_db()
            log.info("資料庫已恢復連線")
            return
        except Exception as e:
            log.error("資料庫仍無法連線，60 秒後重試：%s", e)

# 資料庫暫時斷線時仍讓服務啟動，背景重試；否則 VM 重啟時會整個起不來
try:
    init_db()
except Exception as e:
    log.error("啟動時資料庫無法連線，改為背景重試：%s", e)
    _run_background(_retry_init_db)

def _authorized() -> bool:
    """驗證管理端點的存取金鑰（compare_digest 防時序攻擊）"""
    import hmac
    auth = request.headers.get("Authorization", "")
    key = auth[7:] if auth.startswith("Bearer ") else ""
    admin_key = os.getenv("ADMIN_KEY", "")
    return bool(admin_key) and hmac.compare_digest(key.encode(), admin_key.encode())

@app.route("/")
def index():
    return "OK", 200

@app.route("/admin/remigrate")
def remigrate():
    if not _authorized():
        return jsonify({"error": "unauthorized"}), 403
    from scripts.remigrate_articles import run
    _run_background(run)
    return jsonify({"status": "started"}), 200

# --- 管理端點（需 Authorization: Bearer <ADMIN_KEY>）---
# 排程由 APScheduler 在 VM 上直接運行（scheduler/daily_job.py）。
# 以下端點為手動觸發備用，呼叫方式：
#   curl -H "Authorization: Bearer $ADMIN_KEY" https://<domain>/tasks/broadcast

@app.route("/tasks/crawl")
def task_crawl():
    if not _authorized():
        return jsonify({"error": "unauthorized"}), 403
    _run_background(run_crawl_job)
    return jsonify({"status": "crawl started"}), 200

@app.route("/tasks/broadcast")
def task_broadcast():
    if not _authorized():
        return jsonify({"error": "unauthorized"}), 403
    _run_background(run_broadcast_job, line_bot_api)
    return jsonify({"status": "broadcast started"}), 200

@app.route("/tasks/cleanup")
def task_cleanup():
    if not _authorized():
        return jsonify({"error": "unauthorized"}), 403
    _run_background(run_cleanup_job)
    return jsonify({"status": "cleanup started"}), 200

handler_bp = create_handler(line_bot_api, parser, api_client)
app.register_blueprint(handler_bp)

if is_scheduler_enabled(run_directly=__name__ == "__main__"):
    scheduler = get_scheduler(line_bot_api)
    scheduler.start()
    # 啟動時立即執行一次爬蟲
    _run_background(run_crawl_job)
else:
    log.info("本機模式：不啟動自動爬蟲與推播（要啟動請設 ENABLE_SCHEDULER=true）")

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
