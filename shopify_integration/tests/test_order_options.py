"""The options that change how an order becomes a Sales Order: missing records, tax in prices, extra details."""

import frappe

from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import (
    ShopifyTestCase,
    make_settings,
    make_stock_item,
)

SKU = "_Test Shopify Option Item"
NEW_SKU = "_Test Shopify New Item"


class OrderOptionsTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)

    def get_order(self, order_name: str):
        name = frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})
        self.assertTrue(name, f"No Sales Order for Shopify order {order_name}")
        return frappe.get_doc("Sales Order", name)

    def get_error(self, title: str) -> str | None:
        return frappe.db.get_value("Error Log", {"method": title}, "error")


class TestCreateMissingRecords(OrderOptionsTestCase):
    def test_missing_item_is_made_when_selected(self):
        self.settings.update(
            {"auto_create_items": 1, "default_item_group": "Consumable", "default_uom": "Nos"}
        )
        lines = [payloads.line(1, NEW_SKU, 2, "5"), payloads.line(2, NEW_SKU, 1, "5")]  # same SKU twice

        import_order(self.settings, payloads.order(8001, lines))

        self.assertEqual(self.get_order("#8001").items[0].item_code, NEW_SKU)
        item = frappe.db.get_value("Item", NEW_SKU, ["item_group", "stock_uom", "item_name"], as_dict=True)
        self.assertEqual(
            (item.item_group, item.stock_uom, item.item_name), ("Consumable", "Nos", "Product 1")
        )

    def test_line_without_sku_is_reported_even_when_items_are_made(self):
        self.settings.update(
            {"auto_create_items": 1, "default_item_group": "Consumable", "default_uom": "Nos"}
        )

        import_order(self.settings, payloads.order(8002, [payloads.line(1, None, 1, "5")]))

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#8002"}))
        self.assertIn("no SKU (Product 1)", self.get_error("Shopify #8002: order not imported"))

    def test_item_is_not_kept_when_the_order_fails(self):
        self.settings.update(
            {"auto_create_items": 1, "default_item_group": "Consumable", "default_uom": "Nos"}
        )
        self.settings.shipping_account = "No such account"  # fails after the Item is made
        data = payloads.taxed_order(8003, (NEW_SKU, SKU))

        import_order(self.settings, data)

        self.assertFalse(frappe.db.exists("Item", NEW_SKU))

    def test_accounts_are_made_for_tax_and_shipping_names_when_selected(self):
        parent = frappe.db.get_value(
            "Account",
            {
                "company": self.settings.company,
                "is_group": 1,
                "root_type": "Expense",
                "parent_account": ["is", "set"],
            },
        )
        self.settings.update({"auto_create_accounts": 1, "shopify_expense_parent_account": parent})
        abbr = frappe.db.get_value("Company", self.settings.company, "abbr")

        import_order(self.settings, payloads.taxed_order(8004, (SKU, SKU)))

        self.assertEqual(
            [row.account_head for row in self.get_order("#8004").taxes],
            [f"Shopify State Tax - {abbr}", f"Shopify City Tax - {abbr}", f"Shopify FedEx Ground - {abbr}"],
        )
        self.assertEqual(
            frappe.db.get_value("Account", f"Shopify City Tax - {abbr}", "parent_account"), parent
        )

    def test_account_is_found_again_and_a_long_name_uses_the_tax_account(self):
        parent = frappe.db.get_value(
            "Account",
            {
                "company": self.settings.company,
                "is_group": 1,
                "root_type": "Expense",
                "parent_account": ["is", "set"],
            },
        )
        self.settings.update({"auto_create_accounts": 1, "shopify_expense_parent_account": parent})
        long_title = "T" * 150
        lines = [payloads.line(1, SKU, 1, "10")]
        tax = {"title": long_title, "rate": 0.1, "priceSet": payloads.money("1")}
        shipping = {**payloads.taxed_order(8005, (SKU, SKU))["shippingLine"], "title": "Test Courier"}

        before = frappe.db.count("Account")
        import_order(self.settings, payloads.order(8005, lines, currentTaxLines=[tax], shippingLine=shipping))
        import_order(self.settings, payloads.order(8006, lines, currentTaxLines=[tax], shippingLine=shipping))

        self.assertEqual(frappe.db.count("Account"), before + 1)  # only the shipping account
        self.assertEqual(self.get_order("#8005").taxes[0].account_head, self.settings.default_tax_account)

    def test_missing_address_is_reported_when_creating_is_cleared(self):
        self.settings.auto_create_address = 0
        data = payloads.order(8007, [payloads.line(1, SKU, 1, "5")])
        data["shippingAddress"]["address1"] = "7 Unknown Street"

        import_order(self.settings, data)

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#8007"}))
        self.assertIn("7 Unknown Street", self.get_error("Shopify #8007: order not imported"))

    def test_known_address_is_used_when_creating_is_cleared(self):
        first = payloads.order(8008, [payloads.line(1, SKU, 1, "5")])
        second = payloads.order(8009, [payloads.line(1, SKU, 1, "5")])
        import_order(self.settings, first)

        self.settings.auto_create_address = 0
        import_order(self.settings, second)

        self.assertEqual(
            self.get_order("#8009").shipping_address_name, self.get_order("#8008").shipping_address_name
        )


