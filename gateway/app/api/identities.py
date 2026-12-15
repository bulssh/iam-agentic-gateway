"""Identites : miroir des identites MidPoint, avec leurs droits et leurs demandes."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app.core.database import get_session
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.audit_service import AuditService, Category
from app.services.identity_service import IdentityService

router = APIRouter()


@router.get("/")
async def list_identities(
    search: Optional[str] = Query(default=None, max_length=100),
    department: Optional[str] = Query(default=None, max_length=100),
    status: Optional[str] = Query(default=None, pattern="^(active|disabled|left|deleted)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session),
):
    return await IdentityService(session).list(search, department, status, limit, offset)


@router.get("/{username}")
async def get_identity(
    username: str,
    _: dict = Depends(require_permission(Permission.IDENTITIES_READ)),
    session=Depends(get_session),
):
    """Fiche d'une identite : attributs, droits par cible, demandes passees."""
    service = IdentityService(session)
    identity = await service.get(username)
    if identity is None:
        raise HTTPException(status_code=404, detail="Identite introuvable")
    identity["entitlements"] = await service.entitlements(username)
    result = await session.execute(
        text("""
            SELECT id, request_type, status, requested_by, created_at FROM provisioning_operations
            WHERE account_id = :u AND request_type IS NOT NULL ORDER BY created_at DESC LIMIT 50
        """),
        {"u": username},
    )
    identity["requests"] = [
        {"id": str(r.id), "request_type": r.request_type, "status": r.status, "requested_by": r.requested_by,
         "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in result
    ]
    return identity


@router.post("/sync")
async def sync_from_midpoint(
    current_user: dict = Depends(require_permission(Permission.RECONCILE_RUN)),
    session=Depends(get_session),
):
    """Relit les utilisateurs MidPoint et met le miroir a jour (MidPoint n'est pas modifie)."""
    from app.services.midpoint_client import MidPointClient

    client = MidPointClient()
    try:
        if not await client.test_connection():
            raise HTTPException(status_code=503, detail="MidPoint injoignable")
        accounts = await client.get_all_accounts()
    finally:
        await client.close()
    stats = await IdentityService(session).sync_from_midpoint(accounts)
    await AuditService(session).record(Category.RECONCILIATION, "identities_synced", actor=current_user["username"],
                                target_system="MIDPOINT", details=stats)
    return stats
