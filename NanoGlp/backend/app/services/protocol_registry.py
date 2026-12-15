"""Study-scoped, versioned test protocol registry and readiness contract.

Every study's plan, schedule, FM form list, calculations, approvals, and Word
outputs resolve strictly from that study's persisted `(template_code, template_version)`.
Adding a new test later only requires registering a new `ProtocolSpec` here
without modifying existing test rules across endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.services.templates import DEFAULT_TEMPLATE_CODE, TEMPLATES, resolve_template_code

INTRACUTANEOUS_CODE = "ISO_10993_23_IC"
CYTOTOXICITY_CODE = "ISO_10993_5_CYTO"
SENSITIZATION_CODE = "ISO_10993_10_SENS"
ACUTE_CODE = "ISO_10993_11_ACUTE"

INTRACUTANEOUS_PROD_VERSION = "ic-v1"
ACUTE_PROD_VERSION = "acute-v1"
SENSITIZATION_PROD_VERSION = "sens-gpmt-v1"
CYTOTOXICITY_DRAFT_VERSION = "cyto-mtt-l929-draft-v0"
UNREADY_CATALOG_VERSION = "catalog-unready-v0"

SENSITIZATION_PENDING_CONFIRMATIONS: Tuple[Dict[str, str], ...] = (
    {
        "key": "ethics_and_test_system",
        "title": "Geçerli etik kurul kararı ve test sistemi",
        "description": "Etik kurul kararının tarih, hayvan türü ve sayısı bilgileri imzalı nüsha ile teyit bekliyor.",
        "owner": "ÇY / QA",
    },
    {
        "key": "gpmt_schedule",
        "title": "GPMT faz takvimi ve kaynak pencereleri",
        "description": "Deney başlangıcı, aklimatizasyon süresi, faz tarihleri ve görev pencereleri teyit bekliyor.",
        "owner": "Planlama / ÇY",
    },
    {
        "key": "gpmt_scoring_sources",
        "title": "Çalışmaya ait FM.092 ve EX.001 kayıtlarının kontrolü",
        "description": "Referansta Tablo 9 polar, Tablo 10 apolar grupları içerir. Her yeni çalışmada grup ve hayvan kimlikleri kendi kaynaklarından doğrulanır.",
        "owner": "ÇY / QA",
    },
    {
        "key": "gpmt_templates_and_approvals",
        "title": "Güncel plan ve rapor şablonları ile onay akışı",
        "description": "Çalışma Planı, Taslak ve Nihai Rapor şablonları ile sponsor onayının kayıt biçimi teyit bekliyor.",
        "owner": "ÇY / QA / Yönetim",
    },
)

CYTO_PENDING_CONFIRMATIONS: Tuple[Dict[str, str], ...] = (
    {
        "key": "blank_formula",
        "title": "Blank ortalama yöntemi (SOP.041)",
        "description": "48 blank kuyucuğu eşit ağırlıklı ortalama mı yoksa 4 kenar grubu (sağ/sol/üst/alt) eşit ağırlıklı ortalama mı kullanılacağı teyit bekliyor.",
        "owner": "ÇY / QA",
    },
    {
        "key": "control_thresholds",
        "title": "Kontrol geçerlilik eşikleri ve sınır ifadeleri",
        "description": "Pozitif/negatif kontrol limitleri, ±%15 fark yönü ve > / >= sınır ifadesi SOP.041 üzerinden teyit bekliyor.",
        "owner": "ÇY / QA",
    },
    {
        "key": "morphology_source",
        "title": "Morfoloji rapor metni kaynağı",
        "description": "Mikroskobik morfoloji değerlendirme metninin kaynak yapısı teyit bekliyor; FM.243 'Uygun' kaydından otomatik metin üretilmez.",
        "owner": "ÇY",
    },
    {
        "key": "schedule_offsets",
        "title": "Sabit görev tarihleri ve cihaz pencereleri",
        "description": "L929 pasajlama, ekstraksiyon, dozlama ve 24s MTT okuma gün ofsetleri ile CO2 inkübatör/etüv pencereleri teyit bekliyor.",
        "owner": "Planlama / ÇY",
    },
    {
        "key": "clean_word_templates",
        "title": "Temiz düzenlenebilir Word şablonları",
        "description": "In Vitro Sitotoksisite için onaylı Study Plan ve Draft/Final Report .docx şablonları teyit bekliyor.",
        "owner": "QA / ÇY",
    },
    {
        "key": "approval_sponsor_and_order",
        "title": "Sponsor onay yetki modeli ve onay sırası",
        "description": "Sponsor adımının mevcut yetki modeliyle nasıl işletileceği (harici hesap vs harici kanıt kaydı) ve ÇY/QA/Yönetim/Sponsor sıra kuralı teyit bekliyor.",
        "owner": "Yönetim / QA",
    },
    {
        "key": "environmental_storage_closure",
        "title": "Saklama ve çevresel cihaz günlükleri kapanış kuralı",
        "description": "FM.027 vb. inkübatör/ortam kayıtlarının rapor kapanışındaki zorunluluk kapısı teyit bekliyor.",
        "owner": "QA / Laboratuvar",
    },
)


class UnknownProtocolError(ValueError):
    """Raised when an unrecognized template_code is supplied."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(f"Katalogda tanımlı olmayan test şablon kodu: '{code}'.")


