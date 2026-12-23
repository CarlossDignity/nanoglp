"""Export the current samples and test records into the Study Status layout."""

from copy import copy
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

_TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "study_status_export.xlsx"
_STATUS = {
    "EXPECTED": "Beklenen",
    "PLANNED": "Planlanan",
    "ONGOING": "Devam eden",
    "REPORTING": "Rapor aşamasında",
    "COMPLETED": "Tamamlandı",
    "CANCELLED": "İptal",
}


def _date(value):
    return date.fromisoformat(value) if value else None


def _analyses(record):
    label = record.get("requested_test_label")
    if label:
        return label
    selected = [
        test.get("display_label") or test.get("raw_label") or test.get("name")
        for test in record.get("document_requested_tests", ())
        if test.get("mark_status") == "CHECKED"
    ]
    return "\n".join(dict.fromkeys(filter(None, selected))) or record.get("requested_analysis")


def _contacts(record):
    return "\n".join(
        " / ".join(filter(None, (person.get("name"), person.get("email"))))
        for person in record.get("contacts", ())
    ) or None


def _study_code(record):
    return record.get("official_study_code", record.get("display_study_code"))


def _glp_values(record, number):
    dates = record["dates"]
    return (
        record.get("serial_no") or number, _analyses(record), record.get("test_item_name"),
        record.get("study_director_name"), record.get("billing_company"), record.get("sponsor_name"),
        _contacts(record), _study_code(record), record.get("sales_manager"), record.get("quote_no"),
        _date(record.get("istanbul_arrival_date")), _date(record.get("lab_arrival_date")),
        record.get("test_item_code"), record.get("test_laboratory"), record.get("received_quantity"),
        record.get("animal_consumable_status"), _date(record.get("animal_procurement_date")),
        _date(dates.get("start")), _date(dates.get("experiment_start")), _date(dates.get("experiment_end")),
        _date(dates.get("draft_report")), record.get("payment_status"), _date(dates.get("final_report")),
        record["glp_type"], _STATUS.get(record["status"]), record.get("sample_note"), None,
    )


def _non_glp_values(record, number):
    dates = record["dates"]
    return (
        record.get("serial_no") or number, record.get("billing_company") or record.get("sponsor_name"),
        _contacts(record), record.get("quote_no"), record.get("sales_manager"), None, None, _analyses(record),
        record.get("test_laboratory"), record.get("study_director_name"), _date(record.get("study_agreement_date")),
        record.get("test_item_name"), record.get("received_quantity"), _study_code(record),
        _date(dates.get("experiment_start")), _date(dates.get("experiment_end")),
        _date(dates.get("end")), None, _date(dates.get("final_report")), record.get("sample_note"),
    )


def _populate(sheet, first, records, values_for, colors, width):
    styles = [copy(sheet.cell(first, col)._style) for col in range(1, width + 1)]
    row_height = sheet.row_dimensions[first].height
    for number, record in enumerate(records, 1):
        row = first + number - 1
        sheet.row_dimensions[row].height = row_height
        for col, value in enumerate(values_for(record, number), 1):
            cell = sheet.cell(row, col)
            cell._style = copy(styles[col - 1])
            status_fill = colors.get(record["status"])
            if status_fill is not None:
                cell.fill = status_fill
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"
            else:
                cell.value = value
            if isinstance(value, date):
                cell.number_format = "dd.mm.yyyy"
    if sheet.auto_filter.ref:
        sheet.auto_filter.ref = f"A{first - 1}:Y{first - 1 + len(records)}"


def build_study_status_workbook(items) -> bytes:
    workbook = load_workbook(_TEMPLATE)
    glp, non_glp = workbook.worksheets
    records = [row for item in items for row in (
        ([] if item.get("request_only") else [item]) + item.get("test_records", [])
    )]
    glp_rows, non_glp_rows = [], []
    for record in records:
        (non_glp_rows if record["glp_type"] == "NON-GLP" else glp_rows).append(record)
    glp_colors = {key: copy(glp[f"A{row}"].fill) for key, row in {
        "PLANNED": 8, "ONGOING": 2, "REPORTING": 2, "EXPECTED": 3, "COMPLETED": 4, "CANCELLED": 5,
    }.items()}
    non_glp_colors = {key: copy(non_glp[f"B{row}"].fill) for key, row in {
        "EXPECTED": 1, "PLANNED": 2, "ONGOING": 3, "REPORTING": 3, "COMPLETED": 4, "CANCELLED": 5,
    }.items()}
    _populate(glp, 8, glp_rows, _glp_values, glp_colors, 27)
    _populate(non_glp, 7, non_glp_rows, _non_glp_values, non_glp_colors, 20)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
