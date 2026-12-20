import base64
from types import SimpleNamespace

from app.routers import google_auth
from app.services.gmail_sync import extract_mime_bodies


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def test_oauth_state_sign_verify_and_expiry(monkeypatch):
    monkeypatch.setattr(
        google_auth,
        "get_settings",
        lambda: SimpleNamespace(
            gmail_token_secret="my-secret",
            webhook_shared_secret="",
            line_channel_secret="",
            google_client_id="cid",
            google_client_secret="csec",
            google_redirect_uri="",
            public_base_url="https://bot.example.com",
        ),
    )

    state = google_auth.sign_oauth_state("U1234567890", ttl_seconds=60)
    assert google_auth.verify_oauth_state(state) == "U1234567890"
    assert google_auth.verify_oauth_state(state + "x") is None

    expired = google_auth.sign_oauth_state("U1234567890", ttl_seconds=-10)
    assert google_auth.verify_oauth_state(expired) is None

    url = google_auth.build_gmail_connect_url("U1234567890")
    assert url is not None and url.startswith("https://bot.example.com/auth/google/start?state=")


def test_build_gmail_connect_flex_bubble():
    bubble = google_auth.build_gmail_connect_flex_bubble("https://bot.example.com/auth/google/start?state=abc")
    action = bubble["footer"]["contents"][0]["action"]
    assert action["type"] == "uri"
    assert action["label"] == "เชื่อมต่อ Gmail"
    assert action["uri"].startswith("https://bot.example.com/auth/google/start")


def test_extract_mime_bodies_nested():
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": _b64("จำนวนเงิน (บาท): 65.00")}},
                    {"mimeType": "text/html", "body": {"data": _b64("<p>65.00</p>")}},
                ],
            }
        ],
    }
    plain, html = extract_mime_bodies(payload)
    assert "65.00" in plain
    assert "<p>65.00</p>" in html
