"""Skip TaxJar For Shopify Orders is now the TaxJar Tax Handling. A ticked box is Calculated and Filed Elsewhere."""

import frappe

from shopify_integration.shopify_selling.taxjar import FILED_ELSEWHERE


def execute():
    # Frappe keeps the column of a removed field, so the old value is still there.
    if not frappe.db.has_column("Shopify Integration Settings", "skip_taxjar"):
        return

    frappe.db.sql(
        """
        update `tabShopify Integration Settings`
        set tax_handling = %s
        where skip_taxjar = 1 and coalesce(tax_handling, '') = ''
        """,
        FILED_ELSEWHERE,
    )