class ProtocolReadinessError(PermissionError):
    """Structured error raised when a protocol capability is not ready or unsupported."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        capability: str,
        readiness: Dict[str, Any],
        status_code: int = 409,
    ):
        self.error_code = code
        self.message = message
        self.capability = capability
        self.readiness = readiness
        self.status_code = status_code
        super().__init__(message)

    def to_detail(self) -> Dict[str, Any]:
        return {
            "code": self.error_code,
            "message": self.message,
            "capability": self.capability,
            "blocking_reasons": list(self.readiness.get("blocking_reasons") or []),
            "pending_confirmations": list(self.readiness.get("pending_confirmations") or []),
            "readiness": self.readiness,
        }

    def to_http_exception(self) -> HTTPException:
        return HTTPException(status_code=self.status_code, detail=self.to_detail())


@dataclass(frozen=True)
class ProtocolSpec:
    template_code: str
    template_version: str
    standard: str
    title: str
    category: str  # IN_VIVO | IN_VITRO | ANALYTICAL
    lifecycle_status: str  # PRODUCTION | DRAFT_TEST_MODE | NOT_READY
    readiness_status: str  # READY | DRAFT_PENDING_CONFIRMATION | PROTOCOL_NOT_READY
    schedule_mode: str  # FIXED_STANDARD | DRAFT_PROVISIONAL | UNAVAILABLE
    capabilities: Dict[str, bool] = field(default_factory=dict)
    pending_confirmations: Tuple[Dict[str, str], ...] = ()
    capability_block_reasons: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    study_plan_builder_key: Optional[str] = None
    draft_report_builder_key: Optional[str] = None


_IC_CAPABILITIES: Dict[str, bool] = {
    "planning_preview": True,
    "draft_schedule": True,
    "operational_plan_approval": True,
    "study_plan_docx": True,
    "raw_data_verification": True,
    "raw_data_in_draft_test_mode": False,
    "cytotoxicity_mtt_workspace": False,
    "draft_report_docx": True,
    "final_report_release": True,
    "customer_draft_approval": True,
    "shared_sources": True,
    "fm084_legacy_routes": True,
    "sd_ic_workspace": True,
    "uses_water_bath_72h": True,
    "uses_animals": True,
    "uses_study_approval_workflow": True,
    "uses_system_calibration": True,
    "sample_workflow_plan_sign": True,
    "sample_workflow_final_sign": True,
}

_CYTO_CAPABILITIES: Dict[str, bool] = {
    "planning_preview": True,
    "draft_schedule": True,
    "operational_plan_approval": False,
    "study_plan_docx": False,
    "raw_data_verification": True,
    "raw_data_in_draft_test_mode": True,
    "cytotoxicity_mtt_workspace": True,
    "draft_report_docx": False,
    "final_report_release": False,
    "customer_draft_approval": False,
    "shared_sources": False,
    "fm084_legacy_routes": False,
    "sd_ic_workspace": False,
    "uses_water_bath_72h": False,
    "uses_animals": False,
    "uses_study_approval_workflow": True,
    "uses_system_calibration": False,
    "sample_workflow_plan_sign": False,
    "sample_workflow_final_sign": False,
}

_CYTO_BLOCK_REASONS: Dict[str, Tuple[str, str]] = {
    "operational_plan_approval": (
        "OPERATIONAL_APPROVAL_NOT_READY",
        "In Vitro Sitotoksisite (ISO 10993-5) test ortamında taslak durumdadır. Sabit görev tarihleri, SOP.041 eşikleri ve onay kuralları doğrulanmadan operasyonel plan onayı açılamaz.",
    ),
    "study_plan_docx": (
        "STUDY_PLAN_TEMPLATE_NOT_READY",
        "In Vitro Sitotoksisite (ISO 10993-5) için temiz düzenlenebilir Study Plan Word şablonu doğrulanmadığından resmî Study Plan (.docx) üretimi kapalıdır.",
    ),
    "draft_report_docx": (
        "REPORT_GENERATOR_NOT_READY",
        "In Vitro Sitotoksisite (ISO 10993-5) için temiz Word rapor şablonu ve SOP.041 geçerlilik/morfoloji kuralları doğrulanmadığından taslak rapor (.docx) üretimi kapalıdır.",
    ),
    "final_report_release": (
        "FINAL_REPORT_NOT_READY",
        "In Vitro Sitotoksisite (ISO 10993-5) taslak modundadır; teyit bekleyen kaynaklar tamamlanmadan nihai rapor serbest bırakılamaz veya çalışma sonlandırılamaz.",
    ),
    "customer_draft_approval": (
        "DRAFT_APPROVAL_NOT_READY",
        "In Vitro Sitotoksisite (ISO 10993-5) için resmî taslak rapor üretimi açılmadan müşteri taslak onayı kaydedilemez.",
    ),
    "shared_sources": (
        "SHARED_SOURCE_NOT_SUPPORTED",
        "Ortak hayvan odası/kabul kaynak bağlantısı (FM.024/FM.083) yalnızca hayvanlı in vivo çalışmalarda geçerlidir.",
    ),
    "fm084_legacy_routes": (
        "PROTOCOL_NOT_SUPPORTED_BY_FM084",
        "FM.084 ve İntrakütanöz rapor/SD çalışma alanı yalnızca ISO 10993-23 İntrakütanöz Reaktivite çalışmaları için geçerlidir.",
    ),
    "sd_ic_workspace": (
        "PROTOCOL_NOT_SUPPORTED_BY_FM084",
        "İntrakütanöz SD rapor alanı yalnızca ISO 10993-23 çalışmaları için geçerlidir.",
    ),
    "sample_workflow_plan_sign": (
        "APPROVAL_WORKFLOW_REQUIRED",
        "Sitotoksisite çalışma planı onay adımları (ÇY, QA, Yönetim, Sponsor) çalışmanın Onaylar panelinden izlenir; resmî plan onayı kaynak teyidi bekler.",
    ),
    "sample_workflow_final_sign": (
        "FINAL_REPORT_NOT_READY",
        "In Vitro Sitotoksisite taslak modundadır; teyit bekleyen rapor kaynakları doğrulanmadan final rapor imzası açılamaz.",
    ),
}

_UNREADY_CAPABILITIES: Dict[str, bool] = {
    "planning_preview": False,
    "draft_schedule": False,
    "operational_plan_approval": False,
    "study_plan_docx": False,
    "raw_data_verification": False,
    "raw_data_in_draft_test_mode": False,
    "cytotoxicity_mtt_workspace": False,
    "draft_report_docx": False,
    "final_report_release": False,
    "customer_draft_approval": False,
    "shared_sources": False,
    "fm084_legacy_routes": False,
    "sd_ic_workspace": False,
    "uses_water_bath_72h": False,
    "uses_animals": True,
    "uses_study_approval_workflow": False,
    "uses_system_calibration": False,
    "sample_workflow_plan_sign": False,
    "sample_workflow_final_sign": False,
}

_ACUTE_CAPABILITIES: Dict[str, bool] = {
    "planning_preview": True,
    "draft_schedule": True,
    "operational_plan_approval": True,
    "study_plan_docx": True,
    "raw_data_verification": True,
    "raw_data_in_draft_test_mode": False,
    "cytotoxicity_mtt_workspace": False,
    "acute_sample_workspace": True,
    "sensitization_sample_workspace": False,
    "draft_report_docx": True,
    "final_report_release": True,
    "customer_draft_approval": True,
    "shared_sources": False,
    "fm084_legacy_routes": False,
    "sd_ic_workspace": False,
    "uses_water_bath_72h": True,
    "uses_animals": True,
    "uses_study_approval_workflow": True,
    "uses_system_calibration": False,
    "sample_workflow_plan_sign": True,
    "sample_workflow_final_sign": True,
}

_SENS_CAPABILITIES: Dict[str, bool] = {
    "planning_preview": True,
    "draft_schedule": True,
    "operational_plan_approval": True,
    "study_plan_docx": True,
    "raw_data_verification": True,
    "raw_data_in_draft_test_mode": False,
    "cytotoxicity_mtt_workspace": False,
    "acute_sample_workspace": False,
    "sensitization_sample_workspace": True,
    "draft_report_docx": True,
    "final_report_release": True,
    "customer_draft_approval": True,
    "shared_sources": False,
    "fm084_legacy_routes": False,
    "sd_ic_workspace": False,
    "uses_water_bath_72h": True,
    "uses_animals": True,
    "uses_study_approval_workflow": True,
    "uses_system_calibration": False,
    "sample_workflow_plan_sign": True,
    "sample_workflow_final_sign": True,
}

_NON_IC_IN_VIVO_BLOCK_REASONS: Dict[str, Tuple[str, str]] = {
    "fm084_legacy_routes": (
        "PROTOCOL_NOT_SUPPORTED_BY_FM084",
        "İntrakütanöz FM.084 / FM.180 uçları yalnızca ISO 10993-23 İntrakütanöz Reaktivite çalışmaları için geçerlidir.",
    ),
    "sd_ic_workspace": (
        "PROTOCOL_NOT_SUPPORTED_BY_FM084",
        "İntrakütanöz SD rapor alanı yalnızca ISO 10993-23 çalışmaları için geçerlidir.",
    ),
}

_REGISTERED_SPECS: Dict[Tuple[str, str], ProtocolSpec] = {
    (INTRACUTANEOUS_CODE, INTRACUTANEOUS_PROD_VERSION): ProtocolSpec(
        template_code=INTRACUTANEOUS_CODE,
        template_version=INTRACUTANEOUS_PROD_VERSION,
        standard=TEMPLATES[INTRACUTANEOUS_CODE].standard,
        title=TEMPLATES[INTRACUTANEOUS_CODE].title,
        category="IN_VIVO",
        lifecycle_status="PRODUCTION",
        readiness_status="READY",
        schedule_mode="FIXED_STANDARD",
        capabilities=dict(_IC_CAPABILITIES),
        pending_confirmations=(),
        capability_block_reasons={},
        study_plan_builder_key="IC_STUDY_PLAN_DOCX",
        draft_report_builder_key="IC_DRAFT_REPORT_DOCX",
    ),
    (ACUTE_CODE, ACUTE_PROD_VERSION): ProtocolSpec(
        template_code=ACUTE_CODE,
        template_version=ACUTE_PROD_VERSION,
        standard=TEMPLATES[ACUTE_CODE].standard,
        title=TEMPLATES[ACUTE_CODE].title,
        category="IN_VIVO",
        lifecycle_status="PRODUCTION",
        readiness_status="READY",
        schedule_mode="FIXED_STANDARD",
        capabilities=dict(_ACUTE_CAPABILITIES),
        pending_confirmations=(),
        capability_block_reasons=dict(_NON_IC_IN_VIVO_BLOCK_REASONS),
        study_plan_builder_key="ACUTE_STUDY_PLAN_DOCX",
        draft_report_builder_key="ACUTE_DRAFT_REPORT_DOCX",
    ),
    (SENSITIZATION_CODE, SENSITIZATION_PROD_VERSION): ProtocolSpec(
        template_code=SENSITIZATION_CODE,
        template_version=SENSITIZATION_PROD_VERSION,
        standard=TEMPLATES[SENSITIZATION_CODE].standard,
        title=TEMPLATES[SENSITIZATION_CODE].title,
        category="IN_VIVO",
        lifecycle_status="PRODUCTION",
        readiness_status="READY",
        schedule_mode="FIXED_STANDARD",
        capabilities=dict(_SENS_CAPABILITIES),
        pending_confirmations=(),
        capability_block_reasons=dict(_NON_IC_IN_VIVO_BLOCK_REASONS),
        study_plan_builder_key="SENS_STUDY_PLAN_DOCX",
        draft_report_builder_key="SENS_DRAFT_REPORT_DOCX",
    ),
    (CYTOTOXICITY_CODE, CYTOTOXICITY_DRAFT_VERSION): ProtocolSpec(
        template_code=CYTOTOXICITY_CODE,
        template_version=CYTOTOXICITY_DRAFT_VERSION,
        standard=TEMPLATES[CYTOTOXICITY_CODE].standard,
        title=TEMPLATES[CYTOTOXICITY_CODE].title,
        category="IN_VITRO",
        lifecycle_status="DRAFT_TEST_MODE",
        readiness_status="DRAFT_PENDING_CONFIRMATION",
        schedule_mode="DRAFT_PROVISIONAL",
        capabilities=dict(_CYTO_CAPABILITIES),
        pending_confirmations=CYTO_PENDING_CONFIRMATIONS,
        capability_block_reasons=dict(_CYTO_BLOCK_REASONS),
        study_plan_builder_key=None,
        draft_report_builder_key=None,
    ),
}

DEFAULT_VERSIONS_BY_CODE: Dict[str, str] = {
    INTRACUTANEOUS_CODE: INTRACUTANEOUS_PROD_VERSION,
    ACUTE_CODE: ACUTE_PROD_VERSION,
    SENSITIZATION_CODE: SENSITIZATION_PROD_VERSION,
    CYTOTOXICITY_CODE: CYTOTOXICITY_DRAFT_VERSION,
}


def default_version_for_code(template_code: Optional[str]) -> str:
    canonical = resolve_template_code(template_code) if template_code else DEFAULT_TEMPLATE_CODE
    if not canonical:
        canonical = DEFAULT_TEMPLATE_CODE
    if canonical in DEFAULT_VERSIONS_BY_CODE:
        return DEFAULT_VERSIONS_BY_CODE[canonical]
    if canonical in TEMPLATES:
        return UNREADY_CATALOG_VERSION
    raise UnknownProtocolError(str(template_code))


def _unready_spec_for(canonical_code: str, version: str) -> ProtocolSpec:
    tpl = TEMPLATES[canonical_code]
    uses_animals = bool(getattr(tpl, "animal_count", 0) > 0 or getattr(tpl, "cage_count", 0) > 0)
    category = "ANALYTICAL" if canonical_code == "PHYS_CHEM_MONO" else ("IN_VIVO" if uses_animals else "IN_VITRO")
    caps = dict(_UNREADY_CAPABILITIES)
    caps["uses_animals"] = uses_animals
    pending_confirmations = (
        {
            "key": "protocol_implementation",
            "title": f"{tpl.standard} protokol altyapısı henüz kurulmadı",
            "description": f"{tpl.standard} — {tpl.title} için takvim, form profili, onay akışı ve belge şablonları henüz devreye alınmamıştır.",
            "owner": "Ürün / QA",
        },
    )
    if canonical_code == SENSITIZATION_CODE:
        pending_confirmations += SENSITIZATION_PENDING_CONFIRMATIONS
    elif canonical_code == "ISO_10993_11_ACUTE":
        caps["acute_sample_workspace"] = True
        pending_confirmations = (
            {"key": "acute_schedule", "title": "Çalışmaya özgü takvim",
             "description": "Referans plan ile katalogdaki uygulama yolu ve günleri farklı. Plan ve kaynak atamaları çalışma bazında doğrulanır.", "owner": "Planlama / ÇY"},
            {"key": "acute_report", "title": "Rapor tabloları ve yayın onayı",
             "description": "22.1–22.5 için kaynaklar tanımlandı. Hayvan numarası eşlemesi, gözlem zamanları ve rapor üretim kuralları doğrulanacak.", "owner": "ÇY / QA"},
        )

    return ProtocolSpec(
        template_code=canonical_code,
        template_version=version or UNREADY_CATALOG_VERSION,
        standard=tpl.standard,
        title=tpl.title,
        category=category,
        lifecycle_status="NOT_READY",
        readiness_status="PROTOCOL_NOT_READY",
        schedule_mode="UNAVAILABLE",
        capabilities=caps,
        pending_confirmations=pending_confirmations,
        capability_block_reasons={},
        study_plan_builder_key=None,
        draft_report_builder_key=None,
    )


def resolve_protocol(
    study_or_code: Any = None,
    template_version: Optional[str] = None,
) -> ProtocolSpec:
    """Resolve ProtocolSpec strictly from a Study/SampleRecord or explicit code+version.

    Legacy records with `template_code=None` or `template_version=None` resolve at
    read-time without mutating DB rows:
    - `None` / `""` -> `("ISO_10993_23_IC", "ic-v1")`
    - `"ISO_10993_23_IC"` + `None` -> `("ISO_10993_23_IC", "ic-v1")`
    - `"ISO_10993_5_CYTO"` + `None` -> `("ISO_10993_5_CYTO", "cyto-mtt-l929-draft-v0")`
    - Any other catalog code -> `(code, "catalog-unready-v0")` (`NOT_READY`)
    - Unknown non-catalog code -> raises `UnknownProtocolError`.
    """
    raw_code: Optional[str]
    raw_version: Optional[str] = template_version
    if study_or_code is None or isinstance(study_or_code, str):
        raw_code = study_or_code
    else:
        raw_code = getattr(study_or_code, "template_code", None)
        if raw_version is None:
            raw_version = getattr(study_or_code, "template_version", None)

    if raw_code is None or not str(raw_code).strip():
        canonical = DEFAULT_TEMPLATE_CODE
    else:
        canonical = resolve_template_code(str(raw_code))
        if canonical not in TEMPLATES:
            raise UnknownProtocolError(str(raw_code))

    version = (str(raw_version).strip() if raw_version else "") or default_version_for_code(canonical)
    exact = _REGISTERED_SPECS.get((canonical, version))
    if exact is not None:
        return exact

    default_ver = DEFAULT_VERSIONS_BY_CODE.get(canonical)
    if default_ver and (canonical, default_ver) in _REGISTERED_SPECS:
        # Unknown version of a known registered code falls back to explicit NOT_READY for that unknown version
        # unless version was empty (already handled above).
        base = _REGISTERED_SPECS[(canonical, default_ver)]
        if version == base.template_version:
            return base
        return ProtocolSpec(
            template_code=canonical,
            template_version=version,
            standard=base.standard,
            title=base.title,
            category=base.category,
            lifecycle_status="NOT_READY",
            readiness_status="UNSUPPORTED_TEMPLATE_VERSION",
            schedule_mode="UNAVAILABLE",
            capabilities=dict(_UNREADY_CAPABILITIES),
            pending_confirmations=(
                {
                    "key": "unsupported_template_version",
                    "title": f"Desteklenmeyen şablon sürümü: {version}",
                    "description": f"{canonical} için '{version}' sürümü kayıtlı değildir.",
                    "owner": "Sistem Yönetimi",
                },
            ),
        )

    return _unready_spec_for(canonical, version)


def _build_action_availability(spec: ProtocolSpec) -> Dict[str, Dict[str, Any]]:
    def _item(cap_key: str, label: str, fallback_reason: str) -> Dict[str, Any]:
        avail = bool(spec.capabilities.get(cap_key, False))
        reason = None
        if not avail:
            _, reason = spec.capability_block_reasons.get(cap_key, ("PROTOCOL_NOT_READY", fallback_reason))
        return {"available": avail, "label": label, "reason": reason}

    return {
        "planning": _item(
            "draft_schedule",
            "Planlama ve takvim",
            f"{spec.standard} için planlama takvim şablonu henüz tanımlanmadı.",
        ),
        "raw_data": _item(
            "raw_data_verification",
            "Ham veri girişi ve tarama karşılaştırması",
            f"{spec.standard} için dijital ham veri kartları henüz açılmadı.",
        ),
        "study_plan_docx": _item(
            "study_plan_docx",
            "Taslak çalışma planı (.docx)",
            f"{spec.standard} için Word Çalışma Planı üreticisi henüz doğrulanmadı.",
        ),
        "draft_report_docx": _item(
            "draft_report_docx",
            "Taslak rapor (.docx)",
            f"{spec.standard} için Word Taslak Rapor üreticisi henüz doğrulanmadı.",
        ),
        "approval": _item(
            "operational_plan_approval",
            "Operasyonel plan onayı",
            f"{spec.standard} için operasyonel plan onayı teyit bekleyen maddeler nedeniyle kapalı.",
        ),
        "final_report": _item(
            "final_report_release",
            "Nihai rapor yayını",
            f"{spec.standard} için nihai rapor serbest bırakma akışı henüz kapalı.",
        ),
    }


def build_readiness_payload(
    study_or_code: Any = None,
    *,
    template_version: Optional[str] = None,
    capability: Optional[str] = None,
) -> Dict[str, Any]:
    spec = resolve_protocol(study_or_code, template_version=template_version)
    blocking: List[str] = []
    if capability:
        is_ready = bool(spec.capabilities.get(capability, False))
        if not is_ready:
            _, reason_msg = spec.capability_block_reasons.get(
                capability,
                (
                    "PROTOCOL_NOT_READY",
                    f"{spec.standard} — {spec.title} ({spec.template_code}@{spec.template_version}) bu işlem için henüz hazır değildir.",
                ),
            )
            blocking.append(reason_msg)
    else:
        is_ready = spec.lifecycle_status == "PRODUCTION"
        if not is_ready:
            if spec.lifecycle_status == "DRAFT_TEST_MODE":
                blocking.append(
                    "In Vitro Sitotoksisite (ISO 10993-5): Ham veri girişi, MTT hesabı ve taslak planlama açık; Word plan/rapor üretimi ve operasyonel plan onayı teyit bekleyen maddeler doğrulanana kadar kapalı."
                )
            else:
                blocking.append(
                    f"{spec.standard} — {spec.title} ({spec.template_code}): planlama takvimi ve rapor üreticisi henüz tanımlanmadı."
                )

    return {
        "template_code": spec.template_code,
        "template_version": spec.template_version,
        "standard": spec.standard,
        "title": spec.title,
        "category": spec.category,
        "lifecycle_status": spec.lifecycle_status,
        "readiness_status": spec.readiness_status if not is_ready else "READY",
        "schedule_mode": spec.schedule_mode,
        "ready": is_ready,
        "capability": capability,
        "capabilities": dict(spec.capabilities),
        "action_availability": _build_action_availability(spec),
        "blocking_reasons": blocking,
        "pending_confirmations": [dict(item) for item in spec.pending_confirmations],
    }


def require_protocol_capability(
    study_or_code: Any,
    capability: str,
    *,
    template_version: Optional[str] = None,
    action_label: str = "",
    status_code: int = 409,
) -> ProtocolSpec:
    spec = resolve_protocol(study_or_code, template_version=template_version)
    if spec.capabilities.get(capability, False):
        return spec

    readiness = build_readiness_payload(spec.template_code, template_version=spec.template_version, capability=capability)
    default_code = "PROTOCOL_NOT_READY" if spec.lifecycle_status == "NOT_READY" else "DRAFT_PENDING_CONFIRMATION"
    err_code, msg = spec.capability_block_reasons.get(
        capability,
        (
            default_code,
            (
                f"{action_label}: " if action_label else ""
            ) + (readiness["blocking_reasons"][0] if readiness["blocking_reasons"] else f"{spec.template_code} hazır değil."),
        ),
    )
    raise ProtocolReadinessError(
        code=err_code,
        message=msg,
        capability=capability,
        readiness=readiness,
        status_code=status_code,
    )


def list_catalog_protocols(*, db: Any = None, include_unready: bool = False) -> List[Dict[str, Any]]:
    from app.services.templates import get_template

    ordered_codes = list(TEMPLATES.keys())
    items: List[Dict[str, Any]] = []
    for code in ordered_codes:
        spec = resolve_protocol(code)
        if not include_unready and spec.lifecycle_status == "NOT_READY":
            continue
        tpl = get_template(code, db=db)
        row = tpl.to_dict()
        row["template_version"] = spec.template_version
        row["category"] = spec.category
        row["lifecycle_status"] = spec.lifecycle_status
        row["readiness_status"] = spec.readiness_status
        row["schedule_mode"] = spec.schedule_mode
        row["capabilities"] = dict(spec.capabilities)
        row["pending_confirmations"] = [dict(c) for c in spec.pending_confirmations]
        row["protocol_readiness"] = build_readiness_payload(code, template_version=spec.template_version)
        items.append(row)
    return items


def build_study_plan_for_study(db: Any, study: Any) -> bytes:
    spec = require_protocol_capability(
        study,
        "study_plan_docx",
        action_label="Study Plan (.docx) üretimi",
        status_code=409,
    )
    if spec.study_plan_builder_key == "IC_STUDY_PLAN_DOCX":
        from app.services.study_plan_docx import generate_study_plan_docx

        return generate_study_plan_docx(db, study)
    if spec.study_plan_builder_key == "ACUTE_STUDY_PLAN_DOCX":
        from app.services.acute_docx import build_acute_study_plan_docx

        return build_acute_study_plan_docx(db, study)
    if spec.study_plan_builder_key == "SENS_STUDY_PLAN_DOCX":
        from app.services.sensitization_docx import build_sensitization_study_plan_docx

        return build_sensitization_study_plan_docx(db, study)
    raise ProtocolReadinessError(
        code="STUDY_PLAN_TEMPLATE_NOT_READY",
        message=f"{spec.template_code}@{spec.template_version} için Study Plan Word üreticisi tanımlı değil.",
        capability="study_plan_docx",
        readiness=build_readiness_payload(study, capability="study_plan_docx"),
        status_code=409,
    )


def build_draft_report_for_study(db: Any, study: Any) -> bytes:
    spec = require_protocol_capability(
        study,
        "draft_report_docx",
        action_label="Taslak Rapor (.docx) üretimi",
        status_code=409,
    )
    if spec.draft_report_builder_key == "IC_DRAFT_REPORT_DOCX":
        from app.services import fm084 as fm084_service

        return fm084_service.build_draft_report(db, study)
    if spec.draft_report_builder_key == "ACUTE_DRAFT_REPORT_DOCX":
        from app.services.acute_docx import build_acute_draft_report_docx

        return build_acute_draft_report_docx(db, study)
    if spec.draft_report_builder_key == "SENS_DRAFT_REPORT_DOCX":
        from app.services.sensitization_docx import build_sensitization_draft_report_docx

        return build_sensitization_draft_report_docx(db, study)
    raise ProtocolReadinessError(
        code="REPORT_GENERATOR_NOT_READY",
        message=f"{spec.template_code}@{spec.template_version} için Taslak Rapor Word üreticisi tanımlı değil.",
        capability="draft_report_docx",
        readiness=build_readiness_payload(study, capability="draft_report_docx"),
        status_code=409,
    )
