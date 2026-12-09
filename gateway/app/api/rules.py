"""
Regles d'attributs (RGL-01 a RGL-03) : calcul des attributs cibles a partir des donnees RH.

  - GET  /                    : regles (filtre par cible)
  - POST /                    : nouvelle regle (config:write)
  - PUT  /{id}                : modifier (nouvelle version) ; is_active=false pour desactiver
  - GET  /{id}/versions       : historique
  - POST /{id}/restore/{v}    : restaurer une version (nouvelle version identique)
  - POST /test                : essayer une expression, ou toutes les regles, sur des donnees d'exemple
"""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.models.rules import RuleCreate, RuleTest, RuleUpdate
from app.services.audit_service import AuditService, Category
from app.services.rule_engine import TARGETS, RuleEngine, RuleError, render

router = APIRouter()


def _422(exc: RuleError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/")
async def list_rules(
    target_system: Optional[str] = Query(default=None, pattern="^[a-z]+$"),
    _: dict = Depends(require_permission(Permission.CONFIG_READ)),
    session=Depends(get_session),
):
    return await RuleEngine(session).list(target_system)


@router.post("/", status_code=201)
async def create_rule(
    body: RuleCreate,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    try:
        rule = await RuleEngine(session).create(body.model_dump(), current_user["username"])
    except RuleError as exc:
        raise _422(exc)
    await AuditService(session).record(Category.SYSTEM, "rule_created", actor=current_user["username"],
                                       details={k: rule[k] for k in ("id", "target_system", "target_attribute",
                                                                     "expression", "version")})
    return rule


@router.post("/test")
async def test_rules(
    body: RuleTest,
    _: dict = Depends(require_permission(Permission.CONFIG_READ)),
    session=Depends(get_session),
):
    engine = RuleEngine(session)
    if body.expression is not None:
        try:
            context = {**body.data}
            identity = (await engine.compute(body.data, targets=["identity"]))["attributes"]["identity"]
            context = {**identity, **context}
            return {"success": True, "value": render(body.expression, context), "error": None}
        except RuleError as exc:
            return {"success": False, "value": None, "error": str(exc)}
    return await engine.compute(body.data, targets=list(body.targets or TARGETS))


@router.get("/{rule_id}")
async def get_rule(
    rule_id: UUID,
    _: dict = Depends(require_permission(Permission.CONFIG_READ)),
    session=Depends(get_session),
):
    rule = await RuleEngine(session).get(str(rule_id))
    if rule is None:
        raise HTTPException(status_code=404, detail="Regle introuvable")
    return rule


@router.put("/{rule_id}")
async def update_rule(
    rule_id: UUID,
    body: RuleUpdate,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    engine = RuleEngine(session)
    before = await engine.get(str(rule_id))
    if before is None:
        raise HTTPException(status_code=404, detail="Regle introuvable")
    try:
        rule = await engine.update(str(rule_id), body.model_dump(exclude_none=True), current_user["username"])
    except RuleError as exc:
        raise _422(exc)
    if rule["version"] != before["version"]:
        await AuditService(session).record(
            Category.SYSTEM, "rule_updated", actor=current_user["username"],
            details={"id": rule["id"], "target": f"{rule['target_system']}.{rule['target_attribute']}",
                     "version": rule["version"], "before": before["expression"], "after": rule["expression"],
                     "is_active": rule["is_active"]})
    return rule


@router.get("/{rule_id}/versions")
async def rule_versions(
    rule_id: UUID,
    _: dict = Depends(require_permission(Permission.CONFIG_READ)),
    session=Depends(get_session),
):
    return await RuleEngine(session).versions(str(rule_id))


@router.post("/{rule_id}/restore/{version}")
async def restore_rule(
    rule_id: UUID,
    version: int,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    try:
        rule = await RuleEngine(session).restore(str(rule_id), version, current_user["username"])
    except RuleError as exc:
        raise _422(exc)
    await AuditService(session).record(Category.SYSTEM, "rule_restored", actor=current_user["username"],
                                       details={"id": rule["id"], "restored_version": version,
                                                "new_version": rule["version"]})
    return rule
