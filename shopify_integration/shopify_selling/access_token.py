"""
The Admin API access token of a store.

The Access Token field holds the token that is used. Without an Access Token Expires On, it is a permanent
token that a user entered. A token that the Client ID and the Client Secret got lasts 24 hours. An hourly
job renews it, and a session renews it too if the job did not run.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

import frappe
import shopify
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime
from frappe.utils.password import set_encrypted_password

from .alerts import report_failure

SETTINGS = "Shopify Integration Settings"
MASK = "*" * 10  # what the settings show for a saved password
TIMEOUT = 30  # seconds that a token request waits for Shopify
SESSION_HOURS = 1  # a session starts with a token that lasts at least this long
JOB_HOURS = 3  # the hourly job renews earlier, so a session seldom has to


class ShopifyTokenError(Exception):
    """Shopify gave no access token. The message is for the user."""


def renew_tokens_job() -> None:
    """Every hour: renew the tokens that end soon."""
    filters = [
        ["enabled", "=", 1],
        ["client_id", "is", "set"],
        ["access_token_expires_on", "is", "set"],  # Frappe counts an empty time as an early one
        ["access_token_expires_on", "<", add_to_date(now_datetime(), hours=JOB_HOURS)],
    ]
    for name in frappe.get_all(SETTINGS, filters, pluck="name"):
        settings = frappe.get_doc(SETTINGS, name)
        try:
            generate_access_token(settings)
        except ShopifyTokenError as e:
            report_failure(settings, f"Shopify {name}: access token not renewed", str(e))
        frappe.db.commit()  # nosemgrep - each store is renewed on its own


def get_access_token(settings) -> str:
    """The saved token, or a new one if there is none or it ends soon."""
    if settings.client_id and (not settings.access_token or ends_soon(settings.access_token_expires_on)):
        return generate_access_token(settings)
    return settings.get_password("access_token")


def generate_access_token(settings) -> str:
    """Get a token with the Client ID and save it in the settings."""
    if not (settings.client_id and settings.client_secret):
        raise ShopifyTokenError(_("Enter the Client ID and the Client Secret, then save."))

    answer = request_token(settings.shop_name, settings.client_id, settings.get_password("client_secret"))
    token = answer["access_token"]
    values = {
        "access_token": MASK,
        "access_token_expires_on": add_to_date(now_datetime(), seconds=cint(answer.get("expires_in"))),
    }
    # Not a save of the document: that would validate the other settings, and a sync must not depend on them.
    set_encrypted_password(SETTINGS, settings.name, token, "access_token")
    frappe.db.set_value(SETTINGS, settings.name, values, update_modified=False)
    settings.update(values)
    return token


def expire_access_token(shop_name: str, token: str) -> None:
    """Shopify refused this token, for example after a new Client Secret. The next session gets a new one."""
    settings = frappe.db.get_value(
        SETTINGS, {"shop_name": shop_name, "client_id": ["is", "set"]}, ["name", "access_token"], as_dict=True
    )
    if not (settings and settings.access_token):
        return
    # The refused token can be one that a user only tests, or one that is replaced already.
    if frappe.get_doc(SETTINGS, settings.name).get_password("access_token", raise_exception=False) == token:
        frappe.db.set_value(
            SETTINGS, settings.name, "access_token_expires_on", now_datetime(), update_modified=False
        )


def ends_soon(expires_on) -> bool:
    return bool(expires_on) and get_datetime(expires_on) < add_to_date(now_datetime(), hours=SESSION_HOURS)


def request_token(shop_name: str, client_id: str, client_secret: str) -> dict:
    """The answer of Shopify: access_token, scope and expires_in (seconds)."""
    data = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    domain = shopify.Session(
        shop_name, "unstable"
    ).url  # always a myshopify.com address; the version is not used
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
