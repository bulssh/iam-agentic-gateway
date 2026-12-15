"""Audit en ajout seul : triggers, chaine d'empreintes, request_id, type d'acteur.

Necessite TEST_DATABASE_URL (base migree).
"""
import asyncio
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL non defini")


def run(coro):
    return asyncio.run(coro)


async def _sql(statement, params=None):
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(statement), params or {})
            return result.all() if result.returns_rows else None
    finally:
        await engine.dispose()


async def _verify():
    from app.services.audit_service import AuditService
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            return await AuditService(session).verify_chain()
    finally:
        await engine.dispose()


async def _record(**kwargs):
    from app.services.audit_service import AuditService, Category
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            return await AuditService(session).record(Category.SYSTEM, kwargs.pop("action", "test_event"), **kwargs)
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def client():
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
            await UserService(session).set_password("admin", "Admin-Audit-2026x", must_change=False)
            await UserService(session).create_user("lecteur", "lecteur@lab.local", "Password-2026x", ["auditor"],
                                                   must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    run(setup())
    app.dependency_overrides[get_session] = session_override
    yield TestClient(app)
    app.dependency_overrides.clear()
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def test_modification_et_suppression_refusees():
    entry_id = run(_record(actor="pytest", actor_type="system"))
    assert entry_id
    for statement in (
        "UPDATE audit_logs SET action = 'falsifie' WHERE id = CAST(:id AS uuid)",
        "DELETE FROM audit_logs WHERE id = CAST(:id AS uuid)",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(DBAPIError, match="ajout seul|append"):
            run(_sql(statement, {"id": entry_id}))
    assert run(_sql("SELECT action FROM audit_logs WHERE id = CAST(:id AS uuid)", {"id": entry_id}))[0][0] == "test_event"


def test_chaine_valide_puis_rupture_detectee():
    run(_record(actor="pytest", details={"b": 1, "a": ["é"]}))
    run(_record(actor="pytest", operation_id=str(uuid.uuid4())))
    result = run(_verify())
    assert result["valid"] and result["checked"] >= 2

    # Falsification par un super-utilisateur qui desactive le trigger : la chaine la revele.
    async def set_actor(seq, actor):
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_no_update_delete"))
                old = (await conn.execute(text("SELECT actor FROM audit_logs WHERE seq = :s"), {"s": seq})).scalar()
                await conn.execute(text("UPDATE audit_logs SET actor = :a WHERE seq = :s"), {"a": actor, "s": seq})
                await conn.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_logs_no_update_delete"))
                return old
        finally:
            await engine.dispose()

    seq = run(_sql("SELECT max(seq) FROM audit_logs WHERE entry_hash IS NOT NULL"))[0][0]
    try:
        original = run(set_actor(seq, "intrus"))
    except DBAPIError:
        pytest.skip("Role de test sans droit ALTER TABLE")
    try:
        broken = run(_verify())
        assert broken["valid"] is False and broken["broken_at_seq"] == seq
    finally:
        run(set_actor(seq, original))
    assert run(_verify())["valid"]


def test_type_acteur_controle():
    with pytest.raises(DBAPIError):
        run(_sql("INSERT INTO audit_logs (action, actor, actor_type) VALUES ('x', 'y', 'robot')"))


def test_connexion_tracee_avec_request_id(client):
    request_id = uuid.uuid4().hex
    r = client.post("/api/v1/admin/token", data={"username": "admin", "password": "mauvais"},
                    headers={"X-Request-ID": request_id})
    assert r.status_code == 401
    assert r.headers["X-Request-ID"] == request_id
    rows = run(_sql("SELECT action, actor, actor_type, event_type::text FROM audit_logs WHERE request_id = :r",
                    {"r": request_id}))
    assert rows == [("login_failed", "admin", "human", "AUTH")]

    r = client.post("/api/v1/admin/token", data={"username": "admin", "password": "Admin-Audit-2026x"})
    assert r.status_code == 200
    generated = r.headers["X-Request-ID"]
    assert run(_sql("SELECT action FROM audit_logs WHERE request_id = :r", {"r": generated})) == [("login",)]


def test_consultation_reservee_et_filtree(client):
    def token(user, password):
        return client.post("/api/v1/admin/token", data={"username": user, "password": password}).json()["access_token"]

    admin = {"Authorization": f"Bearer {token('admin', 'Admin-Audit-2026x')}"}
    r = client.post("/api/v1/users/", headers=admin, json={
        "username": "nouvel.ing", "email": "nouvel.ing@lab.local", "password": "Password-2026x",
        "roles": ["iam_engineer"],
    })
    assert r.status_code in (200, 201), r.text

    reader = {"Authorization": f"Bearer {token('lecteur', 'Password-2026x')}"}
    r = client.get("/api/v1/admin/audit/recent", headers=reader, params={"actor_type": "human", "limit": 50})
    assert r.status_code == 200, r.text
    logs = r.json()
    entries = logs if isinstance(logs, list) else logs.get("logs", logs.get("results", []))
    assert any(e["action"] == "user_created" and e["actor"] == "admin" for e in entries)
    assert all(e["actor_type"] == "human" for e in entries)

    r = client.post("/api/v1/admin/audit/search", headers=reader,
                    json={"query": "nouvel.ing", "event_types": ["AUTH"], "actor_type": "human"})
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["total"] >= 1 and all(e["event_type"] == "AUTH" for e in found["results"])

    r = client.get("/api/v1/admin/audit/verify", headers=reader)
    assert r.status_code == 200 and "valid" in r.json()



def test_arret_d_urgence_bloque_et_trace(client):
    token = client.post("/api/v1/admin/token", data={"username": "admin", "password": "Admin-Audit-2026x"})
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    assert client.post("/api/v1/admin/emergency-stop", headers=headers).status_code == 200
    try:
        assert client.get("/api/v1/admin/status", headers=headers).json()["provisioning_enabled"] is False
        r = client.post("/api/v1/provision/midpoint/users/bloque/roles/comptable", headers=headers)
        assert r.status_code == 503, r.text
    finally:
        assert client.post("/api/v1/admin/resume", headers=headers).status_code == 200
    actions = [row[0] for row in run(_sql(
        "SELECT action FROM audit_logs WHERE action IN ('emergency_stop', 'resume_provisioning') ORDER BY seq DESC LIMIT 2"
    ))]
    assert actions == ["resume_provisioning", "emergency_stop"]


def test_export_csv_pour_un_auditeur(client):
    import csv
    import io

    action = f"export_{uuid.uuid4().hex[:8]}"
    run(_record(action=action, actor="=HYPERLINK(\"x\")", account_id="paul.leroy"))
    tok = client.post("/api/v1/admin/token", data={"username": "lecteur", "password": "Password-2026x"}).json()
    reader = {"Authorization": f"Bearer {tok['access_token']}"}
    r = client.post("/api/v1/admin/audit/export", headers=reader, json={"query": action})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][:4] == ["seq", "created_at", "event_type", "action"] and "entry_hash" in rows[0]
    assert len(rows) == 2 and r.headers["X-Exported-Rows"] == "1"
    assert rows[1][rows[0].index("actor")].startswith("'=")  # pas de formule executable dans un tableur
    prev, digest = run(_sql("SELECT prev_hash, entry_hash FROM audit_logs WHERE action = :action",
                            {"action": action}))[0]
    assert rows[1][rows[0].index("entry_hash")] == digest and len(digest) == 64
    assert rows[1][rows[0].index("prev_hash")] == (prev or "")
    # l'export est lui-meme trace
    assert run(_sql("SELECT actor FROM audit_logs WHERE action = 'audit_exported' ORDER BY seq DESC LIMIT 1")) == [("lecteur",)]
    assert client.post("/api/v1/admin/audit/export", json={}).status_code == 401
