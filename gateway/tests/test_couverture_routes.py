"""Contrats HTTP de la console, sans lancer les services tiers."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api import midpoint, provision, scheduler, webhooks
from app.core.config import settings
from app.core.database import get_session
from app.core.security import get_current_user
from app.main import app
from app.services import scheduler_service


@pytest.fixture
def console(monkeypatch):
    monkeypatch.setattr("app.services.audit_service.AuditService.get_system_state", AsyncMock(return_value="true"))
    principal = {"username": "admin-test", "roles": ["admin"]}
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: principal)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: object())
    return TestClient(app), principal


def test_planification_cycle_de_vie(console, monkeypatch):
    client, principal = console
    chemin = "/api/v1/scheduler"
    monkeypatch.setattr(scheduler_service, "scheduler", None)
    monkeypatch.setattr(scheduler_service, "scheduler_store", scheduler_service.SchedulerStore())
    service = scheduler_service.ScheduledSyncService()
    executer = AsyncMock()
    monkeypatch.setattr(service, "_execute_odoo_midpoint_sync", executer)
    monkeypatch.setattr(scheduler, "sync_scheduler", service)

    for identifiant, donnees in [
        ("daily", {"hour": 6, "minute": 30}),
        ("interval", {"hours": 1, "minutes": 5}),
        ("cron", {"cron_expression": "30 7 * * mon-fri"}),
        ("contract-check", {"hour": 5}),
    ]:
        reponse = client.post(f"{chemin}/jobs/{identifiant}", json={"job_id": identifiant, **donnees})
        assert reponse.status_code == 200, reponse.text
        assert reponse.json()["job"]["enabled"] is True

    jobs = client.get(f"{chemin}/jobs").json()["jobs"]
    assert {job["job_id"] for job in jobs} == {"daily", "interval", "cron", "contract-check"}
    assert client.post(f"{chemin}/jobs/cron/toggle", json={"enabled": False}).json()["job"]["status"] == "disabled"
    assert client.post(f"{chemin}/jobs/cron/toggle", json={"enabled": True}).json()["job"]["enabled"] is True
    assert client.get(f"{chemin}/jobs/daily").json()["hour"] == 6
    assert client.post(f"{chemin}/jobs/daily/run").status_code == 200
    executer.assert_awaited_once_with("daily")
    assert client.delete(f"{chemin}/jobs/daily").status_code == 200
    assert client.get(f"{chemin}/jobs/daily").status_code == 404
    assert client.post(f"{chemin}/jobs/absent/run").status_code == 404
    assert client.get(f"{chemin}/history").json()["history"] == []
    assert client.get(f"{chemin}/contracts/history").json()["history"] == []

    for preset in ["workday", "nightly", "hourly"]:
        assert client.post(f"{chemin}/presets/{preset}").status_code == 200
    principal["roles"] = ["auditor"]
    assert client.post(f"{chemin}/presets/hourly").status_code == 403


@pytest.mark.parametrize(("chemin", "corps"), [
    ("interval", {"hours": 0, "minutes": 0}),
    ("cron", {"cron_expression": "0 2 *"}),
])
def test_planification_valide_configuration(console, chemin, corps):
    client, _ = console
    reponse = client.post(f"/api/v1/scheduler/jobs/{chemin}", json={"job_id": chemin, **corps})
    assert reponse.status_code == 400


def test_webhook_valide_jeton_et_corps_avant_traitement(console, monkeypatch):
    client, _ = console
    chemin = "/api/v1/webhooks/midpoint/user-change"
    traiter = AsyncMock()
    monkeypatch.setattr(webhooks, "process_user_change", traiter)
    monkeypatch.setattr(settings, "WEBHOOK_TOKEN", "")
    corps = {"event": "user", "operation": "modify", "user": {"name": "alice"}}
    assert client.post(chemin, json=corps).status_code == 503
    monkeypatch.setattr(settings, "WEBHOOK_TOKEN", "jeton-fictif")
    assert client.post(chemin, json=corps).status_code == 401
    entetes = {"X-Gateway-Webhook-Token": "jeton-fictif"}
    assert client.post(chemin, headers=entetes, json={"event": "user"}).status_code == 400
    traiter.assert_not_called()
    assert client.post(chemin, headers=entetes, json=corps).json()["status"] == "accepted"
    assert traiter.await_args.args[0].model_dump() == corps
    reponse = client.post("/api/v1/webhooks/midpoint/sync-all", headers=entetes)
    assert reponse.json()["status"] == "info"


def test_midpoint_expose_utilisateurs_roles_et_etat(console, monkeypatch):
    client, _ = console
    alice = {"oid": "u-1", "name": "alice"}
    connecteur = SimpleNamespace(
        url="http://midpoint.test", list_accounts=AsyncMock(return_value=[alice.copy()]),
        get_account=AsyncMock(side_effect=lambda identifiant: alice.copy() if identifiant == "u-1" else None),
        get_user_shadows=AsyncMock(return_value=[{"resource": "LDAP"}]),
        get_user_roles=AsyncMock(return_value=[{"name": "RH"}]),
        get_roles=AsyncMock(return_value=[{"name": "RH"}]),
        get_resources=AsyncMock(return_value=[{"name": "LDAP"}]),
        test_connection=AsyncMock(return_value=True), update_account=AsyncMock(return_value=alice),
        create_account=AsyncMock(return_value=alice), delete_account=AsyncMock(return_value=True),
        disable_account=AsyncMock(return_value=True), enable_account=AsyncMock(return_value=True),
        assign_role=AsyncMock(), remove_role=AsyncMock(return_value=True),
    )
    monkeypatch.setattr(midpoint, "_connector", connecteur)
    base = "/api/v1/midpoint"

    assert client.get(f"{base}/users").json() == {"total": 1, "users": [alice]}
    assert client.get(f"{base}/users/u-1").json()["shadows"] == [{"resource": "LDAP"}]
    assert client.get(f"{base}/users/absent").status_code == 404
    assert client.get(f"{base}/users/u-1/roles").json()["roles"] == [{"name": "RH"}]
    assert client.get(f"{base}/users/u-1/shadows").json()["user_id"] == "u-1"
    assert client.get(f"{base}/roles").json()["total"] == 1
    assert client.get(f"{base}/resources").json()["total"] == 1
    assert client.get(f"{base}/health").json()["status"] == "connected"
    assert client.put(f"{base}/users/u-1", json={}).status_code == 400
    assert client.put(f"{base}/users/u-1", json={"title": "Comptable"}).status_code == 200
    connecteur.update_account.assert_awaited_once_with("u-1", {"title": "Comptable"})
    assert client.post(f"{base}/users", json={
        "username": "alice", "firstname": "Alice", "lastname": "Martin",
    }).json()["oid"] == "u-1"
    connecteur.create_account.assert_awaited_once_with("alice", {"firstname": "Alice", "lastname": "Martin"})
    assert client.post(f"{base}/users/u-1/disable").json()["success"]
    assert client.post(f"{base}/users/u-1/enable").json()["success"]
    assert client.post(f"{base}/users/u-1/roles/r-1").json()["success"]
    assert client.delete(f"{base}/users/u-1/roles/r-1").json()["success"]
    assert client.delete(f"{base}/users/u-1").json()["success"]


def test_provision_secours_respecte_arret_et_trace_resultats(console, monkeypatch):
    client, principal = console
    url = "/api/v1/provision/midpoint/users/alice/roles/rh"
    audit = SimpleNamespace(get_system_state=AsyncMock(return_value="false"), record=AsyncMock())
    service = SimpleNamespace(
        assign_role=AsyncMock(return_value=True), remove_role=AsyncMock(return_value=True),
        list_users=AsyncMock(return_value=[{"name": "alice"}]),
        get_user=AsyncMock(return_value={"name": "alice"}),
        get_user_shadows=AsyncMock(return_value=[{"resource": "LDAP"}]),
        get_roles=AsyncMock(return_value=[{"name": "rh"}]),
        get_resources=AsyncMock(return_value=[{"name": "LDAP"}]),
    )
    monkeypatch.setattr(settings, "MIDPOINT_ENABLED", True)
    monkeypatch.setattr(provision, "AuditService", lambda session: audit)
    monkeypatch.setattr(provision, "get_midpoint_provision_service", AsyncMock(return_value=service))

    assert client.post(url).status_code == 503
    service.assign_role.assert_not_called()
    audit.get_system_state.return_value = "true"
    for methode, operation in [("POST", "assigned"), ("DELETE", "removed")]:
        assert client.request(methode, url).json()["success"] is True
        assert audit.record.await_args.args[1] == f"role_{operation}_out_of_circuit"
        assert audit.record.await_args.kwargs["actor"] == principal["username"]
    service.assign_role.return_value = False
    assert client.post(url).status_code == 500
    principal["roles"] = ["auditor"]
    assert client.delete(url).status_code == 403
    base = "/api/v1/provision/midpoint"
    assert client.get(f"{base}/users").json()["count"] == 1
    assert client.get(f"{base}/users/alice").json()["provisioned_to"] == 1
    assert client.get(f"{base}/roles").json()["roles"] == [{"name": "rh"}]
    assert client.get(f"{base}/resources").json()["resources"] == [{"name": "LDAP"}]
    service.get_user.return_value = None
    assert client.get(f"{base}/users/absent").status_code == 404
    monkeypatch.setattr(settings, "MIDPOINT_ENABLED", False)
    assert client.get(f"{base}/users").status_code == 400


def test_synchronisation_planifiee_compte_les_resultats(monkeypatch):
    monkeypatch.setattr(scheduler_service, "require_writes", AsyncMock())
    import asyncio

    store = scheduler_service.SchedulerStore()
    monkeypatch.setattr(scheduler_service, "scheduler_store", store)
    store.set("scheduled_jobs", {"test": {"status": "idle"}})
    odoo = SimpleNamespace(
        list_employees=AsyncMock(return_value=[
            {"name": "Alice Martin", "email": "alice@example.test"},
            {"name": "Bilal Durand", "department_normalized": "it", "job_title": "developer"},
            {"name": "Charlie", "email": "charlie@example.test"},
        ]),
        get_expired_contracts=AsyncMock(return_value=[
            {"employee": {"name": "Alice Martin", "user_id": 1}, "contract": {"date_end": "2023-01-01"}},
            {"employee": {"name": "Charlie"}, "contract": {"date_end": "2023-01-01"}},
        ]), disable_account=AsyncMock(),
    )
    ldap = SimpleNamespace(add_to_group=AsyncMock(return_value=True), disable_account=AsyncMock())
    mid = SimpleNamespace(
        get_all_accounts=AsyncMock(return_value=[{"name": "alicemartin", "email": "alice@example.test"}]),
        create_account=AsyncMock(side_effect=[{"status": "created"}, RuntimeError("panne simulée")]),
        assign_role_by_name=AsyncMock(return_value=True), disable_account=AsyncMock(),
    )
    monkeypatch.setattr("app.connectors.odoo_connector.OdooConnector", lambda: odoo)
    monkeypatch.setattr("app.connectors.ldap_connector.LDAPConnector", lambda: ldap)
    monkeypatch.setattr("app.services.midpoint_client.MidPointClient", lambda: mid)
    service = scheduler_service.ScheduledSyncService()

    result = asyncio.run(service._execute_odoo_midpoint_sync("test"))

    assert (result["synced"], result["skipped"], result["errors"]) == (1, 1, 1)
    assert store.get("sync_history") == [result]
    assert service.get_job("test")["status"] == "idle"
    assert mid.create_account.await_args_list[0].args[0]["username"] == "bilaldurand"
    assert any(appel.args == ("bilaldurand", "Employees") for appel in ldap.add_to_group.await_args_list)

    contrats = asyncio.run(service._execute_contract_expiration_check("test-contrats"))
    assert contrats["deactivated"] == 2
    assert store.get("contract_check_history") == [contrats]
    odoo.disable_account.assert_awaited_once_with("1")
    assert [appel.args[0] for appel in mid.disable_account.await_args_list] == ["alicemartin", "charlie"]


def test_surveillance_valide_action_proposee_et_cree_une_demande(console, monkeypatch):
    from app.api import monitoring

    client, principal = console
    constat_id = "00000000-0000-4000-8000-000000000001"
    operation_id = "00000000-0000-4000-8000-000000000002"
    url = f"/api/v1/monitoring/findings/{constat_id}/open-request"
    constat = {
        "status": "open", "kind": "accumulation", "summary": "Droits conservés",
        "proposed_action": {
            "type": "open_request", "choices": ["ancien-role"],
            "request": {"request_type": "mover", "account_id": "alice", "department": "FIN"},
        },
    }
    get_finding = AsyncMock(return_value=constat)
    creer = AsyncMock(return_value={"id": operation_id})
    lier = AsyncMock(return_value={"status": "action_opened"})
    analyser = AsyncMock()
    monkeypatch.setattr(monitoring.monitoring, "get_finding", get_finding)
    monkeypatch.setattr(monitoring.monitoring, "link_request", lier)
    monkeypatch.setattr(monitoring, "RequestService", lambda session: SimpleNamespace(create=creer))
    monkeypatch.setattr(monitoring, "AuditService", lambda session: SimpleNamespace(record=AsyncMock()))
    monkeypatch.setattr(monitoring.risk, "assess_in_background", analyser)

    assert client.post(url, json={"roles_to_remove": ["autre-role"]}).status_code == 422
    creer.assert_not_called()
    reponse = client.post(url, json={"roles_to_remove": ["ancien-role"]})
    assert reponse.status_code == 201, reponse.text
    assert reponse.json()["finding"]["status"] == "action_opened"
    demande = creer.await_args.args[0]
    assert demande.roles_to_remove == ["ancien-role"] and "Droits conservés" in demande.justification
    assert lier.await_args.args[1:] == (constat_id, principal["username"], operation_id)
    analyser.assert_awaited_once_with(operation_id)
    constat["status"] = "dismissed"
    assert client.post(url, json={}).status_code == 409


def test_api_agent_expose_la_trace_au_bon_utilisateur(console, monkeypatch):
    from app.api import agent

    client, principal = console
    run_id = "00000000-0000-4000-8000-000000000001"
    get_run = AsyncMock(return_value={"id": run_id, "user": "demandeur"})
    trouver = AsyncMock(return_value={"id": run_id})
    monkeypatch.setattr(agent.agent, "get_run", get_run)
    monkeypatch.setattr(agent.agent, "investigate", trouver)
    monkeypatch.setattr(agent.monitoring, "get_finding", AsyncMock(return_value={
        "details": {"username": "alice"}, "summary": "Écart à examiner", "kind_label": "Écart",
        "proposed_action": {"type": "reconcile", "label": "Ouvrir la réconciliation"},
    }))
    assert client.post("/api/v1/agent/investigate", json={"finding_id": run_id}).json() == {"id": run_id}
    assert trouver.await_args.kwargs["subject"] == "alice"
    assert trouver.await_args.kwargs["next_step"] == "Ouvrir la réconciliation"
    assert client.get(f"/api/v1/agent/runs/{run_id}").status_code == 200
    principal["roles"] = ["manager"]
    assert client.get(f"/api/v1/agent/runs/{run_id}").status_code == 403
    principal["username"] = "demandeur"
    assert client.get(f"/api/v1/agent/runs/{run_id}").status_code == 200
    get_run.return_value = None
    assert client.get(f"/api/v1/agent/runs/{run_id}").status_code == 404


def test_api_admin_compte_demandes_deja_approuvees(console, monkeypatch):
    import httpx

    from app.api import admin

    client, _ = console
    metrics = {"operations": {"by_status": {"APPROVED": 2, "IN_PROGRESS": 1}}, "workflows": {"pending": 3}}
    service = SimpleNamespace(
        get_metrics=AsyncMock(return_value=metrics), get_system_state=AsyncMock(return_value="false"),
    )
    client_http = httpx.AsyncClient
    monkeypatch.setattr(admin, "AuditService", lambda session: service)
    monkeypatch.setattr(admin.redis_client, "health_check", AsyncMock(return_value={"status": "degraded"}))
    monkeypatch.setattr("app.connectors.ldap_connector.LDAPConnector.test_connection", AsyncMock(return_value=True))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: client_http(
        transport=httpx.MockTransport(lambda requete: httpx.Response(200)), **options,
    ))

    assert client.get("/api/v1/admin/metrics").json() == metrics
    reponse = client.get("/api/v1/admin/status").json()
    assert reponse["provisioning_enabled"] is False
    assert (reponse["pending_operations"], reponse["pending_approvals"]) == (3, 3)
    assert reponse["services_status"]["redis"] == "degraded"
    assert reponse["services_status"]["midpoint"] == "healthy"


def test_api_ia_distingue_sortie_json_et_appels_outils(console, monkeypatch):
    from app.api import ai
    from app.ai.llm_client import LLMUnavailable, ProviderConfig

    client, _ = console
    service = SimpleNamespace(
        provider=AsyncMock(return_value=ProviderConfig("local", "http://localhost/v1", "fictif", "")),
        complete_json=AsyncMock(return_value=(SimpleNamespace(ok=True, message="Prêt"), {"latency_ms": 5})),
        chat_with_tools=AsyncMock(return_value=({"tool_calls": []}, {"latency_ms": 7})),
    )
    monkeypatch.setattr(ai, "LLMClient", lambda session: service)
    reponse = client.post("/api/v1/ai/test").json()
    assert reponse["ok"] and not reponse["tools_ok"] and reponse["tools_error"]
    service.chat_with_tools.return_value = ({"tool_calls": [
        {"name": "consulter_compte", "arguments": {"login": "fictif"}},
    ]}, {"latency_ms": 7})
    assert client.post("/api/v1/ai/test").json()["tools_ok"]
    service.complete_json.side_effect = LLMUnavailable("fournisseur indisponible")
    assert client.post("/api/v1/ai/test").json()["ok"] is False


def test_arret_interdit_les_mutations_midpoint_et_la_notification(console, monkeypatch):
    client, _ = console
    monkeypatch.setattr("app.services.audit_service.AuditService.get_system_state", AsyncMock(return_value="false"))
    connector = AsyncMock()
    monkeypatch.setattr(midpoint, "_connector", connector)
    monkeypatch.setattr(settings, "WEBHOOK_TOKEN", "jeton-de-test")
    process = AsyncMock()
    monkeypatch.setattr(webhooks, "process_user_change", process)
    assert client.post("/api/v1/midpoint/users/u-1/disable").status_code == 503
    connector.disable_account.assert_not_awaited()
    response = client.post("/api/v1/webhooks/midpoint/user-change",
                           headers={"X-Gateway-Webhook-Token": "jeton-de-test"},
                           json={"event": "change", "operation": "update", "user": {"name": "unit"}})
    assert response.status_code == 503
    process.assert_not_awaited()
