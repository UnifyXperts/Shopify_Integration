"""The payment sweep: the late payments of orders that were not fully paid."""

from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import old_orders, payment_sweep
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import (
    ShopifyTestCase,
    get_account,
    get_warehouse,
    make_stock_item,
    receive_serial,
)

SKU = "_Test Shopify Sweep Item"
SERIAL_ITEM = "_Test Shopify Sweep Serial Item"


class SweepTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        values = {"sync_payments": 1, "default_payment_account": get_account("Cash")}
        self.settings.update(values)
        self.settings.db_set(values)  # the sweep reads the database

    def make_unpaid_order(self, number: int) -> dict:
        data = payloads.taxed_order(number, (SKU, SKU))
        data["fullyPaid"] = False
        import_order(self.settings, data)
        return data

    def sweep(
        self, data: dict, *transactions, fully_paid: bool = True, fulfillment: str = "FULFILLED"
    ) -> None:
        late = {
            **data,
            "fullyPaid": fully_paid,
            "displayFulfillmentStatus": fulfillment,
            "transactions": list(transactions),
        }
        with patch.object(payment_sweep, "fetch_payments", return_value={data["id"]: late}) as fetch:
            payment_sweep.sweep_payments(self.settings.name)
        self.fetch = fetch

    def get_order(self, order_name: str) -> str:
        return frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})

    def get_entries(self, payment_id: str) -> list[dict]:
        return frappe.get_all(
            "Payment Entry Reference",
            {
                "parent": [
                    "in",
                    frappe.get_all(
                        "Payment Entry", {"reference_no": payment_id, "docstatus": 1}, pluck="name"
                    ),
                ]
            },
            ["reference_doctype", "reference_name", "allocated_amount"],
        )


class TestPaymentSweep(SweepTestCase):
    def test_late_payment_of_a_closed_order_is_made_and_the_order_is_paid(self):
        data = self.make_unpaid_order(8801)
        order = self.get_order("#8801")
        frappe.get_doc("Sales Order", order).update_status("Closed")

        self.sweep(data, payloads.payment("pay-8801", "66.25"))

        (reference,) = self.get_entries("pay-8801")
        self.assertEqual(
            (reference.reference_doctype, reference.reference_name, reference.allocated_amount),
            ("Sales Order", order, 66.25),
        )
        self.assertEqual(frappe.db.get_value("Sales Order", order, "status"), "Closed")
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 1)

    def test_part_payment_leaves_the_order_in_the_sweep(self):
        data = self.make_unpaid_order(8802)

        self.sweep(data, payloads.payment("pay-8802", "20"), fully_paid=False)

        self.assertEqual(len(self.get_entries("pay-8802")), 1)
        self.assertEqual(frappe.db.get_value("Sales Order", self.get_order("#8802"), "custom_fully_paid"), 0)

    def test_second_sweep_makes_no_second_payment_entry(self):
        data = self.make_unpaid_order(8803)
        payment = payloads.payment("pay-8803", "20")

        self.sweep(data, payment, fully_paid=False)
        self.sweep(data, payment, fully_paid=False)

        self.assertEqual(len(self.get_entries("pay-8803")), 1)

    def test_paid_orders_are_not_asked_about(self):
        import_order(self.settings, payloads.taxed_order(8804, (SKU, SKU)))  # fully paid

        with patch.object(payment_sweep, "fetch_payments", return_value={}) as fetch:
            payment_sweep.sweep_payments(self.settings.name)

        asked = [order_id for call in fetch.call_args_list for order_id in call.args[1]]
        self.assertNotIn("gid://shopify/Order/8804", asked)

    def test_order_that_shopify_does_not_know_is_left_alone(self):
        self.make_unpaid_order(8805)

        with patch.object(payment_sweep, "fetch_payments", return_value={}):
            payment_sweep.sweep_payments(self.settings.name)

        self.assertEqual(frappe.db.get_value("Sales Order", self.get_order("#8805"), "custom_fully_paid"), 0)

    def test_failed_fetch_is_reported(self):
        self.make_unpaid_order(8806)

        with patch.object(payment_sweep, "fetch_payments", side_effect=ValueError("no")):
            payment_sweep.sweep_payments(self.settings.name)

        title = f"Shopify {self.settings.name}: payments not fetched"
        self.assertTrue(frappe.db.exists("Error Log", {"method": title}))

    def test_failed_payment_is_reported_and_the_order_stays_in_the_sweep(self):
        data = self.make_unpaid_order(8807)

        with patch.object(payment_sweep, "sync_payment_entries", side_effect=ValueError("no")):
            self.sweep(data, payloads.payment("pay-8807", "66.25"))

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8807: payments not made"}))
        self.assertEqual(frappe.db.get_value("Sales Order", self.get_order("#8807"), "custom_fully_paid"), 0)

    def test_job_queues_a_sweep_for_each_shop_that_makes_payment_entries(self):
        with patch.object(frappe, "enqueue") as enqueue:
            payment_sweep.payment_sweep_job()

        (call,) = enqueue.call_args_list
        self.assertEqual(call.kwargs["settings_name"], self.settings.name)
        self.assertEqual(call.kwargs["job_id"], f"shopify_payment_sweep::{self.settings.name}")

    def test_job_queues_nothing_when_payment_entries_are_cleared(self):
        self.settings.db_set("sync_payments", 0)

        with patch.object(frappe, "enqueue") as enqueue:
            payment_sweep.payment_sweep_job()

        enqueue.assert_not_called()


