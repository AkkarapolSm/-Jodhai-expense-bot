import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from app.config import get_settings
from app.db.supabase_client import get_supabase
from app.services.gmail_sync import sync_all_connected_users, sync_user_gmail
from app.services.line_service import push_text

router = APIRouter(tags=["google-oauth"])

STATE_TTL_SECONDS = 900  # 15 minutes
GMAIL_SCOPES = " ".join(
    [
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/gmail.readonly",
    ]
)


def _state_secret() -> bytes:
    settings = get_settings()
    raw = (
        settings.gmail_token_secret
        or settings.webhook_shared_secret
        or settings.line_channel_secret
        or "dev-state-secret"
    )
    return raw.encode("utf-8")


def _redirect_uri() -> str:
    settings = get_settings()
    if settings.google_redirect_uri.strip():
        return settings.google_redirect_uri.strip()
    base = settings.public_base_url.strip().rstrip("/")
    return f"{base}/auth/google/callback" if base else ""


def sign_oauth_state(line_user_id: str, ttl_seconds: int = STATE_TTL_SECONDS) -> str:
    payload = {"uid": line_user_id, "exp": int(time.time()) + ttl_seconds}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(_state_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def verify_oauth_state(state: str) -> Optional[str]:
    if not state or "." not in state:
        return None
    body, sig = state.rsplit(".", 1)
    expected = hmac.new(_state_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(expected, sig):
        return None
    padded = body + "=" * ((4 - len(body) % 4) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    uid = (payload.get("uid") or "").strip()
    return uid or None


def is_google_oauth_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.google_client_id.strip()
        and settings.google_client_secret.strip()
        and _redirect_uri()
    )


def build_gmail_connect_url(line_user_id: str) -> Optional[str]:
    settings = get_settings()
    base = settings.public_base_url.strip().rstrip("/")
    if not is_google_oauth_configured() or not base:
        return None
    state = sign_oauth_state(line_user_id)
    return f"{base}/auth/google/start?{urlencode({'state': state})}"


def build_gmail_connect_flex_bubble(connect_url: str) -> dict:
    return {
        "type": "bubble",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1DB446",
            "contents": [
                {"type": "text", "text": "เชื่อมต่อ Gmail อัตโนมัติ", "color": "#FFFFFF", "weight": "bold", "size": "lg"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {
                    "type": "text",
                    "text": "กดปุ่มด้านล่างเพื่อล็อกอิน Google และอนุญาตให้บอทอ่านอีเมลแจ้งเตือนจากธนาคาร (Read-only) เพื่อบันทึกรายจ่ายของคุณให้อัตโนมัติครับ",
                    "size": "sm",
                    "color": "#333333",
                    "wrap": True,
                },
                {
                    "type": "text",
                    "text": "• ไม่ต้องพิมพ์อีเมลเอง\n• ข้อมูลแยกเฉพาะบัญชีของคุณ\n• ยกเลิกสิทธิ์ในบัญชี Google ได้ทุกเมื่อ",
                    "size": "xs",
                    "color": "#666666",
                    "wrap": True,
                    "margin": "sm",
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "color": "#1DB446",
                    "action": {
                        "type": "uri",
                        "label": "เชื่อมต่อ Gmail",
                        "uri": connect_url,
                    },
                }
            ],
        },
    }


def _html_page(title: str, message: str, success: bool = True) -> HTMLResponse:
    color = "#1DB446" if success else "#E53935"
    html = f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #f5f7f9; margin: 0; padding: 32px 16px; display: flex; justify-content: center; }}
    .card {{ background: #fff; max-width: 420px; width: 100%; border-radius: 16px; padding: 32px 24px; box-shadow: 0 8px 24px rgba(0,0,0,0.08); text-align: center; }}
    h1 {{ color: {color}; font-size: 22px; margin: 0 0 12px; }}
    p {{ color: #444; font-size: 15px; line-height: 1.6; margin: 0; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{title}</h1>
    <p>{message}</p>
  </div>
</body>
</html>"""
    return HTMLResponse(content=html, status_code=200 if success else 400)


@router.get("/auth/google/start")
def google_oauth_start(state: str = Query(...)):
    settings = get_settings()
    if not is_google_oauth_configured():
        raise HTTPException(status_code=503, detail="Google OAuth is not configured")
    if not verify_oauth_state(state):
        return _html_page(
            "ลิงก์หมดอายุ",
            "กรุณากลับไปที่แชท LINE แล้วพิมพ์ 'เชื่อมต่อ Gmail' เพื่อขอลิงก์ใหม่ครับ",
            success=False,
        )

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": GMAIL_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}")


@router.get("/auth/google/callback")
async def google_oauth_callback(
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
):
    if error:
        return _html_page("ยกเลิกการเชื่อมต่อ", "คุณไม่ได้อนุญาตการเชื่อมต่อ Gmail สามารถปิดหน้านี้และกลับไปที่แชท LINE ได้เลยครับ", success=False)
    if not code or not state:
        return _html_page("ข้อมูลไม่ครบ", "กรุณากดลิงก์ 'เชื่อมต่อ Gmail' จากแชท LINE ใหม่อีกครั้งครับ", success=False)

    line_user_id = verify_oauth_state(state)
    if not line_user_id:
        return _html_page("ลิงก์หมดอายุ", "กรุณากลับไปที่แชท LINE แล้วพิมพ์ 'เชื่อมต่อ Gmail' เพื่อขอลิงก์ใหม่ครับ", success=False)

    settings = get_settings()
    async with httpx.AsyncClient(timeout=20.0) as client:
        token_resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": _redirect_uri(),
                "grant_type": "authorization_code",
            },
        )
        if not token_resp.is_success:
            return _html_page("เชื่อมต่อไม่สำเร็จ", "ไม่สามารถแลก token กับ Google ได้ กรุณาลองใหม่อีกครั้งครับ", success=False)
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        granted_scope = token_data.get("scope", "")

        if "gmail.readonly" not in granted_scope:
            return _html_page(
                "ยังไม่ได้อนุญาตให้อ่านอีเมล",
                "กรุณากลับไปกดลิงก์ <strong>'เชื่อมต่อ Gmail'</strong> ใหม่อีกครั้ง<br/>"
                "และ<strong>ติ๊กถูกช่องอ่านอีเมล (View your email messages)</strong> ก่อนกด Continue ครับ",
                success=False,
            )

        userinfo_resp = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if not userinfo_resp.is_success:
            return _html_page("ดึงข้อมูลบัญชีไม่สำเร็จ", "ไม่สามารถอ่านอีเมลจากบัญชี Google ได้ครับ", success=False)
        email = (userinfo_resp.json().get("email") or "").strip().lower()

    if not email:
        return _html_page("ไม่พบอีเมล", "ไม่พบอีเมลในบัญชี Google นี้ครับ", success=False)

    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    initial_checkpoint_iso = (now_dt - timedelta(days=7)).isoformat()
    supabase = get_supabase()
    update_payload = {
        "line_user_id": line_user_id,
        "registered_email": email,
        "is_verified": True,
        "gmail_connected_at": now_iso,
        "gmail_last_checked_at": initial_checkpoint_iso,
    }
    if refresh_token:
        update_payload["gmail_refresh_token"] = refresh_token

    upsert_res = supabase.table("users").upsert(update_payload, on_conflict="line_user_id").execute()

    synced_note = "หรือพิมพ์ 'ซิงก์อีเมล' เพื่อเช็กทันทีได้เลยครับ"
    if upsert_res.data:
        try:
            sync_result = await sync_user_gmail(upsert_res.data[0], max_messages=30)
            created = sync_result.get("created", 0)
            synced_note = f"ดึงรายการย้อนหลัง 7 วันให้แล้ว {created} รายการ\nหรือพิมพ์ 'ซิงก์อีเมล' เพื่อเช็กเพิ่มได้ตลอดครับ"
        except Exception:
            pass

    try:
        push_text(
            line_user_id,
            f"เชื่อมต่อ Gmail ({email}) เรียบร้อยแล้วครับ ✅\n\n"
            f"จากนี้เมื่อมีอีเมลแจ้งเตือนจากธนาคารเข้า ระบบจะบันทึกและแจ้งเตือนให้อัตโนมัติ\n"
            f"{synced_note}",
        )
    except Exception:
        pass

    return _html_page(
        "เชื่อมต่อ Gmail สำเร็จ ✅",
        f"ผูกบัญชี <strong>{email}</strong> กับ LINE ของคุณเรียบร้อยแล้ว<br/>สามารถปิดหน้านี้และกลับไปที่แชท LINE ได้เลยครับ",
        success=True,
    )


@router.post("/sync/gmail")
async def trigger_gmail_sync(x_webhook_secret: Optional[str] = Header(default=None)):
    secret = get_settings().webhook_shared_secret
    if secret and x_webhook_secret != secret:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    results = await sync_all_connected_users()
    return {"status": "ok", "results": results}
