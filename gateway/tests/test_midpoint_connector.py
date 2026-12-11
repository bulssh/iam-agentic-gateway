"""Connecteur MidPoint : une panne ne doit jamais passer pour un utilisateur absent.

Recette V3 du 11/12 : MidPoint coupé pendant une arrivée, l'annulation annonçait la suppression
de l'utilisateur alors que la recherche avait seulement échoué ; l'utilisateur restait dans MidPoint.
"""
import asyncio

import httpx

from app.connectors.midpoint_connector import MidPointConnector


def _connecteur(reponse):
    connecteur = MidPointConnector(url="http://midpoint.test", username="u", password="p")
    connecteur._client = httpx.AsyncClient(base_url="http://midpoint.test", transport=httpx.MockTransport(reponse))
    return connecteur


def test_suppression_echoue_si_midpoint_est_injoignable():
    def coupe(requete):
        raise httpx.ConnectError("All connection attempts failed")

    assert asyncio.run(_connecteur(coupe).delete_account("lea.fontaine")) is False


def test_suppression_echoue_si_la_recherche_est_refusee():
    assert asyncio.run(_connecteur(lambda requete: httpx.Response(503)).delete_account("lea.fontaine")) is False


def test_utilisateur_vraiment_absent_compte_comme_supprime():
    def vide(requete):
        assert requete.url.path == "/ws/rest/users/search"
        return httpx.Response(200, json={"object": {"object": []}})

    assert asyncio.run(_connecteur(vide).delete_account("lea.fontaine")) is True


def test_utilisateur_trouve_puis_supprime():
    appels = []

    def reponse(requete):
        appels.append((requete.method, requete.url.path))
        if requete.url.path == "/ws/rest/users/search":
            return httpx.Response(200, json={"object": {"object": [{"oid": "oid-1", "name": "lea.fontaine"}]}})
        return httpx.Response(204)

    assert asyncio.run(_connecteur(reponse).delete_account("lea.fontaine")) is True
    assert appels[-1] == ("DELETE", "/ws/rest/users/oid-1")
