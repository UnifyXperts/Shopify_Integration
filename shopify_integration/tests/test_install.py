"""The install of the app on a site."""

from frappe.tests import IntegrationTestCase

from shopify_integration import __version__


class TestInstall(IntegrationTestCase):
    def test_version_is_a_release_number(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")
        self.assertNotEqual(__version__, "0.0.1")
