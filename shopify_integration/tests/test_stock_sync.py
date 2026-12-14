"""The stock sync: the on hand (or available) quantities in Shopify are set to the stock in ERPNext."""

from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from shopify_integration.shopify_selling import stock
from shopify_integration.tests.base import ShopifyTestCase, get_warehouse, make_stock_item
from shopify_integration.tests.fixtures import COMPANY

SKU = "_Test Shopify Stock Item"
OTHER_SKU = "_Test Shopify Stock Other Item"
LOCATION = "gid://shopify/Location/123"


def receive(item_code: str, qty: int, warehouse: str) -> None:
    entry = frappe.get_doc(
        doctype="Stock Entry",
        stock_entry_type="Material Receipt",
        company=COMPANY,
        items=[{"item_code": item_code, "qty": qty, "t_warehouse": warehouse, "basic_rate": 10}],
    )
    entry.insert()
    entry.submit()


def level(sku: str | None, on_hand: int, available: int | None = None) -> dict:
    """The inventory of an item. With no orders held, the available quantity is the on hand quantity."""
    return {
        "item": {"id": f"gid://shopify/InventoryItem/{sku}", "sku": sku},
        "quantities": [
            {"name": "on_hand", "quantity": on_hand},
            {"name": "available", "quantity": on_hand if available is None else available},
        ],
    }


def page(*levels: dict, next_cursor: str | None = None) -> dict:
    return {
        "data": {
            "location": {
                "inventoryLevels": {
                    "nodes": list(levels),
                    "pageInfo": {"hasNextPage": bool(next_cursor), "endCursor": next_cursor},
                }
            }
        }
    }


class StockSyncTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.warehouse = get_warehouse("Finished Goods")
        self.settings.append(
            "warehouse_locations", {"warehouse": self.warehouse, "location_id": "123", "sync_stock": 1}
        )
        self.settings.update({"sync_stock": 1, "stock_sync_minutes": 30})
        self.settings.save()
        self.sent = []
        self.keys = []
        self.sent_names = []

    def run_sync(self, *pages: dict, errors: list[dict] | None = None) -> None:
        """The pages are what Shopify returns for the inventory of the location, one for each call."""
        remaining = list(pages)

        def execute(query, variables=None, operation_name=None, max_retries=3):
            if operation_name == "LocationInventory":
                return remaining.pop(0)
            self.sent.append(variables["input"]["quantities"])
            self.keys.append(variables["idempotencyKey"])
            self.sent_names.append(variables["input"]["name"])
            return {"data": {"inventorySetQuantities": {"userErrors": errors or []}}}

        with (
            patch.object(stock, "execute_graphql", side_effect=execute),
            patch.object(stock, "shopify_session", return_value=nullcontext()),
        ):
            stock.sync_stock(self.settings.name)

    def get_result(self) -> str:
        return frappe.db.get_value("Shopify Integration Settings", self.settings.name, "stock_sync_result")


