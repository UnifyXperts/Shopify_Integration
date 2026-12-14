import frappe


def execute():
    """Make each Address that a Shopify order ships to a Shipping Address.

    The sync made them with no Address Type, so ERPNext set Billing. The person and the company of the
    Ship To were not kept, so they stay empty on these Addresses.
    """
    order = frappe.qb.DocType("Sales Order")
    address = frappe.qb.DocType("Address")
    ship_to = (
        frappe.qb.from_(order)
        .select(order.shipping_address_name)
        .distinct()
        .where(
            order.custom_shopify_order_id_number.isnotnull() & (order.custom_shopify_order_id_number != "")
        )
        .where(order.shipping_address_name.isnotnull())
    )
    (
        frappe.qb.update(address)
        .set(address.address_type, "Shipping")
        .set(address.is_shipping_address, 1)
        .where(address.name.isin(ship_to))
    ).run()
