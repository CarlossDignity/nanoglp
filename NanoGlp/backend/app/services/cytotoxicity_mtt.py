"""In Vitro Cytotoxicity - MTT (L929) (ISO 10993-5) calculation, storage, and report-feed service.

Domain guarantees grounded in GLP2026-035_In_Vitro_Belge_Incelemesi.md:
- Polar and Apolar records are strictly separate.
- FM.244 represents raw 8x12 plate absorbance values and group means.
- FM.245 represents % cell viability relative to the corresponding EXTRACTION_MEDIUM
  (%100 reference, kept strictly separate from blank wells), computed directly from
  unrounded raw well means using Decimal arithmetic (never pre-rounded group means).
- Verified 1:2 serial dilution groups: TEST_100 (%100), TEST_50 (%50), TEST_25 (%25), TEST_12_5 (%12.5).
- FM.246 represents test validity / blank diagnostics, strictly separated from FM.245 %70
  cytotoxicity evaluation. Both candidate blank averages (all blank wells equal-weight vs
  4 edge groups equal-weight) and both right-vs-left edge difference denominators are
  reported transparently without locking an unconfirmed SOP.041 rule.
- Morphology report text is NEVER fabricated from FM.243 "Uygun".
- Report data feeds strictly from verified electronic records (`is_verified=True`).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import pymupdf
from sqlalchemy.orm import Session

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.cytotoxicity import (
    CytotoxicityPlateRecord,
    CytotoxicityPlateVersion,
    CytotoxicityReferenceFormRecord,
)
from app.utils.file_security import validate_and_sanitize_upload
from app.models.raw_data_verification import RawManualEntry, RawManualEntryVersion
from app.models.study import Study
from app.models.user import User
from app.services.protocol_registry import (
    CYTOTOXICITY_CODE,
    build_readiness_payload,
    require_protocol_capability,
)

WELL_ID_RE = re.compile(r"^[A-H](?:[1-9]|1[0-2])$")
DECIMAL_OD_RE = re.compile(r"^\d+(?:[.,]\d+)?$")

VALID_PHASES = ("POLAR", "APOLAR")

BLANK_EDGE_GROUPS = ("BLANK_LEFT", "BLANK_RIGHT", "BLANK_TOP", "BLANK_BOTTOM")
TREATMENT_AND_CONTROL_GROUPS = (
    "POSITIVE_CONTROL",
    "NEGATIVE_CONTROL",
    "TEST_100",
    "TEST_50",
    "TEST_25",
    "TEST_12_5",
)
ALL_CANONICAL_GROUPS = (
    "EXTRACTION_MEDIUM",
    *TREATMENT_AND_CONTROL_GROUPS,
    *BLANK_EDGE_GROUPS,
)

GROUP_LABELS: Dict[str, str] = {
    "EXTRACTION_MEDIUM": "Ekstraksiyon Besiyeri (%100 Referans)",
    "POSITIVE_CONTROL": "Pozitif Kontrol",
    "NEGATIVE_CONTROL": "Negatif Kontrol",
    "TEST_100": "Test Özütü %100",
    "TEST_50": "Test Özütü %50",
    "TEST_25": "Test Özütü %25",
    "TEST_12_5": "Test Özütü %12,5",
    "BLANK_LEFT": "Blank Sol Kenar",
    "BLANK_RIGHT": "Blank Sağ Kenar",
    "BLANK_TOP": "Blank Üst Kenar",
    "BLANK_BOTTOM": "Blank Alt Kenar",
}

CYTO_REFERENCE_FORM_SPECS: Tuple[Dict[str, Any], ...] = (
    {
        "form_code": "FM235",
        "short_name": "FM.235",
        "label": "FM.235 — Besiyeri Hazırlama Kayıt Formu",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_ACTIVE",
        "report_sections": ["7.2 Growth Conditions (Besiyeri ve Büyüme Koşulları)"],
        "stage_impact": "Hücre kültürü besiyeri izlenebilirliği; eksikken Taslak Rapor Bölüm 7.2 eksik alan uyarısı gösterir.",
        "open_question": "FM.235 eksikken taslak rapor üretimi yalnızca uyarı mı vermeli yoksa taslak rapor üretimini engellemeli mi? (ÇY/QA)",
        "note": "Bölüm 7.2 büyüme koşullarını besler. Dijital alanlar girilebilir ve taranmış PDF eklenebilir.",
        "digital_fields_schema": [
            {"key": "media_name", "label": "Besiyeri adı (örn. MEM / DMEM + %10 FBS)"},
            {"key": "prep_date", "label": "Hazırlama tarihi"},
            {"key": "lot_or_batch", "label": "Lot / Seri no"},
            {"key": "sterility_check", "label": "Sterilite / görsel kontrol"},
            {"key": "prepared_by", "label": "Hazırlayan personel"},
        ],
    },
    {
        "form_code": "FM237",
        "short_name": "FM.237",
        "label": "FM.237 — Hücre Pasaj İşlemleri Formu",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_ACTIVE",
        "report_sections": ["7.2 Test System (Hücre Hattı / Katalog / Lot)", "8.2 Hücre Kültürü ve Pasaj Hazırlığı"],
        "stage_impact": "Hücre ekimi ve pasaj izlenebilirliği; eksikken Bölüm 7.2 ve 8.2 eksik kalır.",
        "open_question": None,
        "note": "Bölüm 7.2 (hücre hattı, katalog/lot no) ve Bölüm 8.2 (pasaj sayısı, ekim yoğunluğu) alanlarını besler.",
        "digital_fields_schema": [
            {"key": "cell_line", "label": "Hücre hattı (örn. L929)"},
            {"key": "catalog_no", "label": "Katalog no"},
            {"key": "lot_no", "label": "Lot no"},
            {"key": "passage_no", "label": "Pasaj sayısı"},
            {"key": "seeding_density", "label": "Ekim yoğunluğu (hücre/mL)"},
            {"key": "passage_date", "label": "Pasaj / ekim tarihi"},
        ],
    },
    {
        "form_code": "FM240",
        "short_name": "FM.240",
        "label": "FM.240 — Ekstraksiyon Formu (Numune ve Koşul Hazırlığı)",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_ACTIVE",
        "report_sections": ["6.1 Test Item", "8.1 Ekstraksiyon Koşulları ve Görünüm", "8.5 Çevresel Kontrol (PCA/DRBC)"],
        "stage_impact": "Numune ekstraksiyon oranı ve ekstrakt görünüm kaydı; eksikken Bölüm 8.1 ve 8.5 eksik kalır.",
        "open_question": None,
        "note": "Ekstraksiyon oranı, polar/apolar görünüm (renk/berraklık/partikül) ve PCA/DRBC ortam kontrolünü besler.",
        "digital_fields_schema": [
            {"key": "extraction_ratio", "label": "Ekstraksiyon oranı (örn. 3 cm²/mL veya 0.2 g/mL)"},
            {"key": "tested_part", "label": "Test edilen kısım"},
            {"key": "polar_appearance", "label": "Polar ekstrakt görünümü (renk/berraklık/partikül)"},
            {"key": "apolar_appearance", "label": "Apolar ekstrakt görünümü (renk/berraklık/partikül)"},
            {"key": "env_pca_drbc", "label": "Çevresel izleme (PCA / DRBC sonucu)"},
        ],
    },
    {
        "form_code": "FM241",
        "short_name": "FM.241",
        "label": "FM.241 — Ekstraksiyon Formu (Süre, Dilüsyon ve Kontroller)",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_ACTIVE",
        "report_sections": ["1 & 8.1 Gerçekleşen Ekstraksiyon Süresi", "6.3 Pozitif / Negatif Kontroller", "8.3 Dilüsyon Serisi"],
        "stage_impact": "Gerçekleşen süre, kontrol maddeleri ve dilüsyon izlenebilirliği; eksikken Bölüm 6.3, 8.1 ve 8.3 eksik kalır.",
        "open_question": None,
        "note": "Gerçekleşen ekstraksiyon süresi, pozitif/negatif kontrol lot ve oranları ile dilüsyon serisini besler.",
        "digital_fields_schema": [
            {"key": "actual_extraction_duration", "label": "Gerçekleşen ekstraksiyon süresi (örn. 72s / 24s)"},
            {"key": "extraction_temp_c", "label": "Ekstraksiyon sıcaklığı (°C)"},
            {"key": "positive_control_desc", "label": "Pozitif kontrol (madde / lot / oran)"},
            {"key": "negative_control_desc", "label": "Negatif kontrol (madde / lot / oran)"},
            {"key": "dilutions_prepared", "label": "Hazırlanan dilüsyonlar (örn. %100, %50, %25, %12.5)"},
        ],
    },
    {
        "form_code": "FM242",
        "short_name": "FM.242",
        "label": "FM.242 — Plakaya Aktarım Formu",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_ACTIVE",
        "report_sections": ["8.3 Plakaya Aktarım ve İnkübasyon", "8.5 Çevresel Kontrol (PCA/DRBC)"],
        "stage_impact": "96 kuyucuklu plakaya aktarım ve 24s inkübasyon kaydı; eksikken Bölüm 8.3 ve 8.5 eksik kalır.",
        "open_question": None,
        "note": "Plakaya aktarım tarihi, inkübasyon koşulları ve çevresel PCA/DRBC kontrolünü besler.",
        "digital_fields_schema": [
            {"key": "transfer_date", "label": "Plakaya aktarım tarihi"},
            {"key": "incubation_duration", "label": "İnkübasyon süresi (örn. 24 saat)"},
            {"key": "incubation_conditions", "label": "İnkübasyon koşulu (örn. 37±1°C, %5 CO₂)"},
            {"key": "env_pca_drbc", "label": "Çevresel izleme (PCA / DRBC sonucu)"},
        ],
    },
    {
        "form_code": "FM243",
        "short_name": "FM.243",
        "label": "FM.243 — MTT Aşaması Formu",
        "storage_mode": "MAPPED_FORM",
        "status": "MAPPED_WITH_OPEN_MORPHOLOGY",
        "report_sections": ["8.4 MTT Boyama ve Okuma", "8.5 Çevresel Kontrol (PCA/DRBC)"],
        "stage_impact": "MTT işlem ve okuma dalga boyu kaydı. UYARI: FM.243 üzerindeki 'Uygun' işareti ayrıntılı Bölüm 11.1 morfoloji rapor metni üretmez.",
        "open_question": "FM.243'te yalnızca 'Uygun' işareti vardır; Bölüm 11.1 ayrıntılı morfoloji rapor metninin hangi form/alandan geleceği ÇY/QA teyidi bekliyor.",
        "note": "Bölüm 8.4 (MTT 2s, izopropanol, 570/630 nm) ve 8.5'i besler; 'Uygun' işaretinden morfoloji metni üretilmez.",
        "digital_fields_schema": [
            {"key": "mtt_date", "label": "MTT aşaması tarihi"},
            {"key": "mtt_incubation_hours", "label": "MTT inkübasyon süresi (örn. 2 saat)"},
            {"key": "solvent_used", "label": "Çözücü (örn. İzopropanol)"},
            {"key": "wavelengths_nm", "label": "Ölçüm dalga boyları (örn. 570 nm / 630 nm)"},
            {"key": "microscopic_check", "label": "Mikroskobik ön kontrol (Uygun / Not — rapor metni üretmez)"},
            {"key": "env_pca_drbc", "label": "Çevresel izleme (PCA / DRBC sonucu)"},
        ],
    },
    {
        "form_code": "FM088",
        "short_name": "FM.088",
        "label": "FM.088 — Çalışmada Kullanılan SOP ve Cihaz Listeleri",
        "storage_mode": "ARCHIVE_SUPPORTING",
        "status": "ARCHIVE_SUPPORTING",
        "report_sections": ["Doğrudan rapor tablosuna gitmez (Arşiv / Destekleyici GLP Belgesi — SOP Listesi + Cihaz Listesi)"],
        "stage_impact": "Yalnızca belge/arşiv kaydı olarak saklanır; doğrudan rapor bölümü beslemez.",
        "open_question": "FM.088 (SOP Listesi ve Cihaz Listesi) eksikken taslak rapor çıkarılabilir mi, yoksa yalnızca çalışma kapanışı mı engellenmeli? (QA / TFM)",
        "note": "SOP Listesi ve Cihaz Listesi belgeleri destekleyici GLP arşiv kaydı olarak saklanır.",
        "digital_fields_schema": [
            {"key": "sop_list_ref", "label": "SOP Listesi belge / revizyon notu"},
            {"key": "device_list_ref", "label": "Cihaz Listesi belge / kalibrasyon notu"},
        ],
    },
    {
        "form_code": "FM027",
        "short_name": "FM.027",
        "label": "FM.027 — Cihaz / Ortam Sıcaklık ve Nem İzleme Formu",
        "storage_mode": "ARCHIVE_SUPPORTING",
        "status": "ARCHIVE_SUPPORTING",
        "report_sections": ["Arşiv / Destekleyici Kayıt (Opsiyonel özet: Bölüm 6.1 saklama koşulu & Bölüm 7.2 cihaz uygunluğu)"],
        "stage_impact": "Çok sayfalı cihaz/ortam sıcaklık-nem kayıtları arşiv belgesi olarak saklanır; doğrudan ham veri tablosuna aktarılmaz.",
        "open_question": "FM.027 kapsamında hangi cihaz günlüklerinin (CO₂ inkübatör, buzdolabı, -20°C, ortam) çalışma kapanışında zorunlu olacağı QA/Laboratuvar teyidi bekliyor.",
        "note": "Cihaz/ortam sıcaklık ve nem izleme kayıtları arşiv belgesi olarak saklanır; özet not girilebilir.",
        "digital_fields_schema": [
            {"key": "monitored_devices", "label": "İzlenen cihazlar (inkübatör, buzdolabı, derin dondurucu, ortam)"},
            {"key": "storage_temp_range", "label": "Saklama sıcaklık aralığı özeti"},
            {"key": "compliance_status", "label": "Limit uygunluğu (Uygun / Sapma var)"},
        ],
    },
)

CYTO_REFERENCE_FORM_BY_CODE: Dict[str, Dict[str, Any]] = {
    spec["form_code"]: spec for spec in CYTO_REFERENCE_FORM_SPECS
}

CYTO_REFERENCE_FORMS_PENDING: Tuple[Dict[str, str], ...] = tuple(
    {
        "form_code": spec["form_code"],
        "label": spec["label"],
        "status": spec["status"],
        "storage_mode": spec["storage_mode"],
        "note": spec["note"],
    }
    for spec in CYTO_REFERENCE_FORM_SPECS
)


def _q3(val: Decimal) -> str:
    return format(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP), "f")


def _q2(val: Decimal) -> str:
    return format(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _q6(val: Decimal) -> str:
    return format(val.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f")


def _sample_sd(values: List[Decimal]) -> Decimal:
    if len(values) < 2:
        return Decimal("0")
    mean = sum(values, Decimal("0")) / Decimal(len(values))
    var = sum((v - mean) ** 2 for v in values) / Decimal(len(values) - 1)
    return Decimal(str(math.sqrt(float(var))))


def normalize_solvent_phase(phase: str) -> str:
    p = (phase or "").strip().upper()
    if p in ("NON_POLAR", "NONPOLAR", "NON-POLAR"):
        p = "APOLAR"
    if p not in VALID_PHASES:
        raise ValueError(f"Geçersiz faz: '{phase}'. Yalnızca POLAR veya APOLAR kullanılabilir.")
    return p


def validate_wells_and_group_map(
    wells: Dict[str, Any],
    group_map: Dict[str, List[str]],
) -> Tuple[Dict[str, str], Dict[str, List[str]], Dict[str, Decimal]]:
    if not isinstance(wells, dict) or not wells:
        raise ValueError("Plaka kuyucuk absorbans verileri (wells) boş olamaz.")
    if not isinstance(group_map, dict) or not group_map:
        raise ValueError("Grup-kuyucuk eşlemesi (group_map) boş olamaz.")

    norm_wells_str: Dict[str, str] = {}
    norm_wells_dec: Dict[str, Decimal] = {}
    for raw_k, raw_v in wells.items():
        wid = str(raw_k or "").strip().upper()
        if not WELL_ID_RE.match(wid):
            raise ValueError(f"Geçersiz 8×12 plaka kuyu kimliği: '{raw_k}' (beklenen: A1–H12).")
        txt = str(raw_v if raw_v is not None else "").strip()
        if not txt:
            continue
        if not DECIMAL_OD_RE.match(txt):
            raise ValueError(f"'{wid}' kuyusunda geçersiz absorbans değeri: '{raw_v}'.")
        canonical_txt = txt.replace(",", ".")
        try:
            dec = Decimal(canonical_txt)
        except InvalidOperation:
            raise ValueError(f"'{wid}' kuyusunda geçersiz ondalık absorbans: '{raw_v}'.")
        if not dec.is_finite() or dec < 0:
            raise ValueError(f"'{wid}' kuyusunda negatif veya geçersiz absorbans olamaz: '{raw_v}'.")
        norm_wells_str[wid] = canonical_txt
        norm_wells_dec[wid] = dec

    norm_group_map: Dict[str, List[str]] = {}
    seen_wells: Dict[str, str] = {}
    for raw_g, raw_coords in group_map.items():
        gkey = str(raw_g or "").strip().upper()
        if not gkey:
            continue
        if not isinstance(raw_coords, list):
            raise ValueError(f"'{gkey}' grubu için kuyu listesi geçersiz.")
        coords_out: List[str] = []
        for c in raw_coords:
            wid = str(c or "").strip().upper()
            if not WELL_ID_RE.match(wid):
                raise ValueError(f"'{gkey}' grubunda geçersiz kuyu kimliği: '{c}'.")
            if wid in seen_wells:
                raise ValueError(
                    f"'{wid}' kuyusu birden fazla gruba atanamaz ('{seen_wells[wid]}' ve '{gkey}')."
                )
            if wid not in norm_wells_dec:
                raise ValueError(f"'{gkey}' grubundaki '{wid}' kuyusunun absorbans değeri eksik.")
            seen_wells[wid] = gkey
            coords_out.append(wid)
        if coords_out:
            norm_group_map[gkey] = coords_out

    med_coords = norm_group_map.get("EXTRACTION_MEDIUM") or []
    if not med_coords:
        raise ValueError("EXTRACTION_MEDIUM (%100 besiyeri referans grubu) boş olamaz.")
    med_mean = sum((norm_wells_dec[c] for c in med_coords), Decimal("0")) / Decimal(len(med_coords))
    if med_mean <= 0:
        raise ValueError("EXTRACTION_MEDIUM ortalama absorbansı sıfırdan büyük olmalıdır.")

    return norm_wells_str, norm_group_map, norm_wells_dec


def compute_plate_metrics(
    wells: Dict[str, Any],
    group_map: Dict[str, List[str]],
) -> Dict[str, Any]:
    """Compute FM.244 absorbance, FM.245 exact unrounded viability %, and FM.246 provisional blank diagnostics."""
    norm_wells_str, norm_group_map, wells_dec = validate_wells_and_group_map(wells, group_map)

    # FM.244: Group raw absorbance summaries
    fm244_groups: Dict[str, Dict[str, Any]] = {}
    raw_means: Dict[str, Decimal] = {}
    for gkey, coords in norm_group_map.items():
        vals = [wells_dec[c] for c in coords]
        mean_raw = sum(vals, Decimal("0")) / Decimal(len(vals))
        sd_raw = _sample_sd(vals)
        raw_means[gkey] = mean_raw
        fm244_groups[gkey] = {
            "group_key": gkey,
            "label": GROUP_LABELS.get(gkey, gkey),
            "well_count": len(vals),
            "wells": coords,
            "raw_values": {c: norm_wells_str[c] for c in coords},
            "mean_raw": _q6(mean_raw),
            "mean_3dp": _q3(mean_raw),
            "sd_3dp": _q3(sd_raw),
        }

    # FM.245: Viability % strictly from unrounded group raw mean / unrounded EXTRACTION_MEDIUM raw mean
    medium_mean_raw = raw_means["EXTRACTION_MEDIUM"]
    fm245_groups: Dict[str, Dict[str, Any]] = {}
    for gkey in TREATMENT_AND_CONTROL_GROUPS:
        if gkey not in raw_means:
            continue
        viab_raw = (raw_means[gkey] / medium_mean_raw) * Decimal("100")
        viab_2dp = _q2(viab_raw)
        viab_num = Decimal(viab_2dp)
        fm245_groups[gkey] = {
            "group_key": gkey,
            "label": GROUP_LABELS.get(gkey, gkey),
            "mean_absorbance_raw": _q6(raw_means[gkey]),
            "mean_absorbance_3dp": _q3(raw_means[gkey]),
            "viability_pct": viab_2dp,
            "below_70": bool(viab_num < Decimal("70.00")),
            "is_reference": False,
        }
    # Preserve any custom dilution groups beyond canonical 1:2 set
    for gkey, m_raw in raw_means.items():
        if gkey in ALL_CANONICAL_GROUPS or gkey in fm245_groups:
            continue
        viab_2dp = _q2((m_raw / medium_mean_raw) * Decimal("100"))
        fm245_groups[gkey] = {
            "group_key": gkey,
            "label": GROUP_LABELS.get(gkey, gkey),
            "mean_absorbance_raw": _q6(m_raw),
            "mean_absorbance_3dp": _q3(m_raw),
            "viability_pct": viab_2dp,
            "below_70": bool(Decimal(viab_2dp) < Decimal("70.00")),
            "is_reference": False,
        }

    t100 = fm245_groups.get("TEST_100")
    cytotoxicity_eval = {
        "primary_concentration_key": "TEST_100",
        "primary_viability_pct": t100["viability_pct"] if t100 else None,
        "threshold_pct": "70.00",
        "undiluted_100_below_70": t100["below_70"] if t100 else None,
        "boundary_wording_status": "PENDING_SOP_041_CONFIRMATION",
        "note": (
            "ISO 10993-5 %70 canlılık değerlendirmesi FM.246 test geçerliliğinden ayrı izlenir. "
            "Sınır ifadesi ('>' vs '>=') ve kontrol eşikleri SOP.041 teyidi bekler."
        ),
    }

    # FM.246: Blank diagnostics (both candidate methods transparently reported; never locked as official SOP.041 verdict)
    all_blank_vals: List[Decimal] = []
    edge_means: Dict[str, Decimal] = {}
    for bkey in BLANK_EDGE_GROUPS:
        coords = norm_group_map.get(bkey) or []
        if coords:
            vals = [wells_dec[c] for c in coords]
            all_blank_vals.extend(vals)
            edge_means[bkey] = sum(vals, Decimal("0")) / Decimal(len(vals))

    blank_all_mean = (sum(all_blank_vals, Decimal("0")) / Decimal(len(all_blank_vals))) if all_blank_vals else None
    blank_all_sd = _sample_sd(all_blank_vals) if len(all_blank_vals) >= 2 else (Decimal("0") if all_blank_vals else None)
    blank_4edge_mean = (
        sum(edge_means.values(), Decimal("0")) / Decimal(len(edge_means))
        if len(edge_means) == len(BLANK_EDGE_GROUPS)
        else None
    )

    left_mean = edge_means.get("BLANK_LEFT")
    right_mean = edge_means.get("BLANK_RIGHT")
    right_vs_left: Dict[str, Any] = {
        "left_mean_3dp": _q3(left_mean) if left_mean is not None else None,
        "right_mean_3dp": _q3(right_mean) if right_mean is not None else None,
        "diff_pct_vs_mean_of_edges": None,
        "diff_pct_vs_left": None,
        "diff_pct_vs_right": None,
        "tolerance_rule_status": "PENDING_SOP_041_CONFIRMATION",
    }
    if left_mean is not None and right_mean is not None:
        abs_diff = abs(right_mean - left_mean)
        avg_lr = (left_mean + right_mean) / Decimal("2")
        if avg_lr > 0:
            right_vs_left["diff_pct_vs_mean_of_edges"] = _q2((abs_diff / avg_lr) * Decimal("100"))
        if left_mean > 0:
            right_vs_left["diff_pct_vs_left"] = _q2((abs_diff / left_mean) * Decimal("100"))
        if right_mean > 0:
            right_vs_left["diff_pct_vs_right"] = _q2((abs_diff / right_mean) * Decimal("100"))

    edge_deviations = {
        side: {
            basis: _q2((value - mean) / mean * Decimal("100"))
            if value is not None and mean is not None and mean > 0 else None
            for basis, mean in (("all_wells", blank_all_mean), ("four_edge_groups", blank_4edge_mean))
        }
        for side, value in (("left", left_mean), ("right", right_mean))
    }

    fm246 = {
        "validity_status": "PROVISIONAL_PENDING_SOP_CONFIRMATION",
        "blank_formula_confirmation_status": "PENDING_CONFIRMATION",
        "control_threshold_confirmation_status": "PENDING_CONFIRMATION",
        "blank_well_count": len(all_blank_vals),
        "blank_all_wells_mean_raw": _q6(blank_all_mean) if blank_all_mean is not None else None,
        "blank_all_wells_mean_3dp": _q3(blank_all_mean) if blank_all_mean is not None else None,
        "blank_all_wells_sd_3dp": _q3(blank_all_sd) if blank_all_sd is not None else None,
        "blank_four_edge_groups_mean_raw": _q6(blank_4edge_mean) if blank_4edge_mean is not None else None,
        "blank_four_edge_groups_mean_3dp": _q3(blank_4edge_mean) if blank_4edge_mean is not None else None,
        "edge_group_means": {
            k: {"mean_raw": _q6(v), "mean_3dp": _q3(v), "well_count": len(norm_group_map.get(k) or [])}
            for k, v in edge_means.items()
        },
        "right_vs_left_edge": right_vs_left,
        "edge_deviation_pct": edge_deviations,
        "pending_confirmations": ["blank_formula", "control_thresholds"],
        "note": (
            "FM.246 geçerlilik değerlendirmesi, FM.245 %70 sitotoksisite kararından ayrı tutulur. "
            "48 kuyu eşit ağırlıklı ortalama ile 4 kenar grubu ortalaması ve ±%15 yönü SOP.041 teyidi bekler."
        ),
    }

    return {
        "fm244": {
            "groups": fm244_groups,
            "total_assigned_wells": sum(len(c) for c in norm_group_map.values()),
        },
        "fm245": {
            "extraction_medium_reference": {
                "group_key": "EXTRACTION_MEDIUM",
                "label": GROUP_LABELS["EXTRACTION_MEDIUM"],
                "mean_absorbance_raw": _q6(medium_mean_raw),
                "mean_absorbance_3dp": _q3(medium_mean_raw),
                "viability_pct": "100.00",
                "fm245_display": "—",
                "is_reference": True,
            },
            "groups": fm245_groups,
            "cytotoxicity_evaluation": cytotoxicity_eval,
        },
        "fm246": fm246,
    }


def _sync_plate_to_raw_manual_entries(
    db: Session,
    study: Study,
    user: User,
    *,
    phase: str,
    computed: Dict[str, Any],
    plate_date: Optional[date],
    change_reason: Optional[str],
) -> None:
    """Project plate summary values into FM244/FM245/FM246 RawManualEntry slots for OCR comparison & 2nd-person verification.

    Uses printed form precision (3dp OD for FM244/FM246, 2dp % for FM245) so scanned paper
    FM values compare cleanly without false rounding mismatches. On value changes, appends a
    new RawManualEntryVersion and invalidates prior active RawFieldVerification decisions.
    """
    from app.services import raw_data_verification as raw_svc

    utc_now = datetime.utcnow()
    local_now = raw_svc._server_facility_now()
    role = raw_svc._role_str(user)
    obs_date = plate_date or local_now.date()

    desired_slots: List[Tuple[str, str, str, str, str, str]] = []
    # (form_code, page_key, row_key, field_key, value_str, unit)
    for gkey in ("EXTRACTION_MEDIUM", *TREATMENT_AND_CONTROL_GROUPS):
        grp = computed["fm244"]["groups"].get(gkey)
        if grp:
            desired_slots.append(("FM244", f"FM244-{phase}", gkey, "mean_absorbance", grp["mean_3dp"], "OD"))
    for gkey in TREATMENT_AND_CONTROL_GROUPS:
        grp = computed["fm245"]["groups"].get(gkey)
        if grp:
            desired_slots.append(("FM245", f"FM245-{phase}", gkey, "viability_pct", grp["viability_pct"], "%"))

    fm246 = computed["fm246"]
    if fm246.get("blank_all_wells_mean_3dp") is not None:
        desired_slots.append(("FM246", f"FM246-{phase}", "BLANK_ALL_WELLS", "blank_absorbance", fm246["blank_all_wells_mean_3dp"], "OD"))
    if fm246.get("blank_four_edge_groups_mean_3dp") is not None:
        desired_slots.append(("FM246", f"FM246-{phase}", "BLANK_EDGE_4GROUPS", "blank_absorbance", fm246["blank_four_edge_groups_mean_3dp"], "OD"))
    for edge_key in ("BLANK_LEFT", "BLANK_RIGHT"):
        edge_info = (fm246.get("edge_group_means") or {}).get(edge_key)
        if edge_info and edge_info.get("mean_3dp") is not None:
            desired_slots.append(("FM246", f"FM246-{phase}", edge_key, "blank_absorbance", edge_info["mean_3dp"], "OD"))

    local_today = local_now.date()
    desired_keys = {(fc, pk, rk, fk) for fc, pk, rk, fk, _, _ in desired_slots}

    for form_code, page_key, row_key, field_key, val_str, unit in desired_slots:
        existing = (
            db.query(RawManualEntry)
            .filter(
                RawManualEntry.study_id == study.id,
                RawManualEntry.form_code == form_code,
                RawManualEntry.page_key == page_key,
                RawManualEntry.row_key == row_key,
                RawManualEntry.field_key == field_key,
            )
            .first()
        )
        if existing is None:
            entry = RawManualEntry(
                study_id=study.id,
                step_id=None,
                form_code=form_code,
                page_key=page_key,
                row_key=row_key,
                field_key=field_key,
                expected_date=None,
                current_version=1,
                current_value=val_str,
                current_unit=unit,
                observed_date=obs_date,
                observed_date_source="ELECTRONIC_PLATE" if plate_date else "NONE",
                first_recorded_at=utc_now,
                recorded_at=utc_now,
                facility_recorded_date=local_today,
                facility_recorded_at_local=local_now,
                is_late=False,
                delay_days=0,
                entered_by_id=user.id,
                entered_by_name=user.full_name,
                entered_by_role=role,
                entry_status="SUBMITTED",
            )
            db.add(entry)
            db.flush()
            ver = RawManualEntryVersion(
                entry_id=entry.id,
                version=1,
                value=val_str,
                unit=unit,
                previous_value=None,
                previous_unit=None,
                observed_date=obs_date,
                observed_date_source="ELECTRONIC_PLATE" if plate_date else "NONE",
                recorded_at=utc_now,
                facility_recorded_date=local_today,
                is_late=False,
                delay_days=0,
                reason=None,
                entered_by_id=user.id,
                entered_by_name=user.full_name,
                entered_by_role=role,
            )
            db.add(ver)
            db.flush()
        elif (
            str(existing.current_value or "").strip() != val_str
            or existing.entry_status in ("RETURNED", "CLEARED")
        ):
            prev_val = existing.current_value
            prev_unit = existing.current_unit
            next_v = int(existing.current_version or 1) + 1
            existing.current_version = next_v
            existing.current_value = val_str
            existing.current_unit = unit
            existing.observed_date = obs_date
            existing.observed_date_source = "ELECTRONIC_PLATE" if plate_date else existing.observed_date_source
            existing.recorded_at = utc_now
            existing.facility_recorded_date = local_today
            existing.facility_recorded_at_local = local_now
            existing.entered_by_id = user.id
            existing.entered_by_name = user.full_name
            existing.entered_by_role = role
            existing.entry_status = "CORRECTED"
            ver = RawManualEntryVersion(
                entry_id=existing.id,
                version=next_v,
                value=val_str,
                unit=unit,
                previous_value=prev_val,
                previous_unit=prev_unit,
                observed_date=obs_date,
                observed_date_source="ELECTRONIC_PLATE" if plate_date else "NONE",
                recorded_at=utc_now,
                facility_recorded_date=local_today,
                is_late=False,
                delay_days=0,
                reason=change_reason or f"FM.244 ({phase}) elektronik plaka güncellemesi (v{next_v})",
                entered_by_id=user.id,
                entered_by_name=user.full_name,
                entered_by_role=role,
            )
            db.add(ver)
            db.flush()
            raw_svc._invalidate_active_verifications(
                db,
                study.id,
                form_code,
                f"FM.244 ({phase}) plaka değeri v{next_v} olarak güncellendi; yeniden ikinci kişi doğrulaması gerekir.",
                page_key=page_key,
                row_key=row_key,
                field_key=field_key,
            )

    # Clear any previously synced slots whose groups were removed in this plate version
    phase_pages = [f"FM244-{phase}", f"FM245-{phase}", f"FM246-{phase}"]
    existing_phase_entries = (
        db.query(RawManualEntry)
        .filter(
            RawManualEntry.study_id == study.id,
            RawManualEntry.page_key.in_(phase_pages),
            RawManualEntry.entry_status != "CLEARED",
        )
        .all()
    )
    for stale_entry in existing_phase_entries:
        ekey = (stale_entry.form_code, stale_entry.page_key, stale_entry.row_key, stale_entry.field_key)
        if ekey in desired_keys:
            continue
        prev_val = stale_entry.current_value
        prev_unit = stale_entry.current_unit
        next_v = int(stale_entry.current_version or 1) + 1
        stale_entry.current_version = next_v
        stale_entry.current_value = ""
        stale_entry.entry_status = "CLEARED"
        stale_entry.recorded_at = utc_now
        stale_entry.facility_recorded_date = local_today
        stale_entry.facility_recorded_at_local = local_now
        stale_entry.entered_by_id = user.id
        stale_entry.entered_by_name = user.full_name
        stale_entry.entered_by_role = role
        db.add(
            RawManualEntryVersion(
                entry_id=stale_entry.id,
                version=next_v,
                value="",
                unit=prev_unit,
                previous_value=prev_val,
                previous_unit=prev_unit,
                observed_date=obs_date,
                observed_date_source="ELECTRONIC_PLATE" if plate_date else "NONE",
                recorded_at=utc_now,
                facility_recorded_date=local_today,
                is_late=False,
                delay_days=0,
                reason=change_reason or f"FM.244 ({phase}) plaka güncellemesinde '{stale_entry.row_key}' grubu kaldırıldı.",
                entered_by_id=user.id,
                entered_by_name=user.full_name,
                entered_by_role=role,
            )
        )
        db.flush()
        raw_svc._invalidate_active_verifications(
            db,
            study.id,
            stale_entry.form_code,
            f"FM.244 ({phase}) plaka güncellemesinde '{stale_entry.row_key}' grubu kaldırıldı; önceki doğrulama geçersiz kılındı.",
            page_key=stale_entry.page_key,
            row_key=stale_entry.row_key,
            field_key=stale_entry.field_key,
        )


def _serialize_plate(rec: CytotoxicityPlateRecord) -> Dict[str, Any]:
    computed = compute_plate_metrics(rec.wells_json or {}, rec.group_map_json or {})
    return {
        "id": rec.id,
        "study_id": rec.study_id,
        "solvent_phase": rec.solvent_phase,
        "plate_date": rec.plate_date.isoformat() if rec.plate_date else None,
        "wavelength_nm": rec.wavelength_nm,
        "reader_device": rec.reader_device,
        "extraction_medium": rec.extraction_medium,
        "wells": rec.wells_json or {},
        "group_map": rec.group_map_json or {},
        "morphology_note": rec.morphology_note,
        "current_version": rec.current_version,
        "updated_at": rec.updated_at.isoformat() if rec.updated_at else None,
        "versions": [
            {
                "version": v.version,
                "change_reason": v.change_reason,
                "entered_by_id": v.entered_by_id,
                "entered_at": v.entered_at.isoformat() if v.entered_at else None,
            }
            for v in (rec.versions or [])
        ],
        "computed": computed,
    }


def save_plate_record(
    db: Session,
    study: Study,
    user: User,
    *,
    solvent_phase: str,
    wells: Dict[str, Any],
    group_map: Dict[str, List[str]],
    plate_date: Optional[date] = None,
    wavelength_nm: int = 570,
    reader_device: Optional[str] = None,
    extraction_medium: Optional[str] = None,
    morphology_note: Optional[str] = None,
    morphology_note_provided: bool = True,
    change_reason: Optional[str] = None,
) -> Dict[str, Any]:
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite plaka kaydı", status_code=409)
    phase = normalize_solvent_phase(solvent_phase)
    norm_wells, norm_group_map, _ = validate_wells_and_group_map(wells, group_map)
    computed = compute_plate_metrics(norm_wells, norm_group_map)

    rec = (
        db.query(CytotoxicityPlateRecord)
        .filter(
            CytotoxicityPlateRecord.study_id == study.id,
            CytotoxicityPlateRecord.solvent_phase == phase,
        )
        .first()
    )
    reason_clean = (change_reason or "").strip() or None
    if rec is None:
        rec = CytotoxicityPlateRecord(
            study_id=study.id,
            solvent_phase=phase,
            plate_date=plate_date,
            wavelength_nm=int(wavelength_nm or 570),
            reader_device=(reader_device or "").strip() or None,
            extraction_medium=(extraction_medium or "").strip() or None,
            wells_json=norm_wells,
            group_map_json=norm_group_map,
            morphology_note=(morphology_note or "").strip() or None,
            current_version=1,
            updated_by_id=user.id,
        )
        db.add(rec)
        db.flush()
        next_ver = 1
    else:
        if not reason_clean:
            raise ValueError("Mevcut plaka kaydını güncellemek (v2+) için düzeltme gerekçesi (change_reason) zorunludur.")
        next_ver = int(rec.current_version or 1) + 1
        rec.plate_date = plate_date
        rec.wavelength_nm = int(wavelength_nm or 570)
        rec.reader_device = (reader_device or "").strip() or None
        rec.extraction_medium = (extraction_medium or "").strip() or None
        rec.wells_json = norm_wells
        rec.group_map_json = norm_group_map
        if morphology_note_provided:
            rec.morphology_note = (morphology_note or "").strip() or None
        rec.current_version = next_ver
        rec.updated_by_id = user.id
        rec.updated_at = datetime.utcnow()

    db.add(
        CytotoxicityPlateVersion(
            plate_record_id=rec.id,
            version=next_ver,
            plate_date=rec.plate_date,
            wavelength_nm=rec.wavelength_nm,
            reader_device=rec.reader_device,
            extraction_medium=rec.extraction_medium,
            wells_json=norm_wells,
            group_map_json=norm_group_map,
            morphology_note=rec.morphology_note,
            change_reason=reason_clean,
            entered_by_id=user.id,
        )
    )
    _sync_plate_to_raw_manual_entries(
        db,
        study,
        user,
        phase=phase,
        computed=computed,
        plate_date=plate_date,
        change_reason=reason_clean,
    )
    db.add(
        AuditLog(
            user_id=user.id,
            user_email=user.email,
            entity_name="CytotoxicityPlateRecord",
            entity_id=rec.id,
            action="SAVE_CYTO_PLATE",
            new_values={
                "study_code": study.display_study_code,
                "solvent_phase": phase,
                "version": next_ver,
                "change_reason": reason_clean,
            },
            reason=f"{user.full_name}: '{study.study_code}' {phase} FM.244/245/246 MTT plaka v{next_ver} kaydedildi.",
        )
    )
    db.commit()
    db.refresh(rec)
    return build_cytotoxicity_workspace(db, study)


def _normalize_ref_form_code(form_code: str) -> str:
    norm = re.sub(r"[^A-Z0-9]", "", str(form_code or "").upper())
    if norm not in CYTO_REFERENCE_FORM_BY_CODE:
        raise ValueError(f"Tanımlı sitotoksisite referans formu değil: '{form_code}'.")
    return norm


def _serialize_reference_forms(db: Session, study: Study) -> List[Dict[str, Any]]:
    stored = {
        r.form_code: r
        for r in db.query(CytotoxicityReferenceFormRecord)
        .filter(CytotoxicityReferenceFormRecord.study_id == study.id)
        .all()
    }
    out: List[Dict[str, Any]] = []
    for spec in CYTO_REFERENCE_FORM_SPECS:
        rec = stored.get(spec["form_code"])
        src = rec.source_json if (rec and isinstance(rec.source_json, dict)) else None
        fields = dict(rec.fields_json or {}) if (rec and isinstance(rec.fields_json, dict)) else {}
        filled_count = sum(1 for v in fields.values() if str(v or "").strip())
        out.append({
            **spec,
            "revision": rec.revision if rec else 0,
            "fields": fields,
            "filled_field_count": filled_count,
            "source": {k: v for k, v in src.items() if k != "file"} if src else None,
            "updated_by_name": rec.updated_by_name if rec else None,
            "updated_at": rec.updated_at.isoformat() if (rec and rec.updated_at) else None,
        })
    return out


def save_reference_form(
    db: Session,
    study: Study,
    user: User,
    *,
    form_code: str,
    fields: Dict[str, Any],
    revision: int = 0,
    reason: str = "",
) -> Dict[str, Any]:
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite referans form kaydı", status_code=409)
    norm = _normalize_ref_form_code(form_code)
    spec = CYTO_REFERENCE_FORM_BY_CODE[norm]
    allowed_keys = {f["key"] for f in spec["digital_fields_schema"]}
    cleaned: Dict[str, str] = {}
    for k, v in (fields or {}).items():
        if k in allowed_keys:
            cleaned[k] = str(v or "").strip()

    rec = (
        db.query(CytotoxicityReferenceFormRecord)
        .filter(CytotoxicityReferenceFormRecord.study_id == study.id, CytotoxicityReferenceFormRecord.form_code == norm)
        .first()
    )
    current_rev = rec.revision if rec else 0
    if revision != current_rev:
        raise ValueError("Referans form başka bir işlemde güncellendi. Sayfayı yenileyip tekrar deneyin.")
    before = dict(rec.fields_json or {}) if rec else {}
    if rec and before and cleaned != before and not (reason or "").strip():
        raise ValueError("Mevcut referans form alanlarını güncellemek için düzeltme gerekçesi girin.")

    if rec is None:
        rec = CytotoxicityReferenceFormRecord(
            study_id=study.id,
            form_code=norm,
            revision=1,
            fields_json=cleaned,
            updated_by_id=user.id,
            updated_by_name=user.full_name,
        )
        db.add(rec)
    else:
        rec.fields_json = cleaned
        rec.updated_by_id = user.id
        rec.updated_by_name = user.full_name
        rec.updated_at = datetime.utcnow()
    db.flush()

    db.add(
        AuditLog(
            user_id=user.id,
            user_email=user.email,
            entity_name="CytotoxicityReferenceFormRecord",
            entity_id=study.id,
            action="CYTO_REF_FORM_SAVE",
            old_values={"form_code": norm, "fields": before},
            new_values={"form_code": norm, "revision": rec.revision, "fields": cleaned},
            reason=(reason or "").strip() or f"{user.full_name}: {spec['short_name']} kaydedildi.",
        )
    )
    db.commit()
    return build_cytotoxicity_workspace(db, study)


def upload_reference_form_source(
    db: Session,
    study: Study,
    user: User,
    *,
    form_code: str,
    filename: str,
    content: bytes,
    revision: int = 0,
    reason: str = "",
) -> Dict[str, Any]:
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite referans belge yükleme", status_code=409)
    norm = _normalize_ref_form_code(form_code)
    spec = CYTO_REFERENCE_FORM_BY_CODE[norm]
    clean_name, ext = validate_and_sanitize_upload(filename, content, {"pdf"}, settings.MAX_UPLOAD_MB)
    digest = hashlib.sha256(content).hexdigest()
    try:
        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            if pdf.needs_pass or not 1 <= len(pdf) <= 200:
                raise ValueError("Okunabilir, en fazla 200 sayfalık bir PDF seçin.")
            page_count = len(pdf)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(str(exc)) from exc

    rec = (
        db.query(CytotoxicityReferenceFormRecord)
        .filter(CytotoxicityReferenceFormRecord.study_id == study.id, CytotoxicityReferenceFormRecord.form_code == norm)
        .first()
    )
    if rec and rec.source_json and rec.source_json.get("digest") == digest:
        return build_cytotoxicity_workspace(db, study)
    current_rev = rec.revision if rec else 0
    if revision != current_rev:
        raise ValueError("Referans form başka bir işlemde güncellendi. Sayfayı yenileyin.")
    if rec and rec.source_json and not (reason or "").strip():
        raise ValueError("Mevcut kaynak PDF'i değiştirmek için gerekçe girin.")

    dest_dir = Path(settings.UPLOAD_DIR) / "cytotoxicity_ref"
    dest_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}.{ext}"
    dest_path = dest_dir / stored_name
    try:
        dest_path.write_bytes(content)
        old_source = rec.source_json if rec else None
        if rec is None:
            rec = CytotoxicityReferenceFormRecord(
                study_id=study.id,
                form_code=norm,
                revision=1,
                fields_json={},
                source_json={"file": stored_name, "name": clean_name, "digest": digest, "count": page_count},
                updated_by_id=user.id,
                updated_by_name=user.full_name,
            )
            db.add(rec)
        else:
            rec.source_json = {"file": stored_name, "name": clean_name, "digest": digest, "count": page_count}
            rec.updated_by_id = user.id
            rec.updated_by_name = user.full_name
            rec.updated_at = datetime.utcnow()
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id,
                user_email=user.email,
                entity_name="CytotoxicityReferenceFormRecord",
                entity_id=study.id,
                action="CYTO_REF_FORM_SOURCE",
                old_values={"form_code": norm, "source": old_source},
                new_values={"form_code": norm, "revision": rec.revision, "source": rec.source_json},
                reason=(reason or "").strip() or f"{user.full_name}: {spec['short_name']} PDF yüklendi.",
            )
        )
        db.commit()
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise
    return build_cytotoxicity_workspace(db, study)


def get_reference_form_source(db: Session, study: Study, form_code: str, digest: str) -> Tuple[Dict[str, Any], Path]:
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite referans belge indirme", status_code=409)
    norm = _normalize_ref_form_code(form_code)
    rec = (
        db.query(CytotoxicityReferenceFormRecord)
        .filter(CytotoxicityReferenceFormRecord.study_id == study.id, CytotoxicityReferenceFormRecord.form_code == norm)
        .first()
    )
    if not rec or not rec.source_json:
        raise FileNotFoundError("Referans form kaynağı yüklenmemiş.")
    if rec.source_json.get("digest") != digest:
        raise ValueError("Kaynak PDF değişti. Ekranı yenileyin.")
    path = Path(settings.UPLOAD_DIR) / "cytotoxicity_ref" / rec.source_json["file"]
    if not path.is_file():
        raise FileNotFoundError("Kaynak PDF depolama alanında bulunamadı.")
    return rec.source_json, path


def build_cytotoxicity_workspace(db: Session, study: Study) -> Dict[str, Any]:
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite çalışma alanı", status_code=409)
    records = (
        db.query(CytotoxicityPlateRecord)
        .filter(CytotoxicityPlateRecord.study_id == study.id)
        .all()
    )
    by_phase: Dict[str, Optional[Dict[str, Any]]] = {"POLAR": None, "APOLAR": None}
    for rec in records:
        by_phase[rec.solvent_phase] = _serialize_plate(rec)

    ref_forms = _serialize_reference_forms(db, study)
    return {
        "study_id": study.id,
        "study_code": study.display_study_code,
        "template_code": study.template_code or CYTOTOXICITY_CODE,
        "template_version": study.template_version,
        "protocol_readiness": build_readiness_payload(study),
        "canonical_groups": [
            {"key": k, "label": GROUP_LABELS[k]} for k in ALL_CANONICAL_GROUPS
        ],
        "plates": by_phase,
        "reference_forms": ref_forms,
        "reference_forms_pending_confirmation": [dict(x) for x in CYTO_REFERENCE_FORMS_PENDING],
        "open_decisions": [
            {"form_code": rf["form_code"], "label": rf["short_name"], "question": rf["open_question"]}
            for rf in ref_forms
            if rf.get("open_question")
        ],
        "morphology_policy": {
            "status": "PENDING_CONFIRMATION",
            "note": "Mikroskobik morfoloji rapor metni kaynağı teyit bekliyor; FM.243 'Uygun' kaydından otomatik metin üretilmez.",
        },
    }


def build_cytotoxicity_report_data(db: Session, study: Study) -> Dict[str, Any]:
    """Build verified-only report-feed preview strictly from verified electronic records."""
    require_protocol_capability(study, "cytotoxicity_mtt_workspace", action_label="Sitotoksisite rapor veri önizlemesi", status_code=409)
    from app.services import raw_data_verification as raw_svc

    readiness = build_readiness_payload(study, capability="draft_report_docx")
    ws_by_form = {
        code: raw_svc.build_verification_workspace(db, study, code)
        for code in ("FM244", "FM245", "FM246")
    }
    plates = {
        rec.solvent_phase: rec
        for rec in db.query(CytotoxicityPlateRecord).filter(CytotoxicityPlateRecord.study_id == study.id).all()
    }

    def _phase_section(phase: str) -> Dict[str, Any]:
        fm244_out: Dict[str, Any] = {}
        fm245_out: Dict[str, Any] = {}
        fm246_out: Dict[str, Any] = {}

        for form_code, target in (("FM244", fm244_out), ("FM245", fm245_out), ("FM246", fm246_out)):
            pk = f"{form_code}-{phase}"
            for row in ws_by_form[form_code]["rows"]:
                if row["page_key"] != pk:
                    continue
                is_ver = bool(row["is_verified"])
                me = row.get("manual_entry")
                av = row.get("active_verification")
                target[row["row_key"]] = {
                    "label": row["row_label"],
                    "status": "VERIFIED" if is_ver else "UNVERIFIED",
                    "value": me["value"] if (is_ver and me) else None,
                    "electronic_preview_value": me["value"] if me else None,
                    "unit": row.get("unit"),
                    "comparison_status": row["comparison_status"],
                    "verified_by": av["reviewer_name"] if (is_ver and av) else None,
                    "verified_at": av["decided_at"] if (is_ver and av) else None,
                    "manual_version": me["current_version"] if me else None,
                }

        plate_rec = plates.get(phase)
        return {
            "phase": phase,
            "has_plate": plate_rec is not None,
            "plate_version": plate_rec.current_version if plate_rec else None,
            "plate_date": plate_rec.plate_date.isoformat() if (plate_rec and plate_rec.plate_date) else None,
            "extraction_medium": plate_rec.extraction_medium if plate_rec else None,
            "fm244": fm244_out,
            "fm245": fm245_out,
            "fm246": fm246_out,
            "validity_status": "PROVISIONAL_PENDING_SOP_CONFIRMATION",
        }

    return {
        "study_id": study.id,
        "study_code": study.display_study_code,
        "template_code": study.template_code,
        "template_version": study.template_version,
        "source_policy": "VERIFIED_ELECTRONIC_RECORDS_ONLY",
        "word_export_ready": bool(readiness["ready"]),
        "protocol_readiness": readiness,
        "polar": _phase_section("POLAR"),
        "apolar": _phase_section("APOLAR"),
        "morphology": {
            "status": "PENDING_CONFIRMATION",
            "polar_manual_note": plates["POLAR"].morphology_note if "POLAR" in plates else None,
            "apolar_manual_note": plates["APOLAR"].morphology_note if "APOLAR" in plates else None,
            "note": "Rapor morfoloji metni kaynağı teyit bekliyor; FM.243 'Uygun' kaydından otomatik cümle üretilmez.",
        },
        "reference_forms": _serialize_reference_forms(db, study),
        "reference_forms_pending_confirmation": [dict(x) for x in CYTO_REFERENCE_FORMS_PENDING],
    }
