"""The access token that the Client ID and the Client Secret get from Shopify."""

import io
import json
import urllib.error
import urllib.parse
from unittest.mock import MagicMock, patch

import frappe
import shopify
from frappe.utils import add_to_date, now_datetime, time_diff_in_hours

from shopify_integration.shopify_selling import access_token, client, setup
from shopify_integration.shopify_selling.access_token import ShopifyTokenError
from shopify_integration.shopify_selling.client import ShopifyAPIError, execute_graphql, shopify_session
from shopify_integration.shopify_selling.stock import StockSync
from shopify_integration.tests.base import ShopifyTestCase
from shopify_integration.tests.test_setup import shop_response

DOMAIN = "_test-shop.myshopify.com"
DAY = 86399  # the expires_in of Shopify


def token_answer(token: str, expires_in: int = DAY) -> MagicMock:
    response = MagicMock()
    body = {"access_token": token, "scope": "read_orders", "expires_in": expires_in}
    response.__enter__.return_value.read.return_value = json.dumps(body).encode()
    return response


def http_error(code: int, body: str = "", url: str = f"https://{DOMAIN}/admin") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(body.encode()))


class TokenTestCase(ShopifyTestCase):
    def use_client_id(self, **changes) -> None:
        values = {"client_id": "test-id", "client_secret": "test-secret", "access_token": None, **changes}
        self.settings.update(values)
        self.settings.save()

    def shopify_answers(self, *answers):
        return patch.object(access_token.urllib.request, "urlopen", side_effect=answers)

    def get_session_token(self) -> str:
        """The token of a new session, as a new job reads the settings."""
        with shopify_session(self.read_settings()):
            return shopify.ShopifyResource.get_headers()["X-Shopify-Access-Token"]

    def read_settings(self):
        return frappe.get_doc(setup.SETTINGS, self.settings.name)

    def set_hours_left(self, hours: int) -> None:
        expires_on = add_to_date(now_datetime(), hours=hours)
        self.settings.db_set("access_token_expires_on", expires_on, update_modified=False)


