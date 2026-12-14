"""
The late payments of Shopify orders. Used when Make Payment Entries is selected.

The order sync gets only the orders of the last days, so it misses a payment that comes later.
This job asks Shopify about the Sales Orders that were not fully paid, whatever their age or status.
A Closed Sales Order, or one with a Sales Invoice, gets its Payment Entry as well.
When Invoice and Close Old Orders is selected, an old order that is paid and fulfilled is also invoiced and closed.
"""

import os

import frappe

from .alerts import report_failure
from .client import execute_graphql, shopify_session
from .old_orders import INVOICED, WAITING, close_old_order
from .order import run_step
from .order_lock import run_locked
from .paid_orders import invoice_paid_order
from .payments import sync_payment_entries
from .sweep_summary import SweepSummary

SETTINGS = "Shopify Integration Settings"
BATCH = 100

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "payments.graphql")) as f:
    PAYMENTS_QUERY = f.read()


def payment_sweep_job() -> None:
    """Scheduled job. Queue a sweep for each enabled settings document that makes Payment Entries."""
    for name in frappe.get_all(SETTINGS, {"enabled": 1, "sync_payments": 1}, pluck="name"):
        frappe.enqueue(
            "shopify_integration.shopify_selling.payment_sweep.sweep_payments",
            queue="long",
            timeout=1800,
            job_id=f"shopify_payment_sweep::{name}",  # one sweep at a time for each shop
            deduplicate=True,
            settings_name=name,
        )


def sweep_payments(settings_name: str) -> None:
    settings = frappe.get_doc(SETTINGS, settings_name)
    orders = get_unpaid_orders(settings)
    summary = SweepSummary(settings_name, len(orders))
    for start in range(0, len(orders), BATCH):
        batch = orders[start : start + BATCH]
        try:
            fetched = fetch_payments(settings, [order.custom_shopify_order_id_number for order in batch])
        except Exception:  # noqa: BLE001 - reported to the user, not raised
            report_failure(settings, f"Shopify {settings_name}: payments not fetched", frappe.get_traceback())
            summary.fetch_failed = True
            break

        for order in batch:
            data = fetched.get(order.custom_shopify_order_id_number)
            if data:
                run_locked(
                    settings,
                    data["name"],
                    lambda order=order, data=data: sweep_locked(settings, order.name, data, summary),
                )
    summary.save()


def sweep_locked(settings, sales_order: str, data: dict, summary: SweepSummary) -> None:
    result = run_step(
        settings,
        data,
        "payments not made",
        lambda: sweep_order(settings, sales_order, data),
        sales_order,
    )
    summary.add(result)
    if result is not None:
        summary.invoiced_paid += invoice_paid(settings, sales_order, data)
    frappe.db.commit()  # nosemgrep


def invoice_paid(settings, sales_order: str, data: dict) -> int:
    """Its own step, so that a failed invoice does not undo the Payment Entries."""
    invoice = run_step(
        settings,
        data,
        "Sales Invoice not created",
        lambda: invoice_paid_order(settings, sales_order, data) or "",
        sales_order,
    )
    if invoice is None:
        # sweep_order marked the order fully paid. Unmark it, so that the next sweep tries the invoice again.
        frappe.db.set_value("Sales Order", sales_order, "custom_fully_paid", 0, update_modified=False)
    return int(bool(invoice))


def sweep_order(settings, sales_order: str, data: dict) -> dict:
    """An old order that is paid but not fulfilled stays in the sweep until it is invoiced and closed."""
    result = {"payments": sync_payment_entries(settings, sales_order, data), "invoiced": 0}
    if data["fullyPaid"]:
        outcome = close_old_order(settings, sales_order, data)
        result["invoiced"] = int(outcome == INVOICED)
        if outcome != WAITING:
            frappe.db.set_value("Sales Order", sales_order, "custom_fully_paid", 1, update_modified=False)
    return result


def get_unpaid_orders(settings) -> list[dict]:
    return frappe.get_all(
        "Sales Order",
        {
            "marketplace": settings.marketplace,
            "company": settings.company,
            "docstatus": 1,
            "custom_fully_paid": 0,
            "custom_shopify_order_id_number": ["like", "gid://shopify/Order/%"],
        },
        ["name", "custom_shopify_order_id_number"],
        order_by="creation",
    )


def fetch_payments(settings, order_ids: list[str]) -> dict[str, dict]:
    """The payments of the orders, by Shopify order ID. An order that Shopify does not know is left out."""
    with shopify_session(settings):
        response = execute_graphql(PAYMENTS_QUERY, {"ids": order_ids}, "GetOrderPayments")
    return {node["id"]: node for node in response["data"]["nodes"] if node}
