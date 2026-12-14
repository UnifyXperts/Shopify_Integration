"""
Send the tracking of a Shipment to Shopify as a fulfillment of each Shopify order on it.

EasyPost and other shipping apps write the tracking with db_set, which runs no document hooks.
So a scheduled job finds the new tracking numbers, and a Shipment button sends again after a failure.
"""

import frappe
from frappe import _
from frappe.utils import add_days, escape_html, today

from .orders import get_settings_name, get_shopify_orders
from .shopify_api import fulfill_order, get_tracking_info

LOOKBACK_DAYS = 30
BATCH_SIZE = 50


def send_tracking_job():
    """Scheduled job. Send each recent Shipment that has a tracking number and no Shopify Fulfillment yet."""
    if not frappe.db.exists("Shopify Integration Settings", {"enabled": 1, "send_shipment_tracking": 1}):
        return

    shipments = frappe.get_all(
        "Shipment",
        filters={
            "docstatus": 1,
            "awb_number": ["is", "set"],
            "shopify_fulfillment_status": ["is", "not set"],
            "creation": [">=", add_days(today(), -LOOKBACK_DAYS)],
        },
        pluck="name",
        order_by="creation asc",
        limit=BATCH_SIZE,
    )
    for shipment in shipments:
        try:
            ShipmentFulfillment(shipment).send()
            # Shopify has the fulfillment now. Keep its record even if a later Shipment fails.
            frappe.db.commit()  # nosemgrep
        except Exception:  # noqa: BLE001 - one bad Shipment must not stop the rest
            frappe.db.rollback()
            frappe.log_error(title=f"Shopify Fulfillment Failed: {shipment}")


@frappe.whitelist(methods=["POST"])
def send_shipment_tracking(shipment: str) -> str:
    """The Send Tracking to Shopify button. Returns the new Shopify Fulfillment status."""
    frappe.has_permission("Shipment", "write", shipment, throw=True)
    return ShipmentFulfillment(shipment).send()


class ShipmentFulfillment:
    def __init__(self, shipment: str):
        # Lock the row, so that the job and the button cannot fulfill the same Shipment together.
        self.doc = frappe.get_doc("Shipment", shipment, for_update=True)
        self.sent = self.get_sent_orders()
        self.errors = []

    def send(self) -> str:
        if self.doc.docstatus != 1 or not self.doc.awb_number:
            frappe.throw(_("Shipment {0} has no tracking number yet.").format(self.doc.name))

        tracking = get_tracking_info(self.doc.carrier, self.doc.awb_number, self.doc.tracking_url)
        for order in get_shopify_orders(self.get_delivery_notes()):
            if order.order_name not in self.sent:
                self.send_order(order, tracking)

        return self.save_result()

    def send_order(self, order, tracking: dict):
        # Any failure is caught, so that the fulfillments of the other orders are still recorded.
        try:
            settings_name = get_settings_name(order)
            if not settings_name:
                return

            settings = frappe.db.get_value(
                "Shopify Integration Settings",
                settings_name,
                ["notify_customer", "skip_3pl_orders"],
                as_dict=True,
            )
            if settings.skip_3pl_orders and has_3pl_number(order.sales_order):
                return  # the 3PL fulfills this order in Shopify

            self.sent[order.order_name] = fulfill_order(
                settings_name, order, tracking, bool(settings.notify_customer)
            )
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"{order.order_name}: {e}")
            frappe.log_error(title=f"Shopify Fulfillment Failed: {self.doc.name} {order.order_name}")

    def save_result(self) -> str:
        if self.errors:
            status = "Failed"
            self.doc.add_comment(
                "Comment",
                _("Shopify did not take the tracking:")
                + "<br>"
                + "<br>".join(escape_html(e) for e in self.errors),
            )
        else:
            status = "Sent" if self.sent else "Skipped"

        fulfillments = "\n".join(f"{order}: {fulfillment}" for order, fulfillment in self.sent.items())
        self.doc.db_set(
            {"shopify_fulfillment_status": status, "shopify_fulfillments": fulfillments},
            update_modified=False,
        )
        return status

    def get_sent_orders(self) -> dict[str, str]:
        """Orders already fulfilled from this Shipment, from lines like "#1001: gid://shopify/Fulfillment/1"."""
        sent = {}
        for line in (self.doc.shopify_fulfillments or "").splitlines():
            order_name, _sep, fulfillment = line.partition(": ")
            if fulfillment:
                sent[order_name] = fulfillment
        return sent

    def get_delivery_notes(self) -> list[str]:
        return list({row.delivery_note for row in self.doc.shipment_delivery_note if row.delivery_note})


def has_3pl_number(sales_order: str) -> bool:
    return bool(frappe.db.get_value("Sales Order", sales_order, "custom_extensiv_order_number"))
