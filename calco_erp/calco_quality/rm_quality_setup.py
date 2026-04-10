from __future__ import annotations

from collections import defaultdict
import re

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import cint

from calco_erp.calco_quality.rm_testing_utils import MANUAL_APPROVAL_RULES, normalize_text, parse_float


def ensure_rm_quality_setup():
    create_custom_fields(get_rm_quality_custom_fields(), update=True)
    sync_legacy_critical_test_flags()
    ensure_rm_reading_grid_properties()
    frappe.clear_cache()


def get_rm_quality_custom_fields():
    return {
        "Item": [
            {
                "fieldname": "custom_enable_rm_qc",
                "fieldtype": "Check",
                "label": "Enable RM QC",
                "insert_after": "inspection_required_before_purchase",
                "default": "0",
            },
        ],
        "Purchase Receipt Item": [
            {
                "fieldname": "custom_qc_status",
                "fieldtype": "Select",
                "label": "QC Status",
                "options": "\nPending\nIn Progress\nCompleted",
                "insert_after": "batch_no",
                "read_only": 1,
                "in_list_view": 1,
                "allow_on_submit": 1,
            },
        ],
        "Quality Inspection Parameter": [
            {
                "fieldname": "custom_is_raw_material_test",
                "fieldtype": "Check",
                "label": "Raw Material Testing Type",
                "insert_after": "description",
                "default": "0",
            },
            {
                "fieldname": "custom_test_standard",
                "fieldtype": "Data",
                "label": "Test Standard",
                "insert_after": "custom_is_raw_material_test",
            },
            {
                "fieldname": "custom_cppl_method",
                "fieldtype": "Data",
                "label": "CPPL Method",
                "insert_after": "custom_test_standard",
            },
            {
                "fieldname": "custom_test_condition",
                "fieldtype": "Data",
                "label": "Test Condition",
                "insert_after": "custom_cppl_method",
            },
            {
                "fieldname": "custom_unit",
                "fieldtype": "Data",
                "label": "Unit",
                "insert_after": "custom_test_condition",
            },
            {
                "fieldname": "custom_result_type",
                "fieldtype": "Select",
                "label": "Result Type",
                "options": "\nNumeric\nQualitative\nManual Review",
                "insert_after": "custom_unit",
            },
            {
                "fieldname": "critical_test",
                "fieldtype": "Check",
                "label": "Critical Test",
                "insert_after": "custom_result_type",
                "default": "0",
            },
            {
                "fieldname": "custom_critical_test",
                "fieldtype": "Check",
                "label": "Legacy Critical Test",
                "insert_after": "critical_test",
                "default": "0",
                "hidden": 1,
            },
        ],
        "Quality Inspection": [
            {
                "fieldname": "custom_overall_result",
                "fieldtype": "Data",
                "label": "Overall Result",
                "insert_after": "status",
                "read_only": 1,
            },
        ],
        "Quality Inspection Reading": [
            {
                "fieldname": "custom_rm_testing_standard",
                "fieldtype": "Link",
                "label": "RM Testing Standard",
                "options": "RM Testing Standard",
                "insert_after": "value",
                "read_only": 1,
                "hidden": 1,
            },
            {
                "fieldname": "custom_unit",
                "fieldtype": "Data",
                "label": "Unit",
                "insert_after": "custom_rm_testing_standard",
                "read_only": 1,
            },
            {
                "fieldname": "custom_test_standard",
                "fieldtype": "Data",
                "label": "Test Standard",
                "insert_after": "custom_unit",
                "read_only": 1,
            },
            {
                "fieldname": "custom_cppl_method",
                "fieldtype": "Data",
                "label": "CPPL Method",
                "insert_after": "custom_test_standard",
                "read_only": 1,
            },
            {
                "fieldname": "custom_test_condition",
                "fieldtype": "Data",
                "label": "Test Condition",
                "insert_after": "custom_cppl_method",
                "read_only": 1,
            },
            {
                "fieldname": "custom_approval_rule",
                "fieldtype": "Data",
                "label": "Approval Rule",
                "insert_after": "custom_test_condition",
                "read_only": 1,
            },
            {
                "fieldname": "custom_critical_test",
                "fieldtype": "Check",
                "label": "Critical Test",
                "insert_after": "custom_approval_rule",
                "read_only": 1,
            },
            {
                "fieldname": "custom_result_label",
                "fieldtype": "Data",
                "label": "Result",
                "insert_after": "custom_critical_test",
                "read_only": 1,
            },
        ],
    }


