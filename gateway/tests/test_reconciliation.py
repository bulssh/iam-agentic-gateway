"""Reconciliation persistee : la reference (jeu synthetique) face a l'instantane des cibles.

Objectif O3 : 100 % des ecarts plantes sont trouves, sans faux positif.
Necessite TEST_DATABASE_URL (base migree).
"""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.services.reconciliation_service import ActualAccount, ExpectedAccount, compare

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "datasets" / "synthetic"


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_instantane_a_jour():
    built = _load_script("build_target_snapshot").build(DATA)
    assert built == json.loads((DATA / "target_accounts.json").read_text())


# --- Comparaison pure ---------------------------------------------------------

def test_comparaison_types_d_ecarts():
    expected = [
        ExpectedAccount("1", "ok", "ok", "active", "ok@x.fr", {"ldap:a"}),
        ExpectedAccount("2", "absent", "absent", "active", None, {"ldap:a"}),
        ExpectedAccount("3", "parti", "parti", "deleted", None, {"ldap:a"}),
        ExpectedAccount("4", "droits", "droits", "active", "d@x.fr", {"ldap:a", "ldap:b"}),
    ]
    actual = [
        ActualAccount("OK", True, "ok@x.fr", {"ldap:a"}),
        ActualAccount("parti", True, None, {"ldap:a"}),
        ActualAccount("droits", True, "autre@x.fr", {"ldap:a", "ldap:admin"}),
        ActualAccount("inconnu", True, None, {"ldap:admin"}),
        ActualAccount("desactive", True, None, None),
    ]
    known = {"desactive": {"identity_id": "5", "username": "desactive", "status": "disabled"}}
    found = {(d["discrepancy_type"], d["account_name"]) for d in compare("ldap", expected, actual, known)}
    assert found == {
        ("missing_account", "absent"), ("leaver_still_active", "parti"), ("excess_entitlement", "droits"),
        ("missing_entitlement", "droits"), ("attribute_mismatch", "droits"), ("orphan_account", "inconnu"),
        ("disabled_still_active", "desactive"),
    }
    ordered = compare("ldap", expected, actual, known)
    assert ordered[0]["severity"] == "critical"


def test_compte_desactive_cote_cible_n_est_pas_un_ecart():
    expected = [ExpectedAccount("3", "parti", "parti", "deleted", None, {"ldap:a"})]
    assert compare("ldap", expected, [ActualAccount("parti", False)], {}) == []


def test_recreation_ldap_reprend_les_groupes_apres_un_echec(monkeypatch):
    from ldap3 import Connection, MOCK_SYNC, Server
    from app.connectors.connector_factory import ConnectorFactory
    from app.connectors.ldap_connector import LDAPConnector
    from app.services.reconciliation_service import connector_resolver

    monkeypatch.setattr("app.services.reconciliation_service.require_writes", AsyncMock())
    connector = LDAPConnector()
    conn = Connection(Server("ldap.test"), client_strategy=MOCK_SYNC)
    conn.bind()
    monkeypatch.setattr(conn, "unbind", lambda: None)
    monkeypatch.setattr(connector, "_get_connection", lambda: conn)
    monkeypatch.setitem(ConnectorFactory._connectors, "LDAP", connector)

    def add_group(name):
        conn.strategy.add_entry(f"cn={name},{connector.groups_ou}", {
            "objectClass": "groupOfNames", "cn": name, "member": f"cn=admin,{connector.base_dn}",
        })

    add_group("grp-employes")
    account = ExpectedAccount(
        "4", "lea.fontaine", "lea.fontaine", "active", "lea@example.fr",
        {"grp-employes", "ldap:grp-employes", "ldap:grp-finance", "odoo:comptable"},
    )
    discrepancy, = compare("ldap", [account], [], {})

    with pytest.raises(Exception, match="Failed to add to group"):
        asyncio.run(connector_resolver("create", discrepancy))
    assert asyncio.run(connector.get_groups(account.account_name)) == ["grp-employes"]

    add_group("grp-finance")
    result = asyncio.run(connector_resolver("create", discrepancy))
    assert result["groups"] == ["grp-employes", "grp-finance"]
    assert set(asyncio.run(connector.get_groups(account.account_name))) == set(result["groups"])
    assert asyncio.run(connector.get_account(account.account_name))["mail"] == account.email


