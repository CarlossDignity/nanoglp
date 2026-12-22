"""Sales and shipment records shared by the tests in one sample request."""

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.models.audit_log import AuditLog
from app.models.sample import SampleShipment
from app.models.user import has_role
from app.utils.security import has_capability
from app.utils.facility_time import facility_today
from app.services import permission_redaction as redaction


PHOTO_EXTENSIONS = {"jpg", "jpeg", "png"}
DOCUMENT_EXTENSIONS = PHOTO_EXTENSIONS | {"pdf"}
ATTACHMENT_ROLES = {
    "sample_photo": "sales",
    "sds": "sales",
    "composition": "sales",
    "declarations": "sales",
    "sponsor_agreement": "preparer",
    "signed_agreement": "sales",
    "shipment_photo": "sales",
}
ACTION_ROLES = {
    "quote": "sales",
    "sample_info": "sales",
    "quantity": "preparer",
    "document_review": "preparer",
    "submit": "sales",
    "approve_preparer": "preparer",
    "approve_receiving": "receiving",
    "reject_preparer": "preparer",
    "reject_receiving": "receiving",
    "reopen": "sales",
    "dispatch": "sales",
    "receipt": "receiving",
}
REQUIRED_PACKAGE = {"sample_photo", "sponsor_agreement", "signed_agreement", "shipment_photo"}


def permissions_for(user, sample_permissions):
    can_write = not sample_permissions["is_read_only"]
    custom_caps = getattr(user, "custom_capability_permissions", None) or {}
    # GLP dual-signoff invariant: ADMIN/SYSADMIN cannot sign shipment approvals unless holding
    # the dedicated signer role or an explicit ALLOW override (while explicit DENY still blocks).
    prep_allowed = (
        has_role(user, "PLAN_PREPARER")
        or custom_caps.get("planning.prepare_schedule") == "ALLOW"
    ) and has_capability(user, "planning.prepare_schedule", require_screen=False)
    recv_allowed = (
        has_role(user, "TRM_KABUL", "TRM_ACCEPTANCE")
        or custom_caps.get("workflow.step_08_receiving") == "ALLOW"
    ) and has_capability(user, "workflow.step_08_receiving")
    return {
        "sales": bool(sample_permissions["can_edit_sales"]),
        "preparer": bool(can_write and (prep_allowed or has_role(user, "SYSADMIN", "ADMIN"))),
        "receiving": bool(sample_permissions["can_edit_trm"]),
        "preparer_sign": bool(can_write and prep_allowed),
        "receiving_sign": bool(can_write and recv_allowed),
    }


def current_status(data):
    for event, status in (("receipt", "received"), ("dispatch", "dispatched"), ("rejection", "rejected")):
        if data.get(event):
            return status
    if data.get("approvals", {}).keys() >= {"preparer", "receiving"}:
        return "approved"
    return "pending" if data.get("submission") else "preparation"


def public_state(sample, row, user, sample_permissions):
    data = row.data if row else {}
    return redaction.redact_shipment_payload({
        **{key: value for key, value in data.items() if key != "collection_plan"},
        "attachments": {
            kind: {key: value for key, value in item.items() if key != "stored_name"}
            for kind, item in data.get("attachments", {}).items()
        },
        "revision": row.revision if row else 0,
        "status": current_status(data),
        "permissions": permissions_for(user, sample_permissions),
        "sample": {
            "expected_arrival_date": sample.expected_arrival_date,
            "istanbul_arrival_date": sample.istanbul_arrival_date,
            "lab_arrival_date": sample.lab_arrival_date,
            "payment_status": sample.payment_status,
        },
    }, user)


def assert_can_change(role, permissions):
    if not permissions.get(role):
        raise HTTPException(403, "Bu satış ve sevkiyat işlemi için yetkiniz yok.")


def assert_preparation(data):
    if current_status(data) not in ("preparation", "rejected"):
        raise HTTPException(409, "Onaya gönderilen veya sevk edilmiş dosya düzenlenemez.")


