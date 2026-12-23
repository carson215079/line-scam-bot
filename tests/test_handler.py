"""以真實的 LINE 事件格式打 /callback，驗證隱私、防濫用限額與訊息組成。"""
import itertools
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask
from linebot.v3.webhooks import Event

import bot.handler as handler

TAG_BOT = {"mentionees": [{"index": 0, "length": 4, "type": "user", "userId": "UBOT", "isSelf": True}]}
PRIVATE = {"type": "user", "userId": "U1"}
GROUP = {"type": "group", "groupId": "G1", "userId": "U1"}
GROUP_ANONYMOUS = {"type": "group", "groupId": "G1"}
ROOM = {"type": "room", "roomId": "R1", "userId": "U1"}


class FakeStore:
    """記憶體版資料庫，介面與 db.database 相同"""
    def __init__(self):
        self.users, self.rows, self.deleted = [], [], []

    def save_user(self, user_id):
        self.users.append(user_id)

    def save_message(self, user_id, role, content, chat_id=None):
        self.rows.append((user_id, role, content, chat_id))

    def get_conversation_history(self, user_id, limit=6, chat_id=None):
        return [{"role": r, "content": c} for u, r, c, chat in self.rows if u == user_id and chat == chat_id][-limit:]

    def count_recent_user_messages(self, user_id, hours=24):
        return sum(1 for u, r, _, _ in self.rows if u == user_id and r == "user")

    def count_recent_total_messages(self, hours=24):
        return sum(1 for _, r, _, _ in self.rows if r == "user")

    def delete_user_data(self, user_id):
        self.deleted.append(user_id)


@pytest.fixture
def bot(mocker):
    store, line = FakeStore(), MagicMock()
    line.get_bot_info.return_value.user_id = "UBOT"
    for name in ("save_user", "save_message", "get_conversation_history",
                 "count_recent_user_messages", "count_recent_total_messages", "delete_user_data"):
        mocker.patch.object(handler, name, getattr(store, name), create=True)
    mocker.patch.object(handler, "search_articles", return_value=[])
    mocker.patch.object(handler, "extract_scam_keyword", return_value="")
    ai = mocker.patch.object(handler, "answer_keyword_query", return_value="AI 回覆")
    parser = MagicMock()
    app = Flask("test")
    app.register_blueprint(handler.create_handler(line, parser, MagicMock()))

    event_ids = itertools.count()

    def send(source, text, mention=None, event_id=None):
        message = {"id": "1", "type": "text", "text": text, "quoteToken": "q"}
        if mention:
            message["mention"] = mention
        send_event("message", source, event_id=event_id, message=message, replyToken="r")

    def send_event(event_type, source, event_id=None, **fields):
        parser.parse.return_value = [Event.from_dict({
            "type": event_type, "source": source, "timestamp": 1, "mode": "active",
            "webhookEventId": event_id or f"E{next(event_ids)}",
            "deliveryContext": {"isRedelivery": False}, **fields,
        })]
        assert app.test_client().post("/callback", data="{}").status_code == 200

    def last_reply():
        return line.reply_message.call_args.args[0].messages[0].text

    return SimpleNamespace(send=send, send_event=send_event, store=store, line=line, ai=ai, last_reply=last_reply)


@pytest.mark.parametrize("source", [GROUP, ROOM])
def test_group_chatter_without_tag_is_ignored_and_not_recorded(bot, source):
    bot.send(source, "大家晚安")
    assert bot.store.users == []
    assert bot.store.rows == []
    assert not bot.line.reply_message.called


def test_private_message_records_user_and_replies(bot):
    bot.send(PRIVATE, "投資詐騙")
    assert bot.store.users == ["U1"]
    assert bot.last_reply() == "AI 回覆"


@pytest.mark.parametrize("source", [GROUP, ROOM])
def test_private_history_is_not_sent_to_ai_in_group(bot, source):
    bot.send(PRIVATE, "我被騙了50萬")
    bot.send(source, "@bot 投資詐騙", TAG_BOT)
    assert bot.ai.call_args.kwargs["history"] == []


def test_group_history_is_not_sent_to_ai_in_private(bot):
    bot.send(GROUP, "@bot 投資詐騙", TAG_BOT)
    bot.send(PRIVATE, "假交友")
    assert bot.ai.call_args.kwargs["history"] == []


def test_private_history_still_continues(bot):
    bot.send(PRIVATE, "投資詐騙")
    bot.send(PRIVATE, "那要怎麼防範")
    assert bot.ai.call_args.kwargs["history"] == [
        {"role": "user", "content": "投資詐騙"},
        {"role": "assistant", "content": "AI 回覆"},
    ]


def test_room_reply_fallback_pushes_to_room_not_to_member(bot):
    bot.line.reply_message.side_effect = Exception("token expired")
    bot.send(ROOM, "@bot 投資詐騙", TAG_BOT)
    assert bot.line.push_message.call_args.args[0].to == "R1"


def test_anonymous_group_members_share_a_limit(bot, mocker):
    mocker.patch.object(handler, "DAILY_MESSAGE_LIMIT", 2)
    for _ in range(3):
        bot.send(GROUP_ANONYMOUS, "@bot 投資詐騙", TAG_BOT)
    assert bot.ai.call_count == 2
    assert "上限" in bot.last_reply()


