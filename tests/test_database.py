import pytest

from db.database import (
    save_article, search_articles, get_all_user_ids,
    save_user, title_similarity, get_conversation_history, save_message,
    count_recent_user_messages, count_recent_total_messages
)

def test_title_similarity_same_event_high():
    """同一事件、用詞雷同的標題應高相似度"""
    s = title_similarity("台南地檢投資詐騙起訴保全", "台南地檢投資詐騙起訴保全首腦")
    assert s >= 0.45

def test_title_similarity_different_news_low():
    """不同案件的標題應低相似度，不會被誤判為重複"""
    s = title_similarity("假冒工程詐騙判刑", "70歲婦人網戀詐騙被騙")
    assert s < 0.45

# 測試資料一律使用此網址前綴，由 conftest.py 的 test_db 在測試後清除
TEST_URL_PREFIX = "https://pytest.example/"

def test_save_article_returns_true_on_new(test_db):
    result = save_article("詐騙標題", "詐騙內容", "摘要", TEST_URL_PREFIX + "1", "165", "2026-06-27")
    assert result is True

def test_save_article_returns_false_on_duplicate_url(test_db):
    save_article("詐騙標題", "詐騙內容", "摘要", TEST_URL_PREFIX + "1", "165", "2026-06-27")
    result = save_article("另一標題", "另一內容", "摘要2", TEST_URL_PREFIX + "1", "165", "2026-06-27")
    assert result is False

def test_search_articles_by_keyword(test_db):
    save_article("網路購物詐騙PYTESTMARK", "假冒賣家騙取金錢", "詐騙摘要", TEST_URL_PREFIX + "2", "news", "2026-06-27")
    results = search_articles("購物詐騙PYTESTMARK")
    assert any(r["title"] == "網路購物詐騙PYTESTMARK" for r in results)

def test_search_articles_returns_empty_when_no_match(test_db):
    results = search_articles("完全不存在的關鍵字ZZZPYTEST")
    assert results == []

def test_save_and_get_user(test_db):
    save_user("PYTEST_U123456789")
    ids = get_all_user_ids()
    assert "PYTEST_U123456789" in ids

def test_conversation_history_starts_with_user(test_db):
    """對話歷史須以 user 開頭（去掉開頭多餘的 assistant），符合 Anthropic API 要求"""
    uid = "PYTEST_CONV_USER"
    # 故意先存一則 assistant（模擬孤兒訊息），再存正常一輪
    save_message(uid, "assistant", "孤兒訊息")
    save_message(uid, "user", "問題")
    save_message(uid, "assistant", "回答")
    hist = get_conversation_history(uid, limit=6)
    assert hist and hist[0]["role"] == "user"

def test_conversation_history_is_separated_by_chat(test_db):
    """私訊與各群組的對話歷史互不相通"""
    uid = "PYTEST_CHAT_USER"
    save_message(uid, "user", "私訊內容")
    save_message(uid, "user", "群組內容", chat_id="PYTEST_G1")
    assert get_conversation_history(uid) == [{"role": "user", "content": "私訊內容"}]
    assert get_conversation_history(uid, chat_id="PYTEST_G1") == [{"role": "user", "content": "群組內容"}]
    assert get_conversation_history(uid, chat_id="PYTEST_G2") == []

def test_message_counts_cover_all_chats(test_db):
    """限額跨私訊與群組合併計算；總量只算用戶訊息"""
    uid, before = "PYTEST_COUNT_USER", count_recent_total_messages()
    save_message(uid, "user", "a")
    save_message(uid, "user", "b", chat_id="PYTEST_G1")
    save_message(uid, "assistant", "c")
    assert count_recent_user_messages(uid) == 2
    assert count_recent_total_messages() == before + 2
