"""Single-source-of-truth authorization catalog for NanoGLP.

Every screen, operational capability, workflow step permission, sensitive-data
visibility flag, and default department tree node is declared here once.
Both backend authorization checks and the frontend Yetki Agaci UI consume this
catalog dynamically via /api/v1/users/permission-catalog.
"""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, Optional, Tuple

SCREEN_DEFINITIONS: List[Dict[str, str]] = [
    {"key": "dashboard", "label": "Yönetici Paneli", "description": "Genel KPI, gecikme ve operasyon özet ekranı"},
    {"key": "samples", "label": "Numune & Çalışma Takip", "description": "Teklif, numune kabul, iş akışı ve rapor teslim ekranı"},
    {"key": "planning", "label": "Çalışma Planlama & Takvim", "description": "Çoklu çalışma planlama ve laboratuvar takvimi"},
    {"key": "personnel", "label": "Personel İş Yükü", "description": "Personel doluluk ve görev dağılım ekranı"},
    {"key": "studies", "label": "GLP Çalışmaları", "description": "Çalışma detayları, ham veriler, onaylar ve raporlar"},
    {"key": "conflicts", "label": "Açık Çakışmalar", "description": "Oda, cihaz ve personel kaynak çakışmaları"},
    {"key": "my_tasks", "label": "Bugünkü Görevlerim", "description": "Laboratuvar personeli günlük görev ekranı"},
    {"key": "users", "label": "Kullanıcı Yönetimi", "description": "Yetki ağacı, kullanıcılar, roller ve bildirim ayarları"},
    {"key": "settings", "label": "Sistem Ayarları", "description": "Cihaz, oda kapasitesi, kalibrasyon ve kısıt ayarları"},
]

VALID_NODE_TYPES: Tuple[str, ...] = ("DEPARTMENT", "GROUP")
VALID_CAPABILITY_OVERRIDES: Tuple[str, ...] = ("ALLOW", "DENY")

CAPABILITY_CATEGORIES: List[Dict[str, str]] = [
    {
        "key": "sales_workflow",
        "label": "Satış, Teklif & Numune İş Akışı",
        "description": "Adım 01–10 iş akışı yetkileri, çalışma kodu atama, test yönetimi, iptal, silme ve Excel dışa aktarma",
    },
    {
        "key": "planning_lab",
        "label": "Planlama, Laboratuvar & GLP Onay",
        "description": "Takvim/plan hazırlama, çakışma/tesis yönetimi, ham veri operatör/doğrulama ayrımı ve GLP imzaları",
    },
    {
        "key": "data_visibility",
        "label": "Hassas Veri & Alan Görünürlüğü (Gizleme)",
        "description": "Kapatıldığında ilgili veri hem arayüzden hem API yanıtlarından, dosyalardan ve Excel çıktısından gizlenir",
    },
]

