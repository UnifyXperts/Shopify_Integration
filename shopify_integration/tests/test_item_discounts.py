"""Split Discounts Across Items: every Shopify discount on the item rows, none on the order."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

from shopify_integration.shopify_selling import lines, pos_documents, webhooks
from shopify_integration.shopify_selling.lines import split_total
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item

SKUS = ("_Test Shopify Discount A", "_Test Shopify Discount B")


def discounted_order(number: int, *lines) -> dict:
    """taxed_order with these lines: 3.75 of tax and 12.50 of shipping, and a cart discount of 5.00."""
    data = payloads.taxed_order(number, SKUS)
    data["lineItems"]["edges"] = list(lines)
    return data


def five_off(number: int) -> dict:
    """55.00 of items and 5.00 off the order. Shopify gives 4.00 of it to line 1 and 1.00 to line 2."""
    return discounted_order(
        number,
        payloads.discounted_line(1, SKUS[0], 2, "20.00", "4.00"),
        payloads.discounted_line(2, SKUS[1], 1, "15.00", "1.00"),
    )


class ItemDiscountTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        for sku in SKUS:
            make_stock_item(sku)
        self.split(True)

    def split(self, on: bool) -> None:
        self.settings.split_discounts_by_item = int(on)
        self.settings.db_set("split_discounts_by_item", int(on))  # the webhook reads the database

    def get_order(self, order_name: str, docstatus: int = 1):
        name = frappe.db.get_value(
            "Sales Order", {"marketplace_order_id": order_name, "docstatus": docstatus}
        )
        self.assertTrue(name, f"No Sales Order for Shopify order {order_name}")
        return frappe.get_doc("Sales Order", name)

    def rows(self, order) -> list[tuple]:
        return [
            (row.item_code, row.qty, row.price_list_rate, row.discount_amount, row.rate)
            for row in order.items
        ]


class TestItemDiscounts(ItemDiscountTestCase):
    def test_order_discount_goes_on_the_item_rows(self):
        import_order(self.settings, five_off(9101))

        order = self.get_order("#9101")
        self.assertEqual(
            self.rows(order),
            [(SKUS[0], 2, 20, 2, 18), (SKUS[1], 1, 15, 1, 14)],
        )
        self.assertEqual(order.discount_amount, 0)
        self.assertEqual(order.custom_shopify_item_discounts, 1)
        self.assertEqual(order.grand_total, 66.25)  # the same total as with the order discount

    def import_three_for_twenty(self, number: int, precision: int = 2):
        """3 units of 10.00 with 10.00 off: 20.00, which is 6.666... a unit. The site keeps rates to these decimals."""
        data = discounted_order(number, payloads.discounted_line(1, SKUS[0], 3, "10.00", "10.00"))
        with patch.object(lines, "get_unit_precision", return_value=precision):
            import_order(self.settings, data)
        return self.get_order(f"#{number}")

    def test_total_that_two_decimals_cannot_divide_goes_in_two_rows(self):
        order = self.import_three_for_twenty(9102)

        self.assertEqual(self.rows(order), [(SKUS[0], 2, 10, 3.33, 6.67), (SKUS[0], 1, 10, 3.34, 6.66)])
        self.assertEqual(
            {row.custom_shopify_line_item_id for row in order.items}, {"gid://shopify/LineItem/1"}
        )
        self.assertEqual(order.net_total, 20)

    def test_uneven_rows_keep_their_total_on_the_delivery_note(self):
        order = self.import_three_for_twenty(9108)
        note = make_delivery_note(order.name)

        note.calculate_taxes_and_totals()

        self.assertEqual([(row.qty, row.rate) for row in note.items], [(2, 6.67), (1, 6.66)])
        self.assertEqual(note.net_total, 20)

    def test_partial_delivery_note_gets_the_discount_of_its_units(self):
        import_order(self.settings, five_off(9103))
        note = make_delivery_note(self.get_order("#9103").name)
        note.items = [row for row in note.items if row.item_code == SKUS[0]]
        note.items[0].qty = 1

        note.calculate_taxes_and_totals()

        self.assertEqual(note.discount_amount, 0)
        self.assertEqual((note.items[0].rate, note.items[0].amount), (18, 18))

    def test_removed_units_keep_their_share_of_the_discount(self):
        # 3 units ordered with 3.00 off, 1 removed: the 2 that are left get 2.00 of it.
        line = payloads.discounted_line(1, SKUS[0], 2, "10.00", "3.00", ordered=3)
        import_order(self.settings, discounted_order(9104, line))

        self.assertEqual(self.rows(self.get_order("#9104")), [(SKUS[0], 2, 10, 1, 9)])

    def test_free_unit_keeps_a_rate_of_zero(self):
        import_order(
            self.settings, discounted_order(9105, payloads.discounted_line(1, SKUS[0], 1, "10.00", "10.00"))
        )

        self.assertEqual(self.rows(self.get_order("#9105")), [(SKUS[0], 1, 10, 10, 0)])

    def test_line_without_a_discount_is_one_row_at_its_price(self):
        import_order(
            self.settings, discounted_order(9106, payloads.discounted_line(1, SKUS[0], 4, "12.50", "0"))
        )

        self.assertEqual(self.rows(self.get_order("#9106")), [(SKUS[0], 4, 12.5, 0, 12.5)])

    def test_order_discount_stays_on_the_order_when_cleared(self):
        self.split(False)

        import_order(self.settings, five_off(9107))

        order = self.get_order("#9107")
        self.assertEqual(order.discount_amount, 5)
        self.assertEqual(order.custom_shopify_item_discounts, 0)
        self.assertEqual([(row.qty, row.rate) for row in order.items], [(2, 20), (1, 15)])


class TestItemDiscountWebhook(ItemDiscountTestCase):
    def amend(self, data: dict, webhook_id: str = "hook-1") -> None:
        self.settings.db_set({"order_edit_webhook": 1, "client_secret": "shh"})
        with patch.object(webhooks, "fetch_order", return_value=data):
            webhooks.amend_sales_order(self.settings.name, data["id"], webhook_id)

    def docstatuses(self, order_name: str) -> list[int]:
        return frappe.get_all(
            "Sales Order", {"marketplace_order_id": order_name}, pluck="docstatus", order_by="creation"
        )

    def test_unchanged_order_is_left_alone(self):
        data = discounted_order(9201, payloads.discounted_line(1, SKUS[0], 3, "10.00", "10.00"))
        import_order(self.settings, data)

        self.amend(deepcopy(data))

        self.assertEqual(self.docstatuses("#9201"), [1])

    def test_order_imported_before_the_option_is_left_alone(self):
        # Imported with the order discount on the order, then the option is selected.
        self.split(False)
        data = five_off(9202)
        import_order(self.settings, data)
        self.split(True)

        self.amend(deepcopy(data))

        self.assertEqual(self.docstatuses("#9202"), [1])

    def test_changed_quantity_amends_the_order_with_the_discount_on_the_items(self):
        data = five_off(9203)
        import_order(self.settings, data)
        edited = deepcopy(data)
        edited["lineItems"]["edges"][0]["node"]["currentQuantity"] = 1  # one unit removed

        self.amend(edited)

        self.assertEqual(self.docstatuses("#9203"), [2, 1])
        self.assertEqual(self.rows(self.get_order("#9203"))[0], (SKUS[0], 1, 20, 2, 18))


class TestSplitTotal(ItemDiscountTestCase):
    def test_total_that_divides_is_one_rate(self):
        self.assertEqual(split_total(36.0, 2, 2), [(2, 18.0)])

    def test_left_over_cents_go_to_some_units(self):
        self.assertEqual(split_total(20.0, 3, 2), [(2, 6.67), (1, 6.66)])

    def test_rows_add_up_to_the_total(self):
        for total, qty in ((99.99, 7), (0.05, 3), (1234.56, 11)):
            units = split_total(total, qty, 2)
            self.assertEqual(sum(q for q, _ in units), qty)
            self.assertAlmostEqual(sum(q * rate for q, rate in units), total, places=6)

    def test_currency_without_decimals(self):
        self.assertEqual(split_total(1000, 3, 0), [(1, 334.0), (2, 333.0)])

    def test_nothing_left_is_zero(self):
        self.assertEqual(split_total(0, 2, 2), [(2, 0.0)])


class TestSharedSerials(ItemDiscountTestCase):
    def test_serials_of_a_line_are_shared_out_over_its_rows(self):
        rows = [SimpleNamespace(so_detail="r1", qty=2), SimpleNamespace(so_detail="r2", qty=1)]
        line_ids = {"r1": "line-1", "r2": "line-1"}

        shared = pos_documents.share_serials(rows, line_ids, {"line-1": ["SN1", "SN2", "SN3"]})

        self.assertEqual([serials for _, serials in shared], [["SN1", "SN2"], ["SN3"]])

    def test_line_with_one_row_takes_all_its_serials(self):
        rows = [SimpleNamespace(so_detail="r1", qty=2)]

        shared = pos_documents.share_serials(rows, {"r1": "line-1"}, {"line-1": ["SN1", "SN2", "SN3"]})

        self.assertEqual(shared[0][1], ["SN1", "SN2", "SN3"])  # set_serials then reports 2 needed, 3 given
