frappe.provide("calco_erp.barcode");

(function () {
	const SCAN_FIELD = "custom_scan_barcode";
	const QC_STATUS_FIELD = "custom_qc_status";

	const CONFIG = {
		"Purchase Receipt": {
			table: "items",
			default_qty: 1,
			qty_fields: ["qty", "received_qty"],
			warehouse_fields: ["warehouse"],
			parent_defaults: ["set_warehouse"],
		},
		"Stock Entry": {
			table: "items",
			default_qty: 1,
			qty_fields: ["qty", "transfer_qty"],
			warehouse_fields: ["s_warehouse", "t_warehouse"],
			parent_defaults: ["from_warehouse", "to_warehouse"],
		},
		"Delivery Note": {
			table: "items",
			default_qty: 1,
			qty_fields: ["qty"],
			warehouse_fields: ["warehouse"],
			parent_defaults: ["set_warehouse"],
		},
	};

	function get_config(frm) {
		return CONFIG[frm.doctype];
	}

	function update_purchase_receipt_batch_ui(frm) {
		if (frm.doctype !== "Purchase Receipt" || !frm.fields_dict.items || !frm.fields_dict.items.grid) {
			return;
		}

		const grid = frm.fields_dict.items.grid;
		grid.update_docfield_property("batch_no", "in_list_view", 1);
		grid.update_docfield_property(
			"batch_no",
			"description",
			__("Batch No is required for batch-controlled RM items. It is auto-generated on save if left blank.")
		);
		if (field_exists("Purchase Receipt Item", QC_STATUS_FIELD)) {
			grid.update_docfield_property(QC_STATUS_FIELD, "in_list_view", 1);
			grid.update_docfield_property(QC_STATUS_FIELD, "read_only", 1);
			grid.update_docfield_property(QC_STATUS_FIELD, "description", __("Auto-updated from RM Quality Inspection status."));
		}

		if (frm.fields_dict[SCAN_FIELD]) {
			frm.set_df_property(
				SCAN_FIELD,
				"description",
				__("Scan a batch barcode or save the receipt to auto-generate Batch No on item rows.")
			);
		}
	}

	function update_purchase_receipt_qc_intro(frm) {
		if (frm.doctype !== "Purchase Receipt") {
			return;
		}

		const row_statuses = (frm.doc.items || [])
			.map((row) => row[QC_STATUS_FIELD])
			.filter((status) => !!status);

		if (!row_statuses.length) {
			frm.set_intro("");
			return;
		}

		if (row_statuses.some((status) => ["Pending", "In Progress"].includes(status))) {
			frm.set_intro(__("QC Pending"), "orange");
			return;
		}

		if (row_statuses.every((status) => status === "Completed")) {
			frm.set_intro(__("QC Completed"), "green");
			return;
		}

		frm.set_intro("");
	}

	function field_exists(doctype, fieldname) {
		return !!frappe.meta.get_docfield(doctype, fieldname);
	}

	function find_matching_row(frm, data) {
		const config = get_config(frm);
		return (frm.doc[config.table] || []).find((row) => {
			if (row.item_code !== data.item_code) return false;
			if (data.batch_no && field_exists(row.doctype, "batch_no")) {
				return row.batch_no === data.batch_no;
			}
			return !row.batch_no;
		});
	}

	async function set_if_present(cdt, cdn, fieldname, value) {
		if (!field_exists(cdt, fieldname) || value === undefined || value === null || value === "") return;
		await frappe.model.set_value(cdt, cdn, fieldname, value);
	}

	async function apply_warehouse_defaults(frm, row) {
		const cdt = row.doctype;
		const cdn = row.name;

		if (frm.doctype === "Purchase Receipt") {
			if (!row.warehouse) {
				await set_if_present(cdt, cdn, "warehouse", frm.doc.set_warehouse);
			}
			return;
		}

		if (frm.doctype === "Delivery Note") {
			if (!row.warehouse) {
				await set_if_present(cdt, cdn, "warehouse", frm.doc.set_warehouse);
			}
			return;
		}

		if (frm.doctype === "Stock Entry") {
			if (frm.doc.purpose === "Material Receipt") {
				if (!row.t_warehouse) {
					await set_if_present(cdt, cdn, "t_warehouse", frm.doc.to_warehouse);
				}
				return;
			}

			if (!row.s_warehouse) {
				await set_if_present(cdt, cdn, "s_warehouse", frm.doc.from_warehouse);
			}
			if (!row.t_warehouse && frm.doc.purpose === "Material Transfer") {
				await set_if_present(cdt, cdn, "t_warehouse", frm.doc.to_warehouse);
			}
		}
	}

	async function update_qty(frm, row, increment) {
		const config = get_config(frm);
		const cdt = row.doctype;
		const cdn = row.name;

		for (const fieldname of config.qty_fields) {
			if (!field_exists(cdt, fieldname)) continue;
			const current = flt(row[fieldname]) || 0;
			await frappe.model.set_value(cdt, cdn, fieldname, current + increment);
		}
	}

	async function upsert_scanned_item(frm, data) {
		const config = get_config(frm);
		let row = find_matching_row(frm, data);

		if (!row) {
			row = frm.add_child(config.table);
			await frappe.model.set_value(row.doctype, row.name, "item_code", data.item_code);
		}

		if (data.batch_no && field_exists(row.doctype, "batch_no")) {
			await frappe.model.set_value(row.doctype, row.name, "batch_no", data.batch_no);
		}

		await apply_warehouse_defaults(frm, row);
		await update_qty(frm, row, config.default_qty);
		frm.refresh_field(config.table);
	}

	async function scan_barcode(frm) {
		const barcode = (frm.doc[SCAN_FIELD] || "").trim();
		if (!barcode) return;

		try {
			const response = await frappe.call({
				method: "calco_erp.barcode_setup.resolve_barcode",
				args: { barcode },
			});
			const data = response.message;
			if (!data) {
				frappe.throw(__("Barcode {0} could not be resolved.", [barcode]));
			}

			await upsert_scanned_item(frm, data);
			frappe.show_alert({
				message: __("Scanned {0}", [data.batch_no || data.item_code]),
				indicator: "green",
			});
		} catch (error) {
			frappe.msgprint({
				title: __("Barcode Scan Failed"),
				indicator: "red",
				message: error.message || error,
			});
		} finally {
			await frm.set_value(SCAN_FIELD, "");
		}
	}

	for (const doctype of Object.keys(CONFIG)) {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				update_purchase_receipt_batch_ui(frm);
				update_purchase_receipt_qc_intro(frm);
			},

			async [SCAN_FIELD](frm) {
				await scan_barcode(frm);
			},
		});
	}
})();
