import json
from pathlib import Path

import frappe

from calco_erp.branding_setup import ERP_TITLE, LOGO_URL


WORKSPACES = [
    {
        "name": "Production",
        "module": "Calco Production",
        "icon": "factory",
        "sequence_id": 1.0,
        "slug": "production",
    },
    {
        "name": "Quality",
        "module": "Calco Quality",
        "icon": "check-circle",
        "sequence_id": 2.0,
        "slug": "quality",
    },
    {
        "name": "Purchase",
        "module": "Calco Purchase",
        "icon": "shopping-cart",
        "sequence_id": 3.0,
        "slug": "purchase",
    },
    {
        "name": "Dispatch",
        "module": "Calco Dispatch",
        "icon": "truck",
        "sequence_id": 4.0,
        "slug": "dispatch",
    },
    {
        "name": "Maintenance",
        "module": "Calco Maintenance",
        "icon": "tool",
        "sequence_id": 5.0,
        "slug": "maintenance",
    },
    {
        "name": "Complaint CAPA",
        "module": "Calco Complaint CAPA",
        "icon": "alert-triangle",
        "sequence_id": 6.0,
        "slug": "complaint-capa",
    },
    {
        "name": "Vendor Approval",
        "module": "Calco Vendor Approval",
        "icon": "users",
        "sequence_id": 7.0,
        "slug": "vendor-approval",
    },
    {
        "name": "Customer Approval",
        "module": "Calco Customer Approval",
        "icon": "user-check",
        "sequence_id": 8.0,
        "slug": "customer-approval",
    },
    {
        "name": "Management Review",
        "module": "Calco Management Review",
        "icon": "bar-chart",
        "sequence_id": 9.0,
        "slug": "management-review",
    },
    {
        "name": "NPD",
        "module": "Calco NPD",
        "icon": "flask",
        "sequence_id": 10.0,
        "slug": "npd",
    },
]

WORKSPACE_PAGE_LINKS = {
    "Production": [
        {"label": "Production Dashboard", "page": "production-dashboard"},
        {"label": "Plant Production Dashboard", "page": "plant-production-dashboard"},
    ],
    "Maintenance": [
        {"label": "Maintenance Dashboard", "page": "maintenance-dashboard"},
    ],
    "Quality": [
        {"label": "Quality Dashboard", "page": "quality-dashboard"},
    ],
    "Purchase": [
        {"label": "Inventory Dashboard", "page": "inventory-dashboard"},
    ],
    "Customer Approval": [
        {"label": "Sales Dashboard", "page": "sales-dashboard"},
    ],
    "Management Review": [
        {"label": "Finance Dashboard", "page": "finance-dashboard"},
    ],
}

APP_ROOT = Path(__file__).resolve().parent
QUALITY_WORKSPACE_NAME = "Quality"
QUALITY_WORKSPACE_ROUTE = "/app/quality"
QUALITY_WORKSPACE_JSON_PATH = APP_ROOT / "calco_quality" / "workspace" / "quality" / "quality.json"
QUALITY_WORKSPACE_ROLE_FALLBACK = (
    "Administrator",
    "System Manager",
    "Quality Manager",
    "Quality User",
)
QUALITY_WORKSPACE_FIELD_NAMES = (
    "app",
    "title",
    "label",
    "module",
    "icon",
    "indicator_color",
    "public",
    "is_hidden",
    "hide_custom",
    "sequence_id",
    "for_user",
    "parent_page",
    "type",
)
QUALITY_WORKSPACE_CHILD_TABLES = (
    "charts",
    "custom_blocks",
    "links",
    "number_cards",
    "quick_lists",
    "shortcuts",
)


def sanitize_workspace_number_cards(workspace):
    if not hasattr(workspace, "number_cards"):
        return False

    valid_number_card_names = {
        row.number_card_name
        for row in workspace.number_cards
        if row.number_card_name and frappe.db.exists("Number Card", row.number_card_name)
    }

    if len(valid_number_card_names) == len(workspace.number_cards):
        return False

    workspace.set(
        "number_cards",
        [
            {
                "label": row.label,
                "number_card_name": row.number_card_name,
            }
            for row in workspace.number_cards
            if row.number_card_name in valid_number_card_names
        ],
    )

    try:
        content = json.loads(workspace.content or "[]")
    except Exception:
        content = []

    filtered_content = []
    for block in content:
        if block.get("type") != "number_card":
            filtered_content.append(block)
            continue

        number_card_name = (block.get("data") or {}).get("number_card_name")
        if number_card_name in valid_number_card_names:
            filtered_content.append(block)

    workspace.content = json.dumps(filtered_content)
    return True


