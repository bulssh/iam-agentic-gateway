"""SEC-05 / SEC-06 / SEC-01 : secrets des connecteurs chiffres, colonnes SQL controlees, pas de mot de passe fixe.

Le test de bout en bout necessite TEST_DATABASE_URL.
"""
import asyncio
import os
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import config, crypto

DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def cle():
    original = config.settings.APP_ENCRYPTION_KEY
    config.settings.APP_ENCRYPTION_KEY = Fernet.generate_key().decode()
    yield
    config.settings.APP_ENCRYPTION_KEY = original


def test_scellement_aller_retour(cle):
    sealed = crypto.seal("s3cret")
    assert sealed.startswith(crypto.SEALED_PREFIX) and "s3cret" not in sealed
    assert crypto.seal(sealed) == sealed  # pas de double chiffrement
    assert crypto.unseal_config({"host": "ldap", "bind_password": sealed}) == {"host": "ldap", "bind_password": "s3cret"}


def test_sans_cle_pas_de_stockage_en_clair():
    original = config.settings.APP_ENCRYPTION_KEY
    config.settings.APP_ENCRYPTION_KEY = ""
    try:
        with pytest.raises(crypto.EncryptionUnavailable):
            crypto.seal("s3cret")
    finally:
        config.settings.APP_ENCRYPTION_KEY = original


def test_colonnes_sql_refusees():
    from app.connectors.connector_factory import DynamicConnector

    # Refus avant toute connexion : un objet vide suffit comme instance.
    result = asyncio.run(DynamicConnector._provision_sql(object(), "create", {"login": "a", "id) VALUES (1); DROP TABLE users; --": "b"}))
    assert result["success"] is False and "refuses" in result["error"]


def test_aucun_mot_de_passe_fixe_pour_keycloak():
    source = (Path(__file__).resolve().parents[1] / "app" / "api" / "webhooks.py").read_text()
    assert "changeme" not in source


def test_secrets_chiffres_en_base(cle):
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL non defini")
    from app.models.connector import ConnectorCreate, ConnectorUpdate
    from app.services.connector_management_service import ConnectorManagementService

    async def scenario():
        engine = create_async_engine(DB_URL, poolclass=NullPool)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await session.execute(text("DELETE FROM connector_configurations WHERE name = 'ldap-secret-test'"))
            await session.commit()
            service = ConnectorManagementService(session)
            created = await service.create_connector(ConnectorCreate(
                name="ldap-secret-test", connector_type="ldap", connector_subtype="openldap",
                display_name="LDAP test", configuration={"host": "ldap", "bind_dn": "cn=admin", "bind_password": "Pw-1"},
                auto_create_in_midpoint=False), created_by="test")
            raw = (await session.execute(text("SELECT configuration FROM connector_configurations WHERE id = :id"),
                                         {"id": created.id})).scalar_one()
            assert raw["bind_password"].startswith(crypto.SEALED_PREFIX) and "Pw-1" not in str(raw)
            assert (await service.get_connector_config(created.id))["bind_password"] == "Pw-1"
            assert created.configuration["bind_password"] == "••••••••"

            # Un formulaire renvoie le masque : le secret ne change pas
            await service.update_connector(created.id, ConnectorUpdate(
                configuration={"host": "ldap2", "bind_password": "••••••••"}), updated_by="test")
            assert (await service.get_connector_config(created.id))["bind_password"] == "Pw-1"
            # Nouveau secret : chiffre a son tour
            await service.update_connector(created.id, ConnectorUpdate(configuration={"bind_password": "Pw-2"}),
                                           updated_by="test")
            raw = (await session.execute(text("SELECT configuration FROM connector_configurations WHERE id = :id"),
                                         {"id": created.id})).scalar_one()
            assert raw["host"] == "ldap2" and "Pw-2" not in str(raw)
            assert (await service.get_connector_config(created.id))["bind_password"] == "Pw-2"
            await service.delete_connector(created.id)
        await engine.dispose()

    asyncio.run(scenario())


def test_xmlrpc_durci():
    import xmlrpc.client

    import app  # noqa: F401  (applique le correctif au chargement)

    bombe = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>'
             '<methodResponse><params><param><value><string>&b;</string></value></param></params></methodResponse>')
    with pytest.raises(Exception):
        xmlrpc.client.loads(bombe)
