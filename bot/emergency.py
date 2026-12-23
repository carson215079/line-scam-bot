"""
已受害的緊急流程：判斷用戶是否「已經」匯款、給出資料或被騙，並提供固定的處理步驟。

刻意用規則與固定文字、不用 AI：緊急時不能答錯，AI 或資料庫故障時也要能回覆。
判斷故意寬鬆：誤判只是多一則提醒，漏判可能讓用戶錯過止付時機。
"""
import re

# 卡片與純文字共用同一份步驟
EMERGENCY_STEPS = (
    "撥打 165 反詐騙專線（24 小時），說明匯款時間、金額與對方帳號",
    "聯絡您的銀行客服，請求協助攔阻款項；若給了卡號或帳密，請停卡並更改密碼",
    "保留對話、轉帳紀錄、網址與電話截圖，並到警察局報案",
    "不要再付任何錢；「保證金」「解凍金」或「幫你追回」都是常見的二次詐騙",
)
EMERGENCY_CLOSING = "越早處理，追回的機會越大。"
EMERGENCY_REPLY = (
    "🚨 如果您已經匯款或提供資料，請立刻處理：\n\n"
    + "\n".join(f"{i}\ufe0f\u20e3 {step}" for i, step in enumerate(EMERGENCY_STEPS, 1))
    + f"\n\n{EMERGENCY_CLOSING}"
)

_PAY = r"(?:匯|轉帳|轉錢|付款|付錢|刷卡|面交)"
_PAY_SHORT = r"(?:轉|付|刷)"  # 單字容易誤中（轉變、轉傳、刷臉書），需緊接完成的說法
_GIVE = r"(?:給|輸入|提供|填寫|填|寄|交|傳|告訴)"
_SECRET = r"(?:卡號|密碼|帳密|驗證碼|帳號|帳戶|個資|身分證|提款卡|金融卡|信用卡|存摺)"
_CHEATED = r"(?:被騙|被詐騙|受騙|遭騙|上當)"
_PERSON = r"(?:我|媽|爸|家人|朋友|爺|奶|阿嬤|阿公|先生|太太|老公|老婆|小孩|兒子|女兒)"
_DONE = r"(?:了(?!解)|出去|過去|進去)"

# 尚未發生（先從句子移除，避免「我還沒匯款」被當成已匯款）
_NOT_YET = re.compile(
    rf"(?:沒有?|尚未|未)(?:{_PAY}|{_PAY_SHORT}|{_GIVE}|{_CHEATED})"
    rf"|(?:怕|擔心|避免|防止|以免|(?<!不)小心).{{0,4}}{_CHEATED}"
)
_HYPOTHETICAL = re.compile(r"如果|萬一|假如|要是")
_ALREADY_HARMED = [re.compile(p) for p in (
    rf"{_PAY}.{{0,8}}{_DONE}",                              # 匯款給對方了、匯了5萬
    rf"{_PAY_SHORT}(?:了|出去|過去|給.{{0,6}}了(?!解))",      # 轉了三萬、付給對方了
    rf"(?:剛剛?|剛才|已經?|不小心)(?:匯|轉帳|轉錢|付款|付錢|刷卡)",  # 已匯款
    rf"{_SECRET}.{{0,6}}{_GIVE}.{{0,4}}{_DONE}",            # 把卡號輸入進去了
    rf"(?<!人)(?<!方)(?<!他){_GIVE}了.{{0,6}}{_SECRET}",     # 給了驗證碼（排除「有人傳了帳號給我」）
    rf"{_GIVE}.{{0,6}}{_SECRET}.{{0,2}}了(?!解)",           # 給他密碼了
    rf"{_PERSON}.{{0,6}}{_CHEATED}",                        # 我媽媽被騙
)]

def is_emergency(text: str) -> bool:
    """用戶是否表示自己或親友已經受害"""
    # 逐句判斷，避免前一句的否定影響後一句
    for clause in re.split(r"[，,。.？?！!；;\s]+", text):
        if _HYPOTHETICAL.search(clause):
            continue
        clause = _NOT_YET.sub("", clause)
        if any(p.search(clause) for p in _ALREADY_HARMED):
            return True
    return False
