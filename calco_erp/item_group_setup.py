from __future__ import annotations

import frappe
from frappe import rename_doc
from frappe.model.delete_doc import delete_doc


GROUP_PARENTS = {
    "Additive": "RAW",
    "Glass Fibre": "RAW",
    "Mineral": "RAW",
    "Packing": "RAW",
    "Pigment": "RAW",
    "Polymer": "RAW",
    "Polymer PA": "RAW",
    "Polymer PBT": "RAW",
    "Polymer PC": "RAW",
    "Polymer PE/PP": "RAW",
    "Polymer Styrene": "RAW",
    "Consumable": "RAW",
    "Products": "FG",
}

GROUP_RENAMES = {
    "additive": "Additive",
    "glass fibre": "Glass Fibre",
    "mineral": "Mineral",
    "packing": "Packing",
    "pigment": "Pigment",
    "polymer": "Polymer",
    "polymer pa": "Polymer PA",
    "polymer pbt": "Polymer PBT",
    "polymer pc": "Polymer PC",
    "polymer pe/pp": "Polymer PE/PP",
    "polymer styrene": "Polymer Styrene",
}

GROUP_DELETE_TARGETS = {
    "Raw Material": "Additive",
    "Services": None,
    "Sub Assemblies": None,
}


def ensure_item_group_cleanup():
    ensure_base_groups()
    rename_item_groups()
    ensure_expected_leaf_groups()
    delete_unused_groups()
    frappe.clear_cache()


def ensure_base_groups():
    ensure_group("RAW", "All Item Groups", is_group=1)
    ensure_group("FG", "All Item Groups", is_group=1)


def rename_item_groups():
    for old_name, new_name in GROUP_RENAMES.items():
        if not frappe.db.exists("Item Group", old_name):
            continue
        if old_name == new_name:
            continue

        if frappe.db.exists("Item Group", new_name):
            move_items(old_name, new_name)
            delete_doc("Item Group", old_name, ignore_permissions=True, force=1)
            continue

        rename_doc("Item Group", old_name, new_name, force=True, merge=False)


def ensure_expected_leaf_groups():
    for group_name, parent_name in GROUP_PARENTS.items():
        ensure_group(group_name, parent_name, is_group=0)


def delete_unused_groups():
    for group_name, target_group in GROUP_DELETE_TARGETS.items():
        if not frappe.db.exists("Item Group", group_name):
            continue

        if target_group:
            move_items(group_name, target_group)

        reparent_children(group_name)
        delete_doc("Item Group", group_name, ignore_permissions=True, force=1)


def ensure_group(name: str, parent_item_group: str, is_group: int):
    if frappe.db.exists("Item Group", name):
        doc = frappe.get_doc("Item Group", name)
        changed = False
        if doc.parent_item_group != parent_item_group:
            doc.parent_item_group = parent_item_group
            changed = True
        if int(doc.is_group or 0) != is_group:
            doc.is_group = is_group
            changed = True
        if changed:
            doc.save(ignore_permissions=True)
        return

    frappe.get_doc(
        {
            "doctype": "Item Group",
            "item_group_name": name,
            "parent_item_group": parent_item_group,
            "is_group": is_group,
        }
    ).insert(ignore_permissions=True)


def move_items(from_group: str, to_group: str):
    if not frappe.db.exists("Item Group", to_group):
        return

    for item in frappe.get_all("Item", filters={"item_group": from_group}, fields=["name"], limit_page_length=0):
        frappe.db.set_value("Item", item.name, "item_group", to_group, update_modified=False)


def reparent_children(group_name: str):
    children = frappe.get_all(
        "Item Group",
        filters={"parent_item_group": group_name},
        fields=["name"],
        limit_page_length=0,
    )
    for child in children:
        frappe.db.set_value("Item Group", child.name, "parent_item_group", "All Item Groups", update_modified=False)
