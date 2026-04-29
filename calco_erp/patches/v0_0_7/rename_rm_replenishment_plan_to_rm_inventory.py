import json

import frappe
from frappe.model.rename_doc import rename_doc


def _update_purchase_workspace():
    if not frappe.db.exists("Workspace", "Purchase"):
        return

    workspace = frappe.get_doc("Workspace", "Purchase")

    if getattr(workspace, "links", None):
        for row in workspace.links:
            if row.link_to == "RM Replenishment Plan":
                row.label = "RM Inventory"
                row.link_to = "RM Inventory"

    if getattr(workspace, "shortcuts", None):
        for row in workspace.shortcuts:
            if row.link_to == "RM Replenishment Plan":
                row.label = "RM Inventory"
                row.link_to = "RM Inventory"

    try:
        content = json.loads(workspace.content or "[]")
    except Exception:
        content = []

    for block in content:
        if block.get("type") == "shortcut":
            data = block.get("data") or {}
            if data.get("shortcut_name") == "RM Replenishment Plan":
                data["shortcut_name"] = "RM Inventory"

    workspace.content = json.dumps(content)
    workspace.save(ignore_permissions=True)


def execute():
    if frappe.db.exists("DocType", "RM Replenishment Plan") and not frappe.db.exists("DocType", "RM Inventory"):
        rename_doc("DocType", "RM Replenishment Plan", "RM Inventory", force=True)

    _update_purchase_workspace()
    frappe.clear_cache(doctype="DocType")
    frappe.clear_cache(doctype="Workspace")
