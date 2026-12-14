"""Order nodes as the GraphQL query in orders.graphql returns them."""

from copy import deepcopy


def money(amount) -> dict:
    block = {"amount": str(amount), "currencyCode": "USD"}
    return {"shopMoney": block, "presentmentMoney": block}


def line(number: int, sku: str | None, qty: int, unit_price, serials: str | None = None) -> dict:
    attributes = [{"key": "SN", "value": serials}] if serials else []
    return {
        "node": {
            "id": f"gid://shopify/LineItem/{number}",
            "name": f"Product {number}",
            "sku": sku,
            "currentQuantity": qty,
            "customAttributes": attributes,
            "discountedUnitPriceSet": money(unit_price),
        }
    }


def discounted_line(
    number: int, sku: str, qty: int, price, discount, ordered: int | None = None, line_discount=0
) -> dict:
    """A line with the fields of Split Discounts Across Items.

    `discount` is all the discount that Shopify allocates to the line, over its ordered quantity.
    `line_discount` is the part of it that is a line discount: the price after it is discountedUnitPriceSet.
    """
    ordered = ordered or qty
    edge = line(number, sku, qty, f"{float(price) - float(line_discount) / ordered:.2f}")
    edge["node"].update(
        quantity=ordered,
        originalUnitPriceSet=money(price),
        discountAllocations=[{"allocatedAmountSet": money(discount)}] if float(discount) else [],
    )
    return edge


ADDRESS = {
    "name": "Ada Buyer",
    "firstName": "Ada",
    "lastName": "Buyer",
    "company": None,
    "address1": "1 Market Street",
    "address2": "Suite 4",
    "city": "Springdale",
    "province": "Arkansas",
    "country": "United States",
    "zip": "72762",
    "phone": "+14795550100",
}


def order(number: int, lines: list[dict], **changes) -> dict:
    """An online order with a customer and an address. Pass keyword arguments to change its keys."""
    data = {
        "id": f"gid://shopify/Order/{number}",
        "name": f"#{number}",
        "sourceName": "web",
        "displayFulfillmentStatus": "UNFULFILLED",
        "createdAt": "2026-10-10T12:00:00Z",
        "fullyPaid": True,
        "poNumber": None,
        "discountCodes": [],
        "taxesIncluded": False,
        "presentmentCurrencyCode": "USD",
        "cartDiscountAmountSet": money(0),
        "currentTaxLines": [],
        "shippingLine": None,
        "customer": {
            "displayName": "Ada Buyer",
            "email": f"ada{number}@example.com",
            "phone": "+14795550100",
        },
        "lineItems": {"edges": lines},
        "billingAddressMatchesShippingAddress": True,
        "shippingAddress": deepcopy(ADDRESS),
        "billingAddress": deepcopy(ADDRESS),
    }
    data.update(changes)
    return data


def taxed_order(number: int, skus: tuple[str, str]) -> dict:
    """55.00 of items, 5.00 off, 3.75 of tax and 12.50 of shipping: 66.25 in all."""
    return order(
        number,
        [line(1, skus[0], 2, "20.00"), line(2, skus[1], 1, "15.00")],
        poNumber="PO-77",
        discountCodes=["SAVE10", "FREESHIP"],
        cartDiscountAmountSet=money(5),
        currentTaxLines=[
            {"title": "State Tax", "rate": 0.065, "priceSet": money("3.25")},
            {"title": "City Tax", "rate": 0.01, "priceSet": money("0.50")},
        ],
        shippingLine={
            "title": "FedEx Ground",
            "originalPriceSet": money("12.50"),
            "discountedPriceSet": money("12.50"),
        },
    )


def pos_order(number: int, lines: list[dict]) -> dict:
    """A walk-in sale: no customer and no address."""
    return order(number, lines, sourceName="pos", customer=None, shippingAddress=None, billingAddress=None)


def payment(payment_id: str, amount, kind: str = "SALE", status: str = "SUCCESS") -> dict:
    return {
        "kind": kind,
        "status": status,
        "gateway": "shopify_payments",
        "createdAt": "2026-10-10T12:05:00Z",
        "paymentId": payment_id,
        "amountSet": money(amount),
    }


def order_with_tax_in_prices(number: int, sku: str, **changes) -> dict:
    """12.10 for one item and 6.05 for shipping, both with 21% VAT: 18.15 in all."""
    values = {
        "taxesIncluded": True,
        "currentTaxLines": [{"title": "VAT", "rate": 0.21, "priceSet": money("3.15")}],
        "shippingLine": {
            "title": "Post",
            "originalPriceSet": money("6.05"),
            "discountedPriceSet": money("6.05"),
        },
    }
    return order(number, [line(1, sku, 1, "12.10")], **{**values, **changes})