# 45 capabilities across 3 categories (exact contract from design specs)
CAPABILITY_DEFINITIONS: List[Dict[str, Any]] = [
    # --- A. Satış, Teklif & Numune İş Akışı (20) ---
    {
        "key": "workflow.step_01",
        "category": "sales_workflow",
        "label": "Adım 01: Yeni Talep, Teklif & Müşteri Onay Beyanı",
        "description": "Yeni talep kaydı açma, teklif PDF'i ve müşteri onay beyanı yükleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES"}),
    },
    {
        "key": "workflow.step_02",
        "category": "sales_workflow",
        "label": "Adım 02: TIIS / CoA / SDS Yükleme & OCR Düzenleme",
        "description": "TIIS, CoA, MSDS/SDS yükleme ve okunan teknik bilgileri kontrol edip kaydetme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES"}),
    },
    {
        "key": "workflow.step_03",
        "category": "sales_workflow",
        "label": "Adım 03: TBY Belge İnceleme, Onay & Alan/Miktar Hesabı",
        "description": "Test Birim Yöneticisi belge onayı/iadesi, alan hesabı ve gerekli numune miktarı girişi",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "PLANNING_COORDINATOR"}),
    },
    {
        "key": "workflow.step_04",
        "category": "sales_workflow",
        "label": "Adım 04: Ödeme Durumu, İstanbul Geliş & Numune Fotoğrafları",
        "description": "Ödeme bilgisi, numune İstanbul geliş tarihi ve numune fotoğrafı kaydı",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES_SUPPORT"}),
    },
    {
        "key": "workflow.step_05_assign_sd",
        "category": "sales_workflow",
        "label": "Adım 05A: Çalışma Yöneticisi (ÇY) Atama (Lab Müdürü)",
        "description": "Adım 05'te numunedeki her test için sorumlu Çalışma Yöneticisini atama",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "GLP_LAB_MANAGER"}),
    },
    {
        "key": "workflow.step_05_sd_dates",
        "category": "sales_workflow",
        "label": "Adım 05B: Ay Bazlı Tahmini Analiz Dönemi Girişi (ÇY)",
        "description": "Atandığı test için FM.060 sözleşmesi ve Draft Study Plan ay bazlı (AA.YYYY) tahmini dönemini girme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "STUDY_DIRECTOR"}),
    },
    {
        "key": "workflow.step_05",
        "category": "sales_workflow",
        "label": "Adım 05C: Ay Bazlı Tahmini Analiz Dönemi Onayı (Lab Müdürü)",
        "description": "Çalışma Yöneticisinin girdiği ay bazlı (AA.YYYY) tahmini analiz dönemini kontrol edip onaylama veya iade etme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "GLP_LAB_MANAGER"}),
    },
    {
        "key": "workflow.step_06",
        "category": "sales_workflow",
        "label": "Adım 06: Sponsor Sözleşmesi (FM.060) Oluşturma",
        "description": "FM.060 Sponsor Sözleşmesi bilgilerini düzenleme ve Word çıktısı oluşturma",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES_SUPPORT"}),
    },
    {
        "key": "workflow.step_07",
        "category": "sales_workflow",
        "label": "Adım 07: İmzalı Sponsor Sözleşmesi Yükleme",
        "description": "Islak imzalı sponsor sözleşmesini sisteme yükleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES_SUPPORT"}),
    },
    {
        "key": "workflow.step_08_tby",
        "category": "sales_workflow",
        "label": "Adım 08: Çift Sevkiyat Onayı — Test Birim Yöneticisi",
        "description": "Kargolama öncesi Test Birim Yöneticisi sevkiyat onayı verme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "PLANNING_COORDINATOR"}),
    },
    {
        "key": "workflow.step_08_receiving",
        "category": "sales_workflow",
        "label": "Adım 08 & 09: Sevkiyat Onayı (Numune Kabul) & Edirne Teslim",
        "description": "Numune Kabul sevkiyat onayı ve Edirne fiziksel teslim tarihi kaydı",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TRM_KABUL", "TRM_ACCEPTANCE"}),
    },
    {
        "key": "workflow.step_09_cargo",
        "category": "sales_workflow",
        "label": "Adım 09: Kargo Fotoğrafı & Sevkiyat Notu Yükleme",
        "description": "Sevkiyat onayı sonrasında kargo fotoğrafı ve kargo notu ekleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES_SUPPORT"}),
    },
    {
        "key": "workflow.step_10",
        "category": "sales_workflow",
        "label": "Adım 10: Fatura Yükleme & Final Ödeme Güncelleme",
        "description": "Fatura dosyası yükleme ve final ödeme bilgisini güncelleme (Ödeme/Fatura görünürlüğü gerekir)",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.trm_edit",
        "category": "sales_workflow",
        "label": "Numune Kabul (TRM) Teknik Alanları & Belge Yükleme",
        "description": "TRM numune kabul bilgileri, saklama koşulları, lot/SKT ve teknik belge yükleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TRM_KABUL", "TRM_ACCEPTANCE"}),
    },
    {
        "key": "sample.assign_study_code",
        "category": "sales_workflow",
        "label": "GLP Çalışma Kodu & Talep No (TLP) Atama/Düzenleme",
        "description": "Resmî GLP çalışma kodu atama ve TLP talep kodunu düzenleme",
        "parent_screen": "samples",
        "access_mode": "ANY_NON_NONE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "GLPTOTLP"}),
    },
    {
        "key": "sample.manage_tests",
        "category": "sales_workflow",
        "label": "Numuneye Test Ekleme & Düşen Testi Çıkarma",
        "description": "Numune kaydına yeni analiz ekleme veya müşterinin vazgeçtiği testi çıkarma",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.add_quote_sample",
        "category": "sales_workflow",
        "label": "Teklife Yeni Numune Ekleme & Teklif Bilgisi Düzenleme",
        "description": "Mevcut teklife kardeş numune ekleme ve teklif geçerlilik/sponsor bilgisini düzenleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.edit_notes",
        "category": "sales_workflow",
        "label": "Çalışma / Satış Notu Ekleme & Düzenleme",
        "description": "Çekmecedeki Çalışma / Satış Notu alanını düzenleme (Satış Notları görünürlüğü gerekir)",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.confirm_sales_delivery",
        "category": "sales_workflow",
        "label": "Satış Taslak / Final Rapor Teslimat Teyidi",
        "description": "Müşteriye taslak/final rapor gönderimini satış tarafında teyit etme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.cancel",
        "category": "sales_workflow",
        "label": "Çalışmayı İptal Etme",
        "description": "Aktif bir talep veya çalışmayı gerekçesiyle iptal durumuna alma",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "SALES_MANAGER", "SALES", "SALES_SUPPORT"}),
    },
    {
        "key": "sample.delete",
        "category": "sales_workflow",
        "label": "Çalışma / Talebi Kalıcı Silme",
        "description": "Kayıtları ve bağlı alt testleri sistemden kalıcı olarak silme (varsayılan yalnızca SYSADMIN)",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN"}),
    },
    {
        "key": "sample.export_excel",
        "category": "sales_workflow",
        "label": "Tüm Çalışmaları Excel Olarak Dışa Aktarma",
        "description": "GLP ve Non-GLP çalışma listesini Study Status Excel formatında indirme",
        "parent_screen": "samples",
        "access_mode": "READ",
        "kind": "action",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "EXECUTIVE", "TFM", "SALES_MANAGER", "SALES",
            "SALES_SUPPORT", "PLANNING_COORDINATOR", "GLP_LAB_MANAGER", "STUDY_DIRECTOR", "QA",
        }),
    },
    # --- B. Planlama, Laboratuvar & GLP Onay (11) ---
    {
        "key": "planning.prepare_schedule",
        "category": "planning_lab",
        "label": "Çoklu Planlama, Taslak Takvim Oluşturma & Tarih Girişi",
        "description": "Deney başlangıç tarihi ile taslak (DRAFT) takvim oluşturma, yeniden planlama ve taslak rapor hedef tarihi düzenleme",
        "parent_screen": "planning",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "PLAN_PREPARER", "GLP_LAB_MANAGER", "STUDY_DIRECTOR"}),
    },
    {
        "key": "planning.lab_manager_approve",
        "category": "planning_lab",
        "label": "Operasyonel Çalışma Planı Onayı & Tarih Revizyonu (Lab Müdürü)",
        "description": "ÇY'nin oluşturduğu DRAFT çalışma takvimini kontrol edip APPROVED yapma veya tarih revizyonu isteme",
        "parent_screen": "planning",
        "parent_screens": ("planning", "samples"),
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "GLP_LAB_MANAGER"}),
    },
    {
        "key": "planning.preview_plan",
        "category": "planning_lab",
        "label": "Çalışma Planı Önizleme & Takvim Hesaplama",
        "description": "Planlama ekranında deney başlangıç tarihine göre takvim ve çakışma önizlemesi alma",
        "parent_screen": "planning",
        "access_mode": "READ",
        "kind": "action",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "PLAN_PREPARER", "GLP_LAB_MANAGER", "TFM", "STUDY_DIRECTOR",
        }),
    },
    {
        "key": "planning.auto_approve",
        "category": "planning_lab",
        "label": "Planlama Sırasında Otomatik Onay",
        "description": "Yeni planlanan çalışmayı tek adımda onaylı olarak kaydetme",
        "parent_screen": "planning",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN"}),
    },
    {
        "key": "conflicts.resolve",
        "category": "planning_lab",
        "label": "Açık Çakışmaları Yeniden Hesaplama & Çözümleme",
        "description": "Oda, cihaz ve personel çakışmalarını yeniden hesaplama ve çözüm uygulama",
        "parent_screen": "conflicts",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TFM"}),
    },
    {
        "key": "settings.facility_manage",
        "category": "planning_lab",
        "label": "Cihaz, Oda Kapasitesi, Kalibrasyon & Kısıt Yönetimi",
        "description": "Tesis cihazları, kalibrasyon kayıtları, oda kapasiteleri ve test kısıtlarını düzenleme",
        "parent_screen": "settings",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TFM"}),
    },
    {
        "key": "studies.manage_direct",
        "category": "planning_lab",
        "label": "Doğrudan Çalışma Kaydı Oluşturma (POST /studies)",
        "description": "Numune akışı dışında doğrudan yeni çalışma kaydı oluşturma",
        "parent_screen": "studies",
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN"}),
    },
    {
        "key": "studies.raw_data_entry",
        "category": "planning_lab",
        "label": "Ham Veri Dijital Girişi & Tarama Yükleme (Operatör)",
        "description": "FM formlarına dijital ölçüm girişi ve kâğıt tarama yükleme (GLP: Lab Müdürü ve QA varsayılan kapalı)",
        "parent_screen": "studies",
        "parent_screens": ("studies", "my_tasks"),
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TFM", "STUDY_DIRECTOR", "VET", "TECHNICIAN", "EXTRACTION_TECHNICIAN", "TECH", "ANALYST"}),
    },
    {
        "key": "studies.raw_data_verify",
        "category": "planning_lab",
        "label": "Ham Veri / OCR İkinci Kişi Doğrulama & İnceleme (GLP Review)",
        "description": "Dijital kayıt ile tarama OCR karşılaştırmasını ikinci kişi olarak doğrulama veya iade etme",
        "parent_screen": "studies",
        "access_mode": "READ",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TFM", "STUDY_DIRECTOR", "QA"}),
    },
    {
        "key": "studies.report_export",
        "category": "planning_lab",
        "label": "Taslak / Final Word Raporu Üretme & İndirme",
        "description": "Doğrulanmış verilerden taslak veya final çalışma raporlarını indirme",
        "parent_screen": "studies",
        "parent_screens": ("studies", "samples"),
        "access_mode": "READ",
        "kind": "action",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "TFM", "STUDY_DIRECTOR", "GLP_LAB_MANAGER",
            "QA", "EXECUTIVE", "PLANNING_COORDINATOR",
        }),
    },
    {
        "key": "glp.sd_sign",
        "category": "planning_lab",
        "label": "Çalışma Yöneticisi (ÇY/SD) Plan & Rapor İmzası",
        "description": "Atandığı çalışmada ÇY imzası atma (GLP: TFM çıkar çatışması ve atanan çalışma kuralı korunur)",
        "parent_screen": "samples",
        "parent_screens": ("samples", "studies"),
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"STUDY_DIRECTOR"}),
    },
    {
        "key": "glp.qa_sign",
        "category": "planning_lab",
        "label": "Kalite Kontrol / Güvence (QA/QC) Plan & Rapor İmzası",
        "description": "Çalışma planı ve raporunda QA/QC imzası atma (GLP: ÇY ≠ QA çift kişi kuralı korunur)",
        "parent_screen": "samples",
        "parent_screens": ("samples", "studies"),
        "access_mode": "READ",
        "kind": "action",
        "default_roles": frozenset({"QA"}),
    },
    {
        "key": "lab.ethics_approval",
        "category": "planning_lab",
        "label": "Adım 12: Çalışma Adı & Islak İmzalı Etik Kurul Onay Belgesi",
        "description": "Edirne kabulü sonrası çalışma adını belirleme ve ıslak imzalı etik kurul onay taramasını yükleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "STUDY_DIRECTOR"}),
    },
    {
        "key": "lab.animal_order_manage",
        "category": "planning_lab",
        "label": "Adım 13: Hayvan Siparişi & Kabul Belgeleri (3+1 Belge — Lab Müdürü)",
        "description": "Hayvan siparişi, teslim/uygunluk/dezenfeksiyon belgeleri ve hasar tutanağını görüntüleme ve yönetme (yalnız Lab Müdürü + SYSADMIN)",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "GLP_LAB_MANAGER"}),
    },
    {
        "key": "report.koray_draft_dispatch",
        "category": "planning_lab",
        "label": "Adım 15A: Taslak Rapor Gönderildi İşaretleme",
        "description": "Tam ödeme sonrası taslak raporun müşteriye gönderildiğini kaydetme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TRM_KABUL", "TRM_ACCEPTANCE"}),
    },
    {
        "key": "report.koray_draft_customer_approval",
        "category": "planning_lab",
        "label": "Adım 15B: Müşteri Taslak Rapor Onayı & Beyan Yükleme",
        "description": "Müşteriden gelen taslak rapor onay maili/beyanını yükleyip onaylandı olarak işaretleme",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TRM_KABUL", "TRM_ACCEPTANCE"}),
    },
    {
        "key": "report.tby_final_sign",
        "category": "planning_lab",
        "label": "Adım 16A: Final Rapor TBY Yayın Onayı",
        "description": "Final rapor müşteriye gönderilmeden önce Test Birim / Tesis Yöneticisi onayı verme",
        "parent_screen": "samples",
        "parent_screens": ("samples", "studies"),
        "access_mode": "WRITE",
        "kind": "action",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "PLANNING_COORDINATOR", "TFM"}),
    },
    {
        "key": "report.koray_final_dispatch",
        "category": "planning_lab",
        "label": "Adım 16B: Final Rapor Gönderildi & Çalışmayı Kapatma",
        "description": "SD + TBY + QA onayları tamamlanan final raporu müşteriye gönderip çalışmayı Biten olarak kapatma",
        "parent_screen": "samples",
        "access_mode": "WRITE",
        "kind": "workflow",
        "default_roles": frozenset({"SYSADMIN", "ADMIN", "TRM_KABUL", "TRM_ACCEPTANCE"}),
    },
    # --- C. Hassas Veri & Alan Görünürlüğü — Gizleme Yetkileri (5) ---
    {
        "key": "visibility.financials",
        "category": "data_visibility",
        "label": "Ödeme Tutarı, Ödeme Durumu, Fatura No & Fatura Dosyası",
        "description": "Kapalıysa ödeme/fatura alanları tüm API yanıtlarından ve Excel'den maskelenir, fatura indirilemez",
        "parent_screen": "samples",
        "access_mode": "READ",
        "kind": "visibility",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "EXECUTIVE", "TFM", "SALES_MANAGER",
            "SALES", "SALES_SUPPORT", "GLP_LAB_MANAGER", "TRM_KABUL", "TRM_ACCEPTANCE",
        }),
    },
    {
        "key": "visibility.customer_contact",
        "category": "data_visibility",
        "label": "Müşteri Yetkili Adı, Telefon, E-posta, Firma Adresi & Fatura Firması",
        "description": "Kapalıysa müşteri iletişim ve adres bilgileri tüm ekranlardan ve API yanıtlarından gizlenir",
        "parent_screen": "samples",
        "parent_screens": ("samples", "studies"),
        "access_mode": "READ",
        "kind": "visibility",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "EXECUTIVE", "TFM", "SALES_MANAGER",
            "SALES", "SALES_SUPPORT", "GLP_LAB_MANAGER", "PLANNING_COORDINATOR",
        }),
    },
    {
        "key": "visibility.commercial_docs",
        "category": "data_visibility",
        "label": "Teklif PDF'i, Müşteri Onay Beyanı & Sponsor Sözleşmesi Dosyaları",
        "description": "Kapalıysa ticari belgeler gizlenir, indirme/önizleme ve FM.060 sözleşme üretimi engellenir",
        "parent_screen": "samples",
        "access_mode": "READ",
        "kind": "visibility",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "EXECUTIVE", "TFM", "SALES_MANAGER",
            "SALES", "SALES_SUPPORT", "GLP_LAB_MANAGER", "PLANNING_COORDINATOR", "PLAN_PREPARER", "QA",
        }),
    },
    {
        "key": "visibility.sales_notes",
        "category": "data_visibility",
        "label": "Satış / Çalışma Notu, Destek Notu & Kargo Notu",
        "description": "Kapalıysa satış ve çalışma notları gizlenir ve düzenlenemez (TRM teknik teslimat notu korunur)",
        "parent_screen": "samples",
        "access_mode": "READ",
        "kind": "visibility",
        "default_roles": frozenset({
            "SYSADMIN", "ADMIN", "EXECUTIVE", "TFM", "SALES_MANAGER",
            "SALES", "SALES_SUPPORT", "GLP_LAB_MANAGER", "PLANNING_COORDINATOR",
            "PLAN_PREPARER", "TRM_KABUL", "TRM_ACCEPTANCE", "STUDY_DIRECTOR", "QA",
        }),
    },
    {
        "key": "visibility.audit_logs",
        "category": "data_visibility",
        "label": "Sistem Denetim İzi (Audit Log) & Kullanıcı Giriş/Çıkış Kayıtları",
        "description": "Varsayılan yalnızca SYSADMIN'e açıktır; başka kullanıcıya açılırsa gizli alanları yine maskelenir",
        "parent_screen": "users",
        "parent_screens": ("users", "samples", "dashboard", "studies"),
        "access_mode": "READ",
        "kind": "visibility",
        "default_roles": frozenset({"SYSADMIN"}),
    },
]

