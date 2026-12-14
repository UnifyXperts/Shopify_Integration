"""The payout sync: Shopify Payments payouts and their transactions become Shopify Payout documents."""

from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import payouts
from shopify_integration.tests.base import ShopifyTestCase

PAYOUT_ID = "9900001"
ORDER_GID = "gid://shopify/Order/5550001"


def money(amount: str) -> dict:
    return {"amount": amount}


def payout_node(status: str = "PAID", payout_id: str = PAYOUT_ID) -> dict:
    zero = money("0.00")
    return {
        "id": f"gid://shopify/ShopifyPaymentsPayout/{payout_id}",
        "legacyResourceId": payout_id,
        "issuedAt": "2026-11-20T00:00:00Z",
        "status": status,
        "transactionType": "DEPOSIT",
        "externalTraceId": "TRACE-1",
        "bankAccount": {"bankName": "ARVEST BANK-FAYETTEVILLE", "accountNumberLastDigits": "8338"},
        "net": {"amount": "93.80", "currencyCode": "USD"},
        "summary": {
            "chargesGross": money("110.00"),
            "chargesFee": money("3.49"),
            "refundsFeeGross": money("-12.00"),
            "refundsFee": money("0.00"),
            "adjustmentsGross": money("-0.71"),
            "adjustmentsFee": zero,
            "reservedFundsGross": zero,
            "reservedFundsFee": zero,
            "retriedPayoutsGross": zero,
            "retriedPayoutsFee": zero,
            "advanceGross": zero,
            "advanceFees": zero,
        },
    }


def transaction(number: int, kind: str, amount: str, fee: str, order: bool = True) -> dict:
    return {
        "id": f"gid://shopify/ShopifyPaymentsBalanceTransaction/{number}",
        "type": kind,
        "test": False,
        "transactionDate": f"2026-11-1{number}T10:00:00Z",
        "sourceType": kind,
        "sourceOrderTransactionId": 7770000 + number,
        "adjustmentReason": None if order else "Chargeback fee",
        "amount": money(amount),
        "fee": money(fee),
        "net": money(f"{float(amount) - float(fee):.2f}"),
        "associatedOrder": {"id": ORDER_GID, "name": "#1001"} if order else None,
    }


def connection(key: str, nodes: list[dict]) -> dict:
    page = {"nodes": nodes, "pageInfo": {"hasNextPage": False, "endCursor": None}}
    return {"data": {"shopifyPaymentsAccount": {key: page}}}


def order_payments() -> dict:
    card = {"company": "Visa", "number": "•••• 4242", "paymentMethodName": "visa", "wallet": "SHOPIFY_PAY"}
    return {
        "data": {
            "nodes": [
                {
                    "transactions": [
                        {
                            "id": "gid://shopify/OrderTransaction/7770001",
                            "formattedGateway": "Shopify Payments",
                            "paymentDetails": {"__typename": "CardPaymentDetails", **card},
                        },
                        {
                            "id": "gid://shopify/OrderTransaction/7770002",
                            "formattedGateway": "Shopify Payments",
                            "paymentDetails": {"__typename": "PaypalWalletPaymentDetails"},
                        },
                    ]
                }
            ]
        }
    }


def fake_shopify(payouts_list: list[dict], transactions: list[dict]):
    def answer(query, variables, operation):
        if operation == "Payouts":
            return connection("payouts", payouts_list)
        if operation == "PayoutTransactions":
            return connection("balanceTransactions", transactions)
        return order_payments()

    return answer


class PayoutSyncTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        self.settings.sync_payouts = 1
        self.settings.payouts_from = "2026-11-01"
        self.settings.save()
        self.transactions = [
            transaction(1, "CHARGE", "110.00", "3.49"),
            transaction(2, "REFUND", "-12.00", "0.00"),
            transaction(3, "ADJUSTMENT", "-0.71", "0.00", order=False),
        ]

    def sync(self, payouts_list: list[dict], transactions: list[dict] | None = None):
        answer = fake_shopify(payouts_list, self.transactions if transactions is None else transactions)
        with patch(
            "shopify_integration.shopify_selling.payout_data.execute_graphql", side_effect=answer
        ) as call:
            payouts.sync_payouts(self.settings.name)
        return call

    def test_saves_payout_with_summary_and_transactions(self):
        call = self.sync([payout_node()])

        doc = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        self.assertEqual(doc.status, "Deposited")
        self.assertEqual(doc.transaction_type, "Deposit")
        self.assertEqual(doc.net_amount, 93.80)
        self.assertEqual(doc.charges_fee, 3.49)
        self.assertAlmostEqual(doc.total_gross, 97.29)
        self.assertEqual(doc.shop, self.settings.name)
        self.assertTrue(doc.shopify_url.endswith(f"/payments/payouts/{PAYOUT_ID}"))

        self.assertEqual([row.type for row in doc.transactions], ["Charge", "Refund", "Adjustment"])
        charge, _refund, adjustment = doc.transactions
        self.assertEqual(charge.order_name, "#1001")
        self.assertEqual(charge.payment_method, "Visa")
        self.assertEqual(charge.card, "Visa •••• 4242")
        self.assertEqual(charge.wallet, "Shopify Pay")
        self.assertEqual(charge.fee, 3.49)
        self.assertEqual(_refund.payment_method, "PayPal")
        self.assertEqual(doc.bank_account, "ARVEST BANK-FAYETTEVILLE (8338)")
        self.assertEqual(str(doc.transactions_from), "2026-11-11")
        self.assertEqual(str(doc.transactions_to), "2026-11-13")
        self.assertEqual(adjustment.adjustment_reason, "Chargeback fee")
        self.assertIsNone(adjustment.order_name)

        query = call.call_args_list[0].args[1]["query"]
        self.assertEqual(query, "issued_at:>=2026-11-01")
        self.assertIn(
            "Saved 1",
            frappe.db.get_value("Shopify Integration Settings", self.settings.name, "payout_sync_result"),
        )

    def test_final_payout_is_not_read_again(self):
        self.sync([payout_node()])
        call = self.sync([payout_node()], transactions=[])

        operations = [c.args[2] for c in call.call_args_list]
        self.assertEqual(operations, ["Payouts"])
        self.assertEqual(len(frappe.get_doc("Shopify Payout", PAYOUT_ID).transactions), 3)

    def test_scheduled_payout_is_updated_when_paid(self):
        self.sync([payout_node("SCHEDULED")], transactions=self.transactions[:1])
        self.assertEqual(frappe.db.get_value("Shopify Payout", PAYOUT_ID, "status"), "Scheduled")

        self.sync([payout_node("PAID")])
        doc = frappe.get_doc("Shopify Payout", PAYOUT_ID)
        self.assertEqual(doc.status, "Deposited")
        self.assertEqual(len(doc.transactions), 3)

    def test_missing_payments_account_is_reported(self):
        with patch(
            "shopify_integration.shopify_selling.payout_data.execute_graphql",
            return_value={"data": {"shopifyPaymentsAccount": None}},
        ):
            payouts.sync_payouts(self.settings.name)

        result = frappe.db.get_value("Shopify Integration Settings", self.settings.name, "payout_sync_result")
        self.assertIn("stopped on an error", result)
        self.assertTrue(frappe.db.exists("Error Log", {"method": ["like", "%payouts not synced%"]}))

    def test_button_needs_sync_payouts(self):
        self.settings.db_set("sync_payouts", 0)
        self.assertRaises(frappe.ValidationError, payouts.sync_payouts_now, self.settings.name)
