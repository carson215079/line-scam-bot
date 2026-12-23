import hashlib
import hmac
import logging
import os
import psycopg
from psycopg.conninfo import conninfo_to_dict
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("database")

DATABASE_URL = os.getenv("DATABASE_URL")

def _get_conn():
    # 連不上時 10 秒就放棄，避免卡住 webhook 執行緒
    options = {"connect_timeout": 10}
    # 預設的 prefer 會在加密失敗時改用明文；強制加密（連線字串有指定時以它為準）
    if "sslmode" not in conninfo_to_dict(DATABASE_URL or ""):
        options["sslmode"] = "require"
    return psycopg.connect(DATABASE_URL, **options)

def init_db():
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT,
                summary TEXT,
                url TEXT UNIQUE NOT NULL,
                source TEXT,
                published_at TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                line_user_id TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id SERIAL PRIMARY KEY,
                line_user_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        # 推播去重欄位：記錄文章是否已被每日推播過（NULL=未推播）
        conn.execute("ALTER TABLE articles ADD COLUMN IF NOT EXISTS broadcasted_at TIMESTAMP")
        # 對話所在的群組 / 聊天室 ID（NULL=私訊），用來隔開私訊與群組的對話歷史
        conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS chat_id TEXT")
        # 媒體原始標題：title 會被 AI 改寫，去重必須比對原始標題
        conn.execute("ALTER TABLE articles ADD COLUMN IF NOT EXISTS original_title TEXT")
        conn.commit()

def article_exists(url) -> bool:
    """檢查 URL 是否已存在（爬蟲先查再呼叫 AI，避免重複文章浪費 API）"""
    with _get_conn() as conn:
        row = conn.execute("SELECT 1 FROM articles WHERE url = %s", (url,)).fetchone()
        return row is not None

def title_exists(title) -> bool:
    """檢查原始標題是否已存在（擋掉不同 URL、同標題的重複新聞）"""
    with _get_conn() as conn:
        row = conn.execute("SELECT 1 FROM articles WHERE original_title = %s", (title,)).fetchone()
        return row is not None

def save_article(title, content, summary, url, source, published_at, original_title=None):
    try:
        with _get_conn() as conn:
            conn.execute(
                "INSERT INTO articles (title, content, summary, url, source, published_at, original_title) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (title, content, summary, url, source, published_at, original_title)
            )
            conn.commit()
            return True
    except psycopg.errors.UniqueViolation:
        return False
    except Exception as e:
        log.error("文章存檔失敗：%s", e)
        return False

def search_articles(keyword):
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, summary, url, source, published_at FROM articles WHERE title ILIKE %s OR content ILIKE %s ORDER BY created_at DESC LIMIT 5",
            (f"%{keyword}%", f"%{keyword}%")
        ).fetchall()
        cols = ["id", "title", "summary", "url", "source", "published_at"]
        return [dict(zip(cols, row)) for row in rows]

def get_all_user_ids():
    with _get_conn() as conn:
        rows = conn.execute("SELECT line_user_id FROM users").fetchall()
        return [row[0] for row in rows]

def save_user(line_user_id):
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO users (line_user_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (line_user_id,)
        )
        conn.commit()

def _anonymous_key(line_user_id) -> str:
    """用戶刪除資料後的去識別化代碼（單向雜湊，無法還原成 user_id）"""
    secret = os.getenv("LINE_CHANNEL_SECRET", "").encode()
    return "deleted:" + hmac.new(secret, line_user_id.encode(), hashlib.sha256).hexdigest()

def delete_user_data(line_user_id):
    """
    刪除該用戶的 ID 與所有對話。
    最近 24 小時的使用「次數」改以去識別化代碼保留（不含 ID 與內容），
    否則反覆刪除就能繞過每日限額；由每日清理移除。
    """
    with _get_conn() as conn:
        conn.execute("DELETE FROM users WHERE line_user_id = %s", (line_user_id,))
        conn.execute(
            "UPDATE conversations SET line_user_id = %s, content = '', chat_id = NULL "
            "WHERE line_user_id = %s AND role = 'user' AND created_at >= NOW() - INTERVAL '24 hours'",
            (_anonymous_key(line_user_id), line_user_id)
        )
        conn.execute("DELETE FROM conversations WHERE line_user_id = %s", (line_user_id,))
        conn.commit()

