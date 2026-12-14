from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from shopify_integration.shopify_selling.fulfillment import shipments, shopify_api
from shopify_integration.shopify_selling.fulfillment.orders import get_shopify_orders
from shopify_integration.shopify_selling.fulfillment.shopify_api import (
    FulfillmentError,
    get_line_items,
    get_tracking_info,
    raise_if_held,
)
from shopify_integration.tests.base import delete_error_logs, make_settings
from shopify_integration.tests.fixtures import (
    COMPANY,
    MARKETPLACE,
    make_shipment,
    make_shopify_delivery_note,
)

FULFILLMENT_ID = "gid://shopify/Fulfillment/77"


def fulfillment_order(number: int, status: str, items: list[tuple[int, int]]) -> dict:
    """items: (Shopify line item number, remaining quantity)."""
    return {
        "id": f"gid://shopify/FulfillmentOrder/{number}",
        "status": status,
        "lineItems": {
            "nodes": [
                {
                    "id": f"gid://shopify/FulfillmentOrderLineItem/{number}{line}",
                    "remainingQuantity": remaining,
                    "lineItem": {"id": f"gid://shopify/LineItem/{line}"},
                }
                for line, remaining in items
            ]
        },
    }


class TestFulfillmentLines(UnitTestCase):
    def test_quantity_is_spread_over_open_fulfillment_orders(self):
        orders = [
            fulfillment_order(1, "CLOSED", [(11, 5)]),
            fulfillment_order(2, "OPEN", [(11, 2)]),
            fulfillment_order(3, "IN_PROGRESS", [(11, 4), (12, 1)]),
        ]
        line_items = get_line_items(orders, {"gid://shopify/LineItem/11": 3})

        self.assertEqual(
            line_items,
            [
                {
                    "fulfillmentOrderId": "gid://shopify/FulfillmentOrder/2",
                    "fulfillmentOrderLineItems": [
                        {"id": "gid://shopify/FulfillmentOrderLineItem/211", "quantity": 2}
                    ],
                },
                {
                    "fulfillmentOrderId": "gid://shopify/FulfillmentOrder/3",
                    "fulfillmentOrderLineItems": [
                        {"id": "gid://shopify/FulfillmentOrderLineItem/311", "quantity": 1}
                    ],
                },
            ],
        )

    def test_quantity_stops_at_what_shopify_has_left(self):
        line_items = get_line_items(
            [fulfillment_order(1, "OPEN", [(11, 1)])], {"gid://shopify/LineItem/11": 5}
        )
        self.assertEqual(line_items[0]["fulfillmentOrderLineItems"][0]["quantity"], 1)

    def test_held_lines_are_an_error(self):
        lines = {"gid://shopify/LineItem/11": 1}
        with self.assertRaises(FulfillmentError):
            raise_if_held([fulfillment_order(1, "ON_HOLD", [(11, 1)])], lines)

        raise_if_held([fulfillment_order(1, "CLOSED", [(11, 0)])], lines)

    def test_one_parcel_sends_one_number_and_link(self):
        tracking = get_tracking_info("FEDEXDEFAULT", "TRK1", "https://track.test/TRK1")
        self.assertEqual(tracking, {"company": "FedEx", "number": "TRK1", "url": "https://track.test/TRK1"})

    def test_many_parcels_send_numbers_and_links_in_pairs(self):
        tracking = get_tracking_info("USPS", "TRK1, TRK2", "https://track.test/1, https://track.test/2")
        self.assertEqual(tracking["numbers"], ["TRK1", "TRK2"])
        self.assertEqual(tracking["urls"], ["https://track.test/1", "https://track.test/2"])

    def test_links_that_do_not_pair_with_numbers_are_left_out(self):
        tracking = get_tracking_info("Acme Freight", "TRK1, TRK2", "https://track.test/1")
        self.assertEqual(tracking, {"company": "Acme Freight", "numbers": ["TRK1", "TRK2"]})


