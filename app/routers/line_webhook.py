import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qs
from fastapi import APIRouter, HTTPException, Request
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.webhook import WebhookParser
from linebot.v3.webhooks import (
    ImageMessageContent,
    MessageEvent,
    PostbackEvent,
    TextMessageContent,
)
from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.parsers.models import ParsedTransaction
from app.parsers.slip_parser import parse_slip_image
from app.routers.google_auth import (
    build_gmail_connect_flex_bubble,
    build_gmail_connect_url,
)
from app.services.budget_service import (
    check_budget_alerts,
    format_budget_status,
    get_budget_status,
    parse_budget_command,
    set_budget,
)
from app.services.categorizer import save_merchant_alias
from app.services.gmail_sync import sync_user_gmail
from app.services.line_service import (
    HELP_COMMANDS_TEXT,
    build_category_quick_reply,
    build_delete_confirm_quick_reply,
    build_menu_flex_bubble,
    build_tx_flex_bubble,
    download_line_image,
    push_text,
    reply_flex,
    reply_text,
)
from app.services.query_service import (
    build_summary_flex_bubble,
    format_transactions_list,
    get_date_range_for_keyword,
    get_recent_transactions,
    get_user_balances,
    get_user_summary,
    search_transactions,
)
from app.services.report_service import (
    build_csv_export_url,
    detect_subscriptions,
    format_subscriptions,
)
from app.services.transaction_service import save_or_merge_transaction

router = APIRouter(prefix="/webhook", tags=["line"])
EMAIL_RE = re.compile(r"^[\w\.-]+@[\w\.-]+\.\w+$")
BKK_TZ = timezone(timedelta(hours=7))

# Lightweight in-memory state for "add note" button (line_user_id -> (tx_id, expires_at))
_PENDING_NOTES: Dict[str, Tuple[str, float]] = {}
_PENDING_NOTE_TTL_SECONDS = 300

INCOME_PREFIX_RE = re.compile(
    r"^(?:รายรับ|รับเงิน|เงินเข้า|ได้เงิน|เงินเดือน|โบนัส|รับ)(?:\s*(.*))?$"
)
SIGN_INCOME_RE = re.compile(r"^\+\s*([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?(?:\s+(.+))?$")
SIGN_EXPENSE_RE = re.compile(r"^-\s*([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?(?:\s+(.+))?$")
AMOUNT_FIRST_EXPENSE_RE = re.compile(r"^([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?\s+([^\d\s].*)$")
EXPENSE_PREFIX_RE = re.compile(r"^(?:จ่าย|รายจ่าย|ซื้อ)\s+(.+)$")
AMOUNT_RE = re.compile(r"([\d,]+(?:\.\d{1,2})?)")

_RESERVED_WORDS = {
    "วันนี้", "วัน", "d", "สัปดาห์นี้", "สัปดาห์", "วีคนี้", "w", "เดือนนี้", "เดือน", "m",
    "ยอดคงเหลือ", "คงเหลือ", "เงินเหลือ", "ยอด", "ล่าสุด", "รายการ", "สรุป", "ยกเลิก",
    "ค่าประจำ", "บิลประจำ", "รายจ่ายประจำ", "ค่าใช้จ่ายประจำ", "sub", "subscription", "subscriptions",
    "งบ", "งบประมาณ", "ดูงบ", "เช็คงบ", "เชื่อม", "เชื่อมเมล", "gmail", "เริ่มใช้งาน",
    "ซิงก์", "ซิงค์", "อัปเดต", "เช็คเมล", "เช็กเมล", "เช็คอีเมล", "เช็กอีเมล", "ซิงก์อีเมล",
    "csv", "export", "โหลด", "ส่งออก", "เมนู", "คำสั่ง", "คำสั่งทั้งหมด", "ช่วย", "ช่วยเหลือ", "help", "?",
}
_RESERVED_PREFIXES = (
    "ค้นหา ", "หา ", "โน้ต ", "งบ ", "ตั้งงบ ", "ล่าสุด ", "รายการ ",
    "ซิงก์ ", "ซิงค์ ", "ซิงก์อีเมล ", "ซิงค์อีเมล ", "อัปเดต ", "export ", "ส่งออก ",
)


