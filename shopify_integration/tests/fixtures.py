"""Shopify Sales Orders, Delivery Notes and Shipments for tests. They use this site's company."""

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
from frappe.utils import add_days, today

COMPANY = "_Test Shopify Company"
MARKETPLACE = "Shopify"
ITEM = "_Test Shopify Fulfillment Item"
CUSTOMER = "_Test Shopify Customer"


def make_shopify_delivery_note(order_number: int, quantities: dict[int | None, int]):
    """A submitted Delivery Note of a submitted Shopify Sales Order.

    quantities maps a Shopify line item number to its quantity. None as the number makes a row
    without a Shopify line item.
    """
    sales_order = make_sales_order(list(quantities.values()))
    frappe.db.set_value(
        "Sales Order",
        sales_order.name,
        {
            "marketplace": MARKETPLACE,
            "marketplace_order_id": f"#{order_number}",
            "custom_shopify_order_id_number": f"gid://shopify/Order/{order_number}",
        },
    )
    for row, line_number in zip(sales_order.items, quantities, strict=True):
        line_item_id = f"gid://shopify/LineItem/{line_number}" if line_number else None
        frappe.db.set_value("Sales Order Item", row.name, "custom_shopify_line_item_id", line_item_id)

    delivery_note = make_delivery_note(sales_order.name)
    delivery_note.insert()
    delivery_note.submit()
    return delivery_note


def make_sales_order(quantities: list[int]):
    sales_order = frappe.get_doc(
        doctype="Sales Order",
        company=COMPANY,
        customer=make_customer(),
        transaction_date=today(),
        delivery_date=add_days(today(), 3),
        items=[{"item_code": make_item(), "qty": qty, "rate": 10} for qty in quantities],
    ).insert()
    sales_order.submit()
    return sales_order


def make_shipment(delivery_notes: list[str], awb_number: str = "TRK1", carrier: str = "FedEx"):
    """A submitted Shipment with tracking. Inserted without checks: the tests need only these fields."""
    shipment = frappe.new_doc("Shipment")
    shipment.update(
        {
            "docstatus": 1,
            "status": "Booked",
            "carrier": carrier,
            "awb_number": awb_number,
            "tracking_url": ", ".join(f"https://track.test/{code}" for code in awb_number.split(", ")),
        }
    )
    for delivery_note in delivery_notes:
        shipment.append("shipment_delivery_note", {"delivery_note": delivery_note})

    shipment.set_new_name()
    shipment.set_parent_in_children()
    shipment.db_insert()
    for row in shipment.shipment_delivery_note:
        row.docstatus = 1
        row.db_insert()
    return shipment.name


def make_item() -> str:
    if not frappe.db.exists("Item", ITEM):
        frappe.get_doc(
            doctype="Item",
            item_code=ITEM,
            item_name=ITEM,
            item_group="Consumable",
            stock_uom="Nos",
            is_stock_item=0,
        ).insert()
    return ITEM


def make_customer() -> str:
    if not frappe.db.exists("Customer", {"customer_name": CUSTOMER}):
        frappe.get_doc(
            doctype="Customer",
            customer_name=CUSTOMER,
            customer_group="Commercial",
            territory="Rest Of The World",
        ).insert()
    return frappe.db.get_value("Customer", {"customer_name": CUSTOMER})
