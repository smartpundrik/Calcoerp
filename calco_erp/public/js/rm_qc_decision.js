function calcoSetRmQcDecisionQueries(frm) {
  frm.set_query("quality_inspection", function () {
    return {
      query: "calco_erp.calco_quality.rm_quality_flow_queries.pending_rm_quality_inspection_query",
    };
  });
}

function calcoSyncRmQcDecisionFromInspection(frm) {
  if (!frm.doc.quality_inspection) {
    return;
  }

  frappe.db
    .get_value("Quality Inspection", frm.doc.quality_inspection, [
      "reference_name",
      "item_code",
      "batch_no",
    ])
    .then((response) => {
      const inspection = response.message || {};
      frm.set_value("purchase_receipt", inspection.reference_name || "");
      frm.set_value("item_code", inspection.item_code || "");
      frm.set_value("batch_no", inspection.batch_no || "");
    });
}

frappe.ui.form.on("RM QC Decision", {
  setup(frm) {
    calcoSetRmQcDecisionQueries(frm);
  },

  refresh(frm) {
    calcoSetRmQcDecisionQueries(frm);
  },

  quality_inspection(frm) {
    calcoSyncRmQcDecisionFromInspection(frm);
  },
});
