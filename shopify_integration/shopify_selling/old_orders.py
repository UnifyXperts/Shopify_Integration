"""
Invoice and close the old orders that are paid and fulfilled. Used when Invoice and Close Old Orders is selected.

An old order is one dated up to the date in the settings. The stock of these orders is not in ERPNext,
so the Sales Invoice does not update stock. A new order is left to the Delivery Note, which moves the stock.
"""

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
from frappe.utils import getdate

from .alerts import OrderError

NOTHING_TO_DO = "nothing to do"
WAITING = "waiting for the fulfillment"
INVOICED = "invoiced and closed"


def close_old_order(settings, sales_order: str, data: dict) -> str:
    """Invoice and close the order if it is old, paid and fulfilled. Returns what it did."""
    if not is_old_order(settings, sales_order) or has_invoice_or_delivery(sales_order):
        return NOTHING_TO_DO

    if data.get("displayFulfillmentStatus") != "FULFILLED":
        return WAITING

    invoice_and_close(sales_order)
    return INVOICED


def is_old_order(settings, sales_order: str) -> bool:
    if not (settings.invoice_old_orders and settings.old_orders_until):
        return False
    order_date = frappe.db.get_value("Sales Order", sales_order, "transaction_date")
    return getdate(order_date) <= getdate(settings.old_orders_until)


def has_invoice_or_delivery(sales_order: str) -> bool:
    return bool(
        frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": 1})
        or frappe.db.exists("Delivery Note Item", {"against_sales_order": sales_order, "docstatus": 1})
    )


def invoice_and_close(sales_order: str) -> None:
    order = frappe.get_doc("Sales Order", sales_order)
    if order.status == "Closed":
        order.update_status("Draft")  # ERPNext does not invoice a Closed order

    invoice = make_sales_invoice(sales_order)
    invoice.update_stock = 0
    invoice.set_posting_time = 1
    invoice.posting_date = order.transaction_date
    invoice.due_date = order.transaction_date
    invoice.set_advances()
    invoice.insert(ignore_permissions=True)
    invoice.submit()
    if invoice.outstanding_amount > 0:
        raise OrderError(
            f"Sales Invoice {invoice.name} of Sales Order {sales_order} is not fully paid by its Payment Entries."
        )

    frappe.get_doc("Sales Order", sales_order).update_status("Closed")
