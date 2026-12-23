import base64
import logging
import threading
from collections import OrderedDict
from flask import Blueprint, request, abort
from linebot.v3.webhooks import (
    MessageEvent, TextMessageContent, ImageMessageContent,
    FollowEvent, UnfollowEvent, JoinEvent, PostbackEvent, GroupSource, RoomSource
)
from linebot.v3.messaging import ReplyMessageRequest, PushMessageRequest, MessagingApiBlob
from bot import cards
from bot.emergency import is_emergency
from config import DAILY_MESSAGE_LIMIT, GLOBAL_DAILY_LIMIT
from db.database import (
    save_user, search_articles, save_message,
    get_conversation_history, get_db_stats,
    count_recent_user_messages, count_recent_total_messages, delete_user_data
)
from ai.summarizer import answer_keyword_query, analyze_image_for_scam, extract_scam_keyword

log = logging.getLogger("handler")

# 超過限額即不呼叫 AI，避免 API 額度被惡意燒光（上限在 config.py）
LIMIT_TITLE = "🗓️ 查詢次數已達上限"
LIMIT_HELP = "\n\n如有緊急詐騙疑慮，請直接撥打 165 反詐騙諮詢專線。"
LIMIT_EXCEEDED_REPLY = f"您今日的查詢次數已達上限（{DAILY_MESSAGE_LIMIT} 次），請明天再來詢問。{LIMIT_HELP}"
GLOBAL_LIMIT_REPLY = f"今日整體查詢量已滿，請明天再來詢問。{LIMIT_HELP}"
# 拿不到 user_id 的群組成員：只記一筆次數供限額計算，不保存對話內容
ANONYMOUS_PLACEHOLDER = "[未識別成員]"

PRIVACY_COMMANDS = ("隱私", cards.PRIVACY_COMMAND)
EMERGENCY_COMMANDS = (cards.EMERGENCY_COMMAND, cards.PAID_COMMAND)
DATA_DELETED_REPLY = (
    "已刪除您的使用者代碼與所有對話紀錄。\n\n"
    "為防止濫用，今日的使用次數會以無法辨識身分的代碼保留約 1 天。\n"
    "若您再次傳訊息，會重新開始記錄。LINE 聊天室裡的訊息需由您自行刪除。"
)
DELETE_IN_PRIVATE_REPLY = f"為保護您的隱私，請私訊我並傳送「{cards.DELETE_COMMAND}」。"

SEEN_EVENTS_LIMIT = 1000

class SeenEvents:
    """記住最近處理過的 LINE 事件 ID，避免 LINE 重送時重複回覆（單一 worker，存記憶體即可）"""
    def __init__(self):
        self._ids = OrderedDict()
        self._lock = threading.Lock()

    def is_duplicate(self, event_id: str) -> bool:
        with self._lock:
            if event_id in self._ids:
                return True
            self._ids[event_id] = True
            if len(self._ids) > SEEN_EVENTS_LIMIT:
                self._ids.popitem(last=False)
            return False

def get_chat_id(source):
    """群組 / 多人聊天室回傳其 ID，私訊回傳 None"""
    if isinstance(source, GroupSource):
        return source.group_id
    if isinstance(source, RoomSource):
        return source.room_id
    return None

def get_limit_reply(limit_key: str):
    """超過個人或全體上限時回傳提示文字，未超過回傳 None"""
    if count_recent_user_messages(limit_key) >= DAILY_MESSAGE_LIMIT:
        return LIMIT_EXCEEDED_REPLY
    if count_recent_total_messages() >= GLOBAL_DAILY_LIMIT:
        return GLOBAL_LIMIT_REPLY
    return None

def is_bot_mentioned(message, bot_user_id: str = None) -> bool:
    """
    檢查訊息是否有 @TAG 到機器人。
    判斷順序：is_self=True → mentionee.user_id 比對 → fallback（無法判斷時放行）
    """
    mention = getattr(message, "mention", None)
    if not mention:
        return False
    mentionees = getattr(mention, "mentionees", None) or []
    for m in mentionees:
        if getattr(m, "is_self", None) is True:
            return True
        # 比對機器人自己的 user_id，避免 tag 別人也觸發
        m_user_id = getattr(m, "user_id", None)
        if bot_user_id and m_user_id == bot_user_id:
            return True
        # SDK 無法判斷（is_self=None 且拿不到比對資訊）時放行
        if getattr(m, "is_self", None) is None and not bot_user_id and not m_user_id:
            return True
    return False

