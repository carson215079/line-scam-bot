"""判斷用戶是否「已經」受害。漏判的代價遠大於多提醒，故意寬鬆。"""
import pytest

from bot.emergency import is_emergency


@pytest.mark.parametrize("text", [
    "我剛匯款了", "我已經轉帳給對方了", "匯了5萬怎麼辦", "錢已經匯過去了", "已匯款",
    "我被騙了", "我被騙了50萬", "我媽媽被騙錢", "我是不是被騙了", "我不小心上當了",
    "我不小心給了驗證碼", "我把卡號輸入進去了", "我提供了帳號密碼", "我把提款卡寄出去了",
    "剛剛在假網站刷卡了", "他要我匯款我就匯了", "我沒有發現是詐騙，已經匯款了",
    "對方要我付保證金，我付錢了",
    "我轉了三萬給他", "我付給對方了", "我匯5萬過去了",
])
def test_detects_people_already_harmed(text):
    assert is_emergency(text)


@pytest.mark.parametrize("text", [
    "投資詐騙", "請問什麼是投資詐騙", "對方叫我匯款是詐騙嗎", "我還沒匯款", "我還沒有轉帳給他",
    "怎麼避免被騙", "我怕被騙", "如果我被騙了怎麼辦", "解除分期付款", "剛收到簡訊要我付款",
    "老婦被騙80萬", "他要我提供驗證碼", "想了解轉帳詐騙",
    "詐騙手法轉變了嗎", "我刷臉書看到廣告了", "有人傳了帳號給我", "我轉傳給朋友了",
])
def test_ignores_questions_and_people_not_harmed_yet(text):
    assert not is_emergency(text)
