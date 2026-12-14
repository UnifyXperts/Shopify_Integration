"""Get the Shopify Payments payouts and their balance transactions, and turn them into document values."""

import os

import frappe
from frappe.utils import flt, get_datetime, getdate

from .alerts import OrderError
from .client import execute_graphql

ORDER_BATCH = 50  # orders in one OrderPayments call

# The Shopify Payments account needs the accounts scope. Its payouts and transactions need the payouts scope.
PAYOUT_SCOPES = ("read_shopify_payments_accounts", "read_shopify_payments_payouts")
STATUSES = {"PAID": "Deposited"}  # the name that the payout page of Shopify shows

# The payment method of the payment details that are not a card
PAYMENT_METHODS = {
    "PaypalWalletPaymentDetails": "PayPal",
    "ShopPayInstallmentsPaymentDetails": "Shop Pay Installments",
}

# The summary of a payout, as on the payout page of Shopify: (gross field, fee field, Shopify gross, Shopify fee)
SUMMARY = (
    ("charges_gross", "charges_fee", "chargesGross", "chargesFee"),
    ("refunds_gross", "refunds_fee", "refundsFeeGross", "refundsFee"),
    ("adjustments_gross", "adjustments_fee", "adjustmentsGross", "adjustmentsFee"),
    ("reserved_funds_gross", "reserved_funds_fee", "reservedFundsGross", "reservedFundsFee"),
    ("retried_payouts_gross", "retried_payouts_fee", "retriedPayoutsGross", "retriedPayoutsFee"),
    ("advances_gross", "advances_fee", "advanceGross", "advanceFees"),
)

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "payouts.graphql")) as f:
    PAYOUT_QUERIES = f.read()


def get_payout_pages(since: str):
    """The payouts issued on or after the date, oldest first, a page at a time."""
    query = f"issued_at:>={since}"
    for data in get_pages("Payouts", query, "payouts"):
        yield data["nodes"]


def get_transactions(payout_number: str) -> list[dict]:
    """The balance transactions of a payout, without the transfer to the bank."""
    query = f"payments_transfer_id:{payout_number}"
    nodes = []
    for data in get_pages("PayoutTransactions", query, "balanceTransactions"):
        nodes += data["nodes"]
    return nodes


def get_pages(operation: str, query: str, connection: str):
    after = None
    while True:
        response = execute_graphql(PAYOUT_QUERIES, {"query": query, "after": after}, operation)
        account = (response.get("data") or {}).get("shopifyPaymentsAccount")
        if not account:
            errors = " ".join(error.get("message", "") for error in response.get("errors") or [])
            raise OrderError(
                "Shopify gave no Shopify Payments account. The shop must use Shopify Payments, and the "
                f"access token needs the {' and '.join(PAYOUT_SCOPES)} scopes. "
                + (f"Shopify said: {errors}" if errors else "Shopify gave no error.")
            )
        data = account[connection]
        yield data
        if not data["pageInfo"]["hasNextPage"]:
            return
        after = data["pageInfo"]["endCursor"]


def get_payments(order_ids: list[str]) -> dict[str, dict]:
    """How each order transaction was paid, by the number of the order transaction."""
    payments = {}
    for start in range(0, len(order_ids), ORDER_BATCH):
        ids = order_ids[start : start + ORDER_BATCH]
        response = execute_graphql(PAYOUT_QUERIES, {"ids": ids}, "OrderPayments")
        for order in (response.get("data") or {}).get("nodes") or []:
            for transaction in (order or {}).get("transactions") or []:
                payments[get_number(transaction["id"])] = get_payment(transaction)
    return payments


def get_payment(transaction: dict) -> dict:
    """The payment method as Shopify shows it: the card brand, such as Visa, or a wallet, such as PayPal."""
    details = transaction.get("paymentDetails") or {}
    kind = details.get("__typename")
    card = " ".join(part for part in (details.get("company"), details.get("number")) if part)
    method = details.get("company") or PAYMENT_METHODS.get(kind) or get_type_name(kind)
    return {
        "payment_method": method or transaction.get("formattedGateway"),
        "gateway": transaction.get("formattedGateway"),
        "card": card or None,
        "wallet": humanize(details.get("wallet")),
    }


