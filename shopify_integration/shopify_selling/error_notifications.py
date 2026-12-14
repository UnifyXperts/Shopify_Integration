"""
Mark an Error Log that repeats an earlier one. Used when Notify Once For Each Error is selected.

A Notification on Error Log can then skip the mark with the condition: not doc.custom_skip_notification.
Frappe's safe_eval cannot query the database, so the check is done here, when the Error Log is saved.
"""

import hashlib

import frappe


def mark_repeated_error(doc, method=None) -> None:
    """Hook before the insert of an Error Log. It must never raise: a failure here would hide the error."""
    try:
        if not frappe.get_meta("Error Log").has_field("custom_error_hash"):
            return
        if not frappe.db.exists(
            "Shopify Integration Settings", {"enabled": 1, "skip_duplicate_error_notifications": 1}
        ):
            return

        doc.custom_error_hash = hashlib.md5(f"{doc.method}{doc.error}".encode()).hexdigest()
        doc.custom_skip_notification = int(
            bool(frappe.db.exists("Error Log", {"custom_error_hash": doc.custom_error_hash}))
        )
    except Exception:  # noqa: BLE001
        # Not the Error Log: a new entry would run this hook again.
        frappe.logger("shopify").exception("The Error Log was not checked for a repeat")


def add_error_hash_index() -> None:
    if frappe.get_meta("Error Log").has_field("custom_error_hash"):
        frappe.db.add_index("Error Log", ["custom_error_hash"])
