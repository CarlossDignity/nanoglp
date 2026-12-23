"""Sample tracking actions, scoped to the actor and assigned study."""

from app.models.sample import PLAN_SIGNERS, SampleRecord, SampleShipment
from app.models.role_permission import RolePolicyUpdate
from app.models.user import User, UserRole, has_role
from app.utils.security import has_capability
from app.services import sample_service as samples
from app.services import sales_ops_workflow as sales_ops
from app.services import quote_service
from app.services.protocol_registry import CYTOTOXICITY_CODE, build_readiness_payload
from app.services.templates import TEMPLATES
from app.services.study_approvals import get_plan_approval_tracking
from app.services.sample_document_state import detect_document_conflicts, resolve_sample_document_state
from app.services import sample_requested_tests as requested_tests
from app.services import permission_redaction as redaction


def tracking_permissions(user):
    permissions = samples.sample_permissions(user)
    screens = getattr(user, "screen_permissions", {}) or {}
    samples_access = screens.get("samples", "WRITE")
    admin = has_role(user, *samples.SUPER_ROLES)
    can_write_samples = samples_access == "WRITE" or (admin and samples_access == "READ")
    prepares = not permissions["is_read_only"] and has_capability(user, "planning.prepare_schedule", require_screen=False)
    has_sd_sign = has_capability(user, "glp.sd_sign")
    has_qa_sign = has_capability(user, "glp.qa_sign")
    can_confirm_sd_qa = bool(admin or has_sd_sign or has_qa_sign)
    plan_sigs = []
    if has_sd_sign and not has_role(user, "TFM"):
        plan_sigs.append("CY")
    if has_qa_sign:
        plan_sigs.append("KG")
    permissions.update(
        can_assign_study_code=has_capability(user, "sample.assign_study_code"),
        can_edit_request_code=has_capability(user, "sample.assign_study_code"),
        can_edit_sales_support=can_write_samples and any(
            has_capability(user, k)
            for k in ("workflow.step_04", "workflow.step_06", "workflow.step_07", "workflow.step_09_cargo", "workflow.step_10")
        ),
        can_edit_tby=can_write_samples and (has_capability(user, "workflow.step_03") or has_capability(user, "workflow.step_08_tby")),
        can_edit_lab_manager=can_write_samples and has_capability(user, "workflow.step_05"),
        can_manage_animal_order=has_capability(user, "lab.animal_order_manage"),
        can_lab_manager_approve=has_capability(user, "planning.lab_manager_approve"),
        can_withdraw_test=bool(
            has_capability(user, "sample.manage_tests") or permissions["can_delete"]
        ),
        can_add_quote_sample=bool(
            has_capability(user, "sample.add_quote_sample") or permissions["can_create"]
        ),
        can_override_status=has_role(user, "SYSADMIN"),
        can_assign_planning=prepares,
        can_edit_draft_report_dates=prepares or (9 in permissions["workflow_steps"]),
        can_confirm_sales_delivery=has_capability(user, "sample.confirm_sales_delivery"),
        can_confirm_sd_qa_delivery=can_confirm_sd_qa,
        can_plan=has_capability(user, "planning.prepare_schedule"),
        can_preview=has_capability(user, "planning.preview_plan") or has_capability(user, "planning.prepare_schedule"),
        scoped_sd_id=user.id if not admin and has_role(user, "STUDY_DIRECTOR") else None,
        scoped_qa_id=user.id if not admin and has_role(user, "QA") and not has_role(user, "STUDY_DIRECTOR") else None,
        actor_id=user.id,
        plan_signature_roles=plan_sigs,
        visibility=redaction.visibility_flags(user),
    )
    return permissions


def _owns_director_assignment(db, sample, study, actor_id):
    if study is not None:
        return study.study_director_id == actor_id
    expected = samples.norm_key(sample.study_director_name)
    if not expected:
        return False
    # Before planning only the name is available. Require one exact active match.
    candidates = db.query(User.id, User.full_name).filter(
        User.is_active.is_(True), User.with_role(UserRole.STUDY_DIRECTOR), ~User.with_role(UserRole.TFM)
    ).all()
    return [uid for uid, name in candidates if samples.norm_key(name) == expected] == [actor_id]


