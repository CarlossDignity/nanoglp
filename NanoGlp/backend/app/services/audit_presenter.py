"""Human-readable Turkish presenter and diff extractor for GLP AuditLog entries."""
from __future__ import annotations

from datetime import timezone
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User
from app.services.audit_trail import classify_audit_action
from app.services.sales_ops_workflow import _diff_rev01_states

ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
ISO_DT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?")

CATEGORY_LABELS: Dict[str, str] = {
    "CREATE": "Oluşturma",
    "UPDATE": "Güncelleme",
    "DELETE": "Silme",
    "CANCEL": "İptal",
    "WORKFLOW": "İş Akışı",
    "DOCUMENT": "Belge / OCR",
    "APPROVAL": "Onay",
    "EXPORT": "Dışa Aktarma",
    "AUTH": "Oturum",
    "SYSTEM": "Sistem",
}

MODULE_LABELS: Dict[str, str] = {
    "SAMPLES": "Numune Takip",
    "SALES_OPS": "Satış & Operasyon",
    "LAB_OPS": "Laboratuvar & Raporlama",
    "STUDIES": "GLP Çalışmaları",
    "PLANNING": "Planlama",
    "RAW_DATA": "Ham Veri",
    "DOCUMENTS": "Belgeler",
    "USERS_ROLES": "Kullanıcı & Roller",
    "SETTINGS": "Sistem Ayarları",
    "AUTH": "Oturum",
    "SYSTEM": "Sistem",
}

