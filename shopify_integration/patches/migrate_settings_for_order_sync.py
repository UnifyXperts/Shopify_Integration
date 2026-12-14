import frappe

SETTINGS = "Shopify Integration Settings"
EXCLUDE_TABLE = "Shopify Status To Exclude"


def execute():
    """Carry the old On Hold exclusion over to Skip Orders On Hold. On Hold was the only status to pick."""
    # The child tables first: the settings link to them.
    for doctype in ("shopify_location_mapping", "shopify_gateway_account", "shopify_integration_settings"):
        frappe.reload_doc("shopify_integration", "doctype", doctype)

    if not frappe.db.table_exists(EXCLUDE_TABLE):
        return

    for name in frappe.get_all(EXCLUDE_TABLE, {"shopify_fulfillment_status": "ON_HOLD"}, pluck="parent"):
        frappe.db.set_value(SETTINGS, name, "skip_orders_on_hold", 1)
