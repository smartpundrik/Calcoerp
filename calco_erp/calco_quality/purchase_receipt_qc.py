from __future__ import annotations

import frappe
from frappe.utils import cint, flt


ITEM_RM_QC_FLAG_FIELD = "custom_enable_rm_qc"
PR_ITEM_QC_STATUS_FIELD = "custom_qc_status"
PENDING_STATUS = "Pending"
IN_PROGRESS_STATUS = "In Progress"
COMPLETED_STATUS = "Completed"
QC_NOTIFICATION_ROLES = ("Quality Manager", "QC User", "Quality User")
DEFAULT_RM_TEMPLATE = "Calco Incoming RM QC"


def handle_purchase_receipt_submit(doc, method=None):
    if doc.doctype != "Purchase Receipt" or cint(doc.docstatus) != 1 or cint(doc.get("is_return")):
        return

    created_inspections = []

    for row in doc.get("items", []):
        if not row.get("item_code"):
            continue

        item_qc_config = get_item_qc_config(row.item_code)
        if not item_qc_config.required:
            continue

        inspection = ensure_purchase_receipt_quality_inspection(doc, row, item_qc_config)
        if inspection:
            created_inspections.append(inspection)

    sync_purchase_receipt_qc_statuses(doc.name)

    if created_inspections:
        notify_qc_users(doc, created_inspections)


def ensure_purchase_receipt_quality_inspection(doc, row, item_qc_config):
    existing = get_matching_quality_inspections(doc.name, row.item_code, row.get("batch_no"))
    if existing:
        return None

    inspection = frappe.get_doc(
        {
            "doctype": "Quality Inspection",
            "inspection_type": "Incoming",
            "reference_type": "Purchase Receipt",
            "reference_name": doc.name,
            "item_code": row.item_code,
            "batch_no": row.get("batch_no"),
            "sample_size": get_row_sample_size(row),
            "quality_inspection_template": item_qc_config.template,
            "report_date": doc.get("posting_date"),
            "status": get_initial_quality_inspection_status(),
        }
    )
    inspection.insert(ignore_permissions=True)
    return inspection


def get_item_qc_config(item_code):
    if not item_code:
        return frappe._dict(required=False, template="")

    fields = ["inspection_required_before_purchase", "quality_inspection_template"]
    if doctype_has_field("Item", ITEM_RM_QC_FLAG_FIELD):
        fields.append(ITEM_RM_QC_FLAG_FIELD)

    item_details = frappe.db.get_value("Item", item_code, fields, as_dict=True) or {}
    required = cint(item_details.get("inspection_required_before_purchase"))
    required = required or cint(item_details.get(ITEM_RM_QC_FLAG_FIELD))

    template = (item_details.get("quality_inspection_template") or "").strip()
    if not template:
        template = get_rm_testing_standard_template(item_code)
    if not template and frappe.db.exists("Quality Inspection Template", DEFAULT_RM_TEMPLATE):
        template = DEFAULT_RM_TEMPLATE

    return frappe._dict(required=bool(required), template=template)


def get_rm_testing_standard_template(item_code):
    if not frappe.db.exists("DocType", "RM Testing Standard"):
        return ""

    rows = frappe.get_all(
        "RM Testing Standard",
        filters={"rm_item": item_code, "is_active": 1},
        fields=["quality_inspection_template"],
        order_by="modified desc",
        limit_page_length=1,
    )
    if not rows:
        return ""

    return (rows[0].get("quality_inspection_template") or "").strip()


def get_row_sample_size(row):
    return flt(row.get("received_qty") or row.get("qty") or 0) or 1


def get_initial_quality_inspection_status():
    status_field = frappe.get_meta("Quality Inspection").get_field("status")
    if not status_field:
        return "Draft"

    options = {entry.strip() for entry in (status_field.options or "").splitlines() if entry.strip()}
    if not options or "Draft" in options:
        return "Draft"

    return ""


def get_matching_quality_inspections(purchase_receipt, item_code, batch_no):
    return frappe.db.sql(
        """
        select
            qi.name,
            qi.docstatus,
            qi.status,
            qi.custom_overall_result
        from `tabQuality Inspection` qi
        where qi.docstatus < 2
          and qi.inspection_type = 'Incoming'
          and qi.reference_type = 'Purchase Receipt'
          and qi.reference_name = %(purchase_receipt)s
          and qi.item_code = %(item_code)s
          and ifnull(qi.batch_no, '') = %(batch_no)s
        order by qi.docstatus desc, qi.modified desc, qi.name desc
        """,
        {
            "purchase_receipt": purchase_receipt,
            "item_code": item_code,
            "batch_no": batch_no or "",
        },
        as_dict=True,
    )