def parse_manual_transaction(text: str) -> Optional[ParsedTransaction]:
    """
    Parse quick manual cash/income entry messages from LINE chat.
    Examples:
      - 'กาแฟ 65', '-65 กาแฟ', '65 กาแฟ', 'จ่าย ค่าไฟ 1200' -> expense
      - '+500', '+500 ขายของ', '+15000 เงินเดือน', 'รับเงิน 500' -> income
      - 'รายรับเดือนนี้ 15000', '+3000 อาทิตย์นี้' -> income
    """
    cleaned = text.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()

    # Fast shorthand: '+500' or '+500 ค่าขนม'
    plus_m = SIGN_INCOME_RE.match(cleaned)
    if plus_m:
        amount = float(plus_m.group(1).replace(",", ""))
        if amount <= 0:
            return None
        label = (plus_m.group(2) or "").strip()
        if label in ("เดือนนี้", "อาทิตย์นี้", "สัปดาห์นี้", "วีคนี้", "วันนี้"):
            merchant = f"รายรับ{label}"
        else:
            merchant = label or "รายรับ (กรอกเอง)"
        return ParsedTransaction(
            is_payment=True,
            tx_date=datetime.now(BKK_TZ),
            source_app="Manual",
            bank_name=None,
            account_no=None,
            merchant=merchant,
            amount=amount,
            currency="THB",
            tx_type="income",
            category="รายรับ",
            reference_id=f"manual-{uuid.uuid4().hex[:12]}",
            confidence=0.95,
        )

    # Fast shorthand: '-65 กาแฟ'
    minus_m = SIGN_EXPENSE_RE.match(cleaned)
    if minus_m:
        amount = float(minus_m.group(1).replace(",", ""))
        if amount <= 0:
            return None
        merchant = (minus_m.group(2) or "").strip() or "รายจ่าย (กรอกเอง)"
        return ParsedTransaction(
            is_payment=True,
            tx_date=datetime.now(BKK_TZ),
            source_app="Manual",
            bank_name=None,
            account_no=None,
            merchant=merchant,
            amount=amount,
            currency="THB",
            tx_type="expense",
            category="อื่นๆ",
            reference_id=f"manual-{uuid.uuid4().hex[:12]}",
            confidence=0.6,
        )

    income_m = INCOME_PREFIX_RE.match(cleaned)
    if income_m:
        rest = (income_m.group(1) or "").strip()
        if not rest:
            return None
        prefix_word = cleaned[: len(cleaned) - len(rest)].strip()
        amount_m = AMOUNT_RE.search(rest)
        if not amount_m:
            return None
        amount = float(amount_m.group(1).replace(",", ""))
        if amount <= 0:
            return None
        label = AMOUNT_RE.sub("", rest, count=1).strip(" -:")
        if label:
            if label in ("เดือนนี้", "อาทิตย์นี้", "สัปดาห์นี้", "วีคนี้", "วันนี้"):
                merchant = f"รายรับ{label}"
            elif prefix_word in ("รับ", "รับเงิน", "เงินเข้า", "ได้เงิน", "รายรับ"):
                merchant = label
            else:
                merchant = f"{prefix_word} {label}"
        else:
            merchant = prefix_word if prefix_word not in ("รับ", "รับเงิน", "ได้เงิน") else "รายรับ (กรอกเอง)"
        return ParsedTransaction(
            is_payment=True,
            tx_date=datetime.now(BKK_TZ),
            source_app="Manual",
            bank_name=None,
            account_no=None,
            merchant=merchant,
            amount=amount,
            currency="THB",
            tx_type="income",
            category="รายรับ",
            reference_id=f"manual-{uuid.uuid4().hex[:12]}",
            confidence=0.95,
        )

    # Ignore pure commands and command prefixes (e.g. 'ซิงก์ 7', 'ล่าสุด 20', 'งบ 15000')
    if lower in _RESERVED_WORDS or any(lower.startswith(p) for p in _RESERVED_PREFIXES):
        return None

    # Amount-first expense: '65 กาแฟ'
    amt_first_m = AMOUNT_FIRST_EXPENSE_RE.match(cleaned)
    if amt_first_m:
        amount = float(amt_first_m.group(1).replace(",", ""))
        merchant = amt_first_m.group(2).strip()
        if amount > 0 and merchant:
            return ParsedTransaction(
                is_payment=True,
                tx_date=datetime.now(BKK_TZ),
                source_app="Manual",
                bank_name=None,
                account_no=None,
                merchant=merchant,
                amount=amount,
                currency="THB",
                tx_type="expense",
                category="อื่นๆ",
                reference_id=f"manual-{uuid.uuid4().hex[:12]}",
                confidence=0.6,
            )

    candidate = cleaned
    exp_m = EXPENSE_PREFIX_RE.match(cleaned)
    if exp_m:
        candidate = exp_m.group(1).strip()

    # Standard expense: "<merchant> <amount>" (amount at the end)
    end_m = re.match(r"^(.+?)\s+([\d,]+(?:\.\d{1,2})?)(?:\s*(?:บาท|฿))?$", candidate)
    if not end_m:
        return None

    merchant = end_m.group(1).strip()
    amount = float(end_m.group(2).replace(",", ""))
    if not merchant or amount <= 0:
        return None

    return ParsedTransaction(
        is_payment=True,
        tx_date=datetime.now(BKK_TZ),
        source_app="Manual",
        bank_name=None,
        account_no=None,
        merchant=merchant,
        amount=amount,
        currency="THB",
        tx_type="expense",
        category="อื่นๆ",
        reference_id=f"manual-{uuid.uuid4().hex[:12]}",
        confidence=0.6,
    )


