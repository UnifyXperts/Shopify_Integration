"""
The Journal Entry of a Deposited payout. Used when Make Journal Entries for Deposited Payouts is selected.

The lines are those of the payout page of Shopify. Each transaction type belongs to one line: Charges,
Refunds, Marketplace sales tax, Reserved funds, Advances, or Adjustments for the rest, such as Shopify
Collective credits, Shop Cash credits and disputes. The fees are on lines of their own: Processing fee for
the fees of charges and refunds, and a fee line for each other line, such as Adjustments fee.

The settings give an account for each line. An optional account that is empty uses the Clearing account.
The side comes from the amount: money into the payout is a credit, money out is a debit, the net goes to the
bank as a debit and the fees are debits. The amounts less the fees are the net, so the lines balance.
"""

import frappe
from frappe import _
from frappe.utils import flt

from .alerts import OrderError

SETTINGS = "Shopify Integration Settings"
PAYOUT = "Shopify Payout"
DEPOSITED = "Deposited"

CHARGES = "Charges"
REFUNDS = "Refunds"
ADJUSTMENTS = "Adjustments"
TAX = "Marketplace sales tax"
RESERVED = "Reserved funds"
ADVANCES = "Advances"

# The account field of each line. The optional ones use the Clearing account when they are empty.
LINE_ACCOUNTS = {
    CHARGES: "payout_clearing_account",
    REFUNDS: "payout_refund_account",
    ADJUSTMENTS: "payout_adjustment_account",
    TAX: "payout_tax_account",
    RESERVED: "payout_other_account",
    ADVANCES: "payout_other_account",
}
NEEDED_ACCOUNTS = ("payout_bank_account", "payout_clearing_account", "payout_fee_account")
OPTIONAL_ACCOUNTS = (
    "payout_refund_account",
    "payout_adjustment_account",
    "payout_tax_account",
    "payout_other_account",
)


def get_line_name(transaction_type: str | None) -> str:
    """The line of the payout page that a transaction type is on, from the type as the Type column shows it."""
    code = (transaction_type or "").upper().replace(" ", "_")
    if code == "CHARGE":
        return CHARGES
    if code.startswith("REFUND"):
        return REFUNDS
    if code.startswith("TAX_ADJUSTMENT"):
        return TAX
    if code.startswith("RESERVED_FUNDS"):
        return RESERVED
    if code.startswith("ADVANCE"):
        return ADVANCES
    return ADJUSTMENTS  # Shopify counts every other type, disputes too, as an adjustment


def get_fee_line_name(line: str) -> str:
    return "Processing fee" if line in (CHARGES, REFUNDS) else f"{line} fee"


@frappe.whitelist(methods=["POST"])
def make_journal_entry_now(payout: str) -> str:
    """The Make Journal Entry button of a payout. Takes the accounts from the settings again."""
    frappe.has_permission("Journal Entry", "create", throw=True)
    doc = frappe.get_doc(PAYOUT, payout)
    doc.check_permission("read")
    if doc.status != DEPOSITED:
        frappe.throw(
            _("Payout {0} is {1}. Only a Deposited payout gets a Journal Entry.").format(doc.name, doc.status)
        )
    if doc.journal_entry and frappe.db.get_value("Journal Entry", doc.journal_entry, "docstatus") != 2:
        frappe.throw(_("Payout {0} has Journal Entry {1}.").format(doc.name, doc.journal_entry))
    settings = frappe.get_doc(SETTINGS, doc.shop)
    if not settings.make_payout_journal_entries:
        frappe.throw(
            _("Select Make Journal Entries for Deposited Payouts in the settings of {0}.").format(doc.shop)
        )
    try:
        return make_journal_entry(settings, doc)
    except OrderError as e:
        frappe.throw(str(e), title=_("Journal Entry Not Made"))


def on_journal_entry_trash(entry, method=None) -> None:
    """A deleted Journal Entry leaves its payout. The payout and the entry link to each other, so the link
    of the payout must go first. The next payout sync makes a new entry with the accounts of the settings."""
    if entry.get("shopify_payout"):
        frappe.db.set_value(
            PAYOUT,
            {"name": entry.shopify_payout, "journal_entry": entry.name},
            {"journal_entry": None, "journal_entry_error": None},
            update_modified=False,
        )


def set_journal_lines(settings, doc) -> None:
    """Fill the Journal Entry Lines of the payout from the settings, unless it has a Journal Entry."""
    if doc.journal_entry and frappe.db.get_value("Journal Entry", doc.journal_entry, "docstatus") != 2:
        return
    doc.set("journal_lines", get_journal_lines(settings, doc) if settings.make_payout_journal_entries else [])


