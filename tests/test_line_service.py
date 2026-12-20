from types import SimpleNamespace

import pytest

from app.services import line_service


def test_get_api_client_uses_configured_line_token(monkeypatch):
    captured = {}

    class DummyConfiguration:
        def __init__(self, access_token):
            captured["access_token"] = access_token

    class DummyApiClient:
        def __init__(self, configuration):
            captured["configuration"] = configuration

    monkeypatch.setattr(
        line_service,
        "get_settings",
        lambda: SimpleNamespace(line_channel_access_token="  test-channel-token  "),
    )
    monkeypatch.setattr(line_service, "Configuration", DummyConfiguration)
    monkeypatch.setattr(line_service, "ApiClient", DummyApiClient)

    line_service._get_api_client()

    assert captured["access_token"] == "test-channel-token"


def test_get_api_client_rejects_missing_line_token(monkeypatch):
    monkeypatch.setattr(
        line_service,
        "get_settings",
        lambda: SimpleNamespace(line_channel_access_token=""),
    )

    with pytest.raises(RuntimeError, match="LINE_CHANNEL_ACCESS_TOKEN"):
        line_service._get_api_client()


def test_build_tx_flex_bubble_colors_balance_and_buttons():
    expense_bubble = line_service.build_tx_flex_bubble(
        {
            "id": "tx-1",
            "tx_type": "expense",
            "amount": 191.53,
            "merchant": "ดีแทครายเดือน",
            "category": "บิล/สาธารณูปโภค",
            "source_app": "K PLUS",
            "tx_date": "2026-12-20T03:00:00+00:00",
            "current_balance": 882.51,
            "note": "เน็ตมือถือ",
        },
        confidence=0.95,
    )
    assert expense_bubble["header"]["backgroundColor"] == "#E53935"
    body_text = str(expense_bubble["body"])
    assert "882.51 ฿" in body_text
    assert "เน็ตมือถือ" in body_text
    footer_actions = [
        btn["action"]["data"] for btn in expense_bubble["footer"]["contents"]
    ]
    assert "action=ask_cat&tx_id=tx-1" in footer_actions
    assert "action=ask_note&tx_id=tx-1" in footer_actions
    assert "action=confirm_del&tx_id=tx-1" in footer_actions

    income_bubble = line_service.build_tx_flex_bubble(
        {
            "id": "tx-2",
            "tx_type": "income",
            "amount": 15000,
            "merchant": "เงินเดือน",
            "category": "รายรับ",
            "source_app": "Manual",
        }
    )
    assert income_bubble["header"]["backgroundColor"] == "#1DB446"
    assert "+15,000.00 ฿" in str(income_bubble["header"])


def test_menu_flex_bubble_is_valid_line_schema():
    from linebot.v3.messaging import FlexContainer

    bubble = line_service.build_menu_flex_bubble()
    FlexContainer.from_dict(bubble)
    assert bubble["footer"]["contents"][0]["action"]["text"] == "คำสั่ง"
    assert "คำสั่งทั้งหมด" in line_service.HELP_COMMANDS_TEXT
