"""AI-powered transaction email parser using Claude API.

Uses claude-haiku-4-5 to:
  - Parse any bank's email format (no regex required)
  - Auto-suggest Leisure / Necessity based on the merchant name
  - Return a reason for the suggestion

Falls back gracefully if ANTHROPIC_API_KEY is not configured.
"""
import json
import logging
from datetime import datetime
from typing import Optional

import anthropic

import config

logger = logging.getLogger(__name__)

_client: Optional[anthropic.Anthropic] = None

_CATEGORY_GUIDE = """\
Indian spending categories:
- Leisure: restaurant food delivery (Swiggy food orders, Zomato), restaurants, \
cafés, entertainment (Netflix, Prime, BookMyShow, PVR, Spotify), clothing/fashion, \
electronics/gadgets, travel (flights, hotels, tourism, Airbnb), gaming, gym, \
bars/nightclubs, gifts, beauty/salon.
- Necessity: groceries and household essentials — Swiggy Instamart, Blinkit, \
BigBasket, Zepto, DMart, JioMart; utility bills (electricity, water, gas, \
internet/broadband, mobile recharge), medicine/pharmacy, hospital/doctor/lab, \
fuel/petrol, insurance premium, rent/society maintenance, education/school fees, \
public transport (bus/metro), EMI/loan payment, household repairs.

IMPORTANT — Swiggy has two distinct services:
  * "Swiggy" / "Swiggy Food" = restaurant food delivery → Leisure
  * "Swiggy Instamart" / merchant contains "Instamart" = groceries/essentials → Necessity"""


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        if not config.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY is not set — AI parsing unavailable.")
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def parse_with_ai(
    subject: str,
    email_body: str,
    received_date: Optional[datetime] = None,
) -> Optional[dict]:
    """
    Ask Claude to extract transaction details and suggest a category.

    Returns a dict with keys:
        amount (float), merchant (str), bank (str), card_last4 (str),
        suggested_category ("Leisure" | "Necessity"), category_reason (str)

    Returns None when:
        - The email is not a transaction alert
        - Claude cannot extract a valid amount
        - The API call fails (logs the error)
    """
    if not config.ANTHROPIC_API_KEY:
        return None

    date_str = (received_date or datetime.now()).strftime("%Y-%m-%d")

    prompt = f"""\
Analyze this Indian bank email and extract the credit/debit card transaction details.

Subject: {subject}
Body (first 1200 chars):
{email_body[:1200]}
Date received: {date_str}

{_CATEGORY_GUIDE}

Reply with ONLY a JSON object — no markdown fences, no extra text:
{{
  "is_transaction": true,
  "amount": <number>,
  "merchant": "<clean merchant name>",
  "bank": "<HDFC | ICICI | Axis | Kotak | SBI | AMEX | RBL | Unknown>",
  "card_last4": "<4 digits or XXXX>",
  "suggested_category": "<Leisure | Necessity>",
  "category_reason": "<one short phrase, e.g. food delivery app>"
}}

If this is NOT a transaction alert email, reply with exactly:
{{"is_transaction": false}}"""

    try:
        client = _get_client()
        response = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = response.content[0].text.strip()

        # Strip any accidental markdown fences
        if raw.startswith("```"):
            lines = raw.splitlines()
            raw = "\n".join(
                ln for ln in lines if not ln.startswith("```")
            ).strip()

        data = json.loads(raw)

        if not data.get("is_transaction"):
            return None

        amount = data.get("amount")
        if amount is None or float(amount) <= 0:
            return None

        card = str(data.get("card_last4") or "XXXX").strip()
        card = card[-4:] if len(card) >= 4 else card.zfill(4)

        return {
            "amount": float(amount),
            "merchant": (data.get("merchant") or "Unknown").strip().rstrip(".,;"),
            "bank": (data.get("bank") or "Unknown").strip(),
            "card_last4": card,
            "suggested_category": data.get("suggested_category") or "Necessity",
            "category_reason": (data.get("category_reason") or "").strip(),
        }

    except json.JSONDecodeError as e:
        logger.warning("AI parser returned non-JSON: %s | raw=%r", e, raw[:200] if "raw" in dir() else "")
        return None
    except RuntimeError:
        return None  # API key not set — already logged elsewhere
    except Exception as e:
        logger.error("AI parser error: %s", e)
        return None
