from __future__ import annotations

from pathlib import Path
import zipfile
from xml.etree import ElementTree as ET

import frappe
from frappe.model.delete_doc import delete_doc


FG_CUSTOM_FIELD = "custom_fg_code"
FG_CUSTOM_FIELD_NAME = "Item-custom_fg_code"
STOCK_UOM = "Kg"
TOP_GROUP_MAP = {
    "FG": "FG",
    "RAW": "RAW",
    "RAW MATERIAL": "RAW",
}
FALLBACK_SUBGROUP = {
    "FG": "Products",
    "RAW": "Consumable",
}


def ensure_item_setup():
    remove_fg_code_custom_field()
    ensure_fg_items()
    frappe.clear_cache()


def ensure_fg_code_on_validate(doc, method=None):
    return


def remove_fg_code_custom_field():
    if frappe.db.exists("Custom Field", FG_CUSTOM_FIELD_NAME):
        delete_doc("Custom Field", FG_CUSTOM_FIELD_NAME, ignore_permissions=True, force=1)


def ensure_fg_items():
    ensure_item_groups()
    for row in get_fg_rows():
        item_code = row["item_code"]
        item_group = resolve_item_group(row)
        values = {
            "item_code": item_code,
            "item_name": row["item_name"] or item_code,
            "description": build_description(row),
            "item_group": item_group,
            "stock_uom": STOCK_UOM,
            "is_stock_item": 1,
            "include_item_in_manufacturing": 1,
            "disabled": 0,
        }

        if frappe.db.exists("Item", item_code):
            doc = frappe.get_doc("Item", item_code)
            changed = False
            for fieldname, value in values.items():
                if getattr(doc, fieldname, None) != value:
                    doc.set(fieldname, value)
                    changed = True
            if changed:
                doc.save(ignore_permissions=True)
            continue

        doc = frappe.get_doc({"doctype": "Item", **values})
        doc.insert(ignore_permissions=True)


def ensure_item_groups():
    ensure_item_group("FG", "All Item Groups", is_group=1)
    ensure_item_group("RAW", "All Item Groups", is_group=1)
    ensure_item_group("Products", "FG", is_group=0)
    ensure_item_group("Consumable", "RAW", is_group=0)

    for row in get_fg_rows():
        top_group = normalize_top_group(row["top_group"])
        subgroup = normalize(row["subgroup"])
        parent_group = TOP_GROUP_MAP.get(top_group)
        if not parent_group:
            continue
        ensure_item_group(
            subgroup or FALLBACK_SUBGROUP[parent_group],
            parent_group,
            is_group=0,
        )


def ensure_item_group(name: str, parent_item_group: str, is_group: int):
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


def get_fg_rows() -> list[dict[str, str]]:
    workbook_path = (
        Path(frappe.get_site_path("private", "files")) / "FG Code.xlsx"
    )
    if not workbook_path.exists():
        return []

    rows = read_xlsx_rows(workbook_path)
    if not rows:
        return []

    data = []
    seen_codes: set[str] = set()
    for row in rows[1:]:
        if not row:
            continue
        item_code = normalize(row[0] if len(row) > 0 else "")
        subgroup = normalize(row[1] if len(row) > 1 else "")
        item_name = normalize(row[2] if len(row) > 2 else "")
        top_group = normalize(row[3] if len(row) > 3 else "")
        if not item_code or item_code in seen_codes:
            continue
        seen_codes.add(item_code)
        data.append(
            {
                "item_code": item_code,
                "subgroup": subgroup,
                "item_name": item_name,
                "top_group": top_group,
            }
        )
    return data


def build_description(row: dict[str, str]) -> str:
    parts = [row.get("item_name") or row.get("item_code")]
    subgroup = row.get("subgroup") or ""
    top_group = row.get("top_group") or ""
    if subgroup:
        parts.append(f"Subgroup: {subgroup}")
    if top_group:
        parts.append(f"Group: {top_group}")
    return " | ".join(part for part in parts if part)


def resolve_item_group(row: dict[str, str]) -> str:
    top_group = normalize_top_group(row.get("top_group") or "")
    parent_group = TOP_GROUP_MAP.get(top_group, "FG")
    subgroup = normalize(row.get("subgroup") or "")
    return subgroup or FALLBACK_SUBGROUP[parent_group]


def read_xlsx_rows(path: Path) -> list[list[str]]:
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as workbook:
        shared_strings = []
        if "xl/sharedStrings.xml" in workbook.namelist():
            root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", ns):
                shared_strings.append("".join(text.text or "" for text in si.iterfind(".//a:t", ns)))

        sheet = ET.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        rows: list[list[str]] = []
        for row in sheet.findall(".//a:sheetData/a:row", ns):
            current: list[str] = []
            for cell in row.findall("a:c", ns):
                value = ""
                value_node = cell.find("a:v", ns)
                if value_node is not None:
                    value = value_node.text or ""
                    if cell.attrib.get("t") == "s" and value:
                        value = shared_strings[int(value)]
                current.append(value)
            rows.append(current)
    return rows


def normalize(value: str) -> str:
    return (value or "").strip()


def normalize_top_group(value: str) -> str:
    return normalize(value).upper()
