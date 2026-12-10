"""Enrichit le schéma OpenAPI avec les descriptions, exemples et erreurs du catalogue."""
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.api.openapi_catalog import OPERATIONS, Operation

API_PREFIX = "/api/v1"
ERROR_SCHEMA = {"type": "object", "properties": {"detail": {"type": "string"}}}


def _catalog_key(method: str, path: str) -> str:
    relative = path[len(API_PREFIX):] or "/" if path.startswith(API_PREFIX) else path
    return f"{method.upper()} {relative}"


def _enrich(operation: dict[str, Any], entry: Operation) -> None:
    operation["description"] = entry.description
    responses = operation.setdefault("responses", {})
    success = next((code for code in responses if code.startswith("2")), "200")
    content = responses.setdefault(success, {"description": "Succès"}).setdefault("content", {})
    content.setdefault("application/json", {})["example"] = entry.example
    for status, message in (entry.errors or {}).items():
        responses.setdefault(str(status), {
            "description": message,
            "content": {"application/json": {"schema": ERROR_SCHEMA, "example": {"detail": message}}},
        })
    body = operation.get("requestBody", {}).get("content", {}).get("application/json")
    if entry.body is not None and body is not None:
        body["example"] = entry.body


def documented_openapi(app: FastAPI) -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    for path, methods in schema.get("paths", {}).items():
        for method, operation in methods.items():
            entry = OPERATIONS.get(_catalog_key(method, path))
            if entry is not None:
                _enrich(operation, entry)
    app.openapi_schema = schema
    return schema


def install_openapi(app: FastAPI) -> None:
    app.openapi = lambda: documented_openapi(app)  # type: ignore[method-assign]
