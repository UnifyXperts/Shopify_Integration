# Shopify Integration

Shopify Integration connects a Shopify store to ERPNext. It copies the Shopify orders into ERPNext as Sales Orders, and sends the tracking numbers of Shipments back to Shopify.

By default, the app does only that. It makes no Item, Account or Warehouse, and it does no accounting. Each other feature is an option in **Shopify Integration Settings**, and is off until you turn it on.

Frappe's [ecommerce_integrations](https://github.com/frappe/ecommerce_integrations) app also connects Shopify. Use this app when you want a small default that only syncs orders and tracking, and adds other features one option at a time.

## Key Features

- **Order sync**: every 10 minutes, each new Shopify order becomes a submitted Sales Order, with its items, tax, shipping, customer and addresses.
- **Shopify POS**: a Delivery Note or a Sales Invoice for each POS order, with the Serial Nos of the order lines.
- **Shipment tracking**: the tracking numbers of each Shipment fulfill the Shopify order.
- **Shipping methods**: each Shopify delivery method maps to a Ship Via text for the shipping team.
- **Payments and invoices** (option): a Payment Entry for each Shopify payment, and the Sales Invoice of paid or delivered orders.
- **Payouts** (option): the Shopify Payments payouts, and a Journal Entry for each deposit.
- **Stock sync** (option): the stock of ERPNext warehouses goes to the Shopify locations.
- **Order edits** (option): an edited Shopify order amends its Sales Order.
- **Error alerts**: each failure goes to the Error Log and to an email address, once.

## Requirements

- Frappe and ERPNext v16

## Installation

```bash
bench get-app https://github.com/UnifyXperts/Shopify_Integration --branch version-16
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

Pull requests go to `develop`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the steps and the rules.

To report a security problem, see [SECURITY.md](SECURITY.md). Do not open a public issue for it.

## License

MIT. See [license.txt](license.txt).

This project is not affiliated with or endorsed by Shopify Inc. Shopify is a trademark of Shopify Inc.

Maintained by UnifyXperts, support@unifyxperts.com.