class TestStockSync(StockSyncTestCase):
    def test_on_hand_is_set_to_the_stock_in_erpnext(self):
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 3)))

        self.assertEqual(
            self.sent,
            [
                [
                    {
                        "inventoryItemId": f"gid://shopify/InventoryItem/{SKU}",
                        "locationId": LOCATION,
                        "quantity": 7,
                        "changeFromQuantity": None,
                    }
                ]
            ],
        )
        self.assertEqual(len(self.keys), 1)
        self.assertTrue(self.keys[0])
        self.assertIn("Set 1 quantities.", self.get_result())

    def test_nothing_is_sent_when_the_quantity_is_the_same(self):
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 7)))

        self.assertEqual(self.sent, [])
        self.assertIn("Set 0 quantities.", self.get_result())

    def test_item_without_stock_is_set_to_zero(self):
        self.run_sync(page(level(SKU, 5)))

        self.assertEqual(self.sent[0][0]["quantity"], 0)

    def test_item_that_erpnext_does_not_have_is_left_alone(self):
        self.run_sync(page(level("NO-SUCH-SKU", 5)))

        self.assertEqual(self.sent, [])
        self.assertIn("Skipped 1 items that ERPNext does not have", self.get_result())

    def test_item_without_a_sku_is_left_alone(self):
        self.run_sync(page(level(None, 5)))

        self.assertEqual(self.sent, [])

    def test_stock_below_zero_is_sent_as_zero(self):
        receive(SKU, 1, self.warehouse)
        frappe.db.set_value("Bin", {"item_code": SKU, "warehouse": self.warehouse}, "actual_qty", -2)

        self.run_sync(page(level(SKU, 4)))

        self.assertEqual(self.sent[0][0]["quantity"], 0)

    def test_only_the_warehouses_of_the_location_count(self):
        other = get_warehouse("Stores")
        receive(SKU, 4, self.warehouse)
        receive(SKU, 9, other)  # not in the Locations table

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 4)

    def test_warehouses_that_share_a_location_are_added(self):
        other = get_warehouse("Stores")
        self.settings.append(
            "warehouse_locations", {"warehouse": other, "location_id": "123", "sync_stock": 1}
        )
        self.settings.save()
        receive(SKU, 4, self.warehouse)
        receive(SKU, 3, other)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 7)

    def test_row_that_does_not_sync_stock_is_left_out(self):
        other = get_warehouse("Stores")
        self.settings.append(
            "warehouse_locations", {"warehouse": other, "location_id": "123", "sync_stock": 0}
        )
        self.settings.save()
        receive(SKU, 4, self.warehouse)
        receive(SKU, 3, other)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 4)

    def set_bin(self, **values) -> None:
        frappe.db.set_value("Bin", {"item_code": SKU, "warehouse": self.warehouse}, values)

    def test_projected_qty_is_sent_when_selected(self):
        self.settings.warehouse_locations[0].stock_quantity = "Projected Qty"
        self.settings.save()
        receive(SKU, 7, self.warehouse)
        self.set_bin(projected_qty=4)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 4)

    def test_projected_qty_sets_the_available_quantity(self):
        self.settings.warehouse_locations[0].stock_quantity = "Projected Qty"
        self.settings.save()
        receive(SKU, 7, self.warehouse)
        self.set_bin(projected_qty=4)

        self.run_sync(page(level(SKU, 9, available=6)))

        self.assertEqual(self.sent_names, ["available"])
        self.assertEqual(self.sent[0][0]["quantity"], 4)

    def test_projected_qty_is_compared_with_the_available_quantity(self):
        """On hand is above the Projected Qty because Shopify holds orders. Available is right, so nothing is sent."""
        self.settings.warehouse_locations[0].stock_quantity = "Projected Qty"
        self.settings.save()
        receive(SKU, 7, self.warehouse)
        self.set_bin(projected_qty=4)

        self.run_sync(page(level(SKU, 6, available=4)))

        self.assertEqual(self.sent, [])

    def test_actual_qty_sets_the_on_hand_quantity(self):
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 9, available=7)))

        self.assertEqual(self.sent_names, ["on_hand"])
        self.assertEqual(self.sent[0][0]["quantity"], 7)

    def test_reserved_stock_sets_the_on_hand_quantity(self):
        self.settings.warehouse_locations[0].stock_quantity = "Actual Qty - Reserved Stock"
        self.settings.save()
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent_names, ["on_hand"])

    def test_reserved_stock_is_taken_from_the_actual_qty_when_selected(self):
        self.settings.warehouse_locations[0].stock_quantity = "Actual Qty - Reserved Stock"
        self.settings.save()
        receive(SKU, 7, self.warehouse)
        self.set_bin(reserved_stock=3)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 4)

    def test_actual_qty_is_sent_by_default(self):
        receive(SKU, 7, self.warehouse)
        self.set_bin(projected_qty=4, reserved_stock=3)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 7)

    def test_buffer_is_kept_back_from_shopify(self):
        self.settings.warehouse_locations[0].stock_buffer = 2
        self.settings.save()
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], 5)

    def test_buffer_larger_than_the_stock_sends_zero(self):
        self.settings.warehouse_locations[0].stock_buffer = 10
        self.settings.save()
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 3)))

        self.assertEqual(self.sent[0][0]["quantity"], 0)

    def test_each_row_has_its_own_buffer(self):
        other = get_warehouse("Stores")
        self.settings.warehouse_locations[0].stock_buffer = 1
        self.settings.append(
            "warehouse_locations",
            {"warehouse": other, "location_id": "123", "sync_stock": 1, "stock_buffer": 2},
        )
        self.settings.save()
        receive(SKU, 5, self.warehouse)
        receive(SKU, 6, other)

        self.run_sync(page(level(SKU, 0)))

        self.assertEqual(self.sent[0][0]["quantity"], (5 - 1) + (6 - 2))

    def test_group_warehouse_counts_the_warehouses_below_it(self):
        other = get_warehouse("Stores")
        group = frappe.db.get_value("Warehouse", self.warehouse, "parent_warehouse")
        self.settings.set("warehouse_locations", [])
        self.settings.append(
            "warehouse_locations", {"warehouse": group, "location_id": "123", "sync_stock": 1}
        )
        self.settings.save()
        receive(SKU, 4, self.warehouse)
        receive(SKU, 3, other)

        self.run_sync(page(level(SKU, 0)))

        self.assertGreaterEqual(self.sent[0][0]["quantity"], 7)

    def test_item_with_no_stock_record_is_left_alone_when_zeroing_is_cleared(self):
        self.settings.db_set("stock_zero_empty", 0)

        self.run_sync(page(level(SKU, 5)))

        self.assertEqual(self.sent, [])
        self.assertIn("Skipped 1 items", self.get_result())

    def test_item_with_stock_is_still_set_when_zeroing_is_cleared(self):
        self.settings.db_set("stock_zero_empty", 0)
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 3)))

        self.assertEqual(self.sent[0][0]["quantity"], 7)

    def test_every_page_of_the_inventory_is_synced(self):
        make_stock_item(OTHER_SKU)
        receive(SKU, 2, self.warehouse)
        receive(OTHER_SKU, 3, self.warehouse)

        self.run_sync(page(level(SKU, 0), next_cursor="next"), page(level(OTHER_SKU, 0)))

        self.assertEqual([call[0]["quantity"] for call in self.sent], [2, 3])

    def test_shopify_error_is_reported_and_counted(self):
        receive(SKU, 7, self.warehouse)

        self.run_sync(page(level(SKU, 3)), errors=[{"field": None, "message": "Item is not stocked"}])

        title = f"Shopify {self.settings.name}: stock not synced"
        self.assertTrue(frappe.db.exists("Error Log", {"method": title}))
        self.assertIn("1 locations failed.", self.get_result())

    def test_refusal_of_the_whole_call_is_reported_with_the_message_of_shopify(self):
        receive(SKU, 7, self.warehouse)
        refusal = {
            "data": {"inventorySetQuantities": None},
            "errors": [
                {
                    "message": "Access denied for inventorySetQuantities field. Required access: write_inventory."
                }
            ],
        }
        remaining = [page(level(SKU, 3))]

        def execute(query, variables=None, operation_name=None, max_retries=3):
            return remaining.pop(0) if operation_name == "LocationInventory" else refusal

        with (
            patch.object(stock, "execute_graphql", side_effect=execute),
            patch.object(stock, "shopify_session", return_value=nullcontext()),
        ):
            stock.sync_stock(self.settings.name)

        title = f"Shopify {self.settings.name}: stock not synced"
        error = frappe.db.get_value("Error Log", {"method": title}, "error")
        self.assertIn("Required access: write_inventory", error)
        self.assertIn("1 locations failed.", self.get_result())

    def test_location_that_shopify_does_not_know_is_reported(self):
        self.run_sync({"data": {"location": None}})

        title = f"Shopify {self.settings.name}: stock not synced"
        self.assertTrue(frappe.db.exists("Error Log", {"method": title}))


