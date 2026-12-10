"""NF-03 : la gateway reste utilisable quand Redis ou Qdrant tombe.

Deux situations sont simulees :
- service absent des le demarrage (connexion vers un port ferme) ;
- service qui tombe en cours de route (client qui leve ConnectionError a chaque appel).

Dans les deux cas, la connexion, l'etat du systeme, la creation d'une demande avec son
analyse de risque, l'approbation, l'ecriture et la recherche dans le journal d'audit
doivent fonctionner. Necessite TEST_DATABASE_URL (base migree).
"""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.ai import embeddings, risk
from app.core import config
from app.core.qdrant_store import qdrant_store
from app.core.redis_client import redis_client

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL non defini")


class FakeEmbedder:
    """Embedder minimal : evite de telecharger un modele pour ce test."""

    dim = 8

    async def embed(self, texts):
        return [[float(len(t) % 7 + i) for i in range(self.dim)] for t in texts]


class Down:
    """Client d'un service tombe : chaque appel echoue comme une connexion coupee."""

    def __getattr__(self, name):
        async def fail(*args, **kwargs):
            raise ConnectionError(f"{name} : connexion refusee")
        return fail


def run(coro):
    return asyncio.run(coro)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def fake_executor(operation):
    return {"fake": True}


@pytest.fixture(autouse=True)
def restore_clients():
    saved = (redis_client._redis, qdrant_store._client, embeddings._embedder)
    yield
    redis_client._redis, qdrant_store._client = saved[0], saved[1]
    embeddings.set_embedder(saved[2])


def test_connexion_impossible_au_demarrage(monkeypatch):
    """Ports fermes : connect() renvoie False sans lever d'exception, et le client reste vide."""
    embeddings.set_embedder(FakeEmbedder())
    monkeypatch.setattr(config.settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(config.settings, "QDRANT_HOST", "127.0.0.1")
    monkeypatch.setattr(config.settings, "QDRANT_PORT", 1)
    assert run(redis_client.connect()) is False and not redis_client.is_connected
    assert run(qdrant_store.connect()) is False and not qdrant_store.is_connected
    assert run(redis_client.health_check())["status"] != "healthy"
    assert run(qdrant_store.search("requests", "acces comptable")) == []
    assert run(qdrant_store.stats())["status"] == "disconnected"


@pytest.fixture(scope="module")
def env():
    from app.core.database import get_session
    from app.main import app
    from app.services import request_service
    from app.services.auth_service import ensure_bootstrap_admin
    from app.services.user_service import UserService

    engine = create_async_engine(DB_URL, poolclass=NullPool)

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def setup():
        async with engine.begin() as conn:
            await conn.execute(text(
                "TRUNCATE gateway_users, revoked_tokens, approval_decisions, workflow_instances, "
                "provisioning_operations, identity_entitlements, identities CASCADE"))
            await conn.execute(text(
                "INSERT INTO identities (username, first_name, last_name, department, job_title, status) "
                "VALUES ('nf.chef', 'Nadia', 'Chef', 'Finance', 'Responsable finance', 'active')"))
            await conn.execute(text(
                "INSERT INTO identities (username, first_name, last_name, department, job_title, status, manager_id) "
                "SELECT 'nf.depart', 'Noe', 'Depart', 'Finance', 'Comptable', 'active', id "
                "FROM identities WHERE username = 'nf.chef'"))
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Dispo-2026x", must_change=False)
            for name, roles in (("ing", ["iam_engineer"]), ("rh", ["hr"]), ("audit", ["auditor"])):
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles,
                                        must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    original_key = config.settings.LLM_API_KEY
    config.settings.LLM_API_KEY = ""  # pas de modele : l'analyse se fait sur les seules regles
    run(setup())
    original_executor = request_service.midpoint_executor
    request_service.midpoint_executor = fake_executor
    risk.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return r.json()["access_token"]

    yield client, token
    app.dependency_overrides.clear()
    request_service.midpoint_executor = original_executor
    risk.session_factory = None
    config.settings.LLM_API_KEY = original_key
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def test_redis_et_qdrant_tombes_en_cours_de_route(env):
    client, token = env
    embeddings.set_embedder(FakeEmbedder())
    redis_client._redis = Down()
    qdrant_store._client = Down()

    # Connexion a la console et etat du systeme : Redis signale en panne, rien ne casse.
    tokens = {u: token(u) for u in ("ing", "rh", "audit")}
    tokens["admin"] = token("admin", "Admin-Dispo-2026x")
    r = client.get("/api/v1/admin/status", headers=auth(tokens["admin"]))
    assert r.status_code == 200, r.text
    assert r.json()["services_status"]["redis"] != "healthy"

    # Demande de depart : creee, analysee (sans demandes similaires), approuvee, executee.
    r = client.post("/api/v1/requests/", headers=auth(tokens["ing"]),
                    json={"request_type": "leaver", "account_id": "nf.depart"})
    assert r.status_code == 201, r.text
    req = r.json()
    r = client.get(f"/api/v1/requests/{req['id']}/risk", headers=auth(tokens["audit"]))
    assert r.status_code == 200, r.text
    assert r.json()["score"] is not None
    r = client.post(f"/api/v1/workflow/instances/{req['workflow']['id']}/approve",
                    headers=auth(tokens["rh"]), json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SUCCESS"

    # Journal d'audit : ecrit en base malgre l'indexation impossible, recherche texte servie.
    r = client.post("/api/v1/admin/audit/search", headers=auth(tokens["audit"]),
                    json={"query": "nf.depart", "limit": 50})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["semantic_matches"] == []
    assert any(e.get("account_id") == "nf.depart" for e in data["results"])
    assert client.get("/api/v1/admin/audit/verify", headers=auth(tokens["audit"])).json()["valid"] is True