def apply_rm_testing_context(doc, method=None):
    if doc.doctype != "Quality Inspection":
        return

    validate_rm_reference_source(doc)

    if not doc.item_code or not doc.readings:
        return

    enforce_rm_template_structure(doc)

    standards = frappe.get_all(
        "RM Testing Standard",
        filters={"rm_item": doc.item_code, "is_active": 1},
        fields=[
            "name",
            "testing_type",
            "unit",
            "test_standard",
            "cppl_method",
            "test_condition",
            "approval_rule",
            "target_value",
            "acceptable_min",
            "acceptable_max",
        ],
        order_by="modified desc",
    )
    if not standards:
        return

    standards_by_spec = build_rm_standard_lookup(standards)
    parameter_flags = {
        row.name: row
        for row in frappe.get_all(
            "Quality Inspection Parameter",
            filters={"name": ("in", [row.testing_type for row in standards])},
            fields=["name", "critical_test", "custom_critical_test"],
            limit_page_length=0,
        )
    }
    manual_row_present = False
    critical_fail_present = False
    non_critical_fail_present = False
    pending_manual_review = False
    pending_measurement_present = False
    row_statuses = []

    for reading in doc.readings:
        standard = get_matching_rm_standard(reading.specification, standards_by_spec)
        if not standard:
            continue
        parameter_meta = parameter_flags.get(standard.testing_type) or {}
        is_critical = get_parameter_critical_flag(parameter_meta)

        reading.custom_rm_testing_standard = standard.name
        reading.min_value = get_numeric_limit(standard.acceptable_min)
        reading.max_value = get_numeric_limit(standard.acceptable_max)
        reading.custom_unit = standard.unit
        reading.custom_test_standard = standard.test_standard
        reading.custom_cppl_method = standard.cppl_method
        reading.custom_test_condition = standard.test_condition
        reading.custom_approval_rule = standard.approval_rule
        reading.custom_critical_test = is_critical
        has_measurement = reading_has_measurement(reading)

        if standard.approval_rule in MANUAL_APPROVAL_RULES:
            manual_row_present = True
            reading.manual_inspection = 1
            if not reading.value:
                reading.value = standard.target_value or standard.acceptable_max or standard.acceptable_min

            if not has_measurement:
                reading.status = ""
                reading.custom_result_label = ""
                pending_measurement_present = True
                continue

            reading.status = "Review Required"
            pending_manual_review = True
            reading.custom_result_label = "REVIEW REQUIRED"
            row_statuses.append(reading.status)
        else:
            reading.manual_inspection = 0
            sync_numeric_reading_fields(reading)
            if not has_measurement:
                reading.status = ""
                reading.custom_result_label = ""
                pending_measurement_present = True
                continue

            numeric_result = evaluate_numeric_row_status(reading)
            if numeric_result is None:
                reading.status = "Review Required"
                reading.custom_result_label = "REVIEW REQUIRED"
                pending_manual_review = True
                row_statuses.append(reading.status)
                continue

            reading.status = "Accepted" if numeric_result else "Rejected"
            row_statuses.append(reading.status)
            if reading.status == "Rejected":
                reading.custom_result_label = "FAIL"
                if is_critical:
                    critical_fail_present = True
                else:
                    non_critical_fail_present = True
            elif reading.status == "Accepted":
                reading.custom_result_label = "PASS"
            else:
                reading.custom_result_label = ""

    if manual_row_present:
        doc.manual_inspection = 1
    else:
        doc.manual_inspection = 0

    doc.status = derive_rm_parent_status(row_statuses)

    if pending_measurement_present:
        doc.custom_overall_result = ""
        return

    if critical_fail_present:
        doc.custom_overall_result = "REJECTED"
        return

    if non_critical_fail_present or pending_manual_review:
        doc.custom_overall_result = "REVIEW REQUIRED"
        return

    doc.custom_overall_result = "ACCEPTED"


