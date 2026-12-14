# Shopify Shipment Tracking

## 1. Purpose

To define how the app sends the tracking numbers of a Shipment to Shopify, so that Shopify marks the order as fulfilled and the customer gets the tracking links.

## 2. Scope

This applies to the System Manager, who turns it on, and to shipping staff, who check the result on the Shipment. It is off by default.

## 3. Before You Start

- The access token has the `read_merchant_managed_fulfillment_orders` and `write_merchant_managed_fulfillment_orders` scopes.
- Shipments are made from the Delivery Notes of Shopify orders, and get a tracking number (**AWB Number**).

## 4. Procedure

### 4.1 Turn It On

1. Open the store in **Shopify Integration Settings**, on the **Shipment Tracking** tab.
2. Tick **Send Shipment Tracking to Shopify**.
3. Clear **Email the Customer** if Shopify must not send its shipping email. It is on by default.
4. Click **Save**.

Only one enabled store can send tracking for a Marketplace and Company.

📷 Screenshot placeholder: Shipment Tracking tab

### 4.2 What Happens

Every 5 minutes, the app finds the submitted Shipments of the last 30 days that have a tracking number and were not sent. For each Shopify order of the Shipment, it fulfills the order in Shopify with the carrier, the tracking numbers and the tracking links.

A Shipment with Delivery Notes of many orders makes one fulfillment for each order.

### 4.3 Check the Result

Open the Shipment. The **Shopify Fulfillment** field shows the result:

| Status | Meaning |
| --- | --- |
| Sent | Shopify has the tracking. **Shopify Fulfillments** lists each order and its fulfillment ID. |
| Skipped | The Shipment has no Shopify order line, or no store sends tracking for its orders. |
| Failed | Shopify refused an order. A comment on the Shipment gives the reason. |

📷 Screenshot placeholder: Shopify Fulfillment field on a Shipment

### 4.4 Send Again

The job does not send a Failed or Skipped Shipment again.

1. Fix the cause in the comment.
2. On the Shipment, click **Tools → Send Tracking to Shopify**.

The orders that Shopify has already are not sent twice.

## 5. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| The Shipment stays empty | It has no tracking number, it is older than 30 days, or the store does not send tracking. |
| Failed | Read the comment on the Shipment. A missing fulfillment scope or an order that is already fulfilled in Shopify are possible causes. Fix it, then send again (4.4). |
| Skipped, but it is a Shopify order | Check that the Delivery Note links to the Sales Order of the Shopify order. |

## 6. Important Notes

- With **Email the Customer** on, each fulfillment makes Shopify email the customer. Test on a development store first.
- With **Skip Orders That A 3PL Fulfills** on, an order with an **Extensiv Order Number** gets no tracking from the app.
