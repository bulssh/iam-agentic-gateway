"""Circuit d'approbation unique, de la demande a l'execution, sur PostgreSQL.

MidPoint est remplace par un executeur factice : on verifie que rien n'est
execute avant la derniere approbation, et que l'echec d'execution est relancable.
Necessite TEST_DATABASE_URL (base migree).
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

EXECUTED = []
FAIL_NEXT = []


async def fake_executor(operation):
    from app.services.request_service import ExecutionRolledBack, MidPointUnavailable

    if FAIL_NEXT:
        kind = FAIL_NEXT.pop()
        if kind == "deferred":
            raise MidPointUnavailable("connexion refusee")
        if kind == "rollback":
            raise ExecutionRolledBack("intranet : accès refusé", ["odoo : suppression du compte"],
                                      ["MidPoint : retrait du rôle employe"])
        raise RuntimeError("MidPoint injoignable")
    EXECUTED.append((operation["request_type"], operation["account_id"]))
    return {"fake": True}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def env():
    from app.core import config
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
                "provisioning_operations, identity_entitlements, identities, business_roles CASCADE"
            ))
            await conn.execute(text("""
                INSERT INTO business_roles (name, entitlements) VALUES
                    ('comptable', '["odoo:account.move.write", "ldap:grp-compta"]'),
                    ('tresorier', '["odoo:account.payment.approve"]')
            """))
            await conn.execute(text("""
                INSERT INTO identities (username, first_name, last_name, department, job_title, status) VALUES
                    ('mgr', 'Marc', 'Gerant', 'Finance', 'Responsable finance', 'active'),
                    ('mgr2', 'Mona', 'Autre', 'Ventes', 'Responsable ventes', 'active')
            """))
            await conn.execute(text("""
                INSERT INTO identities (username, first_name, last_name, department, job_title, status, manager_id)
                SELECT u, 'Prenom', initcap(u), 'Finance', 'Comptable', 'active', (SELECT id FROM identities WHERE username = 'mgr')
                FROM unnest(ARRAY['paul.martin', 'jean.petit', 'luc.roux', 'anne.morel', 'zoe.blanc', 'eve.mobile', 'tom.report', 'ines.annul']) AS u
            """))
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Workflow-2026", must_change=False)
            for name, roles in [("ing", ["iam_engineer"]), ("mgr", ["manager"]), ("mgr2", ["manager"]), ("rh", ["hr"]),
                                ("rh2", ["hr"]), ("audit", ["auditor"])]:
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles, must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    asyncio.run(setup())
    original = request_service.midpoint_executor
    request_service.midpoint_executor = fake_executor
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(username):
        password = "Admin-Workflow-2026" if username == "admin" else "Password-2026x"
        r = client.post("/api/v1/admin/token", data={"username": username, "password": password})
        assert r.status_code == 200, r.text
        return r.json()["access_token"]

    tokens = {u: token(u) for u in ("admin", "ing", "mgr", "mgr2", "rh", "rh2", "audit")}
    yield client, tokens
    app.dependency_overrides.clear()
    request_service.midpoint_executor = original
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


JOINER = {
    "request_type": "joiner", "first_name": "Élodie", "last_name": "Durand",
    "department": "Finance", "job_title": "Comptable", "roles": ["comptable"], "manager": "mgr",
}


def test_arrivee_de_bout_en_bout(env):
    client, t = env
    EXECUTED.clear()
    r = client.post("/api/v1/requests/", headers=auth(t["rh"]), json=JOINER)
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["account_id"] == "elodie.durand"
    assert req["status"] == "AWAITING_APPROVAL"
    wf = req["workflow"]
    assert wf["current_level_role"] == "manager" and wf["total_levels"] == 2

    # Le RH n'est pas au niveau 1 ; l'auditeur n'approuve jamais.
    assert all(i["id"] != wf["id"] for i in client.get("/api/v1/workflow/approvals", headers=auth(t["rh2"])).json())
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["rh2"]), json={}).status_code == 403
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["audit"]), json={}).status_code == 403

    # Niveau 1 : seul le manager de la personne (pas un autre manager)
    assert all(i["id"] != wf["id"] for i in client.get("/api/v1/workflow/approvals", headers=auth(t["mgr2"])).json())
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["mgr2"]), json={}).status_code == 403
    assert any(i["id"] == wf["id"] for i in client.get("/api/v1/workflow/approvals", headers=auth(t["mgr"])).json())
    r = client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["mgr"]), json={"comments": "OK"})
    assert r.status_code == 200, r.text
    assert r.json()["workflow"]["current_level_role"] == "hr"
    assert EXECUTED == []  # rien d'execute avant la derniere approbation

    # Le demandeur (rh) ne valide pas sa propre demande, meme s'il a le role du niveau.
    r = client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["rh"]), json={})
    assert r.status_code == 403 and "propre demande" in r.json()["detail"]

    # Niveau 2 : un autre RH, puis execution
    r = client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["rh2"]), json={})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "SUCCESS" and done["workflow"]["status"] == "approved"
    assert [d["approver"] for d in done["decisions"]] == ["mgr", "rh2"]
    assert EXECUTED == [("joiner", "elodie.durand")]

    # Le miroir des identites reflete l'arrivee, avec les droits du role metier.
    ident = client.get("/api/v1/identities/elodie.durand", headers=auth(t["audit"])).json()
    assert ident["status"] == "active" and ident["manager"] == "mgr" and ident["department"] == "Finance"
    assert {e["entitlement"] for e in ident["entitlements"]} == {"account.move.write", "grp-compta"}
    # Une deuxieme arrivee avec le meme identifiant explicite est refusee ; un homonyme sans
    # identifiant impose recoit un identifiant rendu unique par les regles d'attributs.
    assert client.post("/api/v1/requests/", headers=auth(t["rh"]),
                       json={**JOINER, "account_id": "elodie.durand"}).status_code == 409
    twin = client.post("/api/v1/requests/", headers=auth(t["rh"]), json=JOINER)
    assert twin.status_code == 201 and twin.json()["account_id"] == "elodie.durand2"
    client.post(f"/api/v1/workflow/instances/{twin.json()['workflow']['id']}/cancel", headers=auth(t["rh"]))

    # Une demande close ne se decide plus.
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["admin"]), json={}).status_code == 409


def test_refus_motive_obligatoire(env):
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "access", "account_id": "paul.martin", "roles": ["tresorier"],
        "justification": "Remplacement pendant les conges",
    })
    assert r.status_code == 201, r.text
    wf_id = r.json()["workflow"]["id"]
    assert client.post(f"/api/v1/workflow/instances/{wf_id}/reject", headers=auth(t["mgr"]), json={}).status_code == 422
    r = client.post(f"/api/v1/workflow/instances/{wf_id}/reject", headers=auth(t["mgr"]), json={"comments": "Hors perimetre"})
    assert r.status_code == 200
    assert r.json()["status"] == "REJECTED" and r.json()["workflow"]["status"] == "rejected"


def test_validation_par_type(env):
    client, t = env
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "joiner"}).status_code == 422
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "access", "account_id": "paul.martin", "roles": ["x"]}).status_code == 422  # sans justification
    assert client.post("/api/v1/requests/", headers=auth(t["audit"]), json=JOINER).status_code == 403
    # Contre le miroir : identite inconnue, role metier inconnu, manager inconnu
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "leaver", "account_id": "inconnu"}).status_code == 404
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "access", "account_id": "paul.martin", "roles": ["root"], "justification": "test"}).status_code == 422
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        **JOINER, "first_name": "Autre", "manager": "personne"}).status_code == 422


def test_une_seule_demande_en_attente_par_compte(env):
    client, t = env
    leaver = {"request_type": "leaver", "account_id": "jean.petit"}
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json=leaver).status_code == 201
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json=leaver).status_code == 409


def test_annulation_par_le_demandeur_seulement(env):
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "luc.roux"})
    wf_id = r.json()["workflow"]["id"]
    assert client.post(f"/api/v1/workflow/instances/{wf_id}/cancel", headers=auth(t["mgr"])).status_code == 403
    r = client.post(f"/api/v1/workflow/instances/{wf_id}/cancel", headers=auth(t["ing"]))
    assert r.status_code == 200 and r.json()["workflow"]["status"] == "cancelled"


def test_echec_d_execution_puis_relance(env):
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "anne.morel"})
    req = r.json()
    FAIL_NEXT.append(True)
    r = client.post(f"/api/v1/workflow/instances/{req['workflow']['id']}/approve", headers=auth(t["rh"]), json={})
    assert r.json()["status"] == "FAILED" and "MidPoint" in r.json()["error_message"]
    assert client.post(f"/api/v1/requests/{req['id']}/execute", headers=auth(t["mgr"])).status_code == 403
    r = client.post(f"/api/v1/requests/{req['id']}/execute", headers=auth(t["ing"]))
    assert r.status_code == 200 and r.json()["status"] == "SUCCESS"


def test_midpoint_injoignable_execution_reportee_puis_relancee(env):
    """PRV-06 : la demande approuvee reste APPROVED (rien d'ecrit) et sera executee au retour de MidPoint."""
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "tom.report"})
    req = r.json()
    FAIL_NEXT.append("deferred")
    r = client.post(f"/api/v1/workflow/instances/{req['workflow']['id']}/approve", headers=auth(t["rh"]), json={})
    body = r.json()
    assert body["status"] == "APPROVED" and body["workflow"]["status"] == "approved"
    assert body["error_message"].startswith("MidPoint injoignable : execution reportee")
    r = client.post(f"/api/v1/requests/{req['id']}/execute", headers=auth(t["ing"]))
    assert r.json()["status"] == "SUCCESS" and r.json()["error_message"] is None


