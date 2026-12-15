"""Demandes d'acces : arrivee, mutation, depart, droit ponctuel (CU1 a CU4)."""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response

from app.ai import risk
from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.request_service import AccessRequest, RequestService
from app.services.workflow_engine import WorkflowError

router = APIRouter()


def _http(error: WorkflowError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=str(error))


@router.post("/", status_code=201)
async def create_request(
    body: AccessRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    """Cree la demande et ouvre son circuit d'approbation. Rien n'est ecrit dans les cibles a ce stade.

    L'analyse de risque de l'agent (IA niveau 1) suit en tache de fond : elle eclaire
    les approbateurs, elle ne bloque ni ne decide rien.
    """
    try:
        created = await RequestService(session).create(body, requested_by=current_user["username"])
    except WorkflowError as e:
        raise _http(e)
    background_tasks.add_task(risk.assess_in_background, created["id"])
    return created


@router.get("/")
async def list_requests(
    mine: bool = False,
    status: Optional[str] = Query(default=None, pattern="^(PENDING|IN_PROGRESS|SUCCESS|FAILED|AWAITING_APPROVAL|APPROVED|REJECTED|ROLLED_BACK)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    return await RequestService(session).list(
        requested_by=current_user["username"] if mine else None, status=status, limit=limit, offset=offset
    )


@router.get("/{operation_id}")
async def get_request(
    operation_id: str,
    _: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    try:
        result = await RequestService(session).get(operation_id)
    except Exception:
        result = None
    if result is None:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    return result


@router.post("/{operation_id}/execute")
async def retry_execution(
    operation_id: str,
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_WRITE)),
    session=Depends(get_session),
):
    """Relance l'execution d'une demande approuvee dont l'execution a echoue (MidPoint indisponible...)."""
    try:
        return await RequestService(session).execute(operation_id)
    except WorkflowError as e:
        raise _http(e)


@router.get("/{operation_id}/risk")
async def get_risk(
    operation_id: UUID,
    _: dict = Depends(require_permission(Permission.RISK_READ)),
    session=Depends(get_session),
):
    """Derniere analyse de risque de l'agent pour cette demande (204 si pas encore disponible)."""
    result = await risk.latest(session, str(operation_id))
    if result is None:
        return Response(status_code=204)
    return result


@router.post("/{operation_id}/risk")
async def rerun_risk(
    operation_id: UUID,
    _: dict = Depends(require_permission(Permission.RISK_READ, Permission.WORKFLOW_APPROVE)),
    session=Depends(get_session),
):
    """Relance l'analyse (apres une panne du fournisseur, par exemple)."""
    operation = await RequestService(session).get(str(operation_id))
    if operation is None:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    return await risk.assess(session, operation)