def assert_revision(row, revision):
    if revision != (row.revision if row else 0):
        raise HTTPException(409, "Kayıt güncellendi. Son bilgileri açıp işlemi tekrar deneyin.")


def stamp(user, **data):
    return {
        **data, "actor_id": user.id, "actor_name": user.full_name,
        "at": datetime.now(timezone.utc).isoformat(),
    }


def required_text(value):
    if not value or not value.strip():
        raise HTTPException(422, "Bu işlem için açıklama veya miktar girin.")
    return value.strip()


def set_preparation_field(data, action, payload, user):
    assert_preparation(data)
    fields = {
        "sample_info": ("surface_area", "weight"),
        "quantity": ("note",),
        "document_review": ("note",),
        "quote": (),
    }[action]
    values = {name: getattr(payload, name) for name in fields}
    if action == "quantity":
        values["note"] = required_text(payload.note)
    data[action] = stamp(user, **values)


def record_action(sample, data, action, payload, user, permissions):
    role = ACTION_ROLES[action]
    signer_action = action.startswith(("approve_", "reject_"))
    assert_can_change(f"{role}_sign" if signer_action else role, permissions)
    state = current_status(data)

    if action in ("quote", "sample_info", "quantity", "document_review"):
        set_preparation_field(data, action, payload, user)
    elif action == "submit":
        assert_preparation(data)
        if not data.get("document_review") or not REQUIRED_PACKAGE.issubset(data.get("attachments", {})):
            raise HTTPException(422, "Önce belge incelemesini, numune ve kargo fotoğraflarını ve iki sözleşme sürümünü tamamlayın.")
        if not sample.payment_status:
            raise HTTPException(422, "Satış bölümünde ödeme durumunu seçin.")
        data.update(submission=stamp(user, payment_status=sample.payment_status), approvals={}, rejection=None)
    elif signer_action:
        if state != "pending":
            raise HTTPException(409, "Sevkiyat dosyası şu anda onay beklemiyor.")
        if action.startswith("reject_"):
            data["rejection"] = stamp(user, role=role, reason=required_text(payload.note))
        else:
            approvals = data["approvals"]
            if role in approvals or any(entry["actor_id"] == user.id for entry in approvals.values()):
                raise HTTPException(409, "Her onay ayrı bir yetkili tarafından bir kez verilir.")
            approvals[role] = stamp(user)
    elif action == "dispatch":
        if state != "approved":
            raise HTTPException(409, "Sevk için iki onayın tamamlanması gerekir.")
        data["dispatch"] = stamp(user, date=shipment_date(payload.date))
    elif action == "reopen":
        if state not in ("pending", "approved"):
            raise HTTPException(409, "Yalnızca onay sürecinde olan ve sevk edilmemiş dosya geri açılabilir.")
        data["rejection"] = stamp(user, role=role, reason=required_text(payload.note))
    elif action == "receipt":
        if state != "dispatched":
            raise HTTPException(409, "Önce fiziksel sevk kaydını tamamlayın.")
        received = shipment_date(payload.date)
        if received < data["dispatch"]["date"]:
            raise HTTPException(422, "Teslim tarihi sevk tarihinden önce olamaz.")
        data["receipt"] = stamp(user, date=received)


def shipment_date(value):
    if not value or value > facility_today():
        raise HTTPException(422, "Gerçekleşen tarihi girin. Bu tarih gelecekte olamaz.")
    return value.isoformat()


def save(db, sample, row, data, old_data, user, action):
    if row:
        row.data = data
    else:
        row = SampleShipment(sample_id=sample.id, data=data)
        db.add(row)
    db.add(AuditLog(
        user_id=user.id, user_email=user.email, entity_name="sample_shipment",
        entity_id=sample.id, action=action, old_values=old_data or None, new_values=data,
    ))
    try:
        db.commit()
    except (StaleDataError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(409, "Kayıt güncellendi. İşlemi yenileyip tekrar deneyin.") from exc
    return row
