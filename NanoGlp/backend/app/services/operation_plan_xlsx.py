from collections import defaultdict
from datetime import date, datetime, time, timedelta
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, selectinload

from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep, StepStatus
from app.services.study_schedule import (
    INTRACUTANEOUS_APPLICATION_ORDER,
    INTRACUTANEOUS_CODE,
    acclimatization_observation_days,
)

STUDY_LABELS = {
    "DRAFT": "TASLAK",
    "APPROVED": "Onaylı",
    "IN_PROGRESS": "Devam ediyor",
    "REPORTING": "Raporlama",
    "COMPLETED": "Tamamlandı",
    "CANCELLED": "İptal",
}
STEP_LABELS = {
    "PENDING": "Bekliyor",
    "IN_PROGRESS": "Devam ediyor",
    "COMPLETED": "Tamamlandı",
    "DELAYED": "Gecikti",
    "CANCELLED": "İptal",
}
HEADERS = [
    "Tarih",
    "Çalışma kodu",
    "Görev",
    "Çalışma günü",
    "Planlanan başlangıç",
    "Planlanan bitiş",
    "Güne düşen başlangıç",
    "Güne düşen bitiş",
    "Güne düşen süre (dk)",
    "Sorumlu personeller",
    "Çalışma durumu",
    "Görev durumu",
]