def workspace_target_exists(link_type: str | None, link_to: str | None, is_query_report: int | None = 0) -> bool:
    if not link_type or not link_to:
        return False

    if link_type == "DocType":
        return bool(frappe.db.exists("DocType", link_to))
    if link_type == "Page":
        return bool(frappe.db.exists("Page", link_to))
    if link_type == "Report":
        report_filters = {"name": link_to}
        if is_query_report:
            report_filters["report_type"] = "Query Report"
        return bool(frappe.db.exists("Report", report_filters))

    return True


def sanitize_workspace_links_and_shortcuts(workspace):
    changed = False

    if hasattr(workspace, "links"):
        valid_links = []
        for row in workspace.links:
            if workspace_target_exists(row.link_type, row.link_to, row.is_query_report):
                valid_links.append(
                    {
                        "hidden": row.hidden,
                        "is_query_report": row.is_query_report,
                        "label": row.label,
                        "link_count": row.link_count,
                        "link_to": row.link_to,
                        "link_type": row.link_type,
                        "onboard": row.onboard,
                        "type": row.type,
                    }
                )
            else:
                changed = True

        if changed:
            workspace.set("links", valid_links)

    if hasattr(workspace, "shortcuts"):
        valid_shortcuts = []
        shortcuts_changed = False
        for row in workspace.shortcuts:
            if row.type == "URL" or workspace_target_exists(row.type, row.link_to):
                valid_shortcuts.append(
                    {
                        "color": row.color,
                        "doc_view": row.doc_view,
                        "icon": row.icon,
                        "label": row.label,
                        "link_to": row.link_to,
                        "stats_filter": row.stats_filter,
                        "type": row.type,
                        "url": row.url,
                    }
                )
            else:
                shortcuts_changed = True

        if shortcuts_changed:
            workspace.set("shortcuts", valid_shortcuts)
            changed = True

    return changed


def sync_workspace_ui():
    ensure_module_defs()

    for config in WORKSPACES:
        ensure_workspace(config)
        ensure_workspace_sidebar(config)
        ensure_desktop_icon(config)

    ensure_workspace_page_links()
    ensure_quality_workspace_layout()
    ensure_welcome_workspace()
    frappe.clear_cache()


def after_install_setup():
    sync_workspace_ui()
    from calco_erp.calco_customer_approval.sales_order_journey import ensure_sales_order_journey_setup

    ensure_sales_order_journey_setup()


def ensure_module_defs():
    if not frappe.db.exists("DocType", "Module Def"):
        return

    for config in WORKSPACES:
        if frappe.db.exists("Module Def", config["module"]):
            continue

        frappe.get_doc(
            {
                "doctype": "Module Def",
                "module_name": config["module"],
                "app_name": "calco_erp",
            }
        ).insert(ignore_permissions=True)


def ensure_workspace(config):
    changed = False

    if frappe.db.exists("Workspace", config["name"]):
        workspace = frappe.get_doc("Workspace", config["name"])
    else:
        workspace = frappe.new_doc("Workspace")
        workspace.title = config["name"]
        workspace.label = config["name"]
        workspace.name = config["name"]
        workspace.public = 1
        workspace.type = "Workspace"
        changed = True

    updates = {
        "title": config["name"],
        "label": config["name"],
        "module": config["module"],
        "icon": config["icon"],
        "public": 1,
        "is_hidden": 0,
        "type": "Workspace",
        "sequence_id": config["sequence_id"],
        "for_user": "",
    }

    for fieldname, value in updates.items():
        if getattr(workspace, fieldname) != value:
            setattr(workspace, fieldname, value)
            changed = True

    if changed:
        if workspace.is_new():
            workspace.insert(ignore_permissions=True)
        else:
            workspace.save(ignore_permissions=True)


def ensure_workspace_sidebar(config):
    if frappe.db.exists("Workspace Sidebar", config["name"]):
        sidebar = frappe.get_doc("Workspace Sidebar", config["name"])
    else:
        sidebar = frappe.new_doc("Workspace Sidebar")
        sidebar.title = config["name"]

    sidebar.title = config["name"]
    sidebar.header_icon = config["icon"]
    sidebar.module = config["module"]
    sidebar.set("items", [])
    sidebar.append(
        "items",
        {
            "label": "Home",
            "type": "Link",
            "link_to": config["name"],
            "link_type": "Workspace",
        },
    )
    for link in WORKSPACE_PAGE_LINKS.get(config["name"], []):
        sidebar.append(
            "items",
            {
                "label": link["label"],
                "type": "Link",
                "link_to": link["page"],
                "link_type": "Page",
            },
        )
    sidebar.save(ignore_permissions=True)


