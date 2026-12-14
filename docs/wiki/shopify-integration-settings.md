# Shopify Integration Settings

## 1. Purpose

To describe each setting of a Shopify store, and what it does.

## 2. Scope

This page applies to the System Manager. Each store has one **Shopify Integration Settings** document. To connect a new store, use **Connect a Shopify Store**.

By default, the app only copies the orders into Sales Orders, makes the document of a Shopify POS order, and reports failures. It makes no Item, Account or Warehouse, and it does no accounting. Each other feature is an option, and is off until you select it.

## 3. Open the Page

Search for "Shopify Integration Settings", and open the store. The buttons at the top are:

| Button | What it does |
| --- | --- |
| **Run Setup** | Opens the **Shopify Setup** steps with the saved values. |
| **Shipping Methods** | Opens the **Shopify Shipping Method** list. See **Shopify Shipping Methods**. |
| **Payouts** | Opens the **Shopify Payout** list. Shows when **Sync Payouts** is on. |

📷 Screenshot placeholder: Shopify Integration Settings, Connection tab

## 4. Settings

### 4.1 Connection Tab

| Field | Meaning |
| --- | --- |
| Enabled | The scheduled sync and the **Sync Orders** button work only when this is ticked. |
| Shop Name | The first part of the shop address. For `my-shop.myshopify.com`, enter `my-shop`. |
| API Version | The Shopify Admin API version, for example `2026-07`. |
| Access Token | The Admin API access token of the Shopify app. |

### 4.2 Order Sync Tab

| Field | Meaning |
| --- | --- |
| Company, Marketplace, Price List | Set on each Sales Order. The Marketplace also gives the naming series of the Sales Orders. |
| Warehouse | The warehouse of the Sales Order items. A Shopify POS order is delivered from the warehouse of its Serial No. |
| Customer Type | The type of a Customer that the sync makes: Individual or Company. |
| Delivery Days | The Delivery Date of a Sales Order is this many days after the order date. The default is 3. |
| Order Syncing Start Date | The **Sync Orders** button gets the orders created after this date. |
| Scheduled Sync Days | Every 10 minutes, the sync gets the orders of this many days back. The default is 2. |
| Skip Orders On Hold | Leave out the orders that are On Hold in Shopify. The sync gets them when the hold ends. |
| Error Alert Email | Each failure goes to the Error Log and to this address. The same failure is sent once. |
| Notify Once For Each Error | The app marks an Error Log that repeats an earlier one. Add the condition `not doc.custom_skip_notification` to a Notification on Error Log to skip it. |

Click **Sync Orders** to get all the orders since the **Order Syncing Start Date** now. Use it once, for the first import.

**Order Edit Webhook.** Update Sales Orders On Order Edit. See **Shopify Orders**, section 4.6.

### 4.3 Order Details Tab

| Field | When ticked |
| --- | --- |
| Create Missing Items | The sync makes an Item for a SKU that has none. The Item Code is the SKU. Set the **Item Group of New Items** and the **UOM of New Items**. When cleared, the sync reports the order and does not import it. |
| Create Missing Addresses | On by default. The sync makes an Address that ERPNext does not have. When cleared, the sync reports the order and does not import it. |
| Map Extra Order Details | The Sales Order gets the Incoterm from the order tags, the company of a business customer, the payment term and due date, the weight and the discount reason. |
| Require Shipping Method Mapping | On by default. An order whose Shopify delivery method has no row in the **Shopify Shipping Method** list is not imported. It is imported when you add the row. See **Shopify Shipping Methods**. |

### 4.4 Tax and Discounts Tab

