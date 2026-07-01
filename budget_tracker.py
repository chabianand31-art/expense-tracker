"""Budget monitoring — checks thresholds after each transaction and fires alerts."""
import logging
from datetime import datetime

import config
import state_manager
import whatsapp_notifier

logger = logging.getLogger(__name__)


def check_and_alert(totals: dict) -> None:
    """
    Given fresh monthly totals, send a WhatsApp alert if any budget threshold
    has been crossed for the first time this month.
    """
    month = totals["month"]
    total = totals["total"]
    budget = totals["budget"]

    if budget <= 0:
        return

    fraction_used = total / budget

    for threshold in sorted(config.BUDGET_ALERT_THRESHOLDS):
        if fraction_used >= threshold and not state_manager.has_alerted(month, threshold):
            whatsapp_notifier.send_budget_alert(month, total, budget, threshold)
            state_manager.mark_alerted(month, threshold)
            logger.info(
                "Budget alert fired: %.0f%% of ₹%.2f used in %s",
                threshold * 100, budget, month,
            )


def should_send_monthly_summary() -> bool:
    """Return True on the last day of the month at or after 20:00."""
    now = datetime.now()
    import calendar
    last_day = calendar.monthrange(now.year, now.month)[1]
    return now.day == last_day and now.hour >= 20


def maybe_send_monthly_summary(totals: dict) -> None:
    """Send the monthly summary once on the last day of the month."""
    if not should_send_monthly_summary():
        return
    month = totals["month"]
    # Use a special threshold of 2.0 as sentinel for "monthly summary sent"
    sentinel = 2.0
    if state_manager.has_alerted(month, sentinel):
        return
    whatsapp_notifier.send_monthly_summary(
        month=month,
        total=totals["total"],
        leisure=totals["leisure"],
        necessity=totals["necessity"],
        budget=totals["budget"],
    )
    state_manager.mark_alerted(month, sentinel)
    logger.info("Monthly summary sent for %s", month)
