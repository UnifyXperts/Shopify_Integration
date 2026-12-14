"""Split Tax By Delivered Items: the tax of the units on each Delivery Note and Sales Invoice."""

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as make_invoice_from_note
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

from shopify_integration.shopify_selling.lines import get_unit_tax
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item
from shopify_integration.tests.fixtures import make_sales_order

SKUS = ("_Test Shopify Line Tax Item A", "_Test Shopify Line Tax Item B")


def order_with_line_tax(number: int) -> dict:
    """taxed_order with the tax of each line: 2.50 on the 2 units of A and 1.25 on the 1 unit of B.

    The tax rows are State Tax 3.25 and City Tax 0.50, 3.75 in all. One unit of A is a third of it.
    """
    data = payloads.taxed_order(number, SKUS)
    for edge, tax in zip(data["lineItems"]["edges"], ("2.50", "1.25"), strict=True):
        edge["node"]["taxLines"] = [{"priceSet": payloads.money(tax)}]
    return data


class LineTaxCase(ShopifyTestCase):
    """A Shopify order with tax on each line, and Split Tax By Delivered Items selected."""

    def setUp(self):
        super().setUp()
        for sku in SKUS:
            make_stock_item(sku)
        self.settings.db_set("split_tax_by_line", 1)
        import_order(self.settings, order_with_line_tax(9301))
        self.order = frappe.get_doc("Sales Order", {"marketplace_order_id": "#9301"})

    def make_partial(self, make, qty: float = 1):
        """A document with qty units of the first line, made from the order."""
        doc = make(self.order.name)
        doc.items = doc.items[:1]
        doc.items[0].qty = qty
        return doc.insert()

    def amounts(self, doc) -> dict[str, float]:
        return {row.description: row.tax_amount for row in doc.taxes}


class TestLineTax(LineTaxCase):
    def test_order_keeps_the_tax_of_one_unit_of_each_line(self):
        self.assertEqual([row.custom_shopify_unit_tax for row in self.order.items], [1.25, 1.25])

    def test_unit_tax_is_over_the_ordered_quantity(self):
        line = {"currentQuantity": 1, "quantity": 4, "taxLines": [{"priceSet": payloads.money("2.00")}]}

        self.assertEqual(get_unit_tax(line), 0.5)

    def test_partial_delivery_note_gets_the_tax_of_its_units(self):
        note = self.make_partial(make_delivery_note)

        self.assertEqual(self.amounts(note), {"State Tax": 1.08, "City Tax": 0.17, "FedEx Ground": 12.5})

    def test_partial_invoice_gets_the_tax_of_its_units(self):
        invoice = self.make_partial(make_sales_invoice)

        self.assertEqual(self.amounts(invoice)["State Tax"], 1.08)

    def test_document_that_completes_the_order_gets_what_is_left(self):
        self.make_partial(make_sales_invoice).submit()
        rest = make_sales_invoice(self.order.name).insert()

        self.assertEqual(self.amounts(rest)["State Tax"], 2.17)
        self.assertEqual(self.amounts(rest)["City Tax"], 0.33)

    def test_whole_delivery_gets_all_the_tax(self):
        note = make_delivery_note(self.order.name).insert()

        self.assertEqual(self.amounts(note), {"State Tax": 3.25, "City Tax": 0.5, "FedEx Ground": 12.5})

    def test_return_gets_its_share_of_the_document_it_returns(self):
        invoice = self.make_partial(make_sales_invoice, qty=2)
        invoice.submit()
        credit_note = make_return_doc("Sales Invoice", invoice.name)
        credit_note.items[0].qty = -1
        credit_note.insert()

        self.assertEqual(self.amounts(invoice)["State Tax"], 2.17)
        self.assertEqual(self.amounts(credit_note)["State Tax"], -1.09)  # 1.08 is left: one of three units

    def test_tax_is_not_split_without_the_option(self):
        self.settings.db_set("split_tax_by_line", 0)

        note = self.make_partial(make_delivery_note)

        self.assertEqual(self.amounts(note)["State Tax"], 3.25)

    def test_other_order_is_not_changed(self):
        order = make_sales_order([2])
        expected = {row.description: row.tax_amount for row in order.taxes}

        note = make_delivery_note(order.name)
        note.items[0].qty = 1
        note.insert()

        self.assertEqual(self.amounts(note), expected)


