"""
The Admin API access token of a store.

A Shopify app of the Dev Dashboard has no permanent token. Its Client ID and Client Secret get one that
lasts 24 hours. The token is kept in the cache and renewed before it ends. A store without a Client ID
uses the permanent Access Token of its settings.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

import frappe
from frappe import _
from frappe.utils import cint
from frappe.utils.data import sha256_hash

TIMEOUT = 30  # seconds that a token request waits for Shopify
RENEW_BEFORE = 60 * 60  # seconds before the end of a token, so a long job does not lose it


class ShopifyTokenError(Exception):
    """Shopify gave no access token. The message is for the user."""


def get_access_token(settings, domain: str, renew: bool = False) -> str:
    """The token for the shop at this domain. With renew, ask Shopify even if the cache has one."""
    if not settings.client_id:
        return settings.get_password("access_token")

    secret = settings.get_password("client_secret")
    # A change of the Client ID or the Client Secret must not go on with the token of the old ones.
    credentials = sha256_hash(f"{settings.client_id}:{secret}")
    cached = None if renew else frappe.cache.get_value(get_cache_key(domain), expires=True)
    if cached and cached["credentials"] == credentials:
        return cached["token"]

    answer = request_token(domain, settings.client_id, secret)
    lifetime = cint(answer.get("expires_in")) - RENEW_BEFORE
    if lifetime > 0:
        frappe.cache.set_value(
            get_cache_key(domain),
            {"credentials": credentials, "token": answer["access_token"]},
            expires_in_sec=lifetime,
        )
    return answer["access_token"]


def forget_access_token(domain: str) -> None:
    """Shopify refused the token, for example after a new Client Secret. The next session gets a new one."""
    frappe.cache.delete_value(get_cache_key(domain))


def request_token(domain: str, client_id: str, client_secret: str) -> dict:
    """The answer of Shopify: access_token, scope and expires_in (seconds)."""
    data = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    request = urllib.request.Request(
        f"https://{domain}/admin/oauth/access_token",
        urllib.parse.urlencode(data).encode(),
        {"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(  # nosemgrep - the address is the shop of the settings
            request, timeout=TIMEOUT
        ) as response:
            answer = json.loads(response.read())
    except urllib.error.HTTPError as e:
        raise ShopifyTokenError(get_refusal(e.code, e.read().decode(errors="replace"))) from None
    except (OSError, ValueError) as e:  # no connection, a timeout, or an answer that is not JSON
        raise ShopifyTokenError(_("Shopify did not give an access token: {0}").format(str(e))) from e

    if not answer.get("access_token"):
        raise ShopifyTokenError(_("Shopify did not give an access token."))
    return answer


def get_refusal(status: int, body: str) -> str:
    """What to do about the refusal. Shopify names the reason somewhere in the body, which can be HTML."""
    reasons = {
        "shop_not_permitted": _(
            "The Shopify app and the store are not in the same Shopify organization. "
            "Create the app in the organization that owns the store."
        ),
        "app_not_installed": _("The Shopify app is not installed in the store. Install it, then try again."),
        "application_cannot_be_found": _("Shopify does not know this Client ID. Check it."),
        "invalid_client": _("The Client ID or the Client Secret is wrong. Check both."),
    }
    for reason, message in reasons.items():
        if reason in body:
            return message
    return _("Shopify refused the Client ID and the Client Secret (HTTP {0}). Check both.").format(status)


def get_cache_key(domain: str) -> str:
    return f"shopify_access_token:{domain}"
