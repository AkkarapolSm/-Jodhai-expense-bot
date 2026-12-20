import base64
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import httpx

from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.parsers.router import parse_email
from app.services.budget_service import check_budget_alerts
from app.services.line_service import push_text, push_tx_notification
from app.services.transaction_service import save_or_merge_transaction

logger = logging.getLogger(__name__)
BKK_TZ = timezone(timedelta(hours=7))

PAYMENT_SUBJECT_RE = re.compile(
    r"แจ้งผลการทำรายการ|ทำธุรกรรม|แจ้งเตือนการทำรายการ|แจ้งเตือนรายการ|ชำระเงิน|โอนเงิน|ใบเสร็จ|ตัดเงิน|หักบัญชี|เงินเข้า|รับโอน|funds transfer|payment|transfer|receipt|transaction|charged|debited|purchase|order confirmation",
    re.IGNORECASE,
)
NON_PAYMENT_SUBJECT_RE = re.compile(
    r"เข้าสู่ระบบ|login|sign[\s\-]?in|\botp\b|newsletter|new season|free draws|monthly build|developer program|policy update|อัปเดตนโยบาย|ยอดเกินกำหนด|overdue|payment due|payment issue|payment failed|payment method|อัปเดตการชำระเงิน|suspended|สิ้นสุด|expired",
    re.IGNORECASE,
)
GMAIL_QUERY_BASE = (
    '{from:kasikornbank.com from:scb.co.th from:krungthai.com from:krungsri.com '
    'from:bangkokbank.com from:bualuang.co.th from:ttbbank.com from:gsb.or.th from:truemoney.com '
    'subject:"แจ้งผลการทำรายการ" subject:"ทำธุรกรรม" subject:"ชำระเงิน" subject:โอนเงิน subject:ใบเสร็จ subject:ตัดเงิน subject:เงินเข้า '
    'subject:payment subject:transfer subject:receipt subject:transaction subject:charged subject:debited subject:purchase subject:"order confirmation"} '
    '-category:promotions -category:social -category:forums'
)


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    padded = data + "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")


def extract_mime_bodies(payload: dict) -> Tuple[str, str]:
    """Recursively extract (plain_text, html_text) from a Gmail API message payload."""
    plain_parts: List[str] = []
    html_parts: List[str] = []

    def _walk(part: dict) -> None:
        mime_type = (part.get("mimeType") or "").lower()
        body_data = (part.get("body") or {}).get("data") or ""
        if mime_type == "text/plain" and body_data:
            plain_parts.append(_decode_b64url(body_data))
        elif mime_type == "text/html" and body_data:
            html_parts.append(_decode_b64url(body_data))
        for child in part.get("parts") or []:
            _walk(child)

    _walk(payload or {})
    return "\n".join(plain_parts).strip(), "\n".join(html_parts).strip()


def _header_map(payload: dict) -> Dict[str, str]:
    return {
        (h.get("name") or "").lower(): (h.get("value") or "")
        for h in (payload.get("headers") or [])
    }


async def refresh_access_token(refresh_token: str) -> str:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise RuntimeError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not configured")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        return resp.json()["access_token"]