def export_operation_plan(
    db: Session, target_date: date, view: str, study_code: str | None = None
):
    selected_study = (
        db.query(Study)
        .filter(
            or_(Study.study_code == study_code, Study.official_study_code == study_code),
            Study.status != StudyStatus.CANCELLED,
        )
        .first()
        if study_code else None
    )
    if view == "study":
        st_obj = selected_study
        st_steps = (
            db.query(StudyStep)
            .filter(StudyStep.study_id == st_obj.id, StudyStep.status != StepStatus.CANCELLED)
            .all()
            if st_obj
            else []
        )
        start = (
            (st_obj.acclimatization_start_date or st_obj.target_start_date)
            if st_obj and (st_obj.acclimatization_start_date or st_obj.target_start_date)
            else (min(s.planned_start.date() for s in st_steps) if st_steps else target_date)
        )
        end_inclusive = (
            st_obj.target_end_date
            if st_obj and st_obj.target_end_date
            else (max(s.planned_end.date() for s in st_steps) if st_steps else start)
        )
        end = max(start + timedelta(days=1), end_inclusive + timedelta(days=1))
    else:
        start = (
            target_date - timedelta(days=target_date.weekday())
            if view == "weekly"
            else target_date
        )
        end = start + timedelta(days=7 if view == "weekly" else 1)
    period_start, period_end = datetime.combine(start, time.min), datetime.combine(
        end, time.min
    )
    query = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.study), selectinload(StudyStep.assignees))
        .filter(
            Study.status != StudyStatus.CANCELLED,
            StudyStep.status != StepStatus.CANCELLED,
            StudyStep.planned_start < period_end,
            StudyStep.planned_end > period_start,
        )
        .order_by(StudyStep.planned_start, Study.study_code, StudyStep.id)
    )
    if study_code is not None:
        if selected_study is not None:
            query = query.filter(Study.id == selected_study.id)
        else:
            query = query.filter(or_(Study.study_code == study_code, Study.official_study_code == study_code))
    steps = query.all()

    from app.services.protocol_registry import ACUTE_CODE, SENSITIZATION_CODE, resolve_protocol

    timed_study_ids = {step.study_id for step in steps}
    applications = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.study))
        .filter(
            Study.template_code.in_([INTRACUTANEOUS_CODE, ACUTE_CODE, SENSITIZATION_CODE]),
            Study.status != StudyStatus.CANCELLED,
            StudyStep.status != StepStatus.CANCELLED,
            StudyStep.step_order == INTRACUTANEOUS_APPLICATION_ORDER,
            or_(
                Study.id.in_(timed_study_ids),
                and_(Study.acclimatization_start_date < end, StudyStep.planned_start >= period_start),
                and_(Study.acclimatization_start_date < end, Study.target_end_date >= start),
            ),
        )
        .order_by(StudyStep.planned_start, StudyStep.id)
    )
    if study_code is not None:
        if selected_study is not None:
            applications = applications.filter(Study.id == selected_study.id)
        else:
            applications = applications.filter(or_(Study.study_code == study_code, Study.official_study_code == study_code))
    day_zero = {}
    daily_checks = defaultdict(list)
    existing_step_days = {(step.study_id, step.planned_start.date()) for step in steps}
    for application in applications.all():
        study = application.study
        if study.id in day_zero:
            continue
        application_date = application.planned_start.date()
        day_zero[study.id] = application_date
        tpl_code = getattr(study, "template_code", None) or INTRACUTANEOUS_CODE
        if study.acclimatization_start_date:
            observation_start = max(start, study.acclimatization_start_date)
            if tpl_code == INTRACUTANEOUS_CODE:
                for day in acclimatization_observation_days(observation_start, min(end, application_date)):
                    daily_checks[day].append((study, (day - application_date).days, "Günlük aklimatizasyon gözlemi"))
            elif tpl_code in (ACUTE_CODE, SENSITIZATION_CODE):
                study_end_dt = min(end, (study.target_end_date or application_date) + timedelta(days=1))
                cur = observation_start
                while cur < study_end_dt:
                    rel_day = (cur - application_date).days
                    if (study.id, cur) not in existing_step_days:
                        if tpl_code == ACUTE_CODE:
                            label = "Kafes yanı gözlem (1×), yem/dışkı ve mortalite/morbidite (2×)"
                        else:
                            if rel_day == 5:
                                label = "Skapular bölge tıraş / hazırlık ve günlük klinik + mortalite (2×)"
                            elif rel_day == 6:
                                label = "Koşullu %10 SDS ön hazırlık (gerekirse) ve günlük klinik + mortalite (2×)"
                            elif rel_day == 20:
                                label = "Sol/sağ flank tıraş / hazırlık ve günlük klinik + mortalite (2×)"
                            elif rel_day == 22:
                                label = "Challenge yamasının çıkarılması (24s) ve günlük klinik + mortalite (2×)"
                            else:
                                label = "Günlük kafes yanı klinik gözlem (1×) ve mortalite/morbidite (2×)"
                        daily_checks[cur].append((study, rel_day, label))
                    cur += timedelta(days=1)

    scoped_studies = list({step.study for step in steps if step.study is not None})
    has_ic_scope = any(
        (getattr(st, "template_code", None) or INTRACUTANEOUS_CODE) == INTRACUTANEOUS_CODE
        for st in scoped_studies
    )
    has_acute_scope = any(getattr(st, "template_code", None) == ACUTE_CODE for st in scoped_studies)
    has_sens_scope = any(getattr(st, "template_code", None) == SENSITIZATION_CODE for st in scoped_studies)
    has_provisional_scope = any(
        resolve_protocol(st).schedule_mode == "DRAFT_PROVISIONAL"
        for st in scoped_studies
    )
    day_note_parts = ["Saatler: Europe/Istanbul (UTC+03:00). Yalnız planlanan saatler gösterilir, gerçekleşmeler dahil değildir."]
    if has_ic_scope:
        day_note_parts.append("İntrakütanöz Gün 0, uygulama tarihidir.")
    if has_acute_scope:
        day_note_parts.append("Akut Sistemik Toksisite Gün -5 aklimatizasyon başlangıcı, Gün 0 tek doz uygulama, Gün 3 terminasyon günüdür.")
    if has_sens_scope:
        day_note_parts.append("Sensitizasyon (GPMT) Gün 0 intradermal indüksiyon, Gün 7 topikal indüksiyon, Gün 21 challenge, Gün 24 son gözlem günüdür.")
    if has_provisional_scope:
        day_note_parts.append("Taslak modundaki testlerin sabit görev günleri henüz teyit aşamasındadır.")

    wb = Workbook()
    ws = wb.active
    ws.title = "Operasyon Planı"
    title_prefix = "Çalışma Takvimi (Study Schedule)" if view == "study" else f"{'Haftalık' if view == 'weekly' else 'Günlük'} Operasyon Planı"
    meta = [
        title_prefix,
        f"Dönem: {start.isoformat()} – {(end - timedelta(days=1)).isoformat()} (dahil)",
        f"Çalışma filtresi: {selected_study.display_study_code if selected_study else (study_code or 'Tüm çalışmalar')}",
        " ".join(day_note_parts),
        "Gece/hafta sınırını aşan görevler günlere bölünür; süre [başlangıç, bitiş) aralığına aittir.",
        "Süre planlanan göreve aittir, cihaz rezervasyonu eklenmez. İptal kayıtları dahil değildir."
        + (" Günlük aklimatizasyon gözleminin saati ve personeli ayrıca belirlenir." if has_ic_scope else ""),
    ]
    for row, value in enumerate(meta, 1):
        ws.cell(row, 1, value)
        ws.merge_cells(
            start_row=row, start_column=1, end_row=row, end_column=len(HEADERS)
        )
    ws.append([])
    ws.append(HEADERS)
    day = start
    while day < end:
        day_start = datetime.combine(day, time.min)
        day_end = day_start + timedelta(days=1)
        for step in steps:
            clipped_start = max(step.planned_start, day_start)
            clipped_end = min(step.planned_end, day_end)
            if clipped_start >= clipped_end:
                continue
            study_status, step_status = step.study.status.value, step.status.value
            application_date = day_zero.get(step.study_id)
            display_day = (day - application_date).days if application_date else step.study_day
            ws.append(
                [
                    day,
                    step.study.display_study_code,
                    step.step_name,
                    display_day,
                    step.planned_start,
                    step.planned_end,
                    clipped_start,
                    clipped_end,
                    int((clipped_end - clipped_start).total_seconds() // 60),
                    ", ".join(u.full_name for u in step.assignees) or "Atanmamış",
                    f"{STUDY_LABELS.get(study_status, 'Bilinmeyen')} ({study_status})",
                    f"{STEP_LABELS.get(step_status, 'Bilinmeyen')} ({step_status})",
                ]
            )
        for study, display_day, check_label in daily_checks[day]:
            study_status = study.status.value
            ws.append([
                day, study.display_study_code, check_label, display_day,
                None, None, None, None, None, "Belirlenecek",
                f"{STUDY_LABELS.get(study_status, 'Bilinmeyen')} ({study_status})",
                "Plan kontrolü",
            ])
        day += timedelta(days=1)
    last_task_row = ws.max_row
    if last_task_row == 8:
        ws.cell(9, 1, "Seçilen dönemde ve kapsamda görev bulunmuyor.")
        ws.merge_cells(start_row=9, start_column=1, end_row=9, end_column=len(HEADERS))
    for row in ws:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws["A1"].font = Font(size=16, bold=True, color="17365D")
    for cell in ws[8]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row in range(9, last_task_row + 1):
        ws.cell(row, 1).number_format = "dd.mm.yyyy"
        for col in range(5, 9):
            ws.cell(row, col).number_format = "dd.mm.yyyy hh:mm"
        if row % 2:
            for cell in ws[row]:
                cell.fill = PatternFill("solid", fgColor="F0F4F8")
    for col, width in enumerate([14, 23, 40, 14, 22, 22, 22, 22, 19, 40, 28, 28], 1):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "E9"
    ws.auto_filter.ref = f"A8:L{max(8, last_task_row)}"
    ws.print_title_rows = "1:8"
    ws.print_options.horizontalCentered = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream, f"operasyon-plani-{view}-{start.isoformat()}.xlsx"
