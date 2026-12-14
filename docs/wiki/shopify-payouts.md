# Shopify Payouts

## 1. Purpose

To define how the app gets the Shopify Payments payouts, and how it makes the Journal Entry that puts each payout in the bank.

## 2. Scope

This applies to the System Manager, who sets it up, and to Accounts users, who check the payouts and their Journal Entries. It is off by default.

## 3. Before You Start

- The store uses Shopify Payments.
- The access token has the `read_shopify_payments_accounts` and `read_shopify_payments_payouts` scopes.
- **Make Payment Entries** is on, so the order payments go to the clearing account. See **Shopify Payments and Invoices**.
- The accounts exist: the bank, a clearing account, and an expense account for the fees.

## 4. Procedure

Open the store in **Shopify Integration Settings**, on the **Payouts** tab.

### 4.1 Sync the Payouts

1. Tick **Sync Payouts**.
2. Enter **Payouts From**. The app gets the payouts issued on or after this date.
3. Click **Save**.

Every hour, the app gets the payouts with their charges, refunds, fees and adjustments. Each payout is one **Shopify Payout** document. Click **Sync Payouts Now** to sync at once. **Last Payout Sync** and **Payout Sync Result** show what the last sync did.

Click **Payouts** at the top of the settings to open the list.

📷 Screenshot placeholder: Payouts tab

### 4.2 Make the Journal Entries

1. Tick **Make Journal Entries for Deposited Payouts**.
2. Tick **Submit the Journal Entries** to submit them. Leave it clear to keep them as drafts for review.
3. Optional: select the **Cost Center**.
4. Select the accounts:

| Account | Gets | Needed |
| --- | --- | --- |
| Bank Account | The net payout. | Yes |
| Clearing Account | The Charges: the order payments that the payment sync put there. | Yes |
| Fees Account | The fees: the Processing fee, and the fee of each other line. | Yes |
| Refunds Account | The Refunds. | No |
| Adjustments Account | Shopify Collective and Shop Cash credits, disputes and other adjustments. | No |
| Marketplace Sales Tax Account | The marketplace sales tax that Shopify pays to the state. | No |
| Other Account | The Reserved funds and the Advances. | No |

5. Click **Save**.

An account that is not needed and is empty uses the **Clearing Account**.

When a payout is **Deposited**, the app makes a Bank Entry. Its lines are those of the payout page in Shopify. Money into the payout is a credit, money out is a debit, the net goes to the bank as a debit, and the fees are debits. The lines always balance.

### 4.3 Read a Payout

A **Shopify Payout** shows:

| Field | Meaning |
| --- | --- |
| Payout Date, Status | The date, and Scheduled, In Transit, Deposited, Failed or Canceled. |
| Net Amount | What Shopify sends to the bank. A withdrawal is taken from the bank. |
| Bank Trace ID | The reference that the bank shows for the deposit, when Shopify has one. |
| Shopify Payout Page | The link to the payout in Shopify. |
| Summary | The totals that Shopify gives. Marketplace sales tax and some credits are not among them. |
| Journal Entry, Journal Entry Error | The Journal Entry of the payout, or why it was not made. |
| Journal Entry Lines | The lines of the payout page, with their accounts. |
| Transactions | Each transaction of the payout. |

The payout sync makes and updates the payouts. Users only read them.

### 4.4 Make a Journal Entry Again

When **Journal Entry Error** shows a problem:

1. Fix the cause, for example select the missing account in the settings.
2. Open the payout.
3. Click **Make Journal Entry**. It takes the accounts from the settings again.

### 4.5 Delete a Payout

1. Cancel its Journal Entry if it is submitted.
2. Delete the payout.

A draft or cancelled Journal Entry stays, without the link to the payout.

## 5. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| No payouts come in | Check the scopes of the token, and **Payouts From**. Check the Error Log. |
| The payout has a **Journal Entry Error** | Read the error. Often the Bank, Clearing or Fees account is empty. Fix it, then click **Make Journal Entry**. |
| Cancel Journal Entry before you delete payout | The Journal Entry is submitted. Cancel it first. |
| The clearing account does not go to zero | Some orders have no Payment Entry. Check **Make Payment Entries** and the payment sweep. |

## 6. Important Notes

- Only Deposited payouts get a Journal Entry.
- Keep **Submit the Journal Entries** clear until you have checked a few drafts.
