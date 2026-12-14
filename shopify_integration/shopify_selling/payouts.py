"""
Get the Shopify Payments payouts into Shopify Payout documents. Used when Sync Payouts is selected.

Each run gets the payouts issued on or after Payouts From. A payout that has no document yet is saved
with its transactions, whatever its status. A payout saved as Deposited, Failed or Canceled does not change,
so it is not asked for again. A Scheduled payout gets new transactions until it is paid, so it is read
again on each run.

After the payouts, each Deposited payout with no Journal Entry gets one. See payout_journal.py.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from .alerts import OrderError, report_failure
from .client import shopify_session
from .payout_data import get_payout_pages, get_payout_values, get_transaction_rows, get_transactions
from .payout_journal import DEPOSITED, make_journal_entry, set_journal_lines

SETTINGS = "Shopify Integration Settings"
PAYOUT = "Shopify Payout"
FINAL_STATUSES = (DEPOSITED, "Failed", "Canceled")


def payout_sync_job() -> None:
    """Scheduled job. Queue a payout sync for each shop that syncs payouts."""
    for name in frappe.get_all(SETTINGS, {"enabled": 1, "sync_payouts": 1}, pluck="name"):
        enqueue_sync(name)


@frappe.whitelist(methods=["POST"])
def sync_payouts_now(settings_name: str) -> None:
    """The Sync Payouts Now button."""
    frappe.has_permission(SETTINGS, "write", settings_name, throw=True)
    enabled, sync_payouts = frappe.db.get_value(SETTINGS, settings_name, ["enabled", "sync_payouts"])
    if not (enabled and sync_payouts):
        frappe.throw(_("Select Enabled and Sync Payouts and save, then sync."))

    if not enqueue_sync(settings_name):
        frappe.throw(_("A payout sync of this shop is already queued or running."))


def enqueue_sync(settings_name: str):
    """Queue a payout sync. Returns None if one of this shop is already queued or running."""
    return frappe.enqueue(
        "shopify_integration.shopify_selling.payouts.sync_payouts",
        queue="long",
        timeout=1800,
        job_id=f"shopify_payout_sync::{settings_name}",  # one sync at a time for each shop
        deduplicate=True,
        settings_name=settings_name,
    )


def sync_payouts(settings_name: str) -> None:
    settings = frappe.get_doc(SETTINGS, settings_name)
    sync = PayoutSync(settings)
    sync.run()
    sync.save()


class PayoutSync:
    def __init__(self, settings):
        self.settings = settings
        self.statuses = dict(
            frappe.get_all(PAYOUT, {"shop": settings.name}, ["name", "status"], as_list=True)
        )
        self.found = 0
        self.saved = 0
        self.failed = 0
        self.journals = 0
        self.journal_failures = 0
        self.stopped = False

    def run(self) -> None:
        try:
            with shopify_session(self.settings):
                for nodes in get_payout_pages(self.settings.payouts_from):
                    for node in nodes:
                        self.sync_payout(node)
        except Exception as e:  # noqa: BLE001 - reported to the user, not raised
            self.stopped = True
            self.report(_("payouts not synced"), e)
        self.make_journal_entries()

    def make_journal_entries(self) -> None:
        """Make the Journal Entry of each Deposited payout that has none. A payout that failed before is tried again."""
        if not self.settings.make_payout_journal_entries:
            return
        filters = {"shop": self.settings.name, "status": DEPOSITED, "journal_entry": ["is", "not set"]}
        for name in frappe.get_all(PAYOUT, filters, pluck="name", order_by="issued_at asc"):
            doc = frappe.get_doc(PAYOUT, name)
            frappe.db.savepoint("payout_journal")
            try:
                make_journal_entry(self.settings, doc)
                frappe.db.commit()  # nosemgrep - each Journal Entry is made on its own
                self.journals += 1
            except Exception as e:  # noqa: BLE001 - reported to the user, not raised
                frappe.db.rollback(save_point="payout_journal")
                self.journal_failures += 1
                message = str(e) if isinstance(e, OrderError) else frappe.get_traceback()
                frappe.db.set_value(
                    PAYOUT, name, "journal_entry_error", message[:1000], update_modified=False
                )
                self.report(_("no Journal Entry for payout {0}").format(name), e)

    def sync_payout(self, node: dict) -> None:
        self.found += 1
        values = get_payout_values(node)
        if self.statuses.get(values["payout_id"]) in FINAL_STATUSES:
            return  # nothing changes after a payout is final

        frappe.db.savepoint("payout_sync")
        try:
            rows = get_transaction_rows(get_transactions(values["payout_id"]))
            save_payout(self.settings, values, rows)
            frappe.db.commit()  # nosemgrep - each payout is saved on its own
            self.saved += 1
        except Exception as e:  # noqa: BLE001 - reported to the user, not raised
            frappe.db.rollback(save_point="payout_sync")
            self.failed += 1
            self.report(_("payout {0} not synced").format(values["payout_id"]), e)

    def report(self, what: str, error: Exception) -> None:
        message = str(error) if isinstance(error, OrderError) else frappe.get_traceback()
        report_failure(self.settings, f"Shopify {self.settings.name}: {what}", message)
        frappe.db.commit()  # nosemgrep - keep the Error Log

    def save(self) -> None:
        frappe.db.set_value(
            SETTINGS,
            self.settings.name,
            {"last_payout_sync": now_datetime(), "payout_sync_result": self.get_text()},
            update_modified=False,
        )
        frappe.db.commit()  # nosemgrep

    def get_text(self) -> str:
        text = (
            f"Payout sync: found {self.found} payouts since {self.settings.payouts_from}. "
            f"Saved {self.saved}. {self.failed} payouts failed."
        )
        if self.settings.make_payout_journal_entries:
            text += f" Made {self.journals} Journal Entries. {self.journal_failures} failed."
        if self.stopped:
            text += " The sync stopped on an error. See the Error Log."
        return text


def save_payout(settings, values: dict, rows: list[dict]) -> None:
    """Make or update the Shopify Payout of these values. The Transactions table is replaced."""
    if frappe.db.exists(PAYOUT, values["payout_id"]):
        doc = frappe.get_doc(PAYOUT, values["payout_id"])
    else:
        doc = frappe.new_doc(PAYOUT)
    doc.update(values)
    doc.shop = settings.name
    doc.shopify_url = get_admin_url(settings.shop_name, values["payout_id"])
    doc.set("transactions", rows)
    dates = [row["transaction_date"] for row in rows]
    doc.transactions_from = min(dates).date() if dates else None
    doc.transactions_to = max(dates).date() if dates else None
    set_journal_lines(settings, doc)
    doc.flags.ignore_permissions = True  # the sync saves; users only read
    doc.save()


def get_admin_url(shop_name: str, payout_id: str) -> str:
    store = shop_name.removesuffix(".myshopify.com")
    return f"https://admin.shopify.com/store/{store}/payments/payouts/{payout_id}"