class TestSweepOfInvoicedOrder(SweepTestCase):
    def test_late_payment_of_an_invoiced_order_pays_the_sales_invoice(self):
        make_stock_item(SERIAL_ITEM, has_serial_no=True)
        receive_serial(SERIAL_ITEM, "_TEST-SWEEP-1", get_warehouse("Finished Goods"))
        self.settings.update({"pos_document": "Sales Invoice"})
        data = payloads.pos_order(8811, [payloads.line(1, SERIAL_ITEM, 1, "30.00", "_TEST-SWEEP-1")])
        data["fullyPaid"] = False
        import_order(self.settings, data)  # invoiced, with nothing to pay it
        order = self.get_order("#8811")
        (invoice,) = frappe.get_all(
            "Sales Invoice Item", {"sales_order": order, "docstatus": 1}, pluck="parent", distinct=True
        )

        self.sweep(data, payloads.payment("pay-8811", "30"))

        (reference,) = self.get_entries("pay-8811")
        self.assertEqual((reference.reference_doctype, reference.reference_name), ("Sales Invoice", invoice))
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount"), 0)
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 1)


class TestInvoiceAndCloseOldOrders(SweepTestCase):
    def setUp(self):
        super().setUp()
        self.settings.db_set({"invoice_old_orders": 1, "old_orders_until": "2026-10-31"})

    def get_invoices(self, order: str) -> list[dict]:
        names = frappe.get_all(
            "Sales Invoice Item", {"sales_order": order, "docstatus": 1}, pluck="parent", distinct=True
        )
        return frappe.get_all(
            "Sales Invoice", {"name": ["in", names]}, ["update_stock", "posting_date", "outstanding_amount"]
        )

    def test_old_paid_and_fulfilled_order_is_invoiced_without_stock_and_closed(self):
        data = self.make_unpaid_order(8821)  # dated 2026-10-10
        order = self.get_order("#8821")

        self.sweep(data, payloads.payment("pay-8821", "66.25"))

        (invoice,) = self.get_invoices(order)
        self.assertEqual(
            (invoice.update_stock, str(invoice.posting_date), invoice.outstanding_amount),
            (0, "2026-10-10", 0),
        )
        self.assertEqual(frappe.db.get_value("Sales Order", order, "status"), "Closed")
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 1)

    def test_old_paid_order_waits_in_the_sweep_until_it_is_fulfilled(self):
        data = self.make_unpaid_order(8822)
        order = self.get_order("#8822")

        self.sweep(data, payloads.payment("pay-8822", "66.25"), fulfillment="UNFULFILLED")

        self.assertEqual(len(self.get_entries("pay-8822")), 1)
        self.assertEqual(self.get_invoices(order), [])
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 0)

        self.sweep(data, payloads.payment("pay-8822", "66.25"), fulfillment="FULFILLED")

        self.assertEqual(len(self.get_invoices(order)), 1)
        self.assertEqual(len(self.get_entries("pay-8822")), 1)
        self.assertEqual(frappe.db.get_value("Sales Order", order, "status"), "Closed")

    def test_order_that_is_not_fully_paid_is_not_invoiced(self):
        data = self.make_unpaid_order(8823)

        self.sweep(data, payloads.payment("pay-8823", "20"), fully_paid=False)

        self.assertEqual(self.get_invoices(self.get_order("#8823")), [])

    def test_new_order_is_not_invoiced(self):
        self.settings.db_set("old_orders_until", "2026-10-01")
        data = self.make_unpaid_order(8824)  # dated 2026-10-10

        self.sweep(data, payloads.payment("pay-8824", "66.25"))

        order = self.get_order("#8824")
        self.assertEqual(self.get_invoices(order), [])
        self.assertEqual(frappe.db.get_value("Sales Order", order, "status"), "To Deliver and Bill")
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 1)

    def test_nothing_is_invoiced_when_cleared(self):
        self.settings.db_set("invoice_old_orders", 0)
        data = self.make_unpaid_order(8825)

        self.sweep(data, payloads.payment("pay-8825", "66.25"))

        self.assertEqual(self.get_invoices(self.get_order("#8825")), [])

    def test_failed_invoice_undoes_the_payment_and_is_reported(self):
        data = self.make_unpaid_order(8826)
        order = self.get_order("#8826")

        with patch.object(old_orders, "invoice_and_close", side_effect=ValueError("no")):
            self.sweep(data, payloads.payment("pay-8826", "66.25"))

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8826: payments not made"}))
        self.assertEqual(self.get_entries("pay-8826"), [])
        self.assertEqual(frappe.db.get_value("Sales Order", order, "custom_fully_paid"), 0)

    def test_setting_needs_payment_entries(self):
        self.settings.update({"sync_payments": 0, "invoice_old_orders": 1, "old_orders_until": "2026-10-31"})

        with self.assertRaises(frappe.ValidationError):
            self.settings.save()