def sync_legacy_critical_test_flags():
    if not frappe.db.has_column("Quality Inspection Parameter", "critical_test"):
        return
    if not frappe.db.has_column("Quality Inspection Parameter", "custom_critical_test"):
        return

    for row in frappe.get_all(
        "Quality Inspection Parameter",
        filters={"custom_critical_test": 1},
        fields=["name", "critical_test"],
        limit_page_length=0,
    ):
        if not cint(row.critical_test):
            frappe.db.set_value(
                "Quality Inspection Parameter",
                row.name,
                "critical_test",
                1,
                update_modified=False,
            )


def ensure_rm_reading_grid_properties():
    properties = [
        ("min_value", "in_list_view", "1", "Check"),
        ("min_value", "read_only", "1", "Check"),
        ("max_value", "in_list_view", "1", "Check"),
        ("max_value", "read_only", "1", "Check"),
        ("status", "reqd", "0", "Check"),
        ("status", "options", "\nAccepted\nRejected\nReview Required", "Text"),
        ("status", "options", "\nAccepted\nRejected\nReview Required\nCancelled", "Text", "Quality Inspection"),
    ]

    for property_row in properties:
        if len(property_row) == 4:
            fieldname, property_name, value, property_type = property_row
            doctype = "Quality Inspection Reading"
        else:
            fieldname, property_name, value, property_type, doctype = property_row
        ensure_property_setter(
            doctype=doctype,
            fieldname=fieldname,
            property_name=property_name,
            value=value,
            property_type=property_type,
        )


def ensure_property_setter(doctype, fieldname, property_name, value, property_type):
    existing_name = frappe.db.get_value(
        "Property Setter",
        {
            "doc_type": doctype,
            "field_name": fieldname,
            "property": property_name,
        },
        "name",
    )

    if existing_name:
        if frappe.db.get_value("Property Setter", existing_name, "value") != value:
            frappe.db.set_value("Property Setter", existing_name, "value", value, update_modified=False)
        return existing_name

    property_setter = make_property_setter(
        doctype=doctype,
        fieldname=fieldname,
        property=property_name,
        value=value,
        property_type=property_type,
        validate_fields_for_doctype=False,
    )
    return property_setter.name


def get_parameter_critical_flag(parameter_meta):
    return cint(parameter_meta.get("critical_test") or parameter_meta.get("custom_critical_test"))


def get_numeric_limit(value):
    if value is None or value == "":
        return None

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)

    return parse_float(value)


def derive_rm_parent_status(row_statuses):
    normalized_statuses = [normalize_text(status) for status in row_statuses if normalize_text(status)]
    if not normalized_statuses:
        return ""

    if "Rejected" in normalized_statuses:
        return "Rejected"

    if "Review Required" in normalized_statuses:
        return "Review Required"

    if all(status == "Accepted" for status in normalized_statuses):
        return "Accepted"

    return ""


def get_rm_quality_template(doc):
    template_name = normalize_text(doc.quality_inspection_template)
    if template_name:
        return template_name

    if doc.item_code:
        return frappe.db.get_value("Item", doc.item_code, "quality_inspection_template")

    return ""


def get_rm_template_rows(doc):
    template_name = get_rm_quality_template(doc)
    if not template_name:
        return []

    from erpnext.stock.doctype.quality_inspection_template.quality_inspection_template import (
        get_template_details,
    )

    return get_template_details(template_name)


def build_rm_template_lookup(template_rows):
    lookup = {}
    for row in template_rows:
        for key in get_rm_matching_keys(row.specification):
            lookup.setdefault(key, row)
    return lookup


def get_matching_rm_template_row(specification, template_lookup):
    for key in get_rm_matching_keys(specification):
        if key in template_lookup:
            return template_lookup[key]

    return None


