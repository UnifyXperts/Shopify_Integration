# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from shopify_integration.shopify_selling.client import check_api_version


class ShopifyIntegrationSettings(Document):
    def validate(self):
        self.api_version = (self.api_version or "").strip() or None
        check_api_version(self.api_version)
        if (self.client_id or self.order_edit_webhook) and not self.client_secret:
            frappe.throw(_("Enter the Client Secret. The Client ID and the order edit webhook need it."))
        self.set_token_expiry()

        if self.default_tax_charge_type == "On Net Total" and not self.auto_create_accounts:
            frappe.throw(
                _(
                    "Tax Charge Type On Net Total needs Create Accounts for Tax and Shipping Names. "
                    "ERPNext gives wrong tax amounts when two tax rows share one account."
                )
            )

        if self.invoice_old_orders and not self.sync_payments:
            frappe.throw(
                _(
                    "Invoice and Close Old Orders needs Make Payment Entries, because the payment sweep does it."
                )
            )

        if self.invoice_paid_orders and not self.sync_payments:
            frappe.throw(
                _(
                    "Invoice Paid Orders needs Make Payment Entries, because the invoice takes them as advances."
                )
            )

        if self.sync_stock:
            self.validate_stock_sync()

        # Imported here: the payout modules import the Shopify client.
        from shopify_integration.shopify_selling.payout_journal import validate_settings

        validate_settings(self)

        # Imported here: the webhook module imports the order sync, which reads this doctype.
        from shopify_integration.shopify_selling.webhooks import get_endpoint

        self.order_edit_webhook_endpoint = get_endpoint() if self.order_edit_webhook else None

    def on_update(self):
        # The Shopify documents made before the change follow it too, as new orders do.
        if any(self.has_value_changed(field) for field in ("enabled", "tax_handling", "company")):
            companies = {self.company, (self.get_doc_before_save() or self).company}
            for company in companies - {None}:
                frappe.enqueue(
                    "shopify_integration.shopify_selling.taxjar.sync_company",
                    queue="long",
                    company=company,
                    enqueue_after_commit=True,
                )

    def set_token_expiry(self) -> None:
        """Keep the saved time, because a form that was open during a renewal has an old one."""
        saved = self.get_doc_before_save()
        expires_on = saved.access_token_expires_on if saved else None
        if not self.access_token or not self.is_dummy_password(self.access_token):
            expires_on = None  # no token, or a permanent one that the user entered
        elif expires_on and (
            self.client_id != saved.client_id or not self.is_dummy_password(self.client_secret or "*")
        ):
            expires_on = now_datetime()  # the token of the old credentials
        self.access_token_expires_on = expires_on

    def validate_stock_sync(self) -> None:
        # Imported here: the stock module imports the Shopify client.
        from shopify_integration.shopify_selling.stock import find_mixed_location, find_shared_warehouse

        rows = [row for row in self.warehouse_locations if row.sync_stock]
        if not any(row.warehouse and row.location_id for row in rows):
            frappe.throw(
                _(
                    "Sync Stock Levels needs a warehouse with Sync Stock and its Shopify location in the Locations table."
                )
            )
        if any(cint(row.stock_buffer) < 0 for row in rows):
            frappe.throw(_("Stock Buffer cannot be less than 0."))
        if cint(self.stock_sync_minutes) < 5:
            frappe.throw(_("Stock Sync Minutes must be 5 or more."))

        shared = find_shared_warehouse(self)
        if shared:
            frappe.throw(
                _(
                    "Warehouse {0} is counted by two rows of the Locations table. Its stock would go to Shopify twice."
                ).format(shared)
            )

        mixed = find_mixed_location(self)
        if mixed:
            frappe.throw(
                _(
                    "The rows of Shopify location {0} mix Projected Qty with another Stock Quantity. "
                    "Projected Qty sets the available quantity in Shopify and the others set the on hand quantity, "
                    "so rows that share a location must all use Projected Qty, or none of them."
                ).format(mixed)
            )
