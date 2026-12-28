"""The access token that the Client ID and the Client Secret get from Shopify."""

import io
import json
import urllib.error
import urllib.parse
from unittest.mock import MagicMock, patch

import frappe
import shopify

from shopify_integration.shopify_selling import access_token, client, setup
from shopify_integration.shopify_selling.access_token import ShopifyTokenError
from shopify_integration.shopify_selling.client import ShopifyAPIError, execute_graphql, shopify_session
from shopify_integration.shopify_selling.stock import StockSync
from shopify_integration.tests.base import ShopifyTestCase

DOMAIN = "_test-shop.myshopify.com"
DAY = 86399  # the expires_in of Shopify


def token_answer(token: str, expires_in: int = DAY) -> MagicMock:
    response = MagicMock()
    body = {"access_token": token, "scope": "read_orders", "expires_in": expires_in}
    response.__enter__.return_value.read.return_value = json.dumps(body).encode()
    return response


def http_error(code: int, body: str = "", url: str = f"https://{DOMAIN}/admin") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(body.encode()))


class TestAccessToken(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(access_token.forget_access_token, DOMAIN)
        access_token.forget_access_token(DOMAIN)

    def use_client_id(self) -> None:
        self.settings.update({"client_id": "test-id", "client_secret": "test-secret", "access_token": None})
        self.settings.save()

    def shopify_answers(self, *answers):
        return patch.object(access_token.urllib.request, "urlopen", side_effect=answers)

    def get_session_token(self, **options) -> str:
        with shopify_session(self.settings, **options):
            return shopify.ShopifyResource.get_headers()["X-Shopify-Access-Token"]

    def test_store_without_a_client_id_uses_its_access_token(self):
        with self.shopify_answers() as urlopen:
            self.assertEqual(self.get_session_token(), "test-token")

        urlopen.assert_not_called()

    def test_client_id_gets_a_token_from_the_shop(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1")) as urlopen:
            self.assertEqual(self.get_session_token(), "day-1")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, f"https://{DOMAIN}/admin/oauth/access_token")
        self.assertEqual(
            dict(urllib.parse.parse_qsl(request.data.decode())),
            {"grant_type": "client_credentials", "client_id": "test-id", "client_secret": "test-secret"},
        )

    def test_token_is_used_again_until_it_is_renewed(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1"), token_answer("day-2")):
            self.assertEqual(self.get_session_token(), "day-1")
            self.assertEqual(self.get_session_token(), "day-1")
            self.assertEqual(self.get_session_token(renew_token=True), "day-2")

    def test_token_leaves_the_cache_before_it_expires(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1")):
            self.get_session_token()

        cache = frappe.cache
        left = cache.ttl(cache.make_key(access_token.get_cache_key(DOMAIN)))
        self.assertGreater(left, 0)
        self.assertLessEqual(left, DAY - access_token.RENEW_BEFORE)

    def test_token_that_ends_soon_is_not_kept(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("short-1", 600), token_answer("short-2", 600)):
            self.assertEqual(self.get_session_token(), "short-1")
            self.assertEqual(self.get_session_token(), "short-2")

    def test_new_client_secret_gets_a_new_token(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("old"), token_answer("new")):
            self.get_session_token()
            self.settings.client_secret = "other-secret"
            self.settings.save()
            self.assertEqual(self.get_session_token(), "new")

    def test_token_that_shopify_refuses_is_forgotten(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("old"), token_answer("new")):
            with shopify_session(self.settings):
                with patch.object(client, "post_graphql", side_effect=http_error(401)) as post:
                    self.assertRaises(ShopifyAPIError, execute_graphql, "query { shop { name } }")
            self.assertEqual(self.get_session_token(), "new")

        self.assertEqual(post.call_count, 1)  # the same token would be refused again

    def test_refusal_says_what_to_do(self):
        self.use_client_id()

        with self.shopify_answers(http_error(400, "<p>Oauth error app_not_installed</p>")):
            with self.assertRaises(ShopifyTokenError) as error:
                self.get_session_token()

        self.assertIn("not installed", str(error.exception))
        self.assertNotIn("test-secret", str(error.exception))

    def test_no_connection_is_a_token_error(self):
        self.use_client_id()

        with self.shopify_answers(TimeoutError("timed out")):
            self.assertRaises(ShopifyTokenError, self.get_session_token)

    def test_stock_sync_reports_a_missing_token(self):
        self.use_client_id()

        with self.shopify_answers(http_error(400)):
            sync = StockSync(self.settings)
            sync.run()

        self.assertEqual(sync.failed, 1)

    def test_client_id_needs_a_client_secret(self):
        self.settings.client_id = "test-id"

        self.assertRaises(frappe.ValidationError, self.settings.save)


class TestSetupCredentials(ShopifyTestCase):
    def get_token_source(self, values: dict, name: str | None = None) -> str:
        connection = setup.get_connection({"api_version": "2026-07", **values}, name)
        return connection.get_password("client_secret" if connection.client_id else "access_token")

    def test_new_store_connects_with_a_client_id(self):
        values = {"shop_name": "new-shop", "client_id": "test-id", "client_secret": "typed"}

        self.assertEqual(self.get_token_source(values), "typed")

    def test_client_id_without_a_secret_is_refused(self):
        values = {"shop_name": "new-shop", "client_id": "test-id", "access_token": "typed"}

        self.assertRaises(frappe.ValidationError, self.get_token_source, values)

    def test_masked_secret_is_the_saved_one(self):
        self.settings.update({"client_id": "test-id", "client_secret": "saved"})
        self.settings.save()

        self.assertEqual(self.get_token_source({"client_secret": setup.MASK}, self.settings.name), "saved")

    def test_refusal_of_shopify_is_shown(self):
        values = {
            "shop_name": "new-shop",
            "api_version": "2026-07",
            "client_id": "test-id",
            "client_secret": "typed",
        }
        with patch.object(access_token.urllib.request, "urlopen", side_effect=http_error(400)):
            self.assertRaises(frappe.ValidationError, setup.test_connection, values)

    def test_store_values_mask_the_client_secret(self):
        self.settings.update({"client_id": "test-id", "client_secret": "saved"})
        self.settings.save()

        values = setup.get_store(self.settings.name)

        self.assertEqual((values["client_id"], values["client_secret"]), ("test-id", setup.MASK))
