from datetime import datetime, timedelta, timezone
from typing import List, Optional

from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    FlexContainer,
    FlexMessage,
    MessagingApi,
    MessagingApiBlob,
    PostbackAction,
    PushMessageRequest,
    QuickReply,
    QuickReplyItem,
    ReplyMessageRequest,
    TextMessage,
)
from app.config import get_settings


DEFAULT_CATEGORIES = [
    "อาหาร",
    "เดินทาง",
    "ช้อปปิ้ง",
    "บิล/สาธารณูปโภค",
    "บันเทิง",
    "สุขภาพ",
    "โอนเงิน",
    "อื่นๆ",
]

BKK_TZ = timezone(timedelta(hours=7))

HELP_COMMANDS_TEXT = (
    "📖 คำสั่งทั้งหมดของ JodHai\n"
    "\n"
    "1) ดูสรุป & ยอดเงิน\n"
    "• วันนี้ / วัน / d — สรุปวันนี้\n"
    "• วีคนี้ / สัปดาห์นี้ / w — สรุปสัปดาห์นี้\n"
    "• เดือนนี้ / เดือน / m — สรุปเดือนนี้\n"
    "• เงินเหลือ / ยอด — ยอดคงเหลือทุกบัญชี\n"
    "• เมนู — การ์ดรวมปุ่มกด (ใช้ได้ทั้งคอมและมือถือ)\n"
    "\n"
    "2) ดูรายการ & ค้นหา\n"
    "• ล่าสุด / รายการ — 10 รายการล่าสุด (เช่น ล่าสุด 20)\n"
    "• หา <คำ> / ค้นหา <คำ> — เช่น หา กาแฟ\n"
    "• ค่าประจำ / บิลประจำ / sub — รายจ่ายซ้ำทุกเดือน\n"
    "\n"
    "3) จดรายรับ / รายจ่ายเอง\n"
    "• รายจ่าย: กาแฟ 65, -65 กาแฟ, 65 กาแฟ\n"
    "• รายรับ: +500, +500 ขายของ, รับเงิน 500\n"
    "• รายรับช่วงเวลา: +3000 อาทิตย์นี้, +15000 เดือนนี้\n"
    "• ส่งรูปสลิป / ใบเสร็จ — AI อ่านและกันซ้ำอัตโนมัติ\n"
    "\n"
    "4) งบประมาณ (เตือน 80% / 100%)\n"
    "• งบ <หมวด> <จำนวน> — เช่น งบ อาหาร 6000\n"
    "• งบ <จำนวน> — ตั้งงบรวมทั้งเดือน เช่น งบ 15000\n"
    "• งบ — ดูสถานะงบเดือนนี้ทั้งหมด\n"
    "\n"
    "5) Gmail & Export\n"
    "• เชื่อม / เชื่อมเมล / gmail — เชื่อมต่อ Gmail\n"
    "• ซิงก์ / อัปเดต / เช็คเมล — ดึงอีเมลใหม่ทันที\n"
    "• ซิงก์ 7 / ซิงก์ 30 — ดึงย้อนหลัง 7 หรือ 30 วัน\n"
    "• csv / export / โหลด — ดาวน์โหลดไฟล์ CSV เดือนนี้\n"
    "• คำสั่ง / help / ? — แสดงหน้านี้"
)


def _menu_btn(label: str, text: str, color: str) -> dict:
    return {
        "type": "button",
        "style": "primary",
        "color": color,
        "height": "sm",
        "flex": 1,
        "action": {"type": "message", "label": label, "text": text},
    }


def build_menu_flex_bubble() -> dict:
    return {
        "type": "bubble",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1DB446",
            "contents": [
                {"type": "text", "text": "เมนู JodHai", "color": "#FFFFFF", "weight": "bold", "size": "lg"},
                {"type": "text", "text": "แตะปุ่มเพื่อดูข้อมูลได้ทันที (ใช้ได้ทั้งคอมและมือถือ)", "color": "#FFFFFFCC", "size": "xs"},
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
                    "spacing": "sm",
                    "contents": [
                        _menu_btn("วันนี้", "วันนี้", "#1DB446"),
                        _menu_btn("วีคนี้", "วีคนี้", "#00A352"),
                        _menu_btn("เดือนนี้", "เดือนนี้", "#008B5E"),
                    ],
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        _menu_btn("เงินเหลือ", "เงินเหลือ", "#1976D2"),
                        _menu_btn("ล่าสุด", "ล่าสุด", "#546E7A"),
                        _menu_btn("งบ", "งบ", "#F57C00"),
                    ],
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        _menu_btn("ค่าประจำ", "ค่าประจำ", "#6A1B9A"),
                        _menu_btn("ซิงก์", "ซิงก์", "#00838F"),
                        _menu_btn("CSV", "csv", "#455A64"),
                    ],
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {"type": "message", "label": "แสดงคำสั่งทั้งหมด", "text": "คำสั่ง"},
                }
            ],
        },
    }


