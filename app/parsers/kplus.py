import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from app.parsers.models import ParsedTransaction

BKK_TZ = timezone(timedelta(hours=7))


def _parse_amount(value: str) -> float:
    return float(value.replace(",", "").strip())


def _parse_thai_datetime(raw: str) -> Optional[datetime]:
    # Format from K PLUS: 19/12/2026 20:38:14
    raw = raw.strip()
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=BKK_TZ)
        except ValueError:
            continue
    return None


def parse_kplus_email(subject: str, body: str) -> Optional[ParsedTransaction]:
    """Deterministic parser for K PLUS Thai/English notification emails."""
    date_m = re.search(r"(?:วันที่ทำรายการ|Transaction Date):\s*([^\r\n]+)", body)
    tx_no_m = re.search(r"(?:เลขที่รายการ|Transaction Number):\s*(\S+)", body)
    acc_m = re.search(
        r"(?:ชำระเงินจากบัญชี|โอนเงินจากบัญชี|โอนจากบัญชี|จากบัญชี|Paid From Account|From Account):\s*(\S+)",
        body,
    )
    recipient_name_m = re.search(
        r"(?:เพื่อเข้าบัญชีบริษัท|ชื่อบัญชีผู้รับ|ชื่อบัญชี|Company Name|Beneficiary Name|Account Name):\s*([^\r\n]+)",
        body,
    )
    to_acc_m = re.search(
        r"(?:เพื่อเข้าบัญชี|To Account):\s*([^\r\n]+)",
        body,
    )
    recipient_name = recipient_name_m.group(1).strip() if recipient_name_m else ""
    to_acc = to_acc_m.group(1).strip() if to_acc_m else ""
    if recipient_name and to_acc and to_acc not in recipient_name:
        merchant = f"{recipient_name} ({to_acc})"
    else:
        merchant = recipient_name or to_acc or "Unknown"
    amount_m = re.search(r"(?:จำนวนเงิน \(บาท\)|Amount \(THB\)):\s*([\d,]+\.\d{2})", body)
    balance_m = re.search(
        r"(?:ยอดถอนได้ \(บาท\)|Available Balance \(THB\)):\s*([\d,]+\.\d{2})",
        body,
    )

    if not tx_no_m or not amount_m:
        return None

    # Determine if incoming or outgoing
    tx_type = "expense"
    if any(k in body for k in ("เงินเข้าบัญชี", "ได้รับเงินโอน", "Credit", "Deposit")):
        tx_type = "income"

    return ParsedTransaction(
        is_payment=True,
        tx_date=_parse_thai_datetime(date_m.group(1)) if date_m else datetime.now(BKK_TZ),
        source_app="K PLUS",
        bank_name="KBank",
        account_no=acc_m.group(1).strip() if acc_m else None,
        merchant=merchant,
        amount=_parse_amount(amount_m.group(1)),
        currency="THB",
        tx_type=tx_type,
        category="อื่นๆ",
        reference_id=tx_no_m.group(1).strip(),
        current_balance=_parse_amount(balance_m.group(1)) if balance_m else None,
        confidence=0.95 if (recipient_name or to_acc) else 0.6,
    )
