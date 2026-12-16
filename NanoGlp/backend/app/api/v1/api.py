# Developer & Designer: Vioniqa
from fastapi import APIRouter
from app.api.v1.endpoints import (
    auth,
    access_logs,
    audit_logs,
    capacity,
    cytotoxicity,
    documents,
    equipment,
    fm084,
    health,
    notifications,
    personnel,
    raw_data_verification,
    restrictions,
    samples,
    studies,
    study_approvals,
    users,
)

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(access_logs.router)
api_router.include_router(audit_logs.router)
api_router.include_router(users.router)
api_router.include_router(health.router)
api_router.include_router(personnel.router)
api_router.include_router(studies.router)
api_router.include_router(fm084.router)
api_router.include_router(raw_data_verification.router)
api_router.include_router(cytotoxicity.router)
api_router.include_router(study_approvals.router)
api_router.include_router(equipment.router)
api_router.include_router(documents.router)
api_router.include_router(restrictions.router)
api_router.include_router(capacity.router)
api_router.include_router(samples.router)
api_router.include_router(notifications.router)
