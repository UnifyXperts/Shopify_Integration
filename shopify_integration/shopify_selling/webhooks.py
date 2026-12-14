"""
The Shopify webhook for an edited order (topic orders/updated).
Used when Update Sales Orders On Order Edit is selected in the settings.

Shopify signs each call with the client secret of the app. The call is queued and answered at once,
because Shopify waits only a few seconds. The job gets the order again from Shopify, so it works on current data.
"""

import base64
import hashlib
import hmac
import json
import os

import frappe
from frappe import _
from frappe.utils import get_url

from .alerts import report_failure
from .charges import get_discount, get_vat_rate
from .client import execute_graphql, shopify_session
from .lines import get_current_lines, get_line_rows, get_unit_precision
from .order import OrderImporter, run_step
from .order_lock import run_locked
from .payments import cancel_payment_entries, sync_payment_entries
from .sync import fetch_order

SETTINGS = "Shopify Integration Settings"
ENDPOINT = "/api/method/shopify_integration.shopify_selling.webhooks.order_updated"

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "webhooks.graphql")) as f:
    REGISTER_MUTATION = f.read()


# nosemgrep - Shopify calls this webhook without a login. The HMAC signature is checked first.
@frappe.whitelist(allow_guest=True, methods=["POST"])
def order_updated() -> None:
    """The endpoint of the webhook. An unsigned call is refused before anything else happens."""
    raw = frappe.request.get_data()
    settings = get_signed_settings(raw)
    order = json.loads(raw)

    frappe.enqueue(
        "shopify_integration.shopify_selling.webhooks.amend_sales_order",
        queue="short",
        job_id=f"shopify_amend::{order['admin_graphql_api_id']}",  # a burst of edits is one job
        deduplicate=True,
        settings_name=settings.name,
        order_id=order["admin_graphql_api_id"],
        webhook_id=frappe.get_request_header("X-Shopify-Webhook-Id"),
    )


@frappe.whitelist(methods=["POST"])
def register_webhook(settings_name: str) -> str:
    """The Register Webhook button. Adds the orders/updated webhook to the Shopify shop."""
    frappe.has_permission(SETTINGS, "write", settings_name, throw=True)
    settings = frappe.get_doc(SETTINGS, settings_name)
    with shopify_session(settings):
        response = execute_graphql(
            REGISTER_MUTATION, {"callbackUrl": get_endpoint()}, "RegisterOrderEditWebhook", max_retries=1
        )

    result = response["data"]["webhookSubscriptionCreate"]
    if result["userErrors"]:
        frappe.throw("<br>".join(error["message"] for error in result["userErrors"]))
    return result["webhookSubscription"]["id"]


def amend_sales_order(settings_name: str, order_id: str, webhook_id: str | None) -> None:
    """Cancel the Sales Order of an edited order and make an amended one. Do nothing if the lines are the same."""
    settings = frappe.get_doc(SETTINGS, settings_name)
    try:
        data = fetch_order(settings, order_id)
    except Exception:  # noqa: BLE001 - reported to the user, not raised
        report_failure(settings, f"Shopify {order_id}: order not fetched", frappe.get_traceback())
        frappe.db.commit()  # nosemgrep
        return

    if data:
        run_locked(settings, data["name"], lambda: amend_locked(settings, data, webhook_id))
    frappe.db.commit()  # nosemgrep


def amend_locked(settings, data: dict, webhook_id: str | None) -> None:
    if was_processed(webhook_id):
        return

    order_name = frappe.db.get_value(
        "Sales Order",
        {"marketplace": settings.marketplace, "marketplace_order_id": data["name"], "docstatus": 1},
    )
    # With no Sales Order yet, the order sync makes it from the new data.
    if order_name and can_amend(settings, data, order_name):
        new_order = run_step(
            settings,
            data,
            "order not amended",
            lambda: amend(settings, data, order_name, webhook_id),
            order_name,
        )
        if new_order and settings.sync_payments:
            run_step(
                settings,
                data,
                "Payment Entries not made",
                lambda: sync_payment_entries(settings, new_order, data),
                new_order,
            )
    frappe.db.commit()  # nosemgrep


def amend(settings, data: dict, order_name: str, webhook_id: str | None) -> str | None:
    """Cancel the Sales Order and make the amended one. Returns the name of the amended one."""
    if settings.sync_payments:
        cancel_payment_entries(order_name, data)  # made again for the amended order
    frappe.get_doc("Sales Order", order_name).cancel()
    return OrderImporter(settings, data, amended_from=order_name, webhook_id=webhook_id).run()


def can_amend(settings, data: dict, order_name: str) -> bool:
    importer = OrderImporter(settings, data)
    if importer.is_on_hold_and_skipped():
        return False

    if settings.skip_3pl_orders and frappe.db.get_value(
        "Sales Order", order_name, "custom_extensiv_order_number"
    ):
        return False  # the 3PL has the order, so it must not change here

    order = frappe.get_doc("Sales Order", order_name)
    # Compare in the form the order was imported in. Otherwise a change of the option would amend every order.
    return get_lines(order) != get_shopify_lines(data, bool(order.get("custom_shopify_item_discounts")))


def get_lines(order) -> list[tuple]:
    """The lines and the discount of the Sales Order."""
    rows = [(row.custom_shopify_line_item_id, row.qty, round(row.rate, 5)) for row in order.items]
    return rows + [("discount", round(order.discount_amount or 0, 2))]


def get_shopify_lines(data: dict, split_discounts: bool = False) -> list[tuple]:
    """The lines and the discount of the Shopify order, in the form of get_lines."""
    vat_rate = get_vat_rate(data) if data["taxesIncluded"] else 0.0
    precision = get_unit_precision(data)
    rows = [
        row
        for line in get_current_lines(data)
        for row in get_line_rows(line, None, vat_rate, split_discounts, precision)
    ]
    discount = 0.0 if split_discounts else get_discount(data, vat_rate)[1]
    return [(row["custom_shopify_line_item_id"], row["qty"], row["rate"]) for row in rows] + [
        ("discount", round(discount, 2))
    ]


def was_processed(webhook_id: str | None) -> bool:
    """Shopify can send a webhook again. The Sales Order made for it keeps its ID."""
    return bool(webhook_id) and bool(
        frappe.db.exists("Sales Order", {"custom_shopify_webhook_id": webhook_id})
    )


def get_signed_settings(raw: bytes):
    """The enabled settings of the shop that sent the call, if the signature is right. Otherwise refuse."""
    domain = frappe.get_request_header("X-Shopify-Shop-Domain") or ""
    name = frappe.db.get_value(
        SETTINGS, {"shop_name": domain.removesuffix(".myshopify.com"), "enabled": 1, "order_edit_webhook": 1}
    )
    settings = frappe.get_doc(SETTINGS, name) if name else None

    secret = settings.get_password("client_secret", raise_exception=False) if settings else None
    if not (
        settings and secret and is_signed(raw, frappe.get_request_header("X-Shopify-Hmac-SHA256"), secret)
    ):
        raise frappe.AuthenticationError(_("The webhook is not signed by Shopify."))
    return settings


def is_signed(raw: bytes, signature: str | None, secret: str) -> bool:
    digest = hmac.new(secret.encode(), raw, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest), (signature or "").encode())


def get_endpoint() -> str:
    return get_url() + ENDPOINT