class TestLineTaxMixedDocuments(LineTaxCase):
    """Partial Delivery Notes, Sales Invoices from the notes and from the order, and returns, in a mixed order.

    The Delivery Notes add up to the tax of the order, and so do the Sales Invoices: no unit is charged twice
    and none is left out. A return takes back the tax of its units.
    """

    def setUp(self):
        super().setUp()
        for row in self.order.items:
            make_stock_entry(
                item_code=row.item_code,
                qty=row.qty,
                to_warehouse=row.warehouse,
                rate=10,
                company=self.order.company,
            )

    def submit(self, make, source: str, quantities: dict[str, float]):
        """A submitted document with these quantities of the A and B items. Other rows are dropped."""
        doc = make(source) if make is not make_return_doc else make_return_doc("Sales Invoice", source)
        doc.items = [row for row in doc.items if row.item_code in quantities]
        for row in doc.items:
            row.qty = quantities[row.item_code]
        doc.insert()
        doc.submit()
        return doc

    def tax(self, docs) -> list[tuple[float, float]]:
        return [(self.amounts(doc)["State Tax"], self.amounts(doc)["City Tax"]) for doc in docs]

    def total(self, docs) -> tuple[float, float]:
        return tuple(round(sum(amounts), 2) for amounts in zip(*self.tax(docs), strict=True))

    def test_notes_and_invoices_each_add_up_to_the_tax_of_the_order(self):
        a, b = SKUS
        so = self.order.name
        note_1 = self.submit(make_delivery_note, so, {a: 1})
        invoice_1 = self.submit(make_invoice_from_note, note_1.name, {a: 1})
        invoice_2 = self.submit(make_sales_invoice, so, {a: 1, b: 1})  # completes the invoices
        note_2 = self.submit(make_delivery_note, so, {a: 1, b: 1})  # completes the notes

        self.assertEqual(self.total((note_1, note_2)), (3.25, 0.5))
        self.assertEqual(self.total((invoice_1, invoice_2)), (3.25, 0.5))

        credit_note = self.submit(make_return_doc, invoice_2.name, {b: -1})
        # B is a third of the tax of the order. The customer keeps paying for the two units of A.
        self.assertEqual(self.total((invoice_1, invoice_2, credit_note)), (2.17, 0.33))

    def test_return_before_the_last_invoice(self):
        a, b = SKUS
        so = self.order.name
        invoice_1 = self.submit(make_sales_invoice, so, {a: 2})
        credit_note = self.submit(make_return_doc, invoice_1.name, {a: -1})
        invoice_2 = self.submit(make_sales_invoice, so, {b: 1})

        # One unit of A and the unit of B are billed: two thirds of the tax of the order.
        self.assertEqual(self.total((invoice_1, credit_note, invoice_2)), (2.17, 0.33))

    def test_drafts_made_before_any_submit_are_worked_out_again_on_submit(self):
        a, b = SKUS
        so = self.order.name
        drafts = []
        for quantities in ({a: 1}, {a: 1}, {b: 1}):
            note = make_delivery_note(so)
            note.items = [row for row in note.items if row.item_code in quantities]
            note.items[0].qty = 1
            drafts.append(note.insert())

        for note in drafts:
            note.reload()
            note.submit()

        self.assertEqual(self.total(drafts), (3.25, 0.5))


class TestLineTaxWithoutUnitTax(LineTaxCase):
    """An order imported before Shopify Unit Tax, or duplicated, has none. ERPNext's Item Wise Tax Detail is used."""

    def setUp(self):
        super().setUp()
        for item in self.order.items:
            item.db_set("custom_shopify_unit_tax", 0)
        self.details = {
            (detail.item_row, detail.tax_row): detail.amount for detail in self.order.item_wise_tax_details
        }

    def share_of_one_unit(self, description: str) -> float:
        """ERPNext's tax of one unit of the first item for the tax row with this description."""
        first = self.order.items[0]
        tax_row = next(row.name for row in self.order.taxes if row.description == description)
        return round(self.details[(first.name, tax_row)] / first.qty, 2)

    def test_partial_delivery_note_gets_the_item_wise_tax_of_its_units(self):
        note = self.make_partial(make_delivery_note)

        for description in ("State Tax", "City Tax"):
            self.assertEqual(self.amounts(note)[description], self.share_of_one_unit(description))
        self.assertEqual(self.amounts(note)["FedEx Ground"], 12.5)

    def test_invoices_add_up_to_the_tax_of_the_order(self):
        first = self.make_partial(make_sales_invoice)
        first.submit()
        rest = make_sales_invoice(self.order.name).insert()

        for description, agreed in (("State Tax", 3.25), ("City Tax", 0.5)):
            self.assertEqual(
                round(self.amounts(first)[description] + self.amounts(rest)[description], 2), agreed
            )
            self.assertLess(self.amounts(first)[description], agreed)
