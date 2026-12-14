"""
Move the Shopify fulfillment order of a Sales Order to the Shopify location of its warehouse.
Used when Move Fulfillment Orders is selected. The warehouses and their locations are in the settings.
"""

import os

import frappe

from .alerts import OrderError, report_failure
from .client import execute_graphql, shopify_session

SETTINGS = "Shopify Integration Settings"
MOVABLE = {"OPEN", "IN_PROGRESS"}

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "locations.graphql")) as f:
    LOCATION_QUERIES = f.read()


def on_sales_order_submit(doc, method=None) -> None:
    """Hook on the submit of a Sales Order. It queues the move after the Sales Order is saved."""
    if not doc.get("custom_shopify_order_id_number"):
        return

    settings_name = frappe.db.get_value(
        SETTINGS,
        {"enabled": 1, "move_fulfillment_orders": 1, "marketplace": doc.marketplace, "company": doc.company},
    )
    if settings_name:
        frappe.enqueue(
            "shopify_integration.shopify_selling.locations.move_fulfillment_orders",
            sales_order=doc.name,
            settings_name=settings_name,
            enqueue_after_commit=True,
        )


def move_fulfillment_orders(sales_order: str, settings_name: str) -> None:
    settings = frappe.get_doc(SETTINGS, settings_name)
    order = frappe.get_doc("Sales Order", sales_order)
    wanted = get_wanted_locations(settings, order)
    if not wanted:
        return

    try:
        with shopify_session(settings):
            response = execute_graphql(
                LOCATION_QUERIES,
                {"orderId": order.custom_shopify_order_id_number},
                "FulfillmentOrderLocations",
            )
            fulfillment_orders = response["data"]["order"]["fulfillmentOrders"]["nodes"]
            for move in plan_moves(fulfillment_orders, wanted):
                move_fulfillment_order(move)
    except Exception as e:  # noqa: BLE001 - reported to the user, not raised
        message = str(e) if isinstance(e, OrderError) else frappe.get_traceback()
        report_failure(
            settings,
            f"Shopify {order.marketplace_order_id}: fulfillment order not moved",
            message,
            "Sales Order",
            sales_order,
        )
    frappe.db.commit()  # nosemgrep


def get_wanted_locations(settings, order) -> dict[str, dict]:
    """The Shopify location and the quantity for each Shopify line of the Sales Order. Lines of a warehouse without a location are left out."""
    locations = {row.warehouse: get_location_id(row.location_id) for row in settings.warehouse_locations}

    wanted = {}
    for row in order.items:
        location = locations.get(row.warehouse)
        if location and row.custom_shopify_line_item_id:
            line = wanted.setdefault(row.custom_shopify_line_item_id, {"location": location, "qty": 0})
            line["qty"] += int(row.qty)
    return wanted


def plan_moves(fulfillment_orders: list[dict], wanted: dict[str, dict]) -> list[dict]:
    """The moves that put the lines where they are wanted. One move for each fulfillment order and location."""
    moves = []
    for fulfillment_order in fulfillment_orders:
        if fulfillment_order["status"] not in MOVABLE:
            continue

        current = ((fulfillment_order.get("assignedLocation") or {}).get("location") or {}).get("id")
        rows_by_location = {}
        for item in fulfillment_order["lineItems"]["nodes"]:
            line = wanted.get(item["lineItem"]["id"])
            quantity = min(line["qty"], item["remainingQuantity"]) if line else 0
            if quantity > 0 and line["location"] != current:
                rows_by_location.setdefault(line["location"], []).append(
                    {"id": item["id"], "quantity": quantity}
                )

        moves += [
            {"id": fulfillment_order["id"], "newLocationId": location, "fulfillmentOrderLineItems": rows}
            for location, rows in rows_by_location.items()
        ]
    return moves


def move_fulfillment_order(move: dict) -> None:
    # One try only. A retry after a timeout could move the lines twice.
    response = execute_graphql(LOCATION_QUERIES, move, "FulfillmentOrderMove", max_retries=1)
    errors = response["data"]["fulfillmentOrderMove"]["userErrors"]
    if errors:
        raise OrderError(
            "Shopify did not move the fulfillment order: " + " ".join(e["message"] for e in errors)
        )


def get_location_id(location: str) -> str:
    """The ID of a Shopify location, from the number or from the full ID."""
    location = location.strip()
    return location if location.startswith("gid://") else f"gid://shopify/Location/{location}"
