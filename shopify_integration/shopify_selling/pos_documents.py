"""
The Delivery Note, or the Sales Invoice, of a Shopify POS order. The settings choose which.

Shopify POS puts the Serial No of a sold item in a custom attribute of the order line, as "SN".
The document takes each serialized item from the warehouse where its Serial No is.
"""

import frappe
from erpnext.selling.doctype.sales_order.sales_order import (
    make_delivery_note,
    make_sales_invoice,
)
from frappe.utils import cint

from .alerts import OrderError, report_failure

SERIAL_ATTRIBUTES = ("SN", "SERIAL NUMBER", "SERIAL NO")


def create_delivery_note(sales_order: str, data: dict) -> str | None:
    """Make and submit the Delivery Note of a POS Sales Order. Returns None if the order has one."""
    if frappe.db.exists("Delivery Note Item", {"against_sales_order": sales_order, "docstatus": ["!=", 2]}):
        return None

    note = make_delivery_note(sales_order)
    apply_serials(note.items, sales_order, data, "Delivery Note")
    note.insert(ignore_permissions=True)
    note.submit()
    return note.name


def create_sales_invoice(settings, sales_order: str, data: dict) -> str | None:
    """Make and submit the Sales Invoice of a POS Sales Order, with stock. Returns None if it has one.

    The Payment Entries of the order, if any, are taken as advances.
    """
    if frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": ["!=", 2]}):
        return None

    invoice = make_sales_invoice(sales_order)
    invoice.update_stock = 1
    apply_serials(invoice.items, sales_order, data, "Sales Invoice")
    invoice.set_advances()  # ERPNext does this only when the customer allocates advances automatically
    invoice.insert(ignore_permissions=True)
    invoice.submit()

    if invoice.grand_total > 0 and not invoice.advances:
        report_failure(
            settings,
            f"Shopify {data['name']}: Sales Invoice not paid",
            f"Sales Invoice {invoice.name} of Sales Order {sales_order} has no advance to pay it. "
            "The order may have no Payment Entry. Select Make Payment Entries in the settings.",
            "Sales Invoice",
            invoice.name,
        )
    return invoice.name


def apply_serials(rows, sales_order: str, data: dict, document: str) -> None:
    """Set the Serial Nos on the rows of the document. Raise an error that lists what is wrong."""
    serials = get_serials(data)
    line_ids = dict(
        frappe.get_all(
            "Sales Order Item", {"parent": sales_order}, ["name", "custom_shopify_line_item_id"], as_list=True
        )
    )

    problems = []
    for row, row_serials in share_serials(rows, line_ids, serials):
        problems += set_serials(row, row_serials)

    if problems:
        raise OrderError(
            f"Fix these Serial Nos in ERPNext. The sync tries again, or make the {document} by hand from "
            f"Sales Order {sales_order}.\n- " + "\n- ".join(problems)
        )


def share_serials(rows, line_ids: dict[str, str], serials: dict[str, list[str]]) -> list[tuple]:
    """The Serial Nos of each row, as [(row, serials)].

    A line can have two rows when its discounts are on the items. Each row takes the Serial Nos for its
    quantity, in order, and the last row of the line takes the rest. A line with one row takes them all.
    """
    rows_left = {}
    for row in rows:
        line = line_ids.get(row.so_detail)
        rows_left[line] = rows_left.get(line, 0) + 1

    left = {line: list(values) for line, values in serials.items()}
    shared = []
    for row in rows:
        line = line_ids.get(row.so_detail)
        rows_left[line] -= 1
        available = left.get(line, [])
        taken = available if rows_left[line] == 0 else available[: cint(row.qty)]
        left[line] = available[len(taken) :]
        shared.append((row, taken))
    return shared


def get_serials(data: dict) -> dict[str, list[str]]:
    """The Serial Nos of each Shopify line, by line item ID."""
    serials = {}
    for edge in data["lineItems"]["edges"]:
        line = edge["node"]
        for attribute in line["customAttributes"]:
            if (attribute["key"] or "").strip().upper() in SERIAL_ATTRIBUTES:
                # More than one unit of a line comes as "SN1, SN2".
                values = (attribute["value"] or "").split(",")
                serials[line["id"]] = [value.strip() for value in values if value.strip()]
    return serials


def set_serials(row, serials: list[str]) -> list[str]:
    """Set the Serial Nos and their warehouse on a Delivery Note row. Returns what is wrong, if anything."""
    if not frappe.db.get_value("Item", row.item_code, "has_serial_no"):
        return []

    qty = cint(row.qty)
    if len(serials) != qty:
        return [f"{row.item_code}: {qty} needed, but Shopify has {len(serials)} Serial Nos on the line"]

    found = {
        serial.name: serial
        for serial in frappe.get_all(
            "Serial No",
            filters={"name": ["in", serials]},
            fields=["name", "item_code", "status", "warehouse"],
        )
    }
    problems = [
        f"{row.item_code}: Serial No {serial} is not in ERPNext" for serial in serials if serial not in found
    ]
    for serial in found.values():
        if serial.item_code != row.item_code:
            problems.append(f"{row.item_code}: Serial No {serial.name} is of item {serial.item_code}")
        elif serial.status != "Active":
            problems.append(f"{row.item_code}: Serial No {serial.name} is {serial.status}, not Active")
    warehouses = {serial.warehouse for serial in found.values()}
    if len(warehouses) > 1:
        problems.append(
            f"{row.item_code}: the Serial Nos are in many warehouses: {', '.join(map(str, warehouses))}"  # nosemgrep
        )

    if not problems:
        row.warehouse = warehouses.pop()
        row.use_serial_batch_fields = 1
        row.serial_no = "\n".join(serials)
    return problems
