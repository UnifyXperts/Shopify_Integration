"""
Tell the Taxjar Integration app who calculates and who files the tax of a Shopify order. The TaxJar Tax
Handling of the settings chooses it.

The Taxjar Integration app gives two fields for this on Quotation, Sales Order, Delivery Note and Sales
Invoice. With either value, it keeps the tax rows of the order and asks TaxJar nothing:

- "Calculated and Filed Elsewhere": nothing is sent to TaxJar.
- "Calculated Elsewhere, Filed by ERPNext": each invoice is sent to TaxJar with the Shopify tax.

The Delivery Notes, Sales Invoices and credit notes take the value of the order. With no value, the Taxjar
Integration app calculates the tax as for a sale made in ERPNext.

A site with an older Taxjar Integration does not have the fields. There, this module does nothing.
"""

import frappe
from frappe.query_builder.functions import Coalesce

HANDLING_FIELD = "taxjar_tax_handling"
PLATFORM_FIELD = "taxjar_tax_handling_platform"
FILED_ELSEWHERE = "Calculated and Filed Elsewhere"
FILED_BY_ERPNEXT = "Calculated Elsewhere, Filed by ERPNext"
PLATFORM = "Shopify"
ORDER_ID_PREFIX = "gid://shopify/Order/"


def set_tax_handling(order, settings) -> None:
    """Mark a new Shopify Sales Order before its insert. Then no permission is needed."""
    value = settings.tax_handling if settings.enabled else None
    if value and order.meta.has_field(HANDLING_FIELD):
        order.set(HANDLING_FIELD, value)
        order.set(PLATFORM_FIELD, PLATFORM)


def sync_all_companies() -> None:
    """Mark or clear the documents of each company that has Shopify settings. A job after migrate.

    A job, because the Taxjar Integration app makes its fields in its own after_migrate. That can run after ours.
    """
    for company in set(frappe.get_all("Shopify Integration Settings", pluck="company")):
        sync_company(company)


def sync_company(company: str) -> None:
    """Make the Shopify documents of the company follow the settings, as the settings apply to new orders."""
    if not frappe.get_meta("Sales Order").has_field(HANDLING_FIELD):
        return

    value = get_tax_handling(company)
    if value:
        ShopifyDocuments(company).mark(value)
    else:
        ShopifyDocuments(company).clear()


def get_tax_handling(company: str) -> str | None:
    return frappe.db.get_value(
        "Shopify Integration Settings",
        {"enabled": 1, "company": company, "tax_handling": ["is", "set"]},
        "tax_handling",
    )


class ShopifyDocuments:
    """The Sales Orders of Shopify in one company, and the documents made from them."""

    def __init__(self, company: str):
        self.company = company

    def mark(self, value: str) -> None:
        for doctype, names in self.get_names().items():
            # A document without a value gets it, also when submitted, so that a credit note of an old
            # invoice follows the settings.
            self.update(doctype, names, value, PLATFORM, only_empty=True)
            # A change from one value to the other applies to the orders and the drafts. A submitted Delivery
            # Note or invoice keeps the value that it was submitted with: TaxJar has it, or does not.
            self.update(
                doctype, names, value, PLATFORM, only_platform=PLATFORM, only_drafts=doctype != "Sales Order"
            )

    def clear(self) -> None:
        # Only the value that this app wrote. Another integration may own the rest.
        for doctype, names in self.get_names().items():
            self.update(doctype, names, "", "", only_platform=PLATFORM)

    def get_names(self) -> dict[str, list[str]]:
        orders = frappe.get_all(
            "Sales Order",
            {
                "company": self.company,
                "docstatus": ["<", 2],
                "custom_shopify_order_id_number": ["like", f"{ORDER_ID_PREFIX}%"],
            },
            pluck="name",
        )
        notes = self.get_parents("Delivery Note Item", {"against_sales_order": ["in", orders]})
        invoices = self.get_parents("Sales Invoice Item", {"sales_order": ["in", orders]})
        invoices |= self.get_parents("Sales Invoice Item", {"delivery_note": ["in", list(notes)]})
        # A credit note made without order links follows the invoice it returns.
        invoices |= set(
            frappe.get_all(
                "Sales Invoice",
                {"return_against": ["in", list(invoices)], "docstatus": ["<", 2]},
                pluck="name",
            )
            if invoices
            else []
        )
        return {"Sales Order": orders, "Delivery Note": list(notes), "Sales Invoice": list(invoices)}

    @staticmethod
    def get_parents(child: str, filters: dict) -> set[str]:
        if not filters[next(iter(filters))][1]:
            return set()
        return set(frappe.get_all(child, {**filters, "docstatus": ["<", 2]}, pluck="parent", distinct=True))

    @staticmethod
    def update(
        doctype: str,
        names: list[str],
        value: str,
        platform: str,
        only_platform: str | None = None,
        only_empty: bool = False,
        only_drafts: bool = False,
    ) -> None:
        """A direct update: submitted documents change too. Taxjar allows the change only to a System Manager."""
        if not names:
            return
        table = frappe.qb.DocType(doctype)
        query = (
            frappe.qb.update(table)
            .set(table[HANDLING_FIELD], value)
            .set(table[PLATFORM_FIELD], platform)
            .where(table.name.isin(names))
        )
        if only_platform:
            query = query.where(table[PLATFORM_FIELD] == only_platform)
        if only_empty:
            query = query.where(Coalesce(table[HANDLING_FIELD], "") == "")
        if only_drafts:
            query = query.where(table.docstatus == 0)
        query.run()
