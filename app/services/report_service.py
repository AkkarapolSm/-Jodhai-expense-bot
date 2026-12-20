import csv
import hashlib
import hmac
import io
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlencode

from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.services.query_service import get_user_summary

BKK_TZ = timezone(timedelta(hours=7))


def _month_range(year: int, month: int) -> Tuple[datetime, datetime]:
    start = datetime(year, month, 1, 0, 0, 0, tzinfo=BKK_TZ)
    if month == 12:
        end = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=BKK_TZ) - timedelta(microseconds=1)
    else:
        end = datetime(year, month + 1, 1, 0, 0, 0, tzinfo=BKK_TZ) - timedelta(microseconds=1)
    return start, end


def parse_month_key(month_str: Optional[str] = None) -> Tuple[str, datetime, datetime]:
    now = datetime.now(BKK_TZ)
    if month_str:
        try:
            dt = datetime.strptime(month_str.strip(), "%Y-%m")
            start, end = _month_range(dt.year, dt.month)
            return dt.strftime("%Y-%m"), start, end
        except ValueError:
            pass
    start, end = _month_range(now.year, now.month)
    return now.strftime("%Y-%m"), start, end


def previous_month_bounds(now: Optional[datetime] = None) -> Tuple[str, datetime, datetime, str, datetime, datetime]:
    ref = now or datetime.now(BKK_TZ)
    first_this_month = ref.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_prev = first_this_month - timedelta(days=1)
    prev_start, prev_end = _month_range(last_prev.year, last_prev.month)

    last_prev2 = prev_start - timedelta(days=1)
    prev2_start, prev2_end = _month_range(last_prev2.year, last_prev2.month)
    return (
        prev_start.strftime("%Y-%m"),
        prev_start,
        prev_end,
        prev2_start.strftime("%Y-%m"),
        prev2_start,
        prev2_end,
    )


def detect_subscriptions_from_rows(rows: List[dict]) -> List[Dict]:
    """
    Detect recurring monthly expenses appearing in >= 2 distinct YYYY-MM months
    with similar amounts (within ±10% or ±10 THB of the average).
    """
    grouped: Dict[str, List[dict]] = defaultdict(list)
    for row in rows:
        if row.get("tx_type") != "expense":
            continue
        merchant = (row.get("merchant") or "").strip()
        if not merchant or merchant.lower() == "unknown":
            continue
        key = merchant.lower()
        grouped[key].append(row)

    results: List[Dict] = []
    for items in grouped.values():
        months = set()
        amounts = []
        days = []
        latest_dt = None
        for r in items:
            raw_date = r.get("tx_date") or ""
            try:
                dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(BKK_TZ)
            except ValueError:
                continue
            months.add(dt.strftime("%Y-%m"))
            amounts.append(float(r.get("amount", 0)))
            days.append(dt.day)
            if latest_dt is None or dt > latest_dt:
                latest_dt = dt

        if len(months) < 2 or not amounts:
            continue

        avg_amount = sum(amounts) / len(amounts)
        if avg_amount <= 0:
            continue
        tolerance = max(10.0, avg_amount * 0.10)
        if all(abs(a - avg_amount) <= tolerance for a in amounts):
            typical_day = round(sum(days) / len(days))
            results.append(
                {
                    "merchant": items[0].get("merchant"),
                    "category": items[0].get("category") or "อื่นๆ",
                    "avg_amount": round(avg_amount, 2),
                    "months_count": len(months),
                    "typical_day": typical_day,
                    "last_paid": latest_dt.strftime("%d/%m/%Y") if latest_dt else "-",
                }
            )

    results.sort(key=lambda x: x["avg_amount"], reverse=True)
    return results


def detect_subscriptions(user_id: str, lookback_days: int = 120) -> List[Dict]:
    supabase = get_supabase()
    since = (datetime.now(BKK_TZ) - timedelta(days=lookback_days)).isoformat()
    res = (
        supabase.table("transactions")
        .select("merchant, category, amount, tx_type, tx_date")
        .eq("user_id", user_id)
        .eq("tx_type", "expense")
        .gte("tx_date", since)
        .order("tx_date", desc=True)
        .execute()
    )
    return detect_subscriptions_from_rows(res.data or [])


