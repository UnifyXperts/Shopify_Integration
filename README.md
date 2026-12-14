<div align="center">
    <a href="https://github.com/UnifyXperts/Shopify_Integration">
        <img src="./shopify_integration/public/images/logo.svg" alt="Shopify Integration logo" height="80px" width="80px"/>
    </a>
    <h2>Shopify Integration for ERPNext</h2>
    <p>Sync Shopify orders to ERPNext, and send shipment tracking back to Shopify.</p>

[![CI](https://github.com/UnifyXperts/Shopify_Integration/actions/workflows/ci.yml/badge.svg?branch=version-16&event=push)](https://github.com/UnifyXperts/Shopify_Integration/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/UnifyXperts/Shopify_Integration)](https://github.com/UnifyXperts/Shopify_Integration/releases)
[![License: GPL v3](https://img.shields.io/badge/License-GPL_v3-blue.svg)](license.txt)

</div>

<div align="center">
    <a href="https://github.com/UnifyXperts/Shopify_Integration/wiki">Documentation</a>
    -
    <a href="https://github.com/UnifyXperts/Shopify_Integration/issues">Report a Bug</a>
    -
    <a href="CONTRIBUTING.md">Contribute</a>
</div>

## Shopify Integration

A Frappe app that connects a Shopify store to ERPNext.

### Motivation

Each Shopify order must also exist in ERPNext as a Sales Order, so that the warehouse can ship it and the accounts can record it. Without a link, someone types each order a second time, and the tracking numbers go back to Shopify by hand.

This app does both jobs. It copies each new Shopify order into ERPNext as a submitted Sales Order. When the warehouse ships the order, the app sends the tracking numbers to Shopify, and Shopify marks the order as fulfilled.

The default is small. The app makes no Item, Account or Warehouse, and it does no accounting. Each other feature is an option in **Shopify Integration Settings**, and it is off until you turn it on.

### Key Features

| Workflow | Direction | What the app does | Default |
| --- | --- | --- | --- |
| Sales orders | Shopify → ERPNext | Every 10 minutes, makes a submitted Sales Order for each new Shopify order, with its items, tax, shipping, customer and addresses. | On |
| Shopify POS | Shopify → ERPNext | Makes a Delivery Note or a Sales Invoice for each POS order, with the Serial Nos of the order lines. | On |
| Shipping methods | Shopify → ERPNext | Maps each Shopify delivery method to a Ship Via text for the shipping team. | On |
| Shipment tracking | ERPNext → Shopify | Every 5 minutes, sends the tracking numbers of each Shipment to Shopify, and fulfills the order. | Option |
| Payments and invoices | Shopify → ERPNext | Makes a Payment Entry for each Shopify payment, and the Sales Invoice of paid or delivered orders. | Option |
| Payouts | Shopify → ERPNext | Every hour, gets the Shopify Payments payouts, and makes a Journal Entry for each deposit. | Option |
| Stock levels | ERPNext → Shopify | Every 5 minutes, sends the stock of each ERPNext warehouse to its Shopify location. | Option |
| Order edits | Shopify → ERPNext | When an order is edited in Shopify, a webhook amends its Sales Order. | Option |
| TaxJar | ERPNext | Tells the TaxJar app how to treat the tax of Shopify orders, when the TaxJar app is installed. | Option |

Each failure goes to the Error Log, and to the **Error Alert Email** of the store.

### Under the Hood

- [**Frappe Framework**](https://github.com/frappe/frappe): the web framework, database layer and background jobs that the app runs on.
- [**ERPNext**](https://github.com/frappe/erpnext): the selling, stock and accounts modules that get the Sales Orders, Delivery Notes, invoices and payments.
- [**ShopifyAPI**](https://github.com/Shopify/shopify_python_api): the official Python client. The app uses it only to call the Shopify GraphQL Admin API.

## Compatibility

| Component | Version |
| --- | --- |
| Python | 3.14 |
| Frappe Framework | v16 |
| ERPNext | v16 |
| Shopify Admin API | `2026-10` (the default), or another version that Shopify supports |

## Installation

From a bench with Frappe Framework and ERPNext v16:

```bash
bench get-app https://github.com/UnifyXperts/Shopify_Integration --branch version-16
bench --site <site-name> install-app shopify_integration
bench --site <site-name> migrate
```

## Setup

The scheduler must be on, because the syncs are background jobs. Then open the **Shopify Setup** page as a System Manager.

1. **Connect.** Enter the Shop Name, the API Version and the Admin API access token of a custom app in your store. Click **Test Connection**. The page shows the scopes that the token does not have.
2. **Orders.** Select the Company, the Marketplace, the Price List, the Warehouse, and the tax and shipping accounts of the Sales Orders.
3. **Features.** Turn on only the features that the store needs. Each feature asks only for its own fields.
4. **Locations.** If you sync stock or move fulfillment orders, map each Shopify location to a Warehouse.
5. **Review.** Check the summary, and save.

The [Connect a Shopify Store](https://github.com/UnifyXperts/Shopify_Integration/wiki/Connect-a-Shopify-Store) page lists the scopes of each feature and the steps in full.

## Operations

- The scheduler runs the order sync every 10 minutes, the tracking and stock syncs every 5 minutes, the late-payment check every 30 minutes and the payout sync every hour.
- An order that fails stays out of ERPNext until you fix the cause. The next sync tries it again.
- The Error Log keeps each failure. With **Notify Once For Each Error**, the store gets one email for each error, not one for each repeat.
- Use an API version that Shopify supports. Shopify removes a version about one year after its release.

## Documentation

The user guide is in the [wiki](https://github.com/UnifyXperts/Shopify_Integration/wiki):

- [Connect a Shopify Store](https://github.com/UnifyXperts/Shopify_Integration/wiki/Connect-a-Shopify-Store)
- [Shopify Integration Settings](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Integration-Settings)
- [Shopify Orders](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Orders)
- [Shopify Shipping Methods](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Shipping-Methods)
- [Shopify Payments and Invoices](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Payments-and-Invoices)
- [Shopify Stock Sync and Locations](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Stock-Sync-and-Locations)
- [Shopify Payouts](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Payouts)
- [Shopify Shipment Tracking](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Shipment-Tracking)

## Development

```bash
bench --site <site-name> set-config allow_tests true
bench --site <site-name> run-tests --app shopify_integration
```

Run the code checks before you open a pull request:

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

## Contributing

Issues and pull requests are welcome. Pull requests go to `develop`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the steps and the rules, and follow the [Code of Conduct](CODE_OF_CONDUCT.md).

- [Report a Bug or Request a Feature](https://github.com/UnifyXperts/Shopify_Integration/issues/new/choose)
- [Open a Pull Request](https://github.com/UnifyXperts/Shopify_Integration/pulls)

To report a security problem, see [SECURITY.md](SECURITY.md). Do not open a public issue for it.

## License

[GNU General Public License v3.0](license.txt). Copyright (c) 2026 UnifyXperts.

This project is not affiliated with or endorsed by Shopify Inc. Shopify is a trademark of Shopify Inc.

<br>
<div align="center">
    Maintained by <a href="https://github.com/UnifyXperts">UnifyXperts</a>, support@unifyxperts.com
</div>
