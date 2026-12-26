"""
Dalo (dalodesk.com) — KHQR payments via ABA Payment Link.
Shown in bot UI as "ABA PayWay".

API:
  POST https://dalodesk.com/v1/payments
  Authorization: Bearer dk_live_… | dk_test_…
  Body: { amount, currency, reference_id, metadata? }
  → id, status, qr_string, checkout_url, qr_image_url

  GET https://dalodesk.com/v1/payments/{id}
  → status == "paid" when money arrived
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional

import requests

logger = logging.getLogger("dalo_pay")

BASE_URL = "https://dalodesk.com"
TIMEOUT = 35
LAST_ERROR = ""


def _set_err(msg: str) -> None:
    global LAST_ERROR
    LAST_ERROR = str(msg or "")[:400]


def create_payment(
    api_key: str,
    amount: float,
    *,
    uid: str | int = "",
    description: str = "Deposit",
    currency: str = "USD",
    reference_id: str | None = None,
    success_url: str | None = None,
) -> Optional[dict[str, Any]]:
    """Create a Dalo payment. Returns payment dict or None."""
    key = (api_key or "").strip()
    if not key:
        _set_err("DALO_API_KEY មិនបានកំណត់")
        return None
    try:
        amt = round(float(amount), 2)
        if amt < 0.01:
            _set_err("amount too small")
            return None
        ref = reference_id or f"kai-{uid}-{int(time.time())}"
        body: dict[str, Any] = {
            "amount": f"{amt:.2f}",
            "currency": (currency or "USD").upper(),
            "reference_id": str(ref)[:255],
            "metadata": {
                "uid": str(uid),
                "source": "kai_bot",
                "note": str(description)[:120],
            },
        }
        if success_url:
            body["success_url"] = success_url
        idem = f"kai-{uid}-{int(time.time())}-{uuid.uuid4().hex[:8]}"
        r = requests.post(
            f"{BASE_URL}/v1/payments",
            json=body,
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Idempotency-Key": idem,
                "User-Agent": "KaiJakLikeBot-Dalo/1.0",
            },
            timeout=(10, TIMEOUT),
        )
        try:
            data = r.json()
        except Exception:
            _set_err(f"HTTP {r.status_code} non-JSON: {(r.text or '')[:180]}")
            return None
        if r.status_code >= 400:
            err = data.get("error") or data.get("message") or data
            _set_err(f"HTTP {r.status_code}: {err}")
            return None
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            data = data["data"]
        if data.get("id") and (data.get("qr_string") or data.get("checkout_url") or data.get("qr_image_url")):
            _set_err("")
            return data
        _set_err(f"unexpected response: {str(data)[:220]}")
        return None
    except Exception as e:
        _set_err(f"{type(e).__name__}: {e}")
        logger.error("[dalo_create] %s", e)
        return None


def check_paid(api_key: str, payment_id: str) -> bool:
    """True when payment status is paid."""
    key = (api_key or "").strip()
    if not key or not payment_id:
        return False
    try:
        r = requests.get(
            f"{BASE_URL}/v1/payments/{payment_id}",
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "User-Agent": "KaiJakLikeBot-Dalo/1.0",
            },
            timeout=15,
        )
        data = r.json()
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            data = data["data"]
        st = str(data.get("status") or "").lower()
        return st == "paid"
    except Exception as e:
        logger.debug("[dalo_check] %s", e)
        return False


def check_detail(api_key: str, payment_id: str) -> dict[str, Any]:
    """Return {paid, amount, status, raw}."""
    key = (api_key or "").strip()
    out: dict[str, Any] = {"paid": False, "amount": None, "status": "", "raw": None}
    if not key or not payment_id:
        return out
    try:
        r = requests.get(
            f"{BASE_URL}/v1/payments/{payment_id}",
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "User-Agent": "KaiJakLikeBot-Dalo/1.0",
            },
            timeout=15,
        )
        data = r.json()
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            data = data["data"]
        out["raw"] = data
        st = str(data.get("status") or "").lower()
        out["status"] = st
        out["paid"] = st == "paid"
        try:
            out["amount"] = float(data.get("amount"))
        except Exception:
            pass
        return out
    except Exception as e:
        logger.debug("[dalo_check_detail] %s", e)
        return out