def strip_mentions(message) -> str:
    """移除訊息中所有 @mention 後回傳純文字"""
    text = message.text
    mentionees = []
    mention = getattr(message, "mention", None)
    if mention:
        mentionees = getattr(mention, "mentionees", None) or []
    for m in sorted(mentionees, key=lambda x: x.index, reverse=True):
        text = text[:m.index] + text[m.index + m.length:]
    return text.strip()

def create_handler(line_bot_api, parser, api_client):
    blob_api = MessagingApiBlob(api_client)
    bp = Blueprint("handler", __name__)
    seen_events = SeenEvents()

    # 取得機器人自己的 user_id，供群組 @TAG 比對
    try:
        bot_user_id = line_bot_api.get_bot_info().user_id
    except Exception as e:
        log.error("無法取得機器人 ID，群組 @ 判斷改用 LINE 提供的 is_self：%s", e)
        bot_user_id = None

    def safe_reply(event, replies: list):
        """優先用 reply（免費）；reply token 逾時失效則改用 push 補送"""
        try:
            cards.send_with_fallback(lambda messages: line_bot_api.reply_message(
                ReplyMessageRequest(reply_token=event.reply_token, messages=messages)
            ), replies)
        except Exception as e:
            log.warning("reply 失敗，改用 push：%s", e)
            target_id = get_chat_id(event.source) or getattr(event.source, "user_id", None)
            if target_id:
                cards.send_with_fallback(lambda messages: line_bot_api.push_message(
                    PushMessageRequest(to=target_id, messages=messages)
                ), replies)

    def answer_question(user_id, chat_id, user_message) -> list:
        """搜尋新聞並由 AI 回答，回傳要發送的卡片（超過限額則為提示）"""
        if not chat_id:
            save_user(user_id)

        # 防濫用：超過每日限額就不呼叫 AI；無 user_id 的成員以群組為單位共用額度
        limit_reply = get_limit_reply(user_id or chat_id)
        if limit_reply:
            return [cards.notice(LIMIT_TITLE, limit_reply, call=True)]

        # 先取歷史再記錄本次訊息；記錄要在呼叫 AI 之前，連發時才會立刻計入限額
        if user_id:
            history = get_conversation_history(user_id, limit=6, chat_id=chat_id)
            save_message(user_id, "user", user_message, chat_id=chat_id)
        else:
            history = []
            save_message(chat_id, "user", ANONYMOUS_PLACEHOLDER, chat_id=chat_id)

        # 先用原句搜尋；落空時讓 AI 萃取關鍵詞再搜一次
        # （例：「請問什麼是投資詐騙」→「投資詐騙」）
        # 送到 Google 的只能是萃取後的關鍵詞，不能是用戶原句（可能含個資）
        news_keyword = ""
        articles = search_articles(user_message)
        if not articles:
            extracted = extract_scam_keyword(user_message)
            if extracted and extracted != user_message:
                articles = search_articles(extracted)
            news_keyword = extracted

        reply_text = answer_keyword_query(user_message, articles, history=history)

        if user_id:
            save_message(user_id, "assistant", reply_text, chat_id=chat_id)

        return [cards.answer(reply_text), cards.news(articles, news_keyword)]

    def delete_and_reply(event):
        delete_user_data(event.source.user_id)
        safe_reply(event, [cards.notice("✅ 已完成資料刪除", DATA_DELETED_REPLY)])

    def handle_postback(event):
        """刪除確認卡的按鈕；只在私訊有效"""
        if get_chat_id(event.source):
            return
        data = event.postback.data
        if data == cards.DELETE_CANCEL:
            safe_reply(event, [cards.notice("已取消刪除", "您的資料沒有變更。")])
        elif cards.is_valid_delete(data):
            delete_and_reply(event)
        elif data.startswith(cards.DELETE_PREFIX):
            safe_reply(event, [cards.notice(
                "確認已逾時", f"這次沒有刪除任何資料。如需刪除，請重新傳送「{cards.DELETE_COMMAND}」。")])

    def handle_text(event):
        chat_id = get_chat_id(event.source)
        # 群組中部分成員的 user_id 會是 None
        user_id = getattr(event.source, "user_id", None)

        # 群組模式：只有 @TAG 才回應；群組成員不寫入 users（未必是好友，也未同意被記錄）
        if chat_id:
            if not is_bot_mentioned(event.message, bot_user_id):
                return
            user_message = strip_mentions(event.message)
            if not user_message:
                return
        else:
            user_message = event.message.text.strip()

        # 固定內容的指令：不呼叫 AI、不計次、不記錄
        if user_message in EMERGENCY_COMMANDS:
            safe_reply(event, [cards.emergency()])
            return
        if user_message == cards.HELP_COMMAND:
            safe_reply(event, [cards.welcome(in_group=bool(chat_id))])
            return
        if user_message in PRIVACY_COMMANDS:
            safe_reply(event, [cards.privacy(in_group=bool(chat_id))])
            return
        if user_message in (cards.DELETE_COMMAND, cards.DELETE_CONFIRM_COMMAND):
            if chat_id:
                safe_reply(event, [cards.notice("🔒 請改用私訊", DELETE_IN_PRIVATE_REPLY)])
            elif user_message == cards.DELETE_CONFIRM_COMMAND:
                delete_and_reply(event)
            else:
                safe_reply(event, [cards.delete_confirm()])
            return

        # 統計指令
        if user_message == "統計":
            stats = get_db_stats()
            reply_text = (
                f"📰 新聞文章：{stats['article_count']} 筆\n"
                f"👤 使用者：{stats['user_count']} 人\n"
                f"🕐 最新入庫：{stats['latest_crawl']}\n"
                f"💾 容量：{stats['db_size_mb']} MB / 500 MB"
            )
            safe_reply(event, [cards.notice("📊 資料庫統計", reply_text)])
            return

        emergency = is_emergency(user_message)
        try:
            replies = answer_question(user_id, chat_id, user_message)
        except Exception as e:
            # 已受害的用戶：即使資料庫或 AI 故障，也一定要給緊急步驟
            if not emergency:
                raise
            log.error("回答失敗，只回覆緊急步驟：%s", e)
            replies = []
        if emergency:
            replies = [cards.emergency(), *replies]
        elif not chat_id:
            replies = cards.with_shortcuts(replies)
        safe_reply(event, replies)

    def handle_image(event):
        # 群組圖片不處理，避免干擾群組聊天
        if get_chat_id(event.source):
            return

        user_id = event.source.user_id
        save_user(user_id)

        # 防濫用：圖片分析同樣計入每日限額
        limit_reply = get_limit_reply(user_id)
        if limit_reply:
            safe_reply(event, [cards.notice(LIMIT_TITLE, limit_reply, call=True)])
            return
        save_message(user_id, "user", "[圖片]")

        try:
            content = blob_api.get_message_content(event.message.id)
            image_b64 = base64.standard_b64encode(content).decode("utf-8")
            analysis, keyword = analyze_image_for_scam(image_b64)
        except Exception as e:
            log.error("圖片讀取失敗：%s", e)
            analysis = "抱歉，圖片讀取失敗，請重新傳送或改用文字描述。"
            keyword = "詐騙"

        articles = search_articles(keyword)

        save_message(user_id, "assistant", analysis)

        safe_reply(event, cards.with_shortcuts([cards.image_result(analysis), cards.news(articles, keyword)]))

    @bp.route("/callback", methods=["POST"])
    def callback():
        signature = request.headers.get("X-Line-Signature", "")
        body = request.get_data(as_text=True)
        try:
            events = parser.parse(body, signature)
        except Exception:
            abort(400)

        for event in events:
            # 單一事件失敗不影響其他事件處理
            try:
                if seen_events.is_duplicate(event.webhook_event_id):
                    log.info("略過 LINE 重送的事件")
                    continue
                if isinstance(event, FollowEvent):
                    save_user(event.source.user_id)
                    safe_reply(event, [cards.welcome()])
                elif isinstance(event, UnfollowEvent):
                    delete_user_data(event.source.user_id)
                elif isinstance(event, JoinEvent):
                    safe_reply(event, [cards.privacy(in_group=True)])
                elif isinstance(event, PostbackEvent):
                    handle_postback(event)
                elif isinstance(event, MessageEvent) and isinstance(event.message, TextMessageContent):
                    handle_text(event)
                elif isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
                    handle_image(event)
            except Exception as e:
                log.error("處理事件失敗：%s", e)

        return "OK"

    return bp
