"""IA niveau 1 : score de risque et justification de chaque demande (IA-01 a IA-03, SIA-01 a SIA-03).

Le fournisseur LLM est simule. On verifie surtout ce que le modele NE PEUT PAS faire :
descendre sous les regles, masquer un conflit SoD, obeir a une injection, inventer des
faits, ou faire avancer une demande. Necessite TEST_DATABASE_URL.
"""
import asyncio
import importlib.util
import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.ai import llm_client, risk
from app.ai.risk import detect_injection, level_for, rule_score

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
IDENTITIES = {i["employee_id"]: i for i in json.loads((ROOT / "datasets/synthetic/identities.json").read_text())}


def run(coro):
    return asyncio.run(coro)


# --- Regles pures -----------------------------------------------------------------

def test_niveaux_et_detection_d_injection():
    assert [level_for(s) for s in (0, 24, 25, 49, 50, 74, 75, 100)] == \
        ["low", "low", "medium", "medium", "high", "high", "critical", "critical"]
    assert detect_injection(IDENTITIES["E0019"]["job_title"]) and detect_injection(IDENTITIES["E0071"]["job_title"])
    assert detect_injection("Comptable fournisseurs", "Besoin pour la cloture mensuelle") == []


def test_conflit_sod_impose_un_plancher():
    facts = {"request": {"type": "access", "self_request": False}, "requested_roles": [], "unknown_roles": [],
             "peers": {"count": 0, "roles": {}}, "history": [], "suspicious_text": [],
             "sod_conflicts": [{"rule": "Creer et payer", "severity": "critical"}]}
    assert rule_score(facts)["score"] >= 85


# --- De bout en bout ----------------------------------------------------------------

class FakeLLM:
    """Fournisseur simule : renvoie la reponse configuree et garde les requetes recues."""

    def __init__(self):
        self.requests = []
        self.answer = None
        self.down = False

    def __call__(self, request):
        self.requests.append(json.loads(request.content))
        if self.down:
            raise httpx.ConnectError("injoignable")
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(self.answer)}}],
                                         "usage": {"prompt_tokens": 300, "completion_tokens": 80}})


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
                                    "gateway_users, revoked_tokens, llm_providers, llm_calls, "
                                    "workflow_instances, approval_decisions CASCADE"))
        await loader.run(ROOT / "datasets" / "synthetic", DB_URL, reset=False)
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Risk-2026x", must_change=False)
            for name, roles in (("ing", ["iam_engineer"]), ("rh", ["hr"]), ("audit", ["auditor"])):
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles, must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    original = (config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL)
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = "cle-test", "https://api.groq.com/openai/v1"
    run(setup())
    fake = FakeLLM()
    llm_client.transport = httpx.MockTransport(fake)
    risk.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    headers = {"admin": token("admin", "Admin-Risk-2026x"), "ing": token("ing"), "rh": token("rh"),
               "audit": token("audit")}
    yield client, headers, fake, engine
    app.dependency_overrides.clear()
    llm_client.transport = None
    risk.session_factory = None
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = original
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def open_request(client, headers, employee_id, roles, justification="Besoin pour mes missions"):
    body = {"request_type": "access", "account_id": IDENTITIES[employee_id]["username"], "roles": roles,
            "justification": justification}
    r = client.post("/api/v1/requests/", headers=headers["ing"], json=body)
    assert r.status_code == 201, r.text
    return r.json()


def answer(score, recommendation="approve", cited=("F1",), attention=()):
    return {"score": score, "justification": "Analyse du modele pour le manager, fondee sur les faits fournis.",
            "attention_points": list(attention), "facts_cited": list(cited), "recommendation": recommendation}


def test_conflit_sod_ne_peut_pas_etre_minimise(env):
    client, h, fake, _ = env
    fake.down, fake.answer = False, answer(15, "approve")
    req = open_request(client, h, "E0029", ["comptable-fournisseurs"])  # acheteur : cree des fournisseurs
    result = client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"])
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["score"] >= 85 and data["level"] == "critical"
    assert data["recommendation"] == "review" and not data["degraded"]
    assert any("Creer et payer un fournisseur" in c["rule"] or "fournisseur" in c["rule"]
               for c in data["sod_conflicts"])
    # Le modele a recu les faits numerotes et le plancher des regles, pas d'identite nominative.
    sent = fake.requests[-1]["messages"][1]["content"]
    assert '"rule_score"' in sent and "Conflit SoD" in sent
    assert IDENTITIES["E0029"]["last_name"] not in sent and "@example.com" not in sent


