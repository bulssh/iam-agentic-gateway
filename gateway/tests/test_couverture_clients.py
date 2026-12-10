"""Contrats des clients externes, avec réponses simulées et sans réseau."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.ai import embeddings, llm_client
from app.services.midpoint_client import MidPointClient
from app.services.midpoint_provision_service import MidPointProvisionService
from app.models.provision import OperationType, ProvisioningRequest, TargetSystem


def test_embeddings_charges_une_fois_et_convertis(monkeypatch, tmp_path):
    import fastembed

    class Modele:
        @staticmethod
        def list_supported_models():
            return [{"model": "fictif", "dim": 2}]

        def __init__(self, nom, cache_dir):
            chargements.append((nom, cache_dir))

        def embed(self, textes):
            return [SimpleNamespace(tolist=lambda: [0.25, 0.75]) for _ in textes]

    chargements = []
    monkeypatch.setattr(fastembed, "TextEmbedding", Modele)
    moteur = embeddings.FastEmbedder("fictif", str(tmp_path))

    async def calculer():
        return await asyncio.gather(moteur.embed(["un", "deux"]), moteur.embed(["trois"]))

    assert asyncio.run(calculer()) == [[[0.25, 0.75], [0.25, 0.75]], [[0.25, 0.75]]]
    assert chargements == [("fictif", str(tmp_path))]
    assert moteur.dim == 2
    with pytest.raises(ValueError, match="non pris en charge"):
        embeddings.FastEmbedder("absent")


def test_embeddings_indisponibles_sans_tentative_repetee(monkeypatch):
    chargeur = Mock(side_effect=RuntimeError("modèle absent"))
    monkeypatch.setattr(embeddings, "FastEmbedder", chargeur)
    monkeypatch.setattr(embeddings, "_embedder", None)
    monkeypatch.setattr(embeddings, "_failed", False)

    assert embeddings.get_embedder() is None
    assert embeddings.get_embedder() is None
    chargeur.assert_called_once()
    embeddings.set_embedder("modèle de remplacement")
    assert embeddings.get_embedder() == "modèle de remplacement"


def test_client_llm_normalise_les_appels_outils_locaux(monkeypatch):
    def reponse(requete):
        assert requete.url.path == "/v1/chat/completions"
        corps = json.loads(requete.content)
        assert corps["tools"] == [{"type": "function"}]
        assert "tool_choice" not in corps
        assert "Authorization" not in requete.headers
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
            {"function": {"name": "lire", "arguments": '{"id": "test"}'}},
            {"id": "b", "function": {"name": "chercher", "arguments": {"q": "FIN"}}},
        ]}}], "usage": {"prompt_tokens": 12}})

    monkeypatch.setattr(llm_client, "transport", httpx.MockTransport(reponse))
    fournisseur = llm_client.ProviderConfig("local", "http://localhost:11434/v1", "fictif", "")
    client = llm_client.LLMClient(None, fournisseur)
    monkeypatch.setattr(client, "_log", AsyncMock())
    quota = AsyncMock(side_effect=AssertionError("quota appelé pour le modèle local"))
    monkeypatch.setattr(client, "usage", quota)

    message, meta = asyncio.run(client.chat_with_tools("test", [], [{"type": "function"}]))

    assert message == {"content": "", "tool_calls": [
        {"id": "call_0", "name": "lire", "arguments": {"id": "test"}},
        {"id": "b", "name": "chercher", "arguments": {"q": "FIN"}},
    ]}
    assert meta["local"] and meta["prompt_tokens"] == 12
    quota.assert_not_called()
    assert client._log.await_args.args[2] == "ok"


@pytest.mark.parametrize(("statut", "contenu", "exception", "trace"), [
    (400, "tool_use_failed", llm_client.LLMInvalidOutput, "invalid_output"),
    (429, "quota", llm_client.LLMUnavailable, "rate_limited"),
    (503, "service indisponible", llm_client.LLMUnavailable, "error"),
    (200, '{"choices": []}', llm_client.LLMInvalidOutput, "invalid_output"),
])
def test_client_llm_trace_les_erreurs(monkeypatch, statut, contenu, exception, trace):
    monkeypatch.setattr(llm_client, "transport", httpx.MockTransport(
        lambda requete: httpx.Response(statut, text=contenu),
    ))
    client = llm_client.LLMClient(
        None, llm_client.ProviderConfig("local", "http://localhost/v1", "fictif", ""),
    )
    monkeypatch.setattr(client, "_log", AsyncMock())

    with pytest.raises(exception):
        asyncio.run(client.chat_with_tools("test", [], []))

    assert client._log.await_args.args[2] == trace


def test_client_midpoint_lit_et_modifie_les_comptes():
    utilisateur = {"user": {"oid": "u-1", "name": "alice", "givenName": "Alice",
                            "activation": {"administrativeStatus": "disabled"}}}
    modifications = []

    def reponse(requete):
        methode, chemin = requete.method, requete.url.path
        if methode == "GET":
            if chemin == "/ws/rest/users":
                return httpx.Response(200, json={"object": {"object": utilisateur}})
            if chemin == "/ws/rest/users/u-1":
                return httpx.Response(200, json=utilisateur)
            if chemin == "/ws/rest/users/inconnu":
                return httpx.Response(404)
            if chemin == "/ws/rest/roles":
                return httpx.Response(200, json={"object": [{"name": "rh"}]})
            return httpx.Response(200)
        corps = json.loads(requete.content) if requete.content else None
        modifications.append((methode, chemin, corps))
        if chemin == "/ws/rest/users/search":
            return httpx.Response(200, json={"object": [utilisateur]})
        if chemin == "/ws/rest/roles/search":
            return httpx.Response(200, json={"object": {"object": {"role": {"oid": "r-1", "name": "rh"}}}})
        if methode == "PATCH":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(204)

    async def parcours():
        client = MidPointClient()
        client._client = httpx.AsyncClient(base_url="http://midpoint.test", transport=httpx.MockTransport(reponse))
        try:
            assert await client.test_connection()
            comptes = await client.get_all_accounts()
            assert [(u["id"], u["name"], u["active"]) for u in comptes] == [("u-1", "alice", False)]
            assert await client.get_account("u-1") == comptes[0]
            assert await client.get_account("inconnu") is None
            assert await client.get_roles() == [{"name": "rh"}]
            assert await client.search_users("ali", limit=3) == comptes
            assert (await client.create_account({"username": "alice", "firstname": "Alice"}))["status"] == "created"
            assert await client.update_account("u-1", {"title": "Comptable"}) == {"ok": True}
            assert await client.disable_account("alice")
            assert await client.enable_account("alice")
            assert await client.assign_role_by_name("alice", "rh")
            assert await client.remove_role("u-1", "r-1")
            assert await client.delete_account("u-1")
        finally:
            await client.close()

    asyncio.run(parcours())
    assert ("POST", "/ws/rest/users/search", {"query": {"filter": {"text": "ali"}}, "paging": {"maxSize": 3}}) in modifications
    assert ("PATCH", "/ws/rest/users/u-1", {"modifications": [
        {"op": "replace", "path": "/title", "value": "Comptable"},
    ]}) in modifications
    assert ("POST", "/ws/rest/users/u-1/assignments", {
        "assignment": {"targetRef": {"oid": "r-1", "type": "RoleType"}},
    }) in modifications


def test_client_midpoint_conserve_le_statut_de_conflit():
    async def appel():
        client = MidPointClient()
        async with httpx.AsyncClient(
            base_url="http://midpoint.test", transport=httpx.MockTransport(lambda req: httpx.Response(409)),
        ) as transport:
            client._client = transport
            assert (await client.create_account({"name": "existant"}))["status"] == "already_exists"
            assert not await client.test_connection()

    asyncio.run(appel())


def test_provisionnement_route_les_operations_et_associe_les_roles(monkeypatch):
    connecteur = SimpleNamespace(
        test_connection=AsyncMock(return_value=True), create_account=AsyncMock(return_value={"oid": "u-1"}),
        assign_role=AsyncMock(return_value=True), update_account=AsyncMock(return_value={"modifie": True}),
        delete_account=AsyncMock(return_value=False), enable_account=AsyncMock(return_value=True),
        disable_account=AsyncMock(return_value=True), get_account=AsyncMock(return_value={"oid": "u-1"}),
        get_user_shadows=AsyncMock(return_value=[{"resource": "LDAP"}]),
        get_roles=AsyncMock(return_value=[{"name": "rh"}]), close=AsyncMock(),
    )
    monkeypatch.setattr("app.services.midpoint_provision_service.MidPointConnector", lambda: connecteur)
    service = MidPointProvisionService()

    async def parcours():
        for operation, attendu in [
            (OperationType.CREATE, {"oid": "u-1"}), (OperationType.UPDATE, {"modifie": True}),
            (OperationType.DISABLE, {"success": True, "account_id": "alice"}),
            (OperationType.ENABLE, {"success": True, "account_id": "alice"}),
            (OperationType.DELETE, {"success": False, "account_id": "alice"}),
        ]:
            demande = ProvisioningRequest(
                operation=operation, account_id="alice", target_systems=[TargetSystem.LDAP],
                attributes={"firstname": "Alice"},
            )
            assert await service.execute(demande) == attendu
        assert (await service.reconcile_user("alice"))["shadow_count"] == 1
        assert await service.get_roles() == [{"name": "rh"}]
        assert await service.is_available()
        await service.close()
        connecteur.get_account.return_value = None
        assert await service.reconcile_user("manquant") == {"error": "User not found"}

    asyncio.run(parcours())
    assert connecteur.test_connection.await_count == 2
    connecteur.close.assert_awaited_once()
    connecteur.create_account.assert_awaited_once_with(
        account_id="alice", attributes={"firstname": "Alice", "_roles": ["ldap-user"]},
    )
    connecteur.assign_role.assert_awaited_once_with("u-1", "ldap-user")

@pytest.mark.parametrize(("sous_type", "config", "propriete", "valeur"), [
    ("openldap", {"host": "annuaire.test", "port": 1389}, "host", "annuaire.test"),
    ("postgresql", {"host": "base.test", "port": 5432, "database": "intranet"},
     "jdbcUrlTemplate", "jdbc:postgresql://base.test:5432/intranet"),
])
def test_ressource_midpoint_convertit_configuration_et_lit_etat(monkeypatch, sous_type, config, propriete, valeur):
    from app.models.connector import ConnectorSubtype
    from app.services.midpoint_resource_service import MidPointResourceService

    ecritures = []

    def reponse(requete):
        chemin = requete.url.path
        if requete.method == "POST" and chemin.endswith("/test"):
            return httpx.Response(200, json={"status": "success"})
        if requete.method == "POST":
            ecritures.append(json.loads(requete.content))
            return httpx.Response(201, headers={"Location": "/ws/rest/resources/r-1"})
        if requete.method == "PATCH":
            ecritures.append(json.loads(requete.content))
            return httpx.Response(204)
        if requete.method == "DELETE":
            return httpx.Response(404)
        ressource = {"resource": {"oid": "r-1", "name": "annuaire", "connectorRef": {"oid": "c-1"}}}
        if chemin.endswith("/resources"):
            return httpx.Response(200, json={"object": {"object": ressource}})
        if chemin.endswith("/absente"):
            return httpx.Response(404)
        return httpx.Response(200, json=ressource)

    client_http = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: client_http(
        transport=httpx.MockTransport(reponse), **options,
    ))
    monkeypatch.setattr("app.core.config.settings", SimpleNamespace(
        MIDPOINT_URL="https://midpoint.test", MIDPOINT_VERIFY_TLS=True,
        MIDPOINT_USERNAME="test", MIDPOINT_USER="test", MIDPOINT_PASSWORD="fictif",
    ))
    service = MidPointResourceService()
    type_connecteur = ConnectorSubtype(sous_type)

    async def parcours():
        creation = await service.create_resource_in_midpoint("c-1", "annuaire", type_connecteur, config, "Annuaire")
        assert creation["success"] and creation["resource_oid"] == "r-1"
        assert (await service.update_resource_in_midpoint("r-1", type_connecteur, config))["success"]
        assert (await service.get_resource_status("r-1"))["name"] == "annuaire"
        assert (await service.get_resource_status("absente"))["exists"] is False
        assert (await service.test_resource_in_midpoint("r-1"))["success"]
        assert (await service.list_midpoint_resources())[0]["connectorRef"] == "c-1"
        assert (await service.delete_resource_in_midpoint("r-1"))["success"]

    asyncio.run(parcours())
    assert ecritures[0]["resource"]["connectorConfiguration"]["configurationProperties"][propriete] == valeur
    assert ecritures[1]["objectModification"]["itemDelta"][0]["value"][propriete] == valeur


def test_keycloak_webhook_provisionne_un_compte_de_test(monkeypatch):
    from app.api.webhooks import KeycloakProvisioner

    provisionneur = KeycloakProvisioner()
    provisionneur.base_url = "https://keycloak.test"
    requetes = []

    def reponse(requete):
        requetes.append(requete)
        if requete.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "jeton-fictif"})
        assert requete.headers["Authorization"] == "Bearer jeton-fictif"
        if requete.method == "GET":
            return httpx.Response(200, json=[{"id": "u-1"}] if len(requetes) > 4 else [])
        return httpx.Response({"POST": 201, "PUT": 204, "DELETE": 204}[requete.method])

    client_http = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda: client_http(transport=httpx.MockTransport(reponse)))

    async def parcours():
        personne = {"name": "alice", "givenName": "Alice"}
        assert (await provisionneur.provision_user(personne, "ADD"))["success"]
        assert (await provisionneur.provision_user(personne, "MODIFY"))["success"]
        assert (await provisionneur.provision_user(personne, "DELETE"))["success"]

    asyncio.run(parcours())
    actions = [r for r in requetes if not r.url.path.endswith("/token")]
    creation = next(r for r in actions if r.method == "POST")
    assert json.loads(creation.content)["credentials"][0]["temporary"] is True
    assert next(r for r in actions if r.method == "PUT").url.path.endswith("/users/u-1")
    assert next(r for r in actions if r.method == "DELETE").url.path.endswith("/users/u-1")