def get_journal_lines(settings, doc) -> list[dict]:
    """The bank line, a line for each line of the payout page, then the fee lines. Lines of zero are left out."""
    amounts, fees = get_line_totals(doc)
    lines = [make_line("Net Payout", settings.payout_bank_account, flt(doc.net_amount), into_payout=False)]
    for name, amount in amounts.items():
        lines.append(make_line(name, get_account(settings, LINE_ACCOUNTS[name]), amount, into_payout=True))
    for name, amount in fees.items():
        lines.append(make_line(name, settings.payout_fee_account, amount, into_payout=False))
    return [line for line in lines if line["debit"] or line["credit"]]


def get_line_totals(doc) -> tuple[dict[str, float], dict[str, float]]:
    """The amounts and the fees of the transactions, added up by the line of the payout page."""
    amounts, fees = {}, {}
    for row in doc.transactions:
        name = get_line_name(row.type)
        amounts[name] = amounts.get(name, 0) + flt(row.amount)
        fee_name = get_fee_line_name(name)
        fees[fee_name] = fees.get(fee_name, 0) + flt(row.fee)
    return amounts, fees


def make_line(name: str, account: str | None, amount: float, into_payout: bool) -> dict:
    """A positive amount into the payout is a credit. The net and the fees are the other way round."""
    amount = flt(amount, 2)
    credit = amount > 0 if into_payout else amount < 0
    return {
        "component": name,
        "account": account,
        "debit": 0 if credit else abs(amount),
        "credit": abs(amount) if credit else 0,
    }


def get_account(settings, field: str) -> str | None:
    return settings.get(field) or settings.payout_clearing_account


def make_journal_entry(settings, doc) -> str:
    """Make the Journal Entry of the payout and link the two. Raises OrderError with what to fix."""
    set_journal_lines(settings, doc)
    check_lines(doc)
    check_currency(settings, doc)

    entry = frappe.get_doc(
        {
            "doctype": "Journal Entry",
            "voucher_type": "Bank Entry",
            "company": settings.company,
            "posting_date": doc.issued_at,
            "cheque_no": doc.payout_id,
            "cheque_date": doc.issued_at,
            "shopify_payout": doc.name,
            "user_remark": f"Shopify payout {doc.payout_id} of {doc.shop}, {doc.transaction_type}, {doc.status}",
            "accounts": [
                {
                    "account": line.account,
                    "debit_in_account_currency": line.debit,
                    "credit_in_account_currency": line.credit,
                    "cost_center": settings.payout_cost_center,
                    "user_remark": line.component,
                }
                for line in doc.journal_lines
            ],
        }
    )
    entry.flags.ignore_permissions = True  # made by the sync, which has no user
    entry.insert()
    if settings.submit_payout_journal_entries:
        entry.submit()

    doc.journal_entry = entry.name
    doc.journal_entry_error = None
    doc.flags.ignore_permissions = True
    doc.save()
    return entry.name


def check_lines(doc) -> None:
    missing = [line.component for line in doc.journal_lines if not line.account]
    if missing:
        raise OrderError(
            f"Payout {doc.payout_id}: set the Bank, Clearing and Fees accounts on the Payouts tab of the "
            f"settings. No account for: {', '.join(missing)}."
        )
    debit = flt(sum(line.debit for line in doc.journal_lines), 2)
    credit = flt(sum(line.credit for line in doc.journal_lines), 2)
    if debit != credit:
        # The transactions do not add up to the net: Shopify gave a payout that is not complete.
        raise OrderError(
            f"Payout {doc.payout_id}: the transactions do not add up to the net. Debits {debit}, credits "
            f"{credit}. Compare the payout with the payout page of Shopify."
        )


def check_currency(settings, doc) -> None:
    company_currency = frappe.get_cached_value("Company", settings.company, "default_currency")
    if doc.currency != company_currency:
        raise OrderError(
            f"Payout {doc.payout_id} is in {doc.currency}, but company {settings.company} uses "
            f"{company_currency}. Make its Journal Entry by hand."
        )


def validate_settings(settings) -> None:
    """Checks of the Payouts tab, run when the settings are saved."""
    if not settings.make_payout_journal_entries:
        return
    if not settings.sync_payouts:
        frappe.throw(_("Make Journal Entries for Deposited Payouts needs Sync Payouts."))

    meta = frappe.get_meta(SETTINGS)
    missing = [meta.get_label(field) for field in NEEDED_ACCOUNTS if not settings.get(field)]
    if missing:
        frappe.throw(_("Set the {0} on the Payouts tab.").format(", ".join(missing)))
    for field in NEEDED_ACCOUNTS + OPTIONAL_ACCOUNTS:
        check_account(settings.company, meta.get_label(field), settings.get(field))


def check_account(company: str, label: str, account: str | None) -> None:
    if not account:
        return
    row = frappe.db.get_value("Account", account, ["company", "is_group"], as_dict=True)
    if not row or row.company != company or row.is_group:
        frappe.throw(_("{0}: {1} must be a ledger account of company {2}.").format(label, account, company))
