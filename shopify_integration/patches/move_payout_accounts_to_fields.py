"""Move the accounts of the old Payout Accounts table to the account fields of the Payouts tab.

The table had a row for each transaction type. The fields follow the lines of the payout page of Shopify.
This runs before the model sync, while the old table is still there. Running it again changes nothing.
"""

import frappe

SETTINGS = "Shopify Integration Settings"
OLD_TABLE = "Shopify Payout Account"

# Each new field, and the old rows that can give its account, the first one that has an account wins
FIELD_ROWS = {
    "payout_bank_account": ("Net Payout",),
    "payout_clearing_account": ("Charge",),
    "payout_fee_account": ("Fees",),
    "payout_refund_account": ("Refund",),
    "payout_adjustment_account": (
        "Adjustment",
        "Shopify Collective Credit",
        "Shop Cash Credit",
        "Dispute Withdrawal",
        "Other Types",
    ),
    "payout_tax_account": ("Tax Adjustment Debit",),
    "payout_other_account": ("Other Types",),
}


def execute():
    if not frappe.db.table_exists(OLD_TABLE):
        return
    rows = frappe.db.get_all(
        OLD_TABLE, {"parenttype": SETTINGS}, ["parent", "component", "account"], order_by="idx"
    )
    if not rows:
        return

    frappe.reload_doc("shopify_integration", "doctype", "shopify_integration_settings")
    accounts = {}
    for row in rows:
        if row.account:
            accounts.setdefault(row.parent, {}).setdefault(row.component, row.account)

    for name, by_component in accounts.items():
        frappe.db.set_value(SETTINGS, name, get_field_values(by_component), update_modified=False)


def get_field_values(by_component: dict[str, str]) -> dict[str, str | None]:
    """The account fields from the accounts of the old rows. An account equal to the Clearing account is left
    empty, because an empty field uses the Clearing account."""
    clearing = by_component.get("Charge")
    values = {}
    for field, components in FIELD_ROWS.items():
        account = next((by_component[c] for c in components if c in by_component), None)
        values[field] = account if account != clearing else None
    values["payout_clearing_account"] = clearing
    return values
