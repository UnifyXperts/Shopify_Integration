# Shopify Stock Sync and Locations

## 1. Purpose

To define how to send the stock of ERPNext to Shopify, and how to send each order to the Shopify location of its warehouse.

## 2. Scope

This applies to the System Manager and the stock lead. Both features are off by default.

- **Sync Stock Levels** sets the quantities in Shopify from the stock in ERPNext.
- **Move Fulfillment Orders** moves the fulfillment order of each Shopify order to the location of the warehouse that ships it.

## 3. Before You Start

- Each Shopify product has a SKU that is the Item Code of an Item.
- The access token has the scopes in **Connect a Shopify Store**, section 3.
- Test on a Shopify development store first. The stock sync writes quantities to Shopify.

## 4. Procedure

Open the store in **Shopify Integration Settings**, on the **Stock and Locations** tab.

### 4.1 Fill the Locations Table

1. Tick **Sync Stock Levels**, or **Move Fulfillment Orders**, or both. The **Locations** table shows.
2. Click **Save**.
3. Click **Get Shopify Locations**. The app adds a row for each active Shopify location, and fills in the location names.
4. Select the **Warehouse** of each row.
5. Remove the rows that you do not use.
6. Click **Save**.

| Column | Meaning |
| --- | --- |
| Warehouse | The ERPNext warehouse of the location. A group warehouse includes the warehouses below it. |
| Shopify Location ID | The ID of the location. **Get Shopify Locations** fills it. It is also the number at the end of the location address in Shopify. |
| Shopify Location | The name of the location in Shopify. |
| Sync Stock | Include this warehouse in the stock sync. Off until you tick it. |
| Stock Quantity | The number that Shopify gets. See 4.2. |
| Stock Buffer | Units to keep back from Shopify. Shopify gets the stock minus this number, but not less than 0. |

📷 Screenshot placeholder: Locations table

### 4.2 Sync Stock Levels

1. Tick **Sync Stock** on each row to send.
2. Select the **Stock Quantity** of each row:

| Stock Quantity | What Shopify gets |
| --- | --- |
| Actual Qty | The stock in the warehouse, as the on hand quantity. |
| Actual Qty - Reserved Stock | The stock less what Stock Reservation Entries hold, as the on hand quantity. |
| Projected Qty | The stock plus the receipts due, less the orders due, as the available quantity. |

3. Set **Stock Sync Minutes**: the least wait between two syncs. The default is 30. The minimum is 5.
4. **Set Items With No Stock to Zero** is on by default. When cleared, an Item with no stock keeps its quantity in Shopify.
5. Click **Save**.

The rows that share a Shopify location must all use **Projected Qty**, or none of them.

Click **Sync Stock Now** to sync at once. Save the changes first. **Last Stock Sync** and **Stock Sync Result** show what the last sync did.

### 4.3 Move Fulfillment Orders

1. Tick **Move Fulfillment Orders**.
2. Fill the **Locations** table (see 4.1).
3. Click **Save**.

When a Sales Order of a Shopify order is submitted, the app moves the Shopify fulfillment order to the location of the item warehouse. The order then shows at the right location in Shopify.

## 5. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| Get Shopify Locations fails | The token has no `read_locations` scope. Add it in the Shopify app. |
| A product does not change in Shopify | Its SKU is not an Item Code, or its warehouse row does not have **Sync Stock** ticked. |
| The quantity in Shopify is lower than the stock | Check the **Stock Buffer** and the **Stock Quantity** of the row. |
| The fulfillment order is not moved | The warehouse of the item has no row in **Locations**. Add it. |

## 6. Important Notes

- The stock sync changes Shopify. Check the first result on a few products before you sync all of them.
- A new warehouse needs a row and a tick in **Sync Stock** before it counts.
