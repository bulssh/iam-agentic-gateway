"""
Copilote et enquetes de l'agent IA (IA niveau 3 : CU7, IA-06, IA-07, IA-09, IA-10).

  - POST /copilot                  : demande en langage naturel -> enquete -> plan a valider
  - POST /investigate              : enquete sur un constat de la surveillance
  - GET  /runs, /runs/{id}         : enquetes (etapes, conclusion, plan)
  - POST /plans/{id}/validate      : l'humain valide (ou modifie puis valide) : ouvre les demandes
  - POST /plans/{id}/reject        : l'humain refuse le plan
  - GET  /suggestions              : propositions tirees de la surveillance de nuit
  - POST /suggestions/plan         : plan pret a valider a partir de constats

L'agent n'ecrit jamais dans une cible : seule la validation d'un humain ouvre des
demandes, qui suivent ensuite le circuit d'approbation habituel.
"""
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai import agent, monitoring, risk
from app.core.database import get_session
from app.core.rbac import Permission, has_permission
from app.core.security import require_permission
from app.services.workflow_engine import WorkflowError

router = APIRouter()


class CopilotBody(BaseModel):
    message: str = Field(min_length=3, max_length=2000)


class InvestigateBody(BaseModel):
    finding_id: UUID


class ValidateBody(BaseModel):
    # Actions modifiees par l'humain ; absent = plan valide tel quel.
    actions: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=20)


class SuggestionBody(BaseModel):
    finding_ids: List[UUID] = Field(min_length=1, max_length=20)


def _http(error: WorkflowError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=str(error))


def _schedule_risk(background_tasks: BackgroundTasks, run: Dict[str, Any]) -> None:
    for action in ((run.get("plan") or {}).get("actions") or []):
        if action.get("operation_id"):
            background_tasks.add_task(risk.assess_in_background, action["operation_id"])


@router.post("/copilot")
async def copilot(
    body: CopilotBody,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    return await agent.investigate(session, "copilot", body.message.strip(), current_user)


@router.post("/investigate")
async def investigate(
    body: InvestigateBody,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    found = await monitoring.get_finding(session, str(body.finding_id))
    if found is None:
        raise HTTPException(status_code=404, detail="Constat introuvable")
    username = found["details"].get("username")
    action = found.get("proposed_action") or {}
    fallback = None
    if action.get("type") == "open_request":
        fallback = {**action["request"], "reason": f"Surveillance : {found['summary']}"[:1000]}
    goal = (f"Enquete sur ce constat de la surveillance de nuit : {found['kind_label']}. {found['summary']}."
            + (f" Identite concernee : {username}." if username else "")
            + " Verifie la situation avec tes outils, puis propose une action si elle est justifiee.")
    # Constat qui se traite hors demande (reconciliation, verification) : le mode degrade l'indique.
    next_step = action.get("label") if action and action.get("type") != "open_request" else None
    return await agent.investigate(session, "investigation", goal, current_user, subject=username,
                                   fallback_action=fallback, finding_id=str(body.finding_id),
                                   next_step=next_step)


@router.get("/runs")
async def list_runs(
    all_users: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    if all_users and not has_permission(current_user["roles"], Permission.AUDIT_READ):
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    return await agent.list_runs(session, None if all_users else current_user["username"], limit)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: UUID,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_READ)),
    session=Depends(get_session),
):
    result = await agent.get_run(session, str(run_id))
    if result is None:
        raise HTTPException(status_code=404, detail="Enquete introuvable")
    if result["user"] != current_user["username"] and not has_permission(current_user["roles"], Permission.AUDIT_READ):
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    return result


async def _own_plan(session, plan_id: UUID, current_user: dict) -> None:
    run = await agent.get_run_by_plan(session, str(plan_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Plan introuvable")
    if run["user"] != current_user["username"] and "admin" not in current_user["roles"]:
        raise HTTPException(status_code=403, detail="Seule la personne qui a sollicite le copilote decide de ce plan")


@router.post("/plans/{plan_id}/validate")
async def validate_plan(
    plan_id: UUID,
    body: ValidateBody,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    await _own_plan(session, plan_id, current_user)
    try:
        result = await agent.decide_plan(session, str(plan_id), current_user, True, body.actions)
    except WorkflowError as e:
        raise _http(e)
    _schedule_risk(background_tasks, result)
    return result


@router.post("/plans/{plan_id}/reject")
async def reject_plan(
    plan_id: UUID,
    current_user: dict = Depends(require_permission(Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    await _own_plan(session, plan_id, current_user)
    try:
        return await agent.decide_plan(session, str(plan_id), current_user, False)
    except WorkflowError as e:
        raise _http(e)


@router.get("/suggestions")
async def suggestions(
    _: dict = Depends(require_permission(Permission.RECONCILE_READ)),
    session=Depends(get_session),
):
    return await agent.suggestions(session)


@router.post("/suggestions/plan")
async def plan_from_suggestion(
    body: SuggestionBody,
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN, Permission.WORKFLOW_OPEN)),
    session=Depends(get_session),
):
    try:
        return await agent.plan_from_findings(session, [str(f) for f in body.finding_ids], current_user)
    except WorkflowError as e:
        raise _http(e)
