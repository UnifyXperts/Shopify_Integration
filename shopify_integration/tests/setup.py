"""Test site setup. The tests use the company, the warehouses and the accounts that the development site has."""

import frappe
from frappe.utils import getdate, today

from shopify_integration.tests.fixtures import COMPANY, MARKETPLACE

BACKLOG_WAREHOUSE = "Backlog"
TAX_ACCOUNT = "Shopify Test Sales Tax"
BANK_ACCOUNT = "Shopify Test Bank"
PAYMENT_TERM = "Payment Due 30 Days From Receipt"


def before_tests():
    """Run by `bench run-tests`. A fresh CI site has no company, so this makes what the tests look for.

    Each step does nothing when its record exists, so the development site is left as it is.
    """
    make_company()
    make_marketplace()
    make_backlog_warehouse()
    make_tax_account()
    make_bank_account()
    enable_serial_numbers()
    make_payment_term()
    frappe.db.commit()  # nosemgrep - the tests roll back to this state


def make_company() -> None:
    """Finish the setup wizard. It makes the company with its warehouses, accounts, groups and price lists.

    A site that is set up already skips the wizard, so it gets only the company.
    """
    if frappe.db.exists("Company", COMPANY):
        return
    if frappe.is_setup_complete():
        make_company_record()
        return

    from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

    year = getdate(today()).year
    setup_complete(
        {
            "language": "English",
            "email": "test@example.com",
            "full_name": "Test User",
            "password": "test",
            "country": "United States",
            "timezone": "America/New_York",
            "currency": "USD",
            "company_name": COMPANY,
            "company_abbr": "TSC",
            "chart_of_accounts": "Standard with Numbers",
            "fy_start_date": f"{year}-01-01",
            "fy_end_date": f"{year}-12-31",
            "domain": "Manufacturing",
        }
    )


def make_company_record() -> None:
    """The company makes its chart of accounts and its default warehouses when it is inserted."""
    frappe.get_doc(
        doctype="Company",
        company_name=COMPANY,
        abbr="TSC",
        default_currency="USD",
        country="United States",
        create_chart_of_accounts_based_on="Standard Template",
        chart_of_accounts="Standard with Numbers",
    ).insert(ignore_permissions=True)


def make_marketplace() -> None:
    if not frappe.db.exists("Marketplace", MARKETPLACE):
        frappe.get_doc(doctype="Marketplace", marketplace=MARKETPLACE).insert(ignore_permissions=True)


def make_backlog_warehouse() -> None:
    filters = {"company": COMPANY, "is_group": 0, "name": ["like", f"{BACKLOG_WAREHOUSE}%"]}
    if not frappe.db.exists("Warehouse", filters):
        frappe.get_doc(doctype="Warehouse", warehouse_name=BACKLOG_WAREHOUSE, company=COMPANY).insert(
            ignore_permissions=True
        )


def make_tax_account() -> None:
    """The standard chart has the Cash and Chargeable accounts. It may have no ledger of the type Tax."""
    if frappe.db.exists("Account", {"company": COMPANY, "is_group": 0, "disabled": 0, "account_type": "Tax"}):
        return

    parent = frappe.db.get_value(
        "Account", {"company": COMPANY, "is_group": 1, "account_type": "Tax"}
    ) or frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"})
    frappe.get_doc(
        doctype="Account",
        account_name=TAX_ACCOUNT,
        company=COMPANY,
        parent_account=parent,
        account_type="Tax",
    ).insert(ignore_permissions=True)


def make_bank_account() -> None:
    """The payout Journal Entry tests need a ledger of the type Bank. A new chart has only the group."""
    if frappe.db.exists(
        "Account", {"company": COMPANY, "is_group": 0, "disabled": 0, "account_type": "Bank"}
    ):
        return

    parent = frappe.db.get_value(
        "Account", {"company": COMPANY, "is_group": 1, "account_type": "Bank"}
    ) or frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "root_type": "Asset"})
    frappe.get_doc(
        doctype="Account",
        account_name=BANK_ACCOUNT,
        company=COMPANY,
        parent_account=parent,
        account_type="Bank",
    ).insert(ignore_permissions=True)


def enable_serial_numbers() -> None:
    """The POS tests use items with serial numbers. A new site has them off in Stock Settings."""
    frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)


def make_payment_term() -> None:
    """The payment term that the test orders name. Shopify uses this name."""
    if not frappe.db.exists("Payment Term", PAYMENT_TERM):
        frappe.get_doc(
            doctype="Payment Term",
            payment_term_name=PAYMENT_TERM,
            due_date_based_on="Day(s) after invoice date",
            credit_days=30,
            invoice_portion=100,
        ).insert(ignore_permissions=True)
