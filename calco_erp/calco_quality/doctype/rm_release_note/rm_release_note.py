import frappe
from frappe import _
from frappe.model.document import Document

from calco_erp.calco_quality.rm_quality_flow_queries import (
    get_pending_rm_qc_decision_validation_message,
    is_pending_rm_qc_decision,
)


class RMReleaseNote(Document):
    def validate(self):
        self.sync_decision_details()
        self.validate_pending_rm_qc_decision()

        if not self.status:
            self.status = "Released"

    def before_submit(self):
        self.validate_pending_rm_qc_decision()

        decision = frappe.get_doc("RM QC Decision", self.rm_qc_decision)
        if decision.docstatus != 1 or decision.decision != "Accepted":
            frappe.throw(_("RM Release Note requires a submitted RM QC Decision with Accepted status."))

        if self.status != "Released":
            frappe.throw(_("RM Release Note can only be submitted with status Released."))

        if not self.release_qty or self.release_qty <= 0:
            frappe.throw(_("Release Qty must be greater than zero."))

    def sync_decision_details(self):
        if not self.rm_qc_decision:
            frappe.throw(_("Select an approved RM QC Decision before creating RM Release Note."))

        decision = frappe.get_doc("RM QC Decision", self.rm_qc_decision)
        self.item_code = decision.item_code
        self.batch_no = decision.batch_no
        if not self.release_qty:
            self.release_qty = decision.sample_qty

    def validate_pending_rm_qc_decision(self):
        if not self.rm_qc_decision:
            return

        if not is_pending_rm_qc_decision(
            self.rm_qc_decision,
            exclude_rm_release_note=self.name if self.name else None,
        ):
            frappe.throw(get_pending_rm_qc_decision_validation_message())