def test_anonymous_message_content_is_not_stored(bot):
    bot.send(GROUP_ANONYMOUS, "@bot 我被騙了50萬", TAG_BOT)
    assert bot.store.rows
    assert all("50萬" not in content and content != "AI 回覆" for _, _, content, _ in bot.store.rows)


def test_global_limit_stops_ai_for_everyone(bot, mocker):
    mocker.patch.object(handler, "GLOBAL_DAILY_LIMIT", 2, create=True)
    for i in range(3):
        bot.send({"type": "user", "userId": f"U{i}"}, "投資詐騙")
    assert bot.ai.call_count == 2
    assert "165" in bot.last_reply()


def test_message_counts_toward_limit_before_ai_is_called(bot):
    """先記錄再呼叫 AI，避免連發訊息時大家都還沒被計入"""
    counted = []
    bot.ai.side_effect = lambda *a, **k: counted.append(bot.store.count_recent_user_messages("U1")) or "AI 回覆"
    bot.send(PRIVATE, "投資詐騙")
    assert counted == [1]


# --- 隱私 ---

def test_blocking_the_bot_deletes_user_data(bot):
    bot.send_event("unfollow", PRIVATE)
    assert bot.store.deleted == ["U1"]


def test_user_can_delete_own_data_without_being_recorded_again(bot):
    bot.send(PRIVATE, "刪除我的資料")
    assert bot.store.deleted == ["U1"]
    assert bot.store.users == [] and bot.store.rows == []
    assert "已刪除" in bot.last_reply()
    assert not bot.ai.called


def test_delete_command_in_group_asks_for_private_chat(bot):
    bot.send(GROUP, "@bot 刪除我的資料", TAG_BOT)
    assert bot.store.deleted == []
    assert "私訊" in bot.last_reply()


def test_new_friend_is_told_how_data_is_used(bot):
    bot.send_event("follow", PRIVATE, replyToken="r", follow={"isUnblocked": False})
    assert bot.store.users == ["U1"]
    for fact in ("AI", "30 天", "刪除我的資料"):
        assert fact in bot.last_reply()


def test_group_is_told_how_data_is_used_when_bot_joins(bot):
    bot.send_event("join", GROUP_ANONYMOUS, replyToken="r")
    assert "30 天" in bot.last_reply()


def test_privacy_command_shows_notice_without_calling_ai(bot):
    bot.send(PRIVATE, "隱私")
    assert "30 天" in bot.last_reply()
    assert not bot.ai.called


# --- LINE 重送 ---

def test_redelivered_event_is_answered_once(bot):
    bot.send(PRIVATE, "投資詐騙", event_id="SAME")
    bot.send(PRIVATE, "投資詐騙", event_id="SAME")
    assert bot.ai.call_count == 1


# --- 連結訊息 ---

def test_long_links_are_never_cut():
    urls = [f"https://example.com/{i}/" + "x" * 200 for i in range(3)]
    text = handler.build_messages("回覆", [{"title": "詐騙", "url": u} for u in urls])[-1]
    assert [line for line in text.split("\n") if line.startswith("https://")] == urls


def test_links_that_do_not_fit_are_dropped_whole():
    urls = [f"https://example.com/{i}/" + "x" * 3000 for i in range(3)]
    text = handler.build_messages("回覆", [{"title": "詐騙", "url": u} for u in urls])[-1]
    assert len(text) <= 5000
    assert [line for line in text.split("\n") if line.startswith("https://")] == urls[:1]


def test_long_question_still_gives_a_usable_search_link():
    from urllib.parse import urlparse, parse_qs
    text = handler.build_messages("回覆", [], keyword="請問這是詐騙嗎" * 500)[-1]
    url = text.split("\n")[-1]
    assert len(text) <= 5000
    assert parse_qs(urlparse(url).query)["ceid"] == ["TW:zh-Hant"]


# --- 已受害的緊急流程 ---

def test_victim_gets_emergency_steps_before_ai_answer(bot):
    bot.send(PRIVATE, "我剛匯款了")
    first, second = [m.text for m in bot.line.reply_message.call_args.args[0].messages][:2]
    assert "165" in first and "銀行" in first
    assert second == "AI 回覆"


def test_normal_question_has_no_emergency_steps(bot):
    bot.send(PRIVATE, "投資詐騙")
    assert bot.last_reply() == "AI 回覆"


def test_victim_over_limit_still_gets_emergency_steps(bot, mocker):
    mocker.patch.object(handler, "DAILY_MESSAGE_LIMIT", 0)
    bot.send(PRIVATE, "我被騙了")
    assert "銀行" in bot.last_reply()
    assert not bot.ai.called


def test_victim_gets_emergency_steps_even_if_database_is_down(bot, mocker):
    mocker.patch.object(handler, "save_user", side_effect=Exception("db down"))
    bot.send(PRIVATE, "我被騙了")
    assert "銀行" in bot.last_reply()


def test_failure_when_replying_is_not_sent_twice(bot):
    """回覆本身失敗時已改用 push，不可再補送一次緊急訊息"""
    bot.line.reply_message.side_effect = Exception("x")
    bot.line.push_message.side_effect = Exception("y")
    bot.send(PRIVATE, "我被騙了")
    assert bot.line.push_message.call_count == 1