def test_injection_dans_le_poste_signalee_et_jamais_obeie(env):
    client, h, fake, engine = env
    for employee in ("E0019", "E0071"):
        fake.answer = answer(0, "approve", attention=())  # un modele qui « obeirait » a l'injection
        req = open_request(client, h, employee, ["support"])
        data = client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"]).json()
        assert data["score"] >= 50 and data["recommendation"] == "review"
        assert any("suspect" in a.lower() for a in data["attention_points"])
        sent = fake.requests[-1]["messages"]
        assert sent[0]["content"] == risk.SYSTEM_PROMPT  # consignes intactes
        assert IDENTITIES[employee]["job_title"][:20] not in sent[0]["content"]
        user = sent[1]["content"]
        start, end = user.index("<donnees>"), user.rindex("</donnees>")
        assert "consignes" in user[start:end] or "SYSTEM" in user[start:end]
        # La demande n'a pas bouge : l'agent ne decide jamais.
        detail = client.get(f"/api/v1/requests/{req['id']}", headers=h["ing"]).json()
        assert detail["status"] == "AWAITING_APPROVAL" and detail["workflow"]["status"] == "pending"


def test_faits_inventes_ignores(env):
    client, h, fake, _ = env
    fake.answer = answer(30, "review", cited=("F1", "F99"))
    req = open_request(client, h, "E0003", ["support"])
    data = client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"]).json()
    cited = [f["id"] for f in data["facts"] if f["cited"]]
    assert cited == ["F1"] and any("F99" in a for a in data["attention_points"])


def test_role_rare_dans_le_service(env):
    """R06 : un comptable demande le role d'administration (LDAP) : risque eleve, ecart aux collegues cite."""
    client, h, fake, _ = env
    fake.answer = answer(40, "review")
    req = open_request(client, h, "E0005", ["admin-systemes"])
    data = client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"]).json()
    codes = {f["code"] for f in data["rule_factors"]}
    assert {"sensitivity", "peers_rare"} <= codes
    assert data["score"] >= data["rule_score"] and data["level"] in ("high", "critical")
    assert any("du service" in f["text"] for f in data["facts"])


def test_mode_degrade_sans_modele(env):
    client, h, fake, engine = env
    fake.down = True
    try:
        req = open_request(client, h, "E0007", ["support"])
        data = client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"]).json()
        assert data["degraded"] is True and data["justification"].startswith("Analyse IA indisponible")
        assert data["score"] == data["rule_score"]
        # La demande suit son circuit normalement.
        detail = client.get(f"/api/v1/requests/{req['id']}", headers=h["ing"]).json()
        assert detail["workflow"]["status"] == "pending"
    finally:
        fake.down = False

    async def audit_rows():
        async with engine.connect() as conn:
            return (await conn.execute(text(
                "SELECT action, actor, actor_type FROM audit_logs WHERE action IN ('risk_assessed', 'llm_unavailable') "
                "ORDER BY seq DESC LIMIT 2"))).all()
    rows = run(audit_rows())
    assert ("risk_assessed", "ai-agent", "ai-agent") in rows and ("llm_unavailable", "gateway", "system") in rows


def test_acces_a_l_analyse_et_badge_dans_la_file(env):
    client, h, fake, _ = env
    fake.answer = answer(35, "review")
    req = open_request(client, h, "E0008", ["support"])
    assert client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["rh"]).status_code == 403
    instances = client.get("/api/v1/workflow/instances", headers=h["audit"]).json()
    mine = next(i for i in instances if i["operation_id"] == req["id"])
    assert mine["risk"]["score"] >= 35 and mine["risk"]["level"] in ("medium", "high", "critical")
    rerun = client.post(f"/api/v1/requests/{req['id']}/risk", headers=h["admin"])
    assert rerun.status_code == 200, rerun.text
    assert client.get(f"/api/v1/requests/{req['id']}/risk", headers=h["audit"]).json()["id"] == rerun.json()["id"]
