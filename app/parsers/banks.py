import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.parsers.models import ParsedTransaction

BKK_TZ = timezone(timedelta(hours=7))


def _parse_amount(raw: str) -> float:
    return float(raw.replace(",", "").strip())


def _parse_flexible_dt(raw: Optional[str]) -> datetime:
    if not raw:
        return datetime.now(BKK_TZ)
    text = raw.strip()
    for fmt in (
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%y %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.year >= 2400:
                dt = dt.replace(year=dt.year - 543)
            return dt.replace(tzinfo=BKK_TZ)
        except ValueError:
            continue
    return datetime.now(BKK_TZ)


def _detect_tx_type(text: str) -> str:
    income_markers = ("เงินเข้า", "ได้รับเงินโอน", "รับโอน", "ได้รับเงิน", "credited", "deposit", "refund", "คืนเงิน")
    lower = text.lower()
    if any(k in lower for k in income_markers):
        return "income"
    return "expense"


def parse_scb_email(subject: str, body: str) -> Optional[ParsedTransaction]:
    """Regex fast-path parser for SCB / SCB EASY notification emails."""
    amount_m = re.search(
        r"(?:จำนวนเงิน|ยอดเงิน|Amount)(?:\s*\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )
    if not amount_m:
        return None

    tx_no_m = re.search(
        r"(?:เลขที่รายการ|รหัสอ้างอิง|Transaction ID|Ref(?:erence)?\.?\s*(?:No|ID)?)\s*[:\-]?\s*([A-Za-z0-9\-]+)",
        body,
        re.IGNORECASE,
    )
    date_m = re.search(
        r"(?:วันที่ทำรายการ|วันที่|Transaction Date|Date)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{2,4}\s+\d{2}:\d{2}(?::\d{2})?)",
        body,
        re.IGNORECASE,
    )
    acc_m = re.search(
        r"(?:จากบัญชี|บัญชีผู้โอน|From Account)\s*[:\-]?\s*([xX\d\-]+)",
        body,
        re.IGNORECASE,
    )
    merchant_m = re.search(
        r"(?:ชื่อบัญชีผู้รับ|ผู้รับเงิน|ร้านค้า|ไปยัง|To Account|Beneficiary|Merchant)\s*[:\-]?\s*([^\r\n]+)",
        body,
        re.IGNORECASE,
    )
    balance_m = re.search(
        r"(?:ยอดเงินคงเหลือ|ยอดคงเหลือ|Available Balance)\s*(?:\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )

    return ParsedTransaction(
        is_payment=True,
        tx_date=_parse_flexible_dt(date_m.group(1) if date_m else None),
        source_app="SCB EASY",
        bank_name="SCB",
        account_no=acc_m.group(1).strip() if acc_m else None,
        merchant=merchant_m.group(1).strip() if merchant_m else "Unknown",
        amount=_parse_amount(amount_m.group(1)),
        currency="THB",
        tx_type=_detect_tx_type(f"{subject} {body}"),
        category="อื่นๆ",
        reference_id=tx_no_m.group(1).strip() if tx_no_m else None,
        current_balance=_parse_amount(balance_m.group(1)) if balance_m else None,
        confidence=0.9 if merchant_m else 0.6,
    )


def parse_ktb_email(subject: str, body: str) -> Optional[ParsedTransaction]:
    """Regex fast-path parser for Krungthai NEXT / KTB notification emails."""
    amount_m = re.search(
        r"(?:จำนวนเงิน|ยอดชำระ|Amount)(?:\s*\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )
    if not amount_m:
        return None

    tx_no_m = re.search(
        r"(?:เลขที่อ้างอิง|เลขที่รายการ|Reference No\.?|Transaction No\.?)\s*[:\-]?\s*([A-Za-z0-9\-]+)",
        body,
        re.IGNORECASE,
    )
    date_m = re.search(
        r"(?:วันที่ทำรายการ|วันที่|Date/Time|Date)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{2,4}\s+\d{2}:\d{2}(?::\d{2})?)",
        body,
        re.IGNORECASE,
    )
    acc_m = re.search(
        r"(?:จากบัญชี|บัญชีต้นทาง|From Account)\s*[:\-]?\s*([xX\d\-]+)",
        body,
        re.IGNORECASE,
    )
    merchant_m = re.search(
        r"(?:ชื่อผู้รับ|บัญชีผู้รับ|ผู้ให้บริการ|To|Beneficiary|Company Name)\s*[:\-]?\s*([^\r\n]+)",
        body,
        re.IGNORECASE,
    )
    balance_m = re.search(
        r"(?:ยอดเงินคงเหลือ|ยอดที่ใช้ได้|Available Balance)\s*(?:\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )

    return ParsedTransaction(
        is_payment=True,
        tx_date=_parse_flexible_dt(date_m.group(1) if date_m else None),
        source_app="Krungthai NEXT",
        bank_name="KTB",
        account_no=acc_m.group(1).strip() if acc_m else None,
        merchant=merchant_m.group(1).strip() if merchant_m else "Unknown",
        amount=_parse_amount(amount_m.group(1)),
        currency="THB",
        tx_type=_detect_tx_type(f"{subject} {body}"),
        category="อื่นๆ",
        reference_id=tx_no_m.group(1).strip() if tx_no_m else None,
        current_balance=_parse_amount(balance_m.group(1)) if balance_m else None,
        confidence=0.9 if merchant_m else 0.6,
    )


def parse_bay_email(subject: str, body: str) -> Optional[ParsedTransaction]:
    """Regex fast-path parser for Krungsri (BAY) notification emails."""
    amount_m = re.search(
        r"(?:จำนวนเงิน|Amount)(?:\s*\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )
    if not amount_m:
        return None

    tx_no_m = re.search(
        r"(?:เลขที่อ้างอิง|รหัสอ้างอิง|Ref(?:erence)?\.?\s*(?:No|Code)?)\s*[:\-]?\s*([A-Za-z0-9\-]+)",
        body,
        re.IGNORECASE,
    )
    date_m = re.search(
        r"(?:วันที่ทำรายการ|วันเวลา|Date)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{2,4}\s+\d{2}:\d{2}(?::\d{2})?)",
        body,
        re.IGNORECASE,
    )
    acc_m = re.search(
        r"(?:จากบัญชี|From Account)\s*[:\-]?\s*([xX\d\-]+)",
        body,
        re.IGNORECASE,
    )
    merchant_m = re.search(
        r"(?:ชื่อบัญชีผู้รับ|ผู้รับ|ร้านค้า|To Account|Merchant|Beneficiary)\s*[:\-]?\s*([^\r\n]+)",
        body,
        re.IGNORECASE,
    )
    balance_m = re.search(
        r"(?:ยอดเงินคงเหลือ|Available Balance)\s*(?:\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )

    return ParsedTransaction(
        is_payment=True,
        tx_date=_parse_flexible_dt(date_m.group(1) if date_m else None),
        source_app="Krungsri",
        bank_name="BAY",
        account_no=acc_m.group(1).strip() if acc_m else None,
        merchant=merchant_m.group(1).strip() if merchant_m else "Unknown",
        amount=_parse_amount(amount_m.group(1)),
        currency="THB",
        tx_type=_detect_tx_type(f"{subject} {body}"),
        category="อื่นๆ",
        reference_id=tx_no_m.group(1).strip() if tx_no_m else None,
        current_balance=_parse_amount(balance_m.group(1)) if balance_m else None,
        confidence=0.9 if merchant_m else 0.6,
    )


def parse_truemoney_email(subject: str, body: str) -> Optional[ParsedTransaction]:
    """Regex fast-path parser for TrueMoney Wallet receipt emails."""
    amount_m = re.search(
        r"(?:จำนวนเงิน|ยอดชำระ|รวมทั้งสิ้น|Amount)(?:\s*\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )
    if not amount_m:
        return None

    tx_no_m = re.search(
        r"(?:เลขที่รายการ|รหัสอ้างอิง|หมายเลขคำสั่งซื้อ|Transaction ID|Order ID|Ref\.?\s*No\.?)\s*[:\-]?\s*([A-Za-z0-9\-]+)",
        body,
        re.IGNORECASE,
    )
    date_m = re.search(
        r"(?:วันที่ทำรายการ|วันที่|Date)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{2,4}\s+\d{2}:\d{2}(?::\d{2})?)",
        body,
        re.IGNORECASE,
    )
    merchant_m = re.search(
        r"(?:ชำระเงินให้|ร้านค้า|ผู้รับเงิน|รายการ|Merchant|Paid to|Item)\s*[:\-]?\s*([^\r\n]+)",
        body,
        re.IGNORECASE,
    )
    balance_m = re.search(
        r"(?:ยอดเงินคงเหลือ|Remaining Balance|Wallet Balance)\s*(?:\((?:บาท|THB)\))?\s*[:\-]?\s*([\d,]+\.\d{2})",
        body,
        re.IGNORECASE,
    )

    return ParsedTransaction(
        is_payment=True,
        tx_date=_parse_flexible_dt(date_m.group(1) if date_m else None),
        source_app="TrueMoney",
        bank_name="TrueMoney",
        account_no="wallet",
        merchant=merchant_m.group(1).strip() if merchant_m else "TrueMoney Payment",
        amount=_parse_amount(amount_m.group(1)),
        currency="THB",
        tx_type=_detect_tx_type(f"{subject} {body}"),
        category="อื่นๆ",
        reference_id=tx_no_m.group(1).strip() if tx_no_m else None,
        current_balance=_parse_amount(balance_m.group(1)) if balance_m else None,
        confidence=0.88 if merchant_m else 0.6,
    )
