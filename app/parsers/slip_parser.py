import base64
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from app.config import get_settings
from app.parsers.llm_extractor import _extract_json_block
from app.parsers.models import ParsedTransaction

BKK_TZ = timezone(timedelta(hours=7))

SLIP_SYSTEM_PROMPT = """You are a Thai bank transfer slip & receipt OCR extractor.
Extract payment details from the image (K PLUS, SCB EASY, Krungthai NEXT, Krungsri, Bualuang, ttb, PromptPay, TrueMoney, or paper receipt).

Return ONLY valid JSON matching this schema (no markdown):
{
  "is_payment": boolean,
  "tx_date": "ISO-8601 string with +07:00 timezone or null",
  "source_app": "string (e.g., K PLUS, SCB EASY, PromptPay, TrueMoney, Receipt)",
  "bank_name": "string or null (e.g., KBank, SCB, KTB, BBL, BAY, ttb, TrueMoney)",
  "account_no": "masked sender account number or null",
  "merchant": "recipient or store name",
  "amount": number (positive float),
  "currency": "THB",
  "tx_type": "expense" | "income" | "transfer",
  "category": "one of: อาหาร, เดินทาง, ช้อปปิ้ง, บิล/สาธารณูปโภค, บันเทิง, สุขภาพ, โอนเงิน, รายรับ, อื่นๆ",
  "reference_id": "transaction ref number on slip or null",
  "current_balance": number or null,
  "note": "brief note/memo from slip or null",
  "confidence": number (0.0 to 1.0)
}

Rules:
- Convert Thai Buddhist years (e.g., 2569 -> 2026, 69 -> 2026) to Gregorian years.
- Use +07:00 timezone.
- Set is_payment=false if the image is not a payment slip or receipt.
"""


async def _call_gemini_vision(image_bytes: bytes, mime_type: str) -> str:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    encoded = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "systemInstruction": {"parts": [{"text": SLIP_SYSTEM_PROMPT}]},
        "contents": [
            {
                "parts": [
                    {"text": "Extract the transaction from this payment slip or receipt."},
                    {"inline_data": {"mime_type": mime_type, "data": encoded}},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


async def _call_openai_vision(image_bytes: bytes, mime_type: str) -> str:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    url = f"{settings.openai_base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
    encoded = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": settings.openai_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SLIP_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Extract the transaction from this payment slip or receipt."},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            },
        ],
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


async def parse_slip_image(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
) -> Optional[ParsedTransaction]:
    settings = get_settings()
    provider = settings.llm_provider.lower()
    if provider == "gemini":
        raw_json = await _call_gemini_vision(image_bytes, mime_type)
    elif provider == "openai":
        raw_json = await _call_openai_vision(image_bytes, mime_type)
    else:
        raise ValueError(
            f"Slip OCR requires LLM_PROVIDER='gemini' or 'openai' (got '{provider}')"
        )

    parsed_dict = _extract_json_block(raw_json)
    tx = ParsedTransaction(**parsed_dict)
    if not tx.is_payment or tx.amount <= 0:
        return None
    if tx.tx_date is None:
        tx.tx_date = datetime.now(BKK_TZ)
    return tx
