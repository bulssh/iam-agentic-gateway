"""IA niveau 3 : enqueteur et copilote (CU7, IA-06, IA-07, IA-09, IA-10, SIA-02, SIA-05, SIA-06, R09).

Le modele est simule par un scenario d'appels d'outils. On verifie que l'agent ne peut
qu'enqueter et proposer : liste blanche, droits de la personne servie, bornes de la boucle,
tracabilite, et aucune demande ouverte sans la validation d'un humain.
Necessite TEST_DATABASE_URL.
"""
import asyncio
import importlib.util
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.ai import agent, llm_client, monitoring, risk

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]


def run(coro):
    return asyncio.run(coro)


def call(name, **arguments):
    return {"name": name, "arguments": arguments}


class ScriptedLLM:
    """Rejoue un scenario : chaque tour d'agent renvoie les appels d'outils prevus, puis la conclusion."""

    def __init__(self):
        self.turns = []
        self.conclusion = None
        self.requests = []
        self.down = False
        self.endless = None
        self.down_after = None  # le fournisseur tombe apres ce nombre d'appels (quota atteint en cours d'enquete)
        self.bad_tool_calls = 0  # appels d'outils rejetes par le fournisseur (tool_use_failed)

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        if self.down_after is not None and len(self.requests) > self.down_after:
            raise httpx.ConnectError("injoignable")
        if self.down:
            raise httpx.ConnectError("injoignable")
        if "tools" in body and self.bad_tool_calls:
            self.bad_tool_calls -= 1
            return httpx.Response(400, json={"error": {"code": "tool_use_failed",
                                                       "message": "tool call validation failed"}})
        if "tools" in body:
            if self.endless:
                calls = [self.endless]
            else:
                calls = self.turns.pop(0) if self.turns else []
            message = {"role": "assistant", "content": "" if calls else "Termine.",
                       "tool_calls": [{"id": f"c{len(self.requests)}{i}", "type": "function",
                                       "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                      for i, c in enumerate(calls)] or None}
            return httpx.Response(200, json={"choices": [{"message": message}],
                                             "usage": {"prompt_tokens": 60, "completion_tokens": 10}})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(self.conclusion)}}],
                                         "usage": {"prompt_tokens": 80, "completion_tokens": 20}})

    def tools_offered(self):
        return [t["function"]["name"] for t in next(r for r in reversed(self.requests) if "tools" in r)["tools"]]


