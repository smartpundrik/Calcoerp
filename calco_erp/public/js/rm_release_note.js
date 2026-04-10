function calcoSetRmReleaseNoteQueries(frm) {
  frm.set_query("rm_qc_decision", function () {
    return {
      query: "calco_erp.calco_quality.rm_quality_flow_queries.pending_rm_qc_decision_query",
    };
  });
}

function calcoSyncRmReleaseNoteFromDecision(frm) {
  if (!frm.doc.rm_qc_decision) {
    return;
  }

  frappe.db
    .get_value("RM QC Decision", frm.doc.rm_qc_decision, [
      "item_code",
      "batch_no",
      "sample_qty",
    ])
    .then((response) => {
      const decision = response.message || {};
      frm.set_value("item_code", decision.item_code || "");
      frm.set_value("batch_no", decision.batch_no || "");
      if (!frm.doc.release_qty && decision.sample_qty) {
        frm.set_value("release_qty", decision.sample_qty);
      }
    });
}

frappe.ui.form.on("RM Release Note", {
  setup(frm) {
    calcoSetRmReleaseNoteQueries(frm);
  },

  refresh(frm) {
    calcoSetRmReleaseNoteQueries(frm);
  },

  rm_qc_decision(frm) {
    calcoSyncRmReleaseNoteFromDecision(frm);
  },
});
