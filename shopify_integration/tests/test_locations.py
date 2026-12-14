from contextlib import nullcontext
from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import locations
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item

SKU = "_Test Shopify Location Item"


def fulfillment_order(number: int, location: int, items: list[tuple[int, int]], status: str = "OPEN") -> dict:
    """items: (Shopify line item number, remaining quantity)."""
    return {
        "id": f"gid://shopify/FulfillmentOrder/{number}",
        "status": status,
        "assignedLocation": {"location": {"id": f"gid://shopify/Location/{location}"}},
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


def wanted(location: int, qty: int) -> dict:
    return {"location": f"gid://shopify/Location/{location}", "qty": qty}


class TestPlanMoves(ShopifyTestCase):
    def test_lines_move_to_the_wanted_location_in_one_move(self):
        orders = [fulfillment_order(1, 999, [(1, 2), (2, 1)])]
        lines = {"gid://shopify/LineItem/1": wanted(123, 2), "gid://shopify/LineItem/2": wanted(123, 1)}

        (move,) = locations.plan_moves(orders, lines)

        self.assertEqual(move["id"], "gid://shopify/FulfillmentOrder/1")
        self.assertEqual(move["newLocationId"], "gid://shopify/Location/123")
        self.assertEqual(
            move["fulfillmentOrderLineItems"],
            [
                {"id": "gid://shopify/FulfillmentOrderLineItem/11", "quantity": 2},
                {"id": "gid://shopify/FulfillmentOrderLineItem/12", "quantity": 1},
            ],
        )

    def test_lines_that_are_there_already_stay(self):
        orders = [fulfillment_order(1, 123, [(1, 2)])]

        self.assertEqual(locations.plan_moves(orders, {"gid://shopify/LineItem/1": wanted(123, 2)}), [])

    def test_lines_for_two_locations_are_two_moves(self):
        orders = [fulfillment_order(1, 999, [(1, 2), (2, 1)])]
        lines = {"gid://shopify/LineItem/1": wanted(123, 2), "gid://shopify/LineItem/2": wanted(456, 1)}

        moves = locations.plan_moves(orders, lines)

        self.assertEqual(
            [move["newLocationId"] for move in moves],
            ["gid://shopify/Location/123", "gid://shopify/Location/456"],
        )

    def test_quantity_stops_at_what_shopify_has_left(self):
        orders = [fulfillment_order(1, 999, [(1, 1)])]

        (move,) = locations.plan_moves(orders, {"gid://shopify/LineItem/1": wanted(123, 5)})

        self.assertEqual(move["fulfillmentOrderLineItems"][0]["quantity"], 1)

    def test_closed_fulfillment_orders_and_other_lines_are_left_out(self):
        orders = [fulfillment_order(1, 999, [(1, 2)], status="CLOSED"), fulfillment_order(2, 999, [(7, 2)])]

        self.assertEqual(locations.plan_moves(orders, {"gid://shopify/LineItem/1": wanted(123, 2)}), [])

    def test_location_id_is_a_number_or_a_full_id(self):
        self.assertEqual(locations.get_location_id(" 123 "), "gid://shopify/Location/123")
        self.assertEqual(locations.get_location_id("gid://shopify/Location/9"), "gid://shopify/Location/9")


class TestMoveFulfillmentOrders(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.settings.append(
            "warehouse_locations", {"warehouse": self.settings.backlog_warehouse, "location_id": "123"}
        )
        self.settings.db_set("move_fulfillment_orders", 1)
        self.settings.save()
        import_order(self.settings, payloads.taxed_order(8801, (SKU, SKU)))
        self.order = frappe.db.get_value("Sales Order", {"marketplace_order_id": "#8801"})

    def run_move(self, move_errors: list | None = None):
        def answer(query, variables, operation_name, **kwargs):
            if operation_name == "FulfillmentOrderLocations":
                nodes = [fulfillment_order(1, 999, [(1, 2), (2, 1)])]
                return {"data": {"order": {"fulfillmentOrders": {"nodes": nodes}}}}
            return {"data": {"fulfillmentOrderMove": {"userErrors": move_errors or []}}}

        with (
            patch.object(locations, "shopify_session", return_value=nullcontext()),
            patch.object(locations, "execute_graphql", side_effect=answer) as graphql,
        ):
            locations.move_fulfillment_orders(self.order, self.settings.name)
        return graphql

    def test_fulfillment_order_moves_to_the_location_of_the_warehouse(self):
        graphql = self.run_move()

        moves = [call for call in graphql.call_args_list if call.args[2] == "FulfillmentOrderMove"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].args[1]["newLocationId"], "gid://shopify/Location/123")
        self.assertEqual(moves[0].kwargs["max_retries"], 1)

    def test_nothing_is_asked_of_shopify_for_a_warehouse_without_a_location(self):
        self.settings.set("warehouse_locations", [])
        self.settings.save()

        graphql = self.run_move()

        graphql.assert_not_called()

    def test_what_shopify_refuses_is_reported(self):
        self.run_move([{"field": None, "message": "Location is not active"}])

        error = frappe.db.get_value(
            "Error Log", {"method": "Shopify #8801: fulfillment order not moved"}, "error"
        )
        self.assertIn("Location is not active", error)
        self.sendmail.assert_called_once()

    def test_submit_of_a_shopify_order_queues_the_move_after_commit(self):
        document = frappe.get_doc("Sales Order", self.order)

        with patch.object(frappe, "enqueue") as enqueue:
            locations.on_sales_order_submit(document)

        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["sales_order"], self.order)
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

    def test_nothing_is_queued_when_cleared_or_for_an_order_that_is_not_from_shopify(self):
        document = frappe.get_doc("Sales Order", self.order)
        other = frappe.get_doc("Sales Order", self.order)
        other.custom_shopify_order_id_number = None

        with patch.object(frappe, "enqueue") as enqueue:
            locations.on_sales_order_submit(other)
            self.settings.db_set("move_fulfillment_orders", 0)
            locations.on_sales_order_submit(document)

        enqueue.assert_not_called()
