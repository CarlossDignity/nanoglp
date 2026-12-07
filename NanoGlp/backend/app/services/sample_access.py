"""Sample tracking actions, scoped to the actor and assigned study."""

from app.models.user import User, UserRole, has_role
from app.services import sample_service as samples


def tracking_permissions(user):
    permissions = samples.sample_permissions(user)
    screens = getattr(user, "screen_permissions", {}) or {}
    planning = screens.get("planning", "WRITE")
    admin = has_role(user, *samples.SUPER_ROLES)
    prepares = not permissions["is_read_only"] and (admin or has_role(user, "PLAN_PREPARER"))
    permissions.update(
        can_assign_planning=prepares,
        can_plan=prepares and planning == "WRITE",
        can_preview=planning != "NONE" and (admin or has_role(user, "PLAN_PREPARER", "TFM", "STUDY_DIRECTOR")),
        scoped_sd_id=user.id if not admin and has_role(user, "STUDY_DIRECTOR") else None,
        facility_plan_observer=not admin and has_role(user, "TFM"),
    )
    return permissions


def permissions_for_sample(db, sample, permissions):
    director_id = permissions.get("scoped_sd_id")
    if director_id is None:
        return permissions
    study = samples.find_study(db, sample.study_code)
    if study is not None:
        owns = study.study_director_id == director_id
    else:
        # Before planning, tracking only has a director's name. Ambiguous names cannot sign.
        expected = samples.norm_key(sample.study_director_name)
        candidates = db.query(User.id, User.full_name).filter(
            User.is_active.is_(True), User.with_role(UserRole.STUDY_DIRECTOR), ~User.with_role(UserRole.TFM)
        ).all() if expected else []
        owns = [uid for uid, name in candidates if samples.norm_key(name) == expected] == [director_id]
    if owns:
        return permissions
    return {
        **permissions,
        "workflow_steps": [n for n in permissions["workflow_steps"] if n not in (2, 3, 9)],
        "approval_roles": [key for key in permissions["approval_roles"] if key != "CY"],
    }


def permissions_for_step(permissions, step):
    if step != 6 or not permissions.get("facility_plan_observer"):
        return permissions
    return {
        **permissions,
        "approval_roles": [key for key in permissions["approval_roles"] if key not in {"TBY", "CY"}],
    }


def serialize_for_user(db, sample, permissions, **kwargs):
    if kwargs.get("detailed", True):
        permissions = permissions_for_sample(db, sample, permissions)
    result = samples.serialize_sample(db, sample, permissions, **kwargs)
    for step in result.get("workflow", []):
        allowed = permissions_for_step(permissions, step["no"])["approval_roles"]
        for approval in step.get("approvals", []):
            approval["can_sign"] = approval["key"] in allowed
    return result
