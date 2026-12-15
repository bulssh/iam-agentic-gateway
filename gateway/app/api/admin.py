"""API d'administration : connexion, session, etat du systeme, audit.

Authentification (AUT-01) : POST /token verifie le compte dans gateway_users.
Deconnexion et revocation (AUT-03) : le jti du jeton est inscrit dans
revoked_tokens, ce qui invalide la session immediatement.
"""
from typing import Dict, List, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from app.core.config import settings
from app.core.database import get_session
from app.core.rbac import Permission
from app.core.redis_client import redis_client
from app.core.security import (
    check_password_policy,
    create_access_token,
    get_current_user_allow_password_change,
    require_permission,
    revoke_token,
    verify_password,
)
from app.models.audit import AuditSearchRequest
from app.services.audit_service import AuditService, Category
from app.services.auth_service import LoginError, authenticate
from app.services.login_rate_limit import consume_login_attempt
from app.services.user_service import UserService

router = APIRouter()
logger = structlog.get_logger()


class Token(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    must_change_password: bool = False


class MeResponse(BaseModel):
    username: str
    roles: List[str]
    permissions: List[str]
    must_change_password: bool


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class SystemStatusResponse(BaseModel):
    provisioning_enabled: bool
    services_status: Dict[str, str]
    pending_operations: int
    pending_approvals: int
    last_reconciliation: Optional[str]


async def check_login_rate(request: Request, session=Depends(get_session)) -> None:
    retry_after = await consume_login_attempt(session, request.client.host if request.client else "unknown")
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives de connexion. Réessayez plus tard.",
            headers={"Retry-After": str(retry_after)},
        )


