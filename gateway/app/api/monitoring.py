"""
Surveillance des acces existants (IA niveau 2, CU6).

  - POST /run                       : lance un passage tout de suite (sinon chaque nuit)
  - GET  /runs, /runs/{id}          : rapports (resume, compteurs, mode degrade)
  - GET  /findings                  : constats, classes par priorite
  - POST /findings/{id}/dismiss     : ecarter un constat (commentaire obligatoire)
  - POST /findings/{id}/open-request: lancer l'action proposee = ouvrir une demande
                                      ordinaire, soumise au circuit d'approbation

Le surveillant ne corrige jamais lui-meme : seule l'action d'un humain ouvre une demande.
"""
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai import monitoring, risk
from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.audit_service import AuditService, Category
from app.services.request_service import AccessRequest, RequestService
from app.services.workflow_engine import WorkflowError

router = APIRouter()


class DismissBody(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class OpenRequestBody(BaseModel):
    # Pour un conflit SoD : le role a retirer, choisi par l'humain parmi les propositions.
    roles_to_remove: Optional[List[str]] = Field(default=None, max_length=10)
    justification: Optional[str] = Field(default=None, max_length=2000)


@router.post("/run")
async def run_now(
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    return await monitoring.run(session, triggered_by=current_user["username"])


@router.get("/runs")
async def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    _: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await monitoring.list_runs(session, limit)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: UUID,
    _: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    result = await monitoring.get_run(session, str(run_id))
    if result is None:
        raise HTTPException(status_code=404, detail="Rapport introuvable")
    return result


@router.get("/findings")
async def list_findings(
    status: Optional[Literal["open", "dismissed", "action_opened", "resolved", "all"]] = "open",
    kind: Optional[str] = Query(default=None, pattern="^[a-z_]+$"),
    limit: int = Query(default=200, ge=1, le=500),
    _: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await monitoring.list_findings(session, None if status == "all" else status, kind, limit)


async def _open_finding(session, finding_id: UUID):
    found = await monitoring.get_finding(session, str(finding_id))
    if found is None:
        raise HTTPException(status_code=404, detail="Constat introuvable")
    if found["status"] != "open":
        raise HTTPException(status_code=409, detail=f"Constat deja traite ({found['status']})")
    return found


@router.post("/findings/{finding_id}/dismiss")
async def dismiss(
    finding_id: UUID,
    body: DismissBody,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    await _open_finding(session, finding_id)
    return await monitoring.dismiss(session, str(finding_id), current_user["username"], body.comment)


@router.post("/findings/{finding_id}/open-request", status_code=201)
async def open_request(
    finding_id: UUID,
    body: OpenRequestBody,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    _: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    found = await _open_finding(session, finding_id)
    action = found["proposed_action"] or {}
    if action.get("type") != "open_request":
        raise HTTPException(status_code=422, detail="Ce constat ne propose pas de demande : il se traite ailleurs")
    request = dict(action["request"])
    if body.roles_to_remove is not None:
        allowed = set(action.get("choices") or request.get("roles_to_remove") or [])
        if not body.roles_to_remove or not set(body.roles_to_remove) <= allowed:
            raise HTTPException(status_code=422, detail=f"Roles a retirer possibles : {', '.join(sorted(allowed))}")
        request["roles_to_remove"] = body.roles_to_remove
    request["justification"] = body.justification or f"Surveillance : {found['summary']}"[:2000]
    try:
        created = await RequestService(session).create(AccessRequest(**request), requested_by=current_user["username"])
    except WorkflowError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    result = await monitoring.link_request(session, str(finding_id), current_user["username"], created["id"])
    await AuditService(session).record(
        Category.SYSTEM, "finding_request_opened", actor=current_user["username"], operation_id=created["id"],
        account_id=request.get("account_id"), details={"finding_id": str(finding_id), "kind": found["kind"]})
    background_tasks.add_task(risk.assess_in_background, created["id"])
    return {"finding": result, "request": created}
