"""Contrats des services de sécurité et des adaptateurs de cibles."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.ai.risk import rule_score
from app.services import auth_service, reconciliation_service
from app.services.target_propagation import IntranetTarget, KeycloakTarget


def test_authentification_inconnue_verifie_un_hash_factice(monkeypatch):
    verifier = Mock(return_value=False)
    monkeypatch.setattr(auth_service, "verify_password", verifier)
    session = SimpleNamespace(execute=AsyncMock(return_value=Mock(first=Mock(return_value=None))), commit=AsyncMock())
    with pytest.raises(auth_service.LoginError):
        asyncio.run(auth_service.authenticate(session, "inconnu", "fictif"))
    verifier.assert_called_once_with("fictif", auth_service._DUMMY_HASH)
    session.commit.assert_not_called()


def test_authentification_compte_actif_reinitialise_les_echecs(monkeypatch):
    compte = SimpleNamespace(
        username="alice", roles=["hr", "manager"], locked_until=None, failed_login_count=2, is_active=True,
        password_hash="hash-fictif", must_change_password=True,
    )
    monkeypatch.setattr(auth_service, "verify_password", Mock(return_value=True))
    session = SimpleNamespace(
        execute=AsyncMock(side_effect=[Mock(first=Mock(return_value=compte)), None]),
        commit=AsyncMock(),
    )
    resultat = asyncio.run(auth_service.authenticate(session, "alice", "fictif"))
    assert resultat == {"username": "alice", "roles": ["hr", "manager"], "must_change_password": True}
    assert "failed_login_count = 0" in str(session.execute.await_args.args[0])
    session.commit.assert_awaited_once()


def test_reconciliation_normalise_et_transmet_droit_au_connecteur(monkeypatch):
    connecteur = SimpleNamespace(
        list_accounts=AsyncMock(return_value=[{"uid": "alice", "mail": "alice@example.test"}, {"mail": "sans-nom"}]),
        add_to_group=AsyncMock(return_value=True), remove_from_group=AsyncMock(return_value=True),
        create_account=AsyncMock(return_value={"name": "alice"}), delete_account=AsyncMock(return_value=True),
        disable_account=AsyncMock(return_value=True), update_account=AsyncMock(return_value=True),
    )
    chercher = Mock(return_value=connecteur)
    monkeypatch.setattr("app.connectors.connector_factory.ConnectorFactory", lambda: SimpleNamespace(get_connector=chercher))
    ecart = {
        "target_system": "ldap", "account_name": "alice",
        "expected": {"entitlement": "ldap:nouveau", "email": "alice@example.test"},
        "actual": {"entitlement": "ldap:ancien"},
    }
    comptes = asyncio.run(reconciliation_service.live_source("ldap"))
    assert [c.account_name for c in comptes] == ["alice"]
    for action, methode, arguments, options in [
        ("grant", connecteur.add_to_group, ("alice", "nouveau"), {}),
        ("revoke", connecteur.remove_from_group, ("alice", "ancien"), {}),
        # LDAP : un compte deja present est accepte, ses groupes sont ensuite retablis.
        ("create", connecteur.create_account, ("alice", {"email": "alice@example.test"}), {"if_absent": True}),
        ("update", connecteur.update_account, ("alice", {"email": "alice@example.test"}), {}),
        ("disable", connecteur.disable_account, ("alice",), {}),
        ("delete", connecteur.delete_account, ("alice",), {}),
    ]:
        assert asyncio.run(reconciliation_service.connector_resolver(action, ecart))["result"]
        methode.assert_awaited_once_with(*arguments, **options)
    assert all(appel.args == ("LDAP",) for appel in chercher.call_args_list)


def test_intranet_ferme_connexion_apres_operations(monkeypatch):
    connexion = SimpleNamespace(
        fetchrow=AsyncMock(return_value={"id": 1, "is_active": True}),
        fetch=AsyncMock(return_value=[{"name": "lire"}]), close=AsyncMock(), execute=AsyncMock(),
    )
    monkeypatch.setattr("asyncpg.connect", AsyncMock(return_value=connexion))
    cible = IntranetTarget()

    async def parcours():
        assert await cible.find("alice") == {"id": 1, "active": True}
        await cible.create("alice", {"first_name": "Alice"})
        await cible.grant("alice", {"lire", "modifier"})
        assert await cible.current_rights("alice") == {"lire"}
        await cible.revoke("alice", {"modifier", "lire"})
        await cible.set_active("alice", False)
        await cible.delete("alice")

    asyncio.run(parcours())
    assert connexion.close.await_count == 7
    assert connexion.execute.await_args_list[0].args[1:4] == ("alice", "alice@example.com", "Alice")
    retrait = next(c.args for c in connexion.execute.await_args_list if c.args[0].startswith("DELETE FROM user_permissions"))
    assert retrait[1:] == ("alice", ["lire", "modifier"])


def test_keycloak_cible_reutilise_jeton_et_mappe_les_roles(monkeypatch):
    cible = KeycloakTarget()
    cible.base = "https://keycloak.test"
    requetes = []
    roles = set()

    def reponse(requete):
        requetes.append(requete)
        chemin = requete.url.path
        if chemin.endswith("/token"):
            return httpx.Response(200, json={"access_token": "jeton-fictif"})
        assert requete.headers["Authorization"] == "Bearer jeton-fictif"
        if requete.method == "GET":
            if chemin.endswith("/users"):
                return httpx.Response(200, json=[{"id": "u-1"}] if requete.url.params["username"] == "alice" else [])
            if chemin.endswith("/roles/lire") and not roles:
                return httpx.Response(404)
            return httpx.Response(200, json=[{"name": "lire"}] if chemin.endswith("/realm") else {"id": "r-1", "name": "lire"})
        if chemin.endswith("/roles"):
            roles.add(json.loads(requete.content)["name"])
        return httpx.Response(204)

    client_http = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: client_http(
        transport=httpx.MockTransport(reponse), **options,
    ))

    async def parcours():
        assert await cible.find("absent") is None
        await cible.create("alice", {"first_name": "Alice"})
        await cible.grant("alice", {"lire"})
        assert await cible.current_rights("alice") == {"lire"}
        await cible.revoke("alice", {"lire"})
        await cible.set_active("alice", False)
        await cible.delete("alice")

    asyncio.run(parcours())
    assert sum(r.url.path.endswith("/token") for r in requetes) == 1
    assert roles == {"lire"}
    liaisons = [r for r in requetes if r.url.path.endswith("/role-mappings/realm") and r.method != "GET"]
    assert [(r.method, json.loads(r.content)) for r in liaisons] == [
        ("POST", [{"id": "r-1", "name": "lire"}]), ("DELETE", [{"id": "r-1", "name": "lire"}]),
    ]


def test_risque_applique_les_seuils_de_rarete_et_le_plancher_sod():
    faits = {
        "request": {"type": "access", "self_request": True},
        "requested_roles": [{"role": "paie", "sensitivity": "medium"}],
        "peers": {"count": 10, "roles": {"paie": {"share": 0.2}}},
        "history": [{"role": "paie", "approved": 1, "rejected": 2}],
        "unknown_roles": [], "suspicious_text": [],
        "sod_conflicts": [{"rule": "Séparation paie", "severity": "critical"}],
    }
    resultat = rule_score(faits)
    assert resultat["score"] == resultat["floor"] == 85
    assert {"peers_uncommon", "history_rejected", "self_request", "sod"} <= {
        facteur["code"] for facteur in resultat["factors"]
    }
    faits["peers"]["count"] = 2
    assert "peers_uncommon" not in {facteur["code"] for facteur in rule_score(faits)["factors"]}


def test_connecteurs_distinguent_reponse_sql_erp_et_midpoint(monkeypatch):
    from app.models.connector import ConnectorSubtype, ConnectorType
    from app.services.connector_management_service import ConnectorManagementService

    sql = SimpleNamespace(fetchval=AsyncMock(return_value="PostgreSQL fictif"), close=AsyncMock())
    erp = SimpleNamespace(version=lambda: {"server_version": "test"}, authenticate=lambda *args: 7)
    monkeypatch.setattr("asyncpg.connect", AsyncMock(return_value=sql))
    monkeypatch.setattr("xmlrpc.client.ServerProxy", lambda url: erp)
    code_http = 200

    def reponse(requete):
        assert requete.url.path == "/ws/rest/self"
        return httpx.Response(code_http, json={"user": {"name": "test"}})

    client_http = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: client_http(
        transport=httpx.MockTransport(reponse), **options,
    ))
    service = ConnectorManagementService(None)
    postgres = asyncio.run(service.test_connection_preview(
        ConnectorType.SQL, ConnectorSubtype.POSTGRESQL, {},
    ))
    assert postgres.success and postgres.details["version"] == "PostgreSQL fictif"
    sql.close.assert_awaited_once()
    odoo = asyncio.run(service.test_connection_preview(
        ConnectorType.ERP, ConnectorSubtype.ODOO, {"url": "https://odoo.test"},
    ))
    assert odoo.success and odoo.details["uid"] == 7
    midpoint = asyncio.run(service.test_connection_preview(
        ConnectorType.IGA, ConnectorSubtype.MIDPOINT, {"url": "https://midpoint.test"},
    ))
    assert midpoint.success and "test" in midpoint.message
    code_http = 401
    refus = asyncio.run(service.test_connection_preview(
        ConnectorType.IGA, ConnectorSubtype.MIDPOINT, {"url": "https://midpoint.test"},
    ))
    assert not refus.success and "401" in refus.message
