from unittest.mock import patch

import frappe

from shopify_integration.patches import migrate_settings_for_order_sync
from shopify_integration.tests.base import ShopifyTestCase

EXCLUDE_TABLE = "Shopify Status To Exclude"


class TestSettingsPatch(ShopifyTestCase):
    def run_patch(self):
        with patch.object(frappe, "reload_doc"):  # reloading a doctype commits
            migrate_settings_for_order_sync.execute()
        self.settings.reload()

    def test_hold_in_the_old_exclude_table_turns_on_skip_orders_on_hold(self):
        if not frappe.db.table_exists(EXCLUDE_TABLE):
            self.skipTest("The old exclude table is already gone.")

        self.add_exclude_row("ON_HOLD")
        self.assertFalse(self.settings.skip_orders_on_hold)

        self.run_patch()

        self.assertTrue(self.settings.skip_orders_on_hold)

    def test_other_statuses_in_the_old_exclude_table_are_not_carried_over(self):
        if not frappe.db.table_exists(EXCLUDE_TABLE):
            self.skipTest("The old exclude table is already gone.")

        self.add_exclude_row("SCHEDULED")

        self.run_patch()

        self.assertFalse(self.settings.skip_orders_on_hold)

    def test_patch_works_when_the_old_exclude_table_is_gone(self):
        with patch.object(frappe.db, "table_exists", return_value=False):
            self.run_patch()

        self.assertFalse(self.settings.skip_orders_on_hold)

    def add_exclude_row(self, status: str) -> None:
        frappe.db.sql(
            f"insert into `tab{EXCLUDE_TABLE}` (name, parent, parenttype, parentfield, shopify_fulfillment_status)"
            " values (%s, %s, %s, %s, %s)",
            (f"_test-{status}", self.settings.name, "Shopify Integration Settings", "x", status),
        )
