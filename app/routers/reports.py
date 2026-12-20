from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response

from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.services.line_service import push_flex, push_text
from app.services.query_service import (
    build_summary_flex_bubble,
    get_date_range_for_keyword,
    get_user_summary,
)
from app.services.report_service import (
    build_monthly_comparison_text,
    generate_transactions_csv,
    parse_month_key,
    verify_export_token,
)

router = APIRouter(prefix="/reports", tags=["reports"])


def _require_secret(x_webhook_secret: Optional[str]) -> None:
    secret = get_settings().webhook_shared_secret
    if secret and x_webhook_secret != secret:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


@router.post("/digest/daily")
def trigger_daily_digest(x_webhook_secret: Optional[str] = Header(default=None)):
    _require_secret(x_webhook_secret)
    supabase = get_supabase()
    users = (
        supabase.table("users")
        .select("id, line_user_id")
        .eq("is_verified", True)
        .execute()
    ).data or []

    title, start_dt, end_dt = get_date_range_for_keyword("วันนี้")
    sent = 0
    for u in users:
        line_id = u.get("line_user_id")
        if not line_id:
            continue
        summary = get_user_summary(u["id"], start_dt, end_dt)
        bubble = build_summary_flex_bubble(f"🌙 {title}", summary)
        push_flex(line_id, f"สรุปยอดประจำวัน", bubble)
        sent += 1
    return {"status": "ok", "sent": sent}


@router.post("/digest/monthly")
def trigger_monthly_digest(x_webhook_secret: Optional[str] = Header(default=None)):
    _require_secret(x_webhook_secret)
    supabase = get_supabase()
    users = (
        supabase.table("users")
        .select("id, line_user_id")
        .eq("is_verified", True)
        .execute()
    ).data or []

    sent = 0
    for u in users:
        line_id = u.get("line_user_id")
        if not line_id:
            continue
        note, summary = build_monthly_comparison_text(u["id"])
        title = note.splitlines()[0]
        bubble = build_summary_flex_bubble(f"📅 {title}", summary)
        push_flex(line_id, title, bubble)
        push_text(line_id, note)
        sent += 1
    return {"status": "ok", "sent": sent}


@router.get("/export/csv")
def export_csv(
    user_id: str = Query(...),
    month: Optional[str] = Query(default=None),
    token: Optional[str] = Query(default=None),
    x_webhook_secret: Optional[str] = Header(default=None),
):
    m_key, _, _ = parse_month_key(month)
    secret = get_settings().webhook_shared_secret
    authorized_by_secret = bool(secret and x_webhook_secret == secret)
    authorized_by_token = verify_export_token(user_id, m_key, token or "")
    if not authorized_by_secret and not authorized_by_token:
        raise HTTPException(status_code=401, detail="Invalid export token")

    filename, csv_content = generate_transactions_csv(user_id, m_key)
    return Response(
        content=csv_content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
