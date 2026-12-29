<img src="./shopify_integration/public/images/logo.svg" alt="Shopify Integration logo" width="64" align="left"/>

# Shopify Integration

**Shopify orders in ERPNext with their exact sales tax, ready for TaxJar, and tracking back in Shopify.** A Frappe app for ERPNext v16 by UnifyXperts.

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
    SO -. "exact Shopify tax" .-> T[TaxJar]
```

## Sales tax with TaxJar

Shopify calculates the sales tax of each order. The app copies that tax to the Sales Order as Shopify charged it, and the Delivery Notes and Sales Invoices keep the same tax rows. ERPNext does not calculate the tax again, and does not divide it.

With Frappe's [TaxJar Integration](https://github.com/frappe/taxjar_integration) app installed, choose the **TaxJar Tax Handling** of each store. It tells TaxJar who calculates and who files the tax of the Shopify orders:

| TaxJar Tax Handling | What TaxJar does |
| --- | --- |
| Calculated and Filed Elsewhere | Keeps the Shopify tax, and gets nothing. Use it when Shopify, or the TaxJar connection of the store, files the tax. |
| Calculated Elsewhere, Filed by ERPNext | Keeps the Shopify tax, and gets each invoice with it, so that TaxJar files it. Use it only when the store is not also connected to TaxJar, or each sale is filed two times. |
| Empty | Calculates the tax as for a sale made in ERPNext. |

The Delivery Notes, Sales Invoices and credit notes of an order take its value. A change also updates the Shopify orders and drafts made before it. Set it on the **Shopify Setup** page or in the settings.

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
| TaxJar Tax Handling | Sends the Shopify tax to TaxJar for filing, or keeps it out of TaxJar. See [Sales tax with TaxJar](#sales-tax-with-taxjar). |

## Requirements

- Frappe Framework and ERPNext v16, on Python 3.14.
- The scheduler on, because the syncs are background jobs.
- Optional: Frappe's [TaxJar Integration](https://github.com/frappe/taxjar_integration) app, `version-16` branch, for the TaxJar Tax Handling.
- A Shopify app that is installed in the store, with its Client ID and Client Secret from the Shopify Dev Dashboard. An older custom app with a permanent Admin API access token also works. This app calls the Shopify GraphQL Admin API through the official [ShopifyAPI](https://github.com/Shopify/shopify_python_api) client. The default API version is `2026-10`, and any version that Shopify supports works.

## Install

```bash
bench get-app https://github.com/UnifyXperts/Shopify_Integration --branch version-16
bench --site <site-name> install-app shopify_integration
bench --site <site-name> migrate
```

## Connect a store

As a System Manager, open the **Shopify Setup** page and click **Connect a Store**. The page has five steps, and it checks each step before the next one:

1. **Connect:** the Shop Name, the API Version, and the Client ID with its Client Secret. The app gets the access token from Shopify and renews it before it ends. **Test Connection** shows the scopes that the token does not have.
2. **Orders:** the Company, the Marketplace, the Price List, the Warehouse, and the tax and shipping accounts.
3. **Features:** the TaxJar Tax Handling, when the TaxJar app is installed, and the options that the store needs.
4. **Locations:** the Warehouse of each Shopify location, when you sync stock or move fulfillment orders.
5. **Review:** a summary of the store. Then save.

The user guide page [Connect a Shopify Store](https://github.com/UnifyXperts/Shopify_Integration/wiki/Connect-a-Shopify-Store) lists the scopes that each option needs.

## Scheduled jobs

| Job | Runs | Does work when |
| --- | --- | --- |
| Order sync | Every 10 minutes | Always, for each enabled store |
| Access token renewal | Every hour | A generated token ends within 3 hours |
| Shipment tracking | Every 5 minutes | Send Shipment Tracking to Shopify is on |
| Stock sync | Every 5 minutes, at the interval of the store | Sync Stock Levels is on |
| Late payments | Every 30 minutes | Make Payment Entries is on |
| Payouts | Every hour | Sync Payouts is on |

Shopify removes an API version about one year after its release. Change the **API Version** of each store before then, and test the sync.

## Common problems

| Problem | Fix |
| --- | --- |
| No orders come in | Tick **Enabled**, and check that the scheduler is on. Look in the Error Log for entries that start with "Shopify". |
| Shopify gives no access token | Check the **Client ID** and the **Client Secret**. The Shopify app must be installed in the store, and be in the organization that owns the store. |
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