ACTION_LABELS: Dict[str, str] = {
    "CREATE_SAMPLE": "Yeni numune / talep kaydı oluşturuldu",
    "UPDATE_SAMPLE": "Numune kaydı güncellendi",
    "DELETE_SAMPLE": "Numune kaydı silindi",
    "BULK_DELETE_SAMPLES": "Toplu numune silme işlemi yapıldı",
    "MANUAL_STATUS_OVERRIDE": "Kayıt durumu elle değiştirildi (SYSADMIN)",
    "BULK_STATUS_OVERRIDE": "Kayıt durumları toplu değiştirildi (SYSADMIN)",
    "MANUAL_SAMPLE_STATUS_OVERRIDE": "Numune durumu elle değiştirildi (SYSADMIN)",
    "BULK_SAMPLE_STATUS_OVERRIDE": "Numune durumları toplu değiştirildi (SYSADMIN)",
    "UPDATE_REQUEST_CODE": "Talep kodu güncellendi",
    "ASSIGN_STUDY_CODE": "Resmî çalışma kodu atandı",
    "CONFIRM_REQUESTED_TESTS": "Talep edilen testler onaylandı",
    "ADD_REQUESTED_TEST": "Numuneye yeni test eklendi",
    "WITHDRAW_REQUESTED_TEST": "Başlanmamış test talepten çıkarıldı",
    "ADD_QUOTE_SAMPLE": "Teklife yeni numune kaydı eklendi",
    "UPDATE_QUOTE": "Teklif bilgileri güncellendi",
    "SAMPLE_WORKFLOW_STEP": "Çalışma iş akışı adımı güncellendi",
    "TIIS_TEST_MARK_REVIEW": "TIIS test kutucuğu teyit edildi",
    "EXPORT_SAMPLES_EXCEL": "Tüm çalışmalar Excel olarak indirildi",
    "EXPORT_STUDY_PLAN_DOCX": "Study Plan (.docx) dışa aktarıldı",
    "STUDY_DRAFT_REPORT_EXPORT": "Taslak rapor (.docx) dışa aktarıldı",
    "UNIFIED_DRAFT_REPORT_EXPORT": "Birleşik taslak rapor (.docx) dışa aktarıldı",
    "FM084_DRAFT_EXPORT": "FM.084 taslak raporu (.docx) dışa aktarıldı",
    "EXPORT_DOCUMENT_DOWNLOAD": "Belge görüntülendi / indirildi",
    "SALES_OPS_GENERATE_FM060": "FM.060 Sponsor Sözleşmesi (.docx) oluşturuldu",
    "SALES_OPS_CANCEL": "Çalışma sevkiyat öncesi iptal edildi",
    "SALES_OPS_FILE_UPLOAD": "İş akışı belgesi yüklendi",
    "SALES_OPS_STEP_01": "Adım 01 (Teklif & Onay Beyanı) güncellendi",
    "SALES_OPS_STEP_02": "Adım 02 (TIIS & Bilgi Doğrulama) güncellendi",
    "SALES_OPS_STEP_03": "Adım 03 (TBY İncelemesi) güncellendi",
    "SALES_OPS_STEP_04": "Adım 04 (İstanbul Numune Teslimi) güncellendi",
    "SALES_OPS_STEP_05": "Adım 05 (Ay Bazlı Tahmini Analiz Dönemi & ÇY) güncellendi",
    "SALES_OPS_STEP_06": "Adım 06 (Sponsor Sözleşmesi) güncellendi",
    "SALES_OPS_STEP_07": "Adım 07 (İmzalı Sözleşme) güncellendi",
    "SALES_OPS_STEP_08": "Adım 08 (Çift Sevkiyat Onayı) güncellendi",
    "SALES_OPS_STEP_09": "Adım 09 (Kargo İç/Dış & Edirne Teslim) güncellendi",
    "SALES_OPS_STEP_10": "Adım 10 (Fatura & Ödeme Tamamlandı) güncellendi",
    "LAB_OPS_STEP_11": "Adım 11 (TRM Teknik Kabul) onaylandı",
    "LAB_OPS_STEP_11_TRM_ACCEPTANCE": "Adım 11 (TRM Teknik Kabul) güncellendi",
    "LAB_OPS_STEP_12": "Adım 12 (Çalışma Adı & Etik Kurul Onayı) tamamlandı",
    "LAB_OPS_STEP_12_ETHICS": "Adım 12 (Çalışma Adı & Etik Kurul Onayı) güncellendi",
    "LAB_OPS_STEP_12_ETHICS_FILE": "Adım 12 (Etik Kurul Onay Belgesi) yüklendi",
    "LAB_OPS_STEP_13_ANIMAL_ORDER": "Adım 13A (Hayvan Siparişi) kaydedildi",
    "LAB_OPS_STEP_13_ANIMAL_DELIVERY": "Adım 13B (Hayvan Teslimatı & Belgeler) tamamlandı",
    "LAB_OPS_STEP_13_ANIMAL_FILE": "Adım 13B (Hayvan Kabul Belgesi) yüklendi",
    "LAB_OPS_STEP_13_ANIMAL_RECEIVE": "Adım 13 (Hayvan Kabulü & Belgeler) tamamlandı",
    "LAB_OPS_STEP_13_UNDO": "Adım 13 (Hayvan Siparişi/Kabulü) geri alındı",
    "LAB_OPS_STEP_15_DRAFT_SENT": "Adım 15A (Taslak Rapor Gönderildi) işaretlendi",
    "LAB_OPS_STEP_15_DRAFT_APPROVAL_FILE": "Adım 15B (Müşteri Taslak Onay Belgesi) yüklendi",
    "LAB_OPS_STEP_15_DRAFT_APPROVED": "Adım 15B (Müşteri Taslak Rapor Onayı) kaydedildi",
    "LAB_OPS_STEP_16_SIGN": "Adım 16A (Final Rapor Onayı) imzalandı",
    "LAB_OPS_STEP_16_FINAL_SIGN": "Adım 16A (Final Rapor Onayı) imzalandı",
    "LAB_OPS_STEP_16_REVOKE": "Adım 16A (Final Rapor Onayı) geri alındı",
    "LAB_OPS_STEP_16_FINAL_REVOKE": "Adım 16A (Final Rapor Onayı) geri alındı",
    "LAB_OPS_FINAL_REPORT_SENT": "Adım 16B (Final Rapor Gönderildi — Çalışma Kapatıldı)",
    "LAB_OPS_STEP_16_FINAL_SENT": "Adım 16B (Final Rapor Gönderildi — Çalışma Kapatıldı)",
    "REQUEST_SCHEDULE_REVISION": "Çalışma planı tarih revizyonu istendi",
    "UPLOAD_DOCUMENT": "Belge yüklendi",
    "DOCUMENT_UPLOAD_AI_PARSE": "Belge yüklendi ve OCR ile okundu",
    "DELETE_DOCUMENT": "Belge silindi",
    "REPARSE_DOCUMENT": "Belge OCR ile yeniden okundu",
    "DOCUMENT_REPARSE_VISION": "Belge Vision OCR ile yeniden okundu",
    "DOCUMENT_REPARSE_ALL_VISION": "Tüm belgeler Vision OCR ile yeniden okundu",
    "EXPORT_OPERATION_PLAN_EXCEL": "Operasyon planı Excel olarak indirildi",
    "CREATE_STUDY": "GLP çalışması oluşturuldu",
    "DELETE_STUDY": "GLP çalışması silindi",
    "DELETE_STUDY_ADMIN": "GLP çalışması yönetici tarafından silindi",
    "COMPLETE_STUDY": "GLP çalışması tamamlandı",
    "APPROVE_STUDY_PLAN": "Çalışma planı onaylandı",
    "SCHEDULE_STUDY": "Çalışma takvimi oluşturuldu",
    "SCHEDULE_ANALYSIS": "Çalışma takvimi planlandı",
    "UPDATE_STEP_STATUS": "Görev durumu güncellendi",
    "RESOLVE_CONFLICT": "Çakışma çözüldü",
    "CREATE_RAW_MANUAL_ENTRY": "Dijital ham veri kaydı oluşturuldu",
    "CORRECT_RAW_MANUAL_ENTRY": "Dijital ham veri kaydı düzeltildi",
    "AMEND_RAW_ENTRY_DATE_EVIDENCE": "Ham veri tarih/kanıt bilgisi güncellendi",
    "UPLOAD_RAW_SCAN_BATCH": "Ham veri tarama PDF'i yüklendi",
    "RETRY_RAW_SCAN_OCR": "Ham veri taraması OCR ile yeniden okundu",
    "RAW_DATA_REVIEW_APPROVE": "Ham veri doğrulaması onaylandı",
    "RAW_DATA_REVIEW_REJECT": "Ham veri doğrulaması reddedildi",
    "RAW_DATA_REVIEW_RETURN_TO_OPERATOR": "Ham veri operatöre iade edildi",
    "LINK_SHARED_RAW_SOURCE": "Ortak ham veri kaynağı bağlandı",
    "RECORD_CUSTOMER_DRAFT_APPROVAL": "Müşteri taslak rapor onayı kaydedildi",
    "RELEASE_FINAL_REPORT": "Final raporu onaylandı / yayımlandı",
    "FM084_UPLOAD": "FM.084 taraması yüklendi",
    "FM084_REVIEW_SAVE": "FM.084 incelemesi kaydedildi",
    "ACUTE_VERIFIED": "Akut toksisite ham verisi doğrulandı",
    "ACUTE_RETURNED": "Akut toksisite ham verisi iade edildi",
    "SENSITIZATION_VERIFIED": "Sensitizasyon ham verisi doğrulandı",
    "SENSITIZATION_RETURNED": "Sensitizasyon ham verisi iade edildi",
    "ONE_TIME_EXCEL_IMPORT": "Excel toplu veri aktarımı yapıldı",
    "CREATE_USER": "Yeni kullanıcı oluşturuldu",
    "UPDATE_USER": "Kullanıcı bilgileri güncellendi",
    "DELETE_USER": "Kullanıcı silindi",
    "CREATE_PERSONNEL": "Yeni personel eklendi",
    "UPDATE_PERSONNEL_CONTACT": "Personel iletişim bilgisi güncellendi",
    "CREATE_ROLE": "Yeni rol oluşturuldu",
    "CREATE_ROLE_PERMISSION": "Yeni rol ve ekran yetkileri oluşturuldu",
    "UPDATE_ROLE": "Rol yetkileri güncellendi",
    "UPDATE_ROLE_PERMISSION": "Rol yetkileri güncellendi",
    "DELETE_ROLE": "Rol silindi",
    "DELETE_ROLE_PERMISSION": "Rol silindi",
    "CREATE_EQUIPMENT": "Yeni cihaz eklendi",
    "CREATE_ROOM": "Yeni oda/alan eklendi",
    "UPDATE_CALIBRATION": "Sistem kalibrasyonu güncellendi",
    "UPDATE_SYSTEM_CALIBRATION": "Sistem kalibrasyonu güncellendi",
    "CREATE_RESTRICTION": "Test kısıtlaması eklendi",
    "CREATE_TEST_RESTRICTION": "Test kısıtlaması eklendi",
    "UPDATE_RESTRICTION": "Test kısıtlaması güncellendi",
    "UPDATE_TEST_RESTRICTION": "Test kısıtlaması güncellendi",
    "DELETE_RESTRICTION": "Test kısıtlaması silindi",
    "DELETE_TEST_RESTRICTION": "Test kısıtlaması silindi",
    "LOGIN": "Sisteme giriş yapıldı",
    "LOGIN_FAILED": "Başarısız giriş denemesi",
    "CHANGE_PASSWORD": "Şifre değiştirildi",
    "ORM_CREATE": "Kayıt oluşturuldu",
    "ORM_UPDATE": "Kayıt güncellendi",
    "ORM_DELETE": "Kayıt silindi",
}