| Field | Meaning |
| --- | --- |
| Tax Account, Shipping Account | The accounts of the tax rows and of the shipping row of a Sales Order. |
| Tax Charge Type | **Actual** uses the tax amounts of Shopify. **On Net Total** uses the tax rates, and needs **Create Accounts for Tax and Shipping Names**. |
| Support Prices With Tax | The sync imports orders whose prices include tax, and the duties of an order. When cleared, such an order is reported and not imported. An order with many tax lines needs **Create Accounts for Tax and Shipping Names**. |
| Create Accounts for Tax and Shipping Names | The sync makes an account for each tax and shipping name, like `Shopify FedEx Ground`, under the **Parent Account of New Accounts**. When cleared, the Tax Account and the Shipping Account are used. |

**Partial Deliveries.** These fields set how a Delivery Note or a Sales Invoice for part of an order gets its share of the discount and the tax.

| Field | When ticked |
| --- | --- |
| Split Discounts Across Items | Every Shopify discount goes on the item lines. The Shopify price is the Price List Rate, and the discount comes off it. A partial Delivery Note then gets the discount of the units that it ships. When cleared, the order discount is one amount on the Sales Order, and ERPNext copies all of it to each Delivery Note. Only the orders imported after you tick it change. |
| Split Tax By Delivered Items | Each Delivery Note and Sales Invoice of a Shopify order gets the tax of the units that it delivers. The tax comes from the tax that Shopify charged on each line. An order without it, imported before this option or duplicated, uses the tax of each item that ERPNext shows on the Sales Order. The document that completes the order gets the rest of the tax. A return takes back the tax of its units. Only the **Actual** tax rows change. The shipping rows do not change. |

**TaxJar**

| Field | Meaning |
| --- | --- |
| TaxJar Tax Handling | Who calculates and who files the tax of the orders of this store. The app sets this value as the **Tax Handling** of each Sales Order, and the Delivery Notes, Sales Invoices and credit notes made from it get the same value. **Calculated and Filed Elsewhere**: the Taxjar Integration app keeps the Shopify tax and sends nothing to TaxJar. The TaxJar sync status of the invoices is **Excluded**. **Calculated Elsewhere, Filed by ERPNext**: the Taxjar Integration app keeps the Shopify tax and sends each invoice to TaxJar with it. Use it only when the store is not also connected to TaxJar, or each sale is filed two times. Empty: TaxJar calculates the tax as for a sale made in ERPNext. A change also updates the Shopify Sales Orders and drafts made before it. A submitted Delivery Note or invoice keeps its value. It needs a Taxjar Integration app with the Tax Handling field. |

### 4.5 Payments and Invoices Tab

Make Payment Entries, Document of a POS Order, Invoice Delivery Notes, Invoice Paid Orders, and Invoice and Close Old Orders. See **Shopify Payments and Invoices**.

### 4.6 Stock and Locations Tab

Move Fulfillment Orders, Sync Stock Levels and the Locations table. See **Shopify Stock Sync and Locations**.

### 4.7 Payouts Tab

Sync Payouts, the Journal Entries and their accounts. See **Shopify Payouts**.

### 4.8 Shipment Tracking Tab

| Field | Meaning |
| --- | --- |
| Send Shipment Tracking to Shopify | Every 5 minutes, the app fulfills the Shopify order of each Shipment that has a tracking number. See **Shopify Shipment Tracking**. |
| Email the Customer | On by default. Shopify sends its shipping email with the tracking links. |
| Skip Orders That A 3PL Fulfills | The app does not send tracking for, or amend, a Sales Order that has an **Extensiv Order Number**. |

## 5. Background Jobs

| Job | When it runs |
| --- | --- |
| Order sync | Every 10 minutes |
| Payment sweep | Every 30 minutes, when **Make Payment Entries** is on |
| Payout sync | Every hour, when **Sync Payouts** is on |
| Shipment tracking | Every 5 minutes, when **Send Shipment Tracking to Shopify** is on |
| Stock sync | Checked every 5 minutes. Runs after **Stock Sync Minutes**, when **Sync Stock Levels** is on |

## 6. Important Notes

- Only a System Manager changes these settings.
- Turn on one feature at a time, and check the Error Log after each one.
- Only one enabled document can send tracking for a Marketplace and Company.
