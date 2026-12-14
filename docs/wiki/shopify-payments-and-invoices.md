# Shopify Payments and Invoices

## 1. Purpose

To define how the app records the Shopify payments of an order, and when it makes the Sales Invoice.

## 2. Scope

This applies to the System Manager, who sets the options, and to Accounts users, who check the Payment Entries and the invoices. All these features are off by default.

## 3. Before You Start

- Orders come in. See **Shopify Orders**.
- You know the payment gateways of the store, for example `shopify_payments` or `paypal`, and the account of each one.

## 4. Procedure

Open the store in **Shopify Integration Settings**, on the **Payments and Invoices** tab.

### 4.1 Make Payment Entries

1. Tick **Make Payment Entries**.
2. Select the **Payment Account**. It receives a payment whose gateway has no row in the table below.
3. Optional: select the **Cost Center**.
4. In **Gateway Accounts**, add a row for each gateway: the **Gateway** as Shopify names it, and its **Account**.
5. Click **Save**.

What happens:

- When the sync imports an order, it makes a Payment Entry against the Sales Order for each Shopify sale and each capture. These are advances.
- A payment that comes after the invoice is made pays the Sales Invoice.
- An authorization is not a payment until it is captured. A refund does not get a Payment Entry.
- A repeat sync makes no second Payment Entry for the same payment.

📷 Screenshot placeholder: Payments and Invoices section

### 4.2 The Payment Sweep

The order sync gets only the orders of the last days, so it misses a payment that comes later. Every 30 minutes, the payment sweep asks Shopify about each Sales Order that is not fully paid, whatever its age. It makes the Payment Entry of each new payment. A Closed Sales Order, or one with a Sales Invoice, gets its Payment Entry too.

**Last Payment Sweep** and **Payment Sweep Result** show what the last run did. A run that changed something also adds a comment to the settings.

### 4.3 Invoice Paid Orders

Needs **Make Payment Entries**.

1. Tick **Invoice Paid Orders**.
2. Click **Save**.

When an order is fully paid in Shopify, the app makes and submits its Sales Invoice, without a stock update. The Payment Entries are its advances. An order that is paid after it is imported gets its invoice from the payment sweep, when the payment arrives.

### 4.4 Invoice Delivery Notes

1. Tick **Invoice Delivery Notes**.
2. Click **Save**.

When a Delivery Note of a Shopify order is submitted, the app makes and submits its Sales Invoice.

### 4.5 Document of a POS Order

Select what the sync makes for a Shopify POS order:

| Value | What the sync makes |
| --- | --- |
| Delivery Note | A submitted Delivery Note. This is the default. |
| Sales Invoice | A Sales Invoice that updates stock. It takes the Payment Entries of the order as advances. |
| No | Nothing. Only the Sales Order. |

### 4.6 Invoice and Close Old Orders

Needs **Make Payment Entries**. Use it for old orders whose stock is not in ERPNext.

1. Tick **Invoice and Close Old Orders**.
2. Enter **Old Orders Dated Up To**. An order dated on or before this date is old. A newer order is left alone.
3. Click **Save**.

When an old order is paid and fulfilled in Shopify, the payment sweep makes its Sales Invoice without a stock update, and closes the Sales Order. **Invoice Paid Orders** leaves these orders to this option.

## 5. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| A payment has no Payment Entry | Check that **Make Payment Entries** is ticked. Wait for the next payment sweep, or check its result and the Error Log. |
| The Payment Entry uses the wrong account | Add a row for the gateway in **Gateway Accounts**. The name must be as Shopify names it. |
| An edited order is not amended | ERPNext does not cancel a Sales Order with a submitted Delivery Note or invoice. Handle the change by hand. The Payment Entries of the app do not block it: the app cancels them and makes them again. |

## 6. Important Notes

- A Payment Entry of a Shopify payment is made once. Do not make it again by hand.
- Shopify payouts, fees and bank deposits are on another page. See **Shopify Payouts**.
