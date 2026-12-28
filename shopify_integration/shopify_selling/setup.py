"""
The server side of the Shopify Setup page. The page edits the same Shopify Integration Settings as the form.

Each settings document is one Shopify store. The page sends only the fields in SETUP_FIELDS,
and the document validates them on save as it does for the form.
"""

import json
import os

import frappe
from frappe import _

from .access_token import ShopifyTokenError
from .client import check_api_version, execute_graphql, shopify_session

SETTINGS = "Shopify Integration Settings"
MASK = "*" * 10  # what the page shows for a saved access token

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup.graphql")) as f:
    SETUP_QUERIES = f.read()

# The fields that the page can set. The child table rows are set as a whole.
SETUP_FIELDS = (
    "enabled",
    "shop_name",
    "api_version",
    "client_id",
    "client_secret",
    "access_token",
    "company",
    "marketplace",
    "price_list",
    "backlog_warehouse",
    "default_tax_account",
    "shipping_account",
    "order_syncing_start_date",
    "error_alert_email",
    "auto_create_items",
    "default_item_group",
    "default_uom",
    "auto_create_address",
    "auto_create_accounts",
    "shopify_expense_parent_account",
    "map_extra_details",
    "support_prices_with_tax",
    "split_discounts_by_item",
    "skip_orders_on_hold",
    "skip_3pl_orders",
    "tax_handling",
    "sync_payments",
    "default_payment_account",
    "default_cost_center",
    "pos_document",
    "invoice_delivery_notes",
    "invoice_old_orders",
    "old_orders_until",
    "sync_stock",
    "stock_sync_minutes",
    "stock_zero_empty",
    "move_fulfillment_orders",
    "send_shipment_tracking",
    "notify_customer",
    "order_edit_webhook",
    "sync_payouts",
    "payouts_from",
    "make_payout_journal_entries",
    "submit_payout_journal_entries",
    "payout_cost_center",
    "payout_bank_account",
    "payout_clearing_account",
    "payout_fee_account",
    "payout_refund_account",
    "payout_adjustment_account",
    "payout_tax_account",
    "payout_other_account",
)
PASSWORD_FIELDS = ("access_token", "client_secret")

# The child tables that the page sets, and the fields of their rows
TABLE_FIELDS = {
    "warehouse_locations": ("warehouse", "location_id", "location_name", "sync_stock", "stock_buffer"),
}

# The access token scopes that each feature needs. The order sync always needs read_orders.
FEATURE_SCOPES = {
    None: ("read_orders",),
    "sync_stock": ("read_inventory", "write_inventory", "read_locations"),
    "move_fulfillment_orders": ("write_merchant_managed_fulfillment_orders", "read_locations"),
    "sync_payouts": ("read_shopify_payments_accounts", "read_shopify_payments_payouts"),
    "send_shipment_tracking": (
        "read_merchant_managed_fulfillment_orders",
        "write_merchant_managed_fulfillment_orders",
    ),
}


@frappe.whitelist()
def get_stores() -> list[dict]:
    """The stores that the user can read, for the list on the page."""
    return frappe.get_list(
        SETTINGS,
        fields=[
            "name",
            "enabled",
            "company",
            "marketplace",
            "sync_payments",
            "sync_stock",
            "move_fulfillment_orders",
            "send_shipment_tracking",
            "order_edit_webhook",
            "sync_payouts",
        ],
        order_by="name",
    )


@frappe.whitelist()
def get_store(name: str) -> dict:
    """The values of a store for the page. A saved password shows as a mask, never as its value."""
    doc = frappe.get_doc(SETTINGS, check_name(name))
    doc.check_permission("read")
    values = {field: doc.get(field) for field in SETUP_FIELDS}
    for field in PASSWORD_FIELDS:
        values[field] = MASK if doc.get(field) else None
    for table, fields in TABLE_FIELDS.items():
        values[table] = [{field: row.get(field) for field in fields} for row in doc.get(table)]
    return values


@frappe.whitelist(methods=["POST"])
def save_store(values: str | dict, name: str | None = None) -> str:
    """Make or update a store from the page. Returns the name of the settings document."""
    values = parse_values(values)
    if name:
        doc = frappe.get_doc(SETTINGS, check_name(name))
        values.pop("shop_name", None)  # the shop name is the document name
    else:
        doc = frappe.new_doc(SETTINGS)

    doc.update(get_changes(values))
    for table in TABLE_FIELDS:
        if table in values:
            doc.set(table, get_rows(table, values[table]))
    doc.save()  # checks the write or create permission, and validates as the form does
    return doc.name


