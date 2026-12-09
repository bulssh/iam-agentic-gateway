"""
API MidPoint : consultation du hub et gestion de secours des roles.

Toute creation, mobilite ou suppression de compte passe par le circuit
unique (POST /api/v1/requests) : il n'y a plus de provisionnement direct.
Restent ici la lecture de MidPoint (utilisateurs, projections, roles,
ressources, etat) et l'attribution ou le retrait d'un role en secours,
reserves aux administrateurs, traces dans l'audit et bloques pendant
l'arret d'urgence. La reconciliation signale ensuite tout ecart avec la
reference.
"""
import structlog
from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import settings
from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.audit_service import AuditService, Category
from app.services.midpoint_provision_service import get_midpoint_provision_service

router = APIRouter()
logger = structlog.get_logger()


async def _ensure_provisioning_enabled(session) -> None:
    if await AuditService(session).get_system_state("provisioning_enabled", "true") == "false":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provisionnement arrete (arret d'urgence)",
        )


@router.get("/midpoint/users")
async def list_midpoint_users(
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session)
):
    """List all users from MidPoint."""
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)
    users = await midpoint_service.list_users()

    return {"users": users, "count": len(users)}


@router.get("/midpoint/users/{account_id}")
async def get_midpoint_user(
    account_id: str,
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session)
):
    """Get a specific user from MidPoint with their shadow accounts."""
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)

    user = await midpoint_service.get_user(account_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User {account_id} not found in MidPoint"
        )

    # Get shadow accounts (projections to target systems)
    shadows = await midpoint_service.get_user_shadows(account_id)

    return {
        "user": user,
        "shadows": shadows,
        "provisioned_to": len(shadows)
    }


@router.get("/midpoint/roles")
async def list_midpoint_roles(
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session)
):
    """List all roles from MidPoint."""
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)
    roles = await midpoint_service.get_roles()

    return {"roles": roles, "count": len(roles)}


@router.post("/midpoint/users/{account_id}/roles/{role_name}")
async def assign_role_to_user(
    account_id: str,
    role_name: str,
    current_user: dict = Depends(require_permission(Permission.SYSTEM_CONTROL)),
    session=Depends(get_session)
):
    """Attribution de secours d'un role MidPoint (hors circuit, administrateurs)."""
    await _ensure_provisioning_enabled(session)
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)
    success = await midpoint_service.assign_role(account_id, role_name)

    if success:
        await AuditService(session).record(
            Category.PROVISION, "role_assigned_out_of_circuit", actor=current_user["username"], severity="WARNING",
            account_id=account_id, target_system="MIDPOINT", details={"role": role_name},
        )
        return {"success": True, "message": f"Role {role_name} assigned to {account_id}"}
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to assign role {role_name}"
        )


@router.delete("/midpoint/users/{account_id}/roles/{role_name}")
async def remove_role_from_user(
    account_id: str,
    role_name: str,
    current_user: dict = Depends(require_permission(Permission.SYSTEM_CONTROL)),
    session=Depends(get_session)
):
    """Retrait de secours d'un role MidPoint (hors circuit, administrateurs)."""
    await _ensure_provisioning_enabled(session)
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)
    success = await midpoint_service.remove_role(account_id, role_name)

    if success:
        await AuditService(session).record(
            Category.PROVISION, "role_removed_out_of_circuit", actor=current_user["username"], severity="WARNING",
            account_id=account_id, target_system="MIDPOINT", details={"role": role_name},
        )
        return {"success": True, "message": f"Role {role_name} removed from {account_id}"}
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to remove role {role_name}"
        )


@router.get("/midpoint/resources")
async def list_midpoint_resources(
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session)
):
    """List all configured Resources (target systems) in MidPoint."""
    if not settings.MIDPOINT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MidPoint is not enabled"
        )

    midpoint_service = await get_midpoint_provision_service(session)
    resources = await midpoint_service.get_resources()

    return {"resources": resources, "count": len(resources)}


@router.get("/midpoint/status")
async def midpoint_status(
    current_user: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session)
):
    """Check MidPoint connection status."""
    from app.connectors.midpoint_connector import MidPointConnector

    connector = MidPointConnector()
    connected = await connector.test_connection()
    await connector.close()

    return {
        "enabled": settings.MIDPOINT_ENABLED,
        "connected": connected,
        "url": settings.MIDPOINT_URL,
        "user": settings.MIDPOINT_USER
    }
