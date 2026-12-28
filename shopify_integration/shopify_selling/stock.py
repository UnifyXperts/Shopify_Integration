"""
Push the stock of ERPNext to Shopify. Used when Sync Stock Levels is selected.

For each Shopify location in the Warehouse Locations table, the sync gets the inventory that Shopify has there.
It sets a quantity of each Item whose Item Code is the SKU to the quantity in the warehouses of that location.

Each row of the table has its own switch, its own buffer and its own choice of quantity: Actual Qty,
Projected Qty, or Actual Qty - Reserved Stock. A group warehouse counts the warehouses below it.
Several rows can share a location. Their quantities are added.

Which Shopify quantity is set depends on that choice:
- Actual Qty and Actual Qty - Reserved Stock set the on hand quantity. Shopify takes the orders that it
  holds from the on hand quantity by itself, so the available quantity stays right.
- Projected Qty sets the available quantity. Projected Qty already takes off the open Sales Orders,
  so if it went to on hand, Shopify would take the same orders off a second time.
  Shopify changes the on hand quantity by the same amount.
Rows that share a location must all use Projected Qty, or none of them.
"""

import math
import os
import uuid

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from .access_token import ShopifyTokenError
from .alerts import OrderError, report_failure
from .client import execute_graphql, shopify_session
from .locations import get_location_id

SETTINGS = "Shopify Integration Settings"
DEFAULT_QUANTITY = "Actual Qty"
PROJECTED_QUANTITY = "Projected Qty"
BIN_FIELDS = ["actual_qty", "projected_qty", "reserved_stock"]
MIN_MINUTES = 5

# nosemgrep - a fixed file name beside this module, no user input
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "stock.graphql")) as f:
    STOCK_QUERIES = f.read()


def stock_sync_job() -> None:
    """Scheduled job. Queue a stock sync for each shop that makes one and whose interval has passed."""
    for settings in frappe.get_all(
        SETTINGS, {"enabled": 1, "sync_stock": 1}, ["name", "stock_sync_minutes", "last_stock_sync"]
    ):
        if is_due(settings):
            enqueue_sync(settings.name)


@frappe.whitelist(methods=["POST"])
def sync_stock_now(settings_name: str) -> None:
    """The Sync Stock Now button. Queue a stock sync at once, without waiting for the interval."""
    frappe.has_permission(SETTINGS, "write", settings_name, throw=True)
    enabled, sync_stock = frappe.db.get_value(SETTINGS, settings_name, ["enabled", "sync_stock"])
    if not (enabled and sync_stock):
        frappe.throw(_("Select Enabled and Sync Stock Levels and save, then sync."))

    if not enqueue_sync(settings_name):
        frappe.throw(_("A stock sync of this shop is already queued or running."))


def enqueue_sync(settings_name: str):
    """Queue a stock sync. Returns None if one of this shop is already queued or running."""
    return frappe.enqueue(
        "shopify_integration.shopify_selling.stock.sync_stock",
        queue="long",
        timeout=1800,
        job_id=f"shopify_stock_sync::{settings_name}",  # one sync at a time for each shop
        deduplicate=True,
        settings_name=settings_name,
    )


def is_due(settings) -> bool:
    if not settings.last_stock_sync:
        return True
    wait = max(cint(settings.stock_sync_minutes), MIN_MINUTES)
    return now_datetime() >= add_to_date(settings.last_stock_sync, minutes=wait)


def sync_stock(settings_name: str) -> None:
    settings = frappe.get_doc(SETTINGS, settings_name)
    sync = StockSync(settings)
    sync.run()
    sync.save()