def _get_api_client() -> ApiClient:
    token = get_settings().line_channel_access_token.strip()
    if not token:
        raise RuntimeError("LINE_CHANNEL_ACCESS_TOKEN is not configured")
    configuration = Configuration(access_token=token)
    return ApiClient(configuration)


def _format_thai_datetime(raw_date: str | None) -> str:
    if not raw_date:
        return "-"
    try:
        dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        dt_bkk = dt.astimezone(BKK_TZ)
        return dt_bkk.strftime("%d/%m/%Y %H:%M น.")
    except ValueError:
        return raw_date


def build_category_quick_reply(tx_id: str) -> QuickReply:
    items: List[QuickReplyItem] = []
    for cat in DEFAULT_CATEGORIES:
        items.append(
            QuickReplyItem(
                action=PostbackAction(
                    label=cat,
                    data=f"action=set_cat&tx_id={tx_id}&cat={cat}",
                    display_text=f"เปลี่ยนหมวดเป็น: {cat}",
                )
            )
        )
    return QuickReply(items=items)


def build_delete_confirm_quick_reply(tx_id: str) -> QuickReply:
    return QuickReply(
        items=[
            QuickReplyItem(
                action=PostbackAction(
                    label="ยืนยันลบ",
                    data=f"action=del_tx&tx_id={tx_id}",
                    display_text="ยืนยันลบรายการ",
                )
            ),
            QuickReplyItem(
                action=PostbackAction(
                    label="ยกเลิก",
                    data="action=cancel",
                    display_text="ยกเลิก",
                )
            ),
        ]
    )


def build_tx_flex_bubble(
    tx: dict,
    confidence: float = 1.0,
    title: Optional[str] = None,
) -> dict:
    amount = float(tx.get("amount", 0))
    tx_type = tx.get("tx_type", "expense")
    if tx_type == "income":
        color = "#1DB446"
        sign = "+"
        default_title = "บันทึกรายรับแล้ว"
        amount_label = "รายรับ"
    elif tx_type == "transfer":
        color = "#1976D2"
        sign = ""
        default_title = "บันทึกโอนเงินแล้ว"
        amount_label = "โอนระหว่างบัญชี"
    else:
        color = "#E53935"
        sign = "-"
        default_title = "บันทึกรายจ่ายแล้ว"
        amount_label = "รายจ่าย"

    header_title = title or default_title
    merchant = tx.get("merchant") or "Unknown"
    category = tx.get("category") or "อื่นๆ"
    source_app = tx.get("source_app") or "-"
    note = (tx.get("note") or "").strip()
    tx_date_str = _format_thai_datetime(tx.get("tx_date"))
    tx_id = tx.get("id", "")
    current_balance = tx.get("current_balance")

    detail_rows = [
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "รายการ", "size": "sm", "color": "#666666", "flex": 2},
                {"type": "text", "text": str(merchant), "size": "sm", "color": "#111111", "align": "end", "flex": 4, "wrap": True},
            ],
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "หมวดหมู่", "size": "sm", "color": "#666666", "flex": 2},
                {"type": "text", "text": str(category), "size": "sm", "color": "#111111", "align": "end", "flex": 4},
            ],
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "ช่องทาง", "size": "sm", "color": "#666666", "flex": 2},
                {"type": "text", "text": str(source_app), "size": "sm", "color": "#111111", "align": "end", "flex": 4},
            ],
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "เวลา", "size": "sm", "color": "#666666", "flex": 2},
                {"type": "text", "text": tx_date_str, "size": "sm", "color": "#111111", "align": "end", "flex": 4},
            ],
        },
    ]

    if note:
        detail_rows.append(
            {
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": "โน้ต", "size": "sm", "color": "#666666", "flex": 2},
                    {"type": "text", "text": note, "size": "sm", "color": "#111111", "align": "end", "flex": 4, "wrap": True},
                ],
            }
        )

    if current_balance is not None:
        detail_rows.append({"type": "separator", "margin": "md"})
        detail_rows.append(
            {
                "type": "box",
                "layout": "horizontal",
                "margin": "sm",
                "contents": [
                    {"type": "text", "text": "ยอดคงเหลือล่าสุด", "size": "sm", "color": "#666666", "flex": 3},
                    {"type": "text", "text": f"{float(current_balance):,.2f} ฿", "size": "sm", "color": "#111111", "weight": "bold", "align": "end", "flex": 3},
                ],
            }
        )

    if confidence < 0.75:
        detail_rows.append(
            {
                "type": "text",
                "text": "หมวดหมู่ถูกต้องไหม? แตะ 'แก้หมวด' เพื่อปรับได้ครับ",
                "size": "xs",
                "color": "#F57C00",
                "margin": "md",
                "wrap": True,
            }
        )

    bubble: dict = {
        "type": "bubble",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": color,
            "contents": [
                {"type": "text", "text": header_title, "color": "#FFFFFF", "weight": "bold", "size": "md"},
                {"type": "text", "text": f"{sign}{amount:,.2f} ฿", "color": "#FFFFFF", "weight": "bold", "size": "xxl", "margin": "xs"},
                {"type": "text", "text": amount_label, "color": "#FFFFFFCC", "size": "xs"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": detail_rows,
        },
    }

    if tx_id:
        bubble["footer"] = {
            "type": "box",
            "layout": "horizontal",
            "spacing": "sm",
            "contents": [
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "postback",
                        "label": "แก้หมวด",
                        "data": f"action=ask_cat&tx_id={tx_id}",
                        "displayText": "แก้หมวดหมู่",
                    },
                },
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "postback",
                        "label": "โน้ต",
                        "data": f"action=ask_note&tx_id={tx_id}",
                        "displayText": "เพิ่มโน้ต",
                    },
                },
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "color": "#E53935",
                    "action": {
                        "type": "postback",
                        "label": "ลบ",
                        "data": f"action=confirm_del&tx_id={tx_id}",
                        "displayText": "ลบรายการ",
                    },
                },
            ],
        }

    return bubble