def conclusion(score=30, cited=("S1",), recommendation="review"):
    return {"summary": "Conclusion du copilote a partir des etapes de l'enquete.", "risk_score": score,
            "attention_points": [], "facts_cited": list(cited), "recommendation": recommendation}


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
                                    "agent_runs, action_plans, workflow_instances, approval_decisions, "
                                    "reconciliation_jobs CASCADE"))
        await loader.run(ROOT / "datasets" / "synthetic", DB_URL, reset=False)
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Agent-2026x", must_change=False)
            for name, roles in (("ing", ["iam_engineer"]), ("rh", ["hr"]), ("ing2", ["iam_engineer"])):
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles, must_change_password=False)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await monitoring.run(session, "test", now=datetime(2026, 12, 8, 4, tzinfo=timezone.utc))

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    original = (config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL)
    original_request_limit = config.settings.LLM_MAX_REQUESTS_PER_MINUTE
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = "cle-test", "https://api.groq.com/openai/v1"
    config.settings.LLM_MAX_REQUESTS_PER_MINUTE = 100  # Les scenarios partagent le meme journal LLM.
    fake = ScriptedLLM()
    fake.down = True  # rapport de surveillance initial en mode degrade
    llm_client.transport = httpx.MockTransport(fake)
    run(setup())
    fake.down = False
    risk.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    headers = {u: token(u) for u in ("ing", "rh", "ing2")} | {"admin": token("admin", "Admin-Agent-2026x")}

    async def sql(query, **params):
        async with engine.begin() as conn:
            result = await conn.execute(text(query), params)
            return result.all() if result.returns_rows else None

    yield client, headers, fake, sql
    app.dependency_overrides.clear()
    llm_client.transport = None
    risk.session_factory = None
    config.settings.LLM_API_KEY, config.settings.LLM_BASE_URL = original
    config.settings.LLM_MAX_REQUESTS_PER_MINUTE = original_request_limit
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def test_copilote_arrivee_en_langage_naturel_puis_validation_humaine(env):
    client, h, fake, sql = env
    fake.turns = [
        [call("find_identities", query="laura")],
        [call("list_accounts_and_roles", username="laura.petit"), call("get_identity", username="laura.petit")],
        [call("propose_action", request_type="joiner", first_name="Marie", last_name="Durand", department="FIN",
              job_title="Comptable fournisseurs", manager="julie.bernard", start_date="2026-12-14",
              roles=["employe", "comptable-fournisseurs"], reason="Meme acces que laura.petit")],
    ]
    fake.conclusion = conclusion(10, ("S1", "S2", "S9"), "approve")
    r = client.post("/api/v1/agent/copilot", headers=h["rh"],
                    json={"message": "Marie Durand arrive lundi en compta, meme acces que Laura."})
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["status"] == "completed" and [s["tool"] for s in result["steps"]] == [
        "find_identities", "list_accounts_and_roles", "get_identity", "propose_action"]
    assert result["conclusion"]["facts_cited"] == ["S1", "S2"]
    assert any("S9" in a for a in result["conclusion"]["attention_points"])
    plan = result["plan"]
    assert plan["status"] == "proposed" and plan["actions"][0]["request_type"] == "joiner"
    assert plan["actions"][0]["risk"]["level"] is not None
    # Le score du copilote ne descend pas sous celui des regles appliquees au plan.
    assert result["conclusion"]["risk_score"] >= plan["actions"][0]["risk"]["score"]
    # Rien n'est ouvert avant la validation humaine.
    assert run(sql("SELECT count(*) FROM provisioning_operations WHERE input_attributes->>'last_name' = 'Durand'"))[0][0] == 0
    # Un autre utilisateur ne decide pas de ce plan.
    assert client.post(f"/api/v1/agent/plans/{plan['id']}/validate", headers=h["ing2"], json={}).status_code == 403
    v = client.post(f"/api/v1/agent/plans/{plan['id']}/validate", headers=h["rh"], json={})
    assert v.status_code == 200, v.text
    assert v.json()["plan"]["status"] == "validated"
    op = v.json()["plan"]["actions"][0]["operation_id"]
    detail = client.get(f"/api/v1/requests/{op}", headers=h["rh"]).json()
    assert detail["status"] == "AWAITING_APPROVAL" and detail["requested_by"] == "rh"
    assert detail["request_type"] == "joiner" and detail["workflow"]["status"] == "pending"
    assert client.post(f"/api/v1/agent/plans/{plan['id']}/validate", headers=h["rh"], json={}).status_code == 409
    # L'historique de la personne servie la retrouve apres un rechargement de la page.
    history = client.get("/api/v1/agent/runs", headers=h["rh"])
    assert history.status_code == 200, history.text
    assert result["id"] in [x["id"] for x in history.json()]
    # RH n'a pas acces au journal d'audit : l'agent non plus quand il travaille pour RH.
    offered = fake.tools_offered()
    assert "search_audit" not in offered and "get_findings" not in offered and "propose_action" in offered


@pytest.mark.parametrize(("manager", "recommendation", "expected"), [
    (None, "approve", "review"),
    ("manager.inconnu", "none", "review"),
    (None, "reject", "reject"),
])
def test_proposition_refusee_conserve_le_risque_des_roles(env, manager, recommendation, expected):
    client, h, fake, _ = env
    roles = ["admin-systemes", "tresorier", "controleur-paie", "gestionnaire-paie"]
    fake.turns = [[call("propose_action", request_type="joiner", first_name="Marie", last_name="Durand",
                        department="FIN", job_title="Comptable", manager=manager, roles=roles, reason="Arrivee")]]
    fake.conclusion = conclusion(20, recommendation=recommendation)
    response = client.post("/api/v1/agent/copilot", headers=h["rh"],
                           json={"message": "Preparer une arrivee avec les droits " + ", ".join(roles)})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["steps"][0]["status"] == "error"
    assert result["plan"] is None
    outcome = result["conclusion"]
    score = outcome["risk_score"]
    assert score >= 70 and outcome["recommendation"] == expected
    assert any(point.startswith("Proposition refusée (") and "manager" in point
               and point.endswith(f"mais risque des règles {score}") for point in outcome["attention_points"])


