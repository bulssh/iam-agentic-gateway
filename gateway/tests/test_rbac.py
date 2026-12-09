"""Matrice RBAC (AUT-02) et protection de toutes les routes."""
import pytest
from fastapi.routing import APIRoute

from app.core.config import Settings, validate_secrets
from app.core.rbac import NON_INTERACTIVE_ROLES, ROLE_PERMISSIONS, Permission, Role, has_permission
from app.main import app

WRITE_PERMISSIONS = {
    Permission.SYSTEM_CONTROL, Permission.CONFIG_WRITE, Permission.USERS_MANAGE,
    Permission.IDENTITIES_WRITE, Permission.RECONCILE_RUN, Permission.WORKFLOW_APPROVE,
    Permission.WORKFLOW_ADMIN,
}

PUBLIC_ROUTES = {"/", "/health", "/api/v1/admin/token", "/api/v1/webhooks/health"}
WEBHOOK_ROUTES = {"/api/v1/webhooks/midpoint/user-change", "/api/v1/webhooks/midpoint/sync-all"}


def test_six_roles_du_cahier_des_charges():
    assert {r.value for r in Role} == {"admin", "iam_engineer", "manager", "hr", "auditor", "ai_agent"}
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_admin_a_tous_les_droits():
    assert ROLE_PERMISSIONS[Role.ADMIN] == frozenset(Permission)


def test_auditeur_en_lecture_seule():
    assert not ROLE_PERMISSIONS[Role.AUDITOR] & WRITE_PERMISSIONS
    assert Permission.AUDIT_READ in ROLE_PERMISSIONS[Role.AUDITOR]


def test_agent_ia_ne_peut_qu_ouvrir_des_workflows():
    perms = ROLE_PERMISSIONS[Role.AI_AGENT]
    assert not perms & WRITE_PERMISSIONS
    assert Permission.WORKFLOW_OPEN in perms
    assert Role.AI_AGENT in NON_INTERACTIVE_ROLES


def test_ingenieur_iam_sans_configuration():
    perms = ROLE_PERMISSIONS[Role.IAM_ENGINEER]
    assert Permission.IDENTITIES_WRITE in perms and Permission.RECONCILE_RUN in perms
    assert Permission.CONFIG_WRITE not in perms and Permission.USERS_MANAGE not in perms


@pytest.mark.parametrize("role", [Role.MANAGER, Role.HR])
def test_approbateurs(role):
    perms = ROLE_PERMISSIONS[role]
    assert Permission.WORKFLOW_APPROVE in perms
    assert not perms & {Permission.CONFIG_WRITE, Permission.IDENTITIES_WRITE, Permission.USERS_MANAGE}


def test_roles_inconnus_ignores():
    assert not has_permission(["operator", "viewer"], Permission.SYSTEM_READ)
    assert has_permission(["viewer", "auditor"], Permission.AUDIT_READ)


def _dependency_calls(dependant):
    for dep in dependant.dependencies:
        yield dep.call
        yield from _dependency_calls(dep)


def _iter_api_routes(routes, prefix=""):
    """Toutes les APIRoute, y compris celles des routeurs inclus (FastAPI >= 0.120 les imbrique)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        context = getattr(route, "include_context", None)
        if context is not None:
            yield from _iter_api_routes(context.included_router.routes, prefix + context.prefix)


SELF_SERVICE_ROUTES = {"/api/v1/admin/me", "/api/v1/admin/password", "/api/v1/admin/logout", "/api/v1/users/roles"}


def test_toutes_les_routes_sont_protegees():
    """Hors liste blanche, chaque route exige un jeton et une permission (ou le jeton de webhook)."""
    routes = list(_iter_api_routes(app.routes))
    assert len(routes) > 80  # garde-fou : le parcours voit bien les routeurs inclus
    unprotected = []
    for path, route in routes:
        if path in PUBLIC_ROUTES:
            continue
        names = {getattr(c, "__name__", "") for c in _dependency_calls(route.dependant)}
        if path in WEBHOOK_ROUTES:
            ok = "verify_webhook_token" in names
        elif path in SELF_SERVICE_ROUTES:
            ok = bool(names & {"get_current_user", "get_current_user_allow_password_change"})
        else:
            ok = "checker" in names
        if not ok:
            unprotected.append(f"{sorted(route.methods)} {path}")
    assert not unprotected, unprotected


@pytest.mark.parametrize("value", ["", "secret", "trop-court", "jwt-secret-change-in-production"])
def test_demarrage_refuse_sans_secret_solide(value):
    with pytest.raises(RuntimeError):
        validate_secrets(Settings(JWT_SECRET_KEY=value))


def test_demarrage_accepte_un_secret_solide():
    validate_secrets(Settings(JWT_SECRET_KEY="x" * 48))
