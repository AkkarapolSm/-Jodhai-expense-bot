from typing import Optional
from bs4 import BeautifulSoup
from app.parsers.banks import (
    parse_bay_email,
    parse_bbl_email,
    parse_ktb_email,
    parse_scb_email,
    parse_truemoney_email,
)
from app.parsers.kplus import parse_kplus_email
from app.parsers.llm_extractor import extract_with_llm
from app.parsers.models import ParsedTransaction


def html_to_plain_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text(separator="\n").splitlines()]
    return "\n".join(line for line in lines if line)


async def parse_email(
    original_from: str,
    subject: str,
    body_text: Optional[str] = None,
    body_html: Optional[str] = None,
    received_at: Optional[str] = None,
) -> Optional[ParsedTransaction]:
    text = (body_text or "").strip()
    if not text and body_html:
        text = html_to_plain_text(body_html)

    if not text:
        return None

    sender_lower = f"{original_from} {subject}".lower()

    # Fast-path: K PLUS regex parser
    if "kplus" in sender_lower or "kasikornbank" in sender_lower or "k plus" in text.lower():
        kplus_tx = parse_kplus_email(subject, text)
        if kplus_tx is not None:
            return kplus_tx

    # Fast-path: SCB regex parser
    if "scb" in sender_lower or "ไทยพาณิชย์" in sender_lower or "scb easy" in text.lower():
        scb_tx = parse_scb_email(subject, text)
        if scb_tx is not None:
            return scb_tx

    # Fast-path: Bangkok Bank (BBL / Bualuang) regex parser
    if any(k in sender_lower for k in ("bangkokbank", "bualuang", "บัวหลวง", "กรุงเทพ")) or "bangkok bank" in text.lower():
        bbl_tx = parse_bbl_email(subject, text)
        if bbl_tx is not None:
            return bbl_tx

    # Fast-path: Krungthai (KTB) regex parser
    if "krungthai" in sender_lower or "ktb" in sender_lower or "กรุงไทย" in sender_lower:
        ktb_tx = parse_ktb_email(subject, text)
        if ktb_tx is not None:
            return ktb_tx

    # Fast-path: Krungsri (BAY) regex parser
    if "krungsri" in sender_lower or "bay" in sender_lower or "กรุงศรี" in sender_lower:
        bay_tx = parse_bay_email(subject, text)
        if bay_tx is not None:
            return bay_tx

    # Fast-path: TrueMoney Wallet regex parser
    if "truemoney" in sender_lower or "tmn" in sender_lower or "ทรูมันนี่" in sender_lower:
        tmn_tx = parse_truemoney_email(subject, text)
        if tmn_tx is not None:
            return tmn_tx

    # Universal fallback: ALL other banks & payment/receipt emails via LLM
    return await extract_with_llm(
        original_from=original_from,
        subject=subject,
        body_text=text,
        received_at=received_at,
    )