CAPABILITY_BY_KEY: Dict[str, Dict[str, Any]] = {item["key"]: item for item in CAPABILITY_DEFINITIONS}
VALID_CAPABILITY_KEYS: FrozenSet[str] = frozenset(CAPABILITY_BY_KEY.keys())

# Default root departments (non-cascading visual folders; baseline defaults apply ONLY to direct members)
DEFAULT_DEPARTMENT_NODES: List[Dict[str, Any]] = [
    {
        "role_code": "DEPT_MANAGEMENT",
        "role_label": "Yönetim",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 10,
        "allowed_menus": ["dashboard", "samples"],
        "screen_permissions": {"dashboard": "READ", "samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_SALES",
        "role_label": "Satış",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 20,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_PLANNING_INTAKE",
        "role_label": "Planlama ve Numune Kabul",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 30,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_LAB",
        "role_label": "Laboratuvar",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 40,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_REPORTING",
        "role_label": "Raporlama",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 50,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_SYSTEM",
        "role_label": "Sistem Yönetimi",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 60,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "DEPT_LEGACY",
        "role_label": "Eski / Geçiş Rolleri",
        "parent_role_code": None,
        "node_type": "DEPARTMENT",
        "sort_order": 90,
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "READ"},
        "is_read_only": True,
        "is_system": True,
    },
]