class StockSync:
    def __init__(self, settings):
        self.settings = settings
        self.locations = get_rows_by_location(settings)
        self.zero_empty = bool(cint(settings.stock_zero_empty))
        self.checked = 0
        self.set = 0
        self.skipped = 0  # Shopify items that ERPNext does not have, or that are left alone
        self.failed = 0

    def run(self) -> None:
        try:
            with shopify_session(self.settings):
                for location, rows in self.locations.items():
                    try:
                        self.sync_location(location, rows)
                    except Exception as e:  # noqa: BLE001 - reported to the user, not raised
                        self.report(e)
        except ShopifyTokenError as e:
            self.report(e)

    def report(self, error: Exception) -> None:
        self.failed += 1
        message = str(error) if isinstance(error, OrderError) else frappe.get_traceback()
        report_failure(self.settings, f"Shopify {self.settings.name}: stock not synced", message)
        frappe.db.commit()  # nosemgrep

    def sync_location(self, location: str, rows: list[dict]) -> None:
        name = get_shopify_quantity_name(rows)
        for levels in get_level_pages(location, name):
            quantities = get_quantities([level["sku"] for level in levels], rows, self.zero_empty)
            changes = []
            for level in levels:
                self.checked += 1
                quantity = quantities.get(level["sku"].lower())
                if quantity is None:
                    self.skipped += 1
                elif quantity != level["quantity"]:
                    changes.append(
                        {"inventoryItemId": level["item"], "locationId": location, "quantity": quantity}
                    )
            if changes:
                set_quantities(changes, name)
                self.set += len(changes)

    def save(self) -> None:
        frappe.db.set_value(
            SETTINGS,
            self.settings.name,
            {"last_stock_sync": now_datetime(), "stock_sync_result": self.get_text()},
            update_modified=False,
        )
        frappe.db.commit()  # nosemgrep

    def get_text(self) -> str:
        return (
            f"Stock sync: checked {self.checked} items at {len(self.locations)} locations. "
            f"Set {self.set} quantities. Skipped {self.skipped} items that ERPNext does not have "
            f"or that have no stock record. {self.failed} locations failed."
        )


def get_rows_by_location(settings) -> dict[str, list[dict]]:
    """The rows of each Shopify location: {warehouses, buffer, quantity}. Rows that do not sync stock are left out."""
    locations = {}
    for row in settings.warehouse_locations:
        if row.sync_stock and row.warehouse and row.location_id:
            locations.setdefault(get_location_id(row.location_id), []).append(
                {
                    "warehouses": get_leaf_warehouses(row.warehouse),
                    "buffer": max(0, cint(row.stock_buffer)),
                    "quantity": row.stock_quantity or DEFAULT_QUANTITY,
                }
            )
    return locations


def get_shopify_quantity_name(rows: list[dict]) -> str:
    """The Shopify quantity that the rows of a location set. Projected Qty sets available, the others on hand."""
    return "available" if rows[0]["quantity"] == PROJECTED_QUANTITY else "on_hand"


def get_leaf_warehouses(warehouse: str) -> list[str]:
    """The warehouse, or for a group warehouse the enabled warehouses below it."""
    row = frappe.db.get_value("Warehouse", warehouse, ["lft", "rgt", "is_group"], as_dict=True)
    if not row or not row.is_group:
        return [warehouse]
    return frappe.get_all(
        "Warehouse",
        {"lft": [">", row.lft], "rgt": ["<", row.rgt], "is_group": 0, "disabled": 0},
        pluck="name",
    )


def find_shared_warehouse(settings) -> str | None:
    """A warehouse that two rows count. Its stock would go to Shopify twice."""
    seen = set()
    for row in settings.warehouse_locations:
        if row.sync_stock and row.warehouse:
            for warehouse in get_leaf_warehouses(row.warehouse):
                if warehouse in seen:
                    return warehouse
                seen.add(warehouse)
    return None


def find_mixed_location(settings) -> str | None:
    """A Shopify location whose rows mix Projected Qty with another quantity. No one Shopify quantity fits them."""
    locations = {}
    for row in settings.warehouse_locations:
        if row.sync_stock and row.warehouse and row.location_id:
            projected = (row.stock_quantity or DEFAULT_QUANTITY) == PROJECTED_QUANTITY
            if locations.setdefault(get_location_id(row.location_id), projected) != projected:
                return row.location_id
    return None


