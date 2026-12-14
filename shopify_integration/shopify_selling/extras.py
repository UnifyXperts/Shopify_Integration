"""
Extra details of a Sales Order, when Map Extra Order Details is selected in the settings:
the Incoterm from the order tags, the company of a business customer, the discount reason,
and the payment term, due date and weight of the payment schedule.
"""

import frappe
from frappe.utils import get_datetime

POUNDS_IN_GRAM = 453.59237
PACKAGE_POUNDS = 1.0


def set_extra_details(order, data: dict) -> None:
    """Set the fields that need no saved Sales Order."""
    order.incoterm = get_incoterm(data.get("tags"))
    order.custom_customer_company = get_customer_company(data["customer"])
    order.custom_discount_reason = get_discount_reason(data.get("discountApplications"))


def set_payment_schedule(order, data: dict) -> None:
    """Set the payment term, due date and weight on the first row of the schedule. Needs a saved Sales Order."""
    if not order.payment_schedule:
        return

    row = order.payment_schedule[0]
    terms = data.get("paymentTerms") or {}
    name = terms.get("paymentTermsName")
    if name and frappe.db.exists("Payment Term", name):
        row.payment_term = name

    schedules = (terms.get("paymentSchedules") or {}).get("nodes") or []
    if schedules and schedules[0].get("dueAt"):
        row.due_date = get_datetime(schedules[0]["dueAt"]).date()

    if data.get("totalWeight"):
        items = round(float(data["totalWeight"]) / POUNDS_IN_GRAM, 2)
        row.description = (
            f"({items + PACKAGE_POUNDS:.2f} lb: Items {items:.2f} lb, Package {PACKAGE_POUNDS:.1f} lb)"
        )


def get_incoterm(tags: list[str] | None) -> str | None:
    """The first order tag that is the code of an Incoterm."""
    for tag in tags or []:
        incoterm = frappe.db.get_value("Incoterm", {"code": (tag or "").strip()})
        if incoterm:
            return incoterm
    return None


def get_customer_company(customer: dict | None) -> str | None:
    profiles = (customer or {}).get("companyContactProfiles") or []
    if not profiles:
        return None

    main = next((profile for profile in profiles if profile.get("isMainContact")), profiles[0])
    company = main.get("company") or {}
    return company["name"] if company.get("id") and company.get("name") else None


def get_discount_reason(applications: dict | None) -> str | None:
    reason = None
    for edge in (applications or {}).get("edges") or []:
        node = edge.get("node") or {}
        if node.get("__typename") == "ManualDiscountApplication":
            reason = node.get("description") or node.get("title") or reason
    return reason