def _get_user_id(supabase, line_user_id: str) -> Optional[str]:
    user_res = (
        supabase.table("users")
        .select("id")
        .eq("line_user_id", line_user_id)
        .limit(1)
        .execute()
    )
    if not user_res.data:
        return None
    return user_res.data[0]["id"]


def _handle_postback(event: PostbackEvent, supabase, line_user_id: str) -> None:
    params = parse_qs(event.postback.data)
    action = params.get("action", [""])[0]
    tx_id = params.get("tx_id", [""])[0]

    if action == "cancel":
        _PENDING_NOTES.pop(line_user_id, None)
        reply_text(event.reply_token, "ยกเลิกเรียบร้อยครับ")
        return

    user_id = _get_user_id(supabase, line_user_id)
    if not user_id or not tx_id:
        return

    if action == "ask_cat":
        reply_text(
            event.reply_token,
            "เลือกหมวดหมู่ที่ต้องการได้เลยครับ:",
            quick_reply=build_category_quick_reply(tx_id),
        )
        return

    if action == "set_cat":
        new_cat = params.get("cat", ["อื่นๆ"])[0]
        tx_res = (
            supabase.table("transactions")
            .update({"category": new_cat})
            .eq("id", tx_id)
            .eq("user_id", user_id)
            .execute()
        )
        if tx_res.data:
            merchant = tx_res.data[0]["merchant"]
            save_merchant_alias(user_id, merchant, new_cat)
            reply_text(
                event.reply_token,
                f"อัปเดตหมวดหมู่เป็น '{new_cat}' และจำร้าน '{merchant}' ไว้เรียบร้อยครับ ✅",
            )
        return

    if action == "ask_note":
        _PENDING_NOTES[line_user_id] = (tx_id, time.time() + _PENDING_NOTE_TTL_SECONDS)
        reply_text(
            event.reply_token,
            "พิมพ์โน้ตสั้นๆ ที่ต้องการเพิ่มสำหรับรายการนี้ได้เลยครับ (หรือพิมพ์ 'ยกเลิก'):",
        )
        return

    if action == "confirm_del":
        reply_text(
            event.reply_token,
            "ต้องการลบรายการนี้ใช่ไหมครับ? ลบแล้วกู้คืนไม่ได้นะครับ",
            quick_reply=build_delete_confirm_quick_reply(tx_id),
        )
        return

    if action == "del_tx":
        del_res = (
            supabase.table("transactions")
            .delete()
            .eq("id", tx_id)
            .eq("user_id", user_id)
            .execute()
        )
        if del_res.data:
            reply_text(event.reply_token, "ลบรายการเรียบร้อยแล้วครับ 🗑️")
        else:
            reply_text(event.reply_token, "ไม่พบรายการนี้ หรืออาจถูกลบไปแล้วครับ")


