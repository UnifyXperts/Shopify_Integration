"""
The Shopify orders, and their line items, that a Shipment carries.
"""

from dataclasses import dataclass, field

import frappe
from frappe.query_builder import DocType
from frappe.utils import cint


@dataclass
class ShopifyOrder:
    sales_order: str
    order_id: str  # gid://shopify/Order/...
    order_name: str  # "#1001", as the customer sees it
    marketplace: str
    company: str
    lines: dict[str, int] = field(default_factory=dict)  # Shopify line item ID: quantity


def get_shopify_orders(delivery_notes: list[str]) -> list[ShopifyOrder]:
    """Group the submitted Delivery Note rows by Shopify order. Rows without a Shopify line item are left out."""
    orders = {}
    for row in get_shopify_rows(delivery_notes):
        order = orders.setdefault(
            row.sales_order,
            ShopifyOrder(row.sales_order, row.order_id, row.order_name, row.marketplace, row.company),
        )
        order.lines[row.line_item_id] = order.lines.get(row.line_item_id, 0) + cint(row.qty)

    return [order for order in orders.values() if any(order.lines.values())]


def get_settings_name(order: ShopifyOrder) -> str | None:
    """The Shopify Integration Settings that send tracking for this order, or None."""
    names = frappe.get_all(
        "Shopify Integration Settings",
        filters={
            "enabled": 1,
            "send_shipment_tracking": 1,
            "marketplace": order.marketplace,
            "company": order.company,
        },
        pluck="name",
    )
    if len(names) > 1:
        # Raised, not thrown: the caller records it with the Shipment instead of showing a dialog.
        raise frappe.ValidationError(
            frappe._("More than one Shopify Integration Settings sends tracking for {0} and {1}: {2}").format(
                order.marketplace, order.company, ", ".join(names)
            )
        )
    return names[0] if names else None


def get_shopify_rows(delivery_notes: list[str]) -> list[dict]:
    if not delivery_notes:
        return []

    dn_item = DocType("Delivery Note Item")
    so_item = DocType("Sales Order Item")
    sales_order = DocType("Sales Order")
    return (
        frappe.qb.from_(dn_item)
        .join(so_item)
        .on(so_item.name == dn_item.so_detail)
        .join(sales_order)
        .on(sales_order.name == so_item.parent)
        .select(
            dn_item.qty,
            so_item.custom_shopify_line_item_id.as_("line_item_id"),
            sales_order.name.as_("sales_order"),
            sales_order.custom_shopify_order_id_number.as_("order_id"),
            sales_order.marketplace_order_id.as_("order_name"),
            sales_order.marketplace,
            sales_order.company,
        )
        .where(dn_item.parent.isin(delivery_notes))
        .where(dn_item.docstatus == 1)
        .where(sales_order.docstatus == 1)
        .where(so_item.custom_shopify_line_item_id.like("gid://shopify/LineItem/%"))
        .where(sales_order.custom_shopify_order_id_number.like("gid://shopify/Order/%"))
        .orderby(dn_item.idx)
    ).run(as_dict=True)
