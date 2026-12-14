# Shopify Integration

Shopify Integration connects a Shopify store to ERPNext. It copies the Shopify orders into ERPNext as Sales Orders, and sends the tracking numbers of Shipments back to Shopify.

By default, the app does only that. It makes no Item, Account or Warehouse, and it does no accounting. Each other feature is an option in **Shopify Integration Settings**, and is off until you turn it on.

## Key Features

- **Order sync**: every 10 minutes, each new Shopify order becomes a submitted Sales Order, with its items, tax, shipping, customer and addresses.
- **Shopify POS**: a Delivery Note or a Sales Invoice for each POS order, with the Serial Nos of the order lines.
- **Shipment tracking**: the tracking numbers of each Shipment fulfill the Shopify order.
- **Shipping methods**: each Shopify delivery method maps to a shipping service.
- **Payments and invoices** (option): a Payment Entry for each Shopify payment, and the Sales Invoice of paid or delivered orders.
- **Payouts** (option): the Shopify Payments payouts, and a Journal Entry for each deposit.
- **Stock sync** (option): the stock of ERPNext warehouses goes to the Shopify locations.
- **Order edits** (option): an edited Shopify order amends its Sales Order.
- **Error alerts**: each failure goes to the Error Log and to an email address, once.

## Requirements

- Frappe and ERPNext v16
- [Marketplace](https://github.com/UnifyXperts/marketplace-pp), for the Marketplace and Marketplace Order ID doctypes
- [EasyPost Integration](https://github.com/UnifyXperts/easypost_integration), for the shipping services

Install both apps before this one.

## Installation

```bash
bench get-app https://github.com/UnifyXperts/shopify-integration-pp --branch version-16
bench --site <site> install-app shopify_integration
bench --site <site> migrate
```

Then open the **Shopify Setup** page to connect a store.

## Documentation

The user guide is in [docs/wiki](docs/wiki):

- [Connect a Shopify Store](docs/wiki/shopify-setup.md)
- [Shopify Integration Settings](docs/wiki/shopify-integration-settings.md)
- [Shopify Orders](docs/wiki/shopify-orders.md)
- [Shopify Shipping Methods](docs/wiki/shopify-shipping-methods.md)
- [Shopify Payments and Invoices](docs/wiki/shopify-payments-and-invoices.md)
- [Shopify Stock Sync and Locations](docs/wiki/shopify-stock-sync-and-locations.md)
- [Shopify Payouts](docs/wiki/shopify-payouts.md)
- [Shopify Shipment Tracking](docs/wiki/shopify-shipment-tracking.md)

## Development

Run the tests:

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app shopify_integration
```

Run the code checks before a commit:

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

Pull requests go to `develop`. The title starts with a conventional commit type, such as `feat:` or `fix:`. A release from `version-16` reads these types: `fix:` gives a patch version, and `feat:` gives a minor version.

## License

MIT. See [license.txt](license.txt).

Maintained by UnifyXperts, support@unifyxperts.com.
