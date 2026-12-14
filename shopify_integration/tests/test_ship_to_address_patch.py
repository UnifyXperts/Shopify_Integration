import frappe

from shopify_integration.patches import make_shopify_ship_to_addresses_shipping
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item

SKUS = ("_Test Shopify Widget A", "_Test Shopify Widget B")


class TestShipToAddressPatch(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        for sku in SKUS:
            make_stock_item(sku)

    def test_patch_makes_old_ship_to_addresses_shipping_addresses(self):
        import_order(self.settings, payloads.taxed_order(7106, SKUS))
        address = frappe.db.get_value(
            "Sales Order", {"marketplace_order_id": "#7106"}, "shipping_address_name"
        )
        frappe.db.set_value("Address", address, {"address_type": "Billing", "is_shipping_address": 0})

        make_shopify_ship_to_addresses_shipping.execute()
        make_shopify_ship_to_addresses_shipping.execute()  # safe to run again

        self.assertEqual(
            frappe.db.get_value("Address", address, ["address_type", "is_shipping_address"]), ("Shipping", 1)
        )
