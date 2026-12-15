"""Regles d'attributs (RGL-01 a RGL-03) : calcul des attributs, bac a sable, versions.

Les tests de bout en bout necessitent TEST_DATABASE_URL.
"""
import asyncio
import importlib.util
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.services.rule_engine import RuleError, normalize_name, render

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]


def run(coro):
    return asyncio.run(coro)


# --- Bac a sable (RGL-03) ---------------------------------------------------------

def test_calcul_simple_et_normalisation():
    assert normalize_name("  Élodie-Anne d'Arc ") == "elodie-anne-d-arc"
    assert render("{{ first_name | normalize_name }}.{{ last_name | normalize_name }}",
                  {"first_name": "Élodie", "last_name": "Dürand"}) == "elodie.durand"
    assert render("{{ first_name | title }} {{ last_name | upper }}",
                  {"first_name": "élodie", "last_name": "durand"}) == "Élodie DURAND"


@pytest.mark.parametrize("expression", [
    "{{ ''.__class__.__mro__[1].__subclasses__() }}",                 # remonter aux classes Python
    "{{ first_name.__class__.__init__.__globals__ }}",
    "{{ cycler.__init__.__globals__.os.popen('id').read() }}",       # objets globaux de Jinja retires
    "{% for i in range(10**9) %}x{% endfor %}",                       # boucle demesuree
    "{{ 'a' * 1000 }}",                                               # resultat trop long
    "{{ inconnu }}",                                                  # variable absente : erreur, pas vide
    "{% import 'os' as os %}",
    "x" * 501,
])
def test_expressions_dangereuses_refusees(expression):
    with pytest.raises(RuleError):
        render(expression, {"first_name": "Elodie"})


# --- De bout en bout (RGL-01, RGL-02) -------------------------------------------------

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
                                    "gateway_users, revoked_tokens, workflow_instances, "
                                    "approval_decisions CASCADE"))
            # Regles par defaut de la migration, versions comprises
            await conn.execute(text("DELETE FROM attribute_rule_versions WHERE version > 1"))
            await conn.execute(text("""
                UPDATE attribute_rules r SET expression = v.expression, priority = v.priority, is_active = true,
                       version = 1 FROM attribute_rule_versions v WHERE v.rule_id = r.id AND v.version = 1"""))
        await loader.run(ROOT / "datasets" / "synthetic", DB_URL, reset=False)
        async with AsyncSession(engine) as session:
            await ensure_bootstrap_admin(session)
            users = UserService(session)
            await users.set_password("admin", "Admin-Rules-2026x", must_change=False)
            for name, roles in (("rh", ["hr"]), ("ing", ["iam_engineer"])):
                await users.create_user(name, f"{name}@lab.local", "Password-2026x", roles, must_change_password=False)

    config.settings.BOOTSTRAP_ADMIN_PASSWORD = "Bootstrap-Admin-2026"
    run(setup())
    app.dependency_overrides[get_session] = session_override
    client = TestClient(app)

    def token(user, password="Password-2026x"):
        r = client.post("/api/v1/admin/token", data={"username": user, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    yield client, {"admin": token("admin", "Admin-Rules-2026x"), "rh": token("rh"), "ing": token("ing")}
    app.dependency_overrides.clear()
    config.settings.BOOTSTRAP_ADMIN_PASSWORD = ""


def joiner(client, h, first, last):
    r = client.post("/api/v1/requests/", headers=h["rh"], json={
        "request_type": "joiner", "first_name": first, "last_name": last, "department": "FIN",
        "job_title": "Comptable", "manager": "julie.bernard", "roles": ["employe"]})
    assert r.status_code == 201, r.text
    return r.json()


def test_arrivee_calculee_par_les_regles(env):
    client, h = env
    req = joiner(client, h, "Élodie", "Dürand")
    attrs = client.get(f"/api/v1/requests/{req['id']}", headers=h["rh"]).json()["input_attributes"]
    assert req["account_id"] == "elodie.durand" and attrs["email"] == "elodie.durand@example.com"
    assert attrs["display_name"] == "Élodie DÜRAND"
    assert attrs["target_attributes"]["ldap"] == {"uid": "elodie.durand", "cn": "Élodie DÜRAND",
                                                  "mail": "elodie.durand@example.com", "ou": "FIN"}
    assert attrs["target_attributes"]["odoo"]["login"] == "elodie.durand@example.com"
    # Homonyme d'une identite existante (julie.bernard) : identifiant rendu unique.
    twin = joiner(client, h, "Julie", "Bernard")
    assert twin["account_id"] == "julie.bernard2"
    twin_attrs = client.get(f"/api/v1/requests/{twin['id']}", headers=h["rh"]).json()["input_attributes"]
    assert twin_attrs["email"] == "julie.bernard2@example.com"


def test_modification_versionnee_restauration_et_droits(env):
    client, h = env
    rules = client.get("/api/v1/rules/?target_system=identity", headers=h["ing"]).json()
    email = next(r for r in rules if r["target_attribute"] == "email")
    # L'ingenieur IAM lit les regles mais ne les modifie pas.
    assert client.put(f"/api/v1/rules/{email['id']}", headers=h["ing"],
                      json={"expression": "{{ login }}@x.fr"}).status_code == 403
    bad = client.put(f"/api/v1/rules/{email['id']}", headers=h["admin"], json={"expression": "{{ login "})
    assert bad.status_code == 422
    r = client.put(f"/api/v1/rules/{email['id']}", headers=h["admin"],
                   json={"expression": "{{ login }}@groupe.example.com"})
    assert r.status_code == 200 and r.json()["version"] == 2
    req = joiner(client, h, "Hugo", "Lemaire")
    attrs = client.get(f"/api/v1/requests/{req['id']}", headers=h["rh"]).json()["input_attributes"]
    assert attrs["email"] == "hugo.lemaire@groupe.example.com"
    versions = client.get(f"/api/v1/rules/{email['id']}/versions", headers=h["ing"]).json()
    assert [v["version"] for v in versions] == [2, 1] and versions[0]["changed_by"] == "admin"
    restored = client.post(f"/api/v1/rules/{email['id']}/restore/1", headers=h["admin"]).json()
    assert restored["version"] == 3 and restored["expression"] == versions[1]["expression"]
    tried = client.post("/api/v1/rules/test", headers=h["ing"], json={
        "expression": "{{ login }}-{{ department | lower }}", "data": {"first_name": "Ana", "last_name": "Lopez",
                                                                      "department": "IT"}}).json()
    assert tried == {"success": True, "value": "ana.lopez-it", "error": None}
    unsafe = client.post("/api/v1/rules/test", headers=h["ing"], json={
        "expression": "{{ ''.__class__.__mro__ }}", "data": {}}).json()
    assert unsafe["success"] is False and "interdite" in unsafe["error"]
