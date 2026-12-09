"""Tests de fumee : l'application se charge et expose ses routes principales.

Le lifespan (connexion PostgreSQL, Redis, Qdrant) n'est pas execute :
TestClient est utilise sans bloc `with`.
"""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_routes_principales_exposees():
    paths = client.get("/openapi.json").json()["paths"]
    for prefix in ("/api/v1/ai", "/api/v1/provision", "/api/v1/workflow", "/api/v1/reconcile", "/api/v1/admin"):
        assert any(p.startswith(prefix) for p in paths), prefix


def test_routes_retirees_absentes():
    paths = client.get("/openapi.json").json()["paths"]
    for prefix in ("/api/v1/live", "/api/v1/permissions"):
        assert not any(p.startswith(prefix) for p in paths), prefix
