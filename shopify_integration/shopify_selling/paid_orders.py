"""
A Sales Invoice for a Shopify order that is fully paid. Used when Invoice Paid Orders is selected.

The order sync and the payment sweep call this after they make the Payment Entries.
So an order that is paid when it is imported, and an order that is paid later, get the same invoice.
The invoice does not update stock. The Delivery Note moves the stock.
"""

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

from .alerts import OrderError
from .old_orders import is_old_order


def invoice_paid_order(settings, sales_order: str, data: dict) -> str | None:
    """Make and submit the Sales Invoice of the order. Returns None if the order gets no invoice from this."""
    if not (settings.invoice_paid_orders and data["fullyPaid"]) or has_invoice(sales_order):
        return None
    if frappe.db.get_value("Sales Order", sales_order, "docstatus") != 1:
        return None
    if settings.invoice_old_orders and is_old_order(settings, sales_order):
        return None  # the payment sweep invoices and closes an old order

    invoice = make_sales_invoice(sales_order)
    invoice.update_stock = 0
    invoice.set_advances()  # ERPNext does this only when the customer allocates advances automatically
    invoice.insert(ignore_permissions=True)
    invoice.submit()
    if invoice.outstanding_amount > 0:
        raise OrderError(
            f"Sales Invoice {invoice.name} of Sales Order {sales_order} is not fully paid by its Payment Entries."
        )
    return invoice.name


def has_invoice(sales_order: str) -> bool:
    return bool(frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": ["!=", 2]}))
