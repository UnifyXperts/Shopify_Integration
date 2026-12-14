# Shopify Shipping Methods

## 1. Purpose

To define what each Shopify delivery method means in ERPNext: the Ship Via text that tells the shipping team how to ship.

## 2. Scope

This applies to the System Manager and the shipping lead. Add a row when the store gets a new delivery method.

## 3. Before You Start

- You know the delivery methods of the Shopify checkout, for example `FedEx Ground®` or `FREE SHIPPING - Over $74`.

## 4. Open the List

Open the store in **Shopify Integration Settings**, and click **Shipping Methods**. Or search for "Shopify Shipping Method".

📷 Screenshot placeholder: Shopify Shipping Method list

## 5. Procedure

### 5.1 Add a Shipping Method

1. Click **Add Shopify Shipping Method**.
2. Enter the **Shopify Delivery Method**, as the customer sees it at checkout. The case, the `®` sign and extra spaces do not matter.
3. Optional: select the **Ship-to Country**. Leave it empty for all countries.
4. Enter **Ship Via**, the text for the shipping team. For example, `FedEx Ground` or `Local Pickup`.
5. Make sure **Enabled** is ticked.
6. Click **Save**.

| Field | Meaning |
| --- | --- |
| Shopify Delivery Method | The name that the customer chose at the Shopify checkout. |
| Ship-to Country | A row with the country of the order comes before a row without a country. Use it for a name that means different things in different countries, such as `Worldwide`. |
| Ship Via | The text on the Sales Order, the Delivery Note and the Shipment. It tells the team how to ship, for example `Local Pickup` or `Customer Account LTL Shipment`. It is mandatory. |
| Enabled | A cleared row is not used. |

### 5.2 Import Many Methods

Use **Data Import** on the **Shopify Shipping Method** doctype to fill the list from a spreadsheet.

## 6. What Happens to an Order

The app saves the delivery method of each order as **Shopify Delivery Method** on the Sales Order. It finds the row of that method and sets **Ship Via**.

With **Require Shipping Method Mapping** ticked (the default), an order whose delivery method has no enabled row is not imported. The sync reports it in the Error Log and by email. Add the row, and the next sync imports the order. An order without a delivery method, such as a Shopify POS sale, is always imported.

When the option is cleared, the order is imported with the delivery method text only.