class TestShipmentFulfillment(IntegrationTestCase):
    def setUp(self):
        frappe.db.savepoint("shopify_fulfillment_test")
        self.addCleanup(frappe.db.rollback, save_point="shopify_fulfillment_test")
        self.addCleanup(delete_error_logs, set(frappe.get_all("Error Log", pluck="name")))
        self.settings = use_tracking_settings()
        self.graphql = self.patch_shopify()

    def test_tracking_is_sent_once(self):
        shipment = make_shipment([make_shopify_delivery_note(1001, {11: 2, None: 1}).name])

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Sent")
        self.assertEqual(shipments.send_shipment_tracking(shipment), "Sent")

        sent = [call for call in self.graphql.call_args_list if call.args[2] == "ShipmentFulfillmentCreate"]
        self.assertEqual(len(sent), 1)
        fulfillment = sent[0].args[1]["fulfillment"]
        self.assertEqual(
            fulfillment["lineItemsByFulfillmentOrder"][0]["fulfillmentOrderLineItems"],
            [{"id": "gid://shopify/FulfillmentOrderLineItem/111", "quantity": 2}],
        )
        self.assertEqual(fulfillment["trackingInfo"]["number"], "TRK1")
        self.assertTrue(fulfillment["notifyCustomer"])
        self.assertEqual(
            frappe.db.get_value("Shipment", shipment, "shopify_fulfillments"), f"#1001: {FULFILLMENT_ID}"
        )

    def test_rows_are_grouped_by_shopify_order(self):
        first = make_shopify_delivery_note(1001, {11: 2, 12: 1})
        second = make_shopify_delivery_note(1002, {21: 4, None: 3})

        orders = {order.order_name: order.lines for order in get_shopify_orders([first.name, second.name])}

        self.assertEqual(
            orders,
            {
                "#1001": {"gid://shopify/LineItem/11": 2, "gid://shopify/LineItem/12": 1},
                "#1002": {"gid://shopify/LineItem/21": 4},
            },
        )

    def test_refused_fulfillment_is_failed_with_a_comment(self):
        self.graphql.side_effect = shopify_answers(
            {
                "fulfillmentCreate": {
                    "fulfillment": None,
                    "userErrors": [{"message": "Line item is not <b>open</b>"}],
                }
            }
        )
        shipment = make_shipment([make_shopify_delivery_note(1001, {11: 2}).name])

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Failed")
        comment = frappe.get_last_doc("Comment", {"reference_name": shipment, "comment_type": "Comment"})
        self.assertIn("#1001: Line item is not &lt;b&gt;open&lt;/b&gt;", comment.content)

    def test_fulfilled_order_is_not_sent_again(self):
        self.graphql.side_effect = shopify_answers(remaining=0)
        shipment = make_shipment([make_shopify_delivery_note(1001, {11: 2}).name])

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Sent")
        self.assertEqual(self.graphql.call_count, 1)

    def test_order_of_a_shop_without_tracking_is_skipped(self):
        frappe.db.set_value("Shopify Integration Settings", self.settings, "send_shipment_tracking", 0)
        shipment = make_shipment([make_shopify_delivery_note(1001, {11: 2}).name])

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Skipped")
        self.graphql.assert_not_called()

    def test_order_that_a_3pl_fulfills_is_skipped_only_when_the_setting_is_on(self):
        note = make_shopify_delivery_note(1003, {31: 1})
        frappe.db.set_value(
            "Sales Order", note.items[0].against_sales_order, "custom_extensiv_order_number", "EXT-1"
        )
        shipment = make_shipment([note.name])

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Sent")  # the setting is off

        frappe.db.set_value("Shipment", shipment, "shopify_fulfillment_status", None)
        frappe.db.set_value("Shipment", shipment, "shopify_fulfillments", None)
        frappe.db.set_value("Shopify Integration Settings", self.settings, "skip_3pl_orders", 1)
        self.graphql.reset_mock()

        self.assertEqual(shipments.send_shipment_tracking(shipment), "Skipped")
        self.graphql.assert_not_called()

    def test_job_sends_only_new_shipments(self):
        delivery_note = make_shopify_delivery_note(1001, {11: 2}).name
        new = make_shipment([delivery_note])
        failed = make_shipment([delivery_note])
        frappe.db.set_value("Shipment", failed, "shopify_fulfillment_status", "Failed")

        with patch.object(frappe.db, "commit"):
            shipments.send_tracking_job()

        self.assertEqual(frappe.db.get_value("Shipment", new, "shopify_fulfillment_status"), "Sent")
        self.assertEqual(frappe.db.get_value("Shipment", failed, "shopify_fulfillment_status"), "Failed")

    def test_user_without_write_cannot_send(self):
        shipment = make_shipment([make_shopify_delivery_note(1001, {11: 2}).name])
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")

        with self.assertRaises(frappe.PermissionError):
            shipments.send_shipment_tracking(shipment)

    def patch_shopify(self):
        session = patch.object(shopify_api, "shopify_session", return_value=nullcontext())
        graphql = patch.object(shopify_api, "execute_graphql", side_effect=shopify_answers())
        session.start()
        self.addCleanup(session.stop)
        mock = graphql.start()
        self.addCleanup(graphql.stop)
        return mock


def shopify_answers(create_result: dict | None = None, remaining: int = 5):
    """A fake execute_graphql: one open fulfillment order with lines 11, 12 and 21."""
    create_result = create_result or {
        "fulfillmentCreate": {"fulfillment": {"id": FULFILLMENT_ID}, "userErrors": []}
    }

    def answer(query, variables, operation_name, **kwargs):
        if operation_name == "ShipmentFulfillmentCreate":
            return {"data": create_result}
        order = {
            "fulfillmentOrders": {
                "nodes": [fulfillment_order(1, "OPEN", [(11, remaining), (12, remaining), (21, remaining)])]
            }
        }
        return {"data": {"order": order}}

    return answer


def use_tracking_settings() -> str:
    """Let the first Shopify Integration Settings, and only that one, send tracking. The test rolls it back."""
    names = frappe.get_all("Shopify Integration Settings", pluck="name", order_by="name")
    if not names:  # a new CI site has no settings yet
        names = [make_settings().name]
    for name in names[1:]:
        frappe.db.set_value("Shopify Integration Settings", name, "send_shipment_tracking", 0)

    frappe.db.set_value(
        "Shopify Integration Settings",
        names[0],
        {
            "enabled": 1,
            "send_shipment_tracking": 1,
            "notify_customer": 1,
            "marketplace": MARKETPLACE,
            "company": COMPANY,
        },
    )
    return names[0]
