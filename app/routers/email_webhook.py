import logging
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from supabase import Client
from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.parsers.router import parse_email
from app.services.budget_service import check_budget_alerts
from app.services.line_service import push_text, push_tx_notification
from app.services.transaction_service import save_or_merge_transaction

router = APIRouter(prefix="/webhook", tags=["email"])
logger = logging.getLogger(__name__)


class InboundEmailPayload(BaseModel):
    sender_email: str
    original_from: str = ""
    subject: str = ""
    body_text: Optional[str] = None
    body_html: Optional[str] = None
    received_at: Optional[str] = None


def _send_pending_line_notification(
    supabase: Client,
    line_user_id: Optional[str],
    transaction: dict[str, Any],
    confidence: float,
) -> str:
    if not line_user_id:
        return "no_line_user"
    if transaction.get("line_notified_at"):
        return "already_sent"

    try:
        push_tx_notification(line_user_id, transaction, confidence)
    except Exception as exc:
        logger.exception("LINE push failed for transaction %s", transaction["id"])
        raise HTTPException(
            status_code=502,
            detail="LINE notification failed; the email can be retried",
        ) from exc

    supabase.table("transactions").update(
        {"line_notified_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", transaction["id"]).execute()
    return "sent"


@router.post("/email")
async def receive_email(
    payload: InboundEmailPayload,
    x_webhook_secret: Optional[str] = Header(default=None),
):
    settings = get_settings()
    if settings.webhook_shared_secret and x_webhook_secret != settings.webhook_shared_secret:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    supabase = get_supabase()
    sender_norm = payload.sender_email.strip().lower()

    # 1. Lookup registered user by email
    user_res = (
        supabase.table("users")
        .select("id, line_user_id, is_verified")
        .eq("registered_email", sender_norm)
        .limit(1)
        .execute()
    )
    if not user_res.data:
        return {"status": "ignored", "reason": f"Unregistered email: {sender_norm}"}

    user = user_res.data[0]
    if not user.get("is_verified"):
        return {"status": "ignored", "reason": "User email not verified yet"}

    # 2. Parse email (K PLUS regex fast-path -> Universal LLM fallback)
    parsed_tx = await parse_email(
        original_from=payload.original_from or payload.sender_email,
        subject=payload.subject,
        body_text=payload.body_text,
        body_html=payload.body_html,
        received_at=payload.received_at,
    )
    if not parsed_tx:
        return {"status": "ignored", "reason": "Not a payment email"}

    # 3. Save or merge (deduplication + 3-layer categorization)
    snippet = (payload.body_text or payload.subject or "")[:500]
    saved_tx, status, confidence = save_or_merge_transaction(
        user_id=user["id"],
        tx=parsed_tx,
        raw_snippet=snippet,
    )

    # 4. Attach latest balance for LINE notification display without altering DB row
    tx_for_notify = saved_tx
    if parsed_tx.current_balance is not None and tx_for_notify.get("current_balance") is None:
        tx_for_notify = {**saved_tx, "current_balance": parsed_tx.current_balance}

    notification_status = _send_pending_line_notification(
        supabase,
        user.get("line_user_id"),
        tx_for_notify,
        confidence,
    )

    if status == "created" and saved_tx.get("tx_type") == "expense" and user.get("line_user_id"):
        for alert_msg in check_budget_alerts(user["id"], saved_tx.get("category") or "อื่นๆ"):
            try:
                push_text(user["line_user_id"], alert_msg)
            except Exception:
                logger.warning("Failed sending budget alert for user %s", user["id"], exc_info=True)

    return {
        "status": status,
        "notification": notification_status,
        "transaction": saved_tx,
    }
