from typing import Tuple
from app.db.supabase_client import get_supabase
from app.parsers.models import ParsedTransaction


def resolve_category(user_id: str, tx: ParsedTransaction) -> Tuple[str, float]:
    """
    3-layer categorization (Layers 1 & 2 here; Layer 3 Quick Reply handled in line_service):
    1) Check user's personal merchant_aliases table (exact match)
    2) Fall back to LLM / parser extracted category and confidence
    """
    supabase = get_supabase()
    raw_merchant = (tx.merchant or "").strip()

    if raw_merchant:
        res = (
            supabase.table("merchant_aliases")
            .select("category")
            .eq("user_id", user_id)
            .eq("raw_merchant", raw_merchant)
            .limit(1)
            .execute()
        )
        if res.data:
            return res.data[0]["category"], 1.0

    # Fast-path common Thai bills/keywords if parser confidence is low
    merchant_lower = raw_merchant.lower()
    if any(k in merchant_lower for k in ("dtac", "ais", "true", "ดีแทค", "รายเดือน", "3bb", "nt")):
        return "บิล/รายเดือน", 0.95
    if any(k in merchant_lower for k in ("grabfood", "lineman", "shopeefood", "foodpanda", "กะเพรา")):
        return "อาหาร", 0.92
    if any(k in merchant_lower for k in ("ptt", "bangchak", "shell", "bolt", "grab ")):
        return "เดินทาง", 0.90
    if any(k in merchant_lower for k in ("steam", "apple.com/bill", "netflix", "spotify")):
        return "บันเทิง/เกม", 0.90

    return tx.category or "อื่นๆ", float(tx.confidence)


def save_merchant_alias(user_id: str, raw_merchant: str, category: str) -> None:
    """Remember user's chosen category so the bot never asks again for this merchant."""
    supabase = get_supabase()
    supabase.table("merchant_aliases").upsert(
        {
            "user_id": user_id,
            "raw_merchant": raw_merchant.strip(),
            "category": category,
        },
        on_conflict="user_id,raw_merchant",
    ).execute()
