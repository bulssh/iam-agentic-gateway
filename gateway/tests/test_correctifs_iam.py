"""Contrats métier proposés. Exécuter depuis gateway, hors services distants."""
import asyncio
import re
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import ValidationError

from app.ai import llm_client as llm
from app.api.reconcile import ReconciliationRequest
from app.connectors.odoo_connector import OdooConnector
from app.services import reconciliation_service as rec
from app.services.identity_service import IdentityService
from app.services.request_service import (
    ACCOUNT_ID_PATTERN, AccessRequest, ExecutionRolledBack,
    midpoint_executor, suggest_account_id,
)
from app.services.target_propagation import TargetError, propagate
from app.services.workflow_engine import RequestType, WorkflowError


def test_temoin_arrivee():
    assert suggest_account_id("Éva", "Petit") == "eva.petit"


def test_D06_identifiant_valide_ou_demande_explicite():
    try:
        login = suggest_account_id("雨", "李")
    except (WorkflowError, ValueError):
        return
    assert login and re.fullmatch(ACCOUNT_ID_PATTERN, login), repr(login)


def test_D03_ajout_et_retrait_incompatibles():
    with pytest.raises(ValidationError):
        AccessRequest(request_type="mover", account_id="test", department="IT",
                      roles=["A"], roles_to_remove=["A"])


def test_D05_pas_de_supervision_de_soi():
    service = IdentityService(None)
    service.get = AsyncMock(return_value={
        "username": "unit", "manager": "cheffe", "status": "active",
        "first_name": "A", "last_name": "B", "department": "IT", "job_title": "Dev",
    })
    with pytest.raises(WorkflowError):
        asyncio.run(service.prepare(RequestType.MOVER, {
            "account_id": "unit", "manager": "unit", "department": "RD",
        }))


def test_R04_etat_intranet():
    acc = rec.normalize("intranet", {"username": "unit", "is_active": False})
    assert acc is not None and acc.active is False


def test_temoin_comparaison_sans_ecart():
    exp = rec.ExpectedAccount("1", "demo", "demo", "active", None, {"a"})
    real = rec.ActualAccount("demo", entitlements={"a"})
    assert rec.compare("ldap", [exp], [real], {}) == []


def test_R10_collision_signalee_dans_les_deux_ordres():
    exp = rec.ExpectedAccount("1", "demo", "demo", "active", None, {"a"})
    a = rec.ActualAccount("demo", entitlements={"a", "b"})
    b = rec.ActualAccount("DEMO", entitlements={"a"})

    def codes(rows):
        try:
            return sorted(x["discrepancy_type"] for x in rec.compare("ldap", [exp], rows, {}))
        except WorkflowError:
            return ["ambiguous"]

    first, second = codes([a, b]), codes([b, a])
    assert first == second and first, (first, second)


def test_R11_un_seul_passage_par_systeme():
    try:
        obj = ReconciliationRequest(target_systems=["ldap", "LDAP"])
    except ValidationError:
        return
    assert [s.lower() for s in obj.target_systems] == ["ldap"]


def test_R06_selection_exacte_ou_refus():
    connector = OdooConnector()
    connector._execute = Mock(return_value=[
        {"id": 3, "name": "Alias", "login": "test-alias", "active": True},
        {"id": 4, "name": "Exact", "login": "test", "active": True},
    ])
    result = asyncio.run(connector.get_account("test"))
    assert result is None or result["id"] == 4


def test_E07_conserver_les_suspensions_confirmees():
    mp, first, last = AsyncMock(), AsyncMock(), AsyncMock()
    mp.is_available.return_value = mp.user_exists.return_value = True
    mp.execute.return_value = {"success": True}
    first.find.return_value = last.find.return_value = {"active": True}
    last.set_active.side_effect = RuntimeError("panne simulée")

    async def deliver(*args, **kwargs):
        return await propagate(*args, targets={"odoo": first, "intranet": last}, **kwargs)

    try:
        asyncio.run(midpoint_executor(
            {"request_type": "leaver", "account_id": "unit", "input_attributes": {}},
            service=mp, load_identity=AsyncMock(return_value={"roles": []}),
            role_details=AsyncMock(return_value={}), propagate=deliver,
        ))
    except (ExecutionRolledBack, TargetError):
        pass
    assert last.set_active.await_count == 1
    assert [call.args[1] for call in first.set_active.await_args_list] == [False]
    assert [call.args[0].operation.value for call in mp.execute.await_args_list] == ["disable"]