def reply_text(
    reply_token: str,
    text: str,
    quick_reply: Optional[QuickReply] = None,
) -> None:
    with _get_api_client() as client:
        api = MessagingApi(client)
        api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[TextMessage(text=text, quick_reply=quick_reply)],
            )
        )


def reply_flex(
    reply_token: str,
    alt_text: str,
    contents: dict,
    quick_reply: Optional[QuickReply] = None,
) -> None:
    with _get_api_client() as client:
        api = MessagingApi(client)
        api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[
                    FlexMessage(
                        alt_text=alt_text,
                        contents=FlexContainer.from_dict(contents),
                        quick_reply=quick_reply,
                    )
                ],
            )
        )


def push_text(line_user_id: str, text: str) -> None:
    with _get_api_client() as client:
        api = MessagingApi(client)
        api.push_message(
            PushMessageRequest(
                to=line_user_id,
                messages=[TextMessage(text=text)],
            )
        )


def push_flex(line_user_id: str, alt_text: str, contents: dict) -> None:
    with _get_api_client() as client:
        api = MessagingApi(client)
        api.push_message(
            PushMessageRequest(
                to=line_user_id,
                messages=[
                    FlexMessage(
                        alt_text=alt_text,
                        contents=FlexContainer.from_dict(contents),
                    )
                ],
            )
        )


def download_line_image(message_id: str) -> bytes:
    with _get_api_client() as client:
        blob_api = MessagingApiBlob(client)
        return bytes(blob_api.get_message_content(message_id))


def push_tx_notification(line_user_id: str, tx: dict, confidence: float) -> None:
    amount = float(tx.get("amount", 0))
    tx_type = tx.get("tx_type", "expense")
    sign = "+" if tx_type == "income" else ("-" if tx_type == "expense" else "")
    merchant = tx.get("merchant", "Unknown")
    alt_text = f"{merchant} {sign}{amount:,.2f} บาท"
    bubble = build_tx_flex_bubble(tx, confidence=confidence)
    quick_reply = build_category_quick_reply(tx["id"]) if confidence < 0.75 and tx.get("id") else None

    with _get_api_client() as client:
        api = MessagingApi(client)
        api.push_message(
            PushMessageRequest(
                to=line_user_id,
                messages=[
                    FlexMessage(
                        alt_text=alt_text,
                        contents=FlexContainer.from_dict(bubble),
                        quick_reply=quick_reply,
                    )
                ],
            )
        )
