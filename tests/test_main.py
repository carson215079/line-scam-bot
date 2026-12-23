"""入口：請求大小上限與管理端點驗證。"""
import runpy

import pytest


@pytest.fixture
def client(mocker, monkeypatch):
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    mocker.patch("db.database.init_db")
    mocker.patch("linebot.v3.messaging.MessagingApi.get_bot_info")
    return runpy.run_path("main.py", run_name="main")["app"].test_client()


def test_oversized_request_is_rejected(client):
    assert client.post("/callback", data=b"x" * (2 * 1024 * 1024)).status_code == 413


def test_normal_size_request_reaches_signature_check(client):
    assert client.post("/callback", data="{}").status_code == 400


@pytest.mark.parametrize("key", ["wrong", "é", ""])
def test_wrong_admin_key_is_rejected(client, key):
    response = client.get("/tasks/broadcast", headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 403
