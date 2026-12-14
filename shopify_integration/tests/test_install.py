"""The install of the app on a site."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from shopify_integration import __version__
from shopify_integration.install import before_install


class TestInstall(IntegrationTestCase):
    def test_install_is_refused_without_the_marketplace_app(self):
        with patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext"]):
            self.assertRaises(frappe.ValidationError, before_install)

    def test_message_says_which_app_to_install(self):
        with patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext"]):
            with self.assertRaises(frappe.ValidationError) as error:
                before_install()

        self.assertIn("install-app marketplace", str(error.exception))

    def test_install_is_refused_without_the_easypost_app(self):
        with patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext", "marketplace"]):
            with self.assertRaises(frappe.ValidationError) as error:
                before_install()

        self.assertIn("install-app easypost_integration", str(error.exception))

    def test_install_goes_on_with_both_apps(self):
        apps = ["frappe", "erpnext", "marketplace", "easypost_integration"]
        with patch.object(frappe, "get_installed_apps", return_value=apps):
            before_install()  # raises nothing

    def test_version_is_a_release_number(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")
        self.assertNotEqual(__version__, "0.0.1")
