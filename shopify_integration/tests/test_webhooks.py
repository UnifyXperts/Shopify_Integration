import base64
import hashlib
import hmac
import json
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from shopify_integration.shopify_selling import webhooks
from shopify_integration.shopify_selling.order import import_order
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, get_account, make_stock_item

SKU = "_Test Shopify Webhook Item"
SECRET = "shh-secret"


def sign(raw: bytes, secret: str = SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()


class TestWebhookEndpoint(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        self.settings.db_set({"order_edit_webhook": 1, "client_secret": SECRET})
        self.raw = json.dumps({"admin_graphql_api_id": "gid://shopify/Order/1"}).encode()

    def call(self, signature: str | None, domain: str = "_test-shop.myshopify.com"):
        headers = {
            "X-Shopify-Hmac-SHA256": signature,
            "X-Shopify-Shop-Domain": domain,
            "X-Shopify-Webhook-Id": "hook-1",
        }
        request = SimpleNamespace(get_data=lambda: self.raw)
        with (
            patch.object(frappe, "request", request, create=True),
            patch.object(frappe, "get_request_header", side_effect=headers.get),
            patch.object(frappe, "enqueue") as enqueue,
        ):
            webhooks.order_updated()
        return enqueue

    def test_signed_call_is_queued(self):
        enqueue = self.call(sign(self.raw))

        enqueue.assert_called_once()
        kwargs = enqueue.call_args.kwargs
        self.assertEqual(kwargs["settings_name"], self.settings.name)
        self.assertEqual(kwargs["order_id"], "gid://shopify/Order/1")
        self.assertEqual(kwargs["webhook_id"], "hook-1")
        self.assertTrue(kwargs["deduplicate"])

    def test_call_with_a_wrong_signature_is_refused(self):
        with self.assertRaises(frappe.AuthenticationError):
            self.call(sign(self.raw, "another secret"))

    def test_call_without_a_signature_is_refused(self):
        with self.assertRaises(frappe.AuthenticationError):
            self.call(None)

    def test_call_from_an_unknown_shop_is_refused(self):
        with self.assertRaises(frappe.AuthenticationError):
            self.call(sign(self.raw), domain="other.myshopify.com")

    def test_call_is_refused_when_the_option_is_cleared(self):
        self.settings.db_set("order_edit_webhook", 0)

        with self.assertRaises(frappe.AuthenticationError):
            self.call(sign(self.raw))

    def test_refused_call_logs_nothing(self):
        before = frappe.db.count("Error Log")

        with self.assertRaises(frappe.AuthenticationError):
            self.call(None)

        self.assertEqual(frappe.db.count("Error Log"), before)

    def test_endpoint_is_saved_with_the_settings(self):
        self.settings.save()

        self.assertTrue(self.settings.order_edit_webhook_endpoint.endswith(webhooks.ENDPOINT))

    def test_register_webhook_sends_the_endpoint(self):
        answer = {
            "data": {
                "webhookSubscriptionCreate": {"webhookSubscription": {"id": "gid://w/1"}, "userErrors": []}
            }
        }
        with (
            patch.object(webhooks, "shopify_session", return_value=nullcontext()),
            patch.object(webhooks, "execute_graphql", return_value=answer) as graphql,
        ):
            result = webhooks.register_webhook(self.settings.name)

        self.assertEqual(result, "gid://w/1")
        self.assertEqual(graphql.call_args.args[1], {"callbackUrl": webhooks.get_endpoint()})

    def test_register_webhook_shows_what_shopify_refuses(self):
        errors = [{"field": None, "message": "Address for this topic has already been taken"}]
        answer = {"data": {"webhookSubscriptionCreate": {"webhookSubscription": None, "userErrors": errors}}}
        with (
            patch.object(webhooks, "shopify_session", return_value=nullcontext()),
            patch.object(webhooks, "execute_graphql", return_value=answer),
            self.assertRaisesRegex(frappe.ValidationError, "already been taken"),
        ):
            webhooks.register_webhook(self.settings.name)


class TestAmendSalesOrder(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.settings.db_set({"order_edit_webhook": 1, "client_secret": SECRET})
        self.original = payloads.taxed_order(8701, (SKU, SKU))
        import_order(self.settings, self.original)

    def amend(self, data: dict, webhook_id: str = "hook-1") -> None:
        with patch.object(webhooks, "fetch_order", return_value=data):
            webhooks.amend_sales_order(self.settings.name, data["id"], webhook_id)

    def edited(self, qty: int = 3) -> dict:
        data = deepcopy(self.original)
        data["lineItems"]["edges"][0]["node"]["currentQuantity"] = qty
        return data

    def get_orders(self) -> list[dict]:
        return frappe.get_all(
            "Sales Order",
            {"marketplace_order_id": "#8701"},
            ["name", "docstatus", "amended_from", "custom_shopify_webhook_id"],
            order_by="creation",
        )

    def test_edited_order_is_cancelled_and_made_again(self):
        self.amend(self.edited(3))

        old, new = self.get_orders()
        self.assertEqual((old.docstatus, new.docstatus), (2, 1))
        self.assertEqual((new.amended_from, new.custom_shopify_webhook_id), (old.name, "hook-1"))
        self.assertEqual(frappe.get_doc("Sales Order", new.name).items[0].qty, 3)

    def test_order_with_the_same_lines_is_left_alone(self):
        self.amend(deepcopy(self.original))

        self.assertEqual([order.docstatus for order in self.get_orders()], [1])

    def test_webhook_that_was_processed_is_not_processed_again(self):
        self.amend(self.edited(3), "hook-1")
        self.amend(self.edited(4), "hook-1")

        self.assertEqual([order.docstatus for order in self.get_orders()], [2, 1])

    def test_a_new_edit_amends_the_amended_order(self):
        self.amend(self.edited(3), "hook-1")
        self.amend(self.edited(4), "hook-2")

        self.assertEqual([order.docstatus for order in self.get_orders()], [2, 2, 1])

    def test_changed_discount_amends_the_order(self):
        data = deepcopy(self.original)
        data["cartDiscountAmountSet"] = payloads.money(8)

        self.amend(data)

        self.assertEqual(frappe.get_doc("Sales Order", self.get_orders()[-1].name).discount_amount, 8)

    def test_order_that_a_3pl_fulfills_is_left_alone_when_selected(self):
        self.settings.db_set("skip_3pl_orders", 1)
        frappe.db.set_value("Sales Order", self.get_orders()[0].name, "custom_extensiv_order_number", "EXT-1")

        self.amend(self.edited(3))

        self.assertEqual([order.docstatus for order in self.get_orders()], [1])

    def test_order_that_a_3pl_fulfills_is_amended_when_cleared(self):
        frappe.db.set_value("Sales Order", self.get_orders()[0].name, "custom_extensiv_order_number", "EXT-1")

        self.amend(self.edited(3))

        self.assertEqual([order.docstatus for order in self.get_orders()], [2, 1])

    def test_order_without_a_sales_order_is_left_for_the_sync(self):
        other = payloads.taxed_order(8702, (SKU, SKU))

        self.amend(other)

        self.assertFalse(frappe.db.exists("Sales Order", {"marketplace_order_id": "#8702"}))

    def test_failed_amend_keeps_the_old_order_and_is_reported(self):
        data = self.edited(3)
        data["lineItems"]["edges"][0]["node"]["sku"] = "NO-SUCH-SKU"

        self.amend(data)

        self.assertEqual([order.docstatus for order in self.get_orders()], [1])
        self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopify #8701: order not amended"}))

    def test_failed_fetch_is_reported(self):
        with patch.object(webhooks, "fetch_order", side_effect=ValueError("no")):
            webhooks.amend_sales_order(self.settings.name, "gid://shopify/Order/8701", "hook-9")

        self.assertTrue(
            frappe.db.exists("Error Log", {"method": "Shopify gid://shopify/Order/8701: order not fetched"})
        )


class TestAmendPaidOrder(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.settings.db_set(
            {
                "order_edit_webhook": 1,
                "client_secret": SECRET,
                "sync_payments": 1,
                "default_payment_account": get_account("Cash"),
            }
        )
        self.original = payloads.taxed_order(8711, (SKU, SKU))
        self.original["transactions"] = [payloads.payment("pay-8711", "66.25")]
        import_order(self.settings, self.original)

    def amend(self, data: dict) -> None:
        with patch.object(webhooks, "fetch_order", return_value=data):
            webhooks.amend_sales_order(self.settings.name, data["id"], "hook-1")

    def test_edited_paid_order_keeps_its_payment_as_an_advance(self):
        data = deepcopy(self.original)
        data["lineItems"]["edges"][0]["node"]["currentQuantity"] = 3

        self.amend(data)

        orders = frappe.get_all(
            "Sales Order", {"marketplace_order_id": "#8711"}, ["name", "docstatus"], order_by="creation"
        )
        self.assertEqual([order.docstatus for order in orders], [2, 1])
        references = frappe.get_all(
            "Payment Entry Reference",
            {"reference_doctype": "Sales Order", "reference_name": orders[-1].name, "docstatus": 1},
            "allocated_amount",
        )
        self.assertEqual([row.allocated_amount for row in references], [66.25])
