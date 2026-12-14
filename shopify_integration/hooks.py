app_name = "shopify_integration"
app_title = "Shopify Integration"
app_publisher = "UnifyXperts"
app_description = "Shopify Integration"
app_email = "support@unifyxperts.com"
app_license = "mit"

doctype_js = {"Shipment": "public/js/shipment.js"}

# The soft icon of the dock and the dual-tone icon of the sidebar header.
app_include_icons = ["/assets/shopify_integration/icons.svg"]

before_install = "shopify_integration.install.before_install"
after_install = "shopify_integration.install.after_install"
after_migrate = "shopify_integration.install.after_migrate"

# A fresh test site gets the company and the records that the tests look for.
before_tests = "shopify_integration.tests.setup.before_tests"

doc_events = {
    "Sales Order": {"on_submit": "shopify_integration.shopify_selling.locations.on_sales_order_submit"},
    "Delivery Note": {
        "before_validate": "shopify_integration.shopify_selling.line_tax.split_line_tax",
        "on_submit": "shopify_integration.shopify_selling.invoicing.on_delivery_note_submit",
    },
    "Sales Invoice": {"before_validate": "shopify_integration.shopify_selling.line_tax.split_line_tax"},
    "Shipment": {"before_validate": "shopify_integration.shopify_selling.shipping_methods.copy_to_shipment"},
    "Journal Entry": {
        "on_trash": "shopify_integration.shopify_selling.payout_journal.on_journal_entry_trash"
    },
    "Error Log": {
        "before_insert": "shopify_integration.shopify_selling.error_notifications.mark_repeated_error"
    },
}

scheduler_events = {
    "cron": {
        "*/10 * * * *": ["shopify_integration.shopify_selling.sync.order_sync_job"],
        "*/30 * * * *": ["shopify_integration.shopify_selling.payment_sweep.payment_sweep_job"],
        "15 * * * *": ["shopify_integration.shopify_selling.payouts.payout_sync_job"],
        "*/5 * * * *": [
            "shopify_integration.shopify_selling.fulfillment.shipments.send_tracking_job",
            "shopify_integration.shopify_selling.stock.stock_sync_job",
        ],
    },
}
