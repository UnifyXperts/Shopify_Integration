"""
Shopify fulfillments: which fulfillment order lines to fulfill, and the fulfillmentCreate call.
"""

import os

import frappe
from frappe import _

from ..client import execute_graphql, shopify_session
from .orders import ShopifyOrder

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fulfillment.graphql")) as f:
    FULFILLMENT_QUERIES = f.read()

# Shopify makes tracking links from these exact names. Shipping apps name some carriers differently.
CARRIER_NAMES = {
    "FEDEX": "FedEx",
    "FEDEXDEFAULT": "FedEx",
    "FEDEXSMARTPOST": "FedEx SmartPost",
    "UPS": "UPS",
    "UPSDAP": "UPS",
    "USPS": "USPS",
    "DHLEXPRESS": "DHL Express",
    "CANADAPOST": "Canada Post",
}
FULFILLABLE = {"OPEN", "IN_PROGRESS"}
NOTHING_LEFT = "nothing left to fulfill in Shopify"


class FulfillmentError(Exception):
    """Shopify refused the fulfillment. The message is for the user."""


def fulfill_order(settings_name: str, order: ShopifyOrder, tracking: dict, notify_customer: bool) -> str:
    """Fulfill the order lines in Shopify. Returns the fulfillment ID, or NOTHING_LEFT."""
    setting_doc = frappe.get_doc("Shopify Integration Settings", settings_name)
    with shopify_session(setting_doc):
        fulfillment_orders = get_fulfillment_orders(order.order_id)
        line_items = get_line_items(fulfillment_orders, order.lines)
        if not line_items:
            raise_if_held(fulfillment_orders, order.lines)
            return NOTHING_LEFT

        return create_fulfillment(
            {
                "lineItemsByFulfillmentOrder": line_items,
                "notifyCustomer": notify_customer,
                "trackingInfo": tracking,
            }
        )


def get_fulfillment_orders(order_id: str) -> list[dict]:
    response = execute_graphql(FULFILLMENT_QUERIES, {"orderId": order_id}, "ShipmentFulfillmentOrders")
    order = (response.get("data") or {}).get("order")
    if not order:
        raise FulfillmentError(
            _("Shopify did not return order {0}. Check the access token scopes.").format(order_id)
        )
    return order["fulfillmentOrders"]["nodes"]


def create_fulfillment(fulfillment: dict) -> str:
    # One try only. A retry after a timeout could fulfill the same lines twice.
    response = execute_graphql(
        FULFILLMENT_QUERIES, {"fulfillment": fulfillment}, "ShipmentFulfillmentCreate", max_retries=1
    )
    result = (response.get("data") or {}).get("fulfillmentCreate") or {}
    errors = [error["message"] for error in result.get("userErrors") or []]
    errors += [error.get("message", str(error)) for error in response.get("errors") or []]
    if errors or not result.get("fulfillment"):
        raise FulfillmentError(" ".join(errors) or _("Shopify did not create the fulfillment."))
    return result["fulfillment"]["id"]


def get_line_items(fulfillment_orders: list[dict], lines: dict[str, int]) -> list[dict]:
    """Spread each line quantity over the open fulfillment orders that still have it to fulfill."""
    to_place = dict(lines)
    line_items = []
    for fulfillment_order in fulfillment_orders:
        if fulfillment_order["status"] not in FULFILLABLE:
            continue

        rows = []
        for item in fulfillment_order["lineItems"]["nodes"]:
            line_item_id = item["lineItem"]["id"]
            quantity = min(to_place.get(line_item_id, 0), item["remainingQuantity"])
            if quantity > 0:
                rows.append({"id": item["id"], "quantity": quantity})
                to_place[line_item_id] -= quantity

        if rows:
            line_items.append(
                {"fulfillmentOrderId": fulfillment_order["id"], "fulfillmentOrderLineItems": rows}
            )

    return line_items


def raise_if_held(fulfillment_orders: list[dict], lines: dict[str, int]):
    """With nothing open to fulfill, the lines are either done or held. Held lines are an error."""
    for fulfillment_order in fulfillment_orders:
        held = any(
            item["lineItem"]["id"] in lines and item["remainingQuantity"] > 0
            for item in fulfillment_order["lineItems"]["nodes"]
        )
        if held:
            raise FulfillmentError(
                _("The Shopify fulfillment order has status {0}, so it cannot be fulfilled now.").format(
                    fulfillment_order["status"]
                )
            )


def get_tracking_info(carrier: str | None, awb_number: str | None, tracking_url: str | None) -> dict:
    """Shopify tracking input. A Shipment with many parcels lists its numbers and links as "A, B"."""
    numbers = split_list(awb_number)
    urls = [url for url in split_list(tracking_url) if url.startswith("https://")]
    tracking = {"company": CARRIER_NAMES.get((carrier or "").upper(), carrier)} if carrier else {}

    if len(numbers) == 1:
        tracking["number"] = numbers[0]
        if len(urls) == 1:
            tracking["url"] = urls[0]
    elif numbers:
        tracking["numbers"] = numbers
        # Shopify pairs links and numbers by position, so send the links only when each number has one.
        if len(urls) == len(numbers):
            tracking["urls"] = urls

    return tracking


def split_list(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]
