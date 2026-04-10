import frappe
from frappe import _


RM_RELEASED = "Released"
FINAL_QC_RELEASED = "Released"
DISPATCH_CLEARED = "Cleared"
MATERIAL_READY = "Ready"
REWORK_WAREHOUSE_PREFIX = "Rework"


def get_submitted_value(doctype, filters, fieldname="name"):
    return frappe.db.get_value(doctype, {**filters, "docstatus": 1}, fieldname)


def get_rm_release_note(item_code, batch_no):
    return get_submitted_value(
        "RM Release Note",
        {
            "item_code": item_code,
            "batch_no": batch_no,
            "status": RM_RELEASED,
        },
    )


def get_material_readiness_check(work_order):
    return get_submitted_value(
        "Material Readiness Check",
        {"work_order": work_order, "status": MATERIAL_READY},
    )


def get_final_qc_release(item_code, batch_no):
    return get_submitted_value(
        "Final QC Release",
        {
            "item_code": item_code,
            "batch_no": batch_no,
            "status": FINAL_QC_RELEASED,
        },
    )


def get_dispatch_clearance(delivery_note, item_code, batch_no):
    return get_submitted_value(
        "Dispatch Clearance",
        {
            "delivery_note": delivery_note,
            "item_code": item_code,
            "batch_no": batch_no,
            "status": DISPATCH_CLEARED,
        },
    )


def validate_work_order_material_readiness(doc, method=None):
    if not doc.get("bom_no"):
        return

    readiness_check = get_material_readiness_check(doc.name)
    if not readiness_check:
        frappe.throw(
            _("Submit a Material Readiness Check with status Ready before submitting Work Order {0}.").format(
                doc.name
            )
        )


def validate_stock_entry_chain(doc, method=None):
    purpose = doc.get("purpose")
    if purpose not in (
        "Material Transfer for Manufacture",
        "Material Consumption for Manufacture",
        "Manufacture",
    ):
        return

    if doc.get("work_order") and not get_material_readiness_check(doc.work_order):
        frappe.throw(
            _("A submitted Material Readiness Check is required before processing Stock Entry {0}.").format(
                doc.name or _("New")
            )
        )

    for row in doc.get("items", []):
        if row.get("is_finished_item"):
            continue

        if not row.get("item_code") or not row.get("s_warehouse"):
            continue

        source_warehouse = (row.get("s_warehouse") or "").strip()
        item_group = (frappe.db.get_value("Item", row.item_code, "item_group") or "").strip()
        if source_warehouse.startswith(REWORK_WAREHOUSE_PREFIX) and item_group == "Finished Goods":
            continue

        batch_no = row.get("batch_no")
        if not batch_no:
            item_has_batch = frappe.db.get_value("Item", row.item_code, "has_batch_no")
            if item_has_batch:
                frappe.throw(
                    _("Batch No is mandatory for item {0} in Stock Entry {1}.").format(
                        row.item_code, doc.name or _("New")
                    )
                )
            continue

        if not get_rm_release_note(row.item_code, batch_no):
            frappe.throw(
                _("Released RM batch is missing for item {0}, batch {1}.").format(
                    row.item_code, batch_no
                )
            )


def validate_delivery_note_chain(doc, method=None):
    for row in doc.get("items", []):
        if not row.get("item_code") or not row.get("batch_no"):
            continue

        if not get_final_qc_release(row.item_code, row.batch_no):
            frappe.throw(
                _("Final QC Release must be submitted for item {0}, batch {1} before dispatch.").format(
                    row.item_code, row.batch_no
                )
            )

        if not get_dispatch_clearance(doc.name, row.item_code, row.batch_no):
            frappe.throw(
                _("Dispatch Clearance must be submitted for Delivery Note {0}, item {1}, batch {2}.").format(
                    doc.name, row.item_code, row.batch_no
                )
            )
