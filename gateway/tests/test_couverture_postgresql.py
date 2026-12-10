"""Parcours HTTP persistés sur une base de test migrée."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import connectors, requests
from app.core.config import settings
from app.core.database import get_session
from app.core.security import get_current_user
from app.main import app


@pytest.fixture
def recette_sql(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL non défini")
    engine = create_async_engine(url, poolclass=NullPool)
    suffixe = uuid4().hex[:8]
    principal = {"username": f"test-{suffixe}", "roles": ["admin"]}

    async def session():
        async with AsyncSession(engine, expire_on_commit=False) as instance:
            yield instance

    async def nettoyer():
        async with engine.begin() as conn:
            await conn.execute(text("""
                DELETE FROM workflow_instances WHERE operation_id IN (
                    SELECT id FROM provisioning_operations WHERE requested_by = :acteur
                )
            """), {"acteur": principal["username"]})
            await conn.execute(text("DELETE FROM provisioning_operations WHERE requested_by = :acteur"),
                               {"acteur": principal["username"]})
            await conn.execute(text("DELETE FROM identities WHERE username = :nom"),
                               {"nom": f"miroir-{suffixe}"})
            await conn.execute(text("DELETE FROM gateway_users WHERE username = :nom"),
                               {"nom": f"compte-{suffixe}"})
            await conn.execute(text("DELETE FROM attribute_rules WHERE target_attribute = :nom"),
                               {"nom": f"test_{suffixe}"})
            await conn.execute(text("DELETE FROM connector_configurations WHERE name = :nom"),
                               {"nom": f"ldap-{suffixe}"})
        await engine.dispose()

    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: principal)
    monkeypatch.setitem(app.dependency_overrides, get_session, session)
    try:
        yield TestClient(app), suffixe
    finally:
        asyncio.run(nettoyer())


def test_connecteur_et_ressource_midpoint_ont_des_etats_distincts(recette_sql, monkeypatch):
    client, suffixe = recette_sql
    base = "/api/v1/connectors"
    nom = f"ldap-{suffixe}"
    annuaire = Mock()
    monkeypatch.setattr("ldap3.Connection", annuaire)
    monkeypatch.setattr(settings, "APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    midpoint = SimpleNamespace(
        create_resource_in_midpoint=AsyncMock(return_value={"success": True, "resource_oid": "r-1"}),
        update_resource_in_midpoint=AsyncMock(return_value={"success": False, "error": "panne simulée"}),
        get_resource_status=AsyncMock(return_value={"exists": True}),
        test_resource_in_midpoint=AsyncMock(return_value={"success": True}),
        delete_resource_in_midpoint=AsyncMock(return_value={"success": True}),
        list_midpoint_resources=AsyncMock(return_value=[{"oid": "r-1"}]),
    )
    monkeypatch.setattr(connectors, "midpoint_resource_service", midpoint)
    donnees = {
        "name": nom, "display_name": "Annuaire test", "connector_type": "ldap", "connector_subtype": "openldap",
        "configuration": {"host": "ldap.test", "bind_dn": "cn=test", "bind_password": "fictif",
                          "base_dn": "dc=example,dc=test"},
        "auto_create_in_midpoint": False,
    }
    assert any(item["subtype"] == "openldap" for item in client.get(f"{base}/types").json())
    assert client.post(f"{base}/test-preview", json=donnees).json()["success"]
    cree = client.post(f"{base}/", json=donnees)
    assert cree.status_code == 200, cree.text
    identifiant = cree.json()["id"]
    fiche = f"{base}/{identifiant}"
    assert client.get(fiche).json()["name"] == nom
    assert "fictif" not in client.get(fiche).text
    assert any(item["name"] == nom for item in client.get(f"{base}/?connector_type=ldap&is_active=true").json())
    assert client.get(f"{fiche}/midpoint-status").json()["synced"] is False
    assert client.post(f"{fiche}/test-midpoint-resource").status_code == 400
    assert client.post(f"{fiche}/test").json()["success"]
    assert client.get(f"{base}/health").json()[nom]["status"] == "healthy"
    assert client.post(f"{base}/health-check").json()["results"][identifiant]["success"]
    assert client.put(fiche, json={"display_name": "Répertoire test"}).json()["display_name"] == "Répertoire test"
    assert client.post(f"{fiche}/sync-to-midpoint").json()["resource_oid"] == "r-1"
    assert midpoint.create_resource_in_midpoint.await_args.kwargs["connector_config"]["bind_password"] == "fictif"
    assert client.get(f"{fiche}/midpoint-status").json()["synced"] is True
    assert client.post(f"{fiche}/test-midpoint-resource").json()["success"]
    assert client.post(f"{fiche}/sync-to-midpoint").json()["error"] == "panne simulée"
    assert client.get(f"{base}/midpoint/resources").json()["count"] == 1
    assert client.delete(f"{fiche}/midpoint-resource").json()["success"]
    assert client.post(f"{fiche}/toggle?is_active=false").json()["is_active"] is False
    assert nom not in client.get(f"{base}/health").json()
    assert client.delete(fiche).status_code == 200
    assert client.get(fiche).status_code == 404


def test_regle_attribut_versionnee_et_restaurable(recette_sql):
    client, suffixe = recette_sql
    base = "/api/v1/rules"
    attribut = f"test_{suffixe}"
    cree = client.post(f"{base}/", json={
        "target_system": "ldap", "target_attribute": attribut, "expression": "{{ first_name|lower }}",
    })
    assert cree.status_code == 201, cree.text
    identifiant = cree.json()["id"]
    fiche = f"{base}/{identifiant}"
    assert client.get(fiche).json()["version"] == 1
    assert client.put(fiche, json={"expression": "{{ first_name|upper }}"}).json()["version"] == 2

    def calculer():
        return client.post(f"{base}/test", json={"data": {"first_name": "Alice"}, "targets": ["ldap"]}).json()

    assert calculer()["attributes"]["ldap"][attribut] == "ALICE"
    assert [v["version"] for v in client.get(f"{fiche}/versions").json()] == [2, 1]
    assert client.post(f"{fiche}/restore/99").status_code == 422
    assert client.post(f"{fiche}/restore/1").json()["version"] == 3
    assert calculer()["attributes"]["ldap"][attribut] == "alice"


def test_compte_console_est_filtre_par_role_et_desactivable(recette_sql):
    client, suffixe = recette_sql
    base = "/api/v1/users"
    nom = f"compte-{suffixe}"
    fiche = f"{base}/{nom}"
    cree = client.post(f"{base}/", json={
        "username": nom, "email": f"{nom}@example.test", "password": "Temporaire_Test_19!", "roles": ["manager"],
    })
    assert cree.status_code == 201, cree.text
    assert client.get(fiche).json()["must_change_password"]
    assert any(u["username"] == nom for u in client.get(f"{base}/by-role/manager").json())
    assert client.patch(fiche, json={"full_name": "Alice Martin"}).json()["full_name"] == "Alice Martin"
    assert client.put(f"{fiche}/roles", json=["auditor"]).json()["roles"] == ["auditor"]
    assert client.post(f"{fiche}/revoke-sessions").status_code == 200
    assert client.delete(fiche).status_code == 200
    assert client.get(fiche).json()["is_active"] is False


def test_identite_synchronisee_et_workflow_annule(recette_sql, monkeypatch):
    client, suffixe = recette_sql
    nom = f"miroir-{suffixe}"
    midpoint = SimpleNamespace(
        test_connection=AsyncMock(return_value=True), close=AsyncMock(), get_all_accounts=AsyncMock(return_value=[
            {"id": str(uuid4()), "name": nom, "firstname": "Élodie", "lastname": "Martin", "department": "FIN"},
        ]),
    )
    monkeypatch.setattr("app.services.midpoint_client.MidPointClient", lambda: midpoint)
    monkeypatch.setattr(requests.risk, "assess_in_background", AsyncMock())
    assert client.post("/api/v1/identities/sync").json()["created"] == 1
    midpoint.close.assert_awaited_once()
    assert client.get(f"/api/v1/identities/{nom}").json()["first_name"] == "Élodie"
    assert client.get("/api/v1/identities/missing").status_code == 404

    demande = {"request_type": "joiner", "first_name": f"Test{suffixe}", "last_name": "Martin",
               "department": "FIN", "job_title": "Comptable", "manager": nom}
    reponse = client.post("/api/v1/requests/", json=demande)
    assert reponse.status_code == 201, reponse.text
    operation = reponse.json()
    assert client.post("/api/v1/requests/", json=demande).status_code == 409
    assert client.get("/api/v1/requests/?mine=true").json()[0]["id"] == operation["id"]
    assert client.get(f"/api/v1/requests/{operation['id']}/risk").status_code == 204
    workflow = operation["workflow"]["id"]
    url = f"/api/v1/workflow/instances/{workflow}"
    assert client.get(url).json()["can_decide"] is False
    assert client.post(f"{url}/cancel").status_code == 200
    assert client.get(url).json()["status"] == "cancelled"
    assert client.post(f"{url}/cancel").status_code == 409