def format_subscriptions(subs: List[Dict]) -> str:
    if not subs:
        return "ยังไม่พบรายจ่ายประจำที่เกิดซ้ำตั้งแต่ 2 เดือนขึ้นไปครับ"

    lines = ["🔁 รายจ่ายประจำที่ตรวจพบ", ""]
    total = 0.0
    for s in subs:
        total += s["avg_amount"]
        lines.append(
            f"• {s['merchant']}: ~{s['avg_amount']:,.2f} ฿/เดือน "
            f"(จ่ายประจำวันที่ ~{s['typical_day']}, พบ {s['months_count']} เดือน)"
        )
    lines.append(f"\nรวมโดยประมาณ: {total:,.2f} ฿/เดือน")
    return "\n".join(lines)


def build_monthly_comparison_text(
    user_id: str,
    now: Optional[datetime] = None,
) -> Tuple[str, dict]:
    prev_label, prev_start, prev_end, prev2_label, prev2_start, prev2_end = previous_month_bounds(now)
    curr_summary = get_user_summary(user_id, prev_start, prev_end)
    prev_summary = get_user_summary(user_id, prev2_start, prev2_end)

    diff = curr_summary["total_expense"] - prev_summary["total_expense"]
    if prev_summary["total_expense"] > 0:
        pct = diff / prev_summary["total_expense"] * 100.0
        trend = f"เพิ่มขึ้น {pct:.1f}%" if diff > 0 else f"ลดลง {abs(pct):.1f}%"
    else:
        trend = "ไม่มีข้อมูลเดือนก่อนสำหรับเทียบ"

    title = f"สรุปเดือน {prev_label}"
    note = f"เทียบกับเดือน {prev2_label}: รายจ่าย{trend} ({diff:+,.2f} ฿)"
    return f"{title}\n{note}", curr_summary


def sign_export_token(user_id: str, month_key: str) -> str:
    secret = (get_settings().webhook_shared_secret or get_settings().line_channel_secret or "dev").encode("utf-8")
    msg = f"{user_id}:{month_key}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:24]


def verify_export_token(user_id: str, month_key: str, token: str) -> bool:
    if not token:
        return False
    expected = sign_export_token(user_id, month_key)
    return hmac.compare_digest(expected, token)


def build_csv_export_url(user_id: str, month_key: Optional[str] = None) -> Optional[str]:
    base = get_settings().public_base_url.strip().rstrip("/")
    if not base:
        return None
    m_key, _, _ = parse_month_key(month_key)
    token = sign_export_token(user_id, m_key)
    query = urlencode({"user_id": user_id, "month": m_key, "token": token})
    return f"{base}/reports/export/csv?{query}"


def generate_transactions_csv(user_id: str, month_key: Optional[str] = None) -> Tuple[str, str]:
    m_key, start_dt, end_dt = parse_month_key(month_key)
    supabase = get_supabase()
    res = (
        supabase.table("transactions")
        .select("tx_date, tx_type, amount, merchant, category, source_app, reference_id, note")
        .eq("user_id", user_id)
        .gte("tx_date", start_dt.isoformat())
        .lte("tx_date", end_dt.isoformat())
        .order("tx_date", desc=False)
        .execute()
    )
    rows = res.data or []

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["วันที่/เวลา", "ประเภท", "จำนวนเงิน (THB)", "ร้านค้า/ผู้รับ", "หมวดหมู่", "ช่องทาง", "เลขที่รายการ", "โน้ต"])
    for r in rows:
        raw_date = r.get("tx_date") or ""
        try:
            dt_str = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            dt_str = raw_date
        writer.writerow(
            [
                dt_str,
                r.get("tx_type", ""),
                f"{float(r.get('amount', 0)):.2f}",
                r.get("merchant", ""),
                r.get("category", ""),
                r.get("source_app", ""),
                r.get("reference_id", "") or "",
                r.get("note", "") or "",
            ]
        )

    # UTF-8 with BOM so Microsoft Excel & Google Sheets open Thai cleanly
    return f"expenses_{m_key}.csv", "\ufeff" + buf.getvalue()
