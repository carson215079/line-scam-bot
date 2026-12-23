"""底部選單：按鈕都有對應功能、不留空隙、失敗時不影響舊選單。"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import scripts.setup_rich_menu as menu
from bot import cards, handler


def test_buttons_fill_the_menu_and_send_known_commands():
    areas = menu.build_menu().areas
    assert sum(a.bounds.width for a in areas) == menu.WIDTH
    assert [a.bounds.x for a in areas] == [0, 833, 1667]
    known = {cards.HELP_COMMAND, *handler.EMERGENCY_COMMANDS, *handler.PRIVACY_COMMANDS}
    assert {a.action.text for a in areas} <= known


def test_image_matches_line_requirements():
    data = open(menu.IMAGE_PATH, "rb").read()
    assert len(data) <= 1024 * 1024
    assert (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")) == (menu.WIDTH, menu.HEIGHT)


def _api():
    api = MagicMock()
    api.create_rich_menu.return_value.rich_menu_id = "new"
    api.get_rich_menu_list.return_value.richmenus = [
        SimpleNamespace(name=n, rich_menu_id=i)
        for n, i in [(menu.MENU_NAME, "old"), (menu.MENU_NAME, "new"), ("使用者自建", "other")]]
    return api


def test_apply_replaces_only_its_own_old_menu():
    api = _api()
    menu.apply_menu(api, MagicMock())
    api.set_default_rich_menu.assert_called_once_with("new")
    assert [c.args[0] for c in api.delete_rich_menu.call_args_list] == ["old"]


def test_failed_upload_keeps_the_old_menu():
    api, blob = _api(), MagicMock()
    blob.set_rich_menu_image.side_effect = Exception("upload failed")
    with pytest.raises(Exception, match="upload failed"):
        menu.apply_menu(api, blob)
    assert not api.set_default_rich_menu.called
    assert [c.args[0] for c in api.delete_rich_menu.call_args_list] == ["new"]
