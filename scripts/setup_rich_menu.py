"""
設定 LINE 底部選單。會改到正式帳號，所有好友都會看到；請在新版程式部署完成後才執行。

  python scripts/setup_rich_menu.py            只檢查格式，不做任何變更
  python scripts/setup_rich_menu.py --apply    建立並啟用選單（重複執行會換成最新版）
  python scripts/setup_rich_menu.py --remove   移除本腳本建立的選單
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv
from linebot.v3.messaging import (
    ApiClient, Configuration, MessageAction, MessagingApi, MessagingApiBlob,
    RichMenuArea, RichMenuBounds, RichMenuRequest, RichMenuSize
)

from bot import cards

MENU_NAME = "scam-bot-main"   # 只會刪除同名的選單，不動其他選單
IMAGE_PATH = os.path.join(ROOT, "assets", "rich-menu.png")
WIDTH, HEIGHT = 2500, 843
# (起點 x, 寬度, 按下後送出的文字)
BUTTONS = [
    (0, 833, cards.HELP_COMMAND),
    (833, 834, cards.EMERGENCY_COMMAND),
    (1667, 833, cards.PRIVACY_COMMAND),
]


def build_menu() -> RichMenuRequest:
    return RichMenuRequest(
        size=RichMenuSize(width=WIDTH, height=HEIGHT),
        selected=True, name=MENU_NAME, chat_bar_text="常用功能",
        areas=[
            RichMenuArea(
                bounds=RichMenuBounds(x=x, y=0, width=width, height=HEIGHT),
                action=MessageAction(label=text, text=text)
            ) for x, width, text in BUTTONS
        ]
    )

def remove_menus(api, keep_id=None):
    for menu in api.get_rich_menu_list().richmenus:
        if menu.name == MENU_NAME and menu.rich_menu_id != keep_id:
            api.delete_rich_menu(menu.rich_menu_id)

def apply_menu(api, blob_api):
    """新選單完全就緒後才刪舊的，中途失敗時用戶仍看得到舊選單"""
    menu_id = api.create_rich_menu(build_menu()).rich_menu_id
    try:
        with open(IMAGE_PATH, "rb") as f:
            blob_api.set_rich_menu_image(menu_id, body=f.read(), _headers={"Content-Type": "image/png"})
        api.set_default_rich_menu(menu_id)
    except Exception:
        api.delete_rich_menu(menu_id)
        raise
    remove_menus(api, keep_id=menu_id)

def main(option: str = ""):
    load_dotenv()
    config = Configuration(access_token=os.environ["LINE_CHANNEL_ACCESS_TOKEN"])
    with ApiClient(config) as client:
        api = MessagingApi(client)
        if option == "--remove":
            remove_menus(api)
            print("已移除底部選單")
            return
        api.validate_rich_menu_object(build_menu())
        if option == "--apply":
            apply_menu(api, MessagingApiBlob(client))
            print("已啟用底部選單，重新進入聊天室即可看到")
        else:
            print("格式檢查通過，未做任何變更；要啟用請加 --apply")


if __name__ == "__main__":
    main(*sys.argv[1:2])
