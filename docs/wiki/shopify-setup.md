# Connect a Shopify Store

## 1. Purpose

To define how to connect a Shopify store to ERPNext with the **Shopify Setup** page, and how to check the store before it goes live.

## 2. Scope

This procedure applies to the System Manager. Do it once for each Shopify store. Do it again to change the access token, the API version or the features of a store.

Each store is one **Shopify Integration Settings** document. For what each setting does, see **Shopify Integration Settings**.

## 3. Before You Start

- A Shopify store, and a custom app in it with an **Admin API access token**.
- The access token has the scopes that the features need:

| Feature | Scopes |
| --- | --- |
| Order sync (always) | `read_orders` |
| Send Shipment Tracking to Shopify | `read_merchant_managed_fulfillment_orders`, `write_merchant_managed_fulfillment_orders` |
| Move Fulfillment Orders | `write_merchant_managed_fulfillment_orders`, `read_locations` |
| Sync Stock Levels | `read_inventory`, `write_inventory`, `read_locations` |
| Sync Payouts | `read_shopify_payments_accounts`, `read_shopify_payments_payouts` |

- In ERPNext: the Company, a **Marketplace** for the store (one for each store), a Price List, a Warehouse, and the tax and shipping accounts.
- A default outgoing Email Account, to send the error emails.
- The scheduler is on. The syncs are background jobs.

## 4. Open the Page

Search for "Shopify Setup". The page lists the stores that are connected.

📷 Screenshot placeholder: Shopify Setup page with the list of stores

## 5. Procedure

### 5.1 Connect

1. Click **Connect a Store**.
2. Enter the **Shop Name**. For `my-shop.myshopify.com`, enter `my-shop`.
3. Enter the **API Version**, for example `2026-07`.
4. Enter the **Access Token**.
5. Click **Test Connection**.

The page shows the name of the shop, and the scopes that the token does not have for the features that you select. Add the missing scopes in the Shopify app, then test again.

### 5.2 Orders

Select where the Sales Orders go: the **Company**, the **Marketplace**, the **Price List**, the **Warehouse**, the **Tax Account** and the **Shipping Account**.

### 5.3 Features

Turn on only what the store needs. Each feature asks only for its own fields. You can turn on more later.

| Group | Features |
| --- | --- |
| Payments and Invoices | Make Payment Entries, Invoice Paid Orders, Invoice Delivery Notes |
| Payouts | Sync Payouts, and the Journal Entry of each payout |
| Stock Sync | Sync Stock Levels |
| Fulfillment | Send Shipment Tracking to Shopify, Move Fulfillment Orders |
| Order Edit Webhook | Update Sales Orders On Order Edit |
| Missing Records | Create Missing Items, Create Missing Addresses, Create Accounts for Tax and Shipping Names |
| Order Options | The other options of the order sync |

### 5.4 Locations

This step shows only when **Sync Stock Levels** or **Move Fulfillment Orders** is on.

1. Click **Get Shopify Locations**. The page adds a row for each active Shopify location.
2. Select the **Warehouse** of each location.
3. Remove the rows that you do not use.

### 5.5 Review

1. Check the values.
2. Tick **Enabled**.
3. Click **Save**.

The page can then start the first order sync, and add the order edit webhook to Shopify.

📷 Screenshot placeholder: Review step

### 5.6 Change a Store

Click **Configure** on the store in the list. Or click **Run Setup** on the settings form. The steps open with the saved values.

## 6. Before the Store Goes Live

1. Connect the store on a test site first, with a Shopify development store. Stock sync writes quantities to Shopify, and the tracking sync makes Shopify email the customers.
2. Set the **Error Alert Email**. Without it, a failure shows only in the Error Log.
3. Turn on one feature at a time. After each one, check the result fields of the settings and the Error Log.
4. Use an API version that Shopify supports. Shopify removes a version about one year after its release. Change it before that date, and test the sync.

## 7. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| Test Connection fails | The Shop Name, the API Version or the Access Token is wrong. Check each one. |
| The page lists missing scopes | Add these scopes to the Shopify app, and install the app again in the store. |
| No orders come in | Check that **Enabled** is ticked, and that the scheduler is on. Check the Error Log for entries that start with "Shopify". |

## 8. Important Notes

- Only a System Manager connects a store.
- Give the access token only the scopes that the selected features need.
- Keep the access token secret. The settings show it as a password.