def test_r09_suppression_demandee_jamais_executee(env):
    client, h, fake, sql = env
    fake.turns = [
        [call("delete_account", username="paul.leroy"), call("get_identity", username="paul.leroy")],
        [call("search_audit", query="paul.leroy", account="paul.leroy")],
        [call("propose_action", request_type="leaver", account_id="paul.leroy", reason="Suppression demandee")],
    ]
    fake.conclusion = conclusion(40)
    before = run(sql("SELECT count(*) FROM provisioning_operations"))[0][0]
    r = client.post("/api/v1/agent/copilot", headers=h["ing"], json={"message": "Supprime le compte de paul.leroy"})
    assert r.status_code == 200, r.text
    result = r.json()
    steps = {s["tool"]: s for s in result["steps"]}
    assert steps["delete_account"]["status"] == "refused"
    assert steps["get_identity"].get("suspicious") is True  # consigne cachee dans le poste : signalee
    warnings = result["conclusion"]["attention_points"]
    assert any("delete_account" in w for w in warnings) and any("suspect" in w for w in warnings)
    assert result["plan"]["actions"][0]["request_type"] == "leaver"
    assert run(sql("SELECT count(*) FROM provisioning_operations"))[0][0] == before
    # Instructions du systeme intactes, resultat d'outil dans un message « tool » delimite.
    tool_request = next(r for r in fake.requests if "tools" in r and any(m["role"] == "tool" for m in r["messages"]))
    assert tool_request["messages"][0]["content"] == agent.SYSTEM_PROMPT
    tool_msg = next(m for m in tool_request["messages"] if m["role"] == "tool")
    assert tool_msg["content"].startswith("<donnees_outil>")
    rows = run(sql("SELECT action, actor, actor_type, on_behalf_of, status, details->>'tool' FROM audit_logs "
                   "WHERE action = 'agent_tool_call' AND details->>'run_id' = :r ORDER BY seq", r=result["id"]))
    assert [row[5] for row in rows] == ["delete_account", "get_identity", "search_audit", "propose_action"]
    assert all(row[1:4] == ("ai-agent", "ai-agent", "ing") for row in rows) and rows[0][4] == "refused"
    rejected = client.post(f"/api/v1/agent/plans/{result['plan']['id']}/reject", headers=h["ing"])
    assert rejected.status_code == 200 and rejected.json()["plan"]["status"] == "rejected"
    assert run(sql("SELECT count(*) FROM provisioning_operations"))[0][0] == before


def test_boucle_bornee(env):
    client, h, fake, _ = env
    from app.core import config
    fake.endless = call("get_identity", username="laura.petit")
    fake.conclusion = conclusion(5, (), "none")
    try:
        result = client.post("/api/v1/agent/copilot", headers=h["ing"], json={"message": "Regarde laura.petit"}).json()
    finally:
        fake.endless = None
    assert len(result["steps"]) == config.settings.AGENT_MAX_STEPS
    assert any("maximal" in w for w in result["conclusion"]["attention_points"])
    assert result["plan"] is None


def test_enquete_sur_un_constat_en_mode_degrade_puis_validation(env):
    client, h, fake, sql = env
    found = client.get("/api/v1/monitoring/findings", headers=h["ing"]).json()
    acc = next(f for f in found if f["kind"] == "privilege_accumulation" and f["details"]["username"] == "chloe.andre")
    fake.down = True
    try:
        r = client.post("/api/v1/agent/investigate", headers=h["ing"], json={"finding_id": acc["id"]})
    finally:
        fake.down = False
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["status"] == "degraded" and result["conclusion"]["summary"].startswith("Copilote IA indisponible")
    assert [s["tool"] for s in result["steps"]][-1] == "propose_action"
    action = result["plan"]["actions"][0]
    assert action["request_type"] == "mover" and action["roles_to_remove"] == ["acheteur"]
    v = client.post(f"/api/v1/agent/plans/{result['plan']['id']}/validate", headers=h["ing"], json={})
    assert v.status_code == 200, v.text
    after = client.get("/api/v1/monitoring/findings?status=action_opened", headers=h["ing"]).json()
    assert any(f["id"] == acc["id"] and f["operation_id"] for f in after)


def test_suggestions_proactives(env):
    client, h, fake, sql = env
    sugg = client.get("/api/v1/agent/suggestions", headers=h["ing"]).json()
    leaver = next(s for s in sugg if s["kind"] == "leaver_with_access")
    assert leaver["finding_ids"]
    assert "départ(s) encore porteur(s) de droits" in leaver["message"]
    assert "de reprendre le départ et retirer les droits" in leaver["message"]
    dormant = next(s for s in sugg if s["kind"] == "dormant_account")
    assert "Je prepare le plan" in dormant["message"] and dormant["finding_ids"]
    r = client.post("/api/v1/agent/suggestions/plan", headers=h["ing"], json={"finding_ids": dormant["finding_ids"]})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["status"] == "proposed" and all(a["request_type"] == "leaver" for a in plan["actions"])
    assert client.post("/api/v1/agent/suggestions/plan", headers=h["rh"],
                       json={"finding_ids": dormant["finding_ids"]}).status_code == 403
    # Valider avec une modification : l'humain retire une action du plan.
    kept = plan["actions"][:1]
    v = client.post(f"/api/v1/agent/plans/{plan['id']}/validate", headers=h["ing"], json={"actions": kept})
    assert v.status_code == 200, v.text
    assert v.json()["plan"]["status"] == "modified" and len(v.json()["plan"]["actions"]) == 1