@pytest.mark.parametrize("status", ["active", "disabled"])
def test_resolution_ldap_utilise_la_reference_actuelle(monkeypatch, status):
    from app.services import reconciliation_service as reconciliation
    from app.services.workflow_engine import WorkflowError

    service = reconciliation.ReconciliationService(AsyncMock())
    account = ExpectedAccount("4", "lea", "lea", status, "lea@example.fr", {"grp-employes"})
    discrepancy, = compare("ldap", [
        ExpectedAccount("4", "lea", "lea", "active", None, {"grp-finance"}),
    ], [], {})
    discrepancy.update(source="live", status="open", allowed_actions=["create"])
    service.get_discrepancy = AsyncMock(return_value=discrepancy)
    service._reference = AsyncMock(return_value=([account], {}))
    monkeypatch.setattr(reconciliation.AuditService, "get_system_state", AsyncMock(return_value="true"))
    monkeypatch.setattr(reconciliation.AuditService, "record", AsyncMock())
    resolver = AsyncMock()
    monkeypatch.setattr(reconciliation, "resolver", resolver)

    if status == "disabled":
        with pytest.raises(WorkflowError, match="plus attendu"):
            asyncio.run(service.resolve("1", "create", "admin"))
        resolver.assert_not_awaited()
    else:
        asyncio.run(service.resolve("1", "create", "admin"))
        assert resolver.await_args.args[1]["expected"] == {
            "email": "lea@example.fr", "entitlements": ["grp-employes"],
        }


# --- De bout en bout sur PostgreSQL ------------------------------------------

@pytest.fixture(scope="module")
def env():
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL non defini")
    from app.core import config
    from app.core.database import get_session
    from app.main import app
    from app.services import reconciliation_service
    from app.services.auth_service import ensure_bootstrap_admin
    from app.services.user_service import UserService

    engine = create_async_engine(DB_URL, poolclass=NullPool)

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def setup():
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM system_states WHERE key = 'demo_dataset_sha256'"))
            await conn.execute(text("TRUNCATE identities, business_roles, sod_rules, provisioning_operations, "
                                    "gateway_users, revoked_tokens, reconciliation_jobs CASCADE"))
        await _load_script("load_synthetic_data").run(DATA, DB_URL, reset=False)
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Recon-2026x", must_change=False)
            await users.create_user("ing", "ing@lab.local", "Password-2026x", ["iam_engineer"],
                                    must_change_password=False)
            await users.create_user("lecteur", "lecteur@lab.local", "Password-2026x", ["auditor"],
                                    must_change_password=False)

    calls = []

    async def fake_resolver(action, discrepancy):
        calls.append((action, discrepancy["target_system"], discrepancy["account_name"]))
        return {"fake": True}

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    asyncio.run(setup())
    original = reconciliation_service.resolver
    reconciliation_service.resolver = fake_resolver
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return r.json()["access_token"]

    tokens = {"admin": token("admin", "Admin-Recon-2026x"), "ing": token("ing"), "lecteur": token("lecteur")}
    yield client, tokens, calls
    app.dependency_overrides.clear()
    reconciliation_service.resolver = original
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


@pytest.fixture(scope="module")
def run(env):
    client, t, _ = env
    snapshot = json.loads((DATA / "target_accounts.json").read_text())
    planted = snapshot.pop("_planted")
    from app.services.reconciliation_service import snapshot_source

    # Les tests de résolution utilisent une collecte directe doublée, sans cible externe.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.api.reconcile.live_source", snapshot_source(snapshot))
        r = client.post("/api/v1/reconcile/start", headers=auth(t["ing"]),
                        json={"target_systems": ["ldap", "odoo", "intranet", "keycloak"]})
    assert r.status_code == 200, r.text
    return r.json(), planted


