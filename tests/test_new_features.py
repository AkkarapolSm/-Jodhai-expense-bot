from types import SimpleNamespace

import pytest

from app.parsers import slip_parser
from app.parsers.banks import (
    parse_bay_email,
    parse_bbl_email,
    parse_ktb_email,
    parse_scb_email,
    parse_truemoney_email,
)
from app.services.gmail_sync import NON_PAYMENT_SUBJECT_RE, PAYMENT_SUBJECT_RE
from app.services import budget_service, report_service
from scripts.setup_rich_menu import build_rich_menu_payload


def test_parse_budget_command():
    assert budget_service.parse_budget_command("งบ อาหาร 6000") == ("อาหาร", 6000.0)
    assert budget_service.parse_budget_command("ตั้งงบ รวม 15,000 บาท") == ("ทั้งหมด", 15000.0)
    assert budget_service.parse_budget_command("งบ 15000") == ("ทั้งหมด", 15000.0)
    assert budget_service.parse_budget_command("งบประมาณ") is None


def test_format_budget_status():
    text = budget_service.format_budget_status(
        [
            {
                "category": "อาหาร",
                "monthly_limit": 6000.0,
                "spent": 5000.0,
                "remaining": 1000.0,
                "percent": 83.3,
            },
            {
                "category": "บันเทิง",
                "monthly_limit": 1000.0,
                "spent": 1200.0,
                "remaining": -200.0,
                "percent": 120.0,
            },
        ]
    )
    assert "🟠 อาหาร" in text
    assert "🔴 บันเทิง" in text
    assert "เกินงบ: 200.00 ฿" in text


def test_other_bank_regex_parsers():
    scb = parse_scb_email(
        "SCB EASY Alert",
        """
        วันที่ทำรายการ: 20/12/2026 11:30:00
        เลขที่รายการ: SCB20261220001
        จากบัญชี: xxx-x-x1234-x
        ชื่อบัญชีผู้รับ: กาแฟอเมซอน
        จำนวนเงิน (บาท): 65.00
        ยอดเงินคงเหลือ (บาท): 5,000.00
        """,
    )
    assert scb is not None and scb.bank_name == "SCB" and scb.amount == 65.0
    assert scb.merchant == "กาแฟอเมซอน" and scb.current_balance == 5000.0

    ktb = parse_ktb_email(
        "แจ้งเตือนกรุงไทย",
        """
        วันที่ทำรายการ: 20/12/2569 12:00:00
        เลขที่อ้างอิง: KTB998877
        จากบัญชี: xxx-x-x9999-x
        ชื่อผู้รับ: การไฟฟ้าส่วนภูมิภาค
        จำนวนเงิน (บาท): 1,234.56
        """,
    )
    assert ktb is not None and ktb.bank_name == "KTB" and ktb.amount == 1234.56
    assert ktb.tx_date.year == 2026

    bay = parse_bay_email(
        "Krungsri Alert",
        """
        Date: 20/12/2026 14:20
        Ref No: BAY12345
        From Account: xxx-1-23456-x
        Merchant: Lotus's
        Amount (THB): 450.00
        """,
    )
    assert bay is not None and bay.bank_name == "BAY" and bay.amount == 450.0

    tmn = parse_truemoney_email(
        "TrueMoney Receipt",
        """
        Order ID: TMN778899
        Date: 20/12/2026 15:00
        Paid to: 7-Eleven
        Amount (THB): 120.00
        Wallet Balance (THB): 380.00
        """,
    )
    assert tmn is not None and tmn.bank_name == "TrueMoney" and tmn.merchant == "7-Eleven"
    assert tmn.current_balance == 380.0


def test_detect_subscriptions_from_rows():
    rows = [
        {"merchant": "Netflix", "category": "บันเทิง", "amount": 419.0, "tx_type": "expense", "tx_date": "2026-10-15T10:00:00+07:00"},
        {"merchant": "Netflix", "category": "บันเทิง", "amount": 419.0, "tx_type": "expense", "tx_date": "2026-11-15T10:00:00+07:00"},
        {"merchant": "Netflix", "category": "บันเทิง", "amount": 419.0, "tx_type": "expense", "tx_date": "2026-12-15T10:00:00+07:00"},
        {"merchant": "ข้าวเที่ยง", "category": "อาหาร", "amount": 60.0, "tx_type": "expense", "tx_date": "2026-12-15T12:00:00+07:00"},
        {"merchant": "ข้าวเที่ยง", "category": "อาหาร", "amount": 250.0, "tx_type": "expense", "tx_date": "2026-11-15T12:00:00+07:00"},
    ]
    subs = report_service.detect_subscriptions_from_rows(rows)
    assert len(subs) == 1
    assert subs[0]["merchant"] == "Netflix"
    assert subs[0]["months_count"] == 3
    text = report_service.format_subscriptions(subs)
    assert "Netflix" in text and "419.00" in text


