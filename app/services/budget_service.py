import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from app.db.supabase_client import get_supabase
from app.services.query_service import get_user_summary

logger = logging.getLogger(__name__)
BKK_TZ = timezone(timedelta(hours=7))

BUDGET_SET_RE = re.compile(r"^(?:ตั้ง)?งบ\s+(\S+)\s+([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?$")
BUDGET_OVERALL_SHORT_RE = re.compile(r"^(?:ตั้ง)?งบ\s+([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?$")
BUDGET_ALIAS_OVERALL = {"รวม", "ทั้งหมด", "เดือนนี้", "all", "total"}


def parse_budget_command(text: str) -> Optional[Tuple[str, float]]:
    """Parse 'งบ อาหาร 6000', 'ตั้งงบ รวม 15000', or shorthand 'งบ 15000'."""
    cleaned = text.strip()
    short_m = BUDGET_OVERALL_SHORT_RE.match(cleaned)
    if short_m:
        amount = float(short_m.group(1).replace(",", ""))
        if amount <= 0:
            return None
        return "ทั้งหมด", amount

    m = BUDGET_SET_RE.match(cleaned)
    if not m:
        return None
    category = m.group(1).strip()
    if category.lower() in BUDGET_ALIAS_OVERALL:
        category = "ทั้งหมด"
    amount = float(m.group(2).replace(",", ""))
    if amount <= 0:
        return None
    return category, amount


def _current_month_bounds(now: Optional[datetime] = None) -> Tuple[str, datetime, datetime]:
    now_dt = now or datetime.now(BKK_TZ)
    start_dt = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return now_dt.strftime("%Y-%m"), start_dt, now_dt


def set_budget(user_id: str, category: str, monthly_limit: float) -> dict:
    supabase = get_supabase()
    res = (
        supabase.table("budgets")
        .upsert(
            {
                "user_id": user_id,
                "category": category.strip(),
                "monthly_limit": round(monthly_limit, 2),
                "last_alert_level": 0,
                "updated_at": datetime.now(BKK_TZ).isoformat(),
            },
            on_conflict="user_id,category",
        )
        .execute()
    )
    return res.data[0] if res.data else {"category": category, "monthly_limit": monthly_limit}


def get_budget_status(user_id: str, now: Optional[datetime] = None) -> List[Dict]:
    supabase = get_supabase()
    res = (
        supabase.table("budgets")
        .select("id, category, monthly_limit, last_alert_month, last_alert_level")
        .eq("user_id", user_id)
        .order("category")
        .execute()
    )
    budgets = res.data or []
    if not budgets:
        return []

    month_key, start_dt, end_dt = _current_month_bounds(now)
    summary = get_user_summary(user_id, start_dt, end_dt)
    by_cat = {item["category"]: float(item["amount"]) for item in summary["categories"]}
    total_expense = float(summary["total_expense"])

    statuses: List[Dict] = []
    for row in budgets:
        cat = row["category"]
        limit_amt = float(row["monthly_limit"])
        spent = total_expense if cat == "ทั้งหมด" else by_cat.get(cat, 0.0)
        pct = (spent / limit_amt * 100.0) if limit_amt > 0 else 0.0
        statuses.append(
            {
                "id": row["id"],
                "category": cat,
                "monthly_limit": limit_amt,
                "spent": spent,
                "remaining": limit_amt - spent,
                "percent": pct,
                "month": month_key,
                "last_alert_month": row.get("last_alert_month"),
                "last_alert_level": int(row.get("last_alert_level") or 0),
            }
        )
    return statuses


def format_budget_status(statuses: List[Dict]) -> str:
    if not statuses:
        return (
            "ยังไม่ได้ตั้งงบประมาณครับ\n"
            "ลองพิมพ์ เช่น:\n"
            "• งบ อาหาร 6000\n"
            "• งบ รวม 15000"
        )

    lines = ["📊 งบประมาณเดือนนี้", ""]
    for item in statuses:
        pct = item["percent"]
        badge = "🔴" if pct >= 100 else ("🟠" if pct >= 80 else "🟢")
        lines.append(
            f"{badge} {item['category']}: {item['spent']:,.2f} / {item['monthly_limit']:,.2f} ฿ ({pct:.0f}%)"
        )
        if item["remaining"] >= 0:
            lines.append(f"   คงเหลือ: {item['remaining']:,.2f} ฿")
        else:
            lines.append(f"   เกินงบ: {abs(item['remaining']):,.2f} ฿")
    return "\n".join(lines)


def check_budget_alerts(user_id: str, category: str) -> List[str]:
    """
    Check if spending hit 80% or 100% for the transaction's category or overall ('ทั้งหมด').
    Updates last_alert_month / last_alert_level so alerts fire at most once per level per month.
    """
    try:
        statuses = get_budget_status(user_id)
    except Exception:
        logger.debug("Budgets table not available or query failed", exc_info=True)
        return []

    if not statuses:
        return []

    supabase = get_supabase()
    alerts: List[str] = []
    targets = {category, "ทั้งหมด"}

    for item in statuses:
        if item["category"] not in targets:
            continue
        pct = item["percent"]
        level = 100 if pct >= 100 else (80 if pct >= 80 else 0)
        if level == 0:
            continue

        prev_month = item.get("last_alert_month")
        prev_level = item.get("last_alert_level", 0)
        if prev_month == item["month"] and prev_level >= level:
            continue

        try:
            supabase.table("budgets").update(
                {
                    "last_alert_month": item["month"],
                    "last_alert_level": level,
                    "updated_at": datetime.now(BKK_TZ).isoformat(),
                }
            ).eq("id", item["id"]).execute()
        except Exception:
            logger.debug("Failed updating budget alert state", exc_info=True)

        if level == 100:
            alerts.append(
                f"🚨 แจ้งเตือนงบเกิน 100%!\n"
                f"หมวด '{item['category']}' ใช้ไปแล้ว {item['spent']:,.2f} / {item['monthly_limit']:,.2f} ฿ ({pct:.0f}%)"
            )
        else:
            alerts.append(
                f"⚠️ แจ้งเตือนงบใกล้เต็ม ({pct:.0f}%)\n"
                f"หมวด '{item['category']}' ใช้ไปแล้ว {item['spent']:,.2f} / {item['monthly_limit']:,.2f} ฿ "
                f"(เหลือ {item['remaining']:,.2f} ฿)"
            )

    return alerts