def test_echec_d_une_cible_etapes_annulees(env):
    """PRV-05 : statut ROLLED_BACK, etapes annulees listees, demande relancable."""
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "ines.annul"})
    req = r.json()
    FAIL_NEXT.append("rollback")
    r = client.post(f"/api/v1/workflow/instances/{req['workflow']['id']}/approve", headers=auth(t["rh"]), json={})
    body = r.json()
    assert body["status"] == "ROLLED_BACK"
    assert body["error_message"] == (
        "Échec du provisionnement : intranet : accès refusé. "
        "Annulations réussies : odoo : suppression du compte. "
        "Annulations échouées : MidPoint : retrait du rôle employe."
    )
    r = client.post(f"/api/v1/requests/{req['id']}/execute", headers=auth(t["ing"]))
    assert r.json()["status"] == "SUCCESS"


def test_circuit_modifiable_par_l_admin_seulement(env):
    client, t = env
    levels = {"levels": [{"role": "manager", "name": "Manager"}, {"role": "admin", "name": "Securite"}]}
    assert client.put("/api/v1/workflow/configs/access", headers=auth(t["ing"]), json=levels).status_code == 403
    assert client.put("/api/v1/workflow/configs/access", headers=auth(t["admin"]), json=levels).status_code == 200
    bad = {"levels": [{"role": "ai_agent"}]}
    assert client.put("/api/v1/workflow/configs/access", headers=auth(t["admin"]), json=bad).status_code == 422
    configs = {c["request_type"]: c for c in client.get("/api/v1/workflow/configs", headers=auth(t["audit"])).json()}
    assert [lvl["role"] for lvl in configs["access"]["levels"]] == ["manager", "admin"]


