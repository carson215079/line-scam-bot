import base64
from flask import Blueprint, request, abort
from linebot.v3.webhooks import (
    MessageEvent, TextMessageContent, ImageMessageContent,
    FollowEvent, GroupSource, RoomSource
)
from linebot.v3.messaging import TextMessage, ReplyMessageRequest, PushMessageRequest, MessagingApiBlob
from db.database import (
    save_user, search_articles, save_message,
    get_conversation_history, get_db_stats,
    count_recent_user_messages, count_recent_total_messages
)
from ai.summarizer import answer_keyword_query, analyze_image_for_scam, extract_scam_keyword

# 每人每 24 小時的訊息上限（超過即不呼叫 AI，避免 API 額度被惡意燒光）
DAILY_MESSAGE_LIMIT = 30
# 全體用戶每 24 小時的訊息總上限（最後一道防線，防多帳號一起燒額度）
GLOBAL_DAILY_LIMIT = 300
LIMIT_EXCEEDED_REPLY = (
    "今日的查詢次數已達上限（30 次），請明天再來詢問。\n\n"
    "如有緊急詐騙疑慮，請直接撥打 165 反詐騙諮詢專線。"
)
GLOBAL_LIMIT_REPLY = (
    "今日整體查詢量已滿，請明天再來詢問。\n\n"
    "如有緊急詐騙疑慮，請直接撥打 165 反詐騙諮詢專線。"
)
# 拿不到 user_id 的群組成員：只記一筆次數供限額計算，不保存對話內容
ANONYMOUS_PLACEHOLDER = "[未識別成員]"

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

def distribute_paragraphs(paragraphs: list, max_chars: int = 300, max_buckets: int = 2) -> list:
    """將段落依序填入每個 bucket（≤max_chars），回傳最多 max_buckets 個字串"""
    buckets = []
    current_parts = []
    current_len = 0

    for p in paragraphs:
        if len(buckets) >= max_buckets - 1 and current_parts:
            current_parts.append(p)
        elif current_len + len(p) + 2 <= max_chars:
            current_parts.append(p)
            current_len += len(p) + 2
        else:
            if current_parts:
                buckets.append("\n\n".join(current_parts))
            current_parts = [p]
            current_len = len(p) + 2

    if current_parts:
        buckets.append("\n\n".join(current_parts))

    return buckets

def build_messages(reply_text: str, articles: list, keyword: str = "") -> list:
    """
    最多 3 則訊息：
    - 訊息一、二：AI 回覆段落（每則 ≤300字）
    - 訊息三：新聞連結（DB 有結果用真實連結；否則附 Google 新聞搜尋）
    """
    paragraphs = [p.strip() for p in reply_text.strip().split("\n\n") if p.strip()]
    ai_messages = distribute_paragraphs(paragraphs, max_chars=300, max_buckets=2)
    messages = list(ai_messages)

    if articles:
        links = "\n\n".join([
            f"🔗 {a['title']}\n{a['url']}"
            for a in articles[:3]
        ])
        link_msg = f"📰 相關新聞連結：\n\n{links}"
    else:
        import urllib.parse
        query = urllib.parse.quote(keyword or "詐騙")
        search_url = f"https://news.google.com/search?q={query}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        link_msg = f"📰 目前資料庫尚無相關新聞，可至 Google 新聞搜尋最新資訊：\n\n{search_url}"

    if len(link_msg) > 300:
        link_msg = link_msg[:297] + "..."
    messages.append(link_msg)

    return messages

def create_handler(line_bot_api, parser, api_client):
    blob_api = MessagingApiBlob(api_client)
    bp = Blueprint("handler", __name__)

    # 取得機器人自己的 user_id，供群組 @TAG 比對
    try:
        bot_user_id = line_bot_api.get_bot_info().user_id
    except Exception:
        bot_user_id = None

    def safe_reply(event, messages: list):
        """優先用 reply（免費）；reply token 逾時失效則改用 push 補送"""
        try:
            line_bot_api.reply_message(ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=messages
            ))
        except Exception as e:
            print(f"[handler] reply 失敗，改用 push: {e}")
            target_id = get_chat_id(event.source) or getattr(event.source, "user_id", None)
            if target_id:
                line_bot_api.push_message(PushMessageRequest(
                    to=target_id,
                    messages=messages
                ))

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
            save_user(user_id)
            user_message = event.message.text.strip()

        # 統計指令
        if user_message == "統計":
            stats = get_db_stats()
            reply_text = (
                f"📊 資料庫統計\n\n"
                f"📰 新聞文章：{stats['article_count']} 筆\n"
                f"👤 使用者：{stats['user_count']} 人\n"
                f"🕐 最新入庫：{stats['latest_crawl']}\n"
                f"💾 容量：{stats['db_size_mb']} MB / 500 MB"
            )
            safe_reply(event, [TextMessage(text=reply_text)])
            return

        # 防濫用：超過每日限額就不呼叫 AI；無 user_id 的成員以群組為單位共用額度
        limit_reply = get_limit_reply(user_id or chat_id)
        if limit_reply:
            safe_reply(event, [TextMessage(text=limit_reply)])
            return

        # 先取歷史再記錄本次訊息；記錄要在呼叫 AI 之前，連發時才會立刻計入限額
        if user_id:
            history = get_conversation_history(user_id, limit=6, chat_id=chat_id)
            save_message(user_id, "user", user_message, chat_id=chat_id)
        else:
            history = []
            save_message(chat_id, "user", ANONYMOUS_PLACEHOLDER, chat_id=chat_id)

        # 先用原句搜尋；落空時讓 AI 萃取關鍵詞再搜一次
        # （例：「請問什麼是投資詐騙」→「投資詐騙」）
        search_keyword = user_message
        articles = search_articles(user_message)
        if not articles:
            extracted = extract_scam_keyword(user_message)
            if extracted and extracted != user_message:
                search_keyword = extracted
                articles = search_articles(extracted)

        reply_text = answer_keyword_query(user_message, articles, history=history)

        if user_id:
            save_message(user_id, "assistant", reply_text, chat_id=chat_id)

        messages = build_messages(reply_text, articles, keyword=search_keyword)
        safe_reply(event, [TextMessage(text=m) for m in messages])

    def handle_image(event):
        # 群組圖片不處理，避免干擾群組聊天
        if get_chat_id(event.source):
            return

        user_id = event.source.user_id
        save_user(user_id)

        # 防濫用：圖片分析同樣計入每日限額
        limit_reply = get_limit_reply(user_id)
        if limit_reply:
            safe_reply(event, [TextMessage(text=limit_reply)])
            return
        save_message(user_id, "user", "[圖片]")

        try:
            content = blob_api.get_message_content(event.message.id)
            image_b64 = base64.standard_b64encode(content).decode("utf-8")
            analysis, keyword = analyze_image_for_scam(image_b64)
        except Exception:
            analysis = "抱歉，圖片讀取失敗，請重新傳送或改用文字描述。"
            keyword = "詐騙"

        articles = search_articles(keyword)

        save_message(user_id, "assistant", analysis)

        messages = build_messages(analysis, articles, keyword=keyword)
        safe_reply(event, [TextMessage(text=m) for m in messages])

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
                if isinstance(event, FollowEvent):
                    save_user(event.source.user_id)
                elif isinstance(event, MessageEvent) and isinstance(event.message, TextMessageContent):
                    handle_text(event)
                elif isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
                    handle_image(event)
            except Exception as e:
                print(f"[handler] 處理事件失敗: {e}")

        return "OK"

    return bp
