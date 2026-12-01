# Developer & Designer: Vioniqa
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
import re
import smtplib
import threading
import time as time_mod
from typing import Any, Optional

from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.notifications import RawDataComplianceAlert, RawDataNotificationConfig
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep
from app.models.user import User
from app.services import raw_data_verification as raw_svc
from app.utils.facility_time import FACILITY_TZ

ALERT_MISSING_RAW_DATA = "MISSING_RAW_DATA"
ALERT_MISSING_SCAN = "MISSING_SCAN"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_VAR_RE = re.compile(r"\{([a-z_]+)\}")
_SYNC_LOCK = threading.Lock()
_LAST_SYNC_MONO: float = 0.0
_LAST_SYNC_DB_URL: str = ""
MAX_EMAILS_PER_SYNC = 20


def invalidate_compliance_sync_cache() -> None:
    global _LAST_SYNC_MONO
    _LAST_SYNC_MONO = 0.0

DEFAULT_EMAIL_SUBJECT_TEMPLATE = "[NanoLab GLP] {eksik_tur} ({eskalasyon_saat} Saat Gecikme) — {calisma_kodu}"

DEFAULT_EMAIL_BODY_TEMPLATE = (
    "Merhaba,\n\n"
    "Bu e-posta, NanoLab GLP Ham Veri & Tarama yüklemelerinin {eskalasyon_saat} Saat geciktiğini bildirmek için otomatik gönderilmiştir.\n\n"
    "Çalışan : {calisan}\n"
    "Bildirilen Çalışma : {calisma_kodu}\n"
    "Eksik Veri : {form_kodu} {sayfa_adi} {eksik_detay}\n\n"
    "NanoLab GLP Yönetim Sistemi"
)

TEMPLATE_VARIABLES = [
    {"key": "calisan", "label": "Çalışan", "example": "Ezgi Nur AKIN"},
    {"key": "calisma_kodu", "label": "Çalışma Kodu", "example": "GLP2026-001"},
    {"key": "form_kodu", "label": "Form Kodu", "example": "FM.084"},
    {"key": "form_adi", "label": "Form Adı", "example": "FM.084 — Vücut Ağırlığı Kaydı"},
    {"key": "sayfa_adi", "label": "Aşama / Sayfa", "example": "Aklimatizasyon Tartımı (Gün -5)"},
    {"key": "eksik_tur", "label": "Eksik Türü", "example": "Ham Veri Eksik / Tarama Dosyası Eksik"},
    {"key": "eksik_detay", "label": "Eksik Açıklaması", "example": "ham verisi girilmedi. / tarama dosyası yüklenmedi."},
    {"key": "eskalasyon_saat", "label": "Eskalasyon Saati", "example": "24"},
    {"key": "gecen_saat", "label": "Geçen Süre (Saat)", "example": "26"},
    {"key": "planlanan_tarih", "label": "Planlanan Tarih", "example": "26.11.2026"},
    {"key": "bildirim_mesaji", "label": "Tam Sistem Mesajı", "example": "Ezgi Nur AKIN, GLP2026-001..."},
]


def _format_short_form_code(form_code: str, form_title: Optional[str] = None) -> str:
    raw = str(form_code or "").strip().upper()
    m = re.match(r"^FM\.?(\d+)$", raw)
    if m:
        return f"FM.{m.group(1)}"
    if form_title and "—" in form_title:
        lead = form_title.split("—", 1)[0].strip()
        if lead:
            return lead
    return raw or str(form_title or "").strip()


def _render_email_template(template: str, context: dict[str, Any]) -> str:
    def _replace(match: re.Match) -> str:
        key = match.group(1)
        if key in context:
            return str(context[key])
        return match.group(0)

    return _VAR_RE.sub(_replace, template)


def _build_alert_template_context(
    alert: RawDataComplianceAlert,
    *,
    escalation_hours: int,
    hours_overdue: int,
) -> dict[str, str]:
    is_missing_raw = alert.alert_type == ALERT_MISSING_RAW_DATA
    eksik_tur = "Ham Veri Eksik" if is_missing_raw else "Tarama Dosyası Eksik"
    eksik_detay = "ham verisi girilmedi." if is_missing_raw else "tarama dosyası yüklenmedi."
    planned_str = alert.planned_date.strftime("%d.%m.%Y") if alert.planned_date else "-"
    return {
        "calisan": alert.responsible_user_name or "Sorumlu Personel",
        "calisma_kodu": alert.study_code or "-",
        "form_kodu": _format_short_form_code(alert.form_code, alert.form_title),
        "form_adi": alert.form_title or alert.form_code or "-",
        "sayfa_adi": alert.page_label or alert.page_key or "-",
        "eksik_tur": eksik_tur,
        "eksik_detay": eksik_detay,
        "eskalasyon_saat": str(escalation_hours),
        "gecen_saat": str(hours_overdue),
        "planlanan_tarih": planned_str,
        "bildirim_mesaji": alert.message or "",
    }


