"""Central configuration — reads from environment / .env file."""
import os
from dotenv import load_dotenv

load_dotenv()


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise EnvironmentError(
            f"Required env var '{key}' is not set. Copy .env.example to .env and fill it in."
        )
    return val


# Twilio
TWILIO_ACCOUNT_SID: str = _require("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN: str = _require("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_FROM: str = _require("TWILIO_WHATSAPP_FROM")
MY_WHATSAPP_NUMBER: str = _require("MY_WHATSAPP_NUMBER")

# Google
GOOGLE_CREDENTIALS_PATH: str = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials/credentials.json")
GOOGLE_TOKEN_PATH: str = os.getenv("GOOGLE_TOKEN_PATH", "credentials/token.json")
SPREADSHEET_ID: str = os.getenv("SPREADSHEET_ID", "")  # empty = auto-create on first run

# Budget
MONTHLY_BUDGET: int = int(os.getenv("MONTHLY_BUDGET", "30000"))

# Polling
POLL_INTERVAL_SECONDS: int = int(os.getenv("POLL_INTERVAL_SECONDS", "90"))

# Webhook
WEBHOOK_PORT: int = int(os.getenv("PORT") or os.getenv("WEBHOOK_PORT", "5001"))
WEBHOOK_BASE_URL: str = os.getenv("WEBHOOK_BASE_URL", "")

# Anthropic Claude API (optional — falls back to regex parsing if not set)
ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")

# Gmail OAuth scopes (read-only mail + full Sheets access)
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]

# Budget alert thresholds (fractions)
BUDGET_ALERT_THRESHOLDS = [0.50, 0.75, 0.90, 1.00]
