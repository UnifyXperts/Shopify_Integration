import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from shopify_integration.shopify_selling.error_notifications import add_error_hash_index

MODULE = "Shopify Integration"
FULFILLMENT_STATUSES = ("Sent", "Failed", "Skipped")


REQUIRED_APPS = {
    "marketplace": "The Sales Order fields need it.",
    "easypost_integration": "The Shopify Shipping Method list links to its Parcel Service Type.",
}


def before_install():
    """Stop the install of a site that lacks an app that this app needs."""
    installed = frappe.get_installed_apps()
    for app, reason in REQUIRED_APPS.items():
        if app not in installed:
            frappe.throw(
                _("Install the {0} app first: bench --site {1} install-app {0}. {2}").format(
                    app, frappe.local.site, _(reason)
                ),
                title=_("Shopify Integration needs the {0} app").format(app),
            )


def after_install():
    after_migrate()


def after_migrate():
    create_custom_fields(get_custom_fields())
    add_error_hash_index()  # the custom fields of the other doctypes are in the custom folder
    frappe.enqueue(
        "shopify_integration.shopify_selling.taxjar.sync_all_companies",
        queue="long",
        enqueue_after_commit=True,
    )


def get_custom_fields() -> dict:
    """The custom fields made in code. Each has the module of this app, so that an export keeps them here."""
    return {
        doctype: [{**field, "module": MODULE} for field in fields]
        for doctype, fields in _get_fields().items()
    }


def _get_fields() -> dict:
    return {
        "Shipment": [
            {
                "fieldname": "shopify_fulfillment_status",
                "label": "Shopify Fulfillment",
                "fieldtype": "Select",
                "options": "\n" + "\n".join(FULFILLMENT_STATUSES),
                "insert_after": "tracking_status_info",
                "read_only": 1,
                "no_copy": 1,
                "in_standard_filter": 1,
                "depends_on": "shopify_fulfillment_status",
            },
            {
                "fieldname": "shopify_fulfillments",
                "label": "Shopify Fulfillments",
                "fieldtype": "Small Text",
                "insert_after": "shopify_fulfillment_status",
                "read_only": 1,
                "no_copy": 1,
                "depends_on": "shopify_fulfillments",
                "description": "One line for each Shopify order: the order and its fulfillment ID.",
            },
        ]
    }
