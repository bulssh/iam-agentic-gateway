"""Parcours d'authentification complet sur une vraie base PostgreSQL.

Necessite TEST_DATABASE_URL (base migree avec `alembic upgrade head`) ; sinon
les tests sont ignores. En CI, le service postgres de GitHub Actions est utilise.
"""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL non defini")

ADMIN_PASSWORD = "Bootstrap-Admin-2026"


@pytest.fixture(scope="module")
def client():
    from app.core import config
    from app.core.database import get_session
    from app.main import app
    from app.services.auth_service import ensure_bootstrap_admin

    # NullPool : chaque requete du TestClient tourne dans sa propre boucle asyncio.
    engine = create_async_engine(DB_URL, poolclass=NullPool)

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def reset_and_bootstrap():
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE gateway_users, revoked_tokens"))
        async with AsyncSession(engine) as session:
            return await ensure_bootstrap_admin(session)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ADMIN_PASSWORD
    assert asyncio.run(reset_and_bootstrap()) == "admin"
    app.dependency_overrides[get_session] = session_override
    yield TestClient(app)
    app.dependency_overrides.clear()
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def login(client, username, password):
    return client.post("/api/v1/admin/token", data={"username": username, "password": password})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def admin_token(client):
    r = login(client, "admin", ADMIN_PASSWORD)
    assert r.status_code == 200, r.text
    assert r.json()["must_change_password"] is True
    first = r.json()["access_token"]

    # Tant que le mot de passe initial n'est pas change, seules /me, /password et /logout repondent.
    assert client.get("/api/v1/users/", headers=auth(first)).json()["detail"] == "password_change_required"
    assert client.get("/api/v1/admin/me", headers=auth(first)).json()["must_change_password"] is True

    r = client.post("/api/v1/admin/password", headers=auth(first),
                    json={"current_password": ADMIN_PASSWORD, "new_password": "trop-court"})
    assert r.status_code == 422
    r = client.post("/api/v1/admin/password", headers=auth(first),
                    json={"current_password": ADMIN_PASSWORD, "new_password": "Nouveau-Admin-2026"})
    assert r.status_code == 200, r.text
    # Le changement de mot de passe ferme la session courante.
    assert client.get("/api/v1/admin/me", headers=auth(first)).status_code == 401

    r = login(client, "admin", "Nouveau-Admin-2026")
    assert r.status_code == 200 and r.json()["must_change_password"] is False
    return r.json()["access_token"]


def create_user(client, admin_token, username, roles, password="Provisoire-2026"):
    r = client.post("/api/v1/users/", headers=auth(admin_token), json={
        "username": username, "email": f"{username}@lab.local", "password": password, "roles": roles,
    })
    assert r.status_code == 201, r.text
    # Premier login : changement obligatoire
    t = login(client, username, password).json()["access_token"]
    new_password = password + "-ok1"
    assert client.post("/api/v1/admin/password", headers=auth(t),
                       json={"current_password": password, "new_password": new_password}).status_code == 200
    return login(client, username, new_password).json()["access_token"]


def test_mauvais_mot_de_passe(client):
    assert login(client, "admin", "faux").status_code == 401
    assert login(client, "inconnu", "faux").status_code == 401


def test_sans_jeton_refuse(client):
    assert client.get("/api/v1/admin/status").status_code == 401
    assert client.get("/api/v1/admin/me", headers=auth("pas-un-jeton")).status_code == 401


def test_me_expose_permissions(client, admin_token):
    me = client.get("/api/v1/admin/me", headers=auth(admin_token)).json()
    assert me["roles"] == ["admin"]
    assert "users:manage" in me["permissions"]


def test_auditeur_lecture_seule(client, admin_token):
    token = create_user(client, admin_token, "audit1", ["auditor"])
    me = client.get("/api/v1/admin/me", headers=auth(token)).json()
    assert "audit:read" in me["permissions"] and "config:write" not in me["permissions"]
    assert client.get("/api/v1/users/", headers=auth(token)).status_code == 403
    assert client.post("/api/v1/rules/", headers=auth(token), json={}).status_code == 403
    assert client.post("/api/v1/admin/emergency-stop", headers=auth(token)).status_code == 403


def test_role_agent_ia_non_attribuable(client, admin_token):
    r = client.post("/api/v1/users/", headers=auth(admin_token), json={
        "username": "robot", "email": "robot@lab.local", "password": "Provisoire-2026", "roles": ["ai_agent"],
    })
    assert r.status_code == 422


def test_deconnexion_revoque_le_jeton(client, admin_token):
    token = create_user(client, admin_token, "rh1", ["hr"])
    assert client.get("/api/v1/admin/me", headers=auth(token)).status_code == 200
    assert client.post("/api/v1/admin/logout", headers=auth(token)).status_code == 200
    assert client.get("/api/v1/admin/me", headers=auth(token)).status_code == 401


def test_desactivation_et_revocation_immediates(client, admin_token):
    token = create_user(client, admin_token, "mgr1", ["manager"])
    assert client.get("/api/v1/admin/me", headers=auth(token)).status_code == 200
    assert client.post("/api/v1/users/mgr1/revoke-sessions", headers=auth(admin_token)).status_code == 200
    assert client.get("/api/v1/admin/me", headers=auth(token)).status_code == 401

    token = login(client, "mgr1", "Provisoire-2026-ok1").json()["access_token"]
    assert client.delete("/api/v1/users/mgr1", headers=auth(admin_token)).status_code == 200
    assert client.get("/api/v1/admin/me", headers=auth(token)).status_code == 401
    assert login(client, "mgr1", "Provisoire-2026-ok1").status_code == 401


def test_dernier_admin_protege(client, admin_token):
    assert client.put("/api/v1/users/admin/roles", headers=auth(admin_token), json=["auditor"]).status_code == 409
    assert client.delete("/api/v1/users/admin", headers=auth(admin_token)).status_code == 409


def test_verrouillage_apres_echecs(client, admin_token):
    create_user(client, admin_token, "ing1", ["iam_engineer"])
    for _ in range(5):
        assert login(client, "ing1", "mauvais").status_code == 401
    # Meme le bon mot de passe est refuse pendant le verrouillage.
    assert login(client, "ing1", "Provisoire-2026-ok1").status_code == 401
