import frappe

from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_settings, make_stock_item

SKUS = ("_Test Shopify Widget A", "_Test Shopify Widget B")
OTHER_MARKETPLACE = "_Test Shopify Store 2"


class TestOrderImport(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        for sku in SKUS:
            make_stock_item(sku)

    def test_order_becomes_a_submitted_sales_order(self):
        data = payloads.taxed_order(7001, SKUS)

        import_order(self.settings, data)

        order = self.get_sales_order("#7001")
        self.assertEqual(order.docstatus, 1)
        self.assertEqual(order.marketplace, self.settings.marketplace)
        self.assertEqual(order.po_no, "PO-77")
        self.assertEqual(order.custom_shopify_order_id_number, "gid://shopify/Order/7001")
        self.assertEqual(order.custom_shopify_discount_codes, "SAVE10,FREESHIP")
        self.assertEqual(str(order.transaction_date), "2026-10-10")
        self.assertEqual(str(order.delivery_date), "2026-10-13")
        self.assertEqual(order.contact_email, "ada7001@example.com")
        self.assertEqual(order.contact_phone, "+14795550100")

        self.assertEqual(
            [(row.item_code, row.qty, row.rate, row.warehouse) for row in order.items],
            [
                (SKUS[0], 2, 20, self.settings.backlog_warehouse),
                (SKUS[1], 1, 15, self.settings.backlog_warehouse),
            ],
        )
        self.assertEqual(
            [(row.description, row.charge_type, row.account_head, row.tax_amount) for row in order.taxes],
            [
                ("State Tax", "Actual", self.settings.default_tax_account, 3.25),
                ("City Tax", "Actual", self.settings.default_tax_account, 0.5),
                ("FedEx Ground", "Actual", self.settings.shipping_account, 12.5),
            ],
        )
        self.assertEqual(order.discount_amount, 5)
        self.assertEqual(order.grand_total, 66.25)

    def test_sync_makes_no_item_account_or_warehouse(self):
        counts = {doctype: frappe.db.count(doctype) for doctype in ("Item", "Account", "Warehouse")}

        import_order(self.settings, payloads.taxed_order(7002, SKUS))

        self.assertEqual({doctype: frappe.db.count(doctype) for doctype in counts}, counts)

    def test_second_sync_makes_no_second_order(self):
        data = payloads.taxed_order(7003, SKUS)

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.assertEqual(frappe.db.count("Sales Order", {"marketplace_order_id": "#7003"}), 1)

    def test_customer_contact_and_address_are_reused(self):
        first = payloads.taxed_order(7004, SKUS)
        second = payloads.taxed_order(7005, SKUS)
        second["customer"]["email"] = first["customer"]["email"]
        second["poNumber"] = "PO-78"  # ERPNext allows a Customer PO number once

        import_order(self.settings, first)
        import_order(self.settings, second)

        orders = [self.get_sales_order("#7004"), self.get_sales_order("#7005")]
        self.assertEqual(orders[0].customer, orders[1].customer)
        self.assertEqual(orders[0].contact_person, orders[1].contact_person)
        self.assertEqual(orders[0].shipping_address_name, orders[1].shipping_address_name)
        self.assertTrue(orders[0].shipping_address_name)

    def test_billing_address_is_used_when_it_differs(self):
        data = payloads.taxed_order(7006, SKUS)
        data["billingAddressMatchesShippingAddress"] = False
        data["billingAddress"] = {**payloads.ADDRESS, "address1": "9 Billing Road"}

        import_order(self.settings, data)

        order = self.get_sales_order("#7006")
        self.assertNotEqual(order.customer_address, order.shipping_address_name)
        self.assertEqual(
            frappe.db.get_value("Address", order.customer_address, "address_line1"), "9 Billing Road"
        )

    def test_ship_to_is_a_shipping_address_and_the_billing_address_a_billing_address(self):
        data = payloads.taxed_order(7101, SKUS)
        data["billingAddressMatchesShippingAddress"] = False
        data["billingAddress"] = {**payloads.ADDRESS, "address1": "9 Billing Road"}

        import_order(self.settings, data)

        order = self.get_sales_order("#7101")
        self.assertEqual(
            frappe.db.get_value(
                "Address", order.shipping_address_name, ["address_type", "is_shipping_address"]
            ),
            ("Shipping", 1),
        )
        self.assertEqual(frappe.db.get_value("Address", order.customer_address, "address_type"), "Billing")

    def test_ship_to_keeps_its_person_and_company(self):
        self.skip_without_recipient_fields()
        data = payloads.taxed_order(7107, SKUS)
        data["shippingAddress"].update(firstName="Maria", lastName="Lopez", company="Lopez Tools")

        import_order(self.settings, data)

        order = self.get_sales_order("#7107")
        self.assertEqual(
            frappe.db.get_value(
                "Address", order.shipping_address_name, ["first_name", "last_name", "company_name"]
            ),
            ("Maria", "Lopez", "Lopez Tools"),
        )

    def test_another_person_at_the_same_street_gets_an_address_of_their_own(self):
        self.skip_without_recipient_fields()
        first = payloads.taxed_order(7102, SKUS)
        second = payloads.taxed_order(7103, SKUS)
        second["customer"]["email"] = first["customer"]["email"]
        second["poNumber"] = "PO-79"
        second["shippingAddress"].update(firstName="Maria", lastName="Lopez")

        import_order(self.settings, first)
        import_order(self.settings, second)

        orders = [self.get_sales_order("#7102"), self.get_sales_order("#7103")]
        self.assertNotEqual(orders[0].shipping_address_name, orders[1].shipping_address_name)
        self.assertEqual(
            frappe.db.get_value("Address", orders[1].shipping_address_name, "first_name"), "Maria"
        )

    def test_a_billing_address_that_is_used_to_ship_to_becomes_a_shipping_address(self):
        billing_only = payloads.taxed_order(7104, SKUS)
        billing_only["billingAddressMatchesShippingAddress"] = False
        billing_only["billingAddress"] = {**payloads.ADDRESS, "address1": "9 Billing Road"}
        ship_there = payloads.taxed_order(7105, SKUS)
        ship_there["customer"]["email"] = billing_only["customer"]["email"]
        ship_there["poNumber"] = "PO-80"
        ship_there["shippingAddress"] = {**payloads.ADDRESS, "address1": "9 Billing Road"}

        import_order(self.settings, billing_only)
        import_order(self.settings, ship_there)

        first, second = self.get_sales_order("#7104"), self.get_sales_order("#7105")
        self.assertEqual(second.shipping_address_name, first.customer_address)
        self.assertEqual(frappe.db.get_value("Address", first.customer_address, "address_type"), "Shipping")

    def test_order_without_customer_or_address_is_imported(self):
        data = payloads.order(
            7007, [payloads.line(1, SKUS[0], 1, "9.99")], customer=None, shippingAddress=None
        )

        import_order(self.settings, data)

        order = self.get_sales_order("#7007")
        self.assertEqual(frappe.db.get_value("Customer", order.customer, "customer_name"), "Shopify Guest")
        self.assertFalse(order.shipping_address_name)

    def test_line_without_quantity_is_left_out(self):
        lines = [payloads.line(1, SKUS[0], 2, "10"), payloads.line(2, SKUS[1], 0, "10")]

        import_order(self.settings, payloads.order(7008, lines))

        self.assertEqual([row.item_code for row in self.get_sales_order("#7008").items], [SKUS[0]])

    def test_unknown_sku_is_reported_and_no_order_is_made(self):
        lines = [
            payloads.line(1, SKUS[0], 1, "10"),
            payloads.line(2, "NO-SUCH-SKU", 1, "10"),
            payloads.line(3, None, 1, "1"),
        ]
        title = "Shopify #7009: order not imported"

        import_order(self.settings, payloads.order(7009, lines))

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7009"}))
        error = frappe.db.get_value("Error Log", {"method": title}, "error")
        self.assertIn("NO-SUCH-SKU (Product 2), no SKU (Product 3)", error)
        self.assertNotIn(SKUS[0], error)

    def test_failure_is_emailed_once(self):
        data = payloads.order(7010, [payloads.line(1, "NO-SUCH-SKU", 1, "10")])

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.assertEqual(frappe.db.count("Error Log", {"method": "Shopify #7010: order not imported"}), 1)
        self.sendmail.assert_called_once()
        self.assertEqual(self.sendmail.call_args.kwargs["recipients"], ["alerts@example.com"])
        self.assertEqual(self.sendmail.call_args.kwargs["subject"], "Shopify #7010: order not imported")

    def test_no_email_without_an_alert_address(self):
        self.settings.error_alert_email = None
        data = payloads.order(7011, [payloads.line(1, "NO-SUCH-SKU", 1, "10")])

        import_order(self.settings, data)

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #7011: order not imported"}))
        self.sendmail.assert_not_called()

    def test_broken_email_setup_does_not_stop_the_import(self):
        self.sendmail.side_effect = frappe.OutgoingEmailError
        bad = payloads.order(7012, [payloads.line(1, "NO-SUCH-SKU", 1, "10")])
        good = payloads.order(7013, [payloads.line(1, SKUS[0], 1, "10")])

        import_order(self.settings, bad)
        import_order(self.settings, good)

        self.assertTrue(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7013"}))
        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify: error alert email not sent"}))

    def test_failed_order_leaves_nothing_behind(self):
        data = payloads.taxed_order(7014, SKUS)
        self.settings.shipping_account = "No such account"  # fails when the Sales Order is saved

        import_order(self.settings, data)

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #7014: order not imported"}))
        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7014"}))
        self.assertFalse(frappe.db.exists("Contact Email", {"email_id": "ada7014@example.com"}))

    def test_two_stores_can_have_the_same_order_name(self):
        if not frappe.db.exists("Marketplace", OTHER_MARKETPLACE):
            frappe.get_doc(doctype="Marketplace", marketplace=OTHER_MARKETPLACE).insert()
        other = make_settings(shop_name="_test-shop-2", marketplace=OTHER_MARKETPLACE)

        import_order(self.settings, payloads.taxed_order(7020, SKUS))
        data = payloads.taxed_order(7020, SKUS)
        data["poNumber"] = None  # ERPNext refuses a second Sales Order for one customer PO
        import_order(other, data)

        marketplaces = frappe.get_all(
            "Sales Order", {"marketplace_order_id": "#7020", "docstatus": 1}, pluck="marketplace"
        )
        self.assertEqual(sorted(marketplaces), sorted([self.settings.marketplace, OTHER_MARKETPLACE]))

    def test_order_with_tax_in_the_prices_is_reported(self):
        data = payloads.order(7015, [payloads.line(1, SKUS[0], 1, "10")], taxesIncluded=True)

        import_order(self.settings, data)

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7015"}))
        error = frappe.db.get_value("Error Log", {"method": "Shopify #7015: order not imported"}, "error")
        self.assertIn("include tax", error)

    def test_order_on_hold_is_skipped_only_when_the_setting_is_on(self):
        def on_hold(number: int) -> dict:
            return payloads.order(
                number, [payloads.line(1, SKUS[0], 1, "10")], displayFulfillmentStatus="ON_HOLD"
            )

        import_order(self.settings, on_hold(7016))
        self.settings.skip_orders_on_hold = 1
        import_order(self.settings, on_hold(7017))

        self.assertTrue(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7016"}))
        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#7017"}))

    def test_cancelled_sales_order_is_not_made_again(self):
        data = payloads.taxed_order(7018, SKUS)
        import_order(self.settings, data)
        self.get_sales_order("#7018").cancel()

        import_order(self.settings, data)

        self.assertEqual(frappe.db.count("Sales Order", {"marketplace_order_id": "#7018"}), 1)

    def skip_without_recipient_fields(self):
        """A shipping app can add the person and company fields to Address. CI runs without them."""
        if not frappe.get_meta("Address").has_field("first_name"):
            self.skipTest("Address has no person and company fields on this site")

    def get_sales_order(self, order_name: str):
        name = frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})
        self.assertTrue(name, f"No Sales Order for Shopify order {order_name}")
        return frappe.get_doc("Sales Order", name)
