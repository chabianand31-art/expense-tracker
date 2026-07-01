"""Google Sheets integration — uses Sheets API v4 directly (same auth as Gmail)."""
import logging
import os
from datetime import datetime
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import config

logger = logging.getLogger(__name__)

TXN_HEADERS = ["Date", "Time", "Amount (₹)", "Merchant", "Bank", "Card Last 4", "Category", "Month"]
SUMMARY_HEADERS = ["Month", "Total Spend (₹)", "Leisure (₹)", "Necessity (₹)",
                   "Uncategorized (₹)", "Budget (₹)", "% Used", "Remaining (₹)"]


def _get_service():
    token_path = config.GOOGLE_TOKEN_PATH
    if not os.path.exists(token_path):
        raise FileNotFoundError(f"OAuth token not found at '{token_path}'.")
    creds = Credentials.from_authorized_user_file(token_path, config.GOOGLE_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("sheets", "v4", credentials=creds)


def _get_or_create_spreadsheet(service) -> str:
    if config.SPREADSHEET_ID:
        return config.SPREADSHEET_ID

    spreadsheet = service.spreadsheets().create(body={
        "properties": {"title": "Expense Tracker — Personal"},
        "sheets": [
            {"properties": {"title": "Transactions"}},
            {"properties": {"title": "Monthly Summary"}},
        ]
    }).execute()

    sid = spreadsheet["spreadsheetId"]
    url = f"https://docs.google.com/spreadsheets/d/{sid}"
    logger.info("Created spreadsheet: %s", url)
    print(f"\n✅ Google Sheet created!\n   SPREADSHEET_ID={sid}\n   URL: {url}\n")

    # Auto-save to .env
    env_path = ".env"
    if os.path.exists(env_path):
        with open(env_path, "r") as f:
            content = f.read()
        with open(env_path, "w") as f:
            f.write(content.replace("SPREADSHEET_ID=", f"SPREADSHEET_ID={sid}", 1))
        # Update in-memory config too
        import config as _c
        _c.SPREADSHEET_ID = sid

    return sid


def _ensure_sheets(service, sid: str) -> None:
    """Create Transactions and Monthly Summary sheets + headers if missing."""
    meta = service.spreadsheets().get(spreadsheetId=sid).execute()
    existing = {s["properties"]["title"] for s in meta.get("sheets", [])}

    reqs = []
    if "Transactions" not in existing:
        reqs.append({"addSheet": {"properties": {"title": "Transactions"}}})
    if "Monthly Summary" not in existing:
        reqs.append({"addSheet": {"properties": {"title": "Monthly Summary"}}})
    if reqs:
        service.spreadsheets().batchUpdate(spreadsheetId=sid, body={"requests": reqs}).execute()

    # Seed headers if rows are empty
    result = service.spreadsheets().values().batchGet(
        spreadsheetId=sid,
        ranges=["Transactions!A1:H1", "Monthly Summary!A1:H1"]
    ).execute()

    ranges = result.get("valueRanges", [{}, {}])
    if not ranges[0].get("values"):
        service.spreadsheets().values().update(
            spreadsheetId=sid, range="Transactions!A1:H1",
            valueInputOption="USER_ENTERED", body={"values": [TXN_HEADERS]}
        ).execute()
    if not (len(ranges) > 1 and ranges[1].get("values")):
        service.spreadsheets().values().update(
            spreadsheetId=sid, range="Monthly Summary!A1:H1",
            valueInputOption="USER_ENTERED", body={"values": [SUMMARY_HEADERS]}
        ).execute()


def append_transaction(txn, category: str = "") -> None:
    try:
        svc = _get_service()
        sid = _get_or_create_spreadsheet(svc)
        _ensure_sheets(svc, sid)

        now = datetime.now()
        row = [txn.date, now.strftime("%H:%M"), txn.amount, txn.merchant,
               txn.bank, txn.card_last4, category, now.strftime("%Y-%m")]

        svc.spreadsheets().values().append(
            spreadsheetId=sid, range="Transactions!A:H",
            valueInputOption="RAW", insertDataOption="INSERT_ROWS",
            body={"values": [row]}
        ).execute()
        logger.info("Appended: ₹%.2f at %s [%s]", txn.amount, txn.merchant, category)
    except Exception as e:
        logger.error("Failed to append transaction: %s", e)


def update_transaction_category(txn, category: str) -> bool:
    try:
        svc = _get_service()
        sid = _get_or_create_spreadsheet(svc)
        _ensure_sheets(svc, sid)

        result = svc.spreadsheets().values().get(
            spreadsheetId=sid, range="Transactions!A:H"
        ).execute()
        rows = result.get("values", [])

        for i in range(len(rows) - 1, 0, -1):
            row = rows[i]
            try:
                row_amount = float(str(row[2]).replace(",", "")) if len(row) > 2 else 0
            except ValueError:
                continue
            row_merchant = row[3] if len(row) > 3 else ""
            row_category = row[6] if len(row) > 6 else ""

            if (abs(row_amount - txn.amount) < 0.01
                    and row_merchant.lower() == txn.merchant.lower()
                    and not row_category):
                svc.spreadsheets().values().update(
                    spreadsheetId=sid, range=f"Transactions!G{i + 1}",
                    valueInputOption="USER_ENTERED", body={"values": [[category]]}
                ).execute()
                logger.info("Categorized row %d → %s", i + 1, category)
                _update_monthly_summary(svc, sid)
                return True

        append_transaction(txn, category)
        _update_monthly_summary(svc, sid)
        return True
    except Exception as e:
        logger.error("Failed to update category: %s", e)
        return False


def _update_monthly_summary(svc, sid: str) -> None:
    try:
        month = datetime.now().strftime("%Y-%m")
        rows = svc.spreadsheets().values().get(
            spreadsheetId=sid, range="Transactions!A:H"
        ).execute().get("values", [])[1:]

        leisure = necessity = uncategorized = 0.0
        for row in rows:
            if len(row) >= 8 and row[7] == month:
                try:
                    amt = float(str(row[2]).replace(",", ""))
                except ValueError:
                    continue
                cat = row[6] if len(row) > 6 else ""
                if cat == "Leisure":
                    leisure += amt
                elif cat == "Necessity":
                    necessity += amt
                else:
                    uncategorized += amt

        total = leisure + necessity + uncategorized
        pct = round(total / config.MONTHLY_BUDGET * 100, 1) if config.MONTHLY_BUDGET else 0
        remaining = max(0.0, config.MONTHLY_BUDGET - total)
        summary_row = [month, round(total, 2), round(leisure, 2), round(necessity, 2),
                       round(uncategorized, 2), config.MONTHLY_BUDGET, pct, round(remaining, 2)]

        sum_rows = svc.spreadsheets().values().get(
            spreadsheetId=sid, range="Monthly Summary!A:H"
        ).execute().get("values", [])

        for i, row in enumerate(sum_rows[1:], start=2):
            if row and row[0] == month:
                svc.spreadsheets().values().update(
                    spreadsheetId=sid, range=f"Monthly Summary!A{i}:H{i}",
                    valueInputOption="USER_ENTERED", body={"values": [summary_row]}
                ).execute()
                return

        svc.spreadsheets().values().append(
            spreadsheetId=sid, range="Monthly Summary!A:H",
            valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
            body={"values": [summary_row]}
        ).execute()
    except Exception as e:
        logger.error("Failed to update monthly summary: %s", e)


def get_monthly_totals(month: Optional[str] = None) -> dict:
    month = month or datetime.now().strftime("%Y-%m")
    try:
        svc = _get_service()
        sid = _get_or_create_spreadsheet(svc)
        _ensure_sheets(svc, sid)

        rows = svc.spreadsheets().values().get(
            spreadsheetId=sid, range="Transactions!A:H"
        ).execute().get("values", [])[1:]

        leisure = necessity = uncategorized = 0.0
        for row in rows:
            if len(row) >= 8 and row[7] == month:
                try:
                    amt = float(str(row[2]).replace(",", ""))
                except ValueError:
                    continue
                cat = row[6] if len(row) > 6 else ""
                if cat == "Leisure":
                    leisure += amt
                elif cat == "Necessity":
                    necessity += amt
                else:
                    uncategorized += amt

        return {"month": month, "leisure": leisure, "necessity": necessity,
                "uncategorized": uncategorized,
                "total": leisure + necessity + uncategorized,
                "budget": config.MONTHLY_BUDGET}
    except Exception as e:
        logger.error("Failed to fetch monthly totals: %s", e)
        return {"month": month, "leisure": 0, "necessity": 0, "uncategorized": 0,
                "total": 0, "budget": config.MONTHLY_BUDGET}
