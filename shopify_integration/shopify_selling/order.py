"""
Make a submitted Sales Order of a Shopify order.

The settings add more steps: Payment Entries, and the Delivery Note or Sales Invoice of a Shopify POS order.
"""

import frappe
from frappe.utils import add_days, cint, getdate

from .alerts import OrderError, report_failure
from .charges import get_charge_rows, get_discount, get_vat_rate
from .customer import get_address, get_customer
from .extras import set_extra_details, set_payment_schedule
from .lines import get_item_rows
from .order_lock import run_locked
from .paid_orders import invoice_paid_order
from .payments import sync_payment_entries
from .pos_documents import create_delivery_note, create_sales_invoice
from .shipping_methods import set_shipping_method
from .taxjar import set_tax_handling

SAVEPOINT = "shopify_order"


def import_order(settings, data: dict) -> None:
    """Import one Shopify order. A failure rolls back only the step that failed and is reported."""
    run_locked(settings, data["name"], lambda: import_locked(settings, data))


def import_locked(settings, data: dict) -> None:
    importer = OrderImporter(settings, data)
    sales_order = run_step(settings, data, "order not imported", importer.run)
    if sales_order:
        # Only a new order gets its payments and invoice here. The payment sweep handles the later ones.
        done = True
        if importer.created and settings.sync_payments:
            done = make_payment_entries(settings, data, sales_order)
        if is_pos_order(data):
            import_pos_document(settings, data, sales_order)
        if importer.created and settings.invoice_paid_orders:
            done = make_paid_invoice(settings, data, sales_order) and done
        if not done:
            leave_to_sweep(sales_order)

    # One commit for each order, so that a failure later in the sync does not undo this order.
    frappe.db.commit()  # nosemgrep


def make_payment_entries(settings, data: dict, sales_order: str) -> bool:
    """False if the step failed."""
    made = run_step(
        settings,
        data,
        "Payment Entries not made",
        lambda: sync_payment_entries(settings, sales_order, data),
        sales_order,
    )
    return made is not None


def make_paid_invoice(settings, data: dict, sales_order: str) -> bool:
    """False if the step failed. An order that gets no invoice is not a failure."""
    invoice = run_step(
        settings,
        data,
        "Sales Invoice not created",
        lambda: invoice_paid_order(settings, sales_order, data) or "no invoice",
        sales_order,
    )
    return invoice is not None


def leave_to_sweep(sales_order: str) -> None:
    """The payment sweep takes only the orders that are not marked fully paid. This puts the order back in it."""
    frappe.db.set_value("Sales Order", sales_order, "custom_fully_paid", 0, update_modified=False)


def import_pos_document(settings, data: dict, sales_order: str) -> None:
    steps = {
        "Delivery Note": lambda: create_delivery_note(sales_order, data),
        "Sales Invoice": lambda: create_sales_invoice(settings, sales_order, data),
    }
    step = steps.get(settings.pos_document)  # the option None has no step
    if step:
        run_step(settings, data, f"{settings.pos_document} not created", step, sales_order)


def is_pos_order(data: dict) -> bool:
    return (data.get("sourceName") or "").strip().lower() == "pos"


def run_step(settings, data: dict, failure: str, step, sales_order: str | None = None):
    """Run the step. If it fails, undo what it wrote, report the failure and return None."""
    frappe.db.savepoint(SAVEPOINT)
    try:
        return step()
    except Exception as e:  # noqa: BLE001 - any failure must be reported, and must not stop the sync
        frappe.db.rollback(save_point=SAVEPOINT)
        message = str(e) if isinstance(e, OrderError) else frappe.get_traceback()
        report_failure(
            settings,
            f"Shopify {data['name']}: {failure}",
            f"Shopify order {data['name']}: {failure}.\n\n{message}",
            "Sales Order" if sales_order else None,
            sales_order,
        )


