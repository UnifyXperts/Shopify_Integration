"""
The tax of the items that a Delivery Note or a Sales Invoice delivers. Used when Split Tax By Delivered Items is
selected.

A Shopify tax is an "Actual" row on the Sales Order, and ERPNext copies the whole row to each Delivery Note and
invoice. So a partial delivery would charge the tax of the whole order. Instead, each document gets the tax that
Shopify charged on its units: the Shopify Unit Tax of each Sales Order Item times the delivered quantity. An
order without it, imported before the field or duplicated, uses the Item Wise Tax Detail of the Sales Order. The
document that completes the order gets what is left, so the documents add up to the tax that the customer paid.
Each kind of document (Delivery Note, Sales Invoice) keeps its own count, returns included: a return takes back
the tax of its units.

Shipping rows do not change. The EasyPost Integration app splits shipping when it adds shipping charges.
An invoice made from a Delivery Note keeps the tax of the Delivery Note.
"""

import frappe
from frappe.utils import flt

ORDER_ID_PREFIX = "gid://shopify/Order/"
ORDER_FIELDS = {"Delivery Note": "against_sales_order", "Sales Invoice": "sales_order"}


def split_line_tax(doc, method=None):
    """Delivery Note and Sales Invoice before_validate hook. ERPNext adds up the totals after it.

    It runs on each save of a draft and again on submit: a draft can be stale, as the other documents of the
    order can be submitted, cancelled or returned after it was saved.
    """
    if not (doc.docstatus == 0 or doc.get("_action") == "submit") or not doc.get("items"):
        return
    if doc.doctype == "Sales Invoice" and any(row.get("delivery_note") for row in doc.items):
        return

    sales_order = get_shopify_order(doc)
    if sales_order and is_selected(doc.company):
        LineTax(doc, sales_order).apply()


def get_shopify_order(doc) -> str | None:
    """The one Shopify Sales Order of the document. None for any other document."""
    orders = {row.get(ORDER_FIELDS[doc.doctype]) for row in doc.items}
    if len(orders) != 1 or None in orders:
        return None
    sales_order = orders.pop()
    order_id = frappe.db.get_value("Sales Order", sales_order, "custom_shopify_order_id_number") or ""
    return sales_order if order_id.startswith(ORDER_ID_PREFIX) else None


def is_selected(company: str) -> bool:
    return bool(
        frappe.db.exists(
            "Shopify Integration Settings", {"enabled": 1, "split_tax_by_line": 1, "company": company}
        )
    )


class LineTax:
    """The tax rows of one document of one Shopify Sales Order."""

    def __init__(self, doc, sales_order: str):
        self.doc = doc
        self.sales_order = sales_order
        self.order_field = ORDER_FIELDS[doc.doctype]

    def apply(self) -> None:
        # Two documents of the order submitted at once would both read the tax charged before them.
        frappe.db.get_value("Sales Order", self.sales_order, "name", for_update=True)
        agreed = get_tax_rows(self.sales_order)
        rows = [row for row in self.doc.taxes if row.charge_type == "Actual" and key(row) in agreed]
        if not rows:
            return

        ordered, weights = get_weights(self.sales_order)
        done = self.get_done_qty(list(ordered))
        charged = self.get_charged()
        for row in rows:
            unit = weights.get(key(row)) or {}
            whole = sum(unit.get(detail, 0) * qty for detail, qty in ordered.items())
            if not whole:
                continue
            this = sum(unit.get(item.get("so_detail"), 0) * flt(item.qty) for item in self.doc.items)
            before = sum(unit.get(detail, 0) * qty for detail, qty in done.items())
            # Rounded on the running total, not on each document: the rounding cannot add up over many
            # documents, and the document that completes the order gets exactly what is left.
            share = min(max((before + this) / whole, 0), 1)
            row.tax_amount = flt(flt(agreed[key(row)] * share, 2) - charged.get(key(row), 0), 2)

    def get_done_qty(self, so_details: list[str]) -> dict[str, float]:
        """The quantity of each Sales Order row on the other submitted documents of this kind, less returns."""
        done = {}
        for row in self.get_other_items({"so_detail": ["in", so_details]}, ["so_detail", "qty"]):
            done[row.so_detail] = done.get(row.so_detail, 0) + flt(row.qty)
        return done

    def get_charged(self) -> dict[tuple, float]:
        """The tax of each row on the other submitted documents of this kind of the Sales Order."""
        parents = {
            row.parent for row in self.get_other_items({self.order_field: self.sales_order}, ["parent"])
        }
        if not parents:
            return {}
        charged = {}
        for row in frappe.get_all(
            "Sales Taxes and Charges",
            filters={"parenttype": self.doc.doctype, "parent": ["in", list(parents)]},
            fields=["account_head", "description", "tax_amount"],
        ):
            charged[key(row)] = charged.get(key(row), 0) + flt(row.tax_amount)
        return charged

    def get_other_items(self, filters: dict, fields: list[str]) -> list:
        """Rows of the other submitted documents of this kind.

        A return is in it with its negative quantity and tax, so units that come back and go out again
        are charged once.
        """
        return frappe.get_all(
            f"{self.doc.doctype} Item",
            filters={**filters, "docstatus": 1, "parent": ["!=", self.doc.name or ""]},
            fields=[*fields, "parent"],
        )