@router.post("/line")
async def line_webhook(request: Request):
    settings = get_settings()
    body = (await request.body()).decode("utf-8")
    signature = request.headers.get("X-Line-Signature", "")

    parser = WebhookParser(settings.line_channel_secret)
    try:
        events = parser.parse(body, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid LINE signature")

    supabase = get_supabase()

    for event in events:
        line_user_id = event.source.user_id

        # Handle Flex button & Quick Reply postbacks
        if isinstance(event, PostbackEvent):
            _handle_postback(event, supabase, line_user_id)
            continue

        # Handle slip/receipt images sent into LINE chat (OCR/AI + dedup)
        if isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
            user_id = _get_user_id(supabase, line_user_id)
            if not user_id:
                reply_text(
                    event.reply_token,
                    "กรุณาพิมพ์อีเมลของคุณเพื่อลงทะเบียนก่อนส่งรูปสลิปครับ",
                )
                continue
            try:
                img_bytes = download_line_image(event.message.id)
                parsed_slip = await parse_slip_image(img_bytes, mime_type="image/jpeg")
            except Exception:
                reply_text(event.reply_token, "ขออภัยครับ อ่านรูปสลิปไม่สำเร็จ กรุณาลองส่งใหม่หรือจดเองได้เลยครับ")
                continue

            if not parsed_slip:
                reply_text(event.reply_token, "ไม่พบข้อมูลการโอนเงิน/ใบเสร็จในรูปภาพนี้ครับ")
                continue

            saved_tx, status, confidence = save_or_merge_transaction(
                user_id=user_id,
                tx=parsed_slip,
                raw_snippet="LINE slip image",
            )
            title = (
                "พบรายการซ้ำกับอีเมลแล้ว"
                if status in ("duplicate", "merged")
                else "บันทึกจากรูปสลิปแล้ว"
            )
            bubble = build_tx_flex_bubble(saved_tx, confidence=confidence, title=title)
            quick_reply = (
                build_category_quick_reply(saved_tx["id"])
                if status == "created" and confidence < 0.75 and saved_tx.get("id")
                else None
            )
            reply_flex(
                event.reply_token,
                f"{saved_tx.get('merchant', '')} {float(saved_tx.get('amount', 0)):,.2f} บาท",
                bubble,
                quick_reply=quick_reply,
            )
            if status == "created" and saved_tx.get("tx_type") == "expense":
                for alert_msg in check_budget_alerts(user_id, saved_tx.get("category") or "อื่นๆ"):
                    push_text(line_user_id, alert_msg)
            continue

        if not isinstance(event, MessageEvent) or not isinstance(event.message, TextMessageContent):
            continue

        text = event.message.text.strip()

        # 0. Menu & Help commands (available anytime, works on PC & mobile)
        lower_text = text.lower()
        if lower_text in ("คำสั่ง", "คำสั่งทั้งหมด", "ช่วยเหลือ", "ช่วย", "help", "?"):
            reply_text(event.reply_token, HELP_COMMANDS_TEXT)
            continue

        if lower_text == "เมนู":
            reply_flex(event.reply_token, "เมนู JodHai", build_menu_flex_bubble())
            continue

        # 1. Explicit Gmail connect command (works for new & existing users)
        if lower_text in ("เชื่อม", "เชื่อมเมล", "gmail") or any(
            k in lower_text for k in ("เชื่อมต่อ gmail", "เชื่อม gmail", "connect gmail", "เริ่มใช้งาน")
        ):
            connect_url = build_gmail_connect_url(line_user_id)
            if connect_url:
                reply_flex(
                    event.reply_token,
                    "กดปุ่มเพื่อเชื่อมต่อ Gmail",
                    build_gmail_connect_flex_bubble(connect_url),
                )
            else:
                reply_text(
                    event.reply_token,
                    "ระบบยังไม่เปิดใช้ Google OAuth (ต้องตั้งค่า GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET และ PUBLIC_BASE_URL ใน .env ก่อนครับ)",
                )
            continue

        # 1.1 Fallback onboarding: user sends their email address directly
        if EMAIL_RE.match(text):
            connect_url = build_gmail_connect_url(line_user_id)
            if connect_url:
                reply_flex(
                    event.reply_token,
                    "กดปุ่มเพื่อเชื่อมต่อ Gmail",
                    build_gmail_connect_flex_bubble(connect_url),
                )
                continue

            email_norm = text.lower()
            is_verified = settings.auto_verify_email
            supabase.table("users").upsert(
                {
                    "line_user_id": line_user_id,
                    "registered_email": email_norm,
                    "is_verified": is_verified,
                },
                on_conflict="line_user_id",
            ).execute()

            msg = (
                f"ผูกอีเมล {email_norm} เรียบร้อยแล้วครับ ✅\n\n"
                f"สามารถเริ่มใช้งานได้ทันที:\n"
                f"• พิมพ์จดเอง เช่น 'กาแฟ 65' หรือ 'รับเงิน 500'\n"
                f"• ส่งรูปสลิปโอนเงินเข้าแชทนี้\n"
                f"• ดูสรุป: 'วันนี้', 'สัปดาห์นี้', 'เดือนนี้', 'ยอดคงเหลือ', 'ล่าสุด'"
            )
            reply_text(event.reply_token, msg)
            continue

        # 2. Look up user
        user_id = _get_user_id(supabase, line_user_id)
        if not user_id:
            connect_url = build_gmail_connect_url(line_user_id)
            if connect_url:
                reply_flex(
                    event.reply_token,
                    "สวัสดีครับ กดเชื่อมต่อ Gmail เพื่อเริ่มใช้งาน",
                    build_gmail_connect_flex_bubble(connect_url),
                )
            else:
                reply_text(
                    event.reply_token,
                    "สวัสดีครับ 👋 พิมพ์อีเมลที่คุณใช้ผูกกับธนาคาร (เช่น name@gmail.com) เพื่อเริ่มใช้งานได้เลยครับ",
                )
            continue

        # 3. Pending note input flow
        pending = _PENDING_NOTES.get(line_user_id)
        if pending:
            pending_tx_id, expires_at = pending
            if time.time() > expires_at:
                _PENDING_NOTES.pop(line_user_id, None)
            else:
                _PENDING_NOTES.pop(line_user_id, None)
                if text == "ยกเลิก":
                    reply_text(event.reply_token, "ยกเลิกการเพิ่มโน้ตแล้วครับ")
                    continue
                tx_res = (
                    supabase.table("transactions")
                    .update({"note": text[:200]})
                    .eq("id", pending_tx_id)
                    .eq("user_id", user_id)
                    .execute()
                )
                if tx_res.data:
                    reply_text(event.reply_token, f"บันทึกโน้ต '{text[:200]}' เรียบร้อยแล้วครับ 📝")
                else:
                    reply_text(event.reply_token, "ไม่พบรายการที่ต้องการเพิ่มโน้ตครับ")
                continue

        # 3.5 Budget commands (check before manual entry so 'งบ อาหาร 6000' doesn't log an expense)
        budget_cmd = parse_budget_command(text)
        if budget_cmd is not None:
            cat, limit_amt = budget_cmd
            try:
                set_budget(user_id, cat, limit_amt)
                reply_text(
                    event.reply_token,
                    f"ตั้งงบหมวด '{cat}' เป็น {limit_amt:,.2f} บาท/เดือน เรียบร้อยแล้วครับ ✅\n"
                    f"ระบบจะเตือนเมื่อใช้ถึง 80% และ 100%",
                )
            except Exception:
                reply_text(
                    event.reply_token,
                    "ยังตั้งงบไม่ได้ครับ กรุณารัน migration migrations/20261220_add_budgets.sql ใน Supabase ก่อนนะครับ",
                )
            continue

        if text in ("งบประมาณ", "ดูงบ", "งบ", "เช็คงบ"):
            try:
                statuses = get_budget_status(user_id)
                reply_text(event.reply_token, format_budget_status(statuses))
            except Exception:
                reply_text(
                    event.reply_token,
                    "ยังดูงบไม่ได้ครับ กรุณารัน migration migrations/20261220_add_budgets.sql ใน Supabase ก่อนนะครับ",
                )
            continue

        # 4. Manual cash/income entry (checked before summary keywords so 'รับเงินเดือนนี้ 15000' works)
        manual_tx = parse_manual_transaction(text)
        if manual_tx is not None:
            saved_tx, _status, confidence = save_or_merge_transaction(
                user_id=user_id,
                tx=manual_tx,
                raw_snippet=text[:500],
            )
            bubble = build_tx_flex_bubble(
                saved_tx,
                confidence=confidence,
                title="บันทึกรายรับเองแล้ว" if manual_tx.tx_type == "income" else "บันทึกรายจ่ายเองแล้ว",
            )
            quick_reply = (
                build_category_quick_reply(saved_tx["id"])
                if confidence < 0.75 and saved_tx.get("id")
                else None
            )
            alt_sign = "+" if manual_tx.tx_type == "income" else "-"
            reply_flex(
                event.reply_token,
                f"{saved_tx.get('merchant', '')} {alt_sign}{float(saved_tx.get('amount', 0)):,.2f} บาท",
                bubble,
                quick_reply=quick_reply,
            )
            if manual_tx.tx_type == "expense":
                for alert_msg in check_budget_alerts(user_id, saved_tx.get("category") or "อื่นๆ"):
                    push_text(line_user_id, alert_msg)
            continue

        # 5. Summary & query commands
        if lower_text in ("เงินเหลือ", "ยอด", "ยอดคงเหลือ", "คงเหลือ") or "ยอดคงเหลือ" in text or "คงเหลือ" in text:
            reply_text(event.reply_token, get_user_balances(user_id))
        elif text.startswith("ล่าสุด") or text.startswith("รายการ"):
            count_m = re.search(r"(\d+)", text)
            limit = min(max(int(count_m.group(1)), 1), 50) if count_m else 10
            rows = get_recent_transactions(user_id, limit=limit)
            reply_text(event.reply_token, format_transactions_list(f"🧾 {limit} รายการล่าสุด", rows))
        elif text.startswith("ค้นหา ") or text.startswith("หา "):
            keyword = text.split(" ", 1)[1].strip()
            rows = search_transactions(user_id, keyword, limit=10)
            reply_text(event.reply_token, format_transactions_list(f"🔎 ผลการค้นหา '{keyword}'", rows))
        elif any(
            k in lower_text
            for k in ("ค่าประจำ", "บิลประจำ", "รายจ่ายประจำ", "ค่าใช้จ่ายประจำ", "subscription", "subscriptions")
        ) or lower_text == "sub":
            subs = detect_subscriptions(user_id)
            reply_text(event.reply_token, format_subscriptions(subs))
        elif lower_text.startswith(("export", "csv", "โหลด", "ส่งออก")):
            url = build_csv_export_url(user_id)
            if url:
                reply_text(
                    event.reply_token,
                    f"📥 ลิงก์ดาวน์โหลด CSV เดือนนี้ (เปิดใน Excel / Google Sheets ได้เลย):\n{url}",
                )
            else:
                reply_text(
                    event.reply_token,
                    "ยังไม่ได้ตั้งค่า PUBLIC_BASE_URL ใน .env ครับ\n"
                    "ตั้งค่าเป็น URL ของเซิร์ฟเวอร์ แล้วพิมพ์ 'csv' ใหม่อีกครั้งครับ",
                )
        elif any(
            k in lower_text
            for k in ("ซิงก์", "ซิงค์", "อัปเดต", "เช็คเมล", "เช็กเมล", "เช็คอีเมล", "เช็กอีเมล", "ซิงก์อีเมล", "sync gmail")
        ):
            u_res = (
                supabase.table("users")
                .select("id, line_user_id, registered_email, gmail_refresh_token, gmail_last_checked_at")
                .eq("id", user_id)
                .limit(1)
                .execute()
            )
            u_row = u_res.data[0] if u_res.data else {}
            if not u_row.get("gmail_refresh_token"):
                connect_url = build_gmail_connect_url(line_user_id)
                if connect_url:
                    reply_flex(
                        event.reply_token,
                        "กรุณาเชื่อมต่อ Gmail ก่อนครับ",
                        build_gmail_connect_flex_bubble(connect_url),
                    )
                else:
                    reply_text(event.reply_token, "ยังไม่ได้เชื่อมต่อ Gmail ครับ")
            else:
                try:
                    days_m = re.search(r"(\d+)", text)
                    if days_m:
                        days = min(max(int(days_m.group(1)), 1), 90)
                        u_row = {
                            **u_row,
                            "gmail_last_checked_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),
                        }
                    result = await sync_user_gmail(u_row, max_messages=30)
                    reply_text(
                        event.reply_token,
                        f"ซิงก์อีเมลเสร็จแล้วครับ ✅\nพบรายการใหม่ {result.get('created', 0)} รายการ",
                    )
                except Exception:
                    reply_text(event.reply_token, "ขออภัยครับ ซิงก์อีเมลไม่สำเร็จ กรุณาลองใหม่อีกครั้งหรือกด 'เชื่อม' ใหม่ครับ")
        elif lower_text in ("d", "w", "m", "วัน", "วีคนี้", "เดือน") or any(
            k in text for k in ("วันนี้", "สัปดาห์", "วีค", "เดือน", "สรุป")
        ):
            title, start_dt, end_dt = get_date_range_for_keyword(text)
            summary = get_user_summary(user_id, start_dt, end_dt)
            bubble = build_summary_flex_bubble(title, summary)
            reply_flex(event.reply_token, title, bubble)
        else:
            reply_text(
                event.reply_token,
                "ไม่เข้าใจคำสั่งครับ ลองพิมพ์:\n"
                "• เมนู — การ์ดปุ่มกด\n"
                "• คำสั่ง — แสดงคำสั่งทั้งหมด\n"
                "• กาแฟ 65 / +500 ขายของ — จดรายการเอง\n"
                "• หรือส่งรูปสลิปโอนเงินมาได้เลยครับ",
            )

    return {"ok": True}
