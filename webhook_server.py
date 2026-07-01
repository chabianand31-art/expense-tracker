"""
Flask webhook server — receives incoming WhatsApp replies from Twilio and
routes them to the categorization handler.

Twilio setup:
  1. Go to Twilio Console → Messaging → Sandbox Settings (or your WhatsApp sender)
  2. Set "When a message comes in" to:  <WEBHOOK_BASE_URL>/webhook  (HTTP POST)
"""
import logging
from flask import Flask, request, Response
from twilio.twiml.messaging_response import MessagingResponse

import state_manager
import sheets_manager
import whatsapp_notifier
import budget_tracker

logger = logging.getLogger(__name__)

app = Flask(__name__)


@app.route("/webhook", methods=["POST"])
def webhook():
    """Handle incoming WhatsApp messages from Twilio."""
    from_number = request.form.get("From", "")
    body = (request.form.get("Body") or "").strip()

    logger.info("Incoming WhatsApp from %s: %r", from_number, body)

    resp = MessagingResponse()

    # ── Check for a pending categorization for this user ─────────────────────
    pending = state_manager.get_pending(from_number)
    if pending is None:
        # No pending transaction — ignore or handle as a general message
        logger.debug("No pending categorization for %s", from_number)
        resp.message("No pending transactions to categorize right now.")
        return Response(str(resp), mimetype="application/xml")

    txn_dict = pending["transaction"]
    pending_id = pending["id"]
    suggested = txn_dict.get("suggested_category", "")

    category = whatsapp_notifier.parse_category_reply(body, suggested_category=suggested)
    if category is None:
        remaining = state_manager.count_pending(from_number)
        hint = ""
        if suggested:
            opposite = "Necessity" if suggested == "Leisure" else "Leisure"
            hint = f"\n🤖 AI suggests *{suggested}* — reply *Y* to confirm or *N* for {opposite}"
        resp.message(
            f"I didn't understand that. Please reply:\n"
            f"  *1* for Leisure\n"
            f"  *2* for Necessity"
            f"{hint}\n"
            f"({remaining} transaction(s) waiting)"
        )
        return Response(str(resp), mimetype="application/xml")

    # ── Valid category received ───────────────────────────────────────────────

    # Reconstruct a lightweight object for confirmation message
    class _Txn:
        amount = txn_dict.get("amount", 0)
        merchant = txn_dict.get("merchant", "")
        bank = txn_dict.get("bank", "")
        card_last4 = txn_dict.get("card_last4", "XXXX")
        date = txn_dict.get("date", "")

    txn_obj = _Txn()

    # Update Google Sheet
    sheets_manager.update_transaction_category(txn_obj, category)
    state_manager.resolve_pending(pending_id)
    logger.info("Categorized ₹%.2f at %s → %s", txn_obj.amount, txn_obj.merchant, category)

    # Check budget thresholds
    totals = sheets_manager.get_monthly_totals()
    budget_tracker.check_and_alert(totals)
    budget_tracker.maybe_send_monthly_summary(totals)

    # Check if more are queued
    still_pending = state_manager.count_pending(from_number)
    ack = f"✅ ₹{txn_obj.amount:,.2f} at *{txn_obj.merchant}* → *{category}*. Sheet updated!"
    if still_pending > 0:
        ack += f"\n\n{still_pending} more transaction(s) waiting for categorization — check WhatsApp."

    resp.message(ack)
    return Response(str(resp), mimetype="application/xml")


@app.route("/health", methods=["GET"])
def health():
    return {"status": "ok"}, 200
