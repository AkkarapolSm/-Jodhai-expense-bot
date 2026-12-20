from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple
from app.db.supabase_client import get_supabase

BKK_TZ = timezone(timedelta(hours=7))


def get_date_range_for_keyword(text: str) -> Tuple[str, datetime, datetime]:
    now = datetime.now(BKK_TZ)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    lower = text.strip().lower()

    if "สัปดาห์" in lower or "วีค" in lower or lower == "w":
        start = start_today - timedelta(days=now.weekday())
        return "สรุปสัปดาห์นี้", start, now
    if "เดือน" in lower or lower == "m":
        start = start_today.replace(day=1)
        return "สรุปเดือนนี้", start, now
    return "สรุปวันนี้", start_today, now


def get_user_summary(
    user_id: str,
    start_dt: datetime,
    end_dt: datetime,
    category: str | None = None,
) -> Dict:
    """Strictly use PostgreSQL RPC get_tx_summary() for accurate math."""
    supabase = get_supabase()
    res = supabase.rpc(
        "get_tx_summary",
        {
            "p_user_id": user_id,
            "p_start_date": start_dt.isoformat(),
            "p_end_date": end_dt.isoformat(),
            "p_category": category,
            "p_tx_type": None,
        },
    ).execute()

    rows: List[dict] = res.data or []
    total_income = 0.0
    total_expense = 0.0
    expense_by_cat: List[dict] = []

    for r in rows:
        amt = float(r["total_amount"])
        if r["tx_type"] == "income":
            total_income += amt
        elif r["tx_type"] == "expense":
            total_expense += amt
            expense_by_cat.append(
                {
                    "category": r["category"],
                    "amount": amt,
                    "count": int(r["tx_count"]),
                }
            )

    accounts_res = (
        supabase.table("accounts")
        .select("current_balance")
        .eq("user_id", user_id)
        .execute()
    )
    balances = [
        float(account["current_balance"])
        for account in (accounts_res.data or [])
        if account.get("current_balance") is not None
    ]

    return {
        "total_income": total_income,
        "total_expense": total_expense,
        "net": total_income - total_expense,
        "categories": expense_by_cat,
        "total_balance": sum(balances) if balances else None,
    }


def get_user_balances(user_id: str) -> str:
    supabase = get_supabase()
    res = (
        supabase.table("accounts")
        .select("bank_name, account_no, account_label, current_balance")
        .eq("user_id", user_id)
        .execute()
    )
    rows = res.data or []
    if not rows:
        return "ยังไม่พบบัญชีธนาคารในระบบครับ ลอง Forward อีเมลแจ้งเตือนรายการแรกเข้ามาก่อนได้เลย"

    lines = ["💰 ยอดเงินคงเหลือแยกตามบัญชี"]
    total = 0.0
    for r in rows:
        label = r.get("account_label") or f"{r['bank_name']} ({r['account_no']})"
        bal = r.get("current_balance")
        if bal is not None:
            bal_f = float(bal)
            total += bal_f
            lines.append(f"• {label}: {bal_f:,.2f} บาท")
        else:
            lines.append(f"• {label}: (ยังไม่ทราบยอดคงเหลือ)")

    lines.append(f"\nรวมทั้งหมด: {total:,.2f} บาท")
    return "\n".join(lines)


def get_recent_transactions(user_id: str, limit: int = 10) -> List[dict]:
    supabase = get_supabase()
    res = (
        supabase.table("transactions")
        .select("id, tx_type, amount, merchant, category, source_app, note, tx_date")
        .eq("user_id", user_id)
        .order("tx_date", desc=True)
        .limit(limit)
        .execute()
    )
    return res.data or []


def search_transactions(user_id: str, keyword: str, limit: int = 10) -> List[dict]:
    kw = keyword.strip()
    if not kw:
        return []
    supabase = get_supabase()
    safe_kw = kw.replace(",", " ").replace("(", " ").replace(")", " ")
    pattern = f"%{safe_kw}%"
    res = (
        supabase.table("transactions")
        .select("id, tx_type, amount, merchant, category, source_app, note, tx_date")
        .eq("user_id", user_id)
        .or_(f"merchant.ilike.{pattern},category.ilike.{pattern},note.ilike.{pattern}")
        .order("tx_date", desc=True)
        .limit(limit)
        .execute()
    )
    return res.data or []


def format_transactions_list(title: str, rows: List[dict]) -> str:
    if not rows:
        return f"{title}\n\nไม่พบรายการครับ"

    lines = [title, ""]
    for row in rows:
        tx_type = row.get("tx_type", "expense")
        sign = "+" if tx_type == "income" else ("-" if tx_type == "expense" else "")
        amount = float(row.get("amount", 0))
        merchant = row.get("merchant") or "Unknown"
        category = row.get("category") or "อื่นๆ"
        note = (row.get("note") or "").strip()
        raw_date = row.get("tx_date") or ""
        try:
            dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(BKK_TZ)
            date_str = dt.strftime("%d/%m %H:%M")
        except ValueError:
            date_str = raw_date[:10]

        line = f"• {date_str} | {merchant} {sign}{amount:,.2f}฿ ({category})"
        if note:
            line += f" — {note}"
        lines.append(line)

    return "\n".join(lines)


def build_summary_flex_bubble(title: str, summary: Dict) -> dict:
    total_balance = summary.get("total_balance")
    balance_text = (
        f"{total_balance:,.2f} ฿" if total_balance is not None else "ยังไม่มีข้อมูล"
    )
    cat_contents = []
    for item in summary["categories"][:5]:
        cat_contents.append(
            {
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": item["category"], "size": "sm", "color": "#555555", "flex": 2},
                    {"type": "text", "text": f"{item['amount']:,.2f} ฿", "size": "sm", "color": "#111111", "align": "end", "flex": 1},
                ],
            }
        )
    if not cat_contents:
        cat_contents.append({"type": "text", "text": "ยังไม่มีรายจ่ายในช่วงเวลานี้", "size": "sm", "color": "#999999"})

    return {
        "type": "bubble",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1DB446",
            "contents": [
                {"type": "text", "text": title, "color": "#FFFFFF", "weight": "bold", "size": "lg"}
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "รายรับ", "size": "sm", "color": "#1DB446"},
                        {"type": "text", "text": f"+{summary['total_income']:,.2f} ฿", "size": "sm", "color": "#1DB446", "align": "end", "weight": "bold"},
                    ],
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "รายจ่าย", "size": "sm", "color": "#E53935"},
                        {"type": "text", "text": f"-{summary['total_expense']:,.2f} ฿", "size": "sm", "color": "#E53935", "align": "end", "weight": "bold"},
                    ],
                },
                {"type": "separator", "margin": "md"},
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "ยอดเงินคงเหลือ", "size": "sm", "color": "#555555"},
                        {"type": "text", "text": balance_text, "size": "sm", "color": "#111111", "align": "end", "weight": "bold"},
                    ],
                },
                {"type": "text", "text": "หมวดที่ใช้จ่ายสูงสุด", "size": "xs", "color": "#888888", "margin": "md"},
                *cat_contents,
            ],
        },
    }