FIELD_LABELS: Dict[str, str] = {
    "study_code": "Çalışma Kodu",
    "official_study_code": "Resmî Çalışma Kodu",
    "request_code": "Talep Kodu",
    "intake_request_code": "Talep Kodu",
    "glp_type": "Çalışma Türü",
    "quote_no": "Teklif No",
    "quote_date": "Teklif Tarihi",
    "quote_valid_until": "Teklif Geçerlilik Tarihi",
    "valid_until": "Teklif Geçerlilik Tarihi",
    "quote_sample_index": "Teklif Numune Sırası",
    "withdraw_reason": "Test Çıkarma Gerekçesi",
    "sales_manager": "Satış Sorumlusu",
    "study_note": "Çalışma Notu",
    "sponsor_name": "Sponsor Adı",
    "sponsor_address": "Sponsor / Müşteri Adresi",
    "deleted_children_count": "Silinen Alt Çalışma Sayısı",
    "deleted_child_codes": "Silinen Alt Çalışmalar",
    "billing_company": "Fatura Edilecek Firma",
    "test_item_name": "Test Maddesi Adı",
    "test_item_code": "Numune Kodu (TI)",
    "requested_analysis": "Talep Edilen Analizler",
    "contacts": "İlgili Kişiler",
    "study_director_name": "Çalışma Yöneticisi",
    "template_code": "Test Şablonu",
    "test_laboratory": "Test Laboratuvarı",
    "stored_status": "Durum",
    "status": "Durum",
    "sample_status": "Numune Durumu",
    "sample_note": "Numune / Kaynak Notu",
    "expected_arrival_date": "Planlanan Geliş Tarihi",
    "istanbul_arrival_date": "İstanbul Geliş Tarihi",
    "lab_arrival_date": "Laboratuvar Geliş Tarihi",
    "received_quantity": "Teslim Alınan Miktar",
    "lot_no": "Lot / Seri No",
    "manufacture_date": "Üretim Tarihi",
    "expiry_date": "Son Kullanma Tarihi",
    "storage_condition": "Saklama Koşulu",
    "extraction_polar": "Polar Ekstraksiyon",
    "extraction_polar_solvent": "Polar Çözücü",
    "extraction_non_polar": "Apolar Ekstraksiyon",
    "extraction_non_polar_solvent": "Apolar Çözücü",
    "animal_consumable_status": "Hayvan / Sarf Durumu",
    "animal_procurement_date": "Hayvan Tedarik Tarihi",
    "study_agreement_date": "Sözleşme Tarihi",
    "planned_start": "Planlanan Başlangıç",
    "planned_end": "Planlanan Bitiş",
    "experiment_start_date": "Deney Başlangıcı",
    "experiment_end_date": "Deney Bitişi",
    "draft_report_date": "Taslak Rapor Tarihi",
    "draft_report_entry_date": "Girilen Taslak Rapor Tarihi",
    "draft_report_entry_type": "Taslak Rapor Tarih Türü",
    "final_report_date": "Final Rapor Tarihi",
    "payment_status": "Ödeme Durumu",
    "payment_completed": "Tam Ödeme Tamamlandı",
    "tentative_start_month": "Tahmini Başlangıç Ayı",
    "tentative_end_month": "Tahmini Bitiş Ayı",
    "study_title": "Çalışma Adı",
    "committee_ref": "Etik Kurul Karar No",
    "issue_status": "Hayvan Sağlık / Hasar Durumu",
    "issue_note": "Hayvan Hasar / Sorun Notu",
    "animal_order_date": "Hayvan Sipariş Tarihi",
    "animal_received_date": "Hayvan Kabul Tarihi",
    "final_payment_hold": "Final Ödeme Bekletme",
    "final_payment_hold_note": "Ödeme Bekletme Notu",
    "sales_delivery_confirmation": "Teslimat Teyidi",
    "filename": "Dosya Adı",
    "row_count": "Satır Sayısı",
    "kind": "Belge Türü",
    "source": "Kaynak",
    "form": "Form",
    "username": "Kullanıcı Adı",
    "full_name": "Ad Soyad",
    "email": "E-posta",
    "phone": "Telefon",
    "role": "Rol",
    "roles": "Roller",
    "manager_id": "Bağlı Yönetici ID",
    "manager_name": "Bağlı Yönetici",
    "cleared_subordinate_ids": "Bağı Temizlenen Personeller",
    "is_active": "Aktif Durum",
    "screen_permissions": "Ekran Yetkileri",
    "allowed_menus": "Menü Yetkileri",
    "password_changed": "Şifre",
    "name": "Ad",
    "code": "Kod",
    "category": "Kategori",
    "room_type": "Oda Türü",
    "deleted_linked_study": "Bağlı Çalışma Silindi",
    "cancelled": "İptal Durumu",
    "cancel_reason": "İptal Gerekçesi",
    "step": "Adım",
    "action": "İşlem",
    "approver": "Onaylayan",
}

