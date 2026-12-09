"""Scenarios de recette du cahier des charges (14.2) non couverts ailleurs : R11 et R12.

Correspondance complete scenario -> test : docs/recette.md.
"""
import asyncio
import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.qdrant_store import audit_text

DB_URL = os.environ.get("TEST_DATABASE_URL")


def run(coro):
    return asyncio.run(coro)


def at(hour, minute=0):
    # Heures de Paris en decembre (UTC+1)
    return datetime(2026, 12, 7, (hour - 1) % 24, minute, tzinfo=timezone.utc).isoformat()


JOURNAL = [
    {"action": "leaver_deleted", "actor": "j.morel", "account_id": "ancien.stagiaire", "created_at": at(2, 14)},
    {"action": "discrepancy_delete", "actor": "j.morel", "account_id": "svc-backup-old", "target_system": "ldap",
     "created_at": at(3, 2)},
    {"action": "leaver_deleted", "actor": "a.roux", "account_id": "marc.petit", "created_at": at(10, 30)},
    {"action": "login", "actor": "a.roux", "created_at": at(9, 0)},
    {"action": "login_failed", "actor": "intrus", "created_at": at(23, 40)},
    {"action": "approval_granted", "actor": "c.dupont", "account_id": "laura.petit", "created_at": at(14, 5)},
    {"action": "request_access_created", "actor": "a.roux", "account_id": "paul.leroy", "created_at": at(11, 0)},
    {"action": "risk_assessed", "actor": "ai-agent", "actor_type": "ai-agent", "account_id": "paul.leroy",
     "created_at": at(11, 1)},
    {"action": "user_roles_changed", "actor": "admin", "account_id": "ing", "created_at": at(16, 0)},
    {"action": "provision_success", "actor": "c.dupont", "account_id": "laura.petit", "created_at": at(14, 6)},
]


def test_texte_d_audit_en_francais_avec_le_moment():
    night = audit_text(JOURNAL[0])
    assert "suppression des comptes d'un depart" in night and "pendant la nuit" in night
    assert "pendant les heures de bureau" in audit_text(JOURNAL[2])
    assert "par j.morel" in night and "compte ancien.stagiaire" in night


@pytest.mark.skipif(os.environ.get("EMBEDDING_REAL_TEST") != "1", reason="modele reel : EMBEDDING_REAL_TEST=1 (CI)")
def test_r11_recherche_dans_l_audit_par_le_sens():
    """R11 : « suppressions la nuit » retrouve les suppressions nocturnes sans ces mots exacts."""
    from app.ai.embeddings import FastEmbedder, set_embedder
    from app.core.qdrant_store import qdrant_store

    set_embedder(FastEmbedder(cache_dir=os.path.expanduser(os.environ.get("EMBEDDING_CACHE_DIR", "/tmp/models"))))

    async def scenario():
        assert await qdrant_store.connect(location=":memory:")
        for i, entry in enumerate(JOURNAL):
            await qdrant_store.index_audit_log({**entry, "db_id": f"00000000-0000-0000-0000-{i:012d}"})
        return await qdrant_store.search_logs("suppressions de comptes faites la nuit", limit=3)

    try:
        hits = run(scenario())
    finally:
        set_embedder(None)
    top = [int(h["db_id"][-12:]) for h in hits]
    assert {0, 1} <= set(top), [h["summary"] for h in hits]


@pytest.fixture(scope="module")
def client():
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL non defini")
    from app.core import config
    from app.core.database import get_session
    from app.main import app
    from app.services.auth_service import ensure_bootstrap_admin
    from app.services.user_service import UserService

    engine = create_async_engine(DB_URL, poolclass=NullPool)

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def setup():
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE gateway_users, revoked_tokens CASCADE"))
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            for name, roles in (("lecteur", ["auditor"]), ("chef", ["manager"])):
                await UserService(session).create_user(name, f"{name}@lab.local", "Password-2026x", roles,
                                                       must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    run(setup())
    app.dependency_overrides[get_session] = session_override
    yield TestClient(app)
    app.dependency_overrides.clear()
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def test_r12_lecteur_refuse_sur_le_provisionnement(client):
    def token(user):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": "Password-2026x"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    for user in ("lecteur", "chef"):
        h = token(user)
        assert client.post("/api/v1/provision/midpoint/users/laura.petit/roles/tresorier", headers=h).status_code == 403
        assert client.delete("/api/v1/provision/midpoint/users/laura.petit/roles/comptable", headers=h).status_code == 403
        assert client.post("/api/v1/reconcile/start", headers=h, json={"target_systems": ["ldap"]}).status_code == 403
    lecteur = token("lecteur")
    assert client.post("/api/v1/requests/", headers=lecteur, json={
        "request_type": "access", "account_id": "laura.petit", "roles": ["tresorier"], "justification": "test",
    }).status_code == 403
    assert client.post("/api/v1/agent/copilot", headers=lecteur, json={"message": "test"}).status_code == 403
