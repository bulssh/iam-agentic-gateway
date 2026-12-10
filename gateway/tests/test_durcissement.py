"""Couverture HTTP et tests d'authentification sur une base de recette isolée."""
import asyncio
import hmac
import os
import re
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import admin
from app.core.config import settings
from app.core.database import get_session
from app.main import app
from app.services.auth_service import LoginError
from app.services.user_service import UserService

TOKEN_URL = "/api/v1/admin/token"


@pytest.mark.parametrize(("path", "status"), [("/health", 200), ("/openapi.json", 200), ("/absent", 404)])
def test_headers_sur_reponses_api(path, status):
    response = TestClient(app).get(path)
    assert response.status_code == status
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_hsts_uniquement_en_https_et_si_active(monkeypatch):
    http = TestClient(app, base_url="http://gateway.test")
    https = TestClient(app, base_url="https://gateway.test")
    monkeypatch.setattr(settings, "HSTS_MAX_AGE_SECONDS", 0)
    assert "Strict-Transport-Security" not in https.get("/health").headers
    monkeypatch.setattr(settings, "HSTS_MAX_AGE_SECONDS", 31536000)
    assert "Strict-Transport-Security" not in http.get("/health").headers
    assert https.get("/health").headers["Strict-Transport-Security"] == "max-age=31536000"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/docs/oauth2-redirect"])
def test_documentation_autorise_ses_scripts_avec_un_nonce(path):
    client = TestClient(app)
    first, second = client.get(path), client.get(path)
    assert first.status_code == second.status_code == 200
    nonce = re.search(r"'nonce-([\w-]+)'", first.headers["Content-Security-Policy"])
    assert nonce and nonce[0] not in second.headers["Content-Security-Policy"]
    scripts = re.findall(r"<script\b[^>]*>", first.text)
    assert scripts and all(f'nonce="{nonce[1]}"' in script for script in scripts)
    assert "'unsafe-inline'" not in first.headers["Content-Security-Policy"].split("script-src", 1)[1].split(";")[0]
    assert first.headers["X-Frame-Options"] == "DENY"


def test_reponse_500_conserve_les_en_tetes(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: object())
    monkeypatch.setattr(admin, "consume_login_attempt", AsyncMock(return_value=None))
    monkeypatch.setattr(admin, "authenticate", AsyncMock(side_effect=RuntimeError("panne simulée")))
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(TOKEN_URL, data={"username": "alice", "password": "test"})
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["X-Frame-Options"] == "DENY"


@pytest.fixture
def postgres(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL non défini")
    engine = create_async_engine(url, poolclass=NullPool)
    suffix = uuid4().hex[:8]
    hosts = [f"2001:db8:{suffix[:4]}:{suffix[4:]}::{index}" for index in range(1, 4)]
    account = f"durcissement-{suffix}"

    async def session_override():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    def key(host):
        return hmac.digest(settings.JWT_SECRET_KEY.encode(), host.encode(), "sha256").hex()

    async def cleanup():
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM login_rate_limits WHERE client_key = ANY(:keys)"),
                               {"keys": [key(host) for host in hosts]})
            await conn.execute(text("DELETE FROM gateway_users WHERE username = :name"), {"name": account})
        await engine.dispose()

    monkeypatch.setitem(app.dependency_overrides, get_session, session_override)
    try:
        yield engine, account, hosts, key
    finally:
        asyncio.run(cleanup())


def client_for(host):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(host, 8001)), base_url="http://gateway.test",
    )


def test_quota_atomique_par_adresse_et_renouvellement(postgres, monkeypatch):
    engine, account, hosts, key = postgres
    monkeypatch.setattr(settings, "LOGIN_RATE_LIMIT", 3)
    monkeypatch.setattr(settings, "LOGIN_RATE_WINDOW_SECONDS", 60)
    authenticate = AsyncMock(side_effect=LoginError)
    monkeypatch.setattr(admin, "authenticate", authenticate)

    async def scenario():
        body = {"username": account, "password": "fictif"}
        async with client_for(hosts[0]) as client:
            responses = await asyncio.gather(*(client.post(TOKEN_URL, data=body) for _ in range(5)))
            assert sorted(r.status_code for r in responses) == [401, 401, 401, 429, 429]
            assert all(1 <= int(r.headers["Retry-After"]) <= 60 for r in responses if r.status_code == 429)
            assert authenticate.await_count == 3
            async with client_for(hosts[1]) as other:
                assert (await other.post(TOKEN_URL, data=body)).status_code == 401
            async with engine.begin() as conn:
                await conn.execute(text("UPDATE login_rate_limits SET expires_at = now() WHERE client_key = :client"),
                                   {"client": key(hosts[0])})
            assert (await client.post(TOKEN_URL, data=body)).status_code == 401

    asyncio.run(scenario())


def test_cinq_echecs_concurrents_verrouillent_le_compte(postgres, monkeypatch):
    engine, account, hosts, _ = postgres
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILURES", 5)
    monkeypatch.setattr(settings, "LOGIN_LOCK_MINUTES", 15)
    password = "Mot-de-passe-Test-2026"

    async def scenario():
        async with AsyncSession(engine) as session:
            await UserService(session).create_user(
                username=account, email=f"{account}@example.test",
                password=password, roles=["manager"], must_change_password=False,
            )
        async with client_for(hosts[2]) as client:
            wrong = {"username": account, "password": "incorrect"}
            correct = {"username": account, "password": password}
            for _ in range(2):
                response = await client.post(TOKEN_URL, data=wrong)
                assert response.status_code == 401
            assert (await client.post(TOKEN_URL, data=correct)).status_code == 200

            failures = await asyncio.gather(*(client.post(TOKEN_URL, data=wrong) for _ in range(5)))
            assert all(r.status_code == 401 for r in failures)
            locked = await client.post(TOKEN_URL, data=correct)
            assert locked.status_code == 401 and locked.json() == failures[0].json()

            async with engine.begin() as conn:
                result = await conn.execute(
                    text("SELECT locked_until > now(), failed_login_count FROM gateway_users WHERE username = :name"),
                    {"name": account},
                )
                assert result.one() == (True, 0)
                await conn.execute(text("UPDATE gateway_users SET locked_until = now() WHERE username = :name"),
                                   {"name": account})
            assert (await client.post(TOKEN_URL, data=correct)).status_code == 200

    asyncio.run(scenario())
