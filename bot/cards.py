"""
LINE 卡片（Flex Message）的版面與文案。只負責「長什麼樣子」，不碰資料庫與 AI。

每個函式都回傳 Reply：卡片本身，加上內容相同的純文字。
LINE 若拒收卡片（格式錯誤），send_with_fallback 會改送純文字，用戶一定看得到內容。
"""
import re
import time
import urllib.parse
from typing import NamedTuple

from linebot.v3.messaging import (
    CameraRollAction, FlexContainer, FlexMessage, MessageAction, QuickReply, QuickReplyItem, TextMessage
)

from ai.summarizer import IMAGE_CAUTION, get_image_verdict
from bot.emergency import EMERGENCY_CLOSING, EMERGENCY_REPLY, EMERGENCY_STEPS
from config import CONVERSATION_RETENTION_DAYS

# --- 色票（文字與背景對比都高於 4.5:1）---
TEAL, TEAL_BG = "#005C55", "#E8F5F2"      # 一般資訊
RED, RED_BG = "#992E25", "#FFF0EC"        # 只用於疑似詐騙、緊急、刪除
AMBER, AMBER_BG = "#754600", "#FFF4D9"    # 提醒、無法判斷
BLUE, BLUE_BG = "#304E6A", "#EDF3FA"      # 未發現特徵（刻意不用綠色，避免像「保證安全」）
INK, GRAY, WHITE, WARM, LINE = "#182F3F", "#45586A", "#FFFFFF", "#FAF9F6", "#D8E1E3"

# --- LINE 限制 ---
TEXT_LIMIT = 5000
ALT_LIMIT = 400
URI_LIMIT = 1000
CARD_TEXT_LIMIT = 2000

# --- 指令文字（底部選單與按鈕會送出這些字，handler 依此判斷）---
HELP_COMMAND = "使用說明"
PRIVACY_COMMAND = "隱私說明"
EMERGENCY_COMMAND = "被騙怎麼辦"
PAID_COMMAND = "我已經匯款"
DELETE_COMMAND = "刪除我的資料"
DELETE_CONFIRM_COMMAND = "確認刪除我的資料"

DELETE_PREFIX = "delete:"
DELETE_CANCEL = "delete:cancel"
DELETE_VALID_SECONDS = 300

PRIVACY_POINTS = (
    "您傳送的文字與圖片會交由 AI 服務（Anthropic Claude）分析",
    f"會記錄您的 LINE 使用者代碼；對話文字保存約 {CONVERSATION_RETENTION_DAYS} 天後自動刪除，圖片不保存",
    "在群組中，只處理有 @ 我的訊息",
    "請勿傳送密碼、驗證碼、身分證字號或完整卡號",
)
PRIVACY_DELETE = f"私訊傳送「{DELETE_COMMAND}」並確認後即刪除您的資料，封鎖本帳號也會自動刪除。"
PRIVACY_TEXT = "🔒 隱私說明\n\n" + "\n".join(f"• {p}" for p in PRIVACY_POINTS) + f"\n\n{PRIVACY_DELETE}"
UNOFFICIAL = "個人經營，非警方或 165 官方服務。"


class Reply(NamedTuple):
    message: FlexMessage
    text: str


def send_with_fallback(send, replies: list):
    """
    send(messages) 送出卡片；LINE 回 400（格式被拒，確定沒送達）才改送純文字。
    其他錯誤（如逾時）可能其實已送達，直接往外拋，避免用戶收到兩次。
    """
    try:
        send([r.message for r in replies])
    except Exception as e:
        if getattr(e, "status", None) != 400:
            raise
        send([TextMessage(text=r.text) for r in replies])


# --- 版面零件 ---

def _text(text, size="md", color=INK, **options):
    return {"type": "text", "text": text, "size": size, "color": color, "wrap": True, **options}

def _heading(text, color=INK):
    return _text(text, "lg", color, weight="bold", margin="lg")

def _item(text, mark="•"):
    return {"type": "box", "layout": "horizontal", "spacing": "md", "margin": "sm", "contents": [
        _text(mark, flex=0), _text(text, flex=1)]}