def test_expiration_sans_approbation_implicite(env):
    client, t = env
    from app.services.request_service import RequestService

    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "zoe.blanc"})
    req = r.json()

    async def expire():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        async with AsyncSession(engine) as session:
            await session.execute(
                text("UPDATE workflow_instances SET expires_at = now() - interval '1 hour' WHERE id = CAST(:id AS uuid)"),
                {"id": req["workflow"]["id"]},
            )
            await session.commit()
            return await RequestService(session).expire_overdue()

    assert req["id"] in asyncio.run(expire())
    r = client.get(f"/api/v1/requests/{req['id']}", headers=auth(t["audit"]))
    assert r.json()["status"] == "REJECTED" and r.json()["workflow"]["status"] == "expired"


def test_depart_desactive_puis_supprime_apres_conservation(env):
    client, t = env
    from app.services.request_service import purge_leavers

    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"request_type": "leaver", "account_id": "luc.roux"})
    assert r.status_code == 201, r.text  # l'annulation precedente libere le compte
    r = client.post(f"/api/v1/workflow/instances/{r.json()['workflow']['id']}/approve", headers=auth(t["rh"]), json={})
    assert r.json()["status"] == "SUCCESS"
    ident = client.get("/api/v1/identities/luc.roux", headers=auth(t["audit"])).json()
    assert ident["status"] == "disabled" and ident["delete_after"]
    assert client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "access", "account_id": "luc.roux", "roles": ["tresorier"], "justification": "x"}).status_code == 409

    deleted = []

    async def fake_deleter(username):
        deleted.append(username)

    async def purge():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        async with AsyncSession(engine) as session:
            await session.execute(text(
                "UPDATE identities SET attributes = jsonb_build_object('delete_after', '2000-01-01') WHERE username = 'luc.roux'"
            ))
            await session.commit()
            return await purge_leavers(session, deleter=fake_deleter)

    assert asyncio.run(purge()) == ["luc.roux"] and deleted == ["luc.roux"]
    ident = client.get("/api/v1/identities/luc.roux", headers=auth(t["audit"])).json()
    assert ident["status"] == "deleted" and ident["entitlements"] == []


