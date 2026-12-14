"""
Get the orders from Shopify and import each one as a Sales Order.

A scheduled job syncs the last days of orders. The Sync Orders button syncs from the start date.
"""

import os

import frappe
from frappe import _
from frappe.utils import add_days, cint, today

from .alerts import report_failure
from .client import execute_graphql, shopify_session
from .order import import_order

SETTINGS = "Shopify Integration Settings"
PAGE_SIZE = 250

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "orders.graphql")) as f:
    ORDERS_QUERY = f.read()


def order_sync_job() -> None:
    """Scheduled job. Queue a sync of the last days of orders for each enabled settings document."""
    for settings in frappe.get_all(SETTINGS, {"enabled": 1}, ["name", "order_sync_duration"]):
        enqueue_sync(settings.name, add_days(today(), -cint(settings.order_sync_duration)))


@frappe.whitelist(methods=["POST"])
def sync_orders_from_start_date(settings_name: str) -> None:
    """The Sync Orders button. Queue a sync of all orders since the Order Syncing Start Date."""
    frappe.has_permission(SETTINGS, "write", settings_name, throw=True)
    enabled, start_date = frappe.db.get_value(
        SETTINGS, settings_name, ["enabled", "order_syncing_start_date"]
    )
    if not enabled:
        frappe.throw(_("Select Enabled and save, then sync."))
    if not start_date:
        frappe.throw(_("Set the Order Syncing Start Date, then sync."))

    enqueue_sync(settings_name, start_date)


def enqueue_sync(settings_name: str, start_date) -> None:
    frappe.enqueue(
        "shopify_integration.shopify_selling.sync.sync_orders",
        queue="long",
        timeout=1800,
        job_id=f"shopify_order_sync::{settings_name}",  # one sync at a time for each shop
        deduplicate=True,
        settings_name=settings_name,
        start_date=str(start_date),
    )


def sync_orders(settings_name: str, start_date: str) -> None:
    """Import the orders created on or after the start date, except the cancelled ones."""
    settings = frappe.get_doc(SETTINGS, settings_name)
    try:
        orders = fetch_orders(settings, start_date)
    except Exception:  # noqa: BLE001 - reported to the user, not raised
        report_failure(settings, f"Shopify {settings_name}: orders not fetched", frappe.get_traceback())
        frappe.db.commit()  # nosemgrep
        return

    for order in orders:
        import_order(settings, order)


def fetch_order(settings, order_id: str) -> dict | None:
    """One order by its Shopify ID, as the order sync gets it."""
    variables = {"id": order_id, **get_query_flags(settings)}
    with shopify_session(settings):
        return (execute_graphql(ORDERS_QUERY, variables, "GetOrder").get("data") or {}).get("order")


def get_query_flags(settings) -> dict:
    """Which optional fields the order query gets: the ones that the selected options use."""
    return {
        "extras": bool(settings.map_extra_details),
        "payments": bool(settings.sync_payments),
        "duties": bool(settings.support_prices_with_tax),
    }


def fetch_orders(settings, start_date: str) -> list[dict]:
    variables = {
        "nos": PAGE_SIZE,
        "order_query": f"(created_at:>={start_date}) AND (-status:CANCELLED)",
        **get_query_flags(settings),
    }
    orders = []
    with shopify_session(settings):
        while True:
            page = execute_graphql(ORDERS_QUERY, variables, "GetOrdersInfo")["data"]["orders"]
            orders += [edge["node"] for edge in page["edges"]]
            if not page["pageInfo"]["hasNextPage"]:
                return orders
            variables = {**variables, "after": page["pageInfo"]["endCursor"]}