def permissions_for_sample(db, sample, permissions):
    signatures = list(permissions["plan_signature_roles"])
    if not signatures and permissions["scoped_sd_id"] is None and permissions.get("scoped_qa_id") is None:
        return permissions
    result = {**permissions, "plan_signature_roles": signatures}
    study = samples.find_study(db, sample.study_code)
    actor = permissions["actor_id"]
    owns_sd = True
    if "CY" in signatures or permissions["scoped_sd_id"] is not None:
        owns_sd = _owns_director_assignment(db, sample, study, actor)
    if ("CY" in signatures or permissions["scoped_sd_id"] is not None) and not owns_sd:
        if "CY" in signatures:
            signatures.remove("CY")
        if permissions["scoped_sd_id"] is not None:
            result["workflow_steps"] = [n for n in permissions["workflow_steps"] if n not in (2, 3, 9)]
            result["approval_roles"] = [key for key in permissions["approval_roles"] if key != "CY"]
            result["can_edit_draft_report_dates"] = bool(result.get("can_assign_planning")) or (9 in result["workflow_steps"])
        if not result.get("can_assign_planning") and "KG" not in signatures:
            result["can_confirm_sd_qa_delivery"] = False
    if study is not None and study.qa_officer_id not in (None, actor):
        if "KG" in signatures:
            signatures.remove("KG")
        if not result.get("can_assign_planning") and not ("CY" in signatures and owns_sd):
            result["can_confirm_sd_qa_delivery"] = False
    return result


def permissions_for_step(permissions, step):
    if step == 6:
        return {**permissions, "approval_roles": permissions["plan_signature_roles"]}
    return permissions


def upgrade_plan_signature_progress(db):
    """Recognize existing SD + QA signatures without changing signers or timestamps."""
    revision = "sample-plan-sd-qa-signatures-v1"
    if db.get(RolePolicyUpdate, revision):
        return
    for sample in db.query(SampleRecord).yield_per(100):
        workflow = sample.workflow or {}
        state = workflow.get("6") or {}
        approvals = state.get("approvals") or {}
        if all(approvals.get(key) for key in PLAN_SIGNERS) and not state.get("done"):
            sample.workflow = {**workflow, "6": {**state, "done": True}}
    db.add(RolePolicyUpdate(name=revision))


_UNSET = object()


