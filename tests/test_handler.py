"""以真實的 LINE 事件格式打 /callback，驗證群組隱私與防濫用限額。"""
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
        self.users, self.rows = [], []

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


@pytest.fixture
def bot(mocker):
    store, line = FakeStore(), MagicMock()
    line.get_bot_info.return_value.user_id = "UBOT"
    for name in ("save_user", "save_message", "get_conversation_history",
                 "count_recent_user_messages", "count_recent_total_messages"):
        mocker.patch.object(handler, name, getattr(store, name), create=True)
    mocker.patch.object(handler, "search_articles", return_value=[])
    mocker.patch.object(handler, "extract_scam_keyword", return_value="")
    ai = mocker.patch.object(handler, "answer_keyword_query", return_value="AI 回覆")
    parser = MagicMock()
    app = Flask("test")
    app.register_blueprint(handler.create_handler(line, parser, MagicMock()))

    def send(source, text, mention=None):
        message = {"id": "1", "type": "text", "text": text, "quoteToken": "q"}
        if mention:
            message["mention"] = mention
        parser.parse.return_value = [Event.from_dict({
            "type": "message", "source": source, "timestamp": 1, "mode": "active",
            "webhookEventId": "E1", "deliveryContext": {"isRedelivery": False},
            "replyToken": "r", "message": message,
        })]
        assert app.test_client().post("/callback", data="{}").status_code == 200

    def last_reply():
        return line.reply_message.call_args.args[0].messages[0].text

    return SimpleNamespace(send=send, store=store, line=line, ai=ai, last_reply=last_reply)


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