class TestStockSyncJob(StockSyncTestCase):
    def queued(self) -> list[dict]:
        with patch.object(frappe, "enqueue") as enqueue:
            stock.stock_sync_job()
        return [call.kwargs for call in enqueue.call_args_list]

    def test_first_sync_is_queued(self):
        (call,) = self.queued()
        self.assertEqual(call["settings_name"], self.settings.name)
        self.assertEqual(call["job_id"], f"shopify_stock_sync::{self.settings.name}")

    def test_sync_is_not_queued_before_the_interval_has_passed(self):
        self.settings.db_set("last_stock_sync", add_to_date(now_datetime(), minutes=-10))

        self.assertEqual(self.queued(), [])

    def test_sync_is_queued_after_the_interval_has_passed(self):
        self.settings.db_set("last_stock_sync", add_to_date(now_datetime(), minutes=-31))

        self.assertEqual(len(self.queued()), 1)

    def test_nothing_is_queued_when_cleared(self):
        self.settings.db_set("sync_stock", 0)

        self.assertEqual(self.queued(), [])

    def test_button_queues_a_sync_before_the_interval_has_passed(self):
        self.settings.db_set("last_stock_sync", now_datetime())

        with patch.object(frappe, "enqueue") as enqueue:
            stock.sync_stock_now(self.settings.name)

        kwargs = enqueue.call_args.kwargs
        self.assertEqual(kwargs["settings_name"], self.settings.name)
        self.assertEqual(kwargs["job_id"], f"shopify_stock_sync::{self.settings.name}")

    def test_button_says_so_when_a_sync_is_already_queued(self):
        with patch.object(frappe, "enqueue", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                stock.sync_stock_now(self.settings.name)

    def test_button_needs_the_stock_sync_to_be_selected(self):
        self.settings.db_set("sync_stock", 0)

        with patch.object(frappe, "enqueue") as enqueue:
            with self.assertRaises(frappe.ValidationError):
                stock.sync_stock_now(self.settings.name)

        enqueue.assert_not_called()

    def test_button_needs_the_shop_to_be_enabled(self):
        self.settings.db_set("enabled", 0)

        with patch.object(frappe, "enqueue") as enqueue:
            with self.assertRaises(frappe.ValidationError):
                stock.sync_stock_now(self.settings.name)

        enqueue.assert_not_called()


class TestStockSyncSettings(StockSyncTestCase):
    def test_setting_needs_a_location(self):
        self.settings.set("warehouse_locations", [])

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_setting_needs_a_row_that_syncs_stock(self):
        self.settings.warehouse_locations[0].sync_stock = 0

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_warehouse_in_two_rows_is_refused(self):
        self.settings.append(
            "warehouse_locations", {"warehouse": self.warehouse, "location_id": "456", "sync_stock": 1}
        )

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_warehouse_in_a_row_and_below_a_group_row_is_refused(self):
        group = frappe.db.get_value("Warehouse", self.warehouse, "parent_warehouse")
        self.settings.append(
            "warehouse_locations", {"warehouse": group, "location_id": "456", "sync_stock": 1}
        )

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_location_that_mixes_projected_qty_with_another_quantity_is_refused(self):
        self.settings.append(
            "warehouse_locations",
            {
                "warehouse": get_warehouse("Stores"),
                "location_id": "123",
                "sync_stock": 1,
                "stock_quantity": "Projected Qty",
            },
        )

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_location_whose_rows_all_use_projected_qty_is_allowed(self):
        self.settings.warehouse_locations[0].stock_quantity = "Projected Qty"
        self.settings.append(
            "warehouse_locations",
            {
                "warehouse": get_warehouse("Stores"),
                "location_id": "123",
                "sync_stock": 1,
                "stock_quantity": "Projected Qty",
            },
        )

        self.settings.save()

    def test_different_locations_may_use_different_quantities(self):
        self.settings.append(
            "warehouse_locations",
            {
                "warehouse": get_warehouse("Stores"),
                "location_id": "456",
                "sync_stock": 1,
                "stock_quantity": "Projected Qty",
            },
        )

        self.settings.save()

    def test_row_that_does_not_sync_stock_may_repeat_a_warehouse(self):
        self.settings.append(
            "warehouse_locations", {"warehouse": self.warehouse, "location_id": "456", "sync_stock": 0}
        )

        self.settings.save()

    def test_new_row_does_not_sync_stock_until_it_is_selected(self):
        self.settings.append(
            "warehouse_locations", {"warehouse": get_warehouse("Stores"), "location_id": "456"}
        )
        self.settings.save()

        saved = frappe.get_doc("Shopify Integration Settings", self.settings.name)

        self.assertFalse(saved.warehouse_locations[-1].sync_stock)
        self.assertTrue(saved.warehouse_locations[0].sync_stock)

    def test_buffer_cannot_be_negative(self):
        self.settings.warehouse_locations[0].stock_buffer = -1

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()

    def test_interval_is_at_least_five_minutes(self):
        self.settings.stock_sync_minutes = 2

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()