def has_broadcast_within(hours: int = 12) -> bool:
    """最近 N 小時內是否已推播過（防 APScheduler 與 cron-job 同時觸發造成重複推播）"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM articles WHERE broadcasted_at > NOW() - make_interval(hours => %s) LIMIT 1",
            (hours,)
        ).fetchone()
        return row is not None

def _title_bigrams(s: str) -> set:
    s = "".join(ch for ch in s if not ch.isspace())
    return {s[i:i+2] for i in range(len(s) - 1)}

def title_similarity(a: str, b: str) -> float:
    """標題相似度（字元 bigram Jaccard）。實測：不同新聞 <0.2、同案雷同 ~0.5。"""
    A, B = _title_bigrams(a), _title_bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)

SIMILAR_THRESHOLD = 0.45  # 高於此值視為同一則新聞

def get_articles_for_broadcast(limit=5):
    """
    取尚未推播的最新文章，並過濾掉「內容雷同」的重複新聞：
    - 跨天：不與最近 14 天已推播的標題雷同
    - 同批：本次選出的 5 則彼此不雷同
    - 循環：全部推播完畢時，重設舊文章的推播狀態，重新開始
    """
    cols = ["id", "title", "summary", "url", "source", "published_at"]
    with _get_conn() as conn:
        candidates = conn.execute(
            "SELECT id, title, summary, url, source, published_at FROM articles "
            "WHERE broadcasted_at IS NULL ORDER BY created_at DESC LIMIT 50"
        ).fetchall()

        if not candidates:
            conn.execute(
                "UPDATE articles SET broadcasted_at = NULL "
                "WHERE broadcasted_at < NOW() - INTERVAL '14 days'"
            )
            conn.commit()
            candidates = conn.execute(
                "SELECT id, title, summary, url, source, published_at FROM articles "
                "WHERE broadcasted_at IS NULL ORDER BY created_at DESC LIMIT 50"
            ).fetchall()

        if not candidates:
            conn.execute("UPDATE articles SET broadcasted_at = NULL")
            conn.commit()
            candidates = conn.execute(
                "SELECT id, title, summary, url, source, published_at FROM articles "
                "WHERE broadcasted_at IS NULL ORDER BY created_at DESC LIMIT 50"
            ).fetchall()

        recent = conn.execute(
            "SELECT title FROM articles WHERE broadcasted_at > NOW() - INTERVAL '14 days'"
        ).fetchall()

    seen_titles = [r[0] for r in recent]
    picked = []
    for row in candidates:
        title = row[1]
        if any(title_similarity(title, s) >= SIMILAR_THRESHOLD for s in seen_titles):
            continue
        picked.append(dict(zip(cols, row)))
        seen_titles.append(title)
        if len(picked) >= limit:
            break
    return picked

def mark_articles_broadcasted(article_ids: list):
    """將指定文章標記為已推播。"""
    if not article_ids:
        return
    with _get_conn() as conn:
        conn.execute(
            "UPDATE articles SET broadcasted_at = NOW() WHERE id = ANY(%s)",
            (list(article_ids),)
        )
        conn.commit()

def get_all_articles_raw():
    """取得所有文章的 id、title、content、url（供重新整理用）"""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, content, url FROM articles ORDER BY id"
        ).fetchall()
    return [{"id": row[0], "title": row[1], "content": row[2], "url": row[3]} for row in rows]

def update_article_title_summary(article_id: int, title: str, summary: str, url: str = None, content: str = None):
    """更新文章的標題與摘要；url / content 有傳入才一併更新"""
    sets = ["title=%s", "summary=%s"]
    params = [title, summary]
    if url:
        sets.append("url=%s")
        params.append(url)
    if content:
        sets.append("content=%s")
        params.append(content)
    params.append(article_id)
    with _get_conn() as conn:
        conn.execute(
            f"UPDATE articles SET {', '.join(sets)} WHERE id=%s",
            tuple(params)
        )
        conn.commit()

def get_db_stats() -> dict:
    with _get_conn() as conn:
        article_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        # created_at 以 UTC 儲存，顯示時轉為台灣時間
        latest = conn.execute(
            "SELECT (created_at AT TIME ZONE 'UTC') AT TIME ZONE 'Asia/Taipei' "
            "FROM articles ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return {
        "article_count": article_count,
        "user_count": user_count,
        "latest_crawl": latest[0].strftime("%Y-%m-%d %H:%M") if latest else "無資料",
        "db_size_mb": get_db_size_mb()
    }

def save_message(line_user_id, role, content, chat_id=None):
    """chat_id：群組 / 聊天室 ID，私訊為 None"""
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO conversations (line_user_id, role, content, chat_id) VALUES (%s, %s, %s, %s)",
            (line_user_id, role, content, chat_id)
        )
        conn.commit()

def count_recent_user_messages(line_user_id, hours: int = 24) -> int:
    """計算用戶在最近 N 小時內傳送的訊息數（防濫用限額用，含刪除資料前的次數）"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM conversations "
            "WHERE line_user_id = ANY(%s) AND role = 'user' "
            "AND created_at >= NOW() - make_interval(hours => %s)",
            ([line_user_id, _anonymous_key(line_user_id)], hours)
        ).fetchone()
    return row[0]

