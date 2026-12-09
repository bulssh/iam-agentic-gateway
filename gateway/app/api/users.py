"""Gestion des comptes de la console (reservee a l'administrateur).

Les roles attribuables sont ceux de la matrice RBAC, sauf ai_agent : le compte
de l'agent IA est un compte de service gere par la plateforme.
"""
import secrets
from typing import List, Optional

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from app.core.database import get_session
from app.core.rbac import (
    NON_INTERACTIVE_ROLES,
    ROLE_DESCRIPTIONS,
    ROLE_PERMISSIONS,
    APPROVAL_LEVEL_ROLES,
    Permission,
    Role,
)
from app.core.security import check_password_policy, get_current_user, require_permission
from app.services.audit_service import AuditService, Category
from app.services.user_service import UserService

router = APIRouter()
logger = structlog.get_logger()

# Domaines internes du lab (.local) acceptes : EmailStr les refuserait.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

ASSIGNABLE_ROLES = {r.value for r in Role if r not in NON_INTERACTIVE_ROLES}


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9._-]+$")
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    password: str
    full_name: Optional[str] = None
    roles: List[str] = Field(min_length=1)


class UserUpdate(BaseModel):
    email: Optional[str] = Field(default=None, max_length=255, pattern=EMAIL_PATTERN)
    full_name: Optional[str] = None
    is_active: Optional[bool] = None


class UserResponse(BaseModel):
    id: str
    username: str
    email: str
    full_name: Optional[str]
    role: str
    roles: List[str]
    is_active: bool
    must_change_password: bool = False
    created_at: Optional[str]
    last_login: Optional[str] = None
    locked_until: Optional[str] = None


class RoleInfo(BaseModel):
    name: str
    display_name: str
    description: str
    level: int
    category: str
    assignable: bool
    permissions: List[str]


def _validate_roles(roles: List[str]) -> List[str]:
    unknown = set(roles) - ASSIGNABLE_ROLES
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Roles non attribuables : {', '.join(sorted(unknown))}",
        )
    if not roles:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Au moins un role est requis")
    return sorted(set(roles))


async def _get_or_404(service: UserService, username: str) -> dict:
    user = await service.get_user_by_username(username)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable")
    return user


async def _ensure_not_last_admin(service: UserService, username: str) -> None:
    if await service.count_active_admins(excluding=username) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Impossible : ce compte est le dernier administrateur actif",
        )


@router.get("/roles", response_model=List[RoleInfo])
async def list_roles(_: dict = Depends(get_current_user)):
    """Roles de la matrice RBAC, avec leurs permissions."""
    levels = {role: level for level, role in APPROVAL_LEVEL_ROLES.items()}
    return [
        RoleInfo(
            name=role.value,
            display_name=ROLE_DESCRIPTIONS[role][0],
            description=ROLE_DESCRIPTIONS[role][1],
            level=levels.get(role, 0),
            category="approval" if role in levels and role != Role.ADMIN else "access",
            assignable=role.value in ASSIGNABLE_ROLES,
            permissions=sorted(p.value for p in ROLE_PERMISSIONS[role]),
        )
        for role in Role
    ]


@router.get("/", response_model=List[UserResponse])
async def list_users(
    _: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    return await UserService(session).list_all_users()


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    """Cree un compte. Le mot de passe fourni est provisoire : il devra etre change a la premiere connexion."""
    roles = _validate_roles(body.roles)
    check_password_policy(body.password)
    service = UserService(session)
    try:
        user = await service.create_user(
            username=body.username,
            email=body.email,
            password=body.password,
            roles=roles,
            full_name=body.full_name,
            must_change_password=True,
        )
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nom d'utilisateur ou email deja utilise")
    logger.info("Compte cree", username=body.username, roles=roles, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_created", actor=current_user["username"], severity="WARNING",
                                details={"user": body.username, **{"roles": roles}})
    return user


@router.get("/by-role/{role}", response_model=List[UserResponse])
async def users_by_role(
    role: Role,
    _: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    return await UserService(session).get_users_by_role(role.value)


@router.get("/{username}", response_model=UserResponse)
async def get_user(
    username: str,
    _: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    return await _get_or_404(UserService(session), username)


@router.put("/{username}/roles", response_model=UserResponse)
async def update_roles(
    username: str,
    roles: List[str] = Body(...),
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    roles = _validate_roles(roles)
    service = UserService(session)
    user = await _get_or_404(service, username)
    if Role.ADMIN.value in user["roles"] and Role.ADMIN.value not in roles:
        await _ensure_not_last_admin(service, username)
    updated = await service.update_user(username, roles=roles)
    logger.info("Roles modifies", username=username, roles=roles, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_roles_changed", actor=current_user["username"], severity="WARNING",
                                details={"user": username, **{"roles": roles}})
    return updated


@router.patch("/{username}", response_model=UserResponse)
async def update_user(
    username: str,
    body: UserUpdate,
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    service = UserService(session)
    user = await _get_or_404(service, username)
    if body.is_active is False:
        if username == current_user["username"]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Impossible de desactiver son propre compte")
        if Role.ADMIN.value in user["roles"]:
            await _ensure_not_last_admin(service, username)
    try:
        updated = await service.update_user(
            username, is_active=body.is_active, email=body.email, full_name=body.full_name
        )
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email deja utilise")
    logger.info("Compte modifie", username=username, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_updated", actor=current_user["username"], severity="WARNING",
                                details={"user": username, **body.model_dump(exclude_none=True)})
    return updated


@router.post("/{username}/reset-password")
async def reset_password(
    username: str,
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    """Genere un mot de passe provisoire (affiche une seule fois) et ferme les sessions du compte."""
    service = UserService(session)
    await _get_or_404(service, username)
    temporary = secrets.token_urlsafe(12) + "7"
    await service.set_password(username, temporary, must_change=True)
    logger.info("Mot de passe reinitialise", username=username, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_password_reset", actor=current_user["username"], severity="WARNING",
                                details={"user": username, **{}})
    return {"username": username, "temporary_password": temporary, "must_change_password": True}


@router.post("/{username}/revoke-sessions")
async def revoke_sessions(
    username: str,
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    """Ferme immediatement toutes les sessions ouvertes du compte (AUT-03)."""
    service = UserService(session)
    await _get_or_404(service, username)
    await service.revoke_all_sessions(username)
    logger.info("Sessions revoquees", username=username, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_sessions_revoked", actor=current_user["username"], severity="WARNING",
                                details={"user": username, **{}})
    return {"status": "success", "username": username}


@router.delete("/{username}")
async def deactivate_user(
    username: str,
    current_user: dict = Depends(require_permission(Permission.USERS_MANAGE)),
    session=Depends(get_session),
):
    """Desactive le compte (jamais de suppression : l'historique d'audit y fait reference)."""
    if username == current_user["username"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Impossible de desactiver son propre compte")
    service = UserService(session)
    user = await _get_or_404(service, username)
    if Role.ADMIN.value in user["roles"]:
        await _ensure_not_last_admin(service, username)
    await service.update_user(username, is_active=False)
    logger.info("Compte desactive", username=username, by=current_user["username"])
    await AuditService(session).record(Category.AUTH, "user_deactivated", actor=current_user["username"], severity="WARNING",
                                details={"user": username, **{}})
    return {"status": "success", "username": username}
