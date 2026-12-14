"""The custom fields that the app adds to the Sales Order."""

import frappe
from frappe.modules.utils import sync_customizations

from shopify_integration.tests.base import ShopifyTestCase


class TestSalesOrderFields(ShopifyTestCase):
    def test_3pl_number_shows_only_when_it_has_a_value(self):
        sync_customizations("shopify_integration")  # what bench migrate does
        frappe.clear_cache(doctype="Sales Order")

        field = frappe.get_meta("Sales Order").get_field("custom_extensiv_order_number")

        self.assertEqual(field.depends_on, "eval:doc.custom_extensiv_order_number")
