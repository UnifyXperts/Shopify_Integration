# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from shopify_integration.shopify_selling.shipping_methods import normalize


class ShopifyShippingMethod(Document):
    def validate(self):
        self.delivery_method = (self.delivery_method or "").strip()
        self.ship_via = (self.ship_via or "").strip() or self.shipping_service
        if not self.ship_via:
            frappe.throw(
                _(
                    "Select a Shipping Service. For a method that is shipped without EasyPost, "
                    "such as Local Pickup, enter the Ship Via text."
                )
            )
        if self.enabled:
            self.validate_unique()

    def validate_unique(self) -> None:
        """One enabled row for a delivery method and a country, so that the order has one answer."""
        rows = frappe.get_all(
            self.doctype,
            {
                "enabled": 1,
                "ship_to_country": self.ship_to_country or ["is", "not set"],
                "name": ["!=", self.name],
            },
            ["name", "delivery_method"],
        )
        if not any(normalize(row.delivery_method) == normalize(self.delivery_method) for row in rows):
            return

        method = frappe.bold(self.delivery_method)
        if self.ship_to_country:
            frappe.throw(
                _("There is an enabled row for {0} and {1} already.").format(method, self.ship_to_country)
            )
        frappe.throw(_("There is an enabled row for {0} already.").format(method))