def count_recent_total_messages(hours: int = 24) -> int:
    """計算所有用戶在最近 N 小時內的訊息總數（全體總量上限用）"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM conversations "
            "WHERE role = 'user' AND created_at >= NOW() - make_interval(hours => %s)",
            (hours,)
        ).fetchone()
    return row[0]

def get_db_size_mb() -> float:
    """取得目前資料庫佔用容量（MB）"""
    with _get_conn() as conn:
        row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
    return round(row[0] / 1024 / 1024, 1)

def get_live_db_size_mb() -> float:
    """
    扣除文章表「已刪除但未歸還」的空間後的容量（MB）。
    PostgreSQL 刪除資料後檔案不會變小（空間留給新資料重複使用），
    若直接看檔案大小決定要不要刪文章，超標後會每天一直刪下去。
    """
    with _get_conn() as conn:
        total, table, live = conn.execute(
            "SELECT pg_database_size(current_database()), pg_total_relation_size('articles'), "
            "(SELECT COALESCE(SUM(100 + COALESCE(pg_column_size(title), 0) "
            " + COALESCE(pg_column_size(content), 0) + COALESCE(pg_column_size(summary), 0) "
            " + COALESCE(pg_column_size(url), 0) + COALESCE(pg_column_size(original_title), 0)), 0) "
            " FROM articles)"
        ).fetchone()
    return round((total - table + int(live)) / 1024 / 1024, 1)

def trim_oldest_articles(percent: int = 20) -> int:
    """刪除最舊的 N% 文章（容量保護用），回傳刪除筆數。只動 articles，不碰 users。"""
    with _get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        to_delete = total * percent // 100
        if to_delete == 0:
            return 0
        cur = conn.execute(
            "DELETE FROM articles WHERE id IN ("
            "  SELECT id FROM articles ORDER BY created_at ASC LIMIT %s"
            ")",
            (to_delete,)
        )
        deleted = cur.rowcount
        conn.commit()
    return deleted

def cleanup_old_conversations(days: int = 30) -> int:
    """刪除超過 N 天的舊對話，以及超過 24 小時的去識別化次數紀錄，回傳刪除筆數"""
    with _get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM conversations WHERE created_at < NOW() - make_interval(days => %s) "
            "OR (line_user_id LIKE 'deleted:%%' AND created_at < NOW() - INTERVAL '24 hours')",
            (int(days),)
        )
        deleted = cur.rowcount
        conn.commit()
    return deleted

def get_conversation_history(line_user_id, limit=6, chat_id=None):
    """取得同一個聊天場景（私訊或某群組）的最近 N 則對話（時間正序）。
    私訊與群組分開，避免私訊內容出現在群組回覆中。Anthropic API 要求首則為 user，
    故去掉開頭多餘的 assistant 訊息，避免 API 報錯。"""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT role, content FROM conversations "
            "WHERE line_user_id = %s AND chat_id IS NOT DISTINCT FROM %s "
            "ORDER BY created_at DESC LIMIT %s",
            (line_user_id, chat_id, limit)
        ).fetchall()
    # 反轉成時間正序
    history = [{"role": row[0], "content": row[1]} for row in reversed(rows)]
    # 去掉開頭的 assistant（首則必須是 user）
    while history and history[0]["role"] != "user":
        history.pop(0)
    return history
