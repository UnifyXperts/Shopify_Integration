"""
A Sales Invoice for each submitted Delivery Note of a Shopify order. Used when Invoice Delivery Notes is selected.
"""

import frappe
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

from .alerts import report_failure

SAVEPOINT = "shopify_invoice"


def on_delivery_note_submit(doc, method=None) -> None:
    """Hook on the submit of a Delivery Note. It queues the invoice after the Delivery Note is saved."""
    if not frappe.db.exists("Shopify Integration Settings", {"enabled": 1, "invoice_delivery_notes": 1}):
        return

    settings_name = get_settings_name(doc)
    if settings_name:
        frappe.enqueue(
            "shopify_integration.shopify_selling.invoicing.create_sales_invoice",
            delivery_note=doc.name,
            settings_name=settings_name,
            enqueue_after_commit=True,
        )


def create_sales_invoice(delivery_note: str, settings_name: str) -> None:
    if frappe.db.exists("Sales Invoice Item", {"delivery_note": delivery_note, "docstatus": ["!=", 2]}):
        return

    if is_billed(delivery_note):
        return  # Invoice Paid Orders made the invoice from the Sales Order

    settings = frappe.get_doc("Shopify Integration Settings", settings_name)
    frappe.db.savepoint(SAVEPOINT)
    try:
        invoice = make_sales_invoice(delivery_note)
        invoice.set_advances()  # ERPNext does this only when the customer allocates advances automatically
        invoice.insert(ignore_permissions=True)
        invoice.submit()
    except Exception:  # noqa: BLE001 - reported to the user, not raised
        frappe.db.rollback(save_point=SAVEPOINT)
        report_failure(
            settings,
            f"Shopify {delivery_note}: Sales Invoice not created",
            frappe.get_traceback(),
            "Delivery Note",
            delivery_note,
        )
    frappe.db.commit()  # nosemgrep


def is_billed(delivery_note: str) -> bool:
    """True if every Sales Order of the Delivery Note is fully billed."""
    orders = frappe.get_all("Delivery Note Item", {"parent": delivery_note}, pluck="against_sales_order")
    orders = [order for order in set(orders) if order]
    return bool(orders) and all(
        frappe.db.get_value("Sales Order", order, "per_billed") >= 100 for order in orders
    )


def get_settings_name(delivery_note) -> str | None:
    """The settings that invoice the Delivery Notes of the Shopify order that this one delivers."""
    orders = {row.against_sales_order for row in delivery_note.items if row.against_sales_order}
    if not orders:
        return None

    order = frappe.db.get_value(
        "Sales Order",
        {"name": ["in", list(orders)], "custom_shopify_order_id_number": ["like", "gid://shopify/Order/%"]},
        ["marketplace", "company"],
        as_dict=True,
    )
    if not order:
        return None

    return frappe.db.get_value(
        "Shopify Integration Settings",
        {
            "enabled": 1,
            "invoice_delivery_notes": 1,
            "marketplace": order.marketplace,
            "company": order.company,
        },
    )
