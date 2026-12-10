"""
Fabrique des connecteurs directs vers les systemes cibles.

Utilisee par la reconciliation (lecture des comptes reels, resolution des ecarts). Les
connecteurs sont configures par config.py (.env) : LDAP, intranet (SQL), Odoo, MidPoint.
Les connecteurs saisis dans l'ecran Connecteurs sont geres par connector_management_service.
"""
from typing import Dict

import structlog

from app.connectors.base import BaseConnector
from app.connectors.ldap_connector import LDAPConnector
from app.connectors.midpoint_connector import MidPointConnector
from app.connectors.odoo_connector import OdooConnector
from app.connectors.sql_connector import SQLConnector

logger = structlog.get_logger()

_CONNECTORS = {
    "MIDPOINT": MidPointConnector,
    "LDAP": LDAPConnector,
    "AD": LDAPConnector,
    "SQL": SQLConnector,
    "INTRANET": SQLConnector,
    "ODOO": OdooConnector,
}


class ConnectorFactory:
    """Cree (une fois) et renvoie le connecteur d'un systeme cible."""

    _connectors: Dict[str, BaseConnector] = {}

    def get_connector(self, target_system: str) -> BaseConnector:
        target = target_system.upper()
        if target not in self._connectors:
            if target not in _CONNECTORS:
                raise ValueError(f"Pas de connecteur direct pour le systeme {target}")
            self._connectors[target] = _CONNECTORS[target]()
            logger.info("Connector created", target=target, type=self._connectors[target].__class__.__name__)
        return self._connectors[target]