def get_type_name(kind: str | None) -> str | None:
    """LocalPaymentMethodsPaymentDetails gives Local Payment Methods."""
    if not kind or kind == "CardPaymentDetails":
        return None
    name = kind.removesuffix("PaymentDetails")
    return "".join(f" {c}" if c.isupper() else c for c in name).strip()


def get_bank_account(bank: dict | None) -> str | None:
    """The bank account as Shopify shows it, such as ARVEST BANK-FAYETTEVILLE (8338)."""
    if not bank:
        return None
    digits = bank.get("accountNumberLastDigits")
    return f"{bank.get('bankName') or ''} ({digits})".strip() if digits else bank.get("bankName")


def get_payout_values(node: dict) -> dict:
    values = {
        "payout_id": node["legacyResourceId"],
        "shopify_id": node["id"],
        "issued_at": getdate(node["issuedAt"]),
        "status": STATUSES.get(node["status"], humanize(node["status"])),
        "bank_account": get_bank_account(node.get("bankAccount")),
        "transaction_type": humanize(node["transactionType"]),
        "external_trace_id": node.get("externalTraceId"),
        "currency": node["net"]["currencyCode"],
        "net_amount": flt(node["net"]["amount"]),
    }
    summary = node["summary"]
    for gross_field, fee_field, gross_key, fee_key in SUMMARY:
        values[gross_field] = flt(summary[gross_key]["amount"])
        values[fee_field] = flt(summary[fee_key]["amount"])
    values["total_gross"] = sum(values[row[0]] for row in SUMMARY)
    values["total_fee"] = sum(values[row[1]] for row in SUMMARY)
    return values


def get_transaction_rows(nodes: list[dict]) -> list[dict]:
    """The rows of the Transactions table, with the payment of each order and its Sales Order."""
    order_ids = list({node["associatedOrder"]["id"] for node in nodes if node.get("associatedOrder")})
    payments = get_payments(order_ids) if order_ids else {}
    sales_orders = get_sales_orders(order_ids)

    rows = []
    for node in sorted(nodes, key=lambda node: node["transactionDate"]):
        order = node.get("associatedOrder") or {}
        payment = payments.get(str(node.get("sourceOrderTransactionId") or ""), {})
        rows.append(
            {
                "transaction_id": get_number(node["id"]),
                "transaction_date": get_datetime(node["transactionDate"]).replace(tzinfo=None),
                "type": humanize(node["type"]),
                "source_type": humanize(node.get("sourceType")),
                "order_name": order.get("name"),
                "shopify_order_id": order.get("id"),
                "sales_order": sales_orders.get(order.get("id")),
                "amount": flt(node["amount"]["amount"]),
                "fee": flt(node["fee"]["amount"]),
                "net": flt(node["net"]["amount"]),
                "adjustment_reason": node.get("adjustmentReason"),
                "test": int(bool(node.get("test"))),
                **payment,
            }
        )
    return rows


def get_sales_orders(order_ids: list[str]) -> dict[str, str]:
    """The Sales Order of each Shopify order. A cancelled Sales Order is left out."""
    if not order_ids:
        return {}
    rows = frappe.get_all(
        "Sales Order",
        {"custom_shopify_order_id_number": ["in", order_ids], "docstatus": ["<", 2]},
        ["name", "custom_shopify_order_id_number"],
    )
    return {row.custom_shopify_order_id_number: row.name for row in rows}


def get_number(gid: str) -> str:
    """The number at the end of a Shopify ID, such as 123 of gid://shopify/OrderTransaction/123."""
    return str(gid).rsplit("/", 1)[-1]


def humanize(value: str | None) -> str | None:
    """IN_TRANSIT gives In Transit."""
    return value.replace("_", " ").title() if value else None
