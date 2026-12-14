# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class ShopifyPayout(Document):
    """A Shopify Payments payout. The payout sync makes and updates it. Users only read it."""

    def on_trash(self):
        """The payout and its Journal Entry link to each other, so one link must go before either is deleted.

        A submitted Journal Entry keeps its payout. A draft or a cancelled one loses the link.
        """
        if not self.journal_entry:
            return
        if frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
            frappe.throw(
                _("Cancel Journal Entry {0} before you delete payout {1}.").format(
                    self.journal_entry, self.name
                )
            )
        frappe.db.set_value(
            "Journal Entry", self.journal_entry, "shopify_payout", None, update_modified=False
        )
