"""
測試環境隔離：在任何專案模組載入「之前」覆寫環境變數，
確保 pytest 永遠不會連到 .env 裡的正式資料庫、LINE 或 Anthropic。
（load_dotenv 不會覆蓋已存在的環境變數，所以這裡先設定就會生效）

要跑資料庫測試時，另外指定一個「測試專用」的 PostgreSQL：
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres?sslmode=disable
沒指定就自動略過資料庫測試。
"""
import os
import sys

import pytest
from dotenv import dotenv_values

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
# 不存在的位址：即使測試漏了 mock，也只會連線失敗，不會碰到正式資料
UNREACHABLE_DB = "postgresql://none:none@127.0.0.1:1/none?connect_timeout=2"

if TEST_DATABASE_URL and TEST_DATABASE_URL == dotenv_values(os.path.join(ROOT, ".env")).get("DATABASE_URL"):
    raise RuntimeError("TEST_DATABASE_URL 不可以和 .env 的正式資料庫相同")

os.environ.update({
    "DATABASE_URL": TEST_DATABASE_URL or UNREACHABLE_DB,
    "ANTHROPIC_API_KEY": "test",
    "LINE_CHANNEL_ACCESS_TOKEN": "test",
    "LINE_CHANNEL_SECRET": "test",
    "ADMIN_KEY": "test",
})
os.environ.pop("ENABLE_SCHEDULER", None)


@pytest.fixture
def test_db():
    """需要真實 PostgreSQL 的測試才使用；沒有測試資料庫就略過。"""
    if not TEST_DATABASE_URL:
        pytest.skip("未設定 TEST_DATABASE_URL，略過資料庫測試")
    from db.database import init_db, _get_conn
    init_db()
    yield
    with _get_conn() as conn:
        conn.execute("DELETE FROM articles WHERE url LIKE 'https://pytest.example/%'")
        conn.execute("DELETE FROM users WHERE line_user_id LIKE 'PYTEST_%'")
        conn.execute("DELETE FROM conversations WHERE line_user_id LIKE 'PYTEST_%' OR line_user_id LIKE 'deleted:%'")
        conn.commit()