def _step(number, text):
    badge = {"type": "box", "layout": "vertical", "flex": 0, "width": "28px", "height": "28px",
             "backgroundColor": RED, "cornerRadius": "6px", "justifyContent": "center",
             "contents": [_text(str(number), color=WHITE, weight="bold", align="center")]}
    return {"type": "box", "layout": "horizontal", "spacing": "md", "margin": "lg",
            "contents": [badge, _text(text, flex=1)]}

def _notice(text, color=AMBER, background=AMBER_BG):
    return {"type": "box", "layout": "vertical", "backgroundColor": background, "cornerRadius": "10px",
            "paddingAll": "14px", "margin": "lg", "contents": [_text(text, color=color, weight="bold")]}

def _button(label, action, color=TEAL, outline=False):
    return {"type": "box", "layout": "vertical", "margin": "md", "paddingAll": "12px", "cornerRadius": "8px",
            "backgroundColor": WHITE if outline else color, "borderColor": color, "borderWidth": "1px",
            "action": {"label": label, **action},
            "contents": [_text(label, "lg", color if outline else WHITE, weight="bold", align="center")]}

def _call(color=TEAL, label="撥打 165", outline=False):
    return _button(label, {"type": "uri", "uri": "tel:165"}, color, outline)

def _open(label, url, outline=False):
    return _button(label, {"type": "uri", "uri": url}, outline=outline)

def _say(label, text, color=TEAL):
    """按下後代替用戶送出文字。群組中沒有 @ 會被忽略，所以只能用在私訊"""
    return _button(label, {"type": "message", "text": text}, color, outline=True)

def _separator():
    return {"type": "separator", "margin": "lg", "color": LINE}

def _bubble(title, body, footer=None, subtitle=None, color=TEAL, background=TEAL_BG):
    header = [_text(title, "xl", color, weight="bold")]
    if subtitle:
        header.append(_text(subtitle, color=color, margin="sm"))
    bubble = {
        "type": "bubble",
        "header": {"type": "box", "layout": "vertical", "backgroundColor": background,
                   "paddingAll": "16px", "contents": header},
        "body": {"type": "box", "layout": "vertical", "backgroundColor": WHITE,
                 "paddingAll": "16px", "contents": body},
    }
    if footer:
        bubble["footer"] = {"type": "box", "layout": "vertical", "backgroundColor": WARM,
                            "paddingAll": "12px", "contents": [_text(footer, color=GRAY)]}
    return bubble

def _reply(contents, alt, text) -> Reply:
    return Reply(
        FlexMessage(alt_text=alt[:ALT_LIMIT], contents=FlexContainer.from_dict(contents)),
        text[:TEXT_LIMIT],
    )


# --- AI 文字轉成版面 ---

HEADINGS = {
    "詐騙手法": "⚠️ 詐騙手法", "如何防範": "💡 如何防範",
    "說明": "判斷說明", "防範": "現在可以怎麼做",
}

def _layout_ai_text(text: str) -> list:
    """
    逐行判斷是標題、條列或一般段落。認不出格式的行一律當段落顯示，
    所以 AI 沒照格式回覆時內容也不會遺失。
    """
    parts = []
    for line in text.replace("**", "").replace(IMAGE_CAUTION, "").split("\n"):
        line = line.strip()
        # 判斷結果與 165 提醒已由卡片標題和按鈕呈現
        if not line or line.startswith("【判斷】") or re.match(r"^⚠️?\s*有疑問請撥", line):
            continue
        heading = re.match(r"^【(\w+)】[\s：:]*(.*)$|^(詐騙手法|如何防範)[：:]\s*(.*)$", line)
        if heading:
            name = heading[1] or heading[3]
            rest = heading[2] or heading[4]
            parts.append(_heading(HEADINGS.get(name, name)))
            if rest:
                parts.append(_text(rest, margin="sm"))
            continue
        item = re.match(r"^(?:[•・\-*]|\d{1,2}[.、）)])\s*(?=\D)(.+)$", line)
        parts.append(_item(item[1]) if item else _text(line, margin="md"))
    return parts or [_text("目前沒有可顯示的內容，請稍後再試。")]


# --- 各種卡片 ---

