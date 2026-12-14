# Shopify Orders

## 1. Purpose

This page explains how a Shopify order becomes a Sales Order in ERPNext, and what to do when an order does not come in.

## 2. Scope

This applies to Sales and Accounts users who work with Shopify orders, and to the System Manager who fixes sync failures.

## 3. Before You Start

- The store is connected and **Enabled**. See **Connect a Shopify Store**.
- Each Shopify SKU is the Item Code of an Item, unless **Create Missing Items** is on.
- Each Shopify delivery method has a row in the **Shopify Shipping Method** list, unless **Require Shipping Method Mapping** is off. See **Shopify Shipping Methods**.

## 4. Procedure

### 4.1 How Orders Come In

Every 10 minutes, the app gets the Shopify orders of the last days (**Scheduled Sync Days**). It makes and submits a Sales Order for each new order. An order that has a Sales Order already is not changed.

The Sales Order gets:

| Field | Value |
| --- | --- |
| Marketplace Order ID | The Shopify order name, for example `#1001`. |
| Shopify Order Id Number | The ID of the order in Shopify. |
| Transaction Date | The date of the Shopify order. |
| Delivery Date | The order date plus **Delivery Days**. |
| Customer's Purchase Order | The PO number of the Shopify order, when it has one. |
| Shopify Discount Codes | The discount codes that the customer used. |
| Shopify Delivery Method | The delivery method that the customer chose at checkout. |
| Shipping Phone | The phone of the Shopify shipping address. |

📷 Screenshot placeholder: Sales Order made from a Shopify order

### 4.2 Items, Prices, Tax and Shipping

- **Item.** The SKU of each Shopify line is the Item Code. A line with no quantity is left out.
- **Price.** The rate of a row is the Shopify price after the line discounts. The order discount is the **Additional Discount**. With **Split Discounts Across Items**, every discount is on the item rows instead.
- **Tax and shipping.** Each Shopify tax line, and the shipping, is a row of **Sales Taxes and Charges**, with the amount that Shopify charged.
- **Tax of a partial delivery.** ERPNext copies each **Actual** tax row in full to every Delivery Note and Sales Invoice of the order. With **Split Tax By Delivered Items**, each document gets the tax of its units instead. The Delivery Notes add up to the tax of the order, and so do the Sales Invoices. The app works out the tax again on submit. An order imported before Shopify gave the tax of each line, or a duplicated order, uses the tax of each item that ERPNext shows on the Sales Order.

### 4.3 Customer, Contact and Address

- **Customer.** The app finds the Customer by the email of a Contact, then by the name. Otherwise, it makes a Customer and a Contact. An order without a customer, like a walk-in sale at Shopify POS, goes to the Customer **Shopify Guest**.
- **Shipping Address.** The Ship To of the Shopify order. The app saves it as an Address with **Address Type** Shipping. It also fills the **First Name**, **Last Name** and **Company** of the Address from the Ship To.
- **Billing Address.** The billing address of the Shopify order, with Address Type Billing. When it is the same as the Ship To, the order uses one Address for both.

The app reuses an Address with the same street, city, state, ZIP, country, person and company. Another person at the same street gets an Address of their own.

The **Shipping Label** of the order uses the Ship To. When the Ship To has a company, the label **Name** is the company, and **Attention** is the person. Without a company, both are the person.

### 4.4 Shopify POS Orders

For an order from Shopify POS, the app also makes the document in **Document of a POS Order**: a Delivery Note (the default), a Sales Invoice that updates stock, or none.

- The app takes the Serial Nos from the `SN` custom attribute of the order line. For many units, separate them with commas.
- Each item is taken from the warehouse of its Serial No.
- If a Serial No is missing, already delivered, of another item, or the count is wrong, the app makes no document. It reports the problem and keeps the Sales Order.
- The sync tries again while the order is in the sync period. You can also make the document by hand from the Sales Order. The app does not make a second one.

### 4.5 Cancelled Orders

The app does not get cancelled Shopify orders. A Sales Order that a user cancels in ERPNext is not made again.

### 4.6 Edited Orders (Optional)

When a user edits a Shopify order, the app can cancel the Sales Order and make an amended one.

1. Open the store in **Shopify Integration Settings**, on the **Order Sync** tab.
2. Tick **Update Sales Orders On Order Edit**.
3. Enter the **Client Secret** of the Shopify app.
4. Click **Save**.
5. Click **Register Webhook**. This adds the `orders/updated` webhook to Shopify. The **Webhook Endpoint** field shows its address.

The app amends the Sales Order only when a line or the discount changed. It cancels the Payment Entries that it made for the order, and makes them again for the amended Sales Order. ERPNext does not cancel a Sales Order that has a submitted Delivery Note or invoice. The app reports that case in the Error Log.

The app does not amend an order that is On Hold while **Skip Orders On Hold** is on, or an order that a 3PL fulfills while **Skip Orders That A 3PL Fulfills** is on.

Shopify signs each call with the client secret. The app refuses a call with a wrong signature.

## 5. Failures

When an order cannot come in, the app:

1. Writes an entry to the **Error Log**. The title starts with "Shopify", so filter the Error Log by that word.
2. Emails it to the **Error Alert Email**. The same failure is sent once.
3. Tries the order again at each sync, while the order is in the sync period.

Fix the cause. The next sync imports the order.

## 6. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| A SKU has no Item | Make the Item with the SKU as its Item Code. Or tick **Create Missing Items**. |
| The delivery method has no Shopify Shipping Method | Add a row for it in the **Shopify Shipping Method** list. |
| ERPNext has no Address for the customer | Tick **Create Missing Addresses**, or make the Address. |
| The prices include tax | Tick **Support Prices With Tax**. |
| An old order did not come in | The scheduled sync gets only the last days. Click **Sync Orders** on the settings, or raise **Scheduled Sync Days**. |
| The POS document is not made | Check the `SN` attribute of each line, and the Serial Nos in ERPNext. |

## 7. Important Notes

- The sync makes no Item, Account or Warehouse unless an option of **Create Missing Records** is on.
- An order that has a Sales Order is not changed by the sync. Only **Update Sales Orders On Order Edit** amends it.