def test_I03_erreur_de_format_controlee(monkeypatch):
    cfg = llm.ProviderConfig("test", "http://localhost:11434/v1", "stub", "")
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=[]))
    monkeypatch.setattr(llm, "transport", transport)
    client = llm.LLMClient(None, cfg)
    client._log = AsyncMock()
    with pytest.raises(llm.LLMError):
        asyncio.run(client._post("test", cfg, {}))


def test_E03_dates_invalides_et_format():
    for value in ("2026-02-31", "20260203", "demain"):
        with pytest.raises(ValidationError):
            AccessRequest(request_type="mover", account_id="unit", department="IT", start_date=value)


def test_U01_aucun_role_sur_un_depart():
    with pytest.raises(ValidationError):
        AccessRequest(request_type="leaver", account_id="unit", roles=["admin"])


@pytest.mark.asyncio
async def test_G01_arret_entre_deux_purges(monkeypatch):
    from app.services.audit_service import AuditService
    from app.services.request_service import purge_leavers

    deleter = AsyncMock(return_value={"success": True})
    marked = AsyncMock()
    monkeypatch.setattr(IdentityService, "due_for_deletion", AsyncMock(return_value=["a", "b"]))
    monkeypatch.setattr(IdentityService, "mark_deleted", marked)
    monkeypatch.setattr(AuditService, "get_system_state", AsyncMock(side_effect=["true", "false"]))
    monkeypatch.setattr(AuditService, "record", AsyncMock())
    assert await purge_leavers(AsyncMock(), deleter) == ["a"]
    marked.assert_awaited_once_with("a")
    deleter.assert_awaited_once_with("a")


@pytest.mark.asyncio
async def test_E06_purge_refusee_conserve_le_compte(monkeypatch):
    from app.services.audit_service import AuditService
    from app.services.request_service import purge_leavers

    marked = AsyncMock()
    monkeypatch.setattr(IdentityService, "due_for_deletion", AsyncMock(return_value=["a"]))
    monkeypatch.setattr(IdentityService, "mark_deleted", marked)
    monkeypatch.setattr(AuditService, "get_system_state", AsyncMock(return_value="true"))
    monkeypatch.setattr(AuditService, "record", AsyncMock())
    assert await purge_leavers(AsyncMock(), AsyncMock(return_value={"success": False})) == []
    marked.assert_not_awaited()


@pytest.mark.asyncio
async def test_E05_reprise_cible_obligatoire():
    first = AsyncMock()
    second = AsyncMock()
    first.find.side_effect = [{"active": True}, {"active": False}, {"active": False}]
    second.find.side_effect = [ConnectionError(), {"active": True}, {"active": False}]
    targets = {"odoo": first, "intranet": second}
    with pytest.raises(TargetError) as error:
        await propagate("leaver", "unit", {}, [], targets=targets)
    assert "intranet" in str(error.value)
    await propagate("leaver", "unit", {}, [], targets=targets)
    first.set_active.assert_awaited_once_with("unit", False)
    second.set_active.assert_awaited_once_with("unit", False)


@pytest.mark.asyncio
async def test_E05_relecture_exigee_et_suite_des_cibles():
    first, last = AsyncMock(), AsyncMock()
    first.find.return_value = {"id": 5, "active": True}
    last.find.side_effect = [{"id": 7, "active": True}, {"id": 7, "active": False}]
    with pytest.raises(TargetError):
        await propagate("leaver", "unit", {}, [], targets={"a": first, "b": last})
    last.set_active.assert_awaited_once_with("unit", False)


@pytest.fixture
def database():
    import os
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Base PostgreSQL de recette requise")
    return create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)