def answer(ai_text: str) -> Reply:
    text = ai_text.strip() or "目前沒有可顯示的內容，請稍後再試。"
    body = _layout_ai_text(text[:CARD_TEXT_LIMIT])
    return _reply(
        _bubble("💬 訊息分析", [*body, _call()], "AI 分析僅供參考。"),
        f"訊息分析｜{text}", text
    )

def image_result(ai_text: str) -> Reply:
    text = ai_text.strip() or "這次沒有成功分析圖片，請重新傳送或改用文字描述。"
    body = _layout_ai_text(text[:CARD_TEXT_LIMIT])
    footer = "AI 判斷僅供參考。"
    verdict = get_image_verdict(text)
    if verdict == "是":
        title = "⚠️ 疑似詐騙"
        bubble = _bubble(title, [*body, _call(RED), _say(PAID_COMMAND, PAID_COMMAND, RED)],
                         footer, "請先停止操作", RED, RED_BG)
    else:
        # 警語固定放在最上面，不能讓人以為保證安全
        body = [_notice("⚠️ 沒有判斷為詐騙\n不代表一定安全"), *body, _call(outline=True)]
        if verdict == "否":
            title = "🔍 未發現明顯詐騙特徵"
            bubble = _bubble(title, body, footer, None, BLUE, BLUE_BG)
        else:
            title = "❓ 無法判斷"
            bubble = _bubble(title, body, footer, "請先不要付款或提供個資", AMBER, AMBER_BG)
    return _reply(bubble, f"{title}｜{text}", text)

def emergency() -> Reply:
    body = [_call(RED, "立即撥打 165"), *(_step(i, s) for i, s in enumerate(EMERGENCY_STEPS, 1)),
            _notice(EMERGENCY_CLOSING, RED, RED_BG)]
    return _reply(
        _bubble("🚨 已經匯款或被騙了？", body, "按鈕無法撥號時，請用電話直接撥 165。", "請立刻處理", RED, RED_BG),
        EMERGENCY_REPLY, EMERGENCY_REPLY
    )

def usable(articles: list) -> list:
    """網址太長或不是網頁的連結會讓 LINE 拒收整則訊息，先略過"""
    return [a for a in articles
            if re.match(r"https?://", a["url"] or "") and len(a["url"]) <= URI_LIMIT]

def _title(article) -> str:
    return (article["title"] or "").strip()[:100] or "詐騙新聞"

def news(articles: list, keyword: str) -> Reply:
    """相關新聞；keyword 會送到 Google，不可傳入用戶的原句"""
    articles = usable(articles)[:3]
    if not articles:
        query = urllib.parse.quote((keyword or "詐騙")[:50])
        url = f"https://news.google.com/search?q={query}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        message = "目前資料庫沒有相關報導，可到 Google 新聞搜尋最新資訊。"
        return _reply(
            _bubble("📰 相關新聞", [_text(message), _notice("沒有相關報導，也不代表一定安全。"),
                                    _open("搜尋相關新聞", url)]),
            message, f"📰 {message}\n\n{url}"
        )
    body = []
    for a in articles:
        if body:
            body.append(_separator())
        body += [_text(_title(a), "lg", weight="bold", margin="lg"), _open("閱讀新聞", a["url"], outline=True)]
    return _reply(
        _bubble("📰 相關新聞", body),
        "📰 相關新聞｜" + "、".join(_title(a) for a in articles),
        "📰 相關新聞連結：" + "".join(f"\n\n🔗 {_title(a)}\n{a['url']}" for a in articles)
    )

def broadcast(articles: list, date: str) -> Reply:
    """每日推播：合併成一則可左右滑動的卡片"""
    articles = usable(articles)
    total = len(articles)
    bubbles, lines = [], [f"🚨 今日防詐新聞（{date}）"]
    for i, a in enumerate(articles, 1):
        summary = (a["summary"] or "").strip()[:300]
        body = [_text(_title(a), "xl", weight="bold")]
        if summary:
            body.append(_text(summary, margin="md"))
        body += [{"type": "filler"}, _open("閱讀全文", a["url"])]
        bubbles.append(_bubble("☀️ 今日防詐新聞", body, subtitle=f"{date}　{i} / {total}"))
        lines.append(f"📌 {_title(a)}\n{summary}\n🔗 {a['url']}")
    lines.append("⚠️ 如有疑問請撥打 165 反詐騙諮詢專線")
    return _reply(
        {"type": "carousel", "contents": bubbles},
        f"☀️ {date} 防詐新聞｜" + "、".join(_title(a) for a in articles), "\n\n".join(lines)
    )

