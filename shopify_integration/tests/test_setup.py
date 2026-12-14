"""The server side of the Shopify Setup page."""

import json
from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import setup
from shopify_integration.tests.base import ShopifyTestCase, get_account, get_warehouse


def shop_response(*scopes: str) -> dict:
    return {
        "data": {
            "shop": {"name": "Test Shop", "currencyCode": "USD"},
            "currentAppInstallation": {"accessScopes": [{"handle": scope} for scope in scopes]},
        }
    }


class TestSetup(ShopifyTestCase):
    def test_store_list_has_the_store(self):
        names = [store.name for store in setup.get_stores()]

        self.assertIn(self.settings.name, names)

    def test_store_values_mask_the_access_token(self):
        values = setup.get_store(self.settings.name)

        self.assertEqual(values["access_token"], setup.MASK)
        self.assertEqual(values["company"], self.settings.company)

    def test_masked_access_token_keeps_the_saved_one(self):
        before = self.settings.get_password("access_token")

        setup.save_store(json.dumps({"access_token": setup.MASK, "delivery_days": 9}), self.settings.name)

        self.assertEqual(
            frappe.get_doc(setup.SETTINGS, self.settings.name).get_password("access_token"), before
        )

    def test_save_sets_a_feature_and_its_locations(self):
        warehouse = get_warehouse("Finished Goods")
        values = {
            "sync_stock": 1,
            "stock_sync_minutes": 15,
            "warehouse_locations": [{"warehouse": warehouse, "location_id": "123", "sync_stock": 1}],
        }

        setup.save_store(values, self.settings.name)

        doc = frappe.get_doc(setup.SETTINGS, self.settings.name)
        self.assertEqual(doc.sync_stock, 1)
        self.assertEqual(
            [(row.warehouse, row.location_id) for row in doc.warehouse_locations], [(warehouse, "123")]
        )

    def test_save_sets_the_taxjar_tax_handling(self):
        setup.save_store({"tax_handling": "Calculated and Filed Elsewhere"}, self.settings.name)

        self.assertEqual(
            frappe.db.get_value(setup.SETTINGS, self.settings.name, "tax_handling"),
            "Calculated and Filed Elsewhere",
        )
        self.assertEqual(
            setup.get_store(self.settings.name)["tax_handling"], "Calculated and Filed Elsewhere"
        )

    def test_save_keeps_the_location_name(self):
        values = {
            "warehouse_locations": [
                {"warehouse": get_warehouse("Finished Goods"), "location_id": "123", "location_name": "Main"}
            ],
        }

        setup.save_store(values, self.settings.name)

        doc = frappe.get_doc(setup.SETTINGS, self.settings.name)
        self.assertEqual(doc.warehouse_locations[0].location_name, "Main")

    def test_save_sets_the_payouts_and_their_accounts(self):
        bank, clearing = get_account("Bank"), get_account("Chargeable")
        expense = frappe.db.get_value(
            "Account", {"company": self.settings.company, "is_group": 0, "root_type": "Expense"}
        )
        values = {
            "sync_payouts": 1,
            "payouts_from": "2026-11-02",
            "make_payout_journal_entries": 1,
            "payout_bank_account": bank,
            "payout_clearing_account": clearing,
            "payout_fee_account": expense,
        }

        setup.save_store(values, self.settings.name)

        stored = setup.get_store(self.settings.name)
        self.assertEqual(
            {field: stored[field] for field in values}, {**values, "payouts_from": stored["payouts_from"]}
        )
        self.assertEqual(str(stored["payouts_from"]), "2026-11-02")

    def test_save_leaves_out_fields_that_the_page_does_not_set(self):
        setup.save_store({"last_stock_sync": "2020-01-01 00:00:00"}, self.settings.name)

        self.assertIsNone(frappe.db.get_value(setup.SETTINGS, self.settings.name, "last_stock_sync"))

    def test_save_cannot_rename_the_store(self):
        name = setup.save_store({"shop_name": "other-shop"}, self.settings.name)

        self.assertEqual(name, self.settings.name)
        self.assertEqual(frappe.db.get_value(setup.SETTINGS, name, "shop_name"), self.settings.shop_name)

    def test_save_validates_as_the_form_does(self):
        values = {"sync_stock": 1, "warehouse_locations": []}

        self.assertRaises(frappe.ValidationError, setup.save_store, values, self.settings.name)

    def test_filter_in_place_of_a_name_is_refused(self):
        # Frappe's type check refuses the dict before check_name sees it. Either refusal is right.
        self.assertRaises(
            (frappe.ValidationError, frappe.FrappeTypeError), setup.get_store, {"name": ["!=", ""]}
        )

    def test_connection_lists_the_scopes_that_the_features_miss(self):
        with patch.object(
            setup, "execute_graphql", return_value=shop_response("read_orders", "read_inventory")
        ):
            result = setup.test_connection({"api_version": "2026-10", "sync_stock": 1}, self.settings.name)

        self.assertEqual(result["shop"], "Test Shop")
        self.assertEqual(result["missing_scopes"], ["write_inventory", "read_locations"])

    def test_connection_needs_a_token_for_a_new_store(self):
        values = {"shop_name": "new-shop", "api_version": "2026-10", "access_token": setup.MASK}

        self.assertRaises(frappe.ValidationError, setup.test_connection, values)

    def test_connection_refuses_an_api_version_that_is_not_stable(self):
        with patch.object(setup, "execute_graphql") as execute:
            self.assertRaises(
                frappe.ValidationError, setup.test_connection, {"api_version": "2026-7"}, self.settings.name
            )
        execute.assert_not_called()

    def test_settings_refuse_an_api_version_that_is_not_stable(self):
        self.settings.api_version = "2026-08"
        self.assertRaises(frappe.ValidationError, self.settings.save)

    def test_settings_accept_a_stable_api_version(self):
        self.settings.api_version = " 2026-10 "
        self.settings.save()
        self.assertEqual(self.settings.api_version, "2026-10")

    def test_locations_are_given_by_number(self):
        response = {"data": {"locations": {"nodes": [{"id": "gid://shopify/Location/77", "name": "Main"}]}}}
        with patch.object(setup, "execute_graphql", return_value=response):
            locations = setup.get_locations({"api_version": "2026-10"}, self.settings.name)

        self.assertEqual(locations, [{"location_id": "77", "name": "Main"}])