class TestAccessToken(TokenTestCase):
    def test_store_without_a_client_id_uses_its_access_token(self):
        with self.shopify_answers() as urlopen:
            self.assertEqual(self.get_session_token(), "test-token")

        urlopen.assert_not_called()

    def test_permanent_token_stays_when_a_client_id_is_added(self):
        self.use_client_id(access_token=setup.MASK)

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

    def test_token_is_saved_encrypted_with_its_expiry(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1")):
            setup.generate_token(self.settings.name)

        settings = self.read_settings()
        self.assertEqual(settings.access_token, setup.MASK)
        self.assertEqual(settings.get_password("access_token"), "day-1")
        hours = time_diff_in_hours(settings.access_token_expires_on, now_datetime())
        self.assertAlmostEqual(hours, 24, delta=0.1)

    def test_saved_token_is_used_until_it_ends_soon(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1"), token_answer("day-2")):
            self.assertEqual(self.get_session_token(), "day-1")
            self.assertEqual(self.get_session_token(), "day-1")
            self.set_hours_left(0)
            self.assertEqual(self.get_session_token(), "day-2")

    def test_job_renews_only_a_token_that_ends_soon(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("day-1"), token_answer("day-2")) as urlopen:
            setup.generate_token(self.settings.name)
            access_token.renew_tokens_job()
            self.assertEqual(urlopen.call_count, 1)
            self.set_hours_left(2)
            access_token.renew_tokens_job()

        self.assertEqual(self.read_settings().get_password("access_token"), "day-2")

    def test_job_leaves_a_permanent_token(self):
        self.use_client_id(access_token="permanent")

        with self.shopify_answers() as urlopen:
            access_token.renew_tokens_job()

        urlopen.assert_not_called()

    def test_job_reports_a_refusal(self):
        self.use_client_id()
        with self.shopify_answers(token_answer("day-1")):
            setup.generate_token(self.settings.name)
        self.set_hours_left(2)

        with self.shopify_answers(http_error(400)):
            access_token.renew_tokens_job()

        title = f"Shopify {self.settings.name}: access token not renewed"
        self.assertTrue(frappe.db.exists("Error Log", {"method": title}))

    def test_new_client_secret_gets_a_new_token(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("old"), token_answer("new")):
            self.get_session_token()
            settings = self.read_settings()
            settings.client_secret = "other-secret"
            settings.save()
            self.assertEqual(self.get_session_token(), "new")

    def test_save_of_an_old_form_keeps_the_new_expiry(self):
        self.use_client_id()
        with self.shopify_answers(token_answer("day-1")):
            setup.generate_token(self.settings.name)
        saved = self.read_settings().access_token_expires_on

        form = self.read_settings()
        form.access_token_expires_on = None
        form.save()

        self.assertEqual(self.read_settings().access_token_expires_on, saved)

    def test_token_that_the_user_enters_has_no_expiry(self):
        self.use_client_id()
        with self.shopify_answers(token_answer("day-1")):
            setup.generate_token(self.settings.name)

        settings = self.read_settings()
        settings.access_token = "permanent"
        settings.save()

        self.assertIsNone(self.read_settings().access_token_expires_on)
        self.assertEqual(self.get_session_token(), "permanent")

    def refuse_token(self, settings) -> int:
        """Shopify answers a call with 401. Returns the number of calls."""
        with patch.object(client, "post_graphql", side_effect=http_error(401)) as post:
            with shopify_session(settings):
                self.assertRaises(ShopifyAPIError, execute_graphql, "query { shop { name } }")
        return post.call_count

    def test_token_that_shopify_refuses_is_replaced(self):
        self.use_client_id()

        with self.shopify_answers(token_answer("old"), token_answer("new")):
            self.get_session_token()
            self.assertEqual(self.refuse_token(self.read_settings()), 1)  # a retry would be refused again
            self.assertEqual(self.get_session_token(), "new")

    def test_refusal_of_a_typed_token_keeps_the_saved_one(self):
        self.use_client_id(access_token="permanent")

        self.refuse_token(setup.get_connection({"access_token": "typed"}, self.settings.name))

        self.assertIsNone(self.read_settings().access_token_expires_on)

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


class TestSetupCredentials(TokenTestCase):
    def get_token(self, values: dict, name: str | None = None) -> str:
        return setup.get_connection({"api_version": "2026-07", **values}, name).get_password("access_token")

    def test_new_store_connects_with_a_client_id(self):
        values = {"shop_name": "new-shop", "client_id": "test-id", "client_secret": "typed"}

        with self.shopify_answers(token_answer("day-1")) as urlopen:
            self.assertEqual(self.get_token(values), "day-1")

        self.assertIn("client_secret=typed", urlopen.call_args.args[0].data.decode())

    def test_client_id_without_a_secret_is_refused(self):
        values = {"shop_name": "new-shop", "client_id": "test-id"}

        self.assertRaises(frappe.ValidationError, self.get_token, values)

    def test_typed_secret_is_tested_without_a_save(self):
        self.use_client_id(access_token="permanent")

        with self.shopify_answers(token_answer("day-1")):
            self.assertEqual(self.get_token({"client_secret": "typed"}, self.settings.name), "day-1")

        self.assertEqual(self.read_settings().get_password("access_token"), "permanent")

    def test_masked_credentials_are_the_saved_ones(self):
        self.use_client_id(access_token="permanent")
        values = {"client_id": "test-id", "client_secret": setup.MASK, "access_token": setup.MASK}

        self.assertEqual(self.get_token(values, self.settings.name), "permanent")

    def test_connection_with_missing_scopes_tries_a_new_token(self):
        self.use_client_id()
        responses = [shop_response(), shop_response("read_orders")]

        with self.shopify_answers(token_answer("old"), token_answer("new")):
            setup.generate_token(self.settings.name)
            with patch.object(setup, "execute_graphql", side_effect=responses):
                result = setup.test_connection({}, self.settings.name)

        self.assertEqual(result["missing_scopes"], [])
        self.assertEqual(self.read_settings().get_password("access_token"), "new")

    def test_refusal_of_shopify_is_shown(self):
        self.use_client_id()

        with self.shopify_answers(http_error(400), http_error(400)):
            self.assertRaises(frappe.ValidationError, setup.test_connection, {}, self.settings.name)
            self.assertRaises(frappe.ValidationError, setup.generate_token, self.settings.name)

    def test_generate_needs_a_client_id(self):
        self.assertRaises(frappe.ValidationError, setup.generate_token, self.settings.name)

    def test_generate_needs_write_permission(self):
        with self.set_user("Guest"):
            self.assertRaises(frappe.PermissionError, setup.generate_token, self.settings.name)

    def test_store_values_mask_the_client_secret(self):
        self.use_client_id()

        values = setup.get_store(self.settings.name)

        self.assertEqual((values["client_id"], values["client_secret"]), ("test-id", setup.MASK))
