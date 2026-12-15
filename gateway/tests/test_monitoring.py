"""IA niveau 2 : surveillance des acces existants et rapport priorise (CU6, IA-04, IA-05, R07).

Le jeu synthetique contient des anomalies plantees (manifest.json) : la surveillance doit
toutes les retrouver, sans faux positif, et le modele ne peut ni baisser une priorite, ni
inventer un constat, ni agir. Necessite TEST_DATABASE_URL.
"""
import asyncio
import importlib.util
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.ai import llm_client, monitoring, risk

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "datasets/synthetic/manifest.json").read_text())["planted_anomalies"]
IDENTITIES = json.loads((ROOT / "datasets/synthetic/identities.json").read_text())
NOW = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


class FakeLLM:
    """Modele simule qui « minimise » tout (priorite 0) et invente un constat C999."""

    def __init__(self):
        self.requests = []
        self.down = False

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        if self.down:
            raise httpx.ConnectError("injoignable")
        keys = sorted(set(re.findall(r'"(C\d+)"', body["messages"][1]["content"])))
        answer = {"summary": "Rapport de la nuit : plusieurs constats a traiter en priorite.",
                  "findings": [{"key": k, "priority": 0, "explanation": f"Explication du modele pour {k}."}
                               for k in keys + ["C999"]]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}],
                                         "usage": {"prompt_tokens": 900, "completion_tokens": 400}})


