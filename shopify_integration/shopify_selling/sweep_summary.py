"""
What one run of the payment sweep did. It shows on the settings, so that a run that did nothing is not silent.
A run that changed something also adds a comment, so that the settings keep a history of the changes.
"""

import frappe
from frappe.utils import now_datetime

SETTINGS = "Shopify Integration Settings"


class SweepSummary:
    def __init__(self, settings_name: str, checked: int):
        self.settings_name = settings_name
        self.checked = checked
        self.known = 0  # orders that Shopify knows
        self.payments = 0
        self.invoiced = 0
        self.invoiced_paid = 0
        self.failed = 0
        self.fetch_failed = False

    def add(self, result: dict | None) -> None:
        """The result of one order. None if its step failed."""
        self.known += 1
        if result is None:
            self.failed += 1
            return
        self.payments += result["payments"]
        self.invoiced += result["invoiced"]

    @property
    def changed(self) -> bool:
        return bool(self.payments or self.invoiced or self.invoiced_paid)

    def save(self) -> None:
        text = self.get_text()
        frappe.db.set_value(
            SETTINGS,
            self.settings_name,
            {"last_payment_sweep": now_datetime(), "payment_sweep_result": text},
            update_modified=False,
        )
        if self.changed:
            frappe.get_doc(
                {
                    "doctype": "Comment",
                    "comment_type": "Info",
                    "reference_doctype": SETTINGS,
                    "reference_name": self.settings_name,
                    "content": text,
                }
            ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def get_text(self) -> str:
        if self.fetch_failed:
            return f"Payment sweep: Shopify did not give the payments of {self.checked} orders. See the Error Log."
        return (
            f"Payment sweep: checked {self.checked} unpaid orders, Shopify knew {self.known}. "
            f"Made {self.payments} Payment Entries. Invoiced and closed {self.invoiced} old orders. "
            f"Invoiced {self.invoiced_paid} paid orders. "
            f"{self.failed} orders failed."
        )
