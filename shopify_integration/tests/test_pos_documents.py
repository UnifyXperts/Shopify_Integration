import frappe

from shopify_integration.shopify_selling.order import import_order
from shopify_integration.shopify_selling.pos_documents import get_serials
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import (
    ShopifyTestCase,
    get_warehouse,
    make_stock_item,
    receive_serial,
)

SERIAL_ITEM = "_Test Shopify Serial Item"


class TestPosDelivery(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SERIAL_ITEM, has_serial_no=True)
        self.warehouse = get_warehouse("Finished Goods")

    def test_pos_order_is_delivered_from_the_warehouse_of_its_serial(self):
        receive_serial(SERIAL_ITEM, "_TEST-SN-1", self.warehouse)

        import_order(self.settings, self.pos_order(8001, "_TEST-SN-1"))

        note = self.get_delivery_note("#8001")
        self.assertEqual(note.docstatus, 1)
        self.assertEqual(note.items[0].serial_no, "_TEST-SN-1")
        self.assertEqual(note.items[0].warehouse, self.warehouse)
        self.assertEqual(frappe.db.get_value("Serial No", "_TEST-SN-1", "status"), "Delivered")

    def test_second_sync_makes_no_second_delivery_note(self):
        receive_serial(SERIAL_ITEM, "_TEST-SN-2", self.warehouse)
        data = self.pos_order(8002, "_TEST-SN-2")

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.assertEqual(len(self.get_delivery_notes("#8002")), 1)

    def test_unknown_serial_is_reported_and_the_sync_tries_again(self):
        data = self.pos_order(8003, "_TEST-SN-3")
        title = "Shopify #8003: Delivery Note not created"

        import_order(self.settings, data)
        import_order(self.settings, data)

        self.assertEqual(self.get_delivery_notes("#8003"), [])
        self.assertTrue(self.get_sales_order_name("#8003"))  # the Sales Order stays
        self.assertEqual(frappe.db.count("Error Log", {"method": title}), 1)
        error = frappe.db.get_value("Error Log", {"method": title}, "error")
        self.assertIn("Serial No _TEST-SN-3 is not in ERPNext", error)
        self.sendmail.assert_called_once()

        receive_serial(SERIAL_ITEM, "_TEST-SN-3", self.warehouse)
        import_order(self.settings, data)

        self.assertEqual(len(self.get_delivery_notes("#8003")), 1)

    def test_serial_count_must_match_the_quantity(self):
        receive_serial(SERIAL_ITEM, "_TEST-SN-4", self.warehouse)

        import_order(self.settings, self.pos_order(8004, "_TEST-SN-4", qty=2))

        self.assertEqual(self.get_delivery_notes("#8004"), [])
        error = frappe.db.get_value(
            "Error Log", {"method": "Shopify #8004: Delivery Note not created"}, "error"
        )
        self.assertIn("2 needed, but Shopify has 1 Serial Nos", error)

    def test_serial_that_is_already_delivered_is_reported(self):
        receive_serial(SERIAL_ITEM, "_TEST-SN-5", self.warehouse)
        import_order(self.settings, self.pos_order(8005, "_TEST-SN-5"))

        import_order(self.settings, self.pos_order(8006, "_TEST-SN-5"))

        self.assertEqual(self.get_delivery_notes("#8006"), [])
        error = frappe.db.get_value(
            "Error Log", {"method": "Shopify #8006: Delivery Note not created"}, "error"
        )
        self.assertIn("Serial No _TEST-SN-5 is Delivered, not Active", error)

    def test_failure_is_attached_to_the_sales_order(self):
        import_order(self.settings, self.pos_order(8007, "_TEST-SN-7"))

        log = frappe.db.get_value(
            "Error Log",
            {"method": "Shopify #8007: Delivery Note not created"},
            ["reference_doctype", "reference_name"],
            as_dict=True,
        )
        self.assertEqual(log.reference_doctype, "Sales Order")
        self.assertEqual(log.reference_name, self.get_sales_order_name("#8007"))

    def test_online_order_gets_no_delivery_note(self):
        receive_serial(SERIAL_ITEM, "_TEST-SN-8", self.warehouse)
        data = self.pos_order(8008, "_TEST-SN-8")
        data["sourceName"] = "web"

        import_order(self.settings, data)

        self.assertEqual(self.get_delivery_notes("#8008"), [])

    def test_serials_are_listed_for_each_line(self):
        lines = [
            payloads.line(1, SERIAL_ITEM, 2, "1", serials="A1, A2 ,"),
            payloads.line(2, SERIAL_ITEM, 1, "1"),
        ]
        lines[1]["node"]["customAttributes"] = [{"key": "serial number", "value": "B1"}]

        self.assertEqual(
            get_serials(payloads.pos_order(1, lines)),
            {"gid://shopify/LineItem/1": ["A1", "A2"], "gid://shopify/LineItem/2": ["B1"]},
        )

    def pos_order(self, number: int, serials: str, qty: int = 1) -> dict:
        return payloads.pos_order(number, [payloads.line(1, SERIAL_ITEM, qty, "30.00", serials)])

    def get_sales_order_name(self, order_name: str) -> str | None:
        return frappe.db.get_value("Sales Order", {"marketplace_order_id": order_name})

    def get_delivery_notes(self, order_name: str) -> list[str]:
        return frappe.get_all(
            "Delivery Note Item",
            {"against_sales_order": self.get_sales_order_name(order_name), "docstatus": 1},
            pluck="parent",
            distinct=True,
        )

    def get_delivery_note(self, order_name: str):
        (name,) = self.get_delivery_notes(order_name)
        return frappe.get_doc("Delivery Note", name)