@frappe.whitelist(methods=["POST"])
def test_connection(values: str | dict, name: str | None = None) -> dict:
    """Ask Shopify for the shop and the scopes of the access token. Lists the scopes that the features miss."""
    connection = get_connection(parse_values(values), name)
    try:
        # A new token, because a token keeps the scopes that the app had when Shopify gave it.
        with shopify_session(connection, renew_token=True):
            data = execute_graphql(SETUP_QUERIES, operation_name="SetupShop")["data"]
    except ShopifyTokenError as e:
        frappe.throw(str(e), title=_("No Access Token From Shopify"))

    granted = {scope["handle"] for scope in data["currentAppInstallation"]["accessScopes"]}
    return {
        "shop": data["shop"]["name"],
        "currency": data["shop"]["currencyCode"],
        "missing_scopes": get_missing_scopes(parse_values(values), granted),
    }


@frappe.whitelist(methods=["POST"])
def get_locations(values: str | dict, name: str | None = None) -> list[dict]:
    """The active locations of the shop: [{location_id, name}]. The ID is the number at the end of the location address."""
    connection = get_connection(parse_values(values), name)
    try:
        with shopify_session(connection):
            data = execute_graphql(SETUP_QUERIES, operation_name="SetupLocations")["data"]
    except ShopifyTokenError as e:
        frappe.throw(str(e), title=_("No Access Token From Shopify"))
    return [
        {"location_id": node["id"].rsplit("/", 1)[-1], "name": node["name"]}
        for node in data["locations"]["nodes"]
    ]


def get_connection(values: dict, name: str | None) -> frappe._dict:
    """The shop, the API version and the credentials for a Shopify session. A masked password is the saved one."""
    passwords = {field: values.get(field) for field in PASSWORD_FIELDS}
    client_id = values.get("client_id")
    if name:
        doc = frappe.get_doc(SETTINGS, check_name(name))
        doc.check_permission("write")
        for field, value in passwords.items():
            if not value or value == MASK:
                passwords[field] = doc.get_password(field, raise_exception=False)
        shop_name = doc.shop_name
        client_id = values.get("client_id", doc.client_id)
    else:
        frappe.has_permission(SETTINGS, "create", throw=True)
        shop_name = values.get("shop_name")

    api_version = values.get("api_version")
    secret = passwords["client_secret" if client_id else "access_token"]
    if not (shop_name and api_version and secret and secret != MASK):
        frappe.throw(
            _(
                "Enter the Shop Name, the API Version, and the Client ID with its Client Secret or an Access Token."
            )
        )
    check_api_version(api_version)
    return frappe._dict(
        shop_name=shop_name, api_version=api_version, client_id=client_id, get_password=passwords.get
    )


def get_missing_scopes(values: dict, granted: set[str]) -> list[str]:
    missing = []
    for feature, scopes in FEATURE_SCOPES.items():
        if feature is None or values.get(feature):
            missing += [scope for scope in scopes if scope not in granted and scope not in missing]
    return missing


def get_changes(values: dict) -> dict:
    """The setup fields from the values. A masked password is left as it is."""
    changes = {field: values[field] for field in SETUP_FIELDS if field in values}
    for field in PASSWORD_FIELDS:
        if changes.get(field) == MASK:
            del changes[field]
    return changes


def get_rows(table: str, rows) -> list[dict]:
    """The rows of a child table from the page, with only the fields that the page sets."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        frappe.throw(_("The rows of {0} must be a list.").format(table))
    return [{field: row.get(field) for field in TABLE_FIELDS[table]} for row in rows]


def parse_values(values: str | dict) -> dict:
    if isinstance(values, str):
        values = json.loads(values)
    if not isinstance(values, dict):
        frappe.throw(_("The setup values must be an object."))
    return values


def check_name(name) -> str:
    """A filter in place of a name would read another document. Only a plain string is a name."""
    if not isinstance(name, str) or not name:
        frappe.throw(_("Choose a store."))
    return name
