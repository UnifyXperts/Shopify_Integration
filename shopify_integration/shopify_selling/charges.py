"""
The tax, shipping and duty rows of a Sales Order, and the discount, from a Shopify order.

Normally the Shopify prices are without tax. Each tax line and the shipping are rows with the amounts that
Shopify charged. With Support Prices With Tax, the prices include tax. Then the rows take the tax out of
the prices, and the tax rows work out the tax again from its rate.
"""

import frappe

from .lines import get_amount


def get_charge_rows(
    data: dict, settings, marketplace_order_id: str, vat_rate: float | None = None
) -> list[dict]:
    """The rows of the Sales Order taxes. A vat_rate means that the Shopify prices include tax."""
    if vat_rate is None:
        rows = get_rows_without_tax_in_prices(data, settings)
    else:
        rows = get_rows_with_tax_in_prices(data, settings, vat_rate)

    for row in rows:
        row.update(marketplace=settings.marketplace, marketplace_order_id=marketplace_order_id)
    return rows


def get_vat_rate(data: dict) -> float:
    """The tax rate of an order whose prices include tax. Lines titled VAT win over the other lines."""
    lines = data["currentTaxLines"]
    vat_lines = [line for line in lines if "vat" in (line["title"] or "").lower()]
    return max((float(line["rate"] or 0) for line in vat_lines or lines), default=0.0)


def get_discount(data: dict, vat_rate: float) -> tuple[str | None, float]:
    """How to apply the order discount: on what, and by how much."""
    discount = get_amount(data["cartDiscountAmountSet"])
    if not discount:
        return None, 0.0
    if vat_rate:
        return "Net Total", round(discount / (1 + vat_rate), 5)
    return "Grand Total", round(discount, 5)


def get_rows_without_tax_in_prices(data: dict, settings) -> list[dict]:
    rows = [get_tax_row(settings, line) for line in data["currentTaxLines"]]
    shipping = get_shipping_row(data, settings, 0.0)
    return rows + ([shipping] if shipping else [])


def get_rows_with_tax_in_prices(data: dict, settings, vat_rate: float) -> list[dict]:
    rows = [
        row
        for row in (get_shipping_row(data, settings, vat_rate), get_duties_row(data, settings, vat_rate))
        if row
    ]
    # A tax row works on the rows above it, so shipping and duties are taxed too.
    base_row_id = len(rows)
    for line in data["currentTaxLines"]:
        title = line["title"] or "Tax"
        rate = round(float(line["rate"] or 0) * 100, 5)
        rows.append(
            {
                "charge_type": "On Previous Row Total" if base_row_id else "On Net Total",
                "row_id": base_row_id or None,
                "account_head": get_account(settings, title, settings.default_tax_account),
                "description": f"{title} ({rate:g}%)" if rate else title,
                "rate": rate,
            }
        )
    return rows


def get_tax_row(settings, line: dict) -> dict:
    title = line["title"] or "Tax"
    row = get_actual_row(
        get_account(settings, title, settings.default_tax_account), title, get_amount(line["priceSet"])
    )
    if settings.default_tax_charge_type == "On Net Total":
        row.update(charge_type="On Net Total", rate=round(float(line["rate"] or 0) * 100, 5), tax_amount=0)
    return row


def get_shipping_row(data: dict, settings, vat_rate: float) -> dict | None:
    shipping = data["shippingLine"]
    if not shipping:
        return None

    title = shipping["title"] or "Shipping"
    price = get_amount(shipping["discountedPriceSet"] or shipping["originalPriceSet"])
    account = get_account(settings, title, settings.shipping_account)
    return get_actual_row(account, title, round(price / (1 + vat_rate), 5))


def get_duties_row(data: dict, settings, vat_rate: float) -> dict | None:
    duties = get_amount(data.get("currentTotalDutiesSet"))
    if duties <= 0:
        return None

    account = get_account(settings, "Duties", settings.default_tax_account)
    return get_actual_row(account, "Duties", round(duties / (1 + vat_rate), 5))


def get_actual_row(account: str, description: str, amount: float) -> dict:
    return {
        "charge_type": "Actual",
        "account_head": account,
        "description": description,
        "tax_amount": amount,
    }


def get_account(settings, name: str, fallback: str) -> str:
    """The account of a tax or shipping name. With Create Accounts, each name has its own account."""
    if not settings.auto_create_accounts:
        return fallback

    account_name = f"Shopify {name}"
    existing = frappe.db.get_value("Account", {"account_name": account_name, "company": settings.company})
    if existing:
        return existing
    if len(account_name) > 140:  # too long for an account name
        return fallback

    return (
        frappe.get_doc(
            doctype="Account",
            account_name=account_name,
            company=settings.company,
            parent_account=settings.shopify_expense_parent_account,
        )
        .insert(ignore_permissions=True)
        .name
    )