@router.post(
    "/token",
    response_model=Token,
    dependencies=[Depends(check_login_rate)],
    responses={
        429: {
            "description": "Quota de connexion dépassé pour cette adresse",
            "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
        },
    },
)
async def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session=Depends(get_session),
):
    """Connexion à la console. Renvoie un JWT de courte durée."""
    try:
        user = await authenticate(session, form_data.username, form_data.password)
    except LoginError:
        logger.info("Echec de connexion", username=form_data.username)
        await AuditService(session).record(Category.AUTH, "login_failed", actor=form_data.username[:100],
                                    severity="WARNING", status="failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nom d'utilisateur ou mot de passe incorrect",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token({"sub": user["username"], "roles": user["roles"]})
    logger.info("Connexion", username=user["username"])
    await AuditService(session).record(Category.AUTH, "login", actor=user["username"])
    return Token(
        access_token=token,
        token_type="bearer",
        expires_in=settings.JWT_EXPIRE_MINUTES * 60,
        must_change_password=user["must_change_password"],
    )


@router.get("/me", response_model=MeResponse)
async def get_current_user_info(current_user: dict = Depends(get_current_user_allow_password_change)):
    """Compte connecte, ses roles et ses permissions (utilises par la console)."""
    return MeResponse(
        username=current_user["username"],
        roles=current_user["roles"],
        permissions=current_user["permissions"],
        must_change_password=current_user["must_change_password"],
    )


@router.post("/password")
async def change_password(
    body: PasswordChange,
    current_user: dict = Depends(get_current_user_allow_password_change),
    session=Depends(get_session),
):
    """Change le mot de passe du compte connecte, puis revoque la session courante."""
    from sqlalchemy import text

    row = (await session.execute(
        text("SELECT password_hash FROM gateway_users WHERE username = :u"),
        {"u": current_user["username"]},
    )).first()
    if row is None or not verify_password(body.current_password, row.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mot de passe actuel incorrect")
    if body.new_password == body.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Le nouveau mot de passe doit etre different")
    check_password_policy(body.new_password)

    await UserService(session).set_password(current_user["username"], body.new_password, must_change=False)
    await revoke_token(session, current_user["jti"], current_user["username"], current_user["exp"])
    logger.info("Mot de passe change", username=current_user["username"])
    await AuditService(session).record(Category.AUTH, "password_changed", actor=current_user["username"])
    return {"status": "success", "message": "Mot de passe change, reconnectez-vous"}


@router.post("/logout")
async def logout(
    current_user: dict = Depends(get_current_user_allow_password_change),
    session=Depends(get_session),
):
    """Deconnexion : le jeton courant est revoque immediatement."""
    await revoke_token(session, current_user["jti"], current_user["username"], current_user["exp"])
    logger.info("Deconnexion", username=current_user["username"])
    await AuditService(session).record(Category.AUTH, "logout", actor=current_user["username"])
    return {"status": "success", "message": "Deconnecte"}


@router.get("/status", response_model=SystemStatusResponse)
async def get_system_status(
    current_user: dict = Depends(require_permission(Permission.SYSTEM_READ)),
    session=Depends(get_session)
):
    """Recupere le statut global du systeme."""
    audit_service = AuditService(session)

    # Recuperer l'etat du provisionnement depuis la table system_states
    # Si "false", le systeme est en arret d'urgence (aucune operation traitee)
    provisioning_enabled = await audit_service.get_system_state("provisioning_enabled", "true")
    metrics = await audit_service.get_metrics()

    # Verifier le statut Redis reel (ping)
    redis_health = await redis_client.health_check()
    redis_status = redis_health.get("status", "unknown")

    # Verifier LDAP reel - tente un bind LDAP pour confirmer la connexion
    ldap_status = "error"
    try:
        from app.connectors.ldap_connector import LDAPConnector
        ldap = LDAPConnector()
        if not await ldap.test_connection():
            raise RuntimeError("Échec du test de connexion ldap")
        ldap_status = "healthy"
    except Exception:
        pass  # En cas d'erreur, le statut reste "error"

    # Verifier MidPoint reel - appel REST /ws/rest/self avec auth basique
    midpoint_status = "error"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0, verify=settings.MIDPOINT_VERIFY_TLS) as client:
            resp = await client.get(
                f"{settings.MIDPOINT_URL}/ws/rest/self",
                auth=(settings.MIDPOINT_USER, settings.MIDPOINT_PASSWORD)
            )
            if resp.status_code in (200, 240):
                midpoint_status = "healthy"
    except Exception:
        pass  # MidPoint non joignable ou authentification echouee

    return SystemStatusResponse(
        provisioning_enabled=provisioning_enabled == "true",
        services_status={
            "database": "healthy",
            "redis": redis_status,
            "ldap": ldap_status,
            "midpoint": midpoint_status
        },
        pending_operations=metrics["operations"]["by_status"].get("IN_PROGRESS", 0)
        + metrics["operations"]["by_status"].get("APPROVED", 0),
        pending_approvals=metrics["workflows"]["pending"],
        last_reconciliation=None
    )


@router.post("/emergency-stop")
async def emergency_stop(
    current_user: dict = Depends(require_permission(Permission.SYSTEM_CONTROL)),
    session=Depends(get_session)
):
    """
    BOUTON ROUGE - Desactive immediatement le provisionnement.

    Toutes les operations en cours sont suspendues.
    Les nouvelles requetes sont rejetees.
    """
    audit_service = AuditService(session)

    await audit_service.set_system_state(
        key="provisioning_enabled",
        value="false",
        updated_by=current_user["username"]
    )

    await audit_service.log_config_change(
        action="emergency_stop",
        user=current_user,
        details={"reason": "Emergency stop activated"}
    )

    logger.warning(
        "EMERGENCY STOP ACTIVATED",
        user=current_user["username"]
    )

    return {
        "status": "stopped",
        "message": "Provisioning system disabled. All operations suspended."
    }


@router.post("/resume")
async def resume_provisioning(
    current_user: dict = Depends(require_permission(Permission.SYSTEM_CONTROL)),
    session=Depends(get_session)
):
    """Reactive le systeme de provisionnement."""
    audit_service = AuditService(session)

    await audit_service.set_system_state(
        key="provisioning_enabled",
        value="true",
        updated_by=current_user["username"]
    )

    await audit_service.log_config_change(
        action="resume_provisioning",
        user=current_user,
        details={"reason": "System resumed"}
    )

    logger.info(
        "Provisioning system resumed",
        user=current_user["username"]
    )

    return {"status": "active", "message": "Provisioning system re-enabled"}


@router.post("/audit/search")
async def search_audit_logs(
    request: AuditSearchRequest,
    current_user: dict = Depends(require_permission(Permission.AUDIT_READ)),
    session=Depends(get_session)
):
    """Recherche dans le journal : texte libre, categories, compte, operation, periode."""
    return await AuditService(session).search_logs(request)


@router.post("/audit/export")
async def export_audit_logs(
    request: AuditSearchRequest,
    current_user: dict = Depends(require_permission(Permission.AUDIT_READ)),
    session=Depends(get_session)
):
    """Exporte le journal filtre en CSV (AUD-04) ; l'export lui-meme est trace dans le journal."""
    from datetime import datetime, timezone

    from fastapi.responses import Response

    service = AuditService(session)
    content, count = await service.export_csv(request)
    filters = {k: v for k, v in request.model_dump(exclude={"limit", "offset"}, mode="json").items() if v}
    await service.record(Category.SYSTEM, "audit_exported", actor=current_user.get("username"),
                         details={"rows": count, "filters": filters})
    name = f"journal-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.csv"
    return Response(content=content.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "X-Exported-Rows": str(count)})