def ensure_desktop_icon(config):
    if frappe.db.exists("Desktop Icon", config["name"]):
        icon = frappe.get_doc("Desktop Icon", config["name"])
    else:
        icon = frappe.new_doc("Desktop Icon")
        icon.label = config["name"]

    icon.label = config["name"]
    icon.icon_type = "Link"
    icon.link_type = "Workspace Sidebar"
    icon.link_to = config["name"]
    icon.icon = config["icon"]
    icon.hidden = 0
    icon.standard = 0
    icon.idx = int(config["sequence_id"])
    icon.app = "calco_erp"
    icon.parent_icon = None
    icon.save(ignore_permissions=True)


def ensure_workspace_page_links():
    for workspace_name, links in WORKSPACE_PAGE_LINKS.items():
        if not frappe.db.exists("Workspace", workspace_name):
            continue

        workspace = frappe.get_doc("Workspace", workspace_name)
        existing = {(link.link_type, link.link_to) for link in workspace.links}
        changed = False

        for link in links:
            key = ("Page", link["page"])
            if key in existing:
                continue

            workspace.append(
                "links",
                {
                    "hidden": 0,
                    "is_query_report": 0,
                    "label": link["label"],
                    "link_count": 0,
                    "link_to": link["page"],
                    "link_type": "Page",
                    "onboard": 0,
                    "type": "Link",
                },
            )
            changed = True

        changed = sanitize_workspace_number_cards(workspace) or changed

        if changed:
            workspace.save(ignore_permissions=True)


def ensure_quality_workspace_layout():
    definition = load_quality_workspace_definition()

    if frappe.db.exists("Workspace", QUALITY_WORKSPACE_NAME):
        workspace = frappe.get_doc("Workspace", QUALITY_WORKSPACE_NAME)
    else:
        workspace = frappe.new_doc("Workspace")
        workspace.name = QUALITY_WORKSPACE_NAME

    for fieldname in QUALITY_WORKSPACE_FIELD_NAMES:
        if fieldname in definition:
            setattr(workspace, fieldname, definition[fieldname])

    workspace.name = QUALITY_WORKSPACE_NAME
    workspace.content = definition.get("content") or "[]"

    workspace.set("roles", [])
    roles = [row.get("role") for row in definition.get("roles", []) if row.get("role")] or list(
        QUALITY_WORKSPACE_ROLE_FALLBACK
    )
    for role in roles:
        if frappe.db.exists("Role", role):
            workspace.append("roles", {"role": role})

    for child_table in QUALITY_WORKSPACE_CHILD_TABLES:
        workspace.set(child_table, [])
        for row in definition.get(child_table, []):
            workspace.append(child_table, row.copy())

    sanitize_workspace_number_cards(workspace)
    sanitize_workspace_links_and_shortcuts(workspace)

    if workspace.is_new():
        workspace.insert(ignore_permissions=True)
    else:
        workspace.save(ignore_permissions=True)


def load_quality_workspace_definition():
    with QUALITY_WORKSPACE_JSON_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def ensure_welcome_workspace():
    if not frappe.db.exists("Workspace", "Welcome Workspace"):
        return

    workspace = frappe.get_doc("Workspace", "Welcome Workspace")
    workspace.public = 1
    workspace.is_hidden = 0
    workspace.type = "Workspace"
    workspace.set("shortcuts", [])

    content = [
        {
            "id": "welcome-calco-header",
            "type": "header",
            "data": {
                "text": f'<div class="calco-workspace-hero"><img src="{LOGO_URL}" alt="{ERP_TITLE}" class="calco-workspace-logo"><div><div class="h2">{ERP_TITLE}</div><div class="text-muted">Integrated manufacturing, quality, dispatch, finance and HR for Calco PolyTechnik Pvt Ltd.</div></div></div>',
                "col": 12,
            },
        },
        {
            "id": "welcome-calco-paragraph",
            "type": "paragraph",
            "data": {
                "text": "Open the business workspaces below to run Calco PolyTechnik Pvt Ltd Manufacturing ERP.",
                "col": 12,
            },
        },
    ]

    for config in WORKSPACES:
        target_url = f"/app/{config['slug']}"
        if config["name"] == QUALITY_WORKSPACE_NAME:
            target_url = QUALITY_WORKSPACE_ROUTE

        workspace.append(
            "shortcuts",
            {
                "type": "URL",
                "label": config["name"],
                "url": target_url,
                "icon": config["icon"],
                "color": "blue",
            },
        )
        content.append(
            {
                "id": f"welcome-{config['slug']}-shortcut",
                "type": "shortcut",
                "data": {"shortcut_name": config["name"], "col": 3},
            }
        )

    workspace.content = json.dumps(content)
    workspace.save(ignore_permissions=True)