async def sync_user_gmail(user: dict, max_messages: int = 25) -> Dict:
    """
    Pull new payment emails for a single connected user from Gmail API,
    parse them, save/dedup into Supabase, and push LINE notifications.
    """
    user_id = user["id"]
    line_user_id = user.get("line_user_id")
    refresh_token = user.get("gmail_refresh_token")
    if not refresh_token:
        return {"user_id": user_id, "status": "not_connected", "processed": 0}

    supabase = get_supabase()
    scan_started_at = datetime.now(timezone.utc)
    raw_checkpoint = user.get("gmail_last_checked_at")
    if raw_checkpoint:
        checkpoint_dt = datetime.fromisoformat(raw_checkpoint.replace("Z", "+00:00"))
    else:
        checkpoint_dt = scan_started_at - timedelta(days=1)

    after_str = (checkpoint_dt - timedelta(days=1)).strftime("%Y/%m/%d")
    query = f"{GMAIL_QUERY_BASE} after:{after_str}"

    access_token = await refresh_access_token(refresh_token)
    headers = {"Authorization": f"Bearer {access_token}"}

    created_count = 0
    skipped_count = 0
    latest_seen_dt = checkpoint_dt

    async with httpx.AsyncClient(timeout=30.0) as client:
        list_resp = await client.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers=headers,
            params={"q": query, "maxResults": max_messages},
        )
        list_resp.raise_for_status()
        msg_refs = list_resp.json().get("messages") or []

        for ref in msg_refs:
            msg_resp = await client.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{ref['id']}",
                headers=headers,
                params={"format": "full"},
            )
            msg_resp.raise_for_status()
            msg = msg_resp.json()

            internal_ms = int(msg.get("internalDate") or 0)
            msg_dt = (
                datetime.fromtimestamp(internal_ms / 1000.0, tz=timezone.utc)
                if internal_ms
                else scan_started_at
            )
            if msg_dt <= checkpoint_dt:
                continue

            payload = msg.get("payload") or {}
            hdrs = _header_map(payload)
            subject = hdrs.get("subject", "")
            original_from = hdrs.get("from", "")

            if not PAYMENT_SUBJECT_RE.search(subject) or NON_PAYMENT_SUBJECT_RE.search(subject):
                skipped_count += 1
                if msg_dt > latest_seen_dt:
                    latest_seen_dt = msg_dt
                continue

            body_text, body_html = extract_mime_bodies(payload)
            parsed_tx = await parse_email(
                original_from=original_from,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                received_at=msg_dt.isoformat(),
            )
            if not parsed_tx:
                skipped_count += 1
                if msg_dt > latest_seen_dt:
                    latest_seen_dt = msg_dt
                continue

            saved_tx, status, confidence = save_or_merge_transaction(
                user_id=user_id,
                tx=parsed_tx,
                raw_snippet=(body_text or subject)[:500],
            )
            if line_user_id and not saved_tx.get("line_notified_at"):
                tx_for_notify = saved_tx
                if parsed_tx.current_balance is not None and tx_for_notify.get("current_balance") is None:
                    tx_for_notify = {**saved_tx, "current_balance": parsed_tx.current_balance}
                push_tx_notification(line_user_id, tx_for_notify, confidence)
                supabase.table("transactions").update(
                    {"line_notified_at": datetime.now(timezone.utc).isoformat()}
                ).eq("id", saved_tx["id"]).execute()

            if status == "created":
                created_count += 1
                if saved_tx.get("tx_type") == "expense" and line_user_id:
                    for alert_msg in check_budget_alerts(user_id, saved_tx.get("category") or "อื่นๆ"):
                        try:
                            push_text(line_user_id, alert_msg)
                        except Exception:
                            logger.warning("Failed sending budget alert for user %s", user_id, exc_info=True)

            if msg_dt > latest_seen_dt:
                latest_seen_dt = msg_dt

    new_checkpoint = max(latest_seen_dt, scan_started_at).isoformat()
    supabase.table("users").update({"gmail_last_checked_at": new_checkpoint}).eq("id", user_id).execute()

    return {
        "user_id": user_id,
        "status": "ok",
        "created": created_count,
        "skipped": skipped_count,
    }


async def sync_all_connected_users() -> List[Dict]:
    supabase = get_supabase()
    res = (
        supabase.table("users")
        .select("id, line_user_id, registered_email, gmail_refresh_token, gmail_last_checked_at")
        .execute()
    )
    users = [u for u in (res.data or []) if u.get("gmail_refresh_token")]
    results: List[Dict] = []
    for u in users:
        try:
            results.append(await sync_user_gmail(u))
        except Exception as exc:
            logger.exception("Gmail sync failed for user %s", u["id"])
            results.append({"user_id": u["id"], "status": "error", "error": str(exc)})
    return results
