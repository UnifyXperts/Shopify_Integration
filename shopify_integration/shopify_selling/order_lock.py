"""
One job at a time writes to the orders of a shop.

The order sync, the payment sweep and the order edit webhook all make Payment Entries and Sales Invoices.
Each one looks for an existing document first, but two jobs at the same moment can both find none.
A job holds the lock for one order at a time, so another job waits at most for that one order.
"""

from collections.abc import Callable

import frappe
from frappe.utils.file_lock import LockTimeoutError
from frappe.utils.synchronization import filelock

from .alerts import report_failure

WAIT_SECONDS = 120


def run_locked(settings, order_name: str, block: Callable[[], None]) -> None:
    """Run the block with the lock of the shop. If the lock stays busy, report it and skip the block.

    The block must commit its own work, so that the next job sees it when the lock is free.
    """
    try:
        with filelock(lock_name(settings.name), timeout=WAIT_SECONDS):
            block()
    except LockTimeoutError:
        report_busy(settings, order_name)


def lock_name(settings_name: str) -> str:
    return f"shopify_orders_{frappe.scrub(settings_name)}"


def report_busy(settings, order_name: str) -> None:
    report_failure(
        settings,
        f"Shopify {order_name}: order skipped",
        f"Shopify order {order_name}: another Shopify job held the orders of this shop for "
        f"{WAIT_SECONDS} seconds. The next run tries again.",
    )
    frappe.db.commit()  # nosemgrep - the report must stay, whatever the job does next
