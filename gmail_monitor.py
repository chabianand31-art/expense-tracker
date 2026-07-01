"""Gmail API wrapper — OAuth2 auth + polling for new transaction emails."""
import base64
import logging
import os
from datetime import datetime
from typing import Generator, Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import config
import ai_parser
from transaction_parser import Transaction, looks_like_transaction_email, parse_transaction

logger = logging.getLogger(__name__)

# Gmail search query — broad enough to catch all bank alert patterns
_SEARCH_QUERY = (
    "newer_than:1d "
    "("
    "subject:transaction OR subject:debit OR subject:\"has been used\" "
    "OR subject:\"has been debited\" OR subject:\"transaction alert\" "
    "OR subject:\"spent on your\" OR subject:\"credit card alert\" "
    "OR subject:\"payment done\" OR subject:\"amount debited\""
    ")"
)


def get_gmail_service():
    """Authenticate and return a Gmail API service client."""
    creds = None
    token_path = config.GOOGLE_TOKEN_PATH

    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, config.GOOGLE_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(config.GOOGLE_CREDENTIALS_PATH):
                raise FileNotFoundError(
                    f"Google credentials not found at '{config.GOOGLE_CREDENTIALS_PATH}'.\n"
                    "Download OAuth2 credentials.json from Google Cloud Console and place it there."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                config.GOOGLE_CREDENTIALS_PATH, config.GOOGLE_SCOPES
            )
            creds = flow.run_local_server(port=0)

        os.makedirs(os.path.dirname(token_path), exist_ok=True)
        with open(token_path, "w") as f:
            f.write(creds.to_json())
        logger.info("Saved OAuth token to %s", token_path)

    return build("gmail", "v1", credentials=creds)


def _decode_body(payload: dict) -> str:
    """Recursively extract plain-text body from a Gmail message payload."""
    mime = payload.get("mimeType", "")
    if mime == "text/plain":
        data = payload.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
    if mime.startswith("multipart"):
        for part in payload.get("parts", []):
            text = _decode_body(part)
            if text:
                return text
    return ""


def _parse_internal_date(epoch_ms: str) -> datetime:
    return datetime.fromtimestamp(int(epoch_ms) / 1000)


def poll_new_transactions(
    service, state_manager
) -> Generator[tuple[str, Transaction], None, None]:
    """
    Poll Gmail for unread transaction emails.
    Yields (email_id, Transaction) for every new, unprocessed transaction found.
    Marks each email as processed in state_manager before yielding.
    """
    try:
        result = (
            service.users()
            .messages()
            .list(userId="me", q=_SEARCH_QUERY, maxResults=20)
            .execute()
        )
    except HttpError as e:
        logger.error("Gmail list error: %s", e)
        return

    messages = result.get("messages", [])
    if not messages:
        logger.debug("No new transaction emails found.")
        return

    logger.info("Found %d candidate email(s).", len(messages))

    for msg_stub in messages:
        email_id = msg_stub["id"]

        if state_manager.is_email_processed(email_id):
            continue

        try:
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=email_id, format="full")
                .execute()
            )
        except HttpError as e:
            logger.error("Failed to fetch email %s: %s", email_id, e)
            continue

        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        subject = headers.get("subject", "")
        snippet = msg.get("snippet", "")
        received = _parse_internal_date(msg.get("internalDate", "0"))

        # Decode full body (needed for AI parser; also used as fallback for regex)
        body = _decode_body(msg.get("payload", {}))
        full_text = f"{subject} {body[:800]}" if body else f"{subject} {snippet}"

        # Quick pre-filter — skip obvious non-transaction emails early
        if not looks_like_transaction_email(subject, snippet) and \
                not looks_like_transaction_email(subject, body[:500]):
            state_manager.mark_email_processed(email_id)
            continue

        txn: Optional[Transaction] = None

        # ── 1. Try AI parser (primary) ────────────────────────────────────────
        if config.ANTHROPIC_API_KEY:
            ai_result = ai_parser.parse_with_ai(subject, body or snippet, received)
            if ai_result and ai_result["amount"] > 0:
                txn = Transaction(
                    amount=ai_result["amount"],
                    merchant=ai_result["merchant"],
                    bank=ai_result["bank"],
                    card_last4=ai_result["card_last4"],
                    date=received.strftime("%Y-%m-%d"),
                    raw_subject=subject,
                    raw_snippet=snippet[:200],
                    suggested_category=ai_result["suggested_category"],
                    category_reason=ai_result["category_reason"],
                )
                logger.info(
                    "AI parsed: ₹%.2f at %s (%s) → suggests %s (%s)",
                    txn.amount, txn.merchant, txn.bank,
                    txn.suggested_category, txn.category_reason,
                )

        # ── 2. Regex fallback ─────────────────────────────────────────────────
        if txn is None:
            txn = parse_transaction(subject, full_text, email_id, received)
            if txn is None:
                logger.debug(
                    "Could not parse transaction from email %s (subject: %s)",
                    email_id, subject,
                )
                state_manager.mark_email_processed(email_id)
                continue
            logger.info(
                "Regex parsed: ₹%.2f at %s (%s)", txn.amount, txn.merchant, txn.bank
            )

        state_manager.mark_email_processed(email_id)
        yield email_id, txn
