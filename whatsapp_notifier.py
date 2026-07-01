"""Twilio WhatsApp integration — send notifications and handle category replies."""
import logging
from typing import Optional

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

import config
from transaction_parser import Transaction

logger = logging.getLogger(__name__)

_client: Optional[Client] = None


def _get_client() -> Client:
    global _client
    if _client is None:
        _client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
    return _client


def send_transaction_alert(txn: Transaction, pending_count: int = 0) -> str:
    """
    Send a WhatsApp message asking the user to categorize the transaction.
    When an AI suggestion is present, shows it and offers Y to confirm.
    Returns the Twilio message SID.
    """
    queue_note = f"\n_(+{pending_count} more waiting)_" if pending_count > 0 else ""

    if txn.suggested_category:
        reason_note = f" ({txn.category_reason})" if txn.category_reason else ""
        opposite = "Necessity" if txn.suggested_category == "Leisure" else "Leisure"
        categorize_block = (
            f"🤖 AI suggests: *{txn.suggested_category}*{reason_note}\n"
            f"Reply *Y* to confirm or *N* for {opposite}\n"
            f"  *1* → Leisure  |  *2* → Necessity"
        )
    else:
        categorize_block = (
            f"Please categorize this expense:\n"
            f"  *1* → Leisure\n"
            f"  *2* → Necessity"
        )

    body = (
        f"💳 *New Transaction Detected*\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Amount: *₹{txn.amount:,.2f}*\n"
        f"🏪 Merchant: *{txn.merchant}*\n"
        f"🏦 Bank: {txn.bank}  |  Card: ••••{txn.card_last4}\n"
        f"📅 Date: {txn.date}\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{categorize_block}"
        f"{queue_note}"
    )

    try:
        msg = _get_client().messages.create(
            from_=config.TWILIO_WHATSAPP_FROM,
            to=config.MY_WHATSAPP_NUMBER,
            body=body,
        )
        logger.info("WhatsApp alert sent: SID=%s", msg.sid)
        return msg.sid
    except TwilioRestException as e:
        logger.error("Failed to send WhatsApp message: %s", e)
        return ""


def send_category_confirmation(txn: Transaction, category: str) -> None:
    """Acknowledge the user's category choice."""
    emoji = "🎉" if category == "Leisure" else "✅"
    body = (
        f"{emoji} Got it! ₹{txn.amount:,.2f} at *{txn.merchant}* → *{category}*\n"
        f"Your Google Sheet has been updated."
    )
    try:
        _get_client().messages.create(
            from_=config.TWILIO_WHATSAPP_FROM,
            to=config.MY_WHATSAPP_NUMBER,
            body=body,
        )
    except TwilioRestException as e:
        logger.error("Failed to send confirmation: %s", e)


def send_budget_alert(
    month: str, spent: float, budget: float, threshold: float
) -> None:
    """Send a budget threshold alert."""
    pct = int(threshold * 100)
    remaining = max(0, budget - spent)
    if threshold >= 1.0:
        body = (
            f"🚨 *Budget Exceeded!*\n"
            f"You've spent *₹{spent:,.2f}* this month — "
            f"that's over your ₹{budget:,.2f} budget for {month}."
        )
    else:
        body = (
            f"⚠️ *Budget Alert — {pct}% Used*\n"
            f"Month: {month}\n"
            f"Spent: ₹{spent:,.2f} / ₹{budget:,.2f}\n"
            f"Remaining: ₹{remaining:,.2f}"
        )
    try:
        _get_client().messages.create(
            from_=config.TWILIO_WHATSAPP_FROM,
            to=config.MY_WHATSAPP_NUMBER,
            body=body,
        )
        logger.info("Budget alert sent for %s at %d%%", month, pct)
    except TwilioRestException as e:
        logger.error("Failed to send budget alert: %s", e)


def send_monthly_summary(
    month: str, total: float, leisure: float, necessity: float, budget: float
) -> None:
    """Send end-of-month spending summary."""
    remaining = max(0, budget - total)
    pct_used = (total / budget * 100) if budget else 0
    body = (
        f"📊 *Monthly Summary — {month}*\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Total spent:  ₹{total:,.2f}\n"
        f"  🎉 Leisure:     ₹{leisure:,.2f}\n"
        f"  ✅ Necessity:   ₹{necessity:,.2f}\n"
        f"Budget:       ₹{budget:,.2f}\n"
        f"Used:         {pct_used:.1f}%\n"
        f"Saved:        ₹{remaining:,.2f}"
    )
    try:
        _get_client().messages.create(
            from_=config.TWILIO_WHATSAPP_FROM,
            to=config.MY_WHATSAPP_NUMBER,
            body=body,
        )
    except TwilioRestException as e:
        logger.error("Failed to send monthly summary: %s", e)


def parse_category_reply(text: str, suggested_category: str = "") -> Optional[str]:
    """
    Interpret a user's WhatsApp reply as a category.

    "Y" / "yes"  → confirms the AI suggestion (suggested_category)
    "N" / "no"   → picks the opposite of the AI suggestion
    "1" / "leisure" / "l" → Leisure
    "2" / "necessity" / "n" → Necessity (only when no suggestion active)
    Returns 'Leisure', 'Necessity', or None if unrecognised.
    """
    t = text.strip().lower()

    # Y/N only make sense when there's a suggestion
    if t in ("y", "yes") and suggested_category:
        return suggested_category
    if t in ("n", "no") and suggested_category:
        return "Necessity" if suggested_category == "Leisure" else "Leisure"

    if t in ("1", "leisure", "l", "fun", "entertainment"):
        return "Leisure"
    if t in ("2", "necessity", "need", "essential", "required"):
        return "Necessity"
    # "n" without a suggestion falls through to None (ambiguous)
    return None