STATUS_VALUE_LABELS: Dict[str, str] = {
    "EXPECTED": "Beklenen",
    "PLANNED": "Planlanan",
    "ONGOING": "Devam eden",
    "COMPLETED": "Tamamlandı",
    "CANCELLED": "İptal",
    "DRAFT": "Taslak",
    "APPROVED": "Onaylı",
    "IN_PROGRESS": "Yürütülüyor",
    "REPORTING": "Rapor aşamasında",
    "NO_ISSUE": "Hayvanlarda Sorun Yok",
    "HAS_ISSUE": "Hayvanlarda Sorun Var",
    "READY_FOR_DISPATCH": "Gönderime Hazır",
    "PENDING": "Bekliyor",
    "VERIFIED": "Doğrulandı",
    "REJECTED": "Reddedildi",
    "RETURN": "İade",
    "PLANNED_TARGET": "Planlanan Hedef",
    "ACTUAL_SENT": "Gerçekleşen Gönderim",
}

REV01_STEP_PREFIX_LABELS: Dict[str, str] = {
    "01": "Adım 01",
    "02": "Adım 02",
    "03": "Adım 03",
    "04": "Adım 04",
    "05": "Adım 05",
    "06": "Adım 06",
    "07": "Adım 07",
    "08": "Adım 08",
    "09": "Adım 09",
    "10": "Adım 10",
}

