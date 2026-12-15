"""
API de reconciliation : la reference (miroir des identites) face aux systemes reels.

  - POST /start                     : lance une comparaison (source directe ou instantane)
  - GET  /jobs, /jobs/{id}          : historique des executions (persiste en base)
  - GET  /discrepancies             : ecarts filtrables (job, statut, gravite, systeme)
  - POST /discrepancies/{id}/resolve: creer, importer, desactiver, supprimer, ignorer...
  - GET  /summary                   : ecarts ouverts par gravite (tableau de bord)
"""
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.reconciliation_service import (
    ReconciliationService,
    live_source,
    snapshot_source,
)
from app.services.workflow_engine import WorkflowError

router = APIRouter()
logger = structlog.get_logger()


class ReconciliationRequest(BaseModel):
    target_systems: List[str] = Field(default_factory=lambda: ["ldap", "odoo"])
    # Instantane {systeme: [comptes]} : sinon les connecteurs sont interroges.
    snapshot: Optional[Dict[str, List[Dict[str, Any]]]] = None

    @field_validator("target_systems")
    @classmethod
    def unique_systems(cls, systems: List[str]) -> List[str]:
        return list(dict.fromkeys(s.lower() for s in systems))


class ResolveRequest(BaseModel):
    action: Literal["create", "import", "disable", "delete", "revoke", "grant", "update", "ignore"]
    comment: Optional[str] = Field(default=None, max_length=1000)


def _http(exc: WorkflowError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.post("/start")
async def start_reconciliation(
    body: ReconciliationRequest,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    """Compare la reference aux comptes reels et enregistre les ecarts."""
    source, kind = (snapshot_source(body.snapshot), "snapshot") if body.snapshot is not None else (live_source, "live")
    try:
        return await ReconciliationService(session).run(body.target_systems, source, kind, current_user["username"])
    except WorkflowError as e:
        raise _http(e)


@router.get("/jobs")
async def list_reconciliation_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await ReconciliationService(session).list_jobs(limit=limit, offset=offset)


@router.get("/jobs/{job_id}")
async def get_reconciliation_job(
    job_id: UUID,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    job = await ReconciliationService(session).get_job(str(job_id))
    if job is None:
        raise HTTPException(status_code=404, detail="Reconciliation introuvable")
    return job


@router.get("/summary")
async def reconciliation_summary(
    current_user: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await ReconciliationService(session).summary()


@router.get("/discrepancies")
async def list_discrepancies(
    job_id: Optional[UUID] = None,
    status: Optional[Literal["open", "resolved", "ignored", "failed"]] = None,
    severity: Optional[Literal["low", "medium", "high", "critical"]] = None,
    target_system: Optional[str] = Query(default=None, max_length=50),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await ReconciliationService(session).list_discrepancies(
        job_id=str(job_id) if job_id else None, status=status, severity=severity, target_system=target_system, limit=limit, offset=offset,
    )


@router.post("/discrepancies/{discrepancy_id}/resolve")
async def resolve_discrepancy(
    discrepancy_id: UUID,
    body: ResolveRequest,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    try:
        return await ReconciliationService(session).resolve(
            str(discrepancy_id), body.action, current_user["username"], body.comment,
        )
    except WorkflowError as e:
        raise _http(e)
