"""卡片內容：結論正確、不誤導、連結可用、群組不出現會失效的按鈕。"""
import json

import pytest

import bot.cards as cards
from bot.emergency import EMERGENCY_REPLY, EMERGENCY_STEPS

AI_ANSWER = (
    "以高獲利為誘餌的詐騙。\n\n詐騙手法：\n• 假冒投資老師\n• 保證獲利\n\n"
    "如何防範：\n• 不加陌生群組\n• 匯款前先查證\n\n⚠️ 有疑問請撥 165 反詐騙專線"
)


def walk(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from walk(child)


def nodes(reply):
    return list(walk(reply.message.to_dict()["contents"]))


def texts(reply):
    return [n["text"] for n in nodes(reply) if n.get("type") == "text"]


def actions(reply):
    return [n["action"] for n in nodes(reply) if "action" in n]


def urls(reply):
    return [a["uri"] for a in actions(reply) if a["type"] == "uri"]


def article(i=1, **over):
    return {"id": i, "title": f"標題{i}", "summary": f"摘要{i}", "url": f"https://x.example/{i}", **over}


def test_answer_shows_every_point_and_a_call_button():
    reply = cards.answer(AI_ANSWER)
    shown = texts(reply)
    for part in ("以高獲利為誘餌的詐騙。", "假冒投資老師", "保證獲利", "不加陌生群組", "匯款前先查證"):
        assert part in shown
    assert urls(reply) == ["tel:165"]
    assert reply.text == AI_ANSWER


@pytest.mark.parametrize("raw", ["完全沒有照格式的一段話", "第一段\n\n第二段\n- 項目", "**粗體**說明", "詐騙手法：手法寫在同一行"])
def test_unexpected_ai_format_is_still_fully_shown(raw):
    shown = "".join(texts(cards.answer(raw)))
    for piece in raw.replace("**", "").replace("- ", "").replace("詐騙手法：", "").split("\n"):
        assert piece in shown


@pytest.mark.parametrize("verdict,title", [("是", "疑似詐騙"), ("否", "未發現明顯詐騙特徵"), ("無法判斷", "無法判斷")])
def test_image_result_matches_the_verdict(verdict, title):
    reply = cards.image_result(f"【判斷】{verdict}\n\n【說明】說明內容\n\n【防範】\n1. 先查證")
    shown = texts(reply)
    assert any(title in t for t in shown[:1])
    assert "說明內容" in shown and "先查證" in shown
    assert any("不代表一定安全" in t for t in shown) is (verdict != "是")


def test_failed_image_analysis_never_looks_like_a_result():
    shown = texts(cards.image_result("抱歉，無法分析這張圖片"))
    assert "無法判斷" in shown[0]
    assert "抱歉，無法分析這張圖片" in shown


def test_emergency_card_keeps_every_fixed_step():
    reply = cards.emergency()
    assert len(EMERGENCY_STEPS) == 4
    for step in EMERGENCY_STEPS:
        assert step in texts(reply)
    assert urls(reply) == ["tel:165"]
    assert reply.text == EMERGENCY_REPLY


def test_news_buttons_open_the_articles_and_skip_unusable_links():
    good = [article(1), article(2, url="https://x.example/" + "x" * 900)]
    bad = [article(3, url="https://x.example/" + "x" * 1000), article(4, url="javascript:alert(1)")]
    assert urls(cards.news(bad + good, "投資詐騙")) == [a["url"] for a in good]


def test_no_usable_news_offers_google_search():
    from urllib.parse import urlparse, parse_qs
    [url] = urls(cards.news([], "投資詐騙"))
    query = parse_qs(urlparse(url).query)
    assert query["q"] == ["投資詐騙"] and query["ceid"] == ["TW:zh-Hant"]


def test_broadcast_is_one_message_with_every_article():
    articles = [article(i) for i in range(1, 6)]
    reply = cards.broadcast(articles, "12月24日")
    assert urls(reply) == [a["url"] for a in articles]
    assert "12月24日　1 / 5" in texts(reply)
    assert all(a["url"] in reply.text for a in articles)


def test_delete_confirmation_expires():
    data = [a["data"] for a in actions(cards.delete_confirm(now=1000)) if a["type"] == "postback"]
    confirm = next(d for d in data if d != cards.DELETE_CANCEL)
    assert cards.is_valid_delete(confirm, now=1000 + 299)
    assert not cards.is_valid_delete(confirm, now=1000 + 301)
    assert not cards.is_valid_delete(confirm, now=900)
    for bad in ("", "delete:", "delete:abc", cards.DELETE_CANCEL):
        assert not cards.is_valid_delete(bad, now=1000)


@pytest.mark.parametrize("make", [cards.welcome, cards.privacy])
def test_group_cards_have_no_buttons_that_would_be_ignored(make):
    """群組只處理有 @ 的訊息，會代替用戶發話的按鈕在群組按了沒反應"""
    assert any(a["type"] == "message" for a in actions(make(in_group=False)))
    assert all(a["type"] == "uri" for a in actions(make(in_group=True)))


def all_replies():
    long = "很長的內容" * 300
    empty = article(9, title="", summary="")
    return [
        cards.answer(AI_ANSWER), cards.answer(long), cards.answer(""), cards.image_result("【判斷】是\n【說明】" + long),
        cards.image_result("【判斷】否"), cards.image_result(""), cards.emergency(), cards.welcome(), cards.privacy(),
        cards.news([article(i) for i in range(5)], "x"), cards.news([empty], "x"), cards.news([], long),
        cards.broadcast([article(i, summary=long) for i in range(5)], "12月24日"), cards.broadcast([empty], "12月24日"),
        cards.delete_confirm(now=1000), cards.notice("標題", long, call=True), cards.notice("標題", "內容"),
    ]


def test_every_card_respects_line_limits():
    for reply in all_replies():
        body = reply.message.to_dict()
        assert 0 < len(body["altText"]) <= 400
        assert 0 < len(reply.text) <= 5000
        assert len(json.dumps(body["contents"], ensure_ascii=False).encode()) < 30_000
        assert all(t.strip() for t in texts(reply))
        assert all(len(a["uri"]) <= 1000 for a in actions(reply) if a["type"] == "uri")


class Rejected(Exception):
    status = 400


def test_rejected_cards_are_resent_as_plain_text():
    sent = []

    def send(messages):
        if messages[0].type == "flex":
            raise Rejected()
        sent.append(messages)

    cards.send_with_fallback(send, [cards.emergency()])
    assert [m.text for m in sent[0]] == [EMERGENCY_REPLY]


def test_other_failures_are_not_resent():
    """逾時可能其實已送達，重送會讓用戶收到兩次"""
    calls = []

    def send(messages):
        calls.append(messages)
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        cards.send_with_fallback(send, [cards.emergency()])
    assert len(calls) == 1