def enforce_rm_template_structure(doc):
    template_rows = get_rm_template_rows(doc)
    if not template_rows:
        return

    template_lookup = build_rm_template_lookup(template_rows)
    expected_specs = [normalize_text(row.specification) for row in template_rows]
    matched_specs = []
    invalid_specs = []

    for reading in doc.readings:
        template_row = get_matching_rm_template_row(reading.specification, template_lookup)
        if not template_row:
            invalid_specs.append(reading.specification or _("(blank row)"))
            continue

        canonical_specification = template_row.specification
        matched_specs.append(normalize_text(canonical_specification))

        reading.specification = canonical_specification
        reading.numeric = cint(template_row.numeric)
        reading.min_value = get_numeric_limit(template_row.min_value)
        reading.max_value = get_numeric_limit(template_row.max_value)
        reading.value = template_row.value
        reading.acceptance_formula = template_row.acceptance_formula
        reading.formula_based_criteria = cint(template_row.formula_based_criteria)

    if invalid_specs:
        frappe.throw(
            _("RM inspection parameters must come from the linked Quality Inspection Template. Invalid row(s): {0}").format(
                ", ".join(invalid_specs)
            )
        )

    missing_specs = []
    duplicates = []
    matched_counts = defaultdict(int)
    for spec in matched_specs:
        matched_counts[spec] += 1

    expected_counts = defaultdict(int)
    for spec in expected_specs:
        expected_counts[spec] += 1

    for spec, expected_count in expected_counts.items():
        actual_count = matched_counts.get(spec, 0)
        if actual_count == 0:
            missing_specs.append(spec)
        elif actual_count > expected_count:
            duplicates.append(spec)

    if len(doc.readings) != len(template_rows) or missing_specs or duplicates:
        details = []
        if missing_specs:
            details.append(
                _("Missing template parameter(s): {0}").format(", ".join(sorted(set(missing_specs))))
            )
        if duplicates:
            details.append(
                _("Duplicate parameter(s): {0}").format(", ".join(sorted(set(duplicates))))
            )
        if len(doc.readings) != len(template_rows):
            details.append(
                _("Template row count is {0}, but inspection row count is {1}.").format(
                    len(template_rows), len(doc.readings)
                )
            )

        frappe.throw(
            _("RM inspection rows must match the linked Quality Inspection Template exactly.")
            + ("<br>" + "<br>".join(details) if details else "")
        )


def build_rm_standard_lookup(standards):
    lookup = {}
    for row in standards:
        for key in get_rm_matching_keys(row.testing_type):
            lookup.setdefault(key, row)
    return lookup


def get_matching_rm_standard(specification, standards_by_spec):
    for key in get_rm_matching_keys(specification):
        if key in standards_by_spec:
            return standards_by_spec[key]

    return None


def build_rm_context_payload(row):
    return {
        "testing_type": row.testing_type,
        "min_value": get_numeric_limit(row.acceptable_min),
        "max_value": get_numeric_limit(row.acceptable_max),
        "approval_rule": row.approval_rule,
    }


def add_rm_context_aliases(result, key, payload):
    normalized = normalize_text(key)
    if not normalized:
        return

    aliases = [normalized]
    lower = normalized.lower()
    if lower not in aliases:
        aliases.append(lower)

    for alias in get_rm_matching_keys(normalized):
        if alias and alias not in aliases:
            aliases.append(alias)

    for alias in aliases:
        result[alias] = payload


def get_rm_matching_keys(value):
    normalized = normalize_text(value).lower()
    if not normalized:
        return []

    collapsed = collapse_rm_matching_text(normalized)
    aliases = [normalized]

    if collapsed and collapsed not in aliases:
        aliases.append(collapsed)

    without_brackets = normalize_text(re.sub(r"\([^)]*\)", " ", normalized)).lower()
    if without_brackets and without_brackets not in aliases:
        aliases.append(without_brackets)

    collapsed_without_brackets = collapse_rm_matching_text(without_brackets)
    if collapsed_without_brackets and collapsed_without_brackets not in aliases:
        aliases.append(collapsed_without_brackets)

    return aliases