REV01_FILE_KIND_LABELS: Dict[str, str] = {
    "quote_pdf": "Teklif PDF’i",
    "customer_approval": "Müşteri Onay Beyanı",
    "sample_photos": "Numune Fotoğrafları",
    "generated_agreement": "Oluşturulan FM.060 Sözleşmesi",
    "signed_agreement": "İmzalı Sponsor Sözleşmesi",
    "shipment_photo": "Kargo Fotoğrafı",
    "shipment_photo_inside": "Kargo İç Görsel",
    "shipment_photo_outside": "Kargo Dış Görsel",
    "invoice_file": "Fatura Belgesi",
    "ethics_approval_doc": "Islak İmzalı Etik Kurul Onay Belgesi",
    "animal_delivery_doc": "Hayvan Teslim Belgesi",
    "animal_suitability_doc": "Hayvan Uygunluk Belgesi",
    "animal_disinfection_doc": "Dezenfeksiyon Belgesi",
    "animal_issue_report_doc": "Hayvan Sorun / Hasar Tutanağı",
    "draft_customer_approval_doc": "Müşteri Taslak Rapor Onay Beyanı",
}

HIDDEN_DIFF_KEYS = frozenset(
    {
        "changed",
        "study_changed",
        "propagated_to",
        "deleted_ids",
        "deleted_child_ids",
        "created_sample_ids",
        "parent_sample_id",
        "deleted_codes",
        "deleted_studies_count",
        "skipped_count",
        "study_id",
        "document_id",
        "index",
    }
)