@pytest.mark.asyncio
async def test_R01_origine_persistee_et_R02_refus(monkeypatch, database):
    from sqlalchemy.ext.asyncio import AsyncSession
    from uuid import uuid4

    resolver = AsyncMock(return_value={"result": False})
    monkeypatch.setattr(rec, "resolver", resolver)
    async with AsyncSession(database) as session:
        service = rec.ReconciliationService(session)
        account = "test." + uuid4().hex[:12]
        source = rec.snapshot_source({"ldap": [{"uid": account}]})
        for kind in ("snapshot", "live"):
            job = await service.run(["ldap", "LDAP"], source, kind, "test")
            rows = await service.list_discrepancies(job_id=job["id"])
            disc = next(d for d in rows if d["account_name"] == account)
            if kind == "snapshot":
                for action in ("disable", "import"):
                    with pytest.raises(WorkflowError) as error:
                        await service.resolve(disc["id"], action, "test")
                    assert error.value.status_code == 409
                    await session.rollback()
                assert disc["allowed_actions"] == ["ignore"]
                resolver.assert_not_awaited()
                ignored = await service.resolve(disc["id"], "ignore", "test", "Simulation")
                assert ignored["status"] == "ignored"
            else:
                result = await service.resolve(disc["id"], "disable", "test")
                assert result["status"] == "failed"
                resolver.assert_awaited_once()


@pytest.mark.asyncio
async def test_D01_sod_et_pairs_equivalents(database):
    import json
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.ai.risk import gather_facts

    async with AsyncSession(database) as s:
        tag = uuid4().hex[:10]
        person, peer, issuer, approver = [x + tag for x in ("hr", "it", "create", "pay")]
        a, b = "odoo:" + issuer, "odoo:" + approver
        for username in (person, peer):
            await s.execute(text("INSERT INTO identities(username, department) VALUES (:u, :d)"),
                            {"u": username, "d": tag})
        for role, right in ((issuer, a), (approver, b)):
            await s.execute(text("INSERT INTO business_roles(name, entitlements) VALUES (:r, CAST(:e AS jsonb))"),
                            {"r": role, "e": json.dumps([right])})
        await s.execute(text("""
            INSERT INTO sod_rules(name, entitlement_a, entitlement_b, severity, explanation)
            VALUES (:tag, :a, :b, 'critical', 'test')
        """), {"tag": tag, "a": a, "b": b})
        ids = IdentityService(s)
        await ids.apply(RequestType.ACCESS, {"account_id": person, "roles": [issuer]})
        await ids.apply(RequestType.ACCESS, {"account_id": peer, "roles": [approver]})
        op = dict(id=str(uuid4()), request_type="access", account_id=person, input_attributes={"roles": [approver]})
        for _ in range(2):
            facts = await gather_facts(s, op)
            assert [v["rule"] for v in facts["sod_conflicts"]] == [tag]
            assert facts["peers"]["roles"][approver]["holders"] == 1
            await s.execute(text("""
                UPDATE identity_entitlements SET entitlement = target_system || ':' || entitlement
                WHERE account_name IN (:person, :peer) AND strpos(entitlement, ':') = 0
            """), {"person": person, "peer": peer})


