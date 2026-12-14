"""
The item rows of a Sales Order, from the lines of a Shopify order.

With Split Discounts Across Items, every discount of a line comes off its item price, also the share of an
order discount that Shopify gives the line. The Sales Order then has no order discount, so a partial
Delivery Note gets the discount of the units that it ships. Without it, a row has the price after the line
discounts, and the order discount is one amount on the Sales Order.
"""

import frappe
from frappe.utils import cint, flt

from .alerts import OrderError


def get_item_rows(data: dict, settings, vat_rate: float = 0.0) -> list[dict]:
    """The rows of each Shopify line that still has a quantity. Every SKU must be an Item Code.

    With a vat_rate, the Shopify prices include tax and the rate of a row is the price without it.
    """
    lines = get_current_lines(data)
    ensure_items(settings, lines)
    precision = get_unit_precision(data)
    split = bool(settings.split_discounts_by_item)
    rows = []
    for line in lines:
        rows += get_line_rows(line, settings.backlog_warehouse, vat_rate, split, precision)
    return rows


def get_current_lines(data: dict) -> list[dict]:
    return [edge["node"] for edge in data["lineItems"]["edges"] if edge["node"]["currentQuantity"]]


def get_line_rows(
    line: dict, warehouse: str | None, vat_rate: float, split_discounts: bool, precision: int
) -> list[dict]:
    """The rows of one line: one row, or two when the discounts are on the items. See split_total."""
    if not split_discounts:
        return [get_item_row(line, warehouse, vat_rate)]
    return get_discounted_rows(line, warehouse, vat_rate, precision)


def get_unit_precision(data: dict) -> int:
    """The decimals of a unit price that every document of the order keeps.

    A site can keep more decimals of a rate on the Sales Order than on the Delivery Note or the Sales Invoice.
    Then 6.66667 on the order is 6.67 on the Delivery Note, and 3 units are 20.01. A price in the smallest
    unit that all of them keep, cents for most currencies, is the same on every document.
    """
    currency = data.get("presentmentCurrencyCode") or None  # None: the currency of the field
    fields = (
        ("Sales Order Item", "rate"),
        ("Delivery Note Item", "rate"),
        ("Sales Invoice Item", "rate"),
        ("Sales Order Item", "amount"),
    )
    return min(cint(frappe.get_precision(doctype, field, currency=currency)) for doctype, field in fields)


def get_amount(money: dict | None) -> float:
    """The amount of a Shopify MoneyBag, in the currency the customer paid."""
    money = money or {}
    amount = money.get("presentmentMoney") or money.get("shopMoney") or {}
    return float(amount.get("amount") or 0)


def get_item_row(line: dict, warehouse: str | None, vat_rate: float) -> dict:
    rate = round(get_amount(line["discountedUnitPriceSet"]) / (1 + vat_rate), 5)
    return {
        **get_line_fields(line, warehouse),
        "qty": line["currentQuantity"],
        "rate": rate,
        "price_list_rate": rate,  # keeps the Shopify price when the Price List has none
    }


def get_discounted_rows(line: dict, warehouse: str | None, vat_rate: float, precision: int) -> list[dict]:
    """Rows with the Shopify price as the Price List Rate and every discount of the line off it.

    Shopify spreads a discount over every unit of the line, removed and refunded ones too.
    So the units that are left get their share: the discount divided by the ordered quantity.
    """
    current = line["currentQuantity"]
    ordered = line["quantity"] or current
    price = get_amount(line["originalUnitPriceSet"])
    discount = sum(get_amount(allocation["allocatedAmountSet"]) for allocation in line["discountAllocations"])
    total = (price * current - discount * current / ordered) / (1 + vat_rate)
    list_rate = round(price / (1 + vat_rate), 5)

    if vat_rate:
        # A price with tax is not exact in ERPNext anyway: the tax rows work the tax out again from its rate.
        units = [(current, round(total / current, 5))]
    else:
        units = split_total(total, current, precision)

    return [
        {
            **get_line_fields(line, warehouse),
            "qty": qty,
            "price_list_rate": list_rate,
            "discount_amount": flt(list_rate - rate, precision if not vat_rate else 5),
            "rate": rate,
        }
        for qty, rate in units
    ]


def split_total(total: float, qty: int, precision: int) -> list[tuple[int, float]]:
    """Unit rates of the precision whose sum for the quantity is the total, as [(qty, rate)].

    20.00 for 3 units cannot be one rate in cents. Then some units are one cent more than the others:
    2 at 6.67 and 1 at 6.66. The rows add up to the total on every document.
    """
    scale = 10**precision
    cents = max(round(total * scale), 0)
    low, extra = divmod(cents, qty)  # `extra` units get one cent more
    units = []
    if extra:
        units.append((extra, flt((low + 1) / scale, precision)))
    if qty - extra:
        units.append((qty - extra, flt(low / scale, precision)))
    return units


def get_line_fields(line: dict, warehouse: str | None) -> dict:
    return {
        "item_code": line["sku"],
        "warehouse": warehouse,
        "custom_sku": line["sku"],
        "custom_shopify_line_item_id": line["id"],
        "custom_shopify_unit_tax": get_unit_tax(line),
    }


def get_unit_tax(line: dict) -> float:
    """The tax of one unit. Shopify gives the tax of the line over its ordered quantity."""
    tax = sum(get_amount(tax_line["priceSet"]) for tax_line in line.get("taxLines") or [])
    ordered = line.get("quantity") or line["currentQuantity"]
    return flt(tax / ordered, 9)


def ensure_items(settings, lines: list[dict]) -> None:
    """Make the missing Items if the settings say so. Otherwise, report all of them."""
    skus = {line["sku"] for line in lines if line["sku"]}
    found = frappe.get_all("Item", filters={"name": ["in", list(skus)]}, pluck="name") if skus else []
    found = {item.lower() for item in found}
    missing = [line for line in lines if (line["sku"] or "").lower() not in found]

    if settings.auto_create_items:
        first_line_of_sku = {}
        for line in missing:
            if line["sku"]:
                first_line_of_sku.setdefault(line["sku"].lower(), line)
        for line in first_line_of_sku.values():
            create_item(settings, line)
        missing = [line for line in missing if not line["sku"]]

    if missing:
        names = ", ".join(f"{line['sku'] or 'no SKU'} ({line['name']})" for line in missing)
        raise OrderError(
            f"These Shopify items have no Item in ERPNext. The Item Code must be the Shopify SKU: {names}"
        )


def create_item(settings, line: dict) -> None:
    frappe.get_doc(
        doctype="Item",
        item_code=line["sku"],
        item_name=line["name"] or line["sku"],
        item_group=settings.default_item_group,
        stock_uom=settings.default_uom,
    ).insert(ignore_permissions=True)