def _humanize_field(key: str) -> str:
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    if key.startswith("file."):
        fk = key[5:]
        return f"Belge ({REV01_FILE_KIND_LABELS.get(fk, fk)})"
    if key.startswith("step_") and "." in key:
        prefix, sub = key.split(".", 1)
        step_no = prefix[5:]
        step_lbl = REV01_STEP_PREFIX_LABELS.get(step_no, f"Adım {step_no}")
        if sub == "done":
            return f"{step_lbl} Durumu"
        if sub == "approval_receiving":
            return f"{step_lbl} (Numune Kabul Onayı)"
        if sub == "approval_tby":
            return f"{step_lbl} (TBY Onayı)"
        if sub == "edirne_receipt_date":
            return f"{step_lbl} (Edirne Teslim Tarihi)"
        if sub == "arrived_istanbul":
            return f"{step_lbl} (İstanbul Numune Gelişi)"
        if sub == "cargo_note":
            return f"{step_lbl} (Kargo Notu)"
        if sub == "invoice_no":
            return f"{step_lbl} (Fatura No)"
        if sub == "analysis_start":
            return f"{step_lbl} (Analiz Başlangıcı)"
        if sub == "analysis_end":
            return f"{step_lbl} (Analiz Bitişi)"
        sub_lbl = FIELD_LABELS.get(sub, sub.replace("_", " ").title())
        return f"{step_lbl} · {sub_lbl}"
    return key.replace("_", " ").strip().capitalize()


def _format_value(val: Any, key: str = "") -> str:
    if key == "password_changed" and val is True:
        return "Değiştirildi (gizli)"
    if val is None or val == "" or val == []:
        return "Boş"
    if isinstance(val, bool):
        if key.endswith(".done"):
            return "Tamamlandı" if val else "Bekliyor"
        return "Evet" if val else "Hayır"
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return "Boş"
        if s.upper() in STATUS_VALUE_LABELS and (
            "status" in key.lower() or "decision" in key.lower() or "type" in key.lower()
        ):
            return STATUS_VALUE_LABELS[s.upper()]
        m_d = ISO_DATE_RE.match(s)
        if m_d:
            return f"{m_d.group(3)}.{m_d.group(2)}.{m_d.group(1)}"
        m_dt = ISO_DT_RE.match(s)
        if m_dt:
            return f"{m_dt.group(3)}.{m_dt.group(2)}.{m_dt.group(1)} {m_dt.group(4)}:{m_dt.group(5)}"
        return s
    if isinstance(val, list):
        parts: List[str] = []
        for item in val:
            if isinstance(item, dict):
                name = item.get("name") or item.get("full_name") or item.get("label") or ""
                email = item.get("email") or ""
                if name and email:
                    parts.append(f"{name} <{email}>")
                elif name or email:
                    parts.append(str(name or email))
                else:
                    parts.append(str(item))
            else:
                parts.append(str(item))
        return ", ".join(parts) if parts else "Boş"
    if isinstance(val, dict):
        return ", ".join(f"{_humanize_field(str(k))}: {_format_value(v, str(k))}" for k, v in val.items())
    return str(val)


def _extract_changes(row: AuditLog) -> List[Dict[str, str]]:
    old_v = row.old_values
    new_v = row.new_values

    # Backward-compatible diff extraction for legacy full-JSON sample_sales_ops_rev01 rows
    if (row.entity_name or "").lower() == "sample_sales_ops_rev01" and (
        (isinstance(old_v, dict) and "steps" in old_v) or (isinstance(new_v, dict) and "steps" in new_v)
    ):
        old_v, new_v = _diff_rev01_states(old_v, new_v)

    old_dict = old_v if isinstance(old_v, dict) else {}
    new_dict = new_v if isinstance(new_v, dict) else {}

    all_keys = [k for k in sorted(set(old_dict) | set(new_dict)) if k not in HIDDEN_DIFF_KEYS]
    changes: List[Dict[str, str]] = []
    for k in all_keys:
        ov = old_dict.get(k)
        nv = new_dict.get(k)
        if ov == nv and k in old_dict and k in new_dict:
            continue
        changes.append(
            {
                "field": k,
                "label": _humanize_field(k),
                "old": _format_value(ov, k) if k in old_dict else "Boş",
                "new": _format_value(nv, k) if k in new_dict else "Boş",
            }
        )
    return changes


def _action_label(action: str, entity_name: str) -> str:
    act = (action or "").strip().upper()
    if act in ACTION_LABELS:
        return ACTION_LABELS[act]
    if act.startswith("SALES_OPS_STEP_"):
        step_no = act.replace("SALES_OPS_STEP_", "")
        return f"Satış & Operasyon Adım {step_no} güncellendi"
    if act.startswith("SALES_OPS_"):
        return f"Satış & Operasyon işlemi ({act.replace('SALES_OPS_', '').replace('_', ' ').title()})"
    if act.startswith("RAW_DATA_REVIEW_"):
        return "Ham veri doğrulama kararı kaydedildi"
    return act.replace("_", " ").capitalize() or "Sistem işlemi"