class TestPricesWithTax(OrderOptionsTestCase):
    def setUp(self):
        super().setUp()
        self.settings.support_prices_with_tax = 1

    def test_tax_is_taken_out_of_the_prices_and_worked_out_again(self):
        import_order(self.settings, payloads.order_with_tax_in_prices(8101, SKU))

        order = self.get_order("#8101")
        self.assertEqual(order.items[0].rate, 10)
        shipping, vat = order.taxes
        self.assertEqual((shipping.charge_type, shipping.tax_amount), ("Actual", 5))
        self.assertEqual((vat.charge_type, vat.row_id, vat.rate), ("On Previous Row Total", "1", 21))
        self.assertAlmostEqual(order.grand_total, 18.15, places=2)

    def test_duties_are_taxed_too(self):
        data = payloads.order_with_tax_in_prices(8102, SKU, currentTotalDutiesSet=payloads.money("1.21"))

        import_order(self.settings, data)

        order = self.get_order("#8102")
        self.assertEqual([row.description for row in order.taxes], ["Post", "Duties", "VAT (21%)"])
        self.assertEqual(order.taxes[2].row_id, "2")
        self.assertAlmostEqual(order.grand_total, 19.36, places=2)

    def test_discount_is_taken_off_the_net_total(self):
        data = payloads.order_with_tax_in_prices(8103, SKU, cartDiscountAmountSet=payloads.money("1.21"))

        import_order(self.settings, data)

        order = self.get_order("#8103")
        self.assertEqual((order.apply_discount_on, order.discount_amount), ("Net Total", 1))
        self.assertAlmostEqual(order.grand_total, 16.94, places=2)

    def test_order_without_tax_lines_is_imported_with_the_prices_as_they_are(self):
        data = payloads.order_with_tax_in_prices(8104, SKU, currentTaxLines=[])

        import_order(self.settings, data)

        order = self.get_order("#8104")
        self.assertEqual(order.items[0].rate, 12.1)
        self.assertEqual(len(order.taxes), 1)  # the shipping

    def test_vat_lines_decide_the_rate(self):
        data = payloads.order_with_tax_in_prices(8105, SKU)
        data["currentTaxLines"].append({"title": "Eco fee", "rate": 0.5, "priceSet": payloads.money("1")})

        from shopify_integration.shopify_selling.charges import get_vat_rate

        self.assertEqual(get_vat_rate(data), 0.21)
        data["currentTaxLines"][0]["title"] = "Sales tax"
        self.assertEqual(get_vat_rate(data), 0.5)


