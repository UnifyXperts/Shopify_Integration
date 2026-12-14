import frappe


def can_open_app() -> bool:
    """Show the app on the apps screen only to users who can read its settings."""
    return bool(frappe.has_permission("Shopify Integration Settings", "read"))
