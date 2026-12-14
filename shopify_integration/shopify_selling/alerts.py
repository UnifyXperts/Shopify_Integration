"""
Failures of the Shopify sync: written to the Error Log and emailed to the Error Alert Email.
"""

import frappe
from frappe.utils import escape_html


class OrderError(Exception):
    """The order cannot be imported. The message tells the user what to fix."""


def report_failure(
    settings,
    title: str,
    message: str,
    reference_doctype: str | None = None,
    reference_name: str | None = None,
) -> None:
    """Log the failure and email it. A failure that was already reported is not reported again.

    A sync repeats every few minutes, so the same failure comes back until a user fixes it.
    The title must be one line of at most 140 characters, because the Error Log keeps it as the method.
    """
    if frappe.db.exists("Error Log", {"method": title, "error": message}):
        return

    frappe.log_error(
        title=title, message=message, reference_doctype=reference_doctype, reference_name=reference_name
    )
    if settings.error_alert_email:
        send_alert(settings.error_alert_email, title, message, reference_doctype, reference_name)


def send_alert(recipient: str, title: str, message: str, reference_doctype, reference_name) -> None:
    try:
        frappe.sendmail(
            recipients=[recipient],
            subject=title,
            message=f"<pre>{escape_html(message)}</pre>",
            reference_doctype=reference_doctype,
            reference_name=reference_name,
        )
    except Exception:  # noqa: BLE001 - a broken email setup must not stop the sync
        frappe.log_error(title="Shopify: error alert email not sent")