@pytest.mark.asyncio
async def test_E01_deux_lectures_une_execution(database, monkeypatch):
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.request_service import RequestService
    from app.services.audit_service import AuditService

    tag = uuid4().hex[:12]
    name, manager, role = "id" + tag, "mg" + tag, "rl" + tag
    monkeypatch.setattr(AuditService, "get_system_state", AsyncMock(return_value="true"))
    async with AsyncSession(database) as session:
        await session.execute(text("INSERT INTO identities(username) VALUES (:m)"), {"m": manager})
        await session.execute(text("INSERT INTO identities(username, manager_id) "
                                   "SELECT :n, id FROM identities WHERE username = :m"), {"n": name, "m": manager})
        await session.execute(text("INSERT INTO business_roles(name, entitlements) VALUES (:r, '[]')"), {"r": role})
        op = await RequestService(session).create(
            AccessRequest(request_type="access", account_id=name, roles=[role], justification="test"), manager)
        await session.execute(text("UPDATE workflow_instances SET status='approved' WHERE operation_id=:id"),
                              {"id": op["id"]})
        await session.execute(text("UPDATE provisioning_operations SET status='APPROVED' WHERE id=:id"),
                              {"id": op["id"]})
        await session.commit()

    gate, execute = asyncio.Barrier(2), AsyncMock(return_value={})

    class Synchronized(RequestService):
        async def get(self, operation_id):
            data = await super().get(operation_id)
            if data["status"] == "APPROVED":
                await gate.wait()
            return data

    async def worker():
        async with AsyncSession(database) as session:
            try:
                return (await Synchronized(session, executor=execute).execute(op["id"]))["status"]
            except WorkflowError as error:
                return str(error.status_code)

    outcomes = await asyncio.wait_for(asyncio.gather(worker(), worker()), timeout=15)
    assert sorted(outcomes) == ["409", "SUCCESS"]
    execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_I01_echec_seconde_action_annule_la_premiere(database):
    import json
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.ai.agent import decide_plan

    tag = uuid4().hex[:12]
    name, manager, role = "id" + tag, "mg" + tag, "rl" + tag
    async with AsyncSession(database) as s:
        await s.execute(text("INSERT INTO identities(username) VALUES (:m)"), {"m": manager})
        await s.execute(text("INSERT INTO identities(username, manager_id) "
                             "SELECT :n, id FROM identities WHERE username = :m"), {"n": name, "m": manager})
        await s.execute(text("INSERT INTO business_roles(name, entitlements) VALUES (:r, '[]')"), {"r": role})
        run_id = (await s.execute(text("INSERT INTO agent_runs(kind, goal, on_behalf_of) "
                                       "VALUES ('copilot', 'test', 'op') RETURNING id"))).scalar_one()
        actions = [dict(request_type="access", account_id=u, roles=[role], reason="test")
                   for u in (name, "absent" + tag)]
        plan_id = (await s.execute(text("""
            INSERT INTO action_plans(agent_run_id, requested_by, request_text, actions)
            VALUES (:run, 'op', 'test', CAST(:actions AS jsonb)) RETURNING id
        """), {"run": run_id, "actions": json.dumps(actions)})).scalar_one()
        await s.commit()
        with pytest.raises(WorkflowError) as err:
            await decide_plan(s, str(plan_id), {"username": "op"}, True)
        assert err.value.status_code == 404
        await s.rollback()
        assert (await s.execute(text("SELECT status FROM action_plans WHERE id=:p"), {"p": plan_id})).scalar() == "proposed"
        assert not (await s.execute(text("SELECT 1 FROM provisioning_operations WHERE account_id=:n"),
                                    {"n": name})).first()


def test_G08_limite_utf8():
    from app.core.security import password_policy_error

    assert password_policy_error("é" * 35 + "a1") is None
    assert password_policy_error("é" * 36 + "1") is not None


@pytest.mark.asyncio
async def test_G05_refus_sans_attendre_la_tache_planifiee(database):
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.request_service import RequestService

    tag = uuid4().hex[:12]
    name, manager, role = "id" + tag, "mg" + tag, "rl" + tag
    async with AsyncSession(database) as s:
        await s.execute(text("INSERT INTO identities(username) VALUES (:m)"), {"m": manager})
        await s.execute(text("INSERT INTO identities(username, manager_id) "
                             "SELECT :n, id FROM identities WHERE username = :m"), {"n": name, "m": manager})
        await s.execute(text("INSERT INTO business_roles(name, entitlements) VALUES (:r, '[]')"), {"r": role})
        execute = AsyncMock(return_value={})
        service = RequestService(s, execute)
        doc = await service.create(
            AccessRequest(request_type="access", account_id=name, roles=[role], justification="test"), "op")
        await s.execute(text("UPDATE workflow_instances SET expires_at = now() - interval '1 minute' "
                             "WHERE operation_id = :op"), {"op": doc["id"]})
        await s.commit()
        with pytest.raises(WorkflowError) as err:
            await service.decide(doc["workflow"]["id"], {"username": manager, "roles": ["manager"]}, True, None)
        assert err.value.status_code == 409
        execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_G06_depart_sans_superieur_circuit_rh(database):
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.request_service import RequestService

    name = "test." + uuid4().hex[:10]
    async with AsyncSession(database) as session:
        await session.execute(text("INSERT INTO identities(username) VALUES (:u)"), {"u": name})
        doc = await RequestService(session).create(
            AccessRequest(request_type="leaver", account_id=name), "op")
        assert doc["workflow"]["current_level_role"] == "hr"


