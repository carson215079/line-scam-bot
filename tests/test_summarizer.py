import logging
from types import SimpleNamespace

import anthropic
import pytest

import ai.summarizer as summarizer
from ai.summarizer import summarize_article, answer_keyword_query, select_diverse_articles

# anthropic 2.x 起改用 httpx2
ANTHROPIC_USES_HTTPX2 = int(anthropic.__version__.split(".")[0]) >= 2

def text_block(text):
    return SimpleNamespace(type="text", text=text)

def test_summarize_article_returns_dict(mocker):
    """summarize_article 回傳 {title, summary} 字典"""
    mock_message = mocker.MagicMock()
    mock_message.content = [text_block("標題：詐騙新標題\n摘要：這是一個詐騙摘要。")]
    mock_client = mocker.MagicMock()
    mock_client.messages.create.return_value = mock_message
    mocker.patch("ai.summarizer.client", mock_client)
    result = summarize_article("詐騙標題", "詐騙內容詳情")
    assert isinstance(result, dict)
    assert result["title"] == "詐騙新標題"
    assert result["summary"] == "這是一個詐騙摘要。"

def test_summarize_article_returns_fallback_on_error(mocker):
    """API 失敗時 fallback 仍回傳含 title/summary 的字典"""
    mocker.patch("ai.summarizer.client.messages.create", side_effect=Exception("API error"))
    result = summarize_article("詐騙標題", "詐騙內容詳情很長" * 10)
    assert isinstance(result, dict)
    assert result["title"] == "詐騙標題"
    assert len(result["summary"]) > 0

def test_answer_keyword_query_with_results(mocker):
    mock_message = mocker.MagicMock()
    mock_message.content = [text_block("以下是相關詐騙案例...")]
    mock_client = mocker.MagicMock()
    mock_client.messages.create.return_value = mock_message
    mocker.patch("ai.summarizer.client", mock_client)
    articles = [{"title": "假投資詐騙", "summary": "騙取投資款", "url": "https://example.com/1"}]
    result = answer_keyword_query("投資", articles)
    assert isinstance(result, str)

def test_answer_keyword_query_no_results_uses_ai_knowledge(mocker):
    """資料庫無結果時，改用 AI 知識回答（不再回「找不到」）"""
    mock_message = mocker.MagicMock()
    mock_message.content = [text_block("這類詐騙的常見手法是...")]
    mock_client = mocker.MagicMock()
    mock_client.messages.create.return_value = mock_message
    mocker.patch("ai.summarizer.client", mock_client)
    result = answer_keyword_query("外星人", [])
    assert isinstance(result, str)
    assert len(result) > 0

def test_slow_ai_gives_up_before_line_reply_token_expires(monkeypatch):
    """AI 卡住時要盡快放棄：萃取關鍵字＋回答的最長等待須在 60 秒內（LINE reply token 時效）"""
    httpx = pytest.importorskip("httpx2") if ANTHROPIC_USES_HTTPX2 else pytest.importorskip("httpx")
    waits = []

    def hang(request):
        waits.append(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow", request=request)

    slow = summarizer.client.with_options(http_client=httpx.Client(transport=httpx.MockTransport(hang)))
    monkeypatch.setattr(summarizer, "client", slow)
    assert summarizer.extract_scam_keyword("請問什麼是投資詐騙") == ""
    assert "165" in summarizer.answer_keyword_query("投資詐騙", [])
    assert sum(waits) <= 60

def fake_reply(mocker, *blocks):
    client = mocker.patch("ai.summarizer.client")
    client.messages.create.return_value = SimpleNamespace(content=list(blocks), stop_reason="end_turn")
    return client

def test_answer_skips_non_text_blocks(mocker):
    """新模型的回覆可能以 thinking 區塊開頭，不能假設第一塊就是文字"""
    fake_reply(mocker, SimpleNamespace(type="thinking", thinking=""), text_block("回答"))
    assert answer_keyword_query("投資詐騙", []) == "回答"

def test_empty_ai_reply_falls_back_to_165(mocker):
    """AI 拒答時 content 可能是空的，不可回傳空字串（LINE 會拒收）"""
    fake_reply(mocker)
    assert "165" in answer_keyword_query("投資詐騙", [])

def test_ai_failure_is_logged(mocker, caplog):
    client = mocker.patch("ai.summarizer.client")
    client.messages.create.side_effect = Exception("credit balance too low")
    with caplog.at_level(logging.ERROR):
        answer_keyword_query("我的秘密問題", [])
    assert "credit balance too low" in caplog.text
    assert "我的秘密問題" not in caplog.text

@pytest.mark.parametrize("reply,expected", [
    ("1, 1, 3, 5, 7", [0, 2, 4, 6]),
    ("以下是我選的：1、3、5", [0, 2, 4]),
    ("99, 2", [1]),
])
def test_selected_articles_are_unique(mocker, reply, expected):
    fake_reply(mocker, text_block(reply))
    articles = [{"id": i, "title": f"t{i}"} for i in range(15)]
    assert [a["id"] for a in select_diverse_articles(articles, 5)] == expected

@pytest.mark.parametrize("verdict,warned", [("是", False), ("否", True), ("無法判斷", True)])
def test_image_not_judged_scam_warns_it_may_still_be_unsafe(mocker, verdict, warned):
    fake_reply(mocker, text_block(f"【判斷】{verdict}\n\n【說明】說明文字\n\n關鍵字：釣魚網站"))
    text, keyword = summarizer.analyze_image_for_scam("aW1n")
    assert ("不代表一定安全" in text) is warned
    assert keyword == "釣魚網站"

@pytest.mark.parametrize("raw", ["無（未發現詐騙特徵）", "無", "這張圖片看起來沒有任何詐騙的特徵"])
def test_unusable_image_keyword_falls_back_to_general_search(mocker, raw):
    fake_reply(mocker, text_block(f"【判斷】否\n\n關鍵字：{raw}"))
    assert summarizer.analyze_image_for_scam("aW1n")[1] == "詐騙"