DEFAULT_ROLE_TREE_META: Dict[str, Dict[str, Any]] = {
    # Yönetim
    "EXECUTIVE": {"parent_role_code": "DEPT_MANAGEMENT", "node_type": "GROUP", "sort_order": 11},
    "TFM": {"parent_role_code": "DEPT_MANAGEMENT", "node_type": "GROUP", "sort_order": 12},
    # Satış
    "SALES_MANAGER": {"parent_role_code": "DEPT_SALES", "node_type": "GROUP", "sort_order": 21},
    "SALES": {"parent_role_code": "DEPT_SALES", "node_type": "GROUP", "sort_order": 22},
    "SALES_SUPPORT": {"parent_role_code": "DEPT_SALES", "node_type": "GROUP", "sort_order": 23},
    # Planlama ve Numune Kabul
    "GLP_LAB_MANAGER": {"parent_role_code": "DEPT_PLANNING_INTAKE", "node_type": "GROUP", "sort_order": 31},
    "PLANNING_COORDINATOR": {"parent_role_code": "DEPT_PLANNING_INTAKE", "node_type": "GROUP", "sort_order": 32},
    "TRM_KABUL": {"parent_role_code": "DEPT_PLANNING_INTAKE", "node_type": "GROUP", "sort_order": 33},
    # Laboratuvar
    "STUDY_DIRECTOR": {"parent_role_code": "DEPT_LAB", "node_type": "GROUP", "sort_order": 41},
    "TECHNICIAN": {"parent_role_code": "DEPT_LAB", "node_type": "GROUP", "sort_order": 42},
    "EXTRACTION_TECHNICIAN": {"parent_role_code": "DEPT_LAB", "node_type": "GROUP", "sort_order": 43},
    "VET": {"parent_role_code": "DEPT_LAB", "node_type": "GROUP", "sort_order": 44},
    "ANALYST": {"parent_role_code": "DEPT_LAB", "node_type": "GROUP", "sort_order": 45},
    # Raporlama
    "QA": {"parent_role_code": "DEPT_REPORTING", "node_type": "GROUP", "sort_order": 51},
    # Sistem Yönetimi
    "SYSADMIN": {"parent_role_code": "DEPT_SYSTEM", "node_type": "GROUP", "sort_order": 61},
    # Eski / Geçiş Rolleri (shown in tree only when assigned to users or customized)
    "GLPTOTLP": {"parent_role_code": "DEPT_LEGACY", "node_type": "GROUP", "sort_order": 91},
    "PLAN_PREPARER": {"parent_role_code": "DEPT_LEGACY", "node_type": "GROUP", "sort_order": 92},
    "TRM_ACCEPTANCE": {"parent_role_code": "DEPT_LEGACY", "node_type": "GROUP", "sort_order": 93},
    "TECH": {"parent_role_code": "DEPT_LEGACY", "node_type": "GROUP", "sort_order": 94},
    "ADMIN": {"parent_role_code": "DEPT_LEGACY", "node_type": "GROUP", "sort_order": 95},
}


