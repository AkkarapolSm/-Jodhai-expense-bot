from app.parsers.kplus import parse_kplus_email

SAMPLE_KPLUS_BILL = """
เรียน ผู้ใช้โทรศัพท์หมายเลข 09-XXXX-4578
เรื่อง แจ้งผลการทำรายการชำระค่าสินค้าและบริการ (สำเร็จ)

วันที่ทำรายการ: 19/12/2026 20:38:14
เลขที่รายการ: 016353203814072788
ชำระเงินจากบัญชี: xxx-x-x0366-x
เพื่อเข้าบัญชีบริษัท: ดีแทครายเดือน
จำนวนเงิน (บาท): 191.53
ค่าธรรมเนียม (บาท): 0.00
ยอดถอนได้ (บาท): 882.51
"""


def test_parse_kplus_bill_payment():
    tx = parse_kplus_email("แจ้งผลการทำรายการ", SAMPLE_KPLUS_BILL)
    assert tx is not None
    assert tx.bank_name == "KBank"
    assert tx.account_no == "xxx-x-x0366-x"
    assert tx.merchant == "ดีแทครายเดือน"
    assert tx.amount == 191.53
    assert tx.current_balance == 882.51
    assert tx.reference_id == "016353203814072788"


def test_parse_kplus_available_balance_from_english_email():
    body = """
    Transaction Date: 20/12/2026 04:14:24
    Transaction Number: 016354041424BPM03467
    Paid From Account: xxx-x-x0366-x
    Company Name: Shop
    Amount (THB): 50.00
    Available Balance (THB): 712.13
    """

    tx = parse_kplus_email("Result of Bill Payment (Success)", body)

    assert tx is not None
    assert tx.current_balance == 712.13


def test_parse_kplus_prefers_beneficiary_name_over_account_number():
    body = """
    วันที่ทำรายการ: 20/12/2026  19:53:39
    เลขที่รายการ: 016354195339ATF08295
    โอนเงินจากบัญชี: xxx-x-x0366-x
    ธนาคารผู้รับเงิน: ธนาคารกสิกรไทย
    เพื่อเข้าบัญชี: 121-2-78011-8
    ชื่อบัญชี: นาย อัครพล สิมลี
    จำนวนเงิน (บาท): 20.00
    ยอดถอนได้ (บาท): 572.13
    """

    tx = parse_kplus_email("แจ้งผลการทำรายการโอนเงิน", body)

    assert tx is not None
    assert tx.account_no == "xxx-x-x0366-x"
    assert tx.merchant == "นาย อัครพล สิมลี (121-2-78011-8)"
    assert tx.amount == 20.00
    assert tx.current_balance == 572.13
