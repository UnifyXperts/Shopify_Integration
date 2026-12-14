"""
The Customer, Contact and Address of a Shopify order.

A Customer is found by the email of a Contact, then by name. A new one is made when there is no match.
"""

import frappe

from .alerts import OrderError

# Orders without a customer, like many walk-in sales on Shopify POS, are sold to this Customer.
GUEST_CUSTOMER = "Shopify Guest"
# Address field (EasyPost Integration): key of the Shopify address.
RECIPIENT_FIELDS = {"first_name": "firstName", "last_name": "lastName", "company_name": "company"}


def get_customer(settings, shopify_customer: dict | None) -> str:
    """The Customer of the order. Its primary Contact is set if it has none."""
    shopify_customer = shopify_customer or {}
    email = shopify_customer.get("email")
    name = shopify_customer.get("displayName") or email or GUEST_CUSTOMER

    customer = find_customer_by_email(email) or frappe.db.get_value("Customer", {"customer_name": name})
    if not customer:
        customer = (
            frappe.get_doc(
                doctype="Customer", customer_name=name, customer_type=settings.default_customer_type
            )
            .insert(ignore_permissions=True)
            .name
        )

    if email and not frappe.db.get_value("Customer", customer, "customer_primary_contact"):
        contact = get_contact(shopify_customer, customer)
        frappe.db.set_value("Customer", customer, "customer_primary_contact", contact)

    return customer


def get_contact(shopify_customer: dict, customer: str) -> str:
    """The Contact with the email of the Shopify customer, linked to the Customer."""
    email = shopify_customer["email"]
    contact = frappe.db.get_value("Contact Email", {"email_id": email}, "parent")
    if contact:
        doc = frappe.get_doc("Contact", contact)
        if not has_link(doc, customer):
            doc.append("links", link_row(customer))
            doc.save(ignore_permissions=True)
        return contact

    doc = frappe.new_doc("Contact")
    doc.first_name = shopify_customer.get("displayName") or email
    doc.append("email_ids", {"email_id": email, "is_primary": 1})
    if shopify_customer.get("phone"):
        doc.append("phone_nos", {"phone": shopify_customer["phone"], "is_primary_phone": 1})
    doc.append("links", link_row(customer))
    doc.insert(ignore_permissions=True)
    return doc.name


def get_address(
    settings, shopify_address: dict | None, customer: str, address_type: str = "Billing"
) -> str | None:
    """The Address of the Customer for a Shopify address, or None when the order has no address.

    `address_type` is "Shipping" for the Ship To of the order. An Address that ERPNext does not have is made,
    unless Create Missing Addresses is cleared. An Address that is used to ship to becomes a Shipping Address.
    """
    if not shopify_address or not shopify_address.get("address1"):
        return None

    fields = get_address_fields(shopify_address)
    address = frappe.db.get_value("Address", get_match_filters(fields))
    if address:
        update_address(address, customer, address_type)
        return address

    if not settings.auto_create_address:
        lines = "\n".join(f"{key}: {value}" for key, value in fields.items())
        raise OrderError(
            f"ERPNext has no Address for customer {customer} with these values. "
            f"Make it, or select Create Missing Addresses in the settings.\n{lines}"
        )

    doc = frappe.get_doc(
        doctype="Address",
        address_title=shopify_address.get("name") or customer,
        address_type=address_type,
        is_shipping_address=address_type == "Shipping",
        links=[link_row(customer)],
        **fields,
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def get_address_fields(shopify_address: dict) -> dict:
    """The fields of the Address. The person and the company are set only on a site with EasyPost Integration,
    which adds these fields to Address for the Shipping Label."""
    fields = {
        "address_line1": shopify_address.get("address1"),
        "address_line2": shopify_address.get("address2"),
        "city": shopify_address.get("city"),
        "state": shopify_address.get("province"),
        "country": shopify_address.get("country"),
        "pincode": shopify_address.get("zip"),
    }
    meta = frappe.get_meta("Address")
    for fieldname, key in RECIPIENT_FIELDS.items():
        if meta.has_field(fieldname):
            fields[fieldname] = (shopify_address.get(key) or "").strip() or None
    return fields


def get_match_filters(fields: dict) -> dict:
    """Filters for an Address with the same street and the same person and company.

    Another person at the same street gets an Address of their own, so that the label shows the right name.
    """
    return {
        key: value if value or key not in RECIPIENT_FIELDS else ("is", "not set")
        for key, value in fields.items()
    }


def update_address(address: str, customer: str, address_type: str) -> None:
    """Link the Address to the Customer, and make it a Shipping Address when it is used to ship to."""
    doc = frappe.get_doc("Address", address)
    changed = False
    if not has_link(doc, customer):
        doc.append("links", link_row(customer))
        changed = True
    if address_type == "Shipping" and (doc.address_type != "Shipping" or not doc.is_shipping_address):
        doc.address_type, doc.is_shipping_address = "Shipping", 1
        changed = True
    if changed:
        doc.save(ignore_permissions=True)


def find_customer_by_email(email: str | None) -> str | None:
    if not email:
        return None

    contact = frappe.db.get_value("Contact Email", {"email_id": email}, "parent")
    if not contact:
        return None

    return frappe.db.get_value("Dynamic Link", {"parent": contact, "link_doctype": "Customer"}, "link_name")


def has_link(doc, customer: str) -> bool:
    return any(link.link_doctype == "Customer" and link.link_name == customer for link in doc.links)


def link_row(customer: str) -> dict:
    return {"link_doctype": "Customer", "link_name": customer}
