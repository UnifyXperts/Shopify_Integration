"""Split Tax By Delivered Items is removed. Delete its Shopify Unit Tax field of Sales Order Item."""

import frappe


def execute():
    # The custom folder only adds and updates fields, so a site that had the field keeps it until it is deleted.
    frappe.delete_doc_if_exists("Custom Field", "Sales Order Item-custom_shopify_unit_tax")
