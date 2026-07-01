"""Parse credit-card transaction emails from major Indian banks + generic patterns."""
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Transaction:
    amount: float
    merchant: str
    bank: str
    card_last4: str
    date: str                          # ISO date string
    raw_subject: str = ""
    raw_snippet: str = ""
    suggested_category: str = ""       # "Leisure" | "Necessity" | "" (from AI)
    category_reason: str = ""          # short phrase explaining the suggestion
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "amount": self.amount,
            "merchant": self.merchant,
            "bank": self.bank,
            "card_last4": self.card_last4,
            "date": self.date,
            "raw_subject": self.raw_subject,
            "suggested_category": self.suggested_category,
            "category_reason": self.category_reason,
        }


# ── Bank-specific regex patterns ──────────────────────────────────────────────
#
# Each pattern must yield named groups: amount, merchant (optional), card (optional)

_PATTERNS: list[dict] = [
    # HDFC new: "You made a transaction of Rs. 1019.00 at RAZ*Swiggy on 28-06-2026"
    {
        "bank": "HDFC",
        "regex": re.compile(
            r"(?:you\s+made\s+a\s+transaction|transaction)\s+of\s+Rs\.?\s*([\d,]+(?:\.\d{1,2})?)"
            r"\s+at\s+([\w\s\*\&\'\-\.\/]+?)\s+on\s+\d{2}-\d{2}-\d{4}",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "merchant": 2, "card": None},
    },
    # HDFC: "Rs.500.00 has been debited from your HDFC Bank Credit Card ending XXXX on merchant ABC"
    {
        "bank": "HDFC",
        "regex": re.compile(
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+(?:has been (?:debited|used)|spent)\s+"
            r"(?:from|for|on|at)\s+(?:your\s+)?(?:HDFC\s+)?(?:Bank\s+)?(?:Credit\s+Card\s+)?(?:ending\s+(\d{4})\s+)?(?:at\s+|for\s+|on\s+)?([\w\s\*\&\'\-\.\/]{3,40})(?:\s+on\s+|\.?\s*$)",
            re.IGNORECASE,
        ),
    },
    # HDFC alt: "Your HDFC Bank Credit Card XX1234 has been used for Rs 500 at Amazon"
    {
        "bank": "HDFC",
        "regex": re.compile(
            r"HDFC\s+Bank\s+Credit\s+Card\s+(?:XX)?(\d{4})\s+has\s+been\s+used\s+for\s+"
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+at\s+([\w\s\*\&\'\-\.\/]{3,40})(?:\s+on|\.|$)",
            re.IGNORECASE,
        ),
        "group_map": {"card": 1, "amount": 2, "merchant": 3},
    },
    # ICICI: "transaction of Rs.500.00 has been done at Amazon on your ICICI Bank Credit Card ending 1234"
    {
        "bank": "ICICI",
        "regex": re.compile(
            r"transaction\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+has\s+been\s+done\s+at\s+"
            r"(.+?)\s+on\s+your\s+ICICI\s+Bank\s+Credit\s+Card\s+ending\s+(\d{4})",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "merchant": 2, "card": 3},
    },
    # Axis: "INR 500.00 spent on Axis Bank Credit Card XX1234 at Amazon"
    {
        "bank": "Axis",
        "regex": re.compile(
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+spent\s+on\s+(?:your\s+)?Axis\s+Bank\s+"
            r"(?:Credit\s+Card\s+)?(?:XX)?(\d{4})\s+at\s+(.+?)(?:\s+on|\.|$)",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "card": 2, "merchant": 3},
    },
    # Kotak: "transaction of INR 500 done on Kotak Card XX1234 at Amazon"
    {
        "bank": "Kotak",
        "regex": re.compile(
            r"transaction\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+done\s+on\s+"
            r"Kotak\s+(?:Bank\s+)?(?:Credit\s+)?Card\s+(?:XX)?(\d{4})\s+at\s+(.+?)(?:\s+on|\.|$)",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "card": 2, "merchant": 3},
    },
    # SBI: "Rs.500.00 was spent at Amazon using your SBI Card ending 1234"
    {
        "bank": "SBI",
        "regex": re.compile(
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+was\s+spent\s+at\s+(.+?)\s+using\s+your\s+"
            r"SBI\s+Card\s+(?:ending\s+)?(\d{4})",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "merchant": 2, "card": 3},
    },
    # AMEX: "A charge of INR 500 was made to your American Express Card ending 1234 at Amazon"
    {
        "bank": "AMEX",
        "regex": re.compile(
            r"charge\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+was\s+made\s+to\s+your\s+"
            r"American\s+Express\s+Card\s+ending\s+(\d{4})\s+at\s+(.+?)(?:\s+on|\.|$)",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "card": 2, "merchant": 3},
    },
    # RBL: "INR 500 debited from your RBL Bank Credit Card XX1234 at Amazon"
    {
        "bank": "RBL",
        "regex": re.compile(
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s+debited\s+from\s+your\s+RBL\s+Bank\s+"
            r"Credit\s+Card\s+(?:XX)?(\d{4})\s+at\s+(.+?)(?:\s+on|\.|$)",
            re.IGNORECASE,
        ),
        "group_map": {"amount": 1, "card": 2, "merchant": 3},
    },
]

# Generic fallback pattern — catches any email mentioning an INR/Rs amount + merchant-like context
_GENERIC = re.compile(
    r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)"
    r"(?:.*?(?:at|@|merchant|store)\s+([\w\s\*\&\'\-\.\/]{3,40}))?",
    re.IGNORECASE | re.DOTALL,
)

# Extract card last 4 from subject line: "ending in 0310" or "ending 0310" or "XX0310"
_CARD_FROM_SUBJECT = re.compile(r"(?:ending\s+(?:in\s+)?|XX)(\d{4})", re.IGNORECASE)

# Keywords that must appear in subject/snippet for an email to be considered a transaction alert
_TRANSACTION_KEYWORDS = re.compile(
    r"\b(transaction|debit(?:ed)?|spent|purchase|payment|charged?|credit\s+card\s+alert"
    r"|has been used|has been debited|alert\s+notification)\b",
    re.IGNORECASE,
)


def _clean_amount(s: str) -> float:
    return float(s.replace(",", ""))


def _extract_with_pattern(text: str, pattern_def: dict) -> Optional[dict]:
    rx: re.Pattern = pattern_def["regex"]
    gmap: dict = pattern_def.get("group_map", {"amount": 1, "merchant": 3, "card": 2})
    m = rx.search(text)
    if not m:
        return None
    try:
        amount = _clean_amount(m.group(gmap.get("amount", 1)))
    except (IndexError, AttributeError, ValueError):
        return None
    merchant = ""
    card = "XXXX"
    try:
        merchant_grp = gmap.get("merchant")
        if merchant_grp:
            merchant = (m.group(merchant_grp) or "").strip().rstrip(".,;")
    except IndexError:
        pass
    try:
        card_grp = gmap.get("card")
        if card_grp is not None:
            card = (m.group(card_grp) or "XXXX").strip()[-4:]
    except IndexError:
        pass
    return {"amount": amount, "merchant": merchant or "Unknown", "card": card}


def looks_like_transaction_email(subject: str, snippet: str) -> bool:
    combined = f"{subject} {snippet}"
    return bool(_TRANSACTION_KEYWORDS.search(combined))


def parse_transaction(
    subject: str,
    snippet: str,
    email_id: str = "",
    received_date: Optional[datetime] = None,
) -> Optional[Transaction]:
    """Try each bank pattern, then fall back to generic. Returns None if no transaction found."""
    combined = f"{subject} {snippet}"
    date_str = (received_date or datetime.now()).strftime("%Y-%m-%d")

    # Try to extract card last 4 from subject line as fallback
    card_from_subject = "XXXX"
    m_card = _CARD_FROM_SUBJECT.search(subject)
    if m_card:
        card_from_subject = m_card.group(1)

    for pdef in _PATTERNS:
        result = _extract_with_pattern(combined, pdef)
        if result and result["amount"] > 0:
            # Use card from subject if pattern didn't find one
            card = result["card"] if result["card"] != "XXXX" else card_from_subject
            return Transaction(
                amount=result["amount"],
                merchant=result["merchant"],
                bank=pdef["bank"],
                card_last4=card,
                date=date_str,
                raw_subject=subject,
                raw_snippet=snippet[:200],
            )

    # Generic fallback — only if obvious transaction keywords present
    if not looks_like_transaction_email(subject, snippet):
        return None

    m = _GENERIC.search(combined)
    if m:
        try:
            amount = _clean_amount(m.group(1))
            if amount <= 0:
                return None
            merchant = (m.group(2) or "Unknown").strip().rstrip(".,;") if m.lastindex >= 2 else "Unknown"
            return Transaction(
                amount=amount,
                merchant=merchant,
                bank="Unknown",
                card_last4="XXXX",
                date=date_str,
                raw_subject=subject,
                raw_snippet=snippet[:200],
            )
        except (ValueError, AttributeError):
            pass

    return None
