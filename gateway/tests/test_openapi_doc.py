"""La documentation OpenAPI porte les descriptions, exemples et erreurs du catalogue."""
from fastapi.testclient import TestClient

from app.api.openapi_catalog import OPERATIONS
from app.api.openapi_doc import _catalog_key
from app.main import app

schema = TestClient(app).get("/openapi.json").json()


def test_chaque_entree_du_catalogue_correspond_a_une_route():
    keys = {_catalog_key(method, path) for path, methods in schema["paths"].items() for method in methods}
    assert set(OPERATIONS) - keys == set()


def test_exemples_et_erreurs_publies():
    approve = schema["paths"]["/api/v1/workflow/instances/{instance_id}/approve"]["post"]
    assert approve["description"].startswith("Approuve le niveau courant")
    assert approve["responses"]["200"]["content"]["application/json"]["example"]["status"] == "SUCCESS"
    assert approve["responses"]["409"]["content"]["application/json"]["example"] == {"detail": "Demande deja close"}
    assert approve["requestBody"]["content"]["application/json"]["example"]["comments"]


def test_route_racine_documentee():
    assert schema["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]["example"]["status"] == "healthy"
