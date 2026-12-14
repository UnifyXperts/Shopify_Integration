import frappe

from shopify_integration.tests.base import ShopifyTestCase


class TestErrorNotifications(ShopifyTestCase):
    def log(self, title: str = "Shopify test error", message: str = "same body") -> dict:
        name = frappe.log_error(title=title, message=message).name
        return frappe.db.get_value(
            "Error Log", name, ["custom_error_hash", "custom_skip_notification"], as_dict=True
        )

    def test_repeated_error_is_marked_when_selected(self):
        self.settings.db_set("skip_duplicate_error_notifications", 1)

        first = self.log()
        repeat = self.log()
        other = self.log(message="another body")

        self.assertEqual((first.custom_skip_notification, repeat.custom_skip_notification), (0, 1))
        self.assertEqual(first.custom_error_hash, repeat.custom_error_hash)
        self.assertEqual(other.custom_skip_notification, 0)

    def test_nothing_is_marked_when_cleared(self):
        self.log()
        repeat = self.log()

        self.assertFalse(repeat.custom_error_hash)
        self.assertEqual(repeat.custom_skip_notification, 0)
