frappe.ui.form.on("RM Inventory", {
	refresh(frm) {
		frm.add_custom_button("Refresh Inventory Metrics", () => {
			frm.trigger("refresh_inventory_snapshot");
		});
		frm.trigger("refresh_inventory_snapshot");
	},

	item_code(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	current_season(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	lead_time(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	safety_factor(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	opening_stock_qty(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	transit_quantity(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	daily_avg_low(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	daily_avg_normal(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	daily_avg_peak(frm) {
		frm.trigger("refresh_inventory_snapshot");
	},

	refresh_inventory_snapshot(frm) {
		if (!frm.doc.item_code) {
			frm.set_value("max_level", 0);
			frm.set_value("total_inward_qty", 0);
			frm.set_value("total_outward_qty", 0);
			frm.set_value("total_available_qty", 0);
			frm.set_value("shortage_qty", 0);
			frm.set_value("material_request_required", 0);
			frm.trigger("toggle_material_request_button");
			return;
		}

		frappe.call({
			method: "calco_erp.calco_purchase.doctype.rm_inventory.rm_inventory.refresh_plan_snapshot",
			args: {
				doc: frm.doc,
			},
			callback: ({ message }) => {
				if (message) {
					frm.set_value("max_level", message.max_level);
					frm.set_value("total_inward_qty", message.total_inward_qty);
					frm.set_value("total_outward_qty", message.total_outward_qty);
					frm.set_value("total_available_qty", message.total_available_qty);
					frm.set_value("shortage_qty", message.shortage_qty);
					frm.set_value("material_request_required", message.material_request_required);
				}
				frm.events.toggle_material_request_button(frm, message);
			},
		});
	},

	toggle_material_request_button(frm, snapshot) {
		frm.remove_custom_button("Create Material Request");

		const metrics = snapshot || calculate_metrics_locally(frm.doc);
		if (
			!frm.doc.item_code ||
			!cint(metrics.material_request_required) ||
			flt(metrics.shortage_qty) <= 0
		) {
			return;
		}

		frm.add_custom_button("Create Material Request", () => {
			if (frm.is_dirty()) {
				frm.save().then(() => {
					frm.trigger("create_material_request");
				});
				return;
			}

			frm.trigger("create_material_request");
		});
	},

	create_material_request(frm) {
		if (frm.is_new()) {
			frm.save().then(() => {
				frm.trigger("create_material_request");
			});
			return;
		}

		frappe.call({
			method: "calco_erp.calco_purchase.doctype.rm_inventory.rm_inventory.create_material_request",
			args: {
				docname: frm.doc.name,
			},
			freeze: true,
			freeze_message: __("Creating Material Request..."),
			callback: ({ message }) => {
				if (!message) {
					return;
				}

				const indicator = message.already_exists ? "orange" : "green";
				const text = message.already_exists
					? __("Material Request already exists: {0}", [message.name])
					: __("Material Request created: {0}", [message.name]);

				frappe.show_alert({ message: text, indicator });
				frm.reload_doc();
				frappe.set_route("Form", "Material Request", message.name);
			},
		});
	},
});

function calculate_metrics_locally(doc) {
	const seasonFieldMap = {
		Low: "daily_avg_low",
		Normal: "daily_avg_normal",
		Peak: "daily_avg_peak",
	};
	const seasonField = seasonFieldMap[doc.current_season] || "daily_avg_normal";
	const dailyAverage = flt(doc[seasonField]);
	const leadTime = flt(doc.lead_time || 5);
	const safetyFactor = flt(doc.safety_factor || 1);
	const transitQuantity = flt(doc.transit_quantity);
	const totalAvailableQty = flt(doc.total_available_qty);
	const maxLevel = flt(dailyAverage * leadTime * safetyFactor);
	const effectiveStock = flt(totalAvailableQty + transitQuantity);
	const shortageQty = Math.max(flt(maxLevel - effectiveStock), 0);

	return {
		max_level: maxLevel,
		total_available_qty: totalAvailableQty,
		effective_stock: effectiveStock,
		shortage_qty: shortageQty,
		material_request_required: shortageQty > 0 ? 1 : 0,
	};
}
