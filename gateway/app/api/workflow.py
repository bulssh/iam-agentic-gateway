"""Approbations : file de l'approbateur, decisions, circuits par type de demande.

Tout se passe dans la console, avec le compte authentifie : plus d'email ni de
lien d'approbation.
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.database import get_session
from app.core.rbac import Permission, has_permission
from app.core.security import require_permission
from app.services.audit_service import AuditService, Category
from app.services.request_service import RequestService
from app.services.workflow_engine import RequestType, WorkflowEngine, WorkflowError, can_decide

router = APIRouter()


class Decision(BaseModel):
    comments: Optional[str] = Field(default=None, max_length=2000)


class LevelsUpdate(BaseModel):
    levels: List[Dict[str, Any]]


def _http(error: WorkflowError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=str(error))


@router.get("/configs")
async def list_configs(
    _: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    """Circuit d'approbation de chaque type de demande."""
    return await WorkflowEngine(session).list_configs()


@router.put("/configs/{request_type}")
async def update_config(
    request_type: RequestType,
    body: LevelsUpdate,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    try:
        await WorkflowEngine(session).update_levels(request_type, body.levels, current_user["username"])
    except WorkflowError as e:
        raise _http(e)
    await AuditService(session).record(Category.SYSTEM, "workflow_config_changed", actor=current_user["username"],
                                severity="WARNING", details={"request_type": request_type.value, "levels": body.levels})
    return {"status": "success", "request_type": request_type.value}


@router.get("/approvals")
async def my_approvals(
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_APPROVE)),
    session=Depends(get_session),
):
    """File de l'approbateur : demandes en attente a son niveau, hors ses propres demandes."""
    return await WorkflowEngine(session).pending_for(current_user)


@router.get("/instances")
async def list_instances(
    status: Optional[str] = Query(default=None, pattern="^(pending|approved|rejected|cancelled|expired)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    return await WorkflowEngine(session).list(status=status, limit=limit, offset=offset)


@router.get("/instances/{instance_id}")
async def get_instance(
    instance_id: str,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    engine = WorkflowEngine(session)
    try:
        instance = await engine.get(instance_id)
    except Exception:
        instance = None
    if instance is None:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    instance["decisions"] = await engine.decisions(instance_id)
    instance["can_decide"] = (
        has_permission(current_user["roles"], Permission.WORKFLOW_APPROVE) and can_decide(instance, current_user)
    )
    return instance


@router.post("/instances/{instance_id}/approve")
async def approve(
    instance_id: str,
    body: Decision,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_APPROVE)),
    session=Depends(get_session),
):
    """Approuve le niveau courant. A la derniere approbation, la demande est executee via MidPoint."""
    try:
        return await RequestService(session).decide(instance_id, current_user, True, body.comments)
    except WorkflowError as e:
        await session.rollback()
        raise _http(e)


@router.post("/instances/{instance_id}/reject")
async def reject(
    instance_id: str,
    body: Decision,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_APPROVE)),
    session=Depends(get_session),
):
    """Refuse la demande (motif obligatoire) ; elle est close."""
    try:
        return await RequestService(session).decide(instance_id, current_user, False, body.comments)
    except WorkflowError as e:
        await session.rollback()
        raise _http(e)


@router.post("/instances/{instance_id}/cancel")
async def cancel(
    instance_id: str,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    """Annule une demande en attente : par son demandeur, ou par un administrateur."""
    try:
        return await RequestService(session).cancel(
            instance_id, current_user, has_permission(current_user["roles"], Permission.WORKFLOW_ADMIN)
        )
    except WorkflowError as e:
        await session.rollback()
        raise _http(e)