@pytest.mark.asyncio
async def test_A04_sonde_negative(monkeypatch):
    from app.api.admin import get_connectors_status

    for name in ("ldap", "sql", "odoo"):
        cls = {"ldap": "LDAP", "sql": "SQL", "odoo": "Odoo"}[name]
        monkeypatch.setattr(f"app.connectors.{name}_connector.{cls}Connector.test_connection",
                            AsyncMock(return_value=False))
    statuses = await get_connectors_status()
    assert {v["status"] for v in statuses.values()} == {"error"}


@pytest.mark.asyncio
async def test_E05_echec_stocke_sans_vider_le_miroir(database, monkeypatch):
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.request_service import RequestService
    from app.services.audit_service import AuditService

    tag = uuid4().hex[:12]
    name, manager = "dep" + tag, "mg" + tag
    monkeypatch.setattr(AuditService, "get_system_state", AsyncMock(return_value="true"))
    target = AsyncMock()
    target.find.side_effect = ConnectionError("hors ligne")

    async def executor(op):
        return {"targets": await propagate("leaver", op["account_id"], {}, [], targets={"intranet": target})}

    async with AsyncSession(database) as s:
        await s.execute(text("INSERT INTO identities(username) VALUES (:m)"), {"m": manager})
        await s.execute(text("INSERT INTO identities(username, manager_id) "
                             "SELECT :n, id FROM identities WHERE username = :m"), {"n": name, "m": manager})
        await s.execute(text("""
            INSERT INTO identity_entitlements(identity_id, target_system, account_name, entitlement, source)
            SELECT id, 'intranet', username, 'read', 'role' FROM identities WHERE username = :n
        """), {"n": name})
        service = RequestService(s, executor)
        doc = await service.create(AccessRequest(request_type="leaver", account_id=name), "op")
        result = await service.decide(doc["workflow"]["id"], {"username": "rh", "roles": ["hr"]}, True, None)
        assert result["status"] == "FAILED"
        assert "intranet" in result["execution_result"]["targets"]
        assert (await IdentityService(s).get(name))["status"] == "active"
        assert len(await IdentityService(s).entitlements(name)) == 1
        target.find.side_effect = [{"id": 8, "active": True}, {"id": 8, "active": False}]
        assert (await service.execute(doc["id"]))["status"] == "SUCCESS"
        assert (await IdentityService(s).get(name))["status"] == "disabled"
        assert await IdentityService(s).entitlements(name) == []


@pytest.mark.asyncio
async def test_depart_absent_de_midpoint_et_ldap_cloture_en_succes(database, monkeypatch):
    """Recette 15/12 : l'executeur renvoyait midpoint sous forme de texte et la demande restait IN_PROGRESS."""
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.services.request_service import RequestService
    from app.services.audit_service import AuditService

    tag = uuid4().hex[:12]
    name, manager = "abs" + tag, "mg" + tag
    monkeypatch.setattr(AuditService, "get_system_state", AsyncMock(return_value="true"))

    class AbsentMidPoint:
        async def is_available(self):
            return True

        async def user_exists(self, account):
            return False

    target = AsyncMock()
    target.find.return_value = None

    async def lookup(account):
        return False

    async def executor(op):
        async def prop(request_type, account, person, granted, revoked=(), undo=None):
            return await propagate(request_type, account, person, granted, revoked,
                                   targets={"intranet": target}, undo=undo)
        return await midpoint_executor(op, service=AbsentMidPoint(), propagate=prop, ldap_lookup=lookup)

    async with AsyncSession(database) as s:
        await s.execute(text("INSERT INTO identities(username) VALUES (:m)"), {"m": manager})
        await s.execute(text("INSERT INTO identities(username, manager_id) "
                             "SELECT :n, id FROM identities WHERE username = :m"), {"n": name, "m": manager})
        service = RequestService(s, executor)
        doc = await service.create(AccessRequest(request_type="leaver", account_id=name), "op")
        result = await service.decide(doc["workflow"]["id"], {"username": "rh", "roles": ["hr"]}, True, None)
        assert result["status"] == "SUCCESS"
        assert result["execution_result"]["targets"]["midpoint"] == "compte absent (MidPoint et OpenLDAP)"
        assert (await IdentityService(s).get(name))["status"] == "disabled"
