from app.routers.line_webhook import parse_manual_transaction
from app.services.query_service import format_transactions_list


def test_parse_manual_expense():
    tx = parse_manual_transaction("กาแฟ 65")
    assert tx is not None
    assert tx.tx_type == "expense"
    assert tx.merchant == "กาแฟ"
    assert tx.amount == 65.0
    assert tx.source_app == "Manual"
    assert tx.reference_id is not None and tx.reference_id.startswith("manual-")


def test_parse_manual_expense_with_prefix_and_comma():
    tx = parse_manual_transaction("จ่าย ค่าไฟ 1,250.50 บาท")
    assert tx is not None
    assert tx.tx_type == "expense"
    assert tx.merchant == "ค่าไฟ"
    assert tx.amount == 1250.50


def test_parse_manual_income_and_period_income():
    tx1 = parse_manual_transaction("รับเงิน 500")
    assert tx1 is not None
    assert tx1.tx_type == "income"
    assert tx1.amount == 500.0

    tx2 = parse_manual_transaction("รับเงินเดือนนี้ 15000")
    assert tx2 is not None
    assert tx2.tx_type == "income"
    assert tx2.merchant == "รายรับเดือนนี้"
    assert tx2.amount == 15000.0

    tx3 = parse_manual_transaction("รับอาทิตย์นี้ 3000")
    assert tx3 is not None
    assert tx3.tx_type == "income"
    assert tx3.merchant == "รายรับอาทิตย์นี้"
    assert tx3.amount == 3000.0

    tx4 = parse_manual_transaction("รับ 200 ขายของ")
    assert tx4 is not None
    assert tx4.tx_type == "income"
    assert tx4.merchant == "ขายของ"
    assert tx4.amount == 200.0


def test_parse_manual_ignores_commands():
    for cmd in (
        "วันนี้", "วัน", "d", "วีคนี้", "สัปดาห์นี้", "w", "เดือนนี้", "เดือน", "m",
        "ยอดคงเหลือ", "เงินเหลือ", "ยอด", "ล่าสุด", "ล่าสุด 20", "ค้นหา กาแฟ", "หา กาแฟ",
        "สรุป", "ซิงก์ 7", "งบ 15000", "งบ", "ค่าประจำ", "csv", "เมนู", "คำสั่ง", "help", "?",
    ):
        assert parse_manual_transaction(cmd) is None


def test_parse_manual_shorthands():
    inc1 = parse_manual_transaction("+500")
    assert inc1 is not None and inc1.tx_type == "income" and inc1.amount == 500.0

    inc2 = parse_manual_transaction("+500 ขายของ")
    assert inc2 is not None and inc2.tx_type == "income" and inc2.merchant == "ขายของ"

    inc3 = parse_manual_transaction("+3000 อาทิตย์นี้")
    assert inc3 is not None and inc3.tx_type == "income" and inc3.merchant == "รายรับอาทิตย์นี้"

    exp1 = parse_manual_transaction("-65 กาแฟ")
    assert exp1 is not None and exp1.tx_type == "expense" and exp1.amount == 65.0 and exp1.merchant == "กาแฟ"

    exp2 = parse_manual_transaction("65 กาแฟ")
    assert exp2 is not None and exp2.tx_type == "expense" and exp2.amount == 65.0 and exp2.merchant == "กาแฟ"


def test_format_transactions_list():
    text = format_transactions_list(
        "🧾 10 รายการล่าสุด",
        [
            {
                "tx_type": "income",
                "amount": 500,
                "merchant": "ค่าขนม",
                "category": "รายรับ",
                "note": "โอนเข้า",
                "tx_date": "2026-12-20T03:00:00+00:00",
            },
            {
                "tx_type": "expense",
                "amount": 65,
                "merchant": "กาแฟ",
                "category": "อาหาร",
                "note": "",
                "tx_date": "2026-12-20T04:00:00+00:00",
            },
        ],
    )
    assert "ค่าขนม +500.00฿" in text
    assert "โอนเข้า" in text
    assert "กาแฟ -65.00฿" in text
