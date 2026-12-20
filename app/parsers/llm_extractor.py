import json
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
import httpx
from app.config import get_settings
from app.parsers.models import ParsedTransaction

BKK_TZ = timezone(timedelta(hours=7))

SYSTEM_PROMPT = """You are a financial email parser for Thailand.
Extract transaction details from ANY bank notification (SCB, Krungthai, Bualuang, KMA, ttb, MAKE by KBank, etc.) or payment/receipt email (TrueMoney, GrabFood, ShopeeFood, Steam, Apple, Google, DTAC, AIS, etc.).

Return ONLY valid JSON matching this exact schema (no markdown, no explanation):
{
  "is_payment": boolean,
  "tx_date": "ISO-8601 string with +07:00 timezone or null",
  "source_app": "string (e.g., SCB EASY, Krungthai NEXT, GrabFood, TrueMoney, Steam)",
  "bank_name": "string or null (e.g., SCB, KTB, BBL, KBank, ttb, BAY, TrueMoney)",
  "account_no": "masked account/card number or null (e.g., xxx-x-x1234-x or *4567)",
  "merchant": "recipient, company, or store name",
  "amount": number (positive float),
  "currency": "THB",
  "tx_type": "expense" | "income" | "transfer",
  "category": "one of: อาหาร, เดินทาง, ของใช้, บิล/รายเดือน, บันเทิง/เกม, สุขภาพ, โอนให้คนอื่น, รายรับ, อื่นๆ",
  "reference_id": "transaction number/order id or null",
  "current_balance": number or null,
  "note": "brief item description if receipt (e.g., order items) or null",
  "confidence": number (0.0 to 1.0)
}

Rules:
- Set "is_payment": false for OTPs, login alerts, marketing/promotions, newsletters, or unpaid invoices/reminders.
- If amount is in THB or ฿, set currency to "THB".
- Always use Asia/Bangkok (+07:00) if timezone is omitted.
"""


def _extract_json_block(text: str) -> dict:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


async def _call_gemini(prompt: str) -> str:
    settings = get_settings()
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


async def _call_openai_compat(prompt: str) -> str:
    settings = get_settings()
    url = f"{settings.openai_base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
    payload = {
        "model": settings.openai_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


async def _call_ollama(prompt: str) -> str:
    settings = get_settings()
    url = f"{settings.ollama_base_url.rstrip('/')}/api/chat"
    payload = {
        "model": settings.ollama_model,
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()["message"]["content"]


async def extract_with_llm(
    original_from: str,
    subject: str,
    body_text: str,
    received_at: Optional[str] = None,
) -> Optional[ParsedTransaction]:
    settings = get_settings()
    truncated_body = body_text[:6000]
    prompt = (
        f"From: {original_from}\n"
        f"Subject: {subject}\n"
        f"Received At: {received_at or 'unknown'}\n"
        f"Body:\n{truncated_body}"
    )

    provider = settings.llm_provider.lower()
    if provider == "gemini":
        raw_json = await _call_gemini(prompt)
    elif provider == "openai":
        raw_json = await _call_openai_compat(prompt)
    elif provider == "ollama":
        raw_json = await _call_ollama(prompt)
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")

    parsed_dict = _extract_json_block(raw_json)
    tx = ParsedTransaction(**parsed_dict)

    if not tx.is_payment:
        return None

    if tx.tx_date is None:
        tx.tx_date = datetime.now(BKK_TZ)
    return tx
