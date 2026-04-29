import frappe
from frappe.model.document import Document


class RMOutwardValidation(Document):
    def validate(self):
        if not self.email_address and frappe.session.user and frappe.session.user != "Guest":
            self.email_address = frappe.session.user

        required_fields = ["location", "rm_code", "rm_batch_no", "rm_quantity"]
        missing = [field for field in required_fields if not self.get(field)]
        if missing:
            frappe.throw("Location, RM Code, RM Batch No, and RM Quantity are mandatory.")
