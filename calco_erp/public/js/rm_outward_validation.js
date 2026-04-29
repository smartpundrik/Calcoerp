frappe.ui.form.on("RM Outward Validation", {
	refresh(frm) {
		if (!frm.doc.email_address && frappe.session.user && frappe.session.user !== "Guest") {
			frm.set_value("email_address", frappe.session.user);
		}
	},
});