class OrderImporter:
    def __init__(self, settings, data: dict, amended_from: str | None = None, webhook_id: str | None = None):
        """For an amended Sales Order, pass the cancelled one as amended_from."""
        self.settings = settings
        self.data = data
        self.amended_from = amended_from
        self.webhook_id = webhook_id
        self.order_name = data["name"]  # "#1001", as the customer sees it
        self.created = False  # True when run() made the Sales Order, not found an earlier one

    def run(self) -> str | None:
        """The name of the Sales Order, made now or before. None if the order is not to be imported."""
        if self.is_on_hold_and_skipped():
            return None

        if not self.amended_from:
            existing = self.get_existing()
            if existing:
                # A Sales Order that a user cancelled stays cancelled.
                return existing.name if existing.docstatus == 1 else None

        return self.make_sales_order(self.get_vat_rate())

    def is_on_hold_and_skipped(self) -> bool:
        return bool(self.settings.skip_orders_on_hold and self.data["displayFulfillmentStatus"] == "ON_HOLD")

    def get_existing(self):
        return frappe.db.get_value(
            "Sales Order",
            {"marketplace": self.settings.marketplace, "marketplace_order_id": self.order_name},
            ["name", "docstatus"],
            as_dict=True,
        )

    def get_vat_rate(self) -> float | None:
        """The tax rate if the prices include tax, otherwise None."""
        if not self.data["taxesIncluded"]:
            return None
        if not self.settings.support_prices_with_tax:
            raise OrderError(
                "The prices of this order include tax. Select Support Prices With Tax in the settings, "
                "or the order is not imported."
            )
        return get_vat_rate(self.data)

    def make_sales_order(self, vat_rate: float | None) -> str:
        settings = self.settings
        transaction_date = getdate(self.data["createdAt"][:10])

        order = frappe.new_doc("Sales Order")
        order.update(
            {
                "company": settings.company,
                "marketplace": settings.marketplace,
                "marketplace_order_id": self.get_marketplace_order_id(),
                "naming_series": frappe.db.get_value("Marketplace", settings.marketplace, "naming_series"),
                "currency": self.get_currency(),
                "selling_price_list": settings.price_list,
                "ignore_pricing_rule": 1,  # the Shopify prices are final
                "transaction_date": transaction_date,
                "delivery_date": add_days(transaction_date, cint(settings.delivery_days)),
                "po_no": self.data["poNumber"],
                "custom_fully_paid": self.data["fullyPaid"],
                "custom_shopify_order_id_number": self.data["id"],
                "custom_shopify_discount_codes": ",".join(self.data["discountCodes"]),
                "amended_from": self.amended_from,
                "custom_shopify_webhook_id": self.webhook_id,
                # The order edit webhook compares an order in the form it was imported in.
                "custom_shopify_item_discounts": int(bool(settings.split_discounts_by_item)),
            }
        )
        self.set_customer(order)
        set_shipping_method(order, settings, self.data)
        if not settings.split_discounts_by_item:
            self.set_discount(order, vat_rate or 0.0)  # with the option, the discounts are on the item rows
        if settings.map_extra_details:
            set_extra_details(order, self.data)

        for row in get_item_rows(self.data, settings, vat_rate or 0.0):
            order.append("items", row)
        for row in get_charge_rows(self.data, settings, order.marketplace_order_id, vat_rate):
            order.append("taxes", row)
        set_tax_handling(order, settings)

        order.insert(ignore_permissions=True)
        if settings.map_extra_details:
            set_payment_schedule(order, self.data)
        order.submit()
        self.created = True
        return order.name

    def set_customer(self, order) -> None:
        settings = self.settings
        shopify_customer = self.data["customer"] or {}
        shipping = self.data["shippingAddress"]
        billing = self.data["billingAddress"]

        order.customer = get_customer(settings, shopify_customer)
        order.contact_person = frappe.db.get_value("Customer", order.customer, "customer_primary_contact")
        order.contact_email = shopify_customer.get("email")
        order.contact_phone = (billing or {}).get("phone")
        order.custom_shipping_phone = (shipping or {}).get("phone")

        order.shipping_address_name = get_address(settings, shipping, order.customer, "Shipping")
        if self.data["billingAddressMatchesShippingAddress"]:
            order.customer_address = order.shipping_address_name
        else:
            order.customer_address = get_address(settings, billing, order.customer)

    def set_discount(self, order, vat_rate: float) -> None:
        apply_on, discount = get_discount(self.data, vat_rate)
        if discount:
            order.discount_amount = discount
            order.apply_discount_on = apply_on

    def get_currency(self) -> str:
        return self.data["presentmentCurrencyCode"] or frappe.db.get_value(
            "Company", self.settings.company, "default_currency"
        )

    def get_marketplace_order_id(self) -> str:
        """The Marketplace Order ID record of the order. The Sales Order links to it."""
        if not frappe.db.exists("Marketplace Order ID", self.order_name):
            frappe.get_doc(
                doctype="Marketplace Order ID",
                marketplace_order_id=self.order_name,
                marketplace=self.settings.marketplace,
            ).insert(ignore_permissions=True)
        return self.order_name
