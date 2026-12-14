"""The Journal Entry of a Deposited payout. Its lines are those of the payout page of Shopify."""

import frappe

from shopify_integration.patches.move_payout_accounts_to_fields import get_field_values
from shopify_integration.shopify_selling import payout_journal
from shopify_integration.tests.base import get_account
from shopify_integration.tests.fixtures import COMPANY
from shopify_integration.tests.test_payouts import PAYOUT_ID, PayoutSyncTestCase, payout_node, transaction


def get_ledger(root_type: str, skip: tuple = ()) -> str:
    return frappe.db.get_value(
        "Account",
        {
            "company": COMPANY,
            "is_group": 0,
            "disabled": 0,
            "root_type": root_type,
            "name": ["not in", skip or [""]],
        },
    )


class PayoutJournalTestCase(PayoutSyncTestCase):
    def setUp(self):
        super().setUp()
        self.bank = get_account("Bank")
        self.clearing = get_account("Chargeable")
        self.fees = get_ledger("Expense")
        self.tax = get_account("Tax")
        self.settings.update(
            {
                "make_payout_journal_entries": 1,
                "submit_payout_journal_entries": 1,
                "payout_cost_center": frappe.get_cached_value("Company", COMPANY, "cost_center"),
                "payout_bank_account": self.bank,
                "payout_clearing_account": self.clearing,
                "payout_fee_account": self.fees,
            }
        )
        self.settings.save()

    def lines(self, entry) -> dict:
        return {
            row.user_remark: (row.account, row.debit_in_account_currency, row.credit_in_account_currency)
            for row in entry.accounts
        }

    def entry_lines(self) -> dict:
        name = frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry")
        return self.lines(frappe.get_doc("Journal Entry", name))

    def test_deposited_payout_gets_a_linked_journal_entry(self):
        self.sync([payout_node()])

        payout = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        entry = frappe.get_doc("Journal Entry", payout.journal_entry)
        self.assertEqual(entry.docstatus, 1)
        self.assertEqual(entry.voucher_type, "Bank Entry")
        self.assertEqual(entry.shopify_payout, PAYOUT_ID)
        self.assertEqual(str(entry.posting_date), "2026-11-20")
        self.assertEqual(entry.cheque_no, PAYOUT_ID)

        # The lines of the payout page. Money in is a credit, money out a debit. Empty accounts use Clearing.
        self.assertEqual(
            self.lines(entry),
            {
                "Net Payout": (self.bank, 93.80, 0),
                "Charges": (self.clearing, 0, 110.00),
                "Refunds": (self.clearing, 12.00, 0),
                "Adjustments": (self.clearing, 0.71, 0),
                "Processing fee": (self.fees, 3.49, 0),
            },
        )
        self.assertEqual(entry.total_debit, entry.total_credit)
        self.assertEqual(len(payout.journal_lines), 5)

    def test_types_go_to_the_lines_of_the_payout_page(self):
        """A small payout with a tax, a Collective credit and a dispute with its fee."""
        self.settings.payout_tax_account = self.tax
        self.settings.save()
        transactions = [
            transaction(1, "CHARGE", "100.00", "3.00"),
            transaction(2, "REFUND", "-10.00", "0.00"),
            transaction(3, "TAX_ADJUSTMENT_DEBIT", "-3.36", "0.00"),
            transaction(4, "SHOPIFY_COLLECTIVE_CREDIT", "48.89", "0.00"),
            transaction(5, "DISPUTE_WITHDRAWAL", "-20.00", "15.00"),
        ]
        node = payout_node()
        node["net"]["amount"] = "97.53"  # 115.53 of amounts less 18.00 of fees
        self.sync([node], transactions=transactions)

        self.assertEqual(
            self.entry_lines(),
            {
                "Net Payout": (self.bank, 97.53, 0),
                "Charges": (self.clearing, 0, 100.00),
                "Refunds": (self.clearing, 10.00, 0),
                "Marketplace sales tax": (self.tax, 3.36, 0),
                "Adjustments": (self.clearing, 0, 28.89),
                "Processing fee": (self.fees, 3.00, 0),
                "Adjustments fee": (self.fees, 15.00, 0),
            },
        )

    def test_optional_accounts_are_used_when_set(self):
        other = get_ledger("Liability", skip=(self.tax, self.clearing))
        self.settings.update({"payout_refund_account": other, "payout_adjustment_account": other})
        self.settings.save()
        self.sync([payout_node()])

        lines = self.entry_lines()
        self.assertEqual(lines["Refunds"], (other, 12.00, 0))
        self.assertEqual(lines["Adjustments"], (other, 0.71, 0))
        self.assertEqual(lines["Charges"][0], self.clearing)

    def test_type_names(self):
        names = {
            "Charge": "Charges",
            "Refund": "Refunds",
            "Refund Failure": "Refunds",
            "Tax Adjustment Debit": "Marketplace sales tax",
            "Tax Adjustment Credit Reversal": "Marketplace sales tax",
            "Reserved Funds Withdrawal": "Reserved funds",
            "Advance Funding": "Advances",
            "Shop Cash Credit": "Adjustments",
            "Dispute Withdrawal": "Adjustments",
            "Chargeback Fee": "Adjustments",
        }
        self.assertEqual({t: payout_journal.get_line_name(t) for t in names}, names)

    def test_scheduled_payout_gets_none(self):
        self.sync([payout_node("SCHEDULED")])
        payout = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        self.assertFalse(payout.journal_entry)
        self.assertEqual(len(payout.journal_lines), 5)  # the lines show what the entry will be

    def test_missing_account_is_reported_and_tried_again(self):
        frappe.db.set_value("Shopify Integration Settings", self.settings.name, "payout_fee_account", None)
        self.sync([payout_node()])

        payout = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        self.assertFalse(payout.journal_entry)
        self.assertIn("Processing fee", payout.journal_entry_error)

        frappe.db.set_value(
            "Shopify Integration Settings", self.settings.name, "payout_fee_account", self.fees
        )
        self.sync([payout_node()])  # the payout is final, but its Journal Entry is made now
        payout.reload()
        self.assertTrue(payout.journal_entry)
        self.assertFalse(payout.journal_entry_error)

    def test_incomplete_payout_makes_no_entry(self):
        node = payout_node()
        node["net"]["amount"] = "90.00"  # the transactions give 93.80
        self.sync([node])

        payout = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        self.assertFalse(payout.journal_entry)
        self.assertIn("do not add up", payout.journal_entry_error)

    def test_cancelled_entry_is_made_again_only_with_the_button(self):
        self.sync([payout_node()])
        first = frappe.get_doc("Shopify Payout", PAYOUT_ID).journal_entry
        frappe.get_doc("Journal Entry", first).cancel()

        self.sync([payout_node()])
        self.assertEqual(frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry"), first)

        second = payout_journal.make_journal_entry_now(PAYOUT_ID)
        self.assertNotEqual(second, first)
        self.assertEqual(frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry"), second)

    def test_button_refuses_a_second_entry(self):
        self.sync([payout_node()])
        self.assertRaises(frappe.ValidationError, payout_journal.make_journal_entry_now, PAYOUT_ID)

    def test_settings_need_the_main_accounts(self):
        self.settings.payout_fee_account = None
        self.assertRaises(frappe.ValidationError, self.settings.save)

    def test_settings_refuse_an_account_of_another_company(self):
        self.settings.payout_tax_account = frappe.db.get_value(
            "Account", {"company": ["!=", COMPANY], "is_group": 0}
        ) or frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1})
        self.assertRaises(frappe.ValidationError, self.settings.save)

    def test_patch_moves_the_table_accounts_to_the_fields(self):
        values = get_field_values(
            {
                "Net Payout": "Bank",
                "Charge": "Clearing",
                "Fees": "Fees",
                "Refund": "Clearing",
                "Shop Cash Credit": "Promotions",
                "Tax Adjustment Debit": "Tax",
                "Other Types": "Clearing",
            }
        )
        self.assertEqual(
            values,
            {
                "payout_bank_account": "Bank",
                "payout_clearing_account": "Clearing",
                "payout_fee_account": "Fees",
                "payout_refund_account": None,  # the same as Clearing, so left empty
                "payout_adjustment_account": "Promotions",
                "payout_tax_account": "Tax",
                "payout_other_account": None,
            },
        )

    def test_draft_entry_can_be_deleted_and_is_made_again(self):
        self.settings.submit_payout_journal_entries = 0
        self.settings.save()
        self.sync([payout_node()])
        first = frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry")

        frappe.delete_doc("Journal Entry", first)

        self.assertFalse(frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry"))
        self.sync([payout_node()])  # the next sync makes a new entry
        # Frappe may give the new entry the number of the deleted one, so check the entry, not its name
        second = frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry")
        self.assertTrue(second)
        self.assertEqual(frappe.db.get_value("Journal Entry", second, "shopify_payout"), PAYOUT_ID)

    def test_payout_with_a_draft_entry_can_be_deleted(self):
        self.settings.submit_payout_journal_entries = 0
        self.settings.save()
        self.sync([payout_node()])
        entry = frappe.db.get_value("Shopify Payout", PAYOUT_ID, "journal_entry")

        frappe.delete_doc("Shopify Payout", PAYOUT_ID)

        self.assertFalse(frappe.db.exists("Shopify Payout", PAYOUT_ID))
        self.assertIsNone(frappe.db.get_value("Journal Entry", entry, "shopify_payout"))

    def test_payout_with_a_submitted_entry_cannot_be_deleted(self):
        self.sync([payout_node()])
        self.assertRaises(frappe.ValidationError, frappe.delete_doc, "Shopify Payout", PAYOUT_ID)