@pytest.mark.parametrize("status", ["left", "disabled"])
def test_depart_repris_retire_tous_les_droits(env, status):
    from datetime import datetime, timezone

    from app.ai.monitoring import detect_leavers

    client, t = env
    account = f"depart.{status}"

    async def find_departure(seed=False):
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        try:
            async with AsyncSession(engine) as session:
                if seed:
                    await session.execute(text("""
                        INSERT INTO identities (username, employee_id, department, status, manager_id)
                        VALUES (:u, :u, 'Finance', :status, (SELECT id FROM identities WHERE username = 'mgr'))
                    """), {"u": account, "status": status})
                    await session.execute(text("""
                        INSERT INTO identity_entitlements
                            (identity_id, target_system, account_name, entitlement, source, business_role_id)
                        SELECT i.id, 'odoo', i.username, 'account.move.write', 'role', b.id
                        FROM identities i CROSS JOIN business_roles b WHERE i.username = :u AND b.name = 'comptable'
                        UNION ALL
                        SELECT id, 'ldap', username, 'grp-compta', 'request', NULL FROM identities WHERE username = :u
                    """), {"u": account})
                    await session.commit()
                findings = await detect_leavers(session, datetime.now(timezone.utc))
                return [f for f in findings if f["details"]["username"] == account]
        finally:
            await engine.dispose()

    before, = asyncio.run(find_departure(seed=True))
    assert before["details"]["entitlements"] == 2

    for attributes in ({"request_type": "mover", "department": "Ventes"},
                       {"request_type": "access", "roles": ["tresorier"], "justification": "Test"}):
        refused = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={"account_id": account, **attributes})
        assert refused.status_code == 409, refused.text

    opened = client.post("/api/v1/requests/", headers=auth(t["ing"]), json=before["proposed_action"]["request"])
    assert opened.status_code == 201, opened.text
    workflow = opened.json()["workflow"]["id"]
    approved = client.post(f"/api/v1/workflow/instances/{workflow}/approve", headers=auth(t["rh"]), json={})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "SUCCESS"
    identity = client.get(f"/api/v1/identities/{account}", headers=auth(t["audit"])).json()
    assert identity["status"] == "disabled" and identity["entitlements"] == []
    assert asyncio.run(find_departure()) == []


def test_mutation_decidee_par_le_manager_actuel(env):
    client, t = env
    r = client.post("/api/v1/requests/", headers=auth(t["ing"]), json={
        "request_type": "mover", "account_id": "eve.mobile", "department": "Ventes", "job_title": "Commerciale",
        "manager": "mgr2", "roles": ["tresorier"],
    })
    assert r.status_code == 201, r.text
    wf = r.json()["workflow"]
    assert wf["request_data"]["manager"] == "mgr" and wf["request_data"]["new_manager"] == "mgr2"
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["mgr2"]), json={}).status_code == 403
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["mgr"]), json={}).status_code == 200
    assert client.post(f"/api/v1/workflow/instances/{wf['id']}/approve", headers=auth(t["rh"]), json={}).json()["status"] == "SUCCESS"
    ident = client.get("/api/v1/identities/eve.mobile", headers=auth(t["audit"])).json()
    assert (ident["department"], ident["manager"]) == ("Ventes", "mgr2")
    assert {e["entitlement"] for e in ident["entitlements"]} == {"account.payment.approve"}


def test_synchronisation_depuis_midpoint(env):
    from app.services.identity_service import IdentityService

    async def sync():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        async with AsyncSession(engine) as session:
            return await IdentityService(session).sync_from_midpoint([
                {"id": "oid-1", "name": "paul.martin", "title": "Chef comptable", "active": True},
                {"id": "oid-2", "name": "nouveau.venu", "firstname": "Nouveau", "lastname": "Venu", "active": False},
            ])

    stats = asyncio.run(sync())
    assert stats["created"] == 1 and stats["updated"] == 1