def _utc_now() -> datetime:
    return raw_svc._server_utc_now()


def _facility_now() -> datetime:
    return raw_svc._server_facility_now()


def _local_midnight_to_utc(d: date) -> datetime:
    dt_local = datetime.combine(d, time.min, tzinfo=FACILITY_TZ)
    return dt_local.astimezone(timezone.utc).replace(tzinfo=None)


def _parse_iso_utc(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def get_or_create_notification_config(db: Session) -> RawDataNotificationConfig:
    cfg = db.query(RawDataNotificationConfig).filter(RawDataNotificationConfig.id == 1).first()
    if cfg is not None:
        return cfg

    cfg = RawDataNotificationConfig(
        id=1,
        in_app_recipient_user_ids=[],
        email_recipient_user_ids=[],
        extra_email_addresses=[],
        cc_email_addresses=[],
        email_escalation_hours=24,
        email_subject_template=DEFAULT_EMAIL_SUBJECT_TEMPLATE,
        email_body_template=DEFAULT_EMAIL_BODY_TEMPLATE,
        smtp_port=settings.SMTP_PORT or 587,
        smtp_use_tls=bool(settings.SMTP_USE_TLS),
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg


def _resolve_smtp_settings(cfg: RawDataNotificationConfig) -> dict[str, Any]:
    host = (cfg.smtp_host or settings.SMTP_HOST or "").strip()
    port = int(cfg.smtp_port or settings.SMTP_PORT or 587)
    username = (cfg.smtp_username or settings.SMTP_USERNAME or "").strip()
    password = (cfg.smtp_password or settings.SMTP_PASSWORD or "").strip()
    from_email = (cfg.smtp_from_email or settings.SMTP_FROM_EMAIL or username or "noreply@nanolab-glp.local").strip()
    use_tls = bool(cfg.smtp_use_tls if cfg.smtp_host else settings.SMTP_USE_TLS)
    return {
        "configured": bool(host),
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_email": from_email,
        "use_tls": use_tls,
    }


def _send_email_smtp(
    smtp_cfg: dict[str, Any],
    recipients: list[str],
    subject: str,
    body_text: str,
    cc_recipients: Optional[list[str]] = None,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_cfg["from_email"]
    msg["To"] = ", ".join(recipients)
    to_lower = {r.strip().lower() for r in recipients if r and r.strip()}
    clean_cc: list[str] = []
    seen_cc: set[str] = set()
    for raw_cc in cc_recipients or []:
        em = str(raw_cc or "").strip()
        if em and _EMAIL_RE.match(em) and em.lower() not in to_lower and em.lower() not in seen_cc:
            seen_cc.add(em.lower())
            clean_cc.append(em)
    if clean_cc:
        msg["Cc"] = ", ".join(clean_cc)
    msg.set_content(body_text)

    port = int(smtp_cfg["port"] or 587)
    if port == 465:
        with smtplib.SMTP_SSL(smtp_cfg["host"], port, timeout=15) as server:
            server.ehlo()
            if smtp_cfg["username"] and smtp_cfg["password"]:
                server.login(smtp_cfg["username"], smtp_cfg["password"])
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_cfg["host"], port, timeout=15) as server:
            server.ehlo()
            if smtp_cfg["use_tls"]:
                server.starttls()
                server.ehlo()
            if smtp_cfg["username"] and smtp_cfg["password"]:
                server.login(smtp_cfg["username"], smtp_cfg["password"])
            server.send_message(msg)


def _resolve_cc_recipients(cfg: RawDataNotificationConfig, exclude_recipients: Optional[list[str]] = None) -> list[str]:
    excluded = {str(r).strip().lower() for r in (exclude_recipients or []) if r}
    cc_list: list[str] = []
    seen: set[str] = set()
    for raw_em in cfg.cc_email_addresses or []:
        em = str(raw_em or "").strip()
        if em and _EMAIL_RE.match(em) and em.lower() not in excluded and em.lower() not in seen:
            seen.add(em.lower())
            cc_list.append(em)
    return cc_list


def _resolve_email_recipients(db: Session, cfg: RawDataNotificationConfig) -> list[str]:
    emails: list[str] = []
    seen: set[str] = set()

    uid_list = [int(uid) for uid in (cfg.email_recipient_user_ids or []) if str(uid).isdigit()]
    if uid_list:
        users = (
            db.query(User)
            .filter(User.id.in_(uid_list), User.is_active == True)  # noqa: E712
            .all()
        )
        for u in users:
            em = str(u.email or "").strip()
            if em and _EMAIL_RE.match(em) and em.lower() not in seen:
                seen.add(em.lower())
                emails.append(em)

    for raw_em in cfg.extra_email_addresses or []:
        em = str(raw_em or "").strip()
        if em and _EMAIL_RE.match(em) and em.lower() not in seen:
            seen.add(em.lower())
            emails.append(em)

    return emails


def update_notification_config(
    db: Session,
    actor: User,
    *,
    in_app_recipient_user_ids: Optional[list[int]] = None,
    email_recipient_user_ids: Optional[list[int]] = None,
    extra_email_addresses: Optional[list[str]] = None,
    cc_email_addresses: Optional[list[str]] = None,
    email_escalation_hours: Optional[int] = None,
    email_subject_template: Optional[str] = None,
    email_body_template: Optional[str] = None,
    smtp_host: Optional[str] = None,
    smtp_port: Optional[int] = None,
    smtp_username: Optional[str] = None,
    smtp_password: Optional[str] = None,
    smtp_from_email: Optional[str] = None,
    smtp_use_tls: Optional[bool] = None,
) -> RawDataNotificationConfig:
    cfg = get_or_create_notification_config(db)
    old_snapshot = {
        "in_app_recipient_user_ids": list(cfg.in_app_recipient_user_ids or []),
        "email_recipient_user_ids": list(cfg.email_recipient_user_ids or []),
        "extra_email_addresses": list(cfg.extra_email_addresses or []),
        "cc_email_addresses": list(cfg.cc_email_addresses or []),
        "email_escalation_hours": cfg.email_escalation_hours,
        "smtp_host": cfg.smtp_host,
        "smtp_port": cfg.smtp_port,
    }

    valid_uids = {u[0] for u in db.query(User.id).filter(User.is_active == True).all()}  # noqa: E712

    if in_app_recipient_user_ids is not None:
        clean_in_app = []
        for uid in in_app_recipient_user_ids:
            if int(uid) in valid_uids and int(uid) not in clean_in_app:
                clean_in_app.append(int(uid))
        cfg.in_app_recipient_user_ids = clean_in_app

    if email_recipient_user_ids is not None:
        clean_email = []
        for uid in email_recipient_user_ids:
            if int(uid) in valid_uids and int(uid) not in clean_email:
                clean_email.append(int(uid))
        cfg.email_recipient_user_ids = clean_email

    if extra_email_addresses is not None:
        clean_extra = []
        for raw_em in extra_email_addresses:
            em = str(raw_em or "").strip()
            if em and _EMAIL_RE.match(em) and em.lower() not in {x.lower() for x in clean_extra}:
                clean_extra.append(em)
        cfg.extra_email_addresses = clean_extra

    if cc_email_addresses is not None:
        clean_cc = []
        for raw_em in cc_email_addresses:
            em = str(raw_em or "").strip()
            if em and _EMAIL_RE.match(em) and em.lower() not in {x.lower() for x in clean_cc}:
                clean_cc.append(em)
        cfg.cc_email_addresses = clean_cc

    if email_escalation_hours is not None:
        hrs = max(1, min(168, int(email_escalation_hours)))
        cfg.email_escalation_hours = hrs

    if email_subject_template is not None:
        cfg.email_subject_template = email_subject_template.strip() or DEFAULT_EMAIL_SUBJECT_TEMPLATE

    if email_body_template is not None:
        cfg.email_body_template = email_body_template.strip() or DEFAULT_EMAIL_BODY_TEMPLATE

    if smtp_host is not None:
        cfg.smtp_host = smtp_host.strip() or None
    if smtp_port is not None:
        cfg.smtp_port = max(1, min(65535, int(smtp_port)))
    if smtp_username is not None:
        cfg.smtp_username = smtp_username.strip() or None
    if smtp_password is not None and smtp_password != "********":
        cfg.smtp_password = smtp_password.strip() or None
    if smtp_from_email is not None:
        cfg.smtp_from_email = smtp_from_email.strip() or None
    if smtp_use_tls is not None:
        cfg.smtp_use_tls = bool(smtp_use_tls)

    cfg.updated_by_id = actor.id
    cfg.updated_by_name = actor.full_name
    cfg.updated_at = _utc_now()

    db.add(
        AuditLog(
            user_id=actor.id,
            user_email=actor.email,
            entity_name="RawDataNotificationConfig",
            entity_id=cfg.id,
            action="UPDATE_NOTIFICATION_CONFIG",
            old_values=old_snapshot,
            new_values={
                "in_app_recipient_user_ids": list(cfg.in_app_recipient_user_ids or []),
                "email_recipient_user_ids": list(cfg.email_recipient_user_ids or []),
                "extra_email_addresses": list(cfg.extra_email_addresses or []),
                "cc_email_addresses": list(cfg.cc_email_addresses or []),
                "email_escalation_hours": cfg.email_escalation_hours,
                "smtp_host": cfg.smtp_host,
                "smtp_port": cfg.smtp_port,
            },
            reason="Ham veri & tarama bildirim alıcı ayarları güncellendi",
        )
    )
    db.commit()
    db.refresh(cfg)
    return cfg


def _resolve_responsible_person(
    study: Study,
    step_by_id: dict[int, StudyStep],
    step_id: Optional[int],
    manual_rows: list[dict[str, Any]],
) -> tuple[Optional[int], str]:
    for r in manual_rows:
        me = r.get("manual_entry")
        if me and me.get("entered_by_name"):
            return me.get("entered_by_id"), str(me["entered_by_name"])

    if step_id and step_id in step_by_id:
        st = step_by_id[step_id]
        if st.assignees:
            names = ", ".join(u.full_name for u in st.assignees if u.full_name)
            return st.assignees[0].id, names or st.assignees[0].username

    if study.study_director is not None:
        return study.study_director.id, study.study_director.full_name

    return None, "Sorumlu Personel"


def sync_raw_data_compliance_alerts(
    db: Session,
    *,
    dispatch_emails: bool = True,
    min_interval_seconds: float = 0.0,
    non_blocking: bool = False,
    max_emails_per_run: int = MAX_EMAILS_PER_SYNC,
) -> dict[str, Any]:
    global _LAST_SYNC_MONO, _LAST_SYNC_DB_URL

    db_url = str(db.bind.url) if getattr(db, "bind", None) is not None else ""
    now_mono = time_mod.monotonic()
    if (
        min_interval_seconds > 0
        and not dispatch_emails
        and _LAST_SYNC_DB_URL == db_url
        and (now_mono - _LAST_SYNC_MONO) < min_interval_seconds
    ):
        active_total = (
            db.query(RawDataComplianceAlert)
            .filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
            .count()
        )
        return {
            "active_alerts": active_total,
            "created": 0,
            "resolved": 0,
            "emails_sent": 0,
            "emails_skipped": 0,
            "emails_failed": 0,
            "throttled": True,
            "checked_at": _utc_now().isoformat(),
        }

    acquired = _SYNC_LOCK.acquire(blocking=not non_blocking)
    if not acquired:
        active_total = (
            db.query(RawDataComplianceAlert)
            .filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
            .count()
        )
        return {
            "active_alerts": active_total,
            "created": 0,
            "resolved": 0,
            "emails_sent": 0,
            "emails_skipped": 0,
            "emails_failed": 0,
            "skipped_busy": True,
            "checked_at": _utc_now().isoformat(),
        }

    try:
        return _sync_raw_data_compliance_alerts_locked(
            db,
            dispatch_emails=dispatch_emails,
            max_emails_per_run=max_emails_per_run,
            db_url=db_url,
        )
    finally:
        _SYNC_LOCK.release()


def _sync_raw_data_compliance_alerts_locked(
    db: Session,
    *,
    dispatch_emails: bool,
    max_emails_per_run: int,
    db_url: str,
) -> dict[str, Any]:
    global _LAST_SYNC_MONO, _LAST_SYNC_DB_URL

    cfg = get_or_create_notification_config(db)
    local_now = _facility_now()
    today_local = local_now.date()
    utc_now = _utc_now()
    escalation_hours = int(cfg.email_escalation_hours or 24)

    active_studies = [
        s
        for s in (
            db.query(Study)
            .options(selectinload(Study.study_director))
            .filter(Study.status.in_([StudyStatus.APPROVED, StudyStatus.IN_PROGRESS]))
            .all()
        )
        if not (
            isinstance(s.dossier_metadata, dict)
            and (s.dossier_metadata.get("legacy_archive") or s.dossier_metadata.get("legacy_excel_exempt"))
        )
    ]

    active_study_ids = [s.id for s in active_studies]
    step_by_id: dict[int, StudyStep] = {}
    if active_study_ids:
        steps = (
            db.query(StudyStep)
            .options(selectinload(StudyStep.assignees))
            .filter(StudyStep.study_id.in_(active_study_ids))
            .all()
        )
        step_by_id = {st.id: st for st in steps}

    desired_keys: dict[tuple[int, str, str, str], dict[str, Any]] = {}

    for study in active_studies:
        prof = raw_svc.get_study_form_profile(study)
        form_codes = list(prof.get("manual_forms") or [])
        for fcode in form_codes:
            ws = raw_svc.build_verification_workspace(db, study, fcode)
            if ws.get("shared_source_link") is not None:
                continue

            short_name = ws["form_template"]["short_name"]
            form_title = ws["form_template"]["title"]

            by_page: dict[str, list[dict[str, Any]]] = {}
            for row in ws["rows"]:
                if not row.get("required"):
                    continue
                by_page.setdefault(row["page_key"], []).append(row)

            for pk, rows in by_page.items():
                page_label = rows[0].get("page_label") or pk
                step_id = rows[0].get("step_id")
                planned_str = rows[0].get("planned_date")
                planned_d = date.fromisoformat(planned_str) if planned_str else None

                missing_manual_rows = [r for r in rows if r.get("manual_entry") is None]
                entered_manual_rows = [r for r in rows if r.get("manual_entry") is not None]
                has_valid_scan = any(r.get("has_valid_scan_source") for r in rows)

                if planned_d is not None and today_local > planned_d and missing_manual_rows:
                    resp_id, resp_name = _resolve_responsible_person(study, step_by_id, step_id, [])
                    anchor_utc = _local_midnight_to_utc(planned_d + timedelta(days=1))
                    planned_tr = planned_d.strftime("%d.%m.%Y")
                    msg = (
                        f"{resp_name}, {study.study_code} çalışmasının {short_name} ({page_label}) "
                        f"ham verisini girmedi (Planlanan: {planned_tr}, eksik alan: {len(missing_manual_rows)}/{len(rows)})."
                    )
                    desired_keys[(study.id, fcode, pk, ALERT_MISSING_RAW_DATA)] = {
                        "study_id": study.id,
                        "study_code": study.study_code,
                        "form_code": fcode,
                        "form_title": form_title,
                        "page_key": pk,
                        "page_label": page_label,
                        "step_id": step_id,
                        "responsible_user_id": resp_id,
                        "responsible_user_name": resp_name,
                        "alert_type": ALERT_MISSING_RAW_DATA,
                        "planned_date": planned_d,
                        "trigger_anchor_at": anchor_utc,
                        "message": msg,
                    }

                if entered_manual_rows and not has_valid_scan:
                    resp_id, resp_name = _resolve_responsible_person(study, step_by_id, step_id, entered_manual_rows)
                    recorded_times = [
                        _parse_iso_utc(r["manual_entry"].get("first_recorded_at"))
                        for r in entered_manual_rows
                    ]
                    valid_times = [dt for dt in recorded_times if dt is not None]
                    anchor_utc = min(valid_times) if valid_times else utc_now
                    msg = (
                        f"{resp_name}, {study.study_code} çalışmasının {short_name} ({page_label}) "
                        f"ham verisini girdi ancak taramasını yüklemedi."
                    )
                    desired_keys[(study.id, fcode, pk, ALERT_MISSING_SCAN)] = {
                        "study_id": study.id,
                        "study_code": study.study_code,
                        "form_code": fcode,
                        "form_title": form_title,
                        "page_key": pk,
                        "page_label": page_label,
                        "step_id": step_id,
                        "responsible_user_id": resp_id,
                        "responsible_user_name": resp_name,
                        "alert_type": ALERT_MISSING_SCAN,
                        "planned_date": planned_d,
                        "trigger_anchor_at": anchor_utc,
                        "message": msg,
                    }

    existing_alerts = db.query(RawDataComplianceAlert).all()
    existing_map = {
        (a.study_id, a.form_code, a.page_key, a.alert_type): a
        for a in existing_alerts
    }

    created_count = 0
    updated_count = 0
    resolved_count = 0

    for key, payload in desired_keys.items():
        rec = existing_map.get(key)
        if rec is None:
            rec = RawDataComplianceAlert(
                **payload,
                is_resolved=False,
                read_by_user_ids=[],
                email_status="PENDING",
                email_recipients=[],
            )
            db.add(rec)
            created_count += 1
        else:
            changed = False
            for field in (
                "study_code",
                "form_title",
                "page_label",
                "step_id",
                "responsible_user_id",
                "responsible_user_name",
                "planned_date",
                "trigger_anchor_at",
                "message",
            ):
                if getattr(rec, field) != payload[field]:
                    setattr(rec, field, payload[field])
                    changed = True
            if rec.is_resolved:
                rec.is_resolved = False
                rec.resolved_at = None
                rec.read_by_user_ids = []
                rec.email_status = "PENDING"
                rec.email_sent_at = None
                rec.email_error = None
                changed = True
            if changed:
                rec.updated_at = utc_now
                updated_count += 1

    for key, rec in existing_map.items():
        if key not in desired_keys and not rec.is_resolved:
            rec.is_resolved = True
            rec.resolved_at = utc_now
            rec.updated_at = utc_now
            resolved_count += 1

    # Commit Phase 1 immediately so NO SQLite write lock is held during SMTP I/O
    if created_count or updated_count or resolved_count:
        db.commit()

    emails_sent = 0
    emails_skipped = 0
    emails_failed = 0

    if dispatch_emails:
        active_alerts = (
            db.query(RawDataComplianceAlert)
            .filter(
                RawDataComplianceAlert.is_resolved == False,  # noqa: E712
                RawDataComplianceAlert.email_sent_at.is_(None),
            )
            .order_by(RawDataComplianceAlert.trigger_anchor_at.desc())
            .all()
        )
        recipients = _resolve_email_recipients(db, cfg)
        smtp_cfg = _resolve_smtp_settings(cfg)
        threshold_delta = timedelta(hours=escalation_hours)
        subject_tpl = (cfg.email_subject_template or "").strip() or DEFAULT_EMAIL_SUBJECT_TEMPLATE
        body_tpl = (cfg.email_body_template or "").strip() or DEFAULT_EMAIL_BODY_TEMPLATE
        cc_recipients = _resolve_cc_recipients(cfg, exclude_recipients=recipients)

        due_jobs: list[dict[str, Any]] = []
        skip_updates: list[tuple[int, str, str]] = []

        for alert in active_alerts:
            elapsed = utc_now - alert.trigger_anchor_at
            if elapsed < threshold_delta:
                continue

            if not recipients:
                if alert.email_status != "SKIPPED_NO_RECIPIENTS":
                    skip_updates.append((alert.id, "SKIPPED_NO_RECIPIENTS", "E-posta alıcısı tanımlanmamış."))
                emails_skipped += 1
                continue

            if not smtp_cfg["configured"]:
                if alert.email_status != "SKIPPED_NO_SMTP":
                    skip_updates.append((alert.id, "SKIPPED_NO_SMTP", "SMTP sunucusu yapılandırılmamış."))
                emails_skipped += 1
                continue

            if len(due_jobs) >= max(1, int(max_emails_per_run)):
                emails_skipped += 1
                continue

            hours_overdue = int(elapsed.total_seconds() // 3600)
            tpl_ctx = _build_alert_template_context(
                alert,
                escalation_hours=escalation_hours,
                hours_overdue=hours_overdue,
            )
            due_jobs.append(
                {
                    "alert_id": alert.id,
                    "study_code": alert.study_code,
                    "form_code": alert.form_code,
                    "page_key": alert.page_key,
                    "alert_type": alert.alert_type,
                    "message": alert.message,
                    "subject": _render_email_template(subject_tpl, tpl_ctx),
                    "body": _render_email_template(body_tpl, tpl_ctx),
                }
            )

        if skip_updates:
            for aid, status_val, err_val in skip_updates:
                rec = db.get(RawDataComplianceAlert, aid)
                if rec is not None:
                    rec.email_status = status_val
                    rec.email_error = err_val
            db.commit()

        # End any open read transaction BEFORE network SMTP calls
        db.rollback()

        for job in due_jobs:
            try:
                _send_email_smtp(smtp_cfg, recipients, job["subject"], job["body"], cc_recipients=cc_recipients)
                rec = db.get(RawDataComplianceAlert, job["alert_id"])
                if rec is not None:
                    rec.email_status = "SENT"
                    rec.email_sent_at = utc_now
                    rec.email_recipients = list(recipients)
                    rec.email_error = None
                db.add(
                    AuditLog(
                        user_id=None,
                        user_email=smtp_cfg["from_email"],
                        entity_name="RawDataComplianceAlert",
                        entity_id=job["alert_id"],
                        action="SEND_RAW_DATA_ESCALATION_EMAIL",
                        new_values={
                            "study_code": job["study_code"],
                            "form_code": job["form_code"],
                            "page_key": job["page_key"],
                            "alert_type": job["alert_type"],
                            "recipients": list(recipients),
                            "cc_recipients": list(cc_recipients),
                            "escalation_hours": escalation_hours,
                        },
                        reason=job["message"],
                    )
                )
                db.commit()
                emails_sent += 1
            except Exception as exc:
                db.rollback()
                rec = db.get(RawDataComplianceAlert, job["alert_id"])
                if rec is not None:
                    rec.email_status = "FAILED"
                    rec.email_error = str(exc)[:500]
                    db.commit()
                emails_failed += 1

    _LAST_SYNC_MONO = time_mod.monotonic()
    _LAST_SYNC_DB_URL = db_url

    active_total = (
        db.query(RawDataComplianceAlert)
        .filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
        .count()
    )
    return {
        "active_alerts": active_total,
        "created": created_count,
        "resolved": resolved_count,
        "emails_sent": emails_sent,
        "emails_skipped": emails_skipped,
        "emails_failed": emails_failed,
        "checked_at": utc_now.isoformat(),
    }


def _serialize_alert(alert: RawDataComplianceAlert, user_id: Optional[int], escalation_hours: int) -> dict[str, Any]:
    utc_now = _utc_now()
    elapsed_hours = max(0.0, (utc_now - alert.trigger_anchor_at).total_seconds() / 3600.0) if alert.trigger_anchor_at else 0.0
    read_ids = [int(x) for x in (alert.read_by_user_ids or []) if str(x).isdigit()]
    is_read = bool(user_id is not None and int(user_id) in read_ids)
    return {
        "id": alert.id,
        "study_id": alert.study_id,
        "study_code": alert.study_code,
        "form_code": alert.form_code,
        "form_title": alert.form_title,
        "page_key": alert.page_key,
        "page_label": alert.page_label,
        "step_id": alert.step_id,
        "responsible_user_id": alert.responsible_user_id,
        "responsible_user_name": alert.responsible_user_name,
        "alert_type": alert.alert_type,
        "planned_date": alert.planned_date.isoformat() if alert.planned_date else None,
        "trigger_anchor_at": alert.trigger_anchor_at.isoformat() if alert.trigger_anchor_at else None,
        "elapsed_hours": round(elapsed_hours, 1),
        "email_due": elapsed_hours >= escalation_hours,
        "message": alert.message,
        "is_resolved": alert.is_resolved,
        "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
        "is_read": is_read,
        "email_status": alert.email_status,
        "email_sent_at": alert.email_sent_at.isoformat() if alert.email_sent_at else None,
        "email_recipients": list(alert.email_recipients or []),
        "email_error": alert.email_error,
        "created_at": alert.created_at.isoformat() if alert.created_at else None,
    }


def get_in_app_notifications_for_user(
    db: Session,
    user: User,
    *,
    include_resolved: bool = False,
    run_sync: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    cfg = get_or_create_notification_config(db)
    in_app_ids = {int(x) for x in (cfg.in_app_recipient_user_ids or []) if str(x).isdigit()}
    is_recipient = int(user.id) in in_app_ids

    if not is_recipient:
        return {
            "is_recipient": False,
            "unread_count": 0,
            "active_count": 0,
            "items": [],
        }

    if run_sync:
        sync_raw_data_compliance_alerts(
            db,
            dispatch_emails=False,
            min_interval_seconds=30.0,
            non_blocking=True,
        )

    q = db.query(RawDataComplianceAlert)
    if not include_resolved:
        q = q.filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
    alerts = q.order_by(RawDataComplianceAlert.is_resolved.asc(), RawDataComplianceAlert.trigger_anchor_at.desc()).all()

    escalation_hours = int(cfg.email_escalation_hours or 24)
    active_count = sum(1 for a in alerts if not a.is_resolved)
    unread_count = 0
    for a in alerts:
        if not a.is_resolved:
            rids = {int(x) for x in (a.read_by_user_ids or []) if str(x).isdigit()}
            if int(user.id) not in rids:
                unread_count += 1

    items = [_serialize_alert(a, user.id, escalation_hours) for a in alerts[: max(1, int(limit))]]
    return {
        "is_recipient": True,
        "unread_count": unread_count,
        "active_count": active_count,
        "items": items,
    }


def mark_alert_read(db: Session, user: User, alert_id: int) -> bool:
    alert = db.query(RawDataComplianceAlert).filter(RawDataComplianceAlert.id == alert_id).first()
    if alert is None:
        return False
    read_ids = [int(x) for x in (alert.read_by_user_ids or []) if str(x).isdigit()]
    if int(user.id) not in read_ids:
        read_ids.append(int(user.id))
        alert.read_by_user_ids = read_ids
        db.commit()
    return True


def mark_all_alerts_read(db: Session, user: User) -> int:
    alerts = (
        db.query(RawDataComplianceAlert)
        .filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
        .all()
    )
    updated = 0
    for alert in alerts:
        read_ids = [int(x) for x in (alert.read_by_user_ids or []) if str(x).isdigit()]
        if int(user.id) not in read_ids:
            read_ids.append(int(user.id))
            alert.read_by_user_ids = read_ids
            updated += 1
    if updated:
        db.commit()
    return updated


def build_notification_settings_payload(db: Session, *, alert_limit: int = 50) -> dict[str, Any]:
    cfg = get_or_create_notification_config(db)
    smtp_cfg = _resolve_smtp_settings(cfg)
    active_users = (
        db.query(User)
        .filter(User.is_active == True)  # noqa: E712
        .order_by(User.full_name.asc())
        .all()
    )
    active_q = db.query(RawDataComplianceAlert).filter(RawDataComplianceAlert.is_resolved == False)  # noqa: E712
    active_total = active_q.count()
    alerts = (
        active_q
        .order_by(RawDataComplianceAlert.trigger_anchor_at.desc())
        .limit(max(1, int(alert_limit)))
        .all()
    )
    escalation_hours = int(cfg.email_escalation_hours or 24)
    return {
        "in_app_recipient_user_ids": [int(x) for x in (cfg.in_app_recipient_user_ids or []) if str(x).isdigit()],
        "email_recipient_user_ids": [int(x) for x in (cfg.email_recipient_user_ids or []) if str(x).isdigit()],
        "extra_email_addresses": list(cfg.extra_email_addresses or []),
        "cc_email_addresses": list(cfg.cc_email_addresses or []),
        "email_escalation_hours": escalation_hours,
        "email_subject_template": (cfg.email_subject_template or "").strip() or DEFAULT_EMAIL_SUBJECT_TEMPLATE,
        "email_body_template": (cfg.email_body_template or "").strip() or DEFAULT_EMAIL_BODY_TEMPLATE,
        "default_email_subject_template": DEFAULT_EMAIL_SUBJECT_TEMPLATE,
        "default_email_body_template": DEFAULT_EMAIL_BODY_TEMPLATE,
        "template_variables": TEMPLATE_VARIABLES,
        "smtp": {
            "configured": smtp_cfg["configured"],
            "host": cfg.smtp_host or "",
            "port": int(cfg.smtp_port or 587),
            "username": cfg.smtp_username or "",
            "has_password": bool(cfg.smtp_password or settings.SMTP_PASSWORD),
            "from_email": cfg.smtp_from_email or "",
            "use_tls": bool(cfg.smtp_use_tls),
            "env_fallback_active": bool(not cfg.smtp_host and settings.SMTP_HOST),
        },
        "updated_by_name": cfg.updated_by_name,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "email": u.email,
                "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            }
            for u in active_users
        ],
        "active_alerts_total": active_total,
        "active_alerts": [_serialize_alert(a, None, escalation_hours) for a in alerts],
    }


def send_test_notification_email(
    db: Session,
    actor: User,
    target_email: Optional[str] = None,
    *,
    subject: Optional[str] = None,
    body: Optional[str] = None,
    smtp_host: Optional[str] = None,
    smtp_port: Optional[int] = None,
    smtp_username: Optional[str] = None,
    smtp_password: Optional[str] = None,
    smtp_from_email: Optional[str] = None,
    smtp_use_tls: Optional[bool] = None,
) -> dict[str, Any]:
    if any(
        val is not None
        for val in (smtp_host, smtp_port, smtp_username, smtp_password, smtp_from_email, smtp_use_tls)
    ):
        cfg = update_notification_config(
            db,
            actor,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_username=smtp_username,
            smtp_password=smtp_password,
            smtp_from_email=smtp_from_email,
            smtp_use_tls=smtp_use_tls,
        )
    else:
        cfg = get_or_create_notification_config(db)

    smtp_cfg = _resolve_smtp_settings(cfg)
    if not smtp_cfg["configured"]:
        raise ValueError("SMTP sunucusu yapılandırılmamış. Önce SMTP Ayarlarını Kaydet ile kaydedin veya backend/.env içine ekleyin.")

    recipients: list[str] = []
    if target_email and target_email.strip():
        em = target_email.strip()
        if not _EMAIL_RE.match(em):
            raise ValueError("Geçerli bir test e-posta adresi girin.")
        recipients = [em]
    else:
        recipients = _resolve_email_recipients(db, cfg)
        if not recipients and actor.email and _EMAIL_RE.match(actor.email.strip()):
            recipients = [actor.email.strip()]

    if not recipients:
        raise ValueError("Test e-postası göndermek için en az bir e-posta alıcısı seçin veya test alıcı adresi girin.")

    cc_recipients = _resolve_cc_recipients(cfg, exclude_recipients=recipients)
    mail_subject = (subject or "").strip() or "[NanoLab GLP] Ham Veri & Tarama Bildirim Test E-postası"
    mail_body = (body or "").strip() or (
        "Merhaba,\n\n"
        f"Bu e-posta, NanoLab GLP Ham Veri & Tarama +24 saat e-posta bildirim ayarlarını doğrulamak için "
        f"{actor.full_name} tarafından gönderilmiştir.\n\n"
        "NanoLab GLP Yönetim Sistemi"
    )

    _send_email_smtp(
        smtp_cfg,
        recipients,
        mail_subject,
        mail_body,
        cc_recipients=cc_recipients,
    )
    return {"status": "sent", "recipients": recipients, "cc_recipients": cc_recipients}