def get_level_pages(location: str, name: str):
    """The inventory of the location, a page at a time: [{item, sku, quantity}].

    The quantity is the Shopify quantity of that name. Items with no SKU are left out.
    """
    after = None
    while True:
        response = execute_graphql(STOCK_QUERIES, {"id": location, "after": after}, "LocationInventory")
        data = response["data"]["location"]
        if not data:
            raise OrderError(f"Shopify has no location {location}. Check the Locations table and the scopes.")

        levels = []
        for node in data["inventoryLevels"]["nodes"]:
            quantity = next((q["quantity"] for q in node["quantities"] if q["name"] == name), None)
            if node["item"]["sku"] and quantity is not None:
                levels.append({"item": node["item"]["id"], "sku": node["item"]["sku"], "quantity": quantity})
        if levels:
            yield levels

        page = data["inventoryLevels"]["pageInfo"]
        if not page["hasNextPage"]:
            return
        after = page["endCursor"]


def get_quantities(skus: list[str], rows: list[dict], zero_empty: bool) -> dict[str, int]:
    """The whole units to send, by lower case SKU. Only for the enabled stock Items of these SKUs.

    An Item with no stock record in the warehouses is left out when zero_empty is off.
    """
    items = frappe.get_all("Item", {"name": ["in", skus], "is_stock_item": 1, "disabled": 0}, pluck="name")
    warehouses = [warehouse for row in rows for warehouse in row["warehouses"]]
    stock = {
        (bin.item_code.lower(), bin.warehouse): bin
        for bin in frappe.get_all(
            "Bin",
            {"item_code": ["in", items], "warehouse": ["in", warehouses]},
            ["item_code", "warehouse", *BIN_FIELDS],
        )
    }

    quantities = {}
    for item in items:
        key = item.lower()
        if not zero_empty and not any((key, warehouse) in stock for warehouse in warehouses):
            continue
        quantities[key] = sum(get_row_quantity(key, row, stock) for row in rows)
    return quantities


def get_row_quantity(key: str, row: dict, stock: dict) -> int:
    total = sum(
        get_bin_quantity(stock.get((key, warehouse)), row["quantity"]) for warehouse in row["warehouses"]
    )
    return max(0, math.floor(total) - row["buffer"])


def get_bin_quantity(bin, quantity: str) -> float:
    """The quantity of a Bin that the row asks for. A warehouse with no Bin has none."""
    if not bin:
        return 0
    if quantity == PROJECTED_QUANTITY:
        return bin.projected_qty
    if quantity == "Actual Qty - Reserved Stock":
        return bin.actual_qty - bin.reserved_stock
    return bin.actual_qty


def set_quantities(changes: list[dict], name: str) -> None:
    """Set the Shopify quantities of this name, on_hand or available. Setting a value again is safe,
    so a retry does no harm.

    A null changeFromQuantity tells Shopify not to compare with the current quantity.
    """
    variables = {
        "idempotencyKey": str(uuid.uuid4()),
        "input": {
            "name": name,
            "reason": "correction",
            "quantities": [{**change, "changeFromQuantity": None} for change in changes],
        },
    }
    response = execute_graphql(STOCK_QUERIES, variables, "SetQuantities")
    result = (response.get("data") or {}).get("inventorySetQuantities")
    if result is None:
        # Shopify refuses the whole call, for example when the access token lacks the write_inventory scope.
        messages = " ".join(error.get("message", "") for error in response.get("errors") or [])
        raise OrderError("Shopify did not set the stock: " + (messages or "it gave no answer."))

    if result["userErrors"]:
        raise OrderError(
            "Shopify did not set the stock: " + " ".join(e["message"] for e in result["userErrors"])
        )