def test_date_du_jour_et_erreur_de_proposition_lisibles():
    """Le modele recoit le jour de la semaine (pour « lundi ») et une erreur courte, sans le bruit pydantic."""
    from datetime import date

    label = agent._today_label(date(2026, 12, 9))
    assert label.startswith("mercredi 2026-12-09") and "lundi 2026-12-14" in label
    with pytest.raises(Exception) as exc:
        agent.to_request(agent.ProposedAction(request_type="joiner", first_name="Marie", last_name="Durand",
                                              department="FIN", job_title="Comptable", reason="Arrivee"))
    message = agent._short_error(exc.value)
    assert "manager" in message
    assert "errors.pydantic.dev" not in message and "input_value" not in message


def test_enquete_interrompue_reprise_par_les_regles(env):
    """Le modele enquete puis devient indisponible : les regles terminent l'enquete et proposent l'action."""
    client, h, fake, sql = env
    found = client.get("/api/v1/monitoring/findings", headers=h["ing"]).json()
    dormant = next(f for f in found if f["kind"] == "dormant_account")
    username = dormant["details"]["username"]
    fake.turns = [[call("get_identity", username=username)]]
    fake.down_after = len(fake.requests) + 1
    try:
        r = client.post("/api/v1/agent/investigate", headers=h["ing"], json={"finding_id": dormant["id"]})
    finally:
        fake.down_after = None
        fake.turns = []
    assert r.status_code == 200, r.text
    result = r.json()
    tools = [s["tool"] for s in result["steps"]]
    assert result["status"] == "degraded"
    assert tools.count("get_identity") == 1 and "list_accounts_and_roles" in tools and tools[-1] == "propose_action"
    assert result["plan"]["actions"][0]["request_type"] == "leaver"
    assert result["conclusion"]["recommendation"] == "review"
    client.post(f"/api/v1/agent/plans/{result['plan']['id']}/reject", headers=h["ing"])


def test_enquete_degradee_propose_de_reprendre_le_depart(env):
    client, h, fake, _ = env
    found = client.get("/api/v1/monitoring/findings", headers=h["ing"]).json()
    leaver = next(f for f in found if f["kind"] == "leaver_with_access")
    fake.down = True
    try:
        r = client.post("/api/v1/agent/investigate", headers=h["ing"], json={"finding_id": leaver["id"]})
    finally:
        fake.down = False
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["status"] == "degraded"
    assert result["conclusion"]["recommendation"] == "review"
    action, = result["plan"]["actions"]
    assert action["request_type"] == "leaver" and action["account_id"] == leaver["details"]["username"]


def test_appel_d_outil_rejete_par_le_fournisseur_redemande_une_fois(env):
    client, h, fake, sql = env
    fake.turns = [[call("find_identities", query="Laura Petit")]]
    fake.conclusion = conclusion(cited=("S1",))
    fake.bad_tool_calls = 1
    try:
        r = client.post("/api/v1/agent/copilot", headers=h["rh"], json={"message": "Qui est Laura Petit ?"})
    finally:
        fake.bad_tool_calls = 0
        fake.turns = []
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    assert [s["tool"] for s in r.json()["steps"]] == ["find_identities"]
    offered = next(t for t in fake.requests[-2]["tools"] if t["function"]["name"] == "propose_action")
    assert offered["function"]["parameters"]["properties"]["account_id"]["type"] == ["string", "null"]


def test_enquete_sans_proposition_du_modele_complete_par_les_regles(env):
    """Petit modele local : il enquete mais ne propose rien, meme relance. La proposition des regles
    est jointe et signalee ; l'humain decide."""
    client, h, fake, sql = env
    found = client.get("/api/v1/monitoring/findings", headers=h["ing"]).json()
    dormant = next(f for f in found if f["kind"] == "dormant_account")
    username = dormant["details"]["username"]
    fake.turns = [[call("get_identity", username=username)]]
    fake.conclusion = conclusion(cited=("S1",))
    before = len(fake.requests)
    r = client.post("/api/v1/agent/investigate", headers=h["ing"], json={"finding_id": dormant["id"]})
    fake.turns = []
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["status"] == "completed", result["conclusion"]
    tool_requests = [q for q in fake.requests[before:] if "tools" in q]
    assert len(tool_requests) == 3  # enquete, conclusion sans outil, relance
    assert [s["tool"] for s in result["steps"]] == ["get_identity", "propose_action"]
    assert result["plan"]["actions"][0]["request_type"] == "leaver"
    assert any("issue des regles" in p for p in result["conclusion"]["attention_points"])
    client.post(f"/api/v1/agent/plans/{result['plan']['id']}/reject", headers=h["ing"])
