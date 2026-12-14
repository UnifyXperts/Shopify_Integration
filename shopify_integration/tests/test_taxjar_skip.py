"""TaxJar Tax Handling: the Tax Handling of the Taxjar Integration app on Shopify documents."""

from unittest.mock import MagicMock, patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice

from shopify_integration.shopify_selling import taxjar
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item
from shopify_integration.tests.fixtures import COMPANY, make_sales_order

SKU = "_Test Shopify TaxJar Item"


class TestTaxjarSkip(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        if not frappe.get_meta("Sales Order").has_field(taxjar.HANDLING_FIELD):
            self.skipTest("The Taxjar Integration app of this site has no Tax Handling fields")
        make_stock_item(SKU)

    def import_shopify_order(self, number: int = 9101):
        import_order(self.settings, payloads.taxed_order(number, (SKU, SKU)))
        return frappe.get_doc("Sales Order", {"marketplace_order_id": f"#{number}"})

    def select_skip(self, selected: bool = True, value: str = taxjar.FILED_ELSEWHERE) -> None:
        self.settings.db_set("tax_handling", value if selected else "")

    def assert_filed_elsewhere(self, doc) -> None:
        self.assertEqual(doc.get(taxjar.HANDLING_FIELD), taxjar.FILED_ELSEWHERE)
        self.assertEqual(doc.get(taxjar.PLATFORM_FIELD), taxjar.PLATFORM)

    def assert_not_marked(self, doc) -> None:
        self.assertFalse(doc.get(taxjar.HANDLING_FIELD))
        self.assertFalse(doc.get(taxjar.PLATFORM_FIELD))

    def test_order_is_filed_elsewhere_when_the_option_is_selected(self):
        self.select_skip()

        self.assert_filed_elsewhere(self.import_shopify_order())

    def test_order_is_not_marked_without_the_option(self):
        self.assert_not_marked(self.import_shopify_order())

    def test_order_is_not_marked_when_the_settings_are_disabled(self):
        self.select_skip()
        self.settings.db_set("enabled", 0)
        order = frappe.new_doc("Sales Order")

        taxjar.set_tax_handling(order, self.settings)

        self.assert_not_marked(order)

    def test_order_is_not_marked_on_a_site_without_the_field(self):
        self.select_skip()
        order = MagicMock()
        order.meta.has_field.return_value = False

        taxjar.set_tax_handling(order, self.settings)

        order.set.assert_not_called()

    def test_delivery_note_and_invoice_keep_the_tax_of_the_order(self):
        # Imported here: a site without the Taxjar Integration app skips these tests in setUp.
        from taxjar_integration.taxjar_integration.external_tax import get_tax_handling

        self.select_skip()
        order = self.import_shopify_order()
        note = make_delivery_note(order.name).insert()
        invoice = make_sales_invoice(order.name).insert()

        for doc in (note, invoice):
            self.assert_filed_elsewhere(doc)
            self.assertTrue(get_tax_handling(doc).filed_elsewhere)
            self.assertEqual(
                [(row.account_head, row.tax_amount) for row in doc.taxes],
                [(row.account_head, row.tax_amount) for row in order.taxes],
            )

    def test_other_order_is_not_marked(self):
        self.select_skip()
        order = make_sales_order([1])

        self.assert_not_marked(order)
        self.assert_not_marked(make_sales_invoice(order.name).insert())

    def test_sync_marks_the_documents_made_before_the_option(self):
        order = self.import_shopify_order()
        note = make_delivery_note(order.name).insert()
        invoice = make_sales_invoice(order.name).insert()
        other = make_sales_order([1])

        self.select_skip()
        taxjar.sync_company(COMPANY)

        for doc in (order, note, invoice):
            doc.reload()
            self.assert_filed_elsewhere(doc)
        other.reload()
        self.assert_not_marked(other)

    def test_sync_clears_only_the_shopify_value_when_the_option_is_cleared(self):
        self.select_skip()
        order = self.import_shopify_order()
        other = make_sales_order([1])
        other.db_set({taxjar.HANDLING_FIELD: taxjar.FILED_ELSEWHERE, taxjar.PLATFORM_FIELD: "Amazon"})
        other.db_set("custom_shopify_order_id_number", "gid://shopify/Order/9102")

        self.select_skip(False)
        taxjar.sync_company(COMPANY)

        order.reload()
        other.reload()
        self.assert_not_marked(order)
        self.assertEqual(other.get(taxjar.PLATFORM_FIELD), "Amazon")

    def test_sync_does_nothing_for_another_company(self):
        order = self.import_shopify_order()
        self.select_skip()

        taxjar.sync_company("_Another Company")

        order.reload()
        self.assert_not_marked(order)

    def test_change_of_the_option_queues_the_sync(self):
        with patch.object(frappe, "enqueue") as enqueue:
            self.settings.reload()
            self.settings.tax_handling = taxjar.FILED_ELSEWHERE
            self.settings.save()

        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["company"], COMPANY)

    def test_other_change_does_not_queue_the_sync(self):
        with patch.object(frappe, "enqueue") as enqueue:
            self.settings.reload()
            self.settings.delivery_days = 5
            self.settings.save()

        enqueue.assert_not_called()

    def test_order_is_filed_by_erpnext_when_that_value_is_chosen(self):
        self.select_skip(value=taxjar.FILED_BY_ERPNEXT)

        order = self.import_shopify_order()

        self.assertEqual(order.get(taxjar.HANDLING_FIELD), taxjar.FILED_BY_ERPNEXT)
        self.assertEqual(order.get(taxjar.PLATFORM_FIELD), taxjar.PLATFORM)

    def test_change_of_value_moves_orders_and_drafts_but_not_submitted_invoices(self):
        self.select_skip()
        order = self.import_shopify_order()
        submitted = make_sales_invoice(order.name)
        submitted.items = submitted.items[:1]
        submitted.insert()
        submitted.submit()
        draft = make_sales_invoice(order.name).insert()

        self.select_skip(value=taxjar.FILED_BY_ERPNEXT)
        taxjar.sync_company(COMPANY)

        for doc in (order, submitted, draft):
            doc.reload()
        self.assertEqual(order.get(taxjar.HANDLING_FIELD), taxjar.FILED_BY_ERPNEXT)
        self.assertEqual(draft.get(taxjar.HANDLING_FIELD), taxjar.FILED_BY_ERPNEXT)
        self.assert_filed_elsewhere(submitted)

    def test_patch_turns_a_ticked_skip_into_filed_elsewhere(self):
        from shopify_integration.patches import set_tax_handling_from_skip_taxjar

        if not frappe.db.has_column("Shopify Integration Settings", "skip_taxjar"):
            self.skipTest("The site never had Skip TaxJar For Shopify Orders")
        frappe.db.set_value(
            "Shopify Integration Settings", self.settings.name, {"skip_taxjar": 1, "tax_handling": ""}
        )

        set_tax_handling_from_skip_taxjar.execute()

        self.settings.reload()
        self.assertEqual(self.settings.tax_handling, taxjar.FILED_ELSEWHERE)
