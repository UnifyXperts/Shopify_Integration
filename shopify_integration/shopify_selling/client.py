"""
Shopify Admin GraphQL calls.

Run every call inside `with shopify_session(settings):`. The session is cleared when the block ends.
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

import frappe
import shopify
from frappe import _

from .access_token import expire_access_token, get_access_token

TIMEOUT = 60  # seconds that a call waits for Shopify
# Shopify releases a stable Admin API version each quarter, named by its year and month.
STABLE_API_VERSION = re.compile(r"\d{4}-(01|04|07|10)")


class ShopifyAPIError(Exception):
    """Shopify did not answer, or answered with errors and no data."""


def check_api_version(version: str | None) -> None:
    if version and not STABLE_API_VERSION.fullmatch(version):
        frappe.throw(
            _("API Version {0} is not a Shopify stable version. Enter one such as 2026-10.").format(version)
        )


@contextmanager
def shopify_session(settings):
    session = shopify.Session(settings.shop_name, settings.api_version, get_access_token(settings))
    shopify.ShopifyResource.activate_session(session)
    try:
        yield
    finally:
        shopify.ShopifyResource.clear_session()


def execute_graphql(
    query: str,
    variables: dict | None = None,
    operation_name: str | None = None,
    max_retries: int = 3,
) -> dict:
    """Run one operation. Retry network errors and throttling with a growing wait."""
    wait = 2
    for attempt in range(1, max_retries + 1):
        is_last_attempt = attempt == max_retries
        try:
            response = json.loads(post_graphql(query, variables or {}, operation_name))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                expire_active_token()
            if e.code == 401 or is_last_attempt:
                raise ShopifyAPIError(f"Shopify API call failed after {attempt} attempts: {e}") from e
        except Exception as e:  # the library raises many kinds of network errors
            if is_last_attempt:
                raise ShopifyAPIError(f"Shopify API call failed after {attempt} attempts: {e}") from e
        else:
            errors = response.get("errors") or []
            if not (errors and is_throttled(errors)) or is_last_attempt:
                if errors and not response.get("data"):
                    raise ShopifyAPIError(f"Shopify GraphQL error: {errors}")
                return response
            frappe.logger().warning(f"Shopify throttled, retrying (attempt {attempt})")

        time.sleep(wait)
        wait *= 2

    raise ShopifyAPIError("max_retries must be at least 1")


def post_graphql(query: str, variables: dict, operation_name: str | None) -> str:
    """Send one operation as shopify.GraphQL.execute does, but with a time limit.

    The library sets no time limit. A call that Shopify never answers would hold the worker until the job timeout.
    """
    client = shopify.GraphQL()
    headers = client.merge_headers(
        {"Accept": "application/json", "Content-Type": "application/json"}, client.headers
    )
    data = {"query": query, "variables": variables, "operationName": operation_name}
    request = urllib.request.Request(client.endpoint, json.dumps(data).encode("utf-8"), headers)
    with urllib.request.urlopen(
        request, timeout=TIMEOUT
    ) as response:  # nosemgrep - the address is the shop of the settings
        return response.read().decode("utf-8")


def expire_active_token() -> None:
    domain = urllib.parse.urlsplit(shopify.ShopifyResource.site).hostname
    token = shopify.ShopifyResource.get_headers()["X-Shopify-Access-Token"]
    expire_access_token(domain.removesuffix(".myshopify.com"), token)


def is_throttled(errors: list) -> bool:
    text = json.dumps(errors).lower()
    return "throttle" in text or "rate limit" in text
