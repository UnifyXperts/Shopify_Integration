import frappe

from shopify_integration.install import after_migrate


def execute():
    """Mark the Shipments booked before this feature as Skipped.

    Their orders were fulfilled by hand, or are still waiting. The job must not fulfill them now,
    because Shopify would email the customers about old parcels.
    """
    after_migrate()  # patches run before after_migrate, and this one needs the custom fields
    shipment = frappe.qb.DocType("Shipment")
    (
        frappe.qb.update(shipment)
        .set(shipment.shopify_fulfillment_status, "Skipped")
        .where(shipment.docstatus == 1)
        .where(shipment.awb_number.isnotnull() & (shipment.awb_number != ""))
        .where(shipment.shopify_fulfillment_status.isnull() | (shipment.shopify_fulfillment_status == ""))
    ).run()