def test_export_token_sign_and_verify(monkeypatch):
    monkeypatch.setattr(
        report_service,
        "get_settings",
        lambda: SimpleNamespace(
            webhook_shared_secret="test-secret",
            line_channel_secret="line-secret",
            public_base_url="https://example.ngrok-free.app",
        ),
    )
    token = report_service.sign_export_token("user-1", "2026-12")
    assert report_service.verify_export_token("user-1", "2026-12", token)
    assert not report_service.verify_export_token("user-1", "2026-11", token)
    url = report_service.build_csv_export_url("user-1", "2026-12")
    assert url is not None and "/reports/export/csv?" in url and "month=2026-12" in url


@pytest.mark.asyncio
async def test_parse_slip_image_gemini(monkeypatch):
    async def fake_gemini(image_bytes, mime_type):
        assert image_bytes == b"fake-jpeg"
        assert mime_type == "image/jpeg"
        return """{
          "is_payment": true,
          "tx_date": "2026-12-20T13:10:00+07:00",
          "source_app": "K PLUS",
          "bank_name": "KBank",
          "merchant": "ร้านกาแฟ",
          "amount": 75.0,
          "currency": "THB",
          "tx_type": "expense",
          "category": "อาหาร",
          "reference_id": "SLIP123456",
          "confidence": 0.95
        }"""

    monkeypatch.setattr(
        slip_parser,
        "get_settings",
        lambda: SimpleNamespace(llm_provider="gemini"),
    )
    monkeypatch.setattr(slip_parser, "_call_gemini_vision", fake_gemini)

    tx = await slip_parser.parse_slip_image(b"fake-jpeg")
    assert tx is not None
    assert tx.merchant == "ร้านกาแฟ"
    assert tx.amount == 75.0
    assert tx.reference_id == "SLIP123456"


def test_rich_menu_payload_has_six_areas():
    payload = build_rich_menu_payload()
    assert payload["size"] == {"width": 2500, "height": 1686}
    assert len(payload["areas"]) == 6
    texts = [a["action"]["text"] for a in payload["areas"]]
    assert texts == ["วันนี้", "สัปดาห์นี้", "เดือนนี้", "ยอดคงเหลือ", "ล่าสุด", "งบประมาณ"]


def test_real_scb_easy_multiline_email_and_filters():
    subj = "แจ้งเตือนจากแอป SCB Easy: บริการอัตโนมัติแจ้งเตือนการทำธุรกรรม"
    login_subj = "แจ้งเตือนจากแอพ SCB Easy: บริการอัตโนมัติแจ้งเตือนการเข้าสู่ระบบ"
    assert PAYMENT_SUBJECT_RE.search(subj)
    assert not NON_PAYMENT_SUBJECT_RE.search(subj)
    assert NON_PAYMENT_SUBJECT_RE.search(login_subj)

    body = """
    เรียน อัครพล สิมลี
    ประเภทของรายการ:
    โอนเงินพร้อมเพย์
    รายละเอียด:
    จาก ธนาคารไทยพาณิชย์ เบอร์บัญชี
    xxxxxx8417
    ไปยัง หมายเลขพร้อมเพย์ผู้รับเงิน
    0946454578
    จำนวนเงิน
    2.00 บาท
    วันและเวลาการทำรายการ:
    20 ธ.ค. 2569 ณ 22:50:03
    """
    tx = parse_scb_email(subj, body)
    assert tx is not None
    assert tx.bank_name == "SCB"
    assert tx.account_no == "xxxxxx8417"
    assert tx.amount == 2.00
    assert tx.tx_date.year == 2026 and tx.tx_date.month == 12 and tx.tx_date.day == 20
    assert "0946454578" in tx.merchant
    assert tx.reference_id is not None and tx.reference_id.startswith("scb-")

    bbl = parse_bbl_email(
        "แจ้งเตือนการโอนเงินธนาคารกรุงเทพ",
        """
        วันที่ทำรายการ: 20 ธ.ค. 2569 เวลา 22:15:00 น.
        เลขที่อ้างอิง: BBL20261220
        จากบัญชี: xxx-x-x5555-x
        บัญชีผู้รับ: นาย ทดสอบ ระบบ
        จำนวนเงิน (บาท): 100.00
        """,
    )
    assert bbl is not None and bbl.bank_name == "BBL" and bbl.amount == 100.0
    assert bbl.tx_date.year == 2026
