"""Invoice Paid Orders: the Sales Invoice of a Shopify order that is fully paid."""

from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import paid_orders
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.test_payment_sweep import SKU, SweepTestCase


class TestInvoicePaidOrders(SweepTestCase):
    def setUp(self):
        super().setUp()
        self.settings.update({"invoice_paid_orders": 1})
        self.settings.db_set("invoice_paid_orders", 1)  # the sweep reads the database

    def get_invoices(self, order_name: str) -> list[str]:
        order = self.get_order(order_name)
        return list(
            set(frappe.get_all("Sales Invoice Item", {"sales_order": order, "docstatus": 1}, pluck="parent"))
        )

    def make_paid_order(self, number: int) -> dict:
        data = payloads.taxed_order(number, (SKU, SKU))
        data["transactions"] = [payloads.payment(f"pay-{number}", "66.25")]
        import_order(self.settings, data)
        return data

    def test_order_that_is_paid_when_imported_gets_a_paid_invoice(self):
        self.make_paid_order(8901)

        (name,) = self.get_invoices("#8901")
        invoice = frappe.get_doc("Sales Invoice", name)
        self.assertEqual(invoice.update_stock, 0)
        self.assertEqual(invoice.outstanding_amount, 0)

    def test_order_that_is_not_fully_paid_gets_no_invoice(self):
        self.make_unpaid_order(8902)

        self.assertEqual(self.get_invoices("#8902"), [])

    def test_order_that_is_paid_later_gets_its_invoice_from_the_sweep(self):
        data = self.make_unpaid_order(8903)

        self.sweep(data, payloads.payment("pay-8903", "66.25"))

        (name,) = self.get_invoices("#8903")
        self.assertEqual(frappe.db.get_value("Sales Invoice", name, "outstanding_amount"), 0)

    def test_part_payment_in_the_sweep_gets_no_invoice(self):
        data = self.make_unpaid_order(8904)

        self.sweep(data, payloads.payment("pay-8904", "20"), fully_paid=False)

        self.assertEqual(self.get_invoices("#8904"), [])

    def test_second_sweep_makes_no_second_invoice(self):
        data = self.make_unpaid_order(8905)
        payment = payloads.payment("pay-8905", "66.25")

        self.sweep(data, payment)
        self.sweep(data, payment)

        self.assertEqual(len(self.get_invoices("#8905")), 1)

    def test_no_invoice_when_cleared(self):
        self.settings.db_set("invoice_paid_orders", 0)
        self.settings.invoice_paid_orders = 0

        self.make_paid_order(8906)

        self.assertEqual(self.get_invoices("#8906"), [])

    def test_failed_invoice_is_reported_and_the_payment_entry_stays(self):
        data = self.make_unpaid_order(8907)

        with patch.object(paid_orders, "make_sales_invoice", side_effect=ValueError("no")):
            self.sweep(data, payloads.payment("pay-8907", "66.25"))

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8907: Sales Invoice not created"}))
        self.assertEqual(len(self.get_entries("pay-8907")), 1)

    def test_invoice_that_the_payments_do_not_pay_is_reported_and_not_made(self):
        data = self.make_unpaid_order(8908)

        self.sweep(data, payloads.payment("pay-8908", "20"))  # Shopify says paid, the payments say 20

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8908: Sales Invoice not created"}))
        self.assertEqual(self.get_invoices("#8908"), [])

    def test_setting_needs_payment_entries(self):
        self.settings.sync_payments = 0

        self.assertRaises(frappe.ValidationError, self.settings.save)
