# Developer & Designer: Vioniqa
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.services import raw_data_notifications as notif_svc
from app.utils.security import get_current_user, require_user_admin

router = APIRouter(prefix="/notifications", tags=["Ham Veri & Tarama Bildirimleri"])


class NotificationSettingsUpdate(BaseModel):
    in_app_recipient_user_ids: Optional[List[int]] = None
    email_recipient_user_ids: Optional[List[int]] = None
    extra_email_addresses: Optional[List[str]] = None
    cc_email_addresses: Optional[List[str]] = None
    email_escalation_hours: Optional[int] = Field(None, ge=1, le=168)
    email_subject_template: Optional[str] = Field(None, max_length=255)
    email_body_template: Optional[str] = Field(None, max_length=10000)
    smtp_host: Optional[str] = Field(None, max_length=255)
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    smtp_username: Optional[str] = Field(None, max_length=255)
    smtp_password: Optional[str] = Field(None, max_length=255)
    smtp_from_email: Optional[str] = Field(None, max_length=255)
    smtp_use_tls: Optional[bool] = None


class TestEmailInput(BaseModel):
    target_email: Optional[str] = None
    subject: Optional[str] = Field(None, max_length=255)
    body: Optional[str] = Field(None, max_length=10000)
    smtp_host: Optional[str] = Field(None, max_length=255)
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    smtp_username: Optional[str] = Field(None, max_length=255)
    smtp_password: Optional[str] = Field(None, max_length=255)
    smtp_from_email: Optional[str] = Field(None, max_length=255)
    smtp_use_tls: Optional[bool] = None


@router.get("/my", summary="Giriş Yapan Kullanıcının Uygulama İçi Ham Veri & Tarama Bildirimleri")
def api_get_my_notifications(
    include_resolved: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return notif_svc.get_in_app_notifications_for_user(
        db,
        current_user,
        include_resolved=include_resolved,
        run_sync=True,
    )


@router.post("/{alert_id}/read", summary="Bildirimi Okundu Olarak İşaretle")
def api_mark_notification_read(
    alert_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ok = notif_svc.mark_alert_read(db, current_user, alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı.")
    return {"status": "ok", "alert_id": alert_id}


@router.post("/read-all", summary="Tüm Aktif Bildirimleri Okundu Olarak İşaretle")
def api_mark_all_notifications_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    updated = notif_svc.mark_all_alerts_read(db, current_user)
    return {"status": "ok", "marked_count": updated}


@router.get("/settings", summary="Bildirim & +24s E-posta Alıcı Ayarları (SYSADMIN)")
def api_get_notification_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    notif_svc.sync_raw_data_compliance_alerts(db, dispatch_emails=False)
    return notif_svc.build_notification_settings_payload(db)


@router.put("/settings", summary="Bildirim & +24s E-posta Alıcı Ayarlarını Güncelle (SYSADMIN)")
def api_update_notification_settings(
    payload: NotificationSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    notif_svc.update_notification_config(
        db,
        current_user,
        in_app_recipient_user_ids=payload.in_app_recipient_user_ids,
        email_recipient_user_ids=payload.email_recipient_user_ids,
        extra_email_addresses=payload.extra_email_addresses,
        cc_email_addresses=payload.cc_email_addresses,
        email_escalation_hours=payload.email_escalation_hours,
        email_subject_template=payload.email_subject_template,
        email_body_template=payload.email_body_template,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        smtp_username=payload.smtp_username,
        smtp_password=payload.smtp_password,
        smtp_from_email=payload.smtp_from_email,
        smtp_use_tls=payload.smtp_use_tls,
    )
    return notif_svc.build_notification_settings_payload(db)


@router.post("/check-now", summary="Eksik Ham Veri / Tarama Bildirimlerini ve +24s E-postalarını Şimdi Denetle")
def api_check_notifications_now(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    summary = notif_svc.sync_raw_data_compliance_alerts(db, dispatch_emails=True)
    return {
        "summary": summary,
        "settings": notif_svc.build_notification_settings_payload(db),
    }


@router.post("/test-email", summary="Bildirim E-posta Gönderimini Test Et")
def api_send_test_email(
    payload: TestEmailInput = TestEmailInput(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    try:
        return notif_svc.send_test_notification_email(
            db,
            current_user,
            payload.target_email,
            subject=payload.subject,
            body=payload.body,
            smtp_host=payload.smtp_host,
            smtp_port=payload.smtp_port,
            smtp_username=payload.smtp_username,
            smtp_password=payload.smtp_password,
            smtp_from_email=payload.smtp_from_email,
            smtp_use_tls=payload.smtp_use_tls,
        )
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"E-posta gönderilemedi: {exc}")
