from __future__ import annotations

from dataclasses import dataclass

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, flt, getdate, nowdate


SEASON_FIELD_MAP = {
    "Low": "daily_avg_low",
    "Normal": "daily_avg_normal",
    "Peak": "daily_avg_peak",
}


@dataclass
class StockSnapshot:
    inward_qty: float = 0.0
    outward_qty: float = 0.0
    net_qty: float = 0.0


def get_stock_snapshot(item_code: str) -> StockSnapshot:
    if not item_code:
        return StockSnapshot()

    row = frappe.db.sql(
        """
        select
            round(sum(case when actual_qty > 0 then actual_qty else 0 end), 3) as inward_qty,
            round(sum(case when actual_qty < 0 then abs(actual_qty) else 0 end), 3) as outward_qty,
            round(sum(actual_qty), 3) as net_qty
        from `tabStock Ledger Entry`
        where is_cancelled = 0
          and item_code = %(item_code)s
        """,
        {"item_code": item_code},
        as_dict=True,
    )[0]

    return StockSnapshot(
        inward_qty=flt(row.inward_qty),
        outward_qty=flt(row.outward_qty),
        net_qty=flt(row.net_qty),
    )


def get_default_company() -> str:
    company = frappe.defaults.get_global_default("company") or frappe.db.get_single_value(
        "Global Defaults", "default_company"
    )
    if company:
        return company

    company = frappe.db.get_value("Company", {}, "name")
    if company:
        return company

    frappe.throw("No default Company found. Please set a default Company before creating Material Requests.")


def find_duplicate_material_request(item_code: str, transaction_date) -> str | None:
    existing = frappe.db.sql(
        """
        select mr.name
        from `tabMaterial Request` mr
        inner join `tabMaterial Request Item` mri on mri.parent = mr.name
        where mr.docstatus < 2
          and mr.material_request_type = 'Purchase'
          and mr.transaction_date = %(transaction_date)s
          and mri.item_code = %(item_code)s
        order by mr.creation desc
        limit 1
        """,
        {"transaction_date": transaction_date, "item_code": item_code},
        as_dict=True,
    )
    return existing[0].name if existing else None


class RMInventory(Document):
    def validate(self):
        self.sync_item_metadata()
        self.refresh_inventory_metrics()

    def sync_item_metadata(self):
        if not self.item_code:
            return

        item = frappe.db.get_value(
            "Item",
            self.item_code,
            ["item_name", "item_group", "description", "stock_uom"],
            as_dict=True,
        )
        if not item:
            frappe.throw(f"Item {self.item_code} was not found.")

        self.item_name = item.item_name
        self.category = item.item_group
        if not self.item_details:
            self.item_details = item.description
        self.uom = item.stock_uom

    def refresh_inventory_metrics(self):
        self.lead_time = flt(self.lead_time or 5)
        self.safety_factor = flt(self.safety_factor or 1)
        self.transit_quantity = flt(self.transit_quantity)
        self.opening_stock_qty = flt(self.opening_stock_qty)

        season_field = SEASON_FIELD_MAP.get(self.current_season or "Normal", "daily_avg_normal")
        seasonal_daily_avg = flt(self.get(season_field))
        self.max_level = flt(seasonal_daily_avg * self.lead_time * self.safety_factor)

        snapshot = get_stock_snapshot(self.item_code)
        self.total_inward_qty = snapshot.inward_qty
        self.total_outward_qty = snapshot.outward_qty
        self.total_available_qty = flt(self.opening_stock_qty + snapshot.net_qty)
        effective_stock = flt(self.total_available_qty) + flt(self.transit_quantity)
        self.shortage_qty = max(flt(self.max_level) - effective_stock, 0)
        self.material_request_required = int(self.shortage_qty > 0)

        if self.last_material_request and not frappe.db.exists("Material Request", self.last_material_request):
            self.last_material_request = ""


def get_plan_snapshot(doc: RMInventory) -> dict[str, float | int]:
    doc.sync_item_metadata()
    doc.refresh_inventory_metrics()
    effective_stock = flt(doc.total_available_qty) + flt(doc.transit_quantity)
    return {
        "max_level": flt(doc.max_level),
        "total_inward_qty": flt(doc.total_inward_qty),
        "total_outward_qty": flt(doc.total_outward_qty),
        "total_available_qty": flt(doc.total_available_qty),
        "effective_stock": effective_stock,
        "transit_quantity": flt(doc.transit_quantity),
        "shortage_qty": flt(doc.shortage_qty),
        "material_request_required": int(doc.material_request_required),
    }


@frappe.whitelist()
def refresh_plan_snapshot(docname: str | None = None, doc: str | dict | None = None) -> dict[str, float | int]:
    if doc is not None:
        parsed_doc = frappe.parse_json(doc)
        return get_plan_snapshot(frappe.get_doc(parsed_doc))

    if not docname:
        frappe.throw("RM Inventory document name is required.")

    saved_doc = frappe.get_doc("RM Inventory", docname)
    snapshot = get_plan_snapshot(saved_doc)
    saved_doc.save(ignore_permissions=True)
    return snapshot


@frappe.whitelist()
def get_item_stock_snapshot(item_code: str) -> dict[str, float]:
    snapshot = get_stock_snapshot(item_code)
    return {
        "inward_qty": snapshot.inward_qty,
        "outward_qty": snapshot.outward_qty,
        "net_qty": snapshot.net_qty,
    }


@frappe.whitelist()
def create_material_request(docname: str) -> dict[str, object]:
    doc = frappe.get_doc("RM Inventory", docname)
    get_plan_snapshot(doc)

    if not doc.item_code:
        frappe.throw("Item Code is required before creating a Material Request.")

    if flt(doc.shortage_qty) <= 0:
        frappe.throw("Material Request is not required because Total Available Quantity is not below Max Level.")

    transaction_date = getdate(nowdate())
    existing_mr = find_duplicate_material_request(doc.item_code, transaction_date)
    if existing_mr:
        doc.last_material_request = existing_mr
        doc.save(ignore_permissions=True)
        return {
            "name": existing_mr,
            "already_exists": True,
        }

    company = get_default_company()
    schedule_date = add_days(transaction_date, int(flt(doc.lead_time or 0)))
    mr = frappe.get_doc(
        {
            "doctype": "Material Request",
            "material_request_type": "Purchase",
            "company": company,
            "transaction_date": transaction_date,
            "schedule_date": schedule_date,
            "items": [
                {
                    "item_code": doc.item_code,
                    "item_name": doc.item_name,
                    "description": doc.item_details,
                    "uom": doc.uom,
                    "stock_uom": doc.uom,
                    "schedule_date": schedule_date,
                    "qty": flt(doc.shortage_qty),
                }
            ],
        }
    )
    mr.insert(ignore_permissions=True)

    doc.last_material_request = mr.name
    doc.save(ignore_permissions=True)

    return {
        "name": mr.name,
        "already_exists": False,
        "required_qty": flt(doc.shortage_qty),
        "schedule_date": str(schedule_date),
    }