def default_tree_meta_for_role(role_code: str) -> Dict[str, Any]:
    code = str(role_code or "").strip().upper()
    for dept in DEFAULT_DEPARTMENT_NODES:
        if dept["role_code"] == code:
            return {
                "parent_role_code": None,
                "node_type": "DEPARTMENT",
                "sort_order": dept["sort_order"],
            }
    meta = DEFAULT_ROLE_TREE_META.get(code)
    if meta:
        return dict(meta)
    return {"parent_role_code": None, "node_type": "GROUP", "sort_order": 100}


def default_capabilities_for_role(role_code: str) -> Dict[str, bool]:
    code = str(role_code or "").strip().upper()
    return {item["key"]: (code in item["default_roles"]) for item in CAPABILITY_DEFINITIONS}


def normalize_role_capabilities(raw: Optional[Dict[str, Any]], role_code: str) -> Dict[str, bool]:
    """Merge stored role capability_permissions over catalog defaults so new keys auto-backfill."""
    defaults = default_capabilities_for_role(role_code)
    if not isinstance(raw, dict):
        return defaults
    merged = dict(defaults)
    for k, v in raw.items():
        if k in VALID_CAPABILITY_KEYS and isinstance(v, bool):
            merged[k] = v
    return merged


def normalize_custom_capabilities(raw: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Validate and normalize per-user capability overrides ({cap_key: 'ALLOW' | 'DENY'})."""
    if not isinstance(raw, dict):
        return {}
    cleaned: Dict[str, str] = {}
    for k, v in raw.items():
        if k not in VALID_CAPABILITY_KEYS:
            continue
        val = str(v or "").strip().upper()
        if val in VALID_CAPABILITY_OVERRIDES:
            cleaned[k] = val
    return cleaned


def get_permission_catalog_payload() -> Dict[str, Any]:
    """Return the dynamic catalog structure consumed by the frontend Yetki Agaci UI."""
    categories_out: List[Dict[str, Any]] = []
    for cat in CAPABILITY_CATEGORIES:
        caps = [
            {
                "key": c["key"],
                "label": c["label"],
                "description": c["description"],
                "parent_screen": c["parent_screen"],
                "parent_screens": list(c.get("parent_screens") or (c["parent_screen"],)),
                "access_mode": c["access_mode"],
                "kind": c["kind"],
            }
            for c in CAPABILITY_DEFINITIONS
            if c["category"] == cat["key"]
        ]
        categories_out.append({
            "key": cat["key"],
            "label": cat["label"],
            "description": cat["description"],
            "capabilities": caps,
        })
    return {
        "screens": list(SCREEN_DEFINITIONS),
        "categories": categories_out,
    }
