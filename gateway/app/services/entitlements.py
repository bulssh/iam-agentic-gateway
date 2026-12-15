"""Clé de comparaison, compatible avec les deux formats historiques du miroir."""


def qualified(system: str, value: str) -> str:
    prefix = system.lower() + ":"
    if value[:len(prefix)].lower() == prefix:
        return prefix + value[len(prefix):]
    return prefix + value


# Fragment constant pour identity_entitlements AS e. Aucun identifiant fourni par le client.
QUALIFIED_SQL = """(lower(e.target_system) || ':' ||
    CASE WHEN lower(left(e.entitlement, length(e.target_system) + 1)) = lower(e.target_system) || ':'
    THEN substr(e.entitlement, length(e.target_system) + 2) ELSE e.entitlement END)"""
