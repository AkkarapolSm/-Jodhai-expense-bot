from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from app.db.supabase_client import get_supabase
from app.parsers.models import ParsedTransaction
from app.services.categorizer import resolve_category

BKK_TZ = timezone(timedelta(hours=7))


def _transaction_datetime(tx: ParsedTransaction) -> datetime:
    tx_dt = tx.tx_date or datetime.now(BKK_TZ)
    if tx_dt.tzinfo is None:
        tx_dt = tx_dt.replace(tzinfo=BKK_TZ)
    return tx_dt


def _is_newer_balance(tx_dt: datetime, balance_as_of: Optional[str]) -> bool:
    if not balance_as_of:
        return True

    balance_dt = datetime.fromisoformat(balance_as_of.replace("Z", "+00:00"))
    if balance_dt.tzinfo is None:
        balance_dt = balance_dt.replace(tzinfo=BKK_TZ)
    return tx_dt > balance_dt


def _upsert_account(user_id: str, tx: ParsedTransaction) -> Optional[str]:
    if not tx.bank_name and not tx.account_no:
        return None

    tx_dt = _transaction_datetime(tx)
    supabase = get_supabase()
    bank_name = tx.bank_name or tx.source_app or "Unknown"
    account_no = tx.account_no or "default"

    existing = (
        supabase.table("accounts")
        .select("id, current_balance, balance_as_of")
        .eq("user_id", user_id)
        .eq("bank_name", bank_name)
        .eq("account_no", account_no)
        .limit(1)
        .execute()
    )

    if existing.data:
        account = existing.data[0]
        acc_id = account["id"]
        if tx.current_balance is not None and _is_newer_balance(
            tx_dt, account.get("balance_as_of")
        ):
            supabase.table("accounts").update(
                {
                    "current_balance": tx.current_balance,
                    "balance_as_of": tx_dt.isoformat(),
                    "updated_at": datetime.now(BKK_TZ).isoformat(),
                }
            ).eq("id", acc_id).execute()
        return acc_id

    inserted = (
        supabase.table("accounts")
        .insert(
            {
                "user_id": user_id,
                "bank_name": bank_name,
                "account_no": account_no,
                "account_label": f"{bank_name} ({account_no})",
                "current_balance": tx.current_balance,
                "balance_as_of": tx_dt.isoformat() if tx.current_balance is not None else None,
            }
        )
        .execute()
    )
    return inserted.data[0]["id"]


def _is_internal_transfer(user_id: str, merchant: str) -> bool:
    """Check if the recipient matches one of the user's own accounts."""
    supabase = get_supabase()
    res = supabase.table("accounts").select("account_no").eq("user_id", user_id).execute()
    for row in res.data or []:
        acc_no = row.get("account_no") or ""
        if len(acc_no) >= 4 and acc_no in merchant:
            return True
    return False


def save_or_merge_transaction(
    user_id: str,
    tx: ParsedTransaction,
    raw_snippet: str = "",
) -> Tuple[dict, str, float]:
    """
    Returns (saved_row, status, confidence)
    status is one of: 'created', 'merged', 'duplicate'
    """
    supabase = get_supabase()
    tx_dt = _transaction_datetime(tx)

    # Refresh the account snapshot even when the transaction was already imported.
    account_id = _upsert_account(user_id, tx)

    # 1. Exact duplicate check by reference_id
    if tx.reference_id:
        dup = (
            supabase.table("transactions")
            .select("*")
            .eq("user_id", user_id)
            .eq("reference_id", tx.reference_id)
            .limit(1)
            .execute()
        )
        if dup.data:
            return dup.data[0], "duplicate", 1.0

    # Resolve category (Layer 1 & 2)
    category, confidence = resolve_category(user_id, tx)
    tx_type = "transfer" if _is_internal_transfer(user_id, tx.merchant) else tx.tx_type

    # 2. Fuzzy merge check: same amount within ±10 minutes
    # Never merge two transactions that have different explicit reference_ids
    # (e.g., two separate K PLUS transfers of the same amount minutes apart).
    window_start = (tx_dt - timedelta(minutes=10)).isoformat()
    window_end = (tx_dt + timedelta(minutes=10)).isoformat()
    candidates = (
        supabase.table("transactions")
        .select("*")
        .eq("user_id", user_id)
        .eq("amount", round(tx.amount, 2))
        .gte("tx_date", window_start)
        .lte("tx_date", window_end)
        .limit(10)
        .execute()
    )

    existing = next(
        (
            row
            for row in (candidates.data or [])
            if not (
                row.get("reference_id")
                and tx.reference_id
                and row["reference_id"] != tx.reference_id
            )
        ),
        None,
    )

    if existing:
        updates = {}
        # Attach bank account if missing on existing receipt
        if not existing.get("account_id") and account_id:
            updates["account_id"] = account_id
        # Enrich note from app receipt (e.g., GrabFood item details)
        if tx.note and not existing.get("note"):
            updates["note"] = tx.note
        # Prefer more descriptive merchant name over generic bank gateway names
        existing_m = (existing.get("merchant") or "").lower()
        if tx.merchant and any(g in existing_m for g in ("2c2p", "omise", "gbprime", "unknown")):
            updates["merchant"] = tx.merchant
            updates["category"] = category

        if updates:
            updated = (
                supabase.table("transactions")
                .update(updates)
                .eq("id", existing["id"])
                .execute()
            )
            return updated.data[0], "merged", confidence
        return existing, "duplicate", 1.0

    # 3. Insert new transaction
    payload = {
        "user_id": user_id,
        "account_id": account_id,
        "tx_type": tx_type,
        "amount": round(tx.amount, 2),
        "merchant": tx.merchant,
        "category": category,
        "source_app": tx.source_app,
        "reference_id": tx.reference_id,
        "note": tx.note,
        "raw_email_snippet": raw_snippet[:500],
        "tx_date": tx_dt.isoformat(),
    }
    inserted = supabase.table("transactions").insert(payload).execute()
    return inserted.data[0], "created", confidence
