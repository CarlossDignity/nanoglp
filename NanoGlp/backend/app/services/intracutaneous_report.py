"""Project verified digital readings into the intracutaneous draft report."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


ACCLIMATIZATION_DAYS = range(-5, 0)
TREATMENT_DAYS = range(4)


def _verified_forms(fields: list[dict[str, Any]]) -> dict[str, dict[tuple[int | None, str], dict[str, str]]]:
    forms: dict[str, dict[tuple[int | None, str], dict[str, str]]] = {}
    for field in fields:
        if not field.get("verified") or field.get("preview_manual_value") is None:
            continue
        row = forms.setdefault(field["form_code"], {}).setdefault((field.get("day"), field["row_key"]), {})
        row[field["field_key"]] = str(field["preview_manual_value"]).strip()
    return forms


def _range(values: dict[str, str], low_key: str, high_key: str, unit: str) -> str | None:
    low = values.get(low_key)
    high = values.get(high_key)
    if not low or not high:
        return None
    try:
        minimum, maximum = Decimal(low.replace(",", ".")), Decimal(high.replace(",", "."))
        if not (minimum.is_finite() and maximum.is_finite() and minimum <= maximum):
            return None
        if unit == "%" and not (0 <= minimum <= maximum <= 100):
            return None
    except InvalidOperation:
        return None
    return f"{low} – {high} {unit}"


def _mortality(rows, animal_count: int | None) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    by_day = {day: row for (day, _), row in rows.items()}
    if animal_count and animal_count > 0:
        summary["animal_range"] = f"01 to {animal_count:02d}"
    for phase, days in (("acclimatization", ACCLIMATIZATION_DAYS), ("treatment", TREATMENT_DAYS)):
        summary[f"{phase}_day_range"] = f"(Day {days.start} to {days.stop - 1})"
        if not animal_count or animal_count < 1:
            continue
        daily_counts = []
        for day in days:
            record = by_day.get(day, {})
            checks = (record.get("morning_mortality", "").upper(), record.get("evening_mortality", "").upper())
            count_text = record.get("dead_count", "")
            if any(check not in {"H", "E"} for check in checks):
                break
            try:
                count = int(count_text)
            except ValueError:
                break
            if count < 0 or (count > 0) != ("E" in checks):
                break
            daily_counts.append(count)
        if len(daily_counts) == len(days) and sum(daily_counts) <= animal_count:
            summary[f"{phase}_mortality"] = "Mortality"
            summary[f"{phase}_incidences"] = f"{sum(daily_counts)}/{animal_count}"
    return summary


def _clinical(rows, animal_count: int | None, sex: str | None) -> dict[str, Any]:
    grid: dict[str, dict[str, str]] = {}
    for (day, row_key), row in rows.items():
        if day is None or not row_key.startswith("ANIMAL-"):
            continue
        status = row.get("clinical_status", "").casefold()
        code = {"normal": "1", "anormal": "Abnormal"}.get(status)
        if code:
            grid.setdefault(row_key.removeprefix("ANIMAL-"), {})[str(day)] = code

    summary: dict[str, Any] = {
        "sex": sex,
        "acclimatization_days": list(ACCLIMATIZATION_DAYS),
        "treatment_days": list(TREATMENT_DAYS),
        "grid": grid,
    }
    if not animal_count or animal_count < 1:
        return summary
    animals = [f"{n:02d}" for n in range(1, animal_count + 1)]
    summary["animal_range"] = f"01 to {animal_count:02d}"
    for phase, days in (("acclimatization", ACCLIMATIZATION_DAYS), ("treatment", TREATMENT_DAYS)):
        summary[f"{phase}_day_range"] = f"(Day {days.start} to {days.stop - 1})"
        phase_values = [[grid.get(animal, {}).get(str(day)) for day in days] for animal in animals]
        if all(all(values) for values in phase_values):
            abnormal = sum("Abnormal" in values for values in phase_values)
            summary[f"{phase}_sign"] = "Abnormal" if abnormal else "Normal"
            summary[f"{phase}_frequency"] = f"{abnormal or animal_count}/{animal_count}"
    return summary


def _display_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        if "." in value:
            day, month, year = map(int, value.split("."))
            recorded = date(year, month, day)
        else:
            recorded = date.fromisoformat(value)
    except ValueError:
        return None
    return recorded.strftime("%d.%m.%Y")


def _extraction(rows) -> dict[str, Any]:
    records = {row_key: row for (_, row_key), row in rows.items()}
    polar = records.get("SOLVENT-POLAR", {})
    nonpolar = records.get("SOLVENT-NONPOLAR", {})
    start = _display_date(polar.get("start_date"))
    end = _display_date(polar.get("end_date"))
    common_start = start if start == _display_date(nonpolar.get("start_date")) else None
    common_end = end if end == _display_date(nonpolar.get("end_date")) else None
    table_rows = []
    for record in (nonpolar, polar):
        table_rows.extend((
            ("NA", record.get("control_volume_ml"), common_start, common_end, record.get("control_condition")),
            (record.get("surface_area_cm2"), record.get("extract_volume_ml"), common_start, common_end,
             record.get("extract_condition")),
        ))

    summary: dict[str, Any] = {"table_rows": table_rows}
    notes = []
    for solvent, label in (("SOLVENT-POLAR", "Polar"), ("SOLVENT-NONPOLAR", "Non-polar")):
        record = records.get(solvent, {})
        measurements = [
            f"{record[key]} {unit}"
            for key, unit in (("solvent_volume_ml", "mL solvent"), ("extraction_temp_c", "°C"), ("extraction_duration_h", "h"))
            if record.get(key)
        ]
        for key, common, label_date in (("start_date", common_start, "start"), ("end_date", common_end, "end")):
            day = _display_date(record.get(key))
            if day and not common:
                measurements.append(f"{label_date} {day}")
        if measurements:
            notes.append(f"{label}: {', '.join(measurements)}")
    summary["conditions_note"] = " | ".join(notes)

    if polar.get("extraction_duration_h") and polar["extraction_duration_h"] == nonpolar.get("extraction_duration_h"):
        summary["actual_duration_en"] = f"{polar['extraction_duration_h']} h"
    if polar.get("extract_volume_ml") and polar["extract_volume_ml"] == nonpolar.get("extract_volume_ml"):
        summary["extract_volume_ml"] = polar["extract_volume_ml"]
    return summary


def build_verified_form_summaries(fields: list[dict[str, Any]], animal_count: int | None) -> dict[str, dict[str, Any]]:
    """Use independently verified manual data. Keep absent measurements unset."""
    data = _verified_forms(fields)
    acceptance = next(iter(data.get("FM083", {}).values()), {})
    count = acceptance.get("animal_count", "")
    verified_count = int(count) if count.isascii() and count.isdigit() and int(count) > 0 else None
    sex = {"erkek": "Male", "dişi": "Female", "karışık": "Mixed"}.get(acceptance.get("sex", "").casefold())
    room = next(iter(data.get("FM024", {}).values()), {})
    return {
        "FM083": {"animal_count": verified_count, "sex": sex},
        "FM024": {
            "temperature_range": _range(room, "temp_min_c", "temp_max_c", "°C"),
            "humidity_range": _range(room, "humidity_min_pct", "humidity_max_pct", "%"),
        },
        "FM090": _mortality(data.get("FM090", {}), animal_count or verified_count),
        "FM091": _clinical(data.get("FM091", {}), animal_count or verified_count, sex),
        "FM219": {"by_animal": {
            row_key.removeprefix("ANIMAL-"): row
            for (_, row_key), row in data.get("FM219", {}).items()
            if row_key.startswith("ANIMAL-")
        }},
        "FM225": _extraction(data.get("FM225", {})),
    }