class TestSweepSummary(SweepTestCase):
    def get_result(self) -> str:
        return frappe.db.get_value("Shopify Integration Settings", self.settings.name, "payment_sweep_result")

    def get_comments(self, text: str) -> list[str]:
        return frappe.get_all(
            "Comment",
            {
                "reference_doctype": "Shopify Integration Settings",
                "reference_name": self.settings.name,
                "content": ["like", f"%{text}%"],
            },
            pluck="name",
        )

    def test_run_that_did_nothing_is_saved_on_the_settings_without_a_comment(self):
        data = self.make_unpaid_order(8831)

        self.sweep(data, fully_paid=False)

        self.assertIn(
            "Made 0 Payment Entries. Invoiced and closed 0 old orders. Invoiced 0 paid orders. 0 orders failed.",
            self.get_result(),
        )
        self.assertTrue(
            frappe.db.get_value("Shopify Integration Settings", self.settings.name, "last_payment_sweep")
        )
        self.assertEqual(self.get_comments("Made 0 Payment Entries"), [])

    def test_run_that_made_a_payment_adds_a_comment(self):
        data = self.make_unpaid_order(8832)

        self.sweep(data, payloads.payment("pay-8832", "20"), fully_paid=False)

        self.assertIn("Made 1 Payment Entries.", self.get_result())
        self.assertEqual(len(self.get_comments("Made 1 Payment Entries")), 1)

    def test_run_that_invoiced_an_order_says_so(self):
        self.settings.db_set({"invoice_old_orders": 1, "old_orders_until": "2026-10-31"})
        data = self.make_unpaid_order(8833)

        self.sweep(data, payloads.payment("pay-8833", "66.25"))

        self.assertIn("Made 1 Payment Entries. Invoiced and closed 1 old orders.", self.get_result())

    def test_failed_order_is_counted(self):
        data = self.make_unpaid_order(8834)

        with patch.object(payment_sweep, "sync_payment_entries", side_effect=ValueError("no")):
            self.sweep(data, payloads.payment("pay-8834", "66.25"))

        self.assertIn("1 orders failed.", self.get_result())

    def test_failed_fetch_is_saved(self):
        self.make_unpaid_order(8835)

        with patch.object(payment_sweep, "fetch_payments", side_effect=ValueError("no")):
            payment_sweep.sweep_payments(self.settings.name)

        self.assertIn("Shopify did not give the payments", self.get_result())