def serialize_for_user(db, sample, permissions, **kwargs):
    if kwargs.get("detailed", True):
        permissions = permissions_for_sample(db, sample, permissions)
    dossier_docs = kwargs.pop("dossier_docs", None)
    test_children = kwargs.pop("test_children", None)
    shipment_row = kwargs.pop("shipment_row", _UNSET)
    quote_summaries = kwargs.pop("quote_summaries", None)
    include_withdraw_checks = kwargs.pop("include_withdraw_checks", True)
    result = samples.serialize_sample(db, sample, permissions, **kwargs)
    result["quote_summary"] = quote_service.build_quote_summary_for_sample(db, sample, bulk_map=quote_summaries)
    if not sample.parent_sample_id:
        if shipment_row is _UNSET:
            shipment_row = db.get(SampleShipment, sample.id)
        result["sales_ops_summary"] = sales_ops.list_summary_flags(
            sample, shipment_row, today=kwargs.get("today"),
        )
    if kwargs.get("detailed", True):
        root_ship = (
            shipment_row
            if (not sample.parent_sample_id and shipment_row is not _UNSET)
            else db.get(SampleShipment, sample.parent_sample_id or sample.id)
        )
        s05_root = (
            ((root_ship.data.get("rev01") or {}).get("steps") or {}).get("05") or {}
            if (root_ship is not None and isinstance(root_ship.data, dict))
            else {}
        )
        result["tentative_period_summary"] = sales_ops._build_tentative_period_summary(s05_root)
    study_id = (result.get("study") or {}).get("id")
    study = db.get(samples.Study, study_id) if study_id is not None else None
    rows, resolution = resolve_sample_document_state(db, sample, study=study, dossier_docs=dossier_docs)
    result["document_requested_tests"] = rows
    result["template_resolution"] = resolution
    result["document_conflicts"] = detect_document_conflicts(db, sample, dossier_docs=dossier_docs)
    detailed = kwargs.get("detailed", True)
    if sample.parent_sample_id:
        result["requested_test_label"] = sample.confirmed_test["display_label"]
        for step in result.get("workflow", []):
            if step["no"] in samples.REQUEST_SHARED_STEPS or not resolution["can_plan"]:
                step["can_edit"] = False
    else:
        if sample.confirmed_test:
            result["requested_test_label"] = sample.confirmed_test["display_label"]
        children = requested_tests.children_for(db, sample) if test_children is None else test_children
        result["request_only"] = bool(children and not sample.confirmed_test)
        if children:
            result["test_records"] = [
                serialize_for_user(db, child, permissions, detailed=False, sync_schedule_dates=False,
                                   today=kwargs.get("today"), dossier_docs=[], quote_summaries=quote_summaries)
                for child in children
            ]
            if detailed and include_withdraw_checks:
                actor_can_withdraw = bool(permissions.get("can_withdraw_test"))
                for child_obj, child_dict in zip(children, result["test_records"]):
                    if actor_can_withdraw:
                        ok_w, block_w = quote_service.check_withdraw_test_eligibility(db, child_obj)
                    else:
                        ok_w, block_w = False, None
                    child_dict["can_withdraw_test"] = ok_w
                    child_dict["withdraw_test_blocked_reason"] = block_w
            if not detailed or result["request_only"]:
                samples.apply_request_summary(result, result["test_records"])
        if detailed and (permissions["can_edit_sales"] or permissions["can_assign_planning"]):
            known = {child.requested_test_key for child in children}
            if sample.confirmed_test:
                known.add(requested_tests.test_identity(sample.confirmed_test))
            if (len(rows) > 1 or children) and any(requested_tests.test_identity(row) not in known for row in rows):
                result["requested_tests_confirmation_token"] = requested_tests.confirmation_token(db, sample, rows)
        if result["request_only"]:
            result["workflow"] = [step for step in result.get("workflow", []) if step["no"] in samples.REQUEST_SHARED_STEPS]
    if not resolution["can_plan"] and resolution.get("match_basis") != "UNSET":
        result["effective_tat_days"] = None
    if study is None:
        code = resolution["matched_template_code"] or resolution["catalog_template_code"]
        result["protocol_readiness"] = build_readiness_payload(code) if code in TEMPLATES else None
    if kwargs.get("detailed", True):
        withdraw_ok = False
        withdraw_reason = None
        if include_withdraw_checks and sample.parent_sample_id and permissions.get("can_withdraw_test"):
            withdraw_ok, withdraw_reason = quote_service.check_withdraw_test_eligibility(db, sample)
        result["sample_permissions"] = {
            "can_edit_request_code": bool(permissions.get("can_edit_request_code")) and not sample.parent_sample_id,
            "can_assign_study_code": (
                bool(permissions.get("can_assign_study_code")) and bool(sample.needs_official_code)
                and not result["study"] and not result.get("request_only")
            ),
            "can_edit_draft_report_dates": bool(permissions.get("can_edit_draft_report_dates")),
            "can_confirm_sales_delivery": bool(permissions.get("can_confirm_sales_delivery")),
            "can_confirm_sd_qa_delivery": bool(permissions.get("can_confirm_sd_qa_delivery")),
            "can_edit_notes": bool(permissions.get("can_edit_notes")),
            "can_cancel": bool(permissions.get("can_cancel")),
            "can_export_excel": bool(permissions.get("can_export_excel")),
            "can_manage_animal_order": bool(permissions.get("can_manage_animal_order")),
            "can_lab_manager_approve": bool(permissions.get("can_lab_manager_approve")),
            "can_withdraw_test": withdraw_ok,
            "withdraw_test_blocked_reason": withdraw_reason,
            "can_add_quote_sample": bool(permissions.get("can_add_quote_sample")) and not sample.parent_sample_id,
            "can_add_requested_test": (
                bool(permissions.get("can_withdraw_test"))
                and not sample.parent_sample_id
                and (sample.stored_status or "").upper() not in ("CANCELLED", "COMPLETED")
            ),
        }
    readiness = result.get("protocol_readiness") or {}
    for step in result.get("workflow", []):
        if step["no"] == 6 and readiness.get("template_code") == CYTOTOXICITY_CODE:
            step["traceable_plan_approval"] = True
            step["approvals"] = get_plan_approval_tracking(db, study)
            step["status_note"] = "ÇY, QA, Yönetim ve Sponsor teyidi GLP Çalışmaları → Onaylar sekmesinden izlenir."
            continue
        allowed = permissions_for_step(permissions, step["no"])["approval_roles"]
        if step["no"] == 6:
            # The original entry is retained for records signed under the previous policy.
            step["previous_approvals"] = [a for a in step["approvals"] if a["key"] not in PLAN_SIGNERS and a["signed"]]
            for approval in step["previous_approvals"]:
                approval["can_sign"] = False
            step["approvals"] = [a for a in step["approvals"] if a["key"] in PLAN_SIGNERS]
        for approval in step.get("approvals", []):
            approval["can_sign"] = approval["key"] in allowed and (
                not sample.confirmed_test or resolution["can_plan"]
            )
    return redaction.redact_sample_payload(result, permissions)