def collapse_rm_matching_text(value):
    if not value:
        return ""

    collapsed = re.sub(r"\([^)]*\)", " ", value)
    collapsed = re.sub(r"[^a-z0-9]+", " ", collapsed)
    collapsed = normalize_text(collapsed).lower()

    replacements = [
        (r"\bcontent\b", ""),
        (r"\bvalues\b", ""),
        (r"\bgm\b", ""),
        (r"\bmin\b", ""),
        (r"\bpercentage\b", ""),
    ]
    for pattern, replacement in replacements:
        collapsed = re.sub(pattern, replacement, collapsed)

    collapsed = re.sub(r"\s+", " ", collapsed).strip()
    return collapsed


def reading_has_measurement(reading):
    if normalize_text(reading.reading_value):
        return True

    return any(normalize_text(reading.get(f"reading_{index}")) for index in range(1, 11))


def sync_numeric_reading_fields(reading):
    primary_value = normalize_text(reading.reading_value)
    has_series_value = any(normalize_text(reading.get(f"reading_{index}")) for index in range(1, 11))

    if primary_value and not has_series_value and reading.get("reading_1") != reading.reading_value:
        reading.reading_1 = reading.reading_value


def get_numeric_measurements(reading):
    sync_numeric_reading_fields(reading)
    measurements = []

    for index in range(1, 11):
        raw_value = normalize_text(reading.get(f"reading_{index}"))
        if not raw_value:
            continue
        numeric_value = get_numeric_limit(raw_value)
        if numeric_value is None:
            return None
        measurements.append(numeric_value)

    if measurements:
        return measurements

    primary_value = normalize_text(reading.reading_value)
    if not primary_value:
        return []

    numeric_value = get_numeric_limit(primary_value)
    if numeric_value is None:
        return None

    return [numeric_value]


def evaluate_numeric_row_status(reading):
    measurements = get_numeric_measurements(reading)
    if measurements is None:
        return None

    if not measurements:
        return None

    min_value = get_numeric_limit(reading.min_value)
    max_value = get_numeric_limit(reading.max_value)
    if min_value is None or max_value is None:
        return None

    return all(min_value <= value <= max_value for value in measurements)


def validate_rm_reference_source(doc):
    if doc.inspection_type != "Incoming" or doc.reference_type != "Purchase Invoice":
        if (
            doc.inspection_type == "Incoming"
            and doc.reference_type == "Purchase Receipt"
            and is_rm_quality_context(doc)
            and doc.reference_name
            and doc.item_code
        ):
            from calco_erp.calco_quality.quality_inspection_queries import (
                get_pending_rm_reference_validation_message,
                is_pending_rm_purchase_receipt_candidate,
            )

            if not is_pending_rm_purchase_receipt_candidate(
                doc.reference_name,
                doc.item_code,
                doc.batch_no,
            ):
                frappe.throw(get_pending_rm_reference_validation_message())
        return

    if not is_rm_quality_context(doc):
        return

    frappe.throw(_("Raw Material incoming Quality Inspection must use Purchase Receipt as the Reference Type."))


def is_rm_quality_context(doc):
    if (doc.quality_inspection_template or "").startswith("Calco RM QC -"):
        return True

    if doc.item_code and frappe.db.exists("RM Testing Standard", {"rm_item": doc.item_code, "is_active": 1}):
        return True

    return False


@frappe.whitelist()
def get_rm_reading_context(item_code, specifications=None):
    if not item_code:
        return {}

    if isinstance(specifications, str):
        specifications = frappe.parse_json(specifications)

    requested_specs = {normalize_text(spec) for spec in (specifications or []) if normalize_text(spec)}

    standards = frappe.get_all(
        "RM Testing Standard",
        filters={"rm_item": item_code, "is_active": 1},
        fields=[
            "testing_type",
            "acceptable_min",
            "acceptable_max",
            "approval_rule",
        ],
        limit_page_length=0,
        order_by="modified desc",
    )

    standards_by_spec = build_rm_standard_lookup(standards)
    result = {}

    if requested_specs:
        for spec in requested_specs:
            row = get_matching_rm_standard(spec, standards_by_spec)
            if not row:
                continue

            payload = build_rm_context_payload(row)
            add_rm_context_aliases(result, spec, payload)
            add_rm_context_aliases(result, row.testing_type, payload)
    else:
        for row in standards:
            payload = build_rm_context_payload(row)
            add_rm_context_aliases(result, row.testing_type, payload)

    return result
