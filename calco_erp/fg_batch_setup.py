from __future__ import annotations

import re
from datetime import date

import frappe
from frappe.utils import cint, cstr, getdate

from calco_erp.machine_setup import MACHINE_FIELD
from calco_erp.rm_batch_setup import ensure_batch
from calco_erp.utils.dependencies import validate_stock_entry_chain


def prepare_manufacture_stock_entry(doc, method=None):
    ensure_fg_batch_numbers(doc)
    validate_stock_entry_chain(doc, method)


def ensure_fg_batch_numbers(doc, method=None):
    if get_stock_entry_purpose(doc) != "Manufacture":
        return

    posting_date = getdate(doc.get("posting_date"))
    line_number = get_line_number(doc)
    serial_state: dict[str, int] = {}

    for row in doc.get("items", []):
        if not should_generate_fg_batch(row):
            continue

        batch_no = next_fg_batch_number(
            line_number=line_number,
            posting_date=posting_date,
            serial_state=serial_state,
        )
        row.batch_no = ensure_batch(batch_no=batch_no, item_code=row.item_code)


def get_stock_entry_purpose(doc) -> str:
    return (doc.get("stock_entry_type") or doc.get("purpose") or "").strip()


def should_generate_fg_batch(row) -> bool:
    if not row.get("is_finished_item"):
        return False
    if not row.get("item_code") or row.get("batch_no"):
        return False
    return bool(frappe.db.get_value("Item", row.item_code, "has_batch_no"))


def get_line_number(doc) -> str:
    machine = cstr(doc.get(MACHINE_FIELD)).strip()
    if not machine and doc.get("work_order"):
        machine = cstr(frappe.db.get_value("Work Order", doc.work_order, MACHINE_FIELD) or "").strip()

    line_number = extract_line_number(machine)
    if line_number:
        return line_number

    if machine and frappe.db.exists("Workstation", machine):
        description = cstr(frappe.db.get_value("Workstation", machine, "description") or "").strip()
        line_number = extract_line_number(description)
        if line_number:
            return line_number

    frappe.throw("Machine with a numeric production line is mandatory for FG batch generation.")


def extract_line_number(value: str | None) -> str:
    match = re.search(r"(\d+)", cstr(value))
    return match.group(1) if match else ""


def next_fg_batch_number(
    line_number: str,
    posting_date: date,
    serial_state: dict[str, int] | None = None,
) -> str:
    serial_state = serial_state or {}
    prefix = fg_batch_prefix(line_number=line_number, posting_date=posting_date)

    next_serial = serial_state.get(prefix)
    if next_serial is None:
        next_serial = get_next_fg_serial(prefix)

    batch_no = f"{prefix}{next_serial}"
    while frappe.db.exists("Batch", batch_no):
        next_serial += 1
        batch_no = f"{prefix}{next_serial}"

    serial_state[prefix] = next_serial + 1
    return batch_no


def fg_batch_prefix(line_number: str, posting_date: date) -> str:
    production_date = getdate(posting_date)
    return f"{cstr(line_number)}{production_date.strftime('%m%d')}{production_date.strftime('%Y')[-1]}"


def get_next_fg_serial(prefix: str) -> int:
    existing_batches = frappe.get_all(
        "Batch",
        filters={"name": ("like", f"{prefix}%")},
        pluck="name",
        limit_page_length=0,
    )
    max_serial = 0
    for batch_name in existing_batches:
        match = re.fullmatch(rf"{re.escape(prefix)}(\d+)", cstr(batch_name))
        if match:
            max_serial = max(max_serial, cint(match.group(1)))
    return max_serial + 1


def fg_batch_number_smoke_test() -> dict[str, object]:
    savepoint = "fg_batch_number_smoke_test"
    frappe.db.sql(f"SAVEPOINT {savepoint}")

    try:
        posting_date = "2025-07-28"
        machine = "Line 6"
        item_code = (
            frappe.db.get_value("Item", {"has_batch_no": 1, "disabled": 0, "item_group": "Finished Goods"}, "name")
            or frappe.db.get_value("Item", {"has_batch_no": 1, "disabled": 0}, "name")
        )
        if not item_code:
            frappe.throw("No batch-tracked finished good item is available for FG batch smoke test.")

        docs = []
        for _ in range(2):
            docs.append(
                frappe.get_doc(
                    {
                        "doctype": "Stock Entry",
                        "purpose": "Manufacture",
                        "posting_date": posting_date,
                        MACHINE_FIELD: machine,
                        "items": [
                            {
                                "item_code": item_code,
                                "qty": 1,
                                "transfer_qty": 1,
                                "basic_rate": 1,
                                "valuation_rate": 1,
                                "is_finished_item": 1,
                                "t_warehouse": frappe.db.get_value("Warehouse", {"name": ("like", "%Finished Goods%")}, "name")
                                or frappe.db.get_value("Warehouse", {}, "name"),
                            }
                        ],
                    }
                )
            )

        for doc in docs:
            ensure_fg_batch_numbers(doc)

        batches = [doc.items[0].batch_no for doc in docs]
        return {
            "posting_date": posting_date,
            "machine": machine,
            "item_code": item_code,
            "batches": batches,
            "serial_increment_ok": len(batches) == 2 and batches[0] != batches[1],
        }
    finally:
        frappe.db.sql(f"ROLLBACK TO SAVEPOINT {savepoint}")