def welcome(in_group: bool = False) -> Reply:
    intro = "傳來可疑內容，我會用 AI 幫您分析。結果可能有誤，重要事項請再查證。"
    usage = ("💬 貼上可疑訊息", "🖼️ 傳送截圖（限私訊）", "💡 詢問詐騙手法，例如：投資詐騙")
    urgent = f"如已受騙或匯款，請立即撥打 165，或傳送「{EMERGENCY_COMMAND}」。"
    body = [_text(intro), *(_text(u, "lg", weight="bold", margin="lg") for u in usage),
            _notice(urgent, RED, RED_BG), _separator(), _heading("🔒 隱私說明"),
            *(_item(p) for p in PRIVACY_POINTS), _text(PRIVACY_DELETE, margin="md")]
    if not in_group:
        body.append(_say(PRIVACY_COMMAND, PRIVACY_COMMAND))
    return _reply(
        _bubble("🔍 防詐小幫手", body, UNOFFICIAL, "多查證一次，多一分安心"),
        "歡迎使用防詐小幫手！貼上可疑訊息、傳送截圖或詢問詐騙手法，我會幫您分析。",
        "\n".join(["您好，我是防詐小幫手 👋", intro, *usage, "", urgent, "", PRIVACY_TEXT, "", UNOFFICIAL])
    )

def privacy(in_group: bool = False) -> Reply:
    body = [*(_item(p) for p in PRIVACY_POINTS), _text(PRIVACY_DELETE, margin="lg")]
    if not in_group:
        body.append(_say(DELETE_COMMAND, DELETE_COMMAND, RED))
    return _reply(_bubble("🔒 隱私說明", body, UNOFFICIAL), PRIVACY_TEXT, PRIVACY_TEXT)

def notice(title: str, message: str, call: bool = False) -> Reply:
    """簡短的系統訊息"""
    body = [_text(message[:CARD_TEXT_LIMIT])] + ([_call()] if call else [])
    return _reply(_bubble(title, body), f"{title}｜{message}", f"{title}\n\n{message}")

def delete_confirm(now: float = None) -> Reply:
    issued = int(time.time() if now is None else now)
    minutes = DELETE_VALID_SECONDS // 60
    body = [
        _text("即將刪除："), _item("您的 LINE 使用者代碼"), _item("所有對話紀錄"),
        _notice("⚠️ 刪除後無法復原", RED, RED_BG),
        _button("取消", {"type": "postback", "data": DELETE_CANCEL}),
        {**_button("確認刪除", {"type": "postback", "data": f"{DELETE_PREFIX}{issued}"}, RED), "margin": "xl"},
    ]
    return _reply(
        _bubble("🗑️ 確定要刪除資料嗎？", body, f"{minutes} 分鐘內有效，逾時需重新操作。"),
        "確定要刪除資料嗎？刪除後無法復原。",
        f"🗑️ 將刪除您的 LINE 使用者代碼與所有對話紀錄，刪除後無法復原。\n\n"
        f"確定要刪除，請傳送「{DELETE_CONFIRM_COMMAND}」。"
    )

def is_valid_delete(data: str, now: float = None) -> bool:
    """確認按鈕是否仍在有效時間內（舊訊息的按鈕永遠都還按得到）"""
    issued = data.removeprefix(DELETE_PREFIX)
    if not data.startswith(DELETE_PREFIX) or not issued.isdecimal():
        return False
    age = (time.time() if now is None else now) - int(issued)
    return 0 <= age <= DELETE_VALID_SECONDS

def with_shortcuts(replies: list) -> list:
    """在最後一則加上快捷按鈕（限私訊，且只有手機版會顯示）"""
    replies[-1].message.quick_reply = QuickReply(items=[
        QuickReplyItem(action=CameraRollAction(label="選擇截圖")),
        QuickReplyItem(action=MessageAction(label=PAID_COMMAND, text=PAID_COMMAND)),
    ])
    return replies
