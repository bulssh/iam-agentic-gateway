"""Connecteur LDAP face à un annuaire simulé qui applique le schéma OpenLDAP.

Les autres tests remplacent le connecteur par un double : ils n'ont pas vu qu'une recherche
demandant l'attribut « dn » est refusée par un vrai serveur (recette R04 du 11/12).
"""
import asyncio

from ldap3 import MOCK_SYNC, OFFLINE_SLAPD_2_4, Connection, Server

from app.connectors.ldap_connector import LDAPConnector

ADMIN = "cn=admin,dc=example,dc=com"


def _annuaire(connector):
    conn = Connection(Server("annuaire", get_info=OFFLINE_SLAPD_2_4), user=ADMIN, password="secret",
                      client_strategy=MOCK_SYNC)
    conn.strategy.add_entry(ADMIN, {"userPassword": "secret", "sn": "admin"})
    conn.bind()
    conn.strategy.add_entry(f"uid=clara.vidal,{connector.users_ou}",
                            {"uid": "clara.vidal", "objectClass": ["inetOrgPerson"], "sn": "Vidal", "cn": "Clara Vidal"})
    conn.strategy.add_entry(f"cn=grp-employes,{connector.groups_ou}",
                            {"cn": "grp-employes", "objectClass": ["groupOfNames"], "member": [ADMIN]})
    conn.unbind = lambda: True  # le connecteur ferme sa connexion ; on la garde pour vérifier
    return conn


def test_ajout_au_groupe_sur_un_annuaire_reel():
    connector = LDAPConnector()
    conn = _annuaire(connector)
    connector._get_connection = lambda: conn

    assert asyncio.run(connector.add_to_group("clara.vidal", "grp-employes")) is True
    assert asyncio.run(connector.get_groups("clara.vidal")) == ["grp-employes"]
    assert asyncio.run(connector.remove_from_group("clara.vidal", "grp-employes")) is True
    assert asyncio.run(connector.get_groups("clara.vidal")) == []