def get_weights(sales_order: str) -> tuple[dict[str, float], dict[tuple, dict[str, float]]]:
    """The ordered qty of each Sales Order row, and the tax of one unit of each row for each tax row.

    The Shopify Unit Tax is the tax that Shopify charged, the same for each tax row. An order imported before
    the field, or duplicated, has none. Then each tax row uses the share of each item that ERPNext stored in
    the Item Wise Tax Detail of the Sales Order.
    """
    items = frappe.get_all(
        "Sales Order Item",
        filters={"parent": sales_order, "parenttype": "Sales Order"},
        fields=["name", "qty", "custom_shopify_unit_tax"],
    )
    ordered = {item.name: flt(item.qty) for item in items if flt(item.qty)}
    if any(flt(item.custom_shopify_unit_tax) for item in items):
        unit = {item.name: flt(item.custom_shopify_unit_tax) for item in items}
        return ordered, {row_key: unit for row_key in get_tax_rows(sales_order)}
    return ordered, get_item_wise_weights(sales_order, ordered)


def get_item_wise_weights(sales_order: str, ordered: dict[str, float]) -> dict[tuple, dict[str, float]]:
    tax_rows = {
        row.name: key(row)
        for row in frappe.get_all(
            "Sales Taxes and Charges",
            filters={"parenttype": "Sales Order", "parent": sales_order},
            fields=["name", "account_head", "description"],
        )
    }
    weights = {}
    for detail in frappe.get_all(
        "Item Wise Tax Detail",
        filters={"parenttype": "Sales Order", "parent": sales_order},
        fields=["item_row", "tax_row", "amount"],
    ):
        if detail.tax_row in tax_rows and ordered.get(detail.item_row):
            unit = weights.setdefault(tax_rows[detail.tax_row], {})
            unit[detail.item_row] = (
                unit.get(detail.item_row, 0) + flt(detail.amount) / ordered[detail.item_row]
            )
    return weights


def get_tax_rows(sales_order: str) -> dict[tuple, float]:
    """The amount of each Actual tax row of the Sales Order. Shipping rows are left out."""
    shipping = get_shipping_accounts(frappe.db.get_value("Sales Order", sales_order, "company"))
    rows = frappe.get_all(
        "Sales Taxes and Charges",
        filters={"parenttype": "Sales Order", "parent": sales_order, "charge_type": "Actual"},
        fields=["account_head", "description", "tax_amount"],
    )
    return {key(row): flt(row.tax_amount) for row in rows if row.account_head not in shipping}


def get_shipping_accounts(company: str) -> set[str]:
    accounts = set(
        frappe.get_all("Shopify Integration Settings", {"company": company}, pluck="shipping_account")
    )
    if "easypost_integration" in frappe.get_installed_apps():
        settings = frappe.get_cached_doc("EasyPost Settings")
        if settings.get("add_shipping_charges"):
            accounts.add(settings.get("shipping_charge_account"))
    return accounts - {None, ""}


def key(row) -> tuple[str, str]:
    """A tax row on the documents of an order: ERPNext copies the account and the description."""
    return row.account_head, row.description or ""