def test_tous_les_ecarts_plantes_trouves_sans_faux_positif(env, run):
    client, t, _ = env
    job, planted = run
    assert job["status"] == "completed" and job["errors"] == []
    r = client.get("/api/v1/reconcile/discrepancies", headers=auth(t["lecteur"]), params={"job_id": job["id"]})
    assert r.status_code == 200
    found = {(d["discrepancy_type"], d["target_system"], d["account_name"]) for d in r.json()}
    expected = {(p["type"], p["system"], p["account_name"]) for p in planted}
    assert found == expected
    assert job["stats"]["total"] == len(planted)
    assert job["stats"]["by_severity"]["critical"] == sum(p["type"] == "leaver_still_active" for p in planted)


def test_resolution_et_garde_fous(env, run):
    client, t, calls = env
    job, _ = run

    def first(kind, system=None):
        params = {"job_id": job["id"], "status": "open"}
        rows = client.get("/api/v1/reconcile/discrepancies", headers=auth(t["ing"]), params=params).json()
        return next(d for d in rows if d["discrepancy_type"] == kind and (system is None or d["target_system"] == system))

    orphan = first("orphan_account", "ldap")
    url = f"/api/v1/reconcile/discrepancies/{orphan['id']}/resolve"
    # Lecteur : pas de droit d'action ; ignorer sans commentaire refuse ; action inadaptee refusee.
    assert client.post(url, headers=auth(t["lecteur"]), json={"action": "delete"}).status_code == 403
    assert client.post(url, headers=auth(t["ing"]), json={"action": "ignore"}).status_code == 400
    assert client.post(url, headers=auth(t["ing"]), json={"action": "create"}).status_code == 400

    r = client.post(url, headers=auth(t["ing"]), json={"action": "delete"})
    assert r.status_code == 200 and r.json()["status"] == "resolved", r.text
    assert calls[-1] == ("delete", "ldap", orphan["account_name"])
    assert client.post(url, headers=auth(t["ing"]), json={"action": "delete"}).status_code == 409

    # Import d'un orphelin : il entre dans la reference.
    other = first("orphan_account", "odoo")
    r = client.post(f"/api/v1/reconcile/discrepancies/{other['id']}/resolve", headers=auth(t["ing"]),
                    json={"action": "import"})
    assert r.status_code == 200 and r.json()["identity_id"], r.text
    ident = client.get(f"/api/v1/identities/{other['account_name']}", headers=auth(t["ing"]))
    assert ident.status_code == 200

    # Arret d'urgence : les actions sur les systemes sont bloquees, ignorer reste possible.
    leaver = first("leaver_still_active")
    url = f"/api/v1/reconcile/discrepancies/{leaver['id']}/resolve"
    assert client.post("/api/v1/admin/emergency-stop", headers=auth(t["admin"])).status_code == 200
    try:
        assert client.post(url, headers=auth(t["ing"]), json={"action": "disable"}).status_code == 503
    finally:
        client.post("/api/v1/admin/resume", headers=auth(t["admin"]))
    r = client.post(url, headers=auth(t["ing"]), json={"action": "disable"})
    assert r.status_code == 200 and r.json()["resolved_by"] == "ing"

    summary = client.get("/api/v1/reconcile/summary", headers=auth(t["lecteur"])).json()
    assert summary["last_job"]["id"] == job["id"]
    assert summary["open_total"] == job["stats"]["total"] - 3

    async def audit_actions():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(text(
                    "SELECT action FROM audit_logs WHERE event_type = 'RECONCILIATION' AND actor = 'ing'"))
                return {r[0] for r in rows}
        finally:
            await engine.dispose()

    assert {"reconciliation_run", "discrepancy_delete", "discrepancy_import", "discrepancy_disable"} <= asyncio.run(
        audit_actions())


def test_source_directe_injoignable_enregistre_l_erreur(env):
    client, t, _ = env
    r = client.post("/api/v1/reconcile/start", headers=auth(t["ing"]),
                    json={"target_systems": ["ldap"], "snapshot": {"odoo": []}})
    assert r.status_code == 200
    job = r.json()
    assert job["status"] == "failed" and job["errors"][0]["system"] == "ldap"
    assert client.post("/api/v1/reconcile/start", headers=auth(t["ing"]),
                       json={"target_systems": ["sap"], "snapshot": {}}).status_code == 400
