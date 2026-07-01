"""SQLite-backed state: tracks processed emails and pending WhatsApp categorizations."""
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path("expense_tracker.db")
_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _lock, _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS processed_emails (
                email_id    TEXT PRIMARY KEY,
                processed_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_categorizations (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_phone   TEXT NOT NULL,
                message_sid  TEXT,
                txn_data     TEXT NOT NULL,   -- JSON blob
                created_at   TEXT NOT NULL,
                status       TEXT NOT NULL DEFAULT 'pending'  -- pending | done | timed_out
            );

            CREATE TABLE IF NOT EXISTS alerted_thresholds (
                month        TEXT NOT NULL,   -- YYYY-MM
                threshold    REAL NOT NULL,
                PRIMARY KEY (month, threshold)
            );
        """)


# ── Processed emails ──────────────────────────────────────────────────────────

def is_email_processed(email_id: str) -> bool:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT 1 FROM processed_emails WHERE email_id = ?", (email_id,)
        ).fetchone()
        return row is not None


def mark_email_processed(email_id: str) -> None:
    with _lock, _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO processed_emails (email_id, processed_at) VALUES (?, ?)",
            (email_id, datetime.utcnow().isoformat()),
        )


# ── Pending categorizations ───────────────────────────────────────────────────

def add_pending(user_phone: str, transaction: dict, message_sid: str = "") -> int:
    with _lock, _conn() as c:
        cursor = c.execute(
            """INSERT INTO pending_categorizations
               (user_phone, message_sid, txn_data, created_at, status)
               VALUES (?, ?, ?, ?, 'pending')""",
            (user_phone, message_sid, json.dumps(transaction), datetime.utcnow().isoformat()),
        )
        return cursor.lastrowid


def get_pending(user_phone: str) -> Optional[dict]:
    """Return the oldest un-categorized transaction for this user."""
    with _lock, _conn() as c:
        row = c.execute(
            """SELECT id, txn_data FROM pending_categorizations
               WHERE user_phone = ? AND status = 'pending'
               ORDER BY created_at ASC LIMIT 1""",
            (user_phone,),
        ).fetchone()
        if row:
            return {"id": row["id"], "transaction": json.loads(row["txn_data"])}
        return None


def resolve_pending(pending_id: int) -> None:
    with _lock, _conn() as c:
        c.execute(
            "UPDATE pending_categorizations SET status = 'done' WHERE id = ?",
            (pending_id,),
        )


def count_pending(user_phone: str) -> int:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT COUNT(*) FROM pending_categorizations WHERE user_phone = ? AND status = 'pending'",
            (user_phone,),
        ).fetchone()
        return row[0]


# ── Budget alert dedup ────────────────────────────────────────────────────────

def has_alerted(month: str, threshold: float) -> bool:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT 1 FROM alerted_thresholds WHERE month = ? AND threshold = ?",
            (month, threshold),
        ).fetchone()
        return row is not None


def mark_alerted(month: str, threshold: float) -> None:
    with _lock, _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO alerted_thresholds (month, threshold) VALUES (?, ?)",
            (month, threshold),
        )