def sync_purchase_receipt_qc_statuses(purchase_receipt):
    if not purchase_receipt or not doctype_has_field("Purchase Receipt Item", PR_ITEM_QC_STATUS_FIELD):
        return

    rows = frappe.get_all(
        "Purchase Receipt Item",
        filters={"parent": purchase_receipt, "parenttype": "Purchase Receipt"},
        fields=["name", "item_code", "batch_no"],
        order_by="idx asc",
        limit_page_length=0,
    )

    qc_config_cache = {}
    status_cache = {}

    for row in rows:
        if not row.item_code:
            continue

        if row.item_code not in qc_config_cache:
            qc_config_cache[row.item_code] = get_item_qc_config(row.item_code)
        item_qc_config = qc_config_cache[row.item_code]

        cache_key = (row.item_code, row.batch_no or "")
        if cache_key not in status_cache:
            inspections = get_matching_quality_inspections(purchase_receipt, row.item_code, row.batch_no)
            status_cache[cache_key] = derive_purchase_receipt_qc_status(item_qc_config.required, inspections)

        set_purchase_receipt_item_qc_status(row.name, status_cache[cache_key])


def sync_purchase_receipt_qc_status_from_quality_inspection(doc, method=None):
    if doc.doctype != "Quality Inspection":
        return

    if doc.inspection_type != "Incoming" or doc.reference_type != "Purchase Receipt" or not doc.reference_name:
        return

    sync_purchase_receipt_qc_statuses(doc.reference_name)


def derive_purchase_receipt_qc_status(is_qc_required, inspections):
    if any(int(row.docstatus) == 1 for row in inspections):
        return COMPLETED_STATUS

    if any(int(row.docstatus) == 0 and quality_inspection_has_progress(row) for row in inspections):
        return IN_PROGRESS_STATUS

    if inspections or is_qc_required:
        return PENDING_STATUS

    return ""


def quality_inspection_has_progress(row):
    current_status = (row.get("status") or "").strip().lower()
    overall_result = (row.get("custom_overall_result") or "").strip()
    return bool(overall_result or current_status not in ("", "draft"))


def set_purchase_receipt_item_qc_status(row_name, status):
    current_value = frappe.db.get_value("Purchase Receipt Item", row_name, PR_ITEM_QC_STATUS_FIELD)
    if (current_value or "") == (status or ""):
        return

    frappe.db.set_value(
        "Purchase Receipt Item",
        row_name,
        PR_ITEM_QC_STATUS_FIELD,
        status or "",
        update_modified=False,
    )


def notify_qc_users(purchase_receipt, inspections):
    users = get_qc_notification_users()
    if not users or not frappe.db.exists("DocType", "Notification Log"):
        return

    sender = frappe.session.user if frappe.session.user and frappe.session.user != "Guest" else "Administrator"

    for inspection in inspections:
        message = (
            f"New RM QC pending for PR {purchase_receipt.name}, "
            f"Item {inspection.item_code}, Batch {inspection.batch_no or 'No Batch'}"
        )
        for user in users:
            notification = frappe.get_doc(
                {
                    "doctype": "Notification Log",
                    "subject": message,
                    "email_content": message,
                    "for_user": user,
                    "type": "Alert",
                    "document_type": "Quality Inspection",
                    "document_name": inspection.name,
                    "from_user": sender,
                }
            )
            notification.insert(ignore_permissions=True)


def get_qc_notification_users():
    role_rows = frappe.get_all(
        "Has Role",
        filters={"role": ("in", QC_NOTIFICATION_ROLES), "parenttype": "User"},
        fields=["parent"],
        limit_page_length=0,
    )
    if not role_rows:
        return []

    users = sorted({row.parent for row in role_rows if row.parent})
    active_users = frappe.get_all(
        "User",
        filters={
            "name": ("in", users),
            "enabled": 1,
            "user_type": "System User",
        },
        pluck="name",
        limit_page_length=0,
    )
    return active_users


def doctype_has_field(doctype, fieldname):
    return frappe.get_meta(doctype).has_field(fieldname)
