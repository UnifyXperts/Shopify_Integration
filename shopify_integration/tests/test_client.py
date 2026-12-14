"""The Shopify GraphQL client: the time limit of a call."""

from unittest.mock import MagicMock, patch

from shopify_integration.shopify_selling import client
from shopify_integration.shopify_selling.client import ShopifyAPIError, execute_graphql, shopify_session
from shopify_integration.tests.base import ShopifyTestCase


class TestClient(ShopifyTestCase):
    def test_call_has_a_time_limit(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"data": {"shop": {"name": "Test"}}}'

        with patch.object(client.urllib.request, "urlopen", return_value=response) as urlopen:
            with shopify_session(self.settings):
                result = execute_graphql("query { shop { name } }")

        self.assertEqual(result["data"]["shop"]["name"], "Test")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], client.TIMEOUT)

    def test_call_that_shopify_does_not_answer_is_an_error(self):
        with patch.object(client.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with shopify_session(self.settings):
                self.assertRaises(ShopifyAPIError, execute_graphql, "query { shop { name } }", max_retries=1)