class TestTaxChargeType(OrderOptionsTestCase):
    def test_on_net_total_needs_an_account_for_each_tax_name(self):
        with self.assertRaises(frappe.ValidationError):
            make_settings(shop_name="_test-bad", default_tax_charge_type="On Net Total")

    def test_on_net_total_works_out_the_tax_from_the_rate(self):
        parent = frappe.db.get_value(
            "Account",
            {
                "company": self.settings.company,
                "is_group": 1,
                "root_type": "Expense",
                "parent_account": ["is", "set"],
            },
        )
        self.settings.update(
            {
                "default_tax_charge_type": "On Net Total",
                "auto_create_accounts": 1,
                "shopify_expense_parent_account": parent,
            }
        )
        data = payloads.taxed_order(8201, (SKU, SKU))
        data["cartDiscountAmountSet"] = payloads.money(0)

        import_order(self.settings, data)

        state_tax, city_tax, shipping = self.get_order("#8201").taxes
        self.assertEqual((state_tax.charge_type, state_tax.rate), ("On Net Total", 6.5))
        self.assertAlmostEqual(state_tax.tax_amount, 3.575, delta=0.01)
        self.assertAlmostEqual(city_tax.tax_amount, 0.55, delta=0.01)
        self.assertEqual((shipping.charge_type, shipping.tax_amount), ("Actual", 12.5))


class TestExtraDetails(OrderOptionsTestCase):
    def make_data(self, number: int) -> dict:
        data = payloads.order(number, [payloads.line(1, SKU, 1, "10")])
        data.update(
            tags=["wholesale", "CFR"],
            totalWeight="907.18474",
            discountApplications={
                "edges": [
                    {"node": {"__typename": "DiscountCodeApplication"}},
                    {
                        "node": {
                            "__typename": "ManualDiscountApplication",
                            "title": "Loyal",
                            "description": "Loyal customer",
                        }
                    },
                ]
            },
            paymentTerms={
                "paymentTermsName": "Payment Due 30 Days From Receipt",
                "paymentSchedules": {"nodes": [{"dueAt": "2026-11-09T00:00:00Z"}]},
            },
        )
        data["customer"]["companyContactProfiles"] = [
            {"isMainContact": False, "company": {"id": "gid://shopify/Company/2", "name": "Other Ltd"}},
            {"isMainContact": True, "company": {"id": "gid://shopify/Company/1", "name": "Acme Corp"}},
        ]
        return data

    def test_extra_details_are_set_when_selected(self):
        self.settings.map_extra_details = 1

        import_order(self.settings, self.make_data(8301))

        order = self.get_order("#8301")
        self.assertEqual(order.incoterm, "CFR")
        self.assertEqual(order.custom_customer_company, "Acme Corp")
        self.assertEqual(order.custom_discount_reason, "Loyal customer")
        row = order.payment_schedule[0]
        self.assertEqual(row.payment_term, "Payment Due 30 Days From Receipt")
        self.assertEqual(str(row.due_date), "2026-11-09")
        self.assertEqual(row.description, "(3.00 lb: Items 2.00 lb, Package 1.0 lb)")

    def test_extra_details_are_left_out_when_cleared(self):
        import_order(self.settings, self.make_data(8302))

        order = self.get_order("#8302")
        self.assertFalse(order.incoterm)
        self.assertFalse(order.custom_customer_company)
        self.assertFalse(order.custom_discount_reason)
        self.assertFalse(order.payment_schedule[0].description)

    def test_order_without_extra_details_is_imported(self):
        self.settings.map_extra_details = 1
        data = payloads.order(
            8303, [payloads.line(1, SKU, 1, "10")], tags=[], totalWeight=None, paymentTerms=None
        )

        import_order(self.settings, data)

        self.assertFalse(self.get_order("#8303").incoterm)
