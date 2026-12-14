"""
The delivery method of a Shopify order, and the shipping method that it maps to.

The customer chooses a delivery method at the Shopify checkout, for example "FedEx Ground" or
"FREE SHIPPING - Over $74". The Shopify Shipping Method list says what each one means in ERPNext:
the EasyPost Shipping Service of the Shipment, and the Ship Via text for the methods that are
shipped without EasyPost, such as Local Pickup. A method with a Ship-to Country is used for that
country only, and before a method for all countries.

When Require Shipping Method Mapping is selected in the settings, an order with a delivery method that
has no row is not imported. It is imported when a user adds the row.
"""

import frappe

from .alerts import OrderError

METHOD = "Shopify Shipping Method"
FIELDS = ("custom_shopify_delivery_method", "custom_ship_via")


def set_shipping_method(order, settings, data: dict) -> None:
    """Set the delivery method of the Shopify order on the Sales Order, and what it maps to."""
    title = get_delivery_method(data)
    if not title:
        return  # a walk-in sale, or an order that needs no delivery

    order.custom_shopify_delivery_method = title
    method = find_shipping_method(title, get_country(data))
    if not method:
        if settings.require_shipping_method_mapping:
            raise OrderError(
                f'The Shopify delivery method "{title}" has no Shopify Shipping Method. '
                "Add it to the Shopify Shipping Method list. The order is imported when you add it."
            )
        return

    order.custom_ship_via = method.ship_via
    # The EasyPost app gives this field. A site without it keeps only the text.
    if method.shipping_service and order.meta.has_field("shipping_service"):
        order.shipping_service = method.shipping_service


def copy_to_shipment(shipment, method: str | None = None) -> None:
    """Give a Shipment the delivery method of its first Delivery Note that has one."""
    if any(shipment.get(field) for field in FIELDS):
        return

    for row in shipment.get("shipment_delivery_note") or []:
        values = frappe.db.get_value("Delivery Note", row.delivery_note, list(FIELDS), as_dict=True)
        if values and any(values.values()):
            shipment.update(values)
            return


def find_shipping_method(title: str, country: str | None) -> frappe._dict | None:
    """The enabled row of the delivery method. A row of the ship-to country comes before a row of all countries."""
    key = normalize(title)
    rows = [
        row
        for row in frappe.get_all(
            METHOD,
            {"enabled": 1},
            ["delivery_method", "ship_to_country", "shipping_service", "ship_via"],
            order_by="creation",
        )
        if normalize(row.delivery_method) == key
    ]
    for row in rows:
        if country and row.ship_to_country == country:
            return row
    return next((row for row in rows if not row.ship_to_country), None)


def get_delivery_method(data: dict) -> str:
    return ((data.get("shippingLine") or {}).get("title") or "").strip()


def get_country(data: dict) -> str | None:
    return (data.get("shippingAddress") or {}).get("country")


def normalize(text: str | None) -> str:
    """The text without case, the registered mark and extra spaces. Shopify writes "FedEx Ground®"."""
    return " ".join((text or "").replace("®", "").casefold().split())
