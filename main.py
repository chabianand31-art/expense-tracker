"""
Expense Tracker — main entry point.

Starts two concurrent tasks:
  1. Flask webhook server (receives WhatsApp replies)
  2. Gmail polling loop (detects new transaction emails)

Usage:
  python main.py

First-run checklist:
  1. Copy .env.example to .env and fill in all values.
  2. Place your Google OAuth credentials.json at credentials/credentials.json.
  3. On first run, a browser window will open for Google OAuth consent.
     Grant access to Gmail (read-only) and Google Sheets.
  4. Expose the webhook server publicly:
       - Local dev:  ngrok http 5001  → copy the https URL to WEBHOOK_BASE_URL in .env
       - Production: deploy to any server with a static IP/domain
  5. In Twilio console → WhatsApp Sandbox settings, set the webhook URL to:
       <WEBHOOK_BASE_URL>/webhook
"""
import logging
import os
import signal
import sys
import threading
import time

import schedule

import config
import state_manager
import gmail_monitor
import sheets_manager
import whatsapp_notifier
import budget_tracker
import webhook_server

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# ── Shared Gmail service (initialised once) ────────────────────────────────────
_gmail_service = None
_service_lock = threading.Lock()


def _get_service():
    global _gmail_service
    with _service_lock:
        if _gmail_service is None:
            _gmail_service = gmail_monitor.get_gmail_service()
    return _gmail_service


# ── Core poll job ──────────────────────────────────────────────────────────────

def poll_job() -> None:
    """Single polling iteration: check Gmail, fire WhatsApp alerts, update Sheets."""
    logger.debug("Polling Gmail…")
    try:
        service = _get_service()
    except Exception as e:
        logger.error("Gmail auth error: %s", e)
        return

    try:
        transactions = list(gmail_monitor.poll_new_transactions(service, state_manager))
    except Exception as e:
        logger.warning("Gmail poll failed (will retry next cycle): %s", e)
        # Reset service so next poll gets a fresh connection
        global _gmail_service
        with _service_lock:
            _gmail_service = None
        return

    for email_id, txn in transactions:
        # 1. Append to Google Sheets immediately (uncategorized)
        sheets_manager.append_transaction(txn, category="")

        # 2. Check how many transactions are already waiting for categorization
        queued = state_manager.count_pending(config.MY_WHATSAPP_NUMBER)

        # 3. Store the pending categorization
        state_manager.add_pending(config.MY_WHATSAPP_NUMBER, txn.to_dict())

        # 4. Send WhatsApp notification
        whatsapp_notifier.send_transaction_alert(txn, pending_count=queued)

        logger.info(
            "Transaction queued for categorization: ₹%.2f at %s",
            txn.amount, txn.merchant,
        )

    # 5. Check budget thresholds on every poll
    totals = sheets_manager.get_monthly_totals()
    budget_tracker.check_and_alert(totals)
    budget_tracker.maybe_send_monthly_summary(totals)


# ── Webhook thread ─────────────────────────────────────────────────────────────

def start_webhook_server() -> threading.Thread:
    def _run():
        logger.info(
            "Webhook server starting on port %d. "
            "Configure Twilio to POST to: %s/webhook",
            config.WEBHOOK_PORT,
            config.WEBHOOK_BASE_URL or f"http://localhost:{config.WEBHOOK_PORT}",
        )
        webhook_server.app.run(
            host="0.0.0.0",
            port=config.WEBHOOK_PORT,
            debug=False,
            use_reloader=False,
        )

    t = threading.Thread(target=_run, name="webhook", daemon=True)
    t.start()
    return t


# ── Graceful shutdown ──────────────────────────────────────────────────────────

def _handle_signal(sig, frame):
    logger.info("Received signal %s — shutting down.", sig)
    sys.exit(0)


# ── Entry point ────────────────────────────────────────────────────────────────

def _bootstrap_google_credentials() -> None:
    """On cloud deployments, write Google credentials from environment variables."""
    token_json = os.getenv("GOOGLE_TOKEN_JSON", "")
    if token_json:
        os.makedirs(os.path.dirname(config.GOOGLE_TOKEN_PATH), exist_ok=True)
        with open(config.GOOGLE_TOKEN_PATH, "w") as f:
            f.write(token_json)
        logger.info("Google token written from GOOGLE_TOKEN_JSON env var.")

    creds_json = os.getenv("GOOGLE_CREDENTIALS_JSON", "")
    if creds_json:
        os.makedirs(os.path.dirname(config.GOOGLE_CREDENTIALS_PATH), exist_ok=True)
        with open(config.GOOGLE_CREDENTIALS_PATH, "w") as f:
            f.write(creds_json)
        logger.info("Google credentials written from GOOGLE_CREDENTIALS_JSON env var.")


def main():
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info("=== Expense Tracker starting ===")
    logger.info("Monthly budget: ₹%s", f"{config.MONTHLY_BUDGET:,}")
    logger.info("Poll interval: %ds", config.POLL_INTERVAL_SECONDS)

    # Write Google credentials from env vars (cloud deployment)
    _bootstrap_google_credentials()

    # Initialise SQLite
    state_manager.init_db()

    # Start webhook server in background thread
    start_webhook_server()
    time.sleep(1)  # Let Flask bind before Gmail auth dialog opens

    # Trigger Google OAuth on startup (opens browser on first run)
    logger.info("Authenticating with Google…")
    try:
        _get_service()
        logger.info("Google authentication successful.")
    except Exception as e:
        logger.error("Google authentication failed: %s", e)
        sys.exit(1)

    # Run once immediately, then on schedule
    logger.info("Running initial Gmail poll…")
    poll_job()

    schedule.every(config.POLL_INTERVAL_SECONDS).seconds.do(poll_job)
    logger.info("Scheduler started. Polling every %ds.", config.POLL_INTERVAL_SECONDS)

    while True:
        schedule.run_pending()
        time.sleep(5)


if __name__ == "__main__":
    main()
