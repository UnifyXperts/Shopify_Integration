"""The test case and the master data that the order import tests need. They use this site's company."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shopify_integration.tests.fixtures import COMPANY, MARKETPLACE


class ShopifyTestCase(IntegrationTestCase):
    """Rolls back what a test wrote. It also deletes the Error Log rows, which a rollback leaves."""

    def setUp(self):
        frappe.db.savepoint("shopify_test")
        self.addCleanup(frappe.db.rollback, save_point="shopify_test")
        self.addCleanup(delete_error_logs, set(frappe.get_all("Error Log", pluck="name")))

        commit = patch.object(frappe.db, "commit")  # the importer commits after each order
        commit.start()
        self.addCleanup(commit.stop)
        mail = patch("frappe.sendmail")
        self.sendmail = mail.start()
        self.addCleanup(mail.stop)

        self.settings = make_settings()


def delete_error_logs(keep: set[str]) -> None:
    for name in set(frappe.get_all("Error Log", pluck="name")) - keep:
        frappe.delete_doc("Error Log", name, force=True, ignore_permissions=True)


def make_settings(**changes):
    """An enabled Shopify Integration Settings with the accounts and the warehouse of the test company."""
    values = {
        "doctype": "Shopify Integration Settings",
        "shop_name": "_test-shop",
        "enabled": 1,
        "api_version": "2026-07",
        "access_token": "test-token",
        "company": COMPANY,
        "marketplace": MARKETPLACE,
        "price_list": frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}),
        "backlog_warehouse": get_warehouse("Backlog"),
        "default_tax_account": get_account("Tax"),
        "shipping_account": get_account("Chargeable"),
        "delivery_days": 3,
        "error_alert_email": "alerts@example.com",
        "require_shipping_method_mapping": 0,
    }
    return frappe.get_doc({**values, **changes}).insert()


def get_warehouse(prefix: str) -> str | None:
    return frappe.db.get_value(
        "Warehouse",
        {"company": COMPANY, "is_group": 0, "disabled": 0, "name": ["like", f"{prefix}%"]},
    )


def get_account(account_type: str) -> str | None:
    return frappe.db.get_value(
        "Account", {"company": COMPANY, "is_group": 0, "disabled": 0, "account_type": account_type}
    )


def make_stock_item(item_code: str, has_serial_no: bool = False) -> str:
    """A stock item. A Shopify order line names it by its SKU, which is the Item Code."""
    if not frappe.db.exists("Item", item_code):
        frappe.get_doc(
            doctype="Item",
            item_code=item_code,
            item_name=item_code,
            item_group="Consumable",
            stock_uom="Nos",
            is_stock_item=1,
            has_serial_no=has_serial_no,
        ).insert()
    return item_code


def receive_serial(item_code: str, serial_no: str, warehouse: str) -> None:
    """Put one unit with this Serial No in stock."""
    entry = frappe.get_doc(
        doctype="Stock Entry",
        stock_entry_type="Material Receipt",
        company=COMPANY,
        items=[
            {
                "item_code": item_code,
                "qty": 1,
                "t_warehouse": warehouse,
                "basic_rate": 10,
                "use_serial_batch_fields": 1,
                "serial_no": serial_no,
            }
        ],
    )
    entry.insert()
    entry.submit()
