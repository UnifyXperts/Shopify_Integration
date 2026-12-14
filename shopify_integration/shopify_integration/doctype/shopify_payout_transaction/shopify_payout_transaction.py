# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ShopifyPayoutTransaction(Document):
    """A balance transaction of a Shopify payout: a charge, a refund, an adjustment and the like."""