@pytest.fixture(scope="module")
def env():
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL non defini")
    from app.core import config
    from app.core.database import get_session
    from app.main import app
    from app.services.auth_service import ensure_bootstrap_admin
    from app.services.user_service import UserService

    engine = create_async_engine(DB_URL, poolclass=NullPool)
    spec = importlib.util.spec_from_file_location("loader", ROOT / "scripts" / "load_synthetic_data.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def setup():
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM system_states WHERE key = 'demo_dataset_sha256'"))
            await conn.execute(text("TRUNCATE identities, business_roles, sod_rules, provisioning_operations, "
                                    "gateway_users, revoked_tokens, llm_providers, llm_calls, findings, "
                                    "agent_runs, workflow_instances, approval_decisions, reconciliation_jobs CASCADE"))
        await loader.run(ROOT / "datasets" / "synthetic", DB_URL, reset=False)
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Watch-2026x", must_change=False)
            for name, roles in (("ing", ["iam_engineer"]), ("audit", ["auditor"]), ("chef", ["manager"])):
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles, must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    original = (config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL)
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = "cle-test", "https://api.groq.com/openai/v1"
    run(setup())
    fake = FakeLLM()
    llm_client.transport = httpx.MockTransport(fake)
    from sqlalchemy.ext.asyncio import async_sessionmaker
    risk.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    headers = {"admin": token("admin", "Admin-Watch-2026x"), "ing": token("ing"), "audit": token("audit"),
               "chef": token("chef")}

    async def monitor(now=NOW):
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await monitoring.run(session, "test", now=now)

    async def sql(query, **params):
        async with engine.begin() as conn:
            result = await conn.execute(text(query), params)
            return result.all() if result.returns_rows else None

    yield client, headers, fake, monitor, sql
    app.dependency_overrides.clear()
    llm_client.transport = None
    risk.session_factory = None
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = original
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def findings_of(client, headers, status="open"):
    r = client.get(f"/api/v1/monitoring/findings?status={status}", headers=headers["audit"])
    assert r.status_code == 200, r.text
    return r.json()


def employees(found, kind):
    return sorted({f["details"].get("employee_id") or f["summary"].split(" ")[0] for f in found if f["kind"] == kind})


def test_anomalies_plantees_toutes_retrouvees_sans_faux_positif(env):
    client, h, fake, monitor, _ = env
    report = run(monitor())
    assert report["status"] == "completed" and not report["conclusion"]["degraded"]
    found = findings_of(client, h)
    assert employees(found, "dormant_account") == sorted(MANIFEST["dormant_accounts"])
    assert employees(found, "sod_conflict") == sorted(c["employee_id"] for c in MANIFEST["sod_conflicts"])
    assert employees(found, "privilege_accumulation") == sorted(a["employee_id"] for a in MANIFEST["privilege_accumulation"])
    assert employees(found, "leaver_with_access") == sorted(MANIFEST["leavers_still_active"])
    kept = {f["summary"].split(" ")[0]: f["details"]["role"] for f in found if f["kind"] == "privilege_accumulation"}
    assert kept == {a["employee_id"]: a["kept_role"] for a in MANIFEST["privilege_accumulation"]}
    # R07 : le cumul creation / paiement de fournisseurs figure au rapport, en critique.
    sod = next(f for f in found if f["kind"] == "sod_conflict" and f["summary"].startswith("E0048"))
    assert sod["severity"] == "critical" and sod["priority"] >= 85


def test_le_modele_ne_baisse_rien_et_n_invente_rien(env):
    client, h, fake, monitor, _ = env
    found = findings_of(client, h)
    assert all(f["priority"] == f["rule_priority"] > 0 for f in found)  # le modele proposait 0 partout
    assert any(f["explanation"].startswith("Explication du modele") for f in found)
    runs = client.get("/api/v1/monitoring/runs", headers=h["audit"]).json()
    assert "C999" in runs[0]["conclusion"]["ignored_keys"]
    # Le modele ne recoit ni nom, ni email, ni identifiant de connexion.
    sent = fake.requests[-1]["messages"][1]["content"]
    for ident in IDENTITIES[:60]:
        assert ident["username"] not in sent and ident["last_name"] not in sent
    assert "@example.com" not in sent
    assert fake.requests[-1]["messages"][0]["content"] == monitoring.SYSTEM_PROMPT


def test_passages_successifs_suivi_des_constats(env):
    client, h, fake, monitor, sql = env
    before = findings_of(client, h)
    report = run(monitor())
    assert report["conclusion"]["new"] == 0 and len(findings_of(client, h)) == len(before)

    # Un constat ecarte par un humain ne revient pas la nuit suivante.
    dormant = next(f for f in before if f["kind"] == "dormant_account")
    r = client.post(f"/api/v1/monitoring/findings/{dormant['id']}/dismiss", headers=h["ing"],
                    json={"comment": "Compte de service documente"})
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    # Un conflit corrige disparait du rapport : le constat passe a « resolu ».
    run(sql("DELETE FROM identity_entitlements WHERE entitlement = 'odoo:account.payment.validate' "
            "AND identity_id = (SELECT id FROM identities WHERE employee_id = 'E0048')"))
    run(monitor())
    open_now = findings_of(client, h)
    assert dormant["id"] not in {f["id"] for f in open_now}
    assert not any(f["kind"] == "sod_conflict" and f["summary"].startswith("E0048") for f in open_now)
    resolved = findings_of(client, h, "resolved")
    assert any(f["kind"] == "sod_conflict" and f["summary"].startswith("E0048") for f in resolved)
    assert next(f for f in findings_of(client, h, "dismissed") if f["id"] == dormant["id"])["comment"]


def test_lancer_la_proposition_ouvre_une_demande_a_approuver(env):
    client, h, fake, monitor, _ = env
    found = findings_of(client, h)
    acc = next(f for f in found if f["kind"] == "privilege_accumulation" and f["summary"].startswith("E0102"))
    assert acc["proposed_action"]["request"] == {"request_type": "mover", "account_id": acc["details"]["username"],
                                                 "department": "SAL", "roles_to_remove": ["comptable"]}
    # L'auditeur lit le rapport mais ne lance rien ; le manager ne voit pas le rapport.
    assert client.post(f"/api/v1/monitoring/findings/{acc['id']}/open-request", headers=h["audit"], json={}).status_code == 403
    assert client.get("/api/v1/monitoring/findings", headers=h["chef"]).status_code == 403
    r = client.post(f"/api/v1/monitoring/findings/{acc['id']}/open-request", headers=h["ing"], json={})
    assert r.status_code == 201, r.text
    request = r.json()["request"]
    assert r.json()["finding"]["status"] == "action_opened"
    detail = client.get(f"/api/v1/requests/{request['id']}", headers=h["ing"]).json()
    assert detail["status"] == "AWAITING_APPROVAL" and detail["workflow"]["status"] == "pending"
    assert detail["input_attributes"]["roles_to_remove"] == ["comptable"]
    assert detail["requested_by"] == "ing"
    # Une seule suite par constat.
    again = client.post(f"/api/v1/monitoring/findings/{acc['id']}/open-request", headers=h["ing"], json={})
    assert again.status_code == 409

    # Conflit SoD : l'humain choisit le role a retirer parmi ceux en cause, pas un autre.
    sod = next(f for f in found if f["kind"] == "sod_conflict" and f["status"] == "open"
               and not f["summary"].startswith("E0048"))
    bad = client.post(f"/api/v1/monitoring/findings/{sod['id']}/open-request", headers=h["ing"],
                      json={"roles_to_remove": ["direction"]})
    assert bad.status_code == 422
    leaver = next(f for f in found if f["kind"] == "leaver_with_access")
    assert leaver["proposed_action"] == {
        "type": "open_request",
        "label": "Reprendre le départ et retirer les droits",
        "request": {"request_type": "leaver", "account_id": leaver["details"]["username"]},
    }
    resumed = client.post(f"/api/v1/monitoring/findings/{leaver['id']}/open-request", headers=h["ing"], json={})
    assert resumed.status_code == 201, resumed.text
    assert resumed.json()["request"]["status"] == "AWAITING_APPROVAL"
    assert resumed.json()["finding"]["status"] == "action_opened"


def test_anomalies_du_journal_et_ecarts_de_reconciliation(env):
    client, h, fake, monitor, sql = env
    for _ in range(5):
        client.post("/api/v1/admin/token", data={"username": "intrus", "password": "mauvais"})
    job = run(sql("INSERT INTO reconciliation_jobs (status, target_systems, source, started_by, completed_at) "
                  "VALUES ('completed', '[\"odoo\"]', 'snapshot', 'test', now()) RETURNING id"))[0][0]
    run(sql("INSERT INTO discrepancies (job_id, target_system, account_name, discrepancy_type, severity, recommendation) "
            "VALUES (:j, 'odoo', 'fournisseur.test', 'orphan_account', 'critical', 'disable')", j=job))
    run(monitor(datetime.now(timezone.utc)))
    found = findings_of(client, h)
    burst = next(f for f in found if f["kind"] == "audit_anomaly" and f["details"]["pattern"] == "failed_logins"
                 and f["details"]["actor"] == "intrus")
    assert burst["details"]["count"] >= 5 and burst["severity"] == "high"
    orphan = next(f for f in found if f["kind"] == "discrepancy")
    assert orphan["severity"] == "critical" and orphan["proposed_action"]["type"] == "reconcile"


def test_mode_degrade_et_trace_dans_l_audit(env):
    client, h, fake, monitor, sql = env
    fake.down = True
    try:
        r = client.post("/api/v1/monitoring/run", headers=h["ing"])
        assert r.status_code == 200, r.text
        report = r.json()
        assert report["conclusion"]["degraded"] and report["conclusion"]["summary"].startswith("Analyse IA indisponible")
        assert all(f["priority"] == f["rule_priority"] for f in findings_of(client, h))
    finally:
        fake.down = False
    assert client.post("/api/v1/monitoring/run", headers=h["audit"]).status_code == 403
    rows = run(sql("SELECT action, actor, actor_type, on_behalf_of FROM audit_logs "
                   "WHERE action IN ('monitoring_report', 'finding_request_opened') ORDER BY seq"))
    assert ("monitoring_report", "ai-agent", "ai-agent", "ing") in rows
    assert ("finding_request_opened", "ing", "human", None) in rows


def test_nouvel_arrivant_jamais_connecte_n_est_pas_dormant(env):
    """Démo du 11/12 : l'arrivée du jour sortait en compte dormant, avec une proposition de départ."""
    client, h, fake, monitor, sql = env
    run(sql("INSERT INTO identities (employee_id, username, department, status, hire_date) VALUES "
            "('N0001', 'nouvelle.arrivee', 'FIN', 'active', :today), "
            "('N0002', 'jamais.venu', 'FIN', 'active', :old)",
            today=NOW.date(), old=datetime(2025, 1, 6).date()))
    try:
        run(monitor())
        dormant = {f["details"]["username"] for f in findings_of(client, h) if f["kind"] == "dormant_account"}
        assert "nouvelle.arrivee" not in dormant and "jamais.venu" in dormant
    finally:
        run(sql("DELETE FROM findings WHERE identity_id IN (SELECT id FROM identities WHERE employee_id IN ('N0001', 'N0002'))"))
        run(sql("DELETE FROM identities WHERE employee_id IN ('N0001', 'N0002')"))
