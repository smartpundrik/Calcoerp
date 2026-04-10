import frappe
from frappe import _
from frappe.model.document import Document

from calco_erp.calco_quality.rm_quality_flow_queries import (
    get_pending_rm_quality_inspection_validation_message,
    is_pending_rm_quality_inspection,
)


class RMQCDecision(Document):
    def validate(self):
        self.sync_source_details()
        self.validate_pending_quality_inspection()

        if not self.status:
            self.status = self.decision or "Pending"

    def before_submit(self):
        self.validate_pending_quality_inspection()

        if self.decision not in ("Accepted", "Hold", "Rejected"):
            frappe.throw(_("RM QC Decision must be Accepted, Hold, or Rejected before submit."))

        if self.quality_inspection:
            inspection = frappe.get_doc("Quality Inspection", self.quality_inspection)
            if inspection.docstatus != 1:
                frappe.throw(_("Quality Inspection must be submitted before RM QC Decision can be submitted."))
            overall_result = normalize_overall_result(
                inspection.get("custom_overall_result")
                or ("ACCEPTED" if inspection.status == "Accepted" else "REJECTED")
            )
            if overall_result == "REVIEW REQUIRED":
                frappe.throw(
                    _(
                        "Manual review must be completed on the Quality Inspection before RM QC Decision can be submitted."
                    )
                )
            if self.decision == "Accepted" and (
                inspection.status != "Accepted" or overall_result != "ACCEPTED"
            ):
                frappe.throw(
                    _(
                        "Accepted RM QC Decision requires an ACCEPTED Quality Inspection. "
                        "Current overall result: {0}."
                    ).format(overall_result)
                )

        self.status = self.decision

    def on_submit(self):
        if not self.inward_validation or not has_rm_inward_validation_doctype():
            return

        if not frappe.db.exists("RM Inward Validation", self.inward_validation):
            return

        inward = frappe.get_doc("RM Inward Validation", self.inward_validation)
        inward.status = self.status
        inward.save(ignore_permissions=True)

    def sync_source_details(self):
        if self.inward_validation and has_rm_inward_validation_doctype():
            inward = frappe.get_doc("RM Inward Validation", self.inward_validation)
            self.purchase_receipt = inward.purchase_receipt
            self.item_code = inward.item_code
            self.batch_no = inward.batch_no
            self.sample_qty = self.sample_qty or inward.received_qty

        if not self.quality_inspection:
            if not self.inward_validation:
                frappe.throw(_("Select a pending RM Quality Inspection before creating RM QC Decision."))
            return

        inspection = frappe.get_doc("Quality Inspection", self.quality_inspection)
        if inspection.inspection_type != "Incoming" or inspection.reference_type != "Purchase Receipt":
            frappe.throw(_("RM QC Decision only supports incoming Quality Inspection linked to Purchase Receipt."))

        self.purchase_receipt = inspection.reference_name
        self.item_code = inspection.item_code
        self.batch_no = inspection.batch_no
        if not self.sample_qty:
            self.sample_qty = get_purchase_receipt_sample_qty(
                self.purchase_receipt,
                self.item_code,
                self.batch_no,
            )

    def validate_pending_quality_inspection(self):
        if not self.quality_inspection:
            return

        if not is_pending_rm_quality_inspection(
            self.quality_inspection,
            exclude_rm_qc_decision=self.name if self.name else None,
        ):
            frappe.throw(get_pending_rm_quality_inspection_validation_message())

        inspection = frappe.get_doc("Quality Inspection", self.quality_inspection)
        if inspection.item_code != self.item_code or (inspection.batch_no or "") != (self.batch_no or ""):
            frappe.throw(_("Quality Inspection must match the RM item and batch."))


def has_rm_inward_validation_doctype():
    return bool(frappe.db.exists("DocType", "RM Inward Validation"))


def get_purchase_receipt_sample_qty(purchase_receipt, item_code, batch_no):
    if not purchase_receipt or not item_code:
        return None

    filters = {
        "parent": purchase_receipt,
        "parenttype": "Purchase Receipt",
        "item_code": item_code,
    }
    if batch_no:
        filters["batch_no"] = batch_no

    row = frappe.get_all(
        "Purchase Receipt Item",
        filters=filters,
        fields=["qty", "received_qty"],
        limit_page_length=1,
        order_by="idx asc",
    )

    if not row and batch_no:
        row = frappe.get_all(
            "Purchase Receipt Item",
            filters={
                "parent": purchase_receipt,
                "parenttype": "Purchase Receipt",
                "item_code": item_code,
            },
            fields=["qty", "received_qty"],
            limit_page_length=1,
            order_by="idx asc",
        )

    if not row:
        return None

    return row[0].get("received_qty") or row[0].get("qty")


def normalize_overall_result(value: str | None) -> str:
    mapping = {
        "PASS": "ACCEPTED",
        "FAIL": "REJECTED",
        "PENDING MANUAL REVIEW": "REVIEW REQUIRED",
    }
    return mapping.get((value or "").strip(), (value or "").strip())