@router.get("/audit/recent")
async def get_recent_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    actor_type: Optional[str] = Query(default=None, pattern="^(human|ai-agent|system)$"),
    request_id: Optional[str] = Query(default=None, max_length=64),
    current_user: dict = Depends(require_permission(Permission.AUDIT_READ)),
    session=Depends(get_session)
):
    """Entrees recentes du journal, filtrables par type d'acteur ou identifiant de requete."""
    result = await AuditService(session).search(actor_type=actor_type, request_id=request_id, limit=limit)
    return result["results"]


@router.get("/audit/verify")
async def verify_audit_chain(
    current_user: dict = Depends(require_permission(Permission.AUDIT_READ)),
    session=Depends(get_session)
):
    """Verifie la chaine d'empreintes du journal (integrite, NF-10)."""
    return await AuditService(session).verify_chain()


@router.get("/config")
async def get_gateway_config(
    current_user: dict = Depends(require_permission(Permission.CONFIG_READ))
):
    """Recupere la configuration actuelle de la gateway (sans secrets)."""
    return {
        "midpoint_url": settings.MIDPOINT_URL,
        "ldap_host": settings.LDAP_HOST,
        "ldap_port": settings.LDAP_PORT,
        "odoo_url": settings.ODOO_URL,
        "keycloak_url": settings.KEYCLOAK_URL,
        "workflow_default_timeout": settings.WORKFLOW_DEFAULT_TIMEOUT_HOURS,
        "workflow_max_levels": settings.WORKFLOW_MAX_LEVELS
    }


@router.get("/connectors/status")
async def get_connectors_status(
    current_user: dict = Depends(require_permission(Permission.SYSTEM_READ)),
    session=Depends(get_session)
):
    """Verifie le statut de connexion de tous les connecteurs."""
    from app.connectors.ldap_connector import LDAPConnector
    from app.connectors.sql_connector import SQLConnector
    from app.connectors.odoo_connector import OdooConnector

    statuses = {}

    # Test LDAP
    try:
        ldap = LDAPConnector()
        if not await ldap.test_connection():
            raise RuntimeError("Échec du test de connexion ldap")
        statuses["ldap"] = {"status": "connected", "error": None}
    except Exception as e:
        statuses["ldap"] = {"status": "error", "error": str(e)}

    # Test SQL
    try:
        sql = SQLConnector()
        if not await sql.test_connection():
            raise RuntimeError("Échec du test de connexion sql")
        statuses["sql"] = {"status": "connected", "error": None}
    except Exception as e:
        statuses["sql"] = {"status": "error", "error": str(e)}

    # Test Odoo
    try:
        odoo = OdooConnector()
        if not await odoo.test_connection():
            raise RuntimeError("Échec du test de connexion odoo")
        statuses["odoo"] = {"status": "connected", "error": None}
    except Exception as e:
        statuses["odoo"] = {"status": "error", "error": str(e)}

    return statuses


@router.get("/metrics")
async def get_metrics(
    current_user: dict = Depends(require_permission(Permission.SYSTEM_READ)),
    session=Depends(get_session)
):
    """Recupere les metriques de la gateway."""
    audit_service = AuditService(session)

    return await audit_service.get_metrics()
