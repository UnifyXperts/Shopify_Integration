"""The options for Payment Entries and Sales Invoices."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import invoicing
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.shopify_selling.payments import get_payment_account
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import (
    ShopifyTestCase,
    get_account,
    get_warehouse,
    make_stock_item,
    receive_serial,
)
from shopify_integration.tests.fixtures import make_shopify_delivery_note

SKU = "_Test Shopify Payment Item"
SERIAL_ITEM = "_Test Shopify Serial Item"


class TestPaymentEntries(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.settings.update({"sync_payments": 1, "default_payment_account": get_account("Cash")})

    def make_order(self, number: int, *transactions) -> dict:
        data = payloads.taxed_order(number, (SKU, SKU))
        data["transactions"] = list(transactions)
        return data

    def get_entries(self, payment_id: str) -> list[dict]:
        return frappe.get_all(
            "Payment Entry",
            {"reference_no": payment_id, "docstatus": 1},
            ["name", "paid_to", "paid_amount", "reference_date"],
        )

    def test_payment_becomes_an_advance_against_the_sales_order(self):
        data = self.make_order(8401, payloads.payment("pay-8401", "66.25"))

        import_order(self.settings, data)

        (entry,) = self.get_entries("pay-8401")
        self.assertEqual(entry.paid_to, get_account("Cash"))
        self.assertEqual(entry.paid_amount, 66.25)
        self.assertEqual(str(entry.reference_date), "2026-10-10")
        reference = frappe.get_doc("Payment Entry", entry.name).references[0]
        self.assertEqual(reference.reference_doctype, "Sales Order")
        self.assertEqual(reference.allocated_amount, 66.25)

    def test_second_sync_makes_no_second_payment_entry(self):
        data = self.make_order(8402, payloads.payment("pay-8402", "66.25"))

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.assertEqual(len(self.get_entries("pay-8402")), 1)

    def test_a_part_payment_pays_only_its_amount(self):
        data = self.make_order(8403, payloads.payment("pay-8403", "20"))

        import_order(self.settings, data)

        (entry,) = self.get_entries("pay-8403")
        self.assertEqual(frappe.get_doc("Payment Entry", entry.name).references[0].allocated_amount, 20)

    def test_only_successful_sales_and_captures_are_payments(self):
        data = self.make_order(
            8404,
            payloads.payment("auth-8404", "66.25", kind="AUTHORIZATION"),
            payloads.payment("refund-8404", "10", kind="REFUND"),
            payloads.payment("failed-8404", "66.25", status="FAILURE"),
            payloads.payment("capture-8404", "66.25", kind="CAPTURE"),
        )

        import_order(self.settings, data)

        paid = [
            pay
            for pay in ("auth-8404", "refund-8404", "failed-8404", "capture-8404")
            if self.get_entries(pay)
        ]
        self.assertEqual(paid, ["capture-8404"])

    def test_no_payment_entries_when_cleared(self):
        self.settings.sync_payments = 0

        import_order(self.settings, self.make_order(8405, payloads.payment("pay-8405", "66.25")))

        self.assertEqual(self.get_entries("pay-8405"), [])

    def test_failed_payment_is_reported_and_the_order_stays(self):
        self.settings.default_payment_account = "No such account"

        import_order(self.settings, self.make_order(8406, payloads.payment("pay-8406", "66.25")))

        self.assertTrue(frappe.db.exists("Sales Order", {"marketplace_order_id": "#8406"}))
        self.assertEqual(self.get_entries("pay-8406"), [])
        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8406: Payment Entries not made"}))

    def test_gateway_has_its_own_account_or_the_payment_account(self):
        settings = SimpleNamespace(
            default_payment_account="Default",
            gateway_accounts=[SimpleNamespace(gateway="Shopify_Payments ", account="Gateway")],
        )

        self.assertEqual(get_payment_account(settings, "shopify_payments"), "Gateway")
        self.assertEqual(get_payment_account(settings, "paypal"), "Default")
        self.assertEqual(get_payment_account(settings, None), "Default")


class TestPosSalesInvoice(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SERIAL_ITEM, has_serial_no=True)
        self.warehouse = get_warehouse("Finished Goods")
        self.settings.update({"pos_document": "Sales Invoice"})

    def make_order(self, number: int, serial: str, *transactions) -> dict:
        data = payloads.pos_order(number, [payloads.line(1, SERIAL_ITEM, 1, "30.00", serial)])
        data["transactions"] = list(transactions)
        return data

    def get_invoice(self, order_name: str):
        order = frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})
        names = frappe.get_all(
            "Sales Invoice Item", {"sales_order": order, "docstatus": 1}, pluck="parent", distinct=True
        )
        self.assertEqual(len(names), 1)
        return frappe.get_doc("Sales Invoice", names[0])

    def test_pos_order_gets_a_sales_invoice_that_updates_stock(self):
        receive_serial(SERIAL_ITEM, "_TEST-INV-1", self.warehouse)

        import_order(self.settings, self.make_order(8501, "_TEST-INV-1"))

        invoice = self.get_invoice("#8501")
        self.assertEqual(invoice.update_stock, 1)
        self.assertEqual(invoice.items[0].serial_no, "_TEST-INV-1")
        self.assertEqual(invoice.items[0].warehouse, self.warehouse)
        self.assertEqual(frappe.db.get_value("Serial No", "_TEST-INV-1", "status"), "Delivered")
        self.assertEqual(self.get_delivery_notes("#8501"), [])

    def test_second_sync_makes_no_second_sales_invoice(self):
        receive_serial(SERIAL_ITEM, "_TEST-INV-2", self.warehouse)
        data = self.make_order(8502, "_TEST-INV-2")

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.get_invoice("#8502")  # fails unless there is exactly one

    def test_invoice_without_a_payment_is_reported(self):
        receive_serial(SERIAL_ITEM, "_TEST-INV-3", self.warehouse)

        import_order(self.settings, self.make_order(8503, "_TEST-INV-3"))

        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8503: Sales Invoice not paid"}))

    def test_payment_entry_of_the_order_pays_the_invoice(self):
        receive_serial(SERIAL_ITEM, "_TEST-INV-4", self.warehouse)
        self.settings.update({"sync_payments": 1, "default_payment_account": get_account("Cash")})

        import_order(self.settings, self.make_order(8504, "_TEST-INV-4", payloads.payment("pay-8504", "30")))

        invoice = self.get_invoice("#8504")
        self.assertEqual(invoice.outstanding_amount, 0)
        self.assertEqual(len(invoice.advances), 1)
        self.assertFalse(frappe.db.exists("Error Log", {"method": "Shopify #8504: Sales Invoice not paid"}))

    def test_unknown_serial_is_reported_and_no_invoice_is_made(self):
        import_order(self.settings, self.make_order(8505, "_TEST-INV-NONE"))

        order = frappe.db.get_value("Sales Order", {"marketplace_order_id": "#8505"})
        self.assertTrue(order)
        self.assertFalse(frappe.db.exists("Sales Invoice Item", {"sales_order": order}))
        error = frappe.db.get_value(
            "Error Log", {"method": "Shopify #8505: Sales Invoice not created"}, "error"
        )
        self.assertIn("make the Sales Invoice by hand", error)

    def test_nothing_is_made_when_the_option_is_none(self):
        receive_serial(SERIAL_ITEM, "_TEST-INV-6", self.warehouse)
        self.settings.pos_document = "None"

        import_order(self.settings, self.make_order(8506, "_TEST-INV-6"))

        order = frappe.db.get_value("Sales Order", {"marketplace_order_id": "#8506"})
        self.assertTrue(order)
        self.assertEqual(self.get_delivery_notes("#8506"), [])
        self.assertFalse(frappe.db.exists("Sales Invoice Item", {"sales_order": order}))

    def get_delivery_notes(self, order_name: str) -> list[str]:
        order = frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})
        return frappe.get_all("Delivery Note Item", {"against_sales_order": order}, pluck="parent")


class TestInvoiceDeliveryNotes(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        self.settings.db_set("invoice_delivery_notes", 1)  # the hook reads the database

    def test_delivery_note_of_a_shopify_order_is_invoiced_after_it_is_saved(self):
        note = make_shopify_delivery_note(8601, {1: 2})

        with patch.object(frappe, "enqueue") as enqueue:
            invoicing.on_delivery_note_submit(note)

        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["delivery_note"], note.name)
        self.assertEqual(enqueue.call_args.kwargs["settings_name"], self.settings.name)
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

    def test_sales_invoice_is_made_once(self):
        note = make_shopify_delivery_note(8602, {1: 2})

        invoicing.create_sales_invoice(note.name, self.settings.name)
        invoicing.create_sales_invoice(note.name, self.settings.name)

        invoices = frappe.get_all(
            "Sales Invoice Item", {"delivery_note": note.name, "docstatus": 1}, pluck="parent"
        )
        self.assertEqual(len(set(invoices)), 1)

    def test_failure_is_reported(self):
        note = make_shopify_delivery_note(8603, {1: 2})

        with patch.object(invoicing, "make_sales_invoice", side_effect=ValueError("no")):
            invoicing.create_sales_invoice(note.name, self.settings.name)

        self.assertTrue(
            frappe.db.exists("Error Log", {"method": f"Shopify {note.name}: Sales Invoice not created"})
        )

    def test_nothing_is_queued_when_cleared(self):
        note = make_shopify_delivery_note(8604, {1: 2})
        self.settings.db_set("invoice_delivery_notes", 0)

        with patch.object(frappe, "enqueue") as enqueue:
            invoicing.on_delivery_note_submit(note)

        enqueue.assert_not_called()

    def test_delivery_note_of_another_marketplace_is_not_invoiced(self):
        note = make_shopify_delivery_note(8605, {1: 2})
        frappe.db.set_value("Sales Order", note.items[0].against_sales_order, "marketplace", None)

        with patch.object(frappe, "enqueue") as enqueue:
            invoicing.on_delivery_note_submit(note)

        enqueue.assert_not_called()

    def test_delivery_note_without_a_sales_order_is_not_invoiced(self):
        note = frappe.new_doc("Delivery Note")

        with patch.object(frappe, "enqueue") as enqueue:
            invoicing.on_delivery_note_submit(note)

        enqueue.assert_not_called()