def _build_summary(
    actor_name: str,
    study_code: Optional[str],
    action_label: str,
    category: str,
    changes: List[Dict[str, str]],
    reason: Optional[str],
) -> str:
    target = f"{study_code} kaydında " if study_code else ""
    if category == "UPDATE" and changes:
        labels = [c["label"] for c in changes[:3]]
        extra = f" (+{len(changes) - 3} alan)" if len(changes) > 3 else ""
        return f"{actor_name}, {target}{', '.join(labels)}{extra} bilgisini güncelledi."
    if reason and reason.strip():
        return reason.strip()
    if study_code:
        return f"{actor_name} · {study_code}: {action_label}"
    return f"{actor_name}: {action_label}"


def present_audit_logs(db: Session, rows: List[AuditLog]) -> List[Dict[str, Any]]:
    """Batch-resolve actors and codes (zero N+1) and format AuditLog rows for SYSADMIN UI."""
    if not rows:
        return []

    user_ids = {r.user_id for r in rows if r.user_id and (not r.actor_name or not r.actor_username)}
    users_by_id = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        if user_ids
        else {}
    )

    sample_ids = {
        r.entity_id
        for r in rows
        if not r.study_code
        and r.entity_id
        and (r.entity_name or "").lower() in ("samplerecord", "sample_records", "sample_sales_ops_rev01", "sampleshipment")
    }
    samples_by_id = (
        {s.id: s for s in db.query(SampleRecord).filter(SampleRecord.id.in_(sample_ids)).all()}
        if sample_ids
        else {}
    )

    study_ids = {
        r.entity_id
        for r in rows
        if not r.study_code and r.entity_id and (r.entity_name or "").lower() in ("study", "studies")
    }
    studies_by_id = (
        {st.id: st for st in db.query(Study).filter(Study.id.in_(study_ids)).all()}
        if study_ids
        else {}
    )

    items: List[Dict[str, Any]] = []
    for row in rows:
        u = users_by_id.get(row.user_id) if row.user_id else None
        actor_username = row.actor_username or (u.username if u else None)
        actor_full = row.actor_name or (u.full_name if u else None) or actor_username or row.user_email or "Sistem"
        actor_email = row.user_email or (u.email if u else None)

        cat, mod = classify_audit_action(row.action, row.entity_name)
        category = row.category or cat
        module = row.module or mod

        study_code = row.study_code
        request_code = row.request_code
        ent_low = (row.entity_name or "").lower()
        if not study_code:
            if (
                ent_low in ("samplerecord", "sample_records", "sample_sales_ops_rev01", "sampleshipment")
                and row.entity_id in samples_by_id
            ):
                s = samples_by_id[row.entity_id]
                study_code = s.official_study_code or s.study_code
                request_code = request_code or s.intake_request_code
            elif ent_low in ("study", "studies") and row.entity_id in studies_by_id:
                st = studies_by_id[row.entity_id]
                study_code = getattr(st, "official_study_code", None) or st.study_code

        changes = _extract_changes(row)
        act_lbl = _action_label(row.action, row.entity_name)
        summary = _build_summary(actor_full, study_code or request_code, act_lbl, category, changes, row.reason)

        ts = row.timestamp
        ts_iso = ts.replace(tzinfo=timezone.utc).isoformat() if ts is not None else None

        items.append(
            {
                "id": row.id,
                "timestamp": ts_iso,
                "actor": {
                    "id": row.user_id,
                    "username": actor_username,
                    "full_name": actor_full,
                    "email": actor_email,
                },
                "study_code": study_code,
                "request_code": request_code,
                "module": module,
                "module_label": MODULE_LABELS.get(module, module),
                "category": category,
                "category_label": CATEGORY_LABELS.get(category, category),
                "action": row.action,
                "action_label": act_lbl,
                "summary": summary,
                "reason": row.reason,
                "changes": changes,
                "entity_name": row.entity_name,
                "entity_id": row.entity_id,
                "raw_old_values": row.old_values,
                "raw_new_values": row.new_values,
            }
        )
    return items
