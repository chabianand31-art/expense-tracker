"""
Pre-flight check — run this once to verify all credentials and integrations work
before launching main.py.

  python setup_check.py
"""
import os
import sys

_OK = "  ✅"
_FAIL = "  ❌"
_WARN = "  ⚠️ "
_errors = []


def ok(msg): print(f"{_OK}  {msg}")
def fail(msg, fatal=True):
    print(f"{_FAIL}  {msg}")
    if fatal:
        _errors.append(msg)
def warn(msg): print(f"{_WARN}  {msg}")


print("\n🔍 Expense Tracker — Setup Check\n" + "─" * 40)

# ── .env ──────────────────────────────────────────────────────────────────────
print("\n[1/5] Environment variables")
if os.path.exists(".env"):
    ok(".env file found")
else:
    warn(".env not found — copy .env.example to .env and fill it in")

try:
    from dotenv import load_dotenv
    load_dotenv()
    ok("python-dotenv loaded")
except ImportError:
    fail("python-dotenv not installed — run: pip install -r requirements.txt")

required_vars = [
    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
    "TWILIO_WHATSAPP_FROM", "MY_WHATSAPP_NUMBER", "MONTHLY_BUDGET",
]
for var in required_vars:
    val = os.getenv(var)
    if val:
        ok(f"{var} = {'*' * min(4, len(val))}…")
    else:
        fail(f"{var} is not set")

if not os.getenv("SPREADSHEET_ID"):
    warn("SPREADSHEET_ID not set — a new sheet will be created on first run")
if not os.getenv("WEBHOOK_BASE_URL"):
    warn("WEBHOOK_BASE_URL not set — Twilio cannot reach your webhook (set after ngrok/deploy)")

# ── Google credentials ────────────────────────────────────────────────────────
print("\n[2/5] Google credentials")
creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials/credentials.json")
token_path = os.getenv("GOOGLE_TOKEN_PATH", "credentials/token.json")

if os.path.exists(creds_path):
    ok(f"credentials.json found at {creds_path}")
else:
    fail(
        f"credentials.json not found at '{creds_path}'.\n"
        "  → Go to console.cloud.google.com → APIs & Services → Credentials\n"
        "  → Create OAuth 2.0 Client ID (Desktop app) → Download JSON → save as credentials/credentials.json\n"
        "  → Enable Gmail API + Google Sheets API in the same project"
    )

if os.path.exists(token_path):
    ok(f"OAuth token cached at {token_path}")
else:
    warn(f"No token.json yet — a browser will open on first run of main.py to authorize")

# ── Gmail API ─────────────────────────────────────────────────────────────────
print("\n[3/5] Gmail API connection")
if not _errors and os.path.exists(creds_path) and os.path.exists(token_path):
    try:
        import config
        from gmail_monitor import get_gmail_service
        svc = get_gmail_service()
        profile = svc.users().getProfile(userId="me").execute()
        ok(f"Gmail connected as {profile.get('emailAddress')}")
    except Exception as e:
        fail(f"Gmail API error: {e}")
else:
    warn("Skipping Gmail test (missing credentials or earlier errors)")

# ── Twilio WhatsApp ───────────────────────────────────────────────────────────
print("\n[4/5] Twilio WhatsApp")
try:
    from twilio.rest import Client
    import config as cfg
    client = Client(cfg.TWILIO_ACCOUNT_SID, cfg.TWILIO_AUTH_TOKEN)
    account = client.api.accounts(cfg.TWILIO_ACCOUNT_SID).fetch()
    ok(f"Twilio account: {account.friendly_name} ({account.status})")
    ok(f"From: {cfg.TWILIO_WHATSAPP_FROM}")
    ok(f"To:   {cfg.MY_WHATSAPP_NUMBER}")
except Exception as e:
    fail(f"Twilio error: {e}")

# ── Google Sheets ─────────────────────────────────────────────────────────────
print("\n[5/5] Google Sheets")
if not _errors and os.path.exists(token_path):
    try:
        import config as cfg2
        from sheets_manager import _get_gspread_client, _get_or_create_spreadsheet, _ensure_sheets
        gc = _get_gspread_client()
        sh = _get_or_create_spreadsheet(gc)
        txn_ws, sum_ws = _ensure_sheets(sh)
        ok(f"Spreadsheet: '{sh.title}'")
        ok(f"  → Transactions sheet: {txn_ws.row_count} rows")
        ok(f"  → Monthly Summary sheet: {sum_ws.row_count} rows")
        ok(f"  → URL: {sh.url}")
    except Exception as e:
        fail(f"Google Sheets error: {e}")
else:
    warn("Skipping Sheets test (missing token or earlier errors)")

# ── Result ────────────────────────────────────────────────────────────────────
print("\n" + "─" * 40)
if _errors:
    print(f"\n❌ Setup incomplete — {len(_errors)} error(s) found.\n   Fix the issues above and re-run.\n")
    sys.exit(1)
else:
    print("\n✅ All checks passed! Run the tracker with:\n\n   python main.py\n")
