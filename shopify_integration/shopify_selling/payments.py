"""
Payment Entries for the Shopify payments of a Sales Order. Used when Make Payment Entries is selected.

The Shopify payments are advances: they are paid before the Sales Order is invoiced.
A payment that comes after the invoice is made pays the Sales Invoice.
"""

from datetime import datetime

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.utils import convert_utc_to_system_timezone, flt

from .alerts import OrderError

# An authorization is not a payment until its capture, and a refund is not a payment.
PAID_KINDS = ("SALE", "CAPTURE")


def sync_payment_entries(settings, sales_order: str, data: dict) -> int:
    """Make a Payment Entry for each Shopify payment of the order that has none. A repeat sync adds no copy.

    The Payment Entry is for the Sales Order, or for its Sales Invoice once it has one.
    Returns how many Payment Entries it made.
    """
    payments = get_payments(data)
    if not payments:
        return 0

    made = 0
    customer, company = frappe.db.get_value("Sales Order", sales_order, ["customer", "company"])
    for payment in payments:
        entry_filters = {"reference_no": payment["paymentId"], "party": customer, "company": company}
        if frappe.db.exists("Payment Entry", {**entry_filters, "docstatus": ["!=", 2]}):
            continue

        if frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": 1}):
            make_invoice_payment_entry(settings, sales_order, payment)
        else:
            make_payment_entry(settings, sales_order, payment)
        made += 1
    return made


def cancel_payment_entries(sales_order: str, data: dict) -> None:
    """Cancel the Payment Entries of the Shopify payments of the Sales Order, so that it can be cancelled.

    A Payment Entry stays on the cancelled Sales Order, so sync_payment_entries makes it again for the amended one.
    """
    payment_ids = {payment["paymentId"] for payment in get_payments(data)}
    entries = frappe.get_all(
        "Payment Entry Reference",
        {"reference_doctype": "Sales Order", "reference_name": sales_order, "docstatus": 1},
        pluck="parent",
    )
    for name in set(entries):
        if frappe.db.get_value("Payment Entry", name, "reference_no") in payment_ids:
            frappe.get_doc("Payment Entry", name).cancel()


def get_payments(data: dict) -> list[dict]:
    return [
        payment
        for payment in data.get("transactions") or []
        if payment.get("status") == "SUCCESS"
        and payment.get("kind") in PAID_KINDS
        and payment.get("paymentId")
    ]


def make_payment_entry(settings, sales_order: str, payment: dict) -> None:
    """ERPNext takes no payment for a Closed Sales Order, so a closed one is open while it takes the payment."""
    closed = frappe.db.get_value("Sales Order", sales_order, "status") == "Closed"
    if closed:
        frappe.get_doc("Sales Order", sales_order).update_status("Draft")

    submit_payment_entry(settings, get_payment_entry(dt="Sales Order", dn=sales_order), payment)

    if closed:
        frappe.get_doc("Sales Order", sales_order).update_status("Closed")


def make_invoice_payment_entry(settings, sales_order: str, payment: dict) -> None:
    """Pay the first Sales Invoice of the order that has something left to pay."""
    invoices = frappe.get_all(
        "Sales Invoice Item", {"sales_order": sales_order, "docstatus": 1}, pluck="parent", distinct=True
    )
    unpaid = frappe.get_all(
        "Sales Invoice",
        {"name": ["in", invoices], "outstanding_amount": [">", 0]},
        pluck="name",
        order_by="posting_date, creation",
        limit=1,
    )
    if not unpaid:
        raise OrderError(
            f"Shopify payment {payment['paymentId']} has no Payment Entry, because the Sales Invoices of "
            f"Sales Order {sales_order} have nothing left to pay."
        )
    submit_payment_entry(settings, get_payment_entry(dt="Sales Invoice", dn=unpaid[0]), payment)


def submit_payment_entry(settings, entry, payment: dict) -> None:
    amount = flt(payment["amountSet"]["shopMoney"]["amount"], entry.precision("paid_amount"))
    entry.paid_amount = amount
    entry.received_amount = amount
    # get_payment_entry allocates the whole order, which is not what this payment paid.
    for reference in entry.references:
        reference.allocated_amount = min(amount, reference.outstanding_amount)

    created = datetime.strptime(payment["createdAt"], "%Y-%m-%dT%H:%M:%SZ")  # noqa: DTZ007 - UTC, as the converter wants
    entry.paid_to = get_payment_account(settings, payment.get("gateway"))
    entry.reference_no = payment["paymentId"]
    entry.reference_date = convert_utc_to_system_timezone(created).date()
    entry.cost_center = settings.default_cost_center

    entry.insert(ignore_permissions=True)
    entry.submit()


def get_payment_account(settings, gateway: str | None) -> str:
    """The account of the payment gateway, or the Payment Account when the gateway has none."""
    for row in settings.gateway_accounts:
        if gateway and row.gateway.strip().lower() == gateway.strip().lower():
            return row.account
    return settings.default_payment_account
