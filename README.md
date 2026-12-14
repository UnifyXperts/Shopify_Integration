<img src="./shopify_integration/public/images/logo.svg" alt="Shopify Integration logo" width="64" align="left"/>

# Shopify Integration

**Shopify orders in ERPNext, tracking back in Shopify.** A Frappe app for ERPNext v16 by UnifyXperts.

[![CI](https://github.com/UnifyXperts/Shopify_Integration/actions/workflows/ci.yml/badge.svg?branch=version-16&event=push)](https://github.com/UnifyXperts/Shopify_Integration/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/UnifyXperts/Shopify_Integration)](https://github.com/UnifyXperts/Shopify_Integration/releases)
[![License: GPL v3](https://img.shields.io/badge/License-GPL_v3-blue.svg)](license.txt)

[User guide](https://github.com/UnifyXperts/Shopify_Integration/wiki) · [Install](#install) · [Releases](https://github.com/UnifyXperts/Shopify_Integration/releases) · [Report a problem](https://github.com/UnifyXperts/Shopify_Integration/issues/new/choose)

---

## Small by default

Out of the box, the app does one job: each new Shopify order becomes a submitted Sales Order in ERPNext. It does not make Items, Accounts or Warehouses, and it does no accounting.

Everything else is an option in **Shopify Integration Settings**. An option stays off until you turn it on, and it asks only for its own fields. A store gets the features that it uses, and the app writes nothing to your books that you did not ask for.

```mermaid
flowchart LR
    S[Shopify store] -- "new orders, every 10 min" --> SO[Sales Order]
    SO --> SH[Delivery Note and Shipment]
    SH -- "tracking numbers (option)" --> S
    W[ERPNext warehouses] -. "stock levels (option)" .-> S
    S -. "payments and payouts (option)" .-> A[Payment Entry and Journal Entry]
```

## What you get

**Always on**

- **Orders.** Each new order becomes a submitted Sales Order, with its items, tax, shipping, customer and addresses. A failed order stays out of ERPNext until you fix the cause, and the next sync tries it again.
- **Shopify POS.** A POS order also gets a Delivery Note or a Sales Invoice, with the Serial Nos of its lines.
- **Shipping methods.** Each Shopify delivery method maps to a Ship Via text for the shipping team.
- **Error alerts.** Each failure goes to the Error Log, and to the **Error Alert Email** of the store.

**Options**

| Turn on | And the app |
| --- | --- |
| Send Shipment Tracking to Shopify | Sends the tracking numbers of each Shipment, and fulfills the Shopify order. |
| Make Payment Entries | Makes a Payment Entry for each Shopify payment. |
| Invoice Paid Orders, Invoice Delivery Notes | Makes the Sales Invoice of paid or delivered orders. |
| Sync Payouts | Gets the Shopify Payments payouts, and can make a Journal Entry for each deposit. |
| Sync Stock Levels | Sends the stock of each mapped warehouse to its Shopify location. |
| Move Fulfillment Orders | Moves the Shopify fulfillment order to the location of the warehouse. |
| Update Sales Orders On Order Edit | Amends the Sales Order when the order is edited in Shopify, through a signed webhook. |
| Create Missing Items, Addresses or Accounts | Makes the record when an order needs one that ERPNext does not have. |
| Tax Handling | Tells the TaxJar app how to treat the tax of Shopify orders, when that app is installed. |

## Requirements

- Frappe Framework and ERPNext v16, on Python 3.14.
- The scheduler on, because the syncs are background jobs.
- A Shopify custom app with an Admin API access token. The app calls the Shopify GraphQL Admin API through the official [ShopifyAPI](https://github.com/Shopify/shopify_python_api) client. The default API version is `2026-10`, and any version that Shopify supports works.

## Install

```bash
bench get-app https://github.com/UnifyXperts/Shopify_Integration --branch version-16
bench --site <site-name> install-app shopify_integration
bench --site <site-name> migrate
```

## Connect a store

As a System Manager, open the **Shopify Setup** page and click **Connect a Store**. The page has five steps, and it checks each step before the next one:

1. **Connect:** the Shop Name, the API Version and the access token. **Test Connection** shows the scopes that the token does not have.
2. **Orders:** the Company, the Marketplace, the Price List, the Warehouse, and the tax and shipping accounts.
3. **Features:** the options that the store needs.
4. **Locations:** the Warehouse of each Shopify location, when you sync stock or move fulfillment orders.
5. **Review:** a summary of the store. Then save.

The user guide page [Connect a Shopify Store](https://github.com/UnifyXperts/Shopify_Integration/wiki/Connect-a-Shopify-Store) lists the scopes that each option needs.

## Scheduled jobs

| Job | Runs | Does work when |
| --- | --- | --- |
| Order sync | Every 10 minutes | Always, for each enabled store |
| Shipment tracking | Every 5 minutes | Send Shipment Tracking to Shopify is on |
| Stock sync | Every 5 minutes, at the interval of the store | Sync Stock Levels is on |
| Late payments | Every 30 minutes | Make Payment Entries is on |
| Payouts | Every hour | Sync Payouts is on |

Shopify removes an API version about one year after its release. Change the **API Version** of each store before then, and test the sync.

## Common problems

| Problem | Fix |
| --- | --- |
| No orders come in | Tick **Enabled**, and check that the scheduler is on. Look in the Error Log for entries that start with "Shopify". |
| A SKU has no Item | Make the Item with the SKU as its Item Code, or turn on **Create Missing Items**. |
| A delivery method has no Shopify Shipping Method | Add a row for it in the **Shopify Shipping Method** list. |
| An old order did not come in | The scheduled sync gets only the last days. Click **Sync Orders** on the settings. |

## User guide

The [wiki](https://github.com/UnifyXperts/Shopify_Integration/wiki) has a page for each part of the app: [Connect a Shopify Store](https://github.com/UnifyXperts/Shopify_Integration/wiki/Connect-a-Shopify-Store), [Settings](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Integration-Settings), [Orders](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Orders), [Shipping Methods](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Shipping-Methods), [Payments and Invoices](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Payments-and-Invoices), [Stock Sync and Locations](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Stock-Sync-and-Locations), [Payouts](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Payouts) and [Shipment Tracking](https://github.com/UnifyXperts/Shopify_Integration/wiki/Shopify-Shipment-Tracking).

## Develop

```bash
bench --site <site-name> set-config allow_tests true
bench --site <site-name> run-tests --app shopify_integration
pre-commit install && pre-commit run --all-files
```

Pull requests go to `develop`. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md) first. Report a security problem privately, as [SECURITY.md](SECURITY.md) says, and not in a public issue.

## License

[GPL-3.0](license.txt). Copyright (c) 2026 UnifyXperts, support@unifyxperts.com.

Shopify is a trademark of Shopify Inc. This project is not affiliated with or endorsed by Shopify Inc.
