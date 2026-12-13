"""Thin async wrapper over Razorpay's UPI QR Code API (needs LIVE keys)."""
import hashlib
import hmac
import io
import logging
import time

import httpx

from config import RZP_KEY_ID, RZP_KEY_SECRET, RZP_WEBHOOK_SECRET, Plan

log = logging.getLogger(__name__)
BASE_URL = "https://api.razorpay.com/v1"


class RazorpayError(Exception):
    """Razorpay API error or network failure."""


async def _request(method: str, path: str, **kwargs) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20, auth=(RZP_KEY_ID, RZP_KEY_SECRET)) as client:
            resp = await client.request(method, f"{BASE_URL}{path}", **kwargs)
    except httpx.HTTPError as exc:
        raise RazorpayError(f"Network error talking to Razorpay: {exc}") from exc

    if resp.status_code >= 400:
        hint = ""
        if "URL was not found" in resp.text:
            hint = (" | HINT: Razorpay says this endpoint doesn't exist for your keys. The QR Codes API "
                    "may not be available in Test Mode or enabled on your account yet - try LIVE keys "
                    "(needs website/app verification) or ask Razorpay support to enable QR Codes.")
        log.error("Razorpay %s %s -> %s %s%s", method, path, resp.status_code, resp.text, hint)
        raise RazorpayError(f"Razorpay error {resp.status_code}: {resp.text}")
    return resp.json()


async def create_qr(plan: Plan, telegram_id: int, order_id: str, validity_min: int) -> dict:
    """Single-use, fixed-amount UPI QR that Razorpay closes by itself after `validity_min`.
    Returns the QR entity (`id` like qr_xxx, `image_url`)."""
    payload = {
        "type": "upi_qr",
        "name": f"{plan.name} plan",
        "usage": "single_use",
        "fixed_amount": True,
        "payment_amount": plan.price_inr * 100,  # paise
        "description": f"{plan.name} subscription",
        "close_by": int(time.time()) + max(validity_min, 3) * 60,   # Razorpay needs >= 2 min
        "notes": {"telegram_id": str(telegram_id), "plan": plan.key, "order_id": order_id},
    }
    return await _request("POST", "/payments/qr_codes", json=payload)


async def create_payment_link(plan: Plan, telegram_id: int, order_id: str, validity_min: int,
                              brand_name: str = "", user_name: str = "") -> dict:
    """Single-use, fixed-amount Payment Link. Returns the entity (`id` like plink_xxx, `short_url`).
    `options.checkout.name` sets the business name shown on Razorpay's payment page."""
    payload = {
        "amount": plan.price_inr * 100,   # paise
        "currency": "INR",
        "accept_partial": False,
        "reference_id": order_id,         # must be unique per link
        "description": f"{plan.name} subscription",
        # Razorpay requires expire_by to be >= 15 min away; the bot itself expires/cancels the order earlier
        "expire_by": int(time.time()) + max(validity_min, 16) * 60,
        "reminder_enable": False,
        "notes": {"telegram_id": str(telegram_id), "plan": plan.key, "order_id": order_id},
    }
    if brand_name:
        payload["options"] = {"checkout": {"name": brand_name}}
    return await _request("POST", "/payment_links", json=payload)


async def fetch_payment_link(link_id: str) -> dict:
    return await _request("GET", f"/payment_links/{link_id}")


async def cancel_payment_link(link_id: str) -> None:
    """Best effort: stop an unpaid link from being paid after cancel/expiry."""
    try:
        await _request("POST", f"/payment_links/{link_id}/cancel")
    except RazorpayError:
        pass


async def fetch_qr_payments(qr_id: str) -> list[dict]:
    data = await _request("GET", f"/payments/qr_codes/{qr_id}/payments")
    return data.get("items", [])


async def close_qr(qr_id: str) -> None:
    """Best effort: stop an unpaid QR from being paid after cancel/expiry."""
    try:
        await _request("POST", f"/payments/qr_codes/{qr_id}/close")
    except RazorpayError:
        pass


async def fetch_image(url: str) -> io.BytesIO | None:
    """Download the QR picture so Telegram doesn't have to fetch it itself."""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(url)
        resp.raise_for_status()
    except httpx.HTTPError:
        return None
    buf = io.BytesIO(resp.content)
    buf.name = "razorpay_qr.png"
    return buf


def verify_webhook_signature(raw_body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    expected = hmac.new(RZP_WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
