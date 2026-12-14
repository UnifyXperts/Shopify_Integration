"""The order jobs share one lock for each shop, and the order sync handles only the new orders."""

import threading
from unittest.mock import patch

import frappe
from frappe.utils.synchronization import filelock

from shopify_integration.shopify_selling import order, order_lock, paid_orders
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.test_payment_sweep import SKU, SweepTestCase


class TestOrderLock(SweepTestCase):
    def test_block_runs_with_the_lock(self):
        ran = []

        order_lock.run_locked(self.settings, "#9201", lambda: ran.append(True))

        self.assertEqual(ran, [True])

    def test_busy_lock_skips_the_block_and_reports_it(self):
        ran = []
        held = threading.Event()
        release = threading.Event()

        def hold_lock():
            # Another process holds the lock. A thread with its own file handle stands in for it.
            with filelock(order_lock.lock_name(self.settings.name), timeout=5):
                held.set()
                release.wait(10)

        site = frappe.local.site
        holder = threading.Thread(target=lambda: (frappe.init(site=site), hold_lock()))
        holder.start()
        held.wait(10)
        try:
            with patch.object(order_lock, "WAIT_SECONDS", 0.2):
                order_lock.run_locked(self.settings, "#9202", lambda: ran.append(True))
        finally:
            release.set()
            holder.join(10)

        self.assertEqual(ran, [])
        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #9202: order skipped"}))

    def test_order_sync_runs_under_the_lock(self):
        with patch.object(order, "run_locked") as run_locked:
            import_order(self.settings, payloads.taxed_order(9203, (SKU, SKU)))

        run_locked.assert_called_once()
        self.assertEqual(run_locked.call_args.args[1], "#9203")


class TestOrderSyncHandlesNewOrders(SweepTestCase):
    def setUp(self):
        super().setUp()
        self.settings.update({"invoice_paid_orders": 1})
        self.settings.db_set("invoice_paid_orders", 1)

    def make_order(self, number: int, *transactions) -> dict:
        data = payloads.taxed_order(number, (SKU, SKU))
        data["transactions"] = list(transactions)
        return data

    def get_sales_order(self, number: int) -> str:
        return frappe.db.get_value("Sales Order", {"marketplace_order_id": f"#{number}", "docstatus": 1})

    def test_existing_order_gets_no_payment_entry_from_the_sync(self):
        data = self.make_order(9211)
        data["fullyPaid"] = False
        import_order(self.settings, data)

        data["transactions"] = [payloads.payment("pay-9211", "20")]
        import_order(self.settings, data)

        self.assertFalse(frappe.db.exists("Payment Entry", {"reference_no": "pay-9211"}))

    def test_existing_order_gets_no_invoice_from_the_sync(self):
        data = self.make_order(9212)
        data["fullyPaid"] = False
        import_order(self.settings, data)

        data.update({"fullyPaid": True, "transactions": [payloads.payment("pay-9212", "66.25")]})
        import_order(self.settings, data)

        self.assertFalse(frappe.db.exists("Sales Invoice Item", {"sales_order": self.get_sales_order(9212)}))

    def test_new_paid_order_gets_its_payment_and_invoice_and_leaves_the_sweep(self):
        import_order(self.settings, self.make_order(9213, payloads.payment("pay-9213", "66.25")))

        sales_order = self.get_sales_order(9213)
        self.assertTrue(frappe.db.exists("Payment Entry", {"reference_no": "pay-9213", "docstatus": 1}))
        self.assertTrue(frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": 1}))
        self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "custom_fully_paid"), 1)

    def test_failed_payment_of_a_paid_order_leaves_it_to_the_sweep(self):
        self.settings.default_payment_account = "No such account"

        import_order(self.settings, self.make_order(9214, payloads.payment("pay-9214", "66.25")))

        self.assertEqual(
            frappe.db.get_value("Sales Order", self.get_sales_order(9214), "custom_fully_paid"), 0
        )

    def test_failed_invoice_of_a_paid_order_leaves_it_to_the_sweep(self):
        with patch.object(paid_orders, "make_sales_invoice", side_effect=ValueError("no")):
            import_order(self.settings, self.make_order(9215, payloads.payment("pay-9215", "66.25")))

        self.assertEqual(
            frappe.db.get_value("Sales Order", self.get_sales_order(9215), "custom_fully_paid"), 0
        )

    def test_sweep_makes_the_invoice_that_the_sync_failed_to_make(self):
        data = self.make_order(9216, payloads.payment("pay-9216", "66.25"))
        with patch.object(paid_orders, "make_sales_invoice", side_effect=ValueError("no")):
            import_order(self.settings, data)

        self.sweep(data, *data["transactions"])

        sales_order = self.get_sales_order(9216)
        self.assertTrue(frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order, "docstatus": 1}))
        self.assertEqual(
            len(frappe.get_all("Payment Entry", {"reference_no": "pay-9216", "docstatus": 1})), 1
        )

    def test_failed_invoice_in_the_sweep_keeps_the_order_in_the_sweep(self):
        data = self.make_unpaid_order(9217)

        with patch.object(paid_orders, "make_sales_invoice", side_effect=ValueError("no")):
            self.sweep(data, payloads.payment("pay-9217", "66.25"))

        self.assertEqual(
            frappe.db.get_value("Sales Order", self.get_sales_order(9217), "custom_fully_paid"), 0
        )
