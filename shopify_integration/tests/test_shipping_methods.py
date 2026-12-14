"""The delivery method of a Shopify order, and the Shopify Shipping Method list that gives it its meaning."""

from copy import deepcopy

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

from shopify_integration.shopify_selling.order import import_order
from shopify_integration.shopify_selling.shipping_methods import (
    copy_to_shipment,
    find_shipping_method,
    normalize,
)
from shopify_integration.tests import shopify_payloads as payloads
from shopify_integration.tests.base import ShopifyTestCase, make_stock_item
from shopify_integration.tests.fixtures import make_shopify_delivery_note

SKU = "_Test Shopify Shipping Item"
CARRIER = "_Test Shopify Carrier"
LTL = "Customer Account LTL Shipment"
LABEL = "Shopify Shipping Label"


def make_service(service: str) -> str:
    """A Parcel Service Type of the EasyPost app. Returns its name."""
    if not frappe.db.exists("Parcel Service", CARRIER):
        frappe.get_doc(doctype="Parcel Service", parcel_service_name=CARRIER).insert()
    name = f"{CARRIER} - {service}"
    if not frappe.db.exists("Parcel Service Type", name):
        frappe.get_doc(
            doctype="Parcel Service Type", parcel_service=CARRIER, parcel_service_type=service
        ).insert()
    return name


def make_method(delivery_method: str, shipping_service: str | None = None, **values):
    return frappe.get_doc(
        doctype="Shopify Shipping Method",
        delivery_method=delivery_method,
        shipping_service=shipping_service,
        **values,
    ).insert()


def make_payload(number: int, title: str | None, country: str = "United States") -> dict:
    shipping_line = None
    if title:
        shipping_line = {
            "title": title,
            "originalPriceSet": payloads.money("9.00"),
            "discountedPriceSet": payloads.money("9.00"),
        }
    address = deepcopy(payloads.ADDRESS)
    address["country"] = country
    return payloads.order(
        number,
        [payloads.line(1, SKU, 1, "10")],
        shippingLine=shipping_line,
        shippingAddress=address,
    )


class ShippingMethodTestCase(ShopifyTestCase):
    def setUp(self):
        super().setUp()
        make_stock_item(SKU)
        self.service = make_service("Ground")
        self.settings.require_shipping_method_mapping = 1

    def import_order(self, number: int, title: str | None, country: str = "United States") -> None:
        import_order(self.settings, make_payload(number, title, country))

    def get_order(self, number: int):
        name = frappe.db.get_value("Sales Order", {"marketplace_order_id": f"#{number}"})
        return frappe.get_doc("Sales Order", name) if name else None


class TestShippingMethodOfAnOrder(ShippingMethodTestCase):
    def test_a_mapped_method_sets_the_ship_via_and_the_shipping_service(self):
        make_method("FedEx Ground", self.service)

        self.import_order(8301, "FedEx Ground®")  # Shopify writes the registered mark

        order = self.get_order(8301)
        self.assertEqual(order.custom_shopify_delivery_method, "FedEx Ground®")
        self.assertEqual(order.custom_ship_via, self.service)
        self.assertEqual(order.shipping_service, self.service)

    def test_a_method_without_a_shipping_service_gives_only_the_text(self):
        make_method("Freight", ship_via=LTL)

        self.import_order(8302, "Freight")

        order = self.get_order(8302)
        self.assertEqual(order.custom_ship_via, LTL)
        self.assertFalse(order.shipping_service)

    def test_the_row_of_the_country_comes_before_the_row_for_all_countries(self):
        make_method("Worldwide", ship_via=LTL)
        make_method("Worldwide", ship_via=LABEL, ship_to_country="United Kingdom")

        self.assertEqual(find_shipping_method("Worldwide", "United Kingdom").ship_via, LABEL)
        self.assertEqual(find_shipping_method("Worldwide", "United States").ship_via, LTL)
        self.assertEqual(find_shipping_method("Worldwide", None).ship_via, LTL)

    def test_an_order_uses_the_row_of_its_country(self):
        make_method("Worldwide", ship_via=LTL)
        make_method("Worldwide", ship_via=LABEL, ship_to_country="United States")

        self.import_order(8303, "Worldwide", country="United States")

        self.assertEqual(self.get_order(8303).custom_ship_via, LABEL)

    def test_a_row_for_another_country_is_not_used(self):
        make_method("Worldwide", ship_via=LABEL, ship_to_country="United Kingdom")

        self.import_order(8305, "Worldwide", country="United States")

        self.assertIsNone(self.get_order(8305))  # no row for this order, and the mapping is required

    def test_a_disabled_row_is_not_used(self):
        make_method("FedEx Ground", self.service, enabled=0)

        self.import_order(8306, "FedEx Ground")

        self.assertIsNone(self.get_order(8306))


