from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.utils import add_days, today

from shopify_integration.shopify_selling import sync
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import (
    ShopifyTestCase,
    make_settings,
    make_stock_item,
)

SKU = "_Test Shopify Sync Item"


def page(orders: list[dict], end_cursor: str | None) -> dict:
    return {
        "data": {
            "orders": {
                "edges": [{"node": order} for order in orders],
                "pageInfo": {"hasNextPage": bool(end_cursor), "endCursor": end_cursor},
            }
        }
    }


class TestSync(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)

    def test_fetch_follows_the_pages(self):
        first, second = {"name": "#1"}, {"name": "#2"}
        pages = [page([first], "cursor-1"), page([second], None)]

        with (
            patch.object(sync, "shopify_session", return_value=nullcontext()),
            patch.object(sync, "execute_graphql", side_effect=pages) as graphql,
        ):
            orders = sync.fetch_orders(self.settings, "2026-10-01")

        self.assertEqual(orders, [first, second])
        first_call, second_call = graphql.call_args_list
        self.assertEqual(
            first_call.args[1]["order_query"], "(created_at:>=2026-10-01) AND (-status:CANCELLED)"
        )
        self.assertNotIn("after", first_call.args[1])
        self.assertEqual(second_call.args[1]["after"], "cursor-1")
        self.assertEqual(second_call.args[2], "GetOrdersInfo")

    def test_a_bad_order_does_not_stop_the_orders_after_it(self):
        bad = payloads.order(9001, [payloads.line(1, "NO-SUCH-SKU", 1, "10")])
        good = payloads.order(9002, [payloads.line(1, SKU, 1, "10")])

        with patch.object(sync, "fetch_orders", return_value=[bad, good]):
            sync.sync_orders(self.settings.name, "2026-10-01")

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#9001"}))
        self.assertTrue(frappe.db.exists("Sales Order", {"marketplace_order_id": "#9002"}))

    def test_a_failed_fetch_is_reported_and_not_raised(self):
        with patch.object(sync, "fetch_orders", side_effect=ValueError("Shopify said no")):
            sync.sync_orders(self.settings.name, "2026-10-01")

        title = "Shopify _test-shop: orders not fetched"
        self.assertIn("Shopify said no", frappe.db.get_value("Error Log", {"method": title}, "error"))
        self.sendmail.assert_called_once()

    def test_job_syncs_the_last_days_of_each_enabled_shop(self):
        self.settings.db_set("order_sync_duration", 4)
        make_settings(shop_name="_test-off", enabled=0)

        with patch.object(frappe, "enqueue") as enqueue:
            sync.order_sync_job()

        queued = {call.kwargs["settings_name"]: call.kwargs["start_date"] for call in enqueue.call_args_list}
        self.assertEqual(queued["_test-shop"], add_days(today(), -4))
        self.assertNotIn("_test-off", queued)

    def test_button_syncs_from_the_start_date(self):
        self.settings.db_set("order_syncing_start_date", "2026-09-01")

        with patch.object(frappe, "enqueue") as enqueue:
            sync.sync_orders_from_start_date(self.settings.name)

        kwargs = enqueue.call_args.kwargs
        self.assertEqual(kwargs["start_date"], "2026-09-01")
        self.assertEqual(kwargs["job_id"], "shopify_order_sync::_test-shop")
        self.assertTrue(kwargs["deduplicate"])

    def test_button_needs_an_enabled_shop_and_a_start_date(self):
        with patch.object(frappe, "enqueue") as enqueue:
            with self.assertRaises(frappe.ValidationError):
                sync.sync_orders_from_start_date(self.settings.name)  # no start date

            self.settings.db_set({"order_syncing_start_date": "2026-09-01", "enabled": 0})
            with self.assertRaises(frappe.ValidationError):
                sync.sync_orders_from_start_date(self.settings.name)  # not enabled

        enqueue.assert_not_called()

    def test_button_needs_write_permission(self):
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")

        with self.assertRaises(frappe.PermissionError):
            sync.sync_orders_from_start_date(self.settings.name)