class TestRequiredMapping(ShippingMethodTestCase):
    def test_an_order_with_an_unmapped_method_is_not_imported_and_is_reported(self):
        self.import_order(8311, "Shipping to the Moon")

        self.assertIsNone(self.get_order(8311))
        error = frappe.db.get_value("Error Log", {"method": "Shopify #8311: order not imported"}, "error")
        self.assertIn('"Shipping to the Moon" has no Shopify Shipping Method', error)

    def test_the_order_is_imported_when_the_row_is_added(self):
        self.import_order(8312, "Shipping to the Moon")
        make_method("Shipping to the Moon", ship_via=LTL)

        self.import_order(8312, "Shipping to the Moon")

        self.assertEqual(self.get_order(8312).custom_ship_via, LTL)

    def test_an_order_without_a_delivery_method_is_imported(self):
        self.import_order(8313, None)  # a walk-in sale, or an order with nothing to ship

        order = self.get_order(8313)
        self.assertTrue(order)
        self.assertFalse(order.custom_shopify_delivery_method)

    def test_the_text_is_saved_when_the_mapping_is_not_required(self):
        self.settings.require_shipping_method_mapping = 0

        self.import_order(8314, "Shipping to the Moon")

        order = self.get_order(8314)
        self.assertEqual(order.custom_shopify_delivery_method, "Shipping to the Moon")
        self.assertFalse(order.custom_ship_via)

    def test_the_mapping_is_required_by_default(self):
        field = frappe.get_meta("Shopify Integration Settings").get_field("require_shipping_method_mapping")

        self.assertEqual(field.default, "1")


class TestShippingMethodOnTheDocuments(ShippingMethodTestCase):
    def test_the_delivery_note_gets_the_method_of_the_sales_order(self):
        make_method("FedEx Ground", self.service)
        self.import_order(8321, "FedEx Ground")

        delivery_note = make_delivery_note(self.get_order(8321).name)

        self.assertEqual(delivery_note.custom_shopify_delivery_method, "FedEx Ground")
        self.assertEqual(delivery_note.custom_ship_via, self.service)
        self.assertEqual(delivery_note.shipping_service, self.service)

    def test_the_shipment_gets_the_method_of_its_delivery_note(self):
        delivery_note = make_shopify_delivery_note(8322, {1: 1})
        frappe.db.set_value(
            "Delivery Note",
            delivery_note.name,
            {"custom_shopify_delivery_method": "Freight", "custom_ship_via": LTL},
        )
        shipment = frappe.new_doc("Shipment")
        shipment.append("shipment_delivery_note", {"delivery_note": delivery_note.name})

        copy_to_shipment(shipment)

        self.assertEqual(shipment.custom_shopify_delivery_method, "Freight")
        self.assertEqual(shipment.custom_ship_via, LTL)

    def test_a_shipment_that_has_a_ship_via_keeps_it(self):
        delivery_note = make_shopify_delivery_note(8323, {1: 1})
        frappe.db.set_value("Delivery Note", delivery_note.name, "custom_ship_via", LTL)
        shipment = frappe.new_doc("Shipment")
        shipment.custom_ship_via = "Local Pickup"
        shipment.append("shipment_delivery_note", {"delivery_note": delivery_note.name})

        copy_to_shipment(shipment)

        self.assertEqual(shipment.custom_ship_via, "Local Pickup")


class TestShopifyShippingMethod(ShippingMethodTestCase):
    def test_ship_via_is_the_shipping_service_when_it_is_empty(self):
        method = make_method("FedEx Ground", self.service)

        self.assertEqual(method.ship_via, self.service)

    def test_the_country_stays_empty_when_none_is_given(self):
        method = make_method(
            "Freight", ship_via=LTL
        )  # Frappe fills a Link field named country with the default

        self.assertFalse(method.ship_to_country)

    def test_a_row_needs_a_shipping_service_or_a_ship_via(self):
        with self.assertRaisesRegex(frappe.ValidationError, "Select a Shipping Service"):
            make_method("Freight")

    def test_two_enabled_rows_for_one_method_and_country_are_refused(self):
        make_method("Free Shipping", self.service)

        with self.assertRaisesRegex(frappe.ValidationError, "enabled row for"):
            make_method("FREE  SHIPPING®", self.service)

    def test_one_method_can_have_a_row_for_each_country_and_a_disabled_row(self):
        make_method("Worldwide", ship_via=LTL)
        make_method("Worldwide", ship_via=LABEL, ship_to_country="United Kingdom")
        make_method("Worldwide", ship_via=LABEL, enabled=0)

        self.assertEqual(frappe.db.count("Shopify Shipping Method", {"delivery_method": "Worldwide"}), 3)

    def test_normalize_ignores_case_the_registered_mark_and_extra_spaces(self):
        self.assertEqual(normalize("  FREE   Shipping - OVER $74 "), "free shipping - over $74")
        self.assertEqual(normalize("FedEx Ground®"), normalize("fedex ground"))
        self.assertEqual(normalize(None), "")
