"""Propagation d'une demande approuvee vers les applications du labo : Odoo, Keycloak, intranet.

MidPoint gere l'annuaire (ressource OpenLDAP : compte et groupes, par les inducements des roles
metier). Les applications n'ont pas de connecteur MidPoint 4.4 livre avec l'image (XML-RPC pour
Odoo, API d'administration pour Keycloak) : la gateway les alimente elle-meme, juste apres
MidPoint, a partir des droits des roles metier (prefixes « odoo: », « keycloak: », « intranet: »).

- Odoo     : utilisateur res.users (login = identifiant), droits = groupes Odoo du meme nom.
- Keycloak : utilisateur du realm KEYCLOAK_REALM, droits = roles de realm du meme nom.
- Intranet : ligne de la table users, droits = table permissions / user_permissions.

Pour un départ, une cible requise non vérifiée bloque la clôture. Les autres types de
demande signalent une cible injoignable dans le résultat sans faire échouer la demande. Un refus d'un systeme joignable fait echouer la demande : les etapes deja
faites font alors l’objet d’une tentative d’annulation (PRV-05, voir request_service.midpoint_executor).
"""
from __future__ import annotations

import asyncio
import xmlrpc.client  # nosec B411 (defusedxml.xmlrpc applique au demarrage)
from typing import Any, Dict, Iterable, List, Optional, Protocol, Set

import httpx
import structlog

from app.core.config import settings
from app.services.write_guard import require_writes

logger = structlog.get_logger()

APP_SYSTEMS = ("odoo", "keycloak", "intranet")


def rights_by_system(entitlements: Iterable[str]) -> Dict[str, Set[str]]:
    """{"odoo": {"account.invoice.read"}, ...} pour les systemes applicatifs."""
    out: Dict[str, Set[str]] = {}
    for ent in entitlements:
        system, _, right = str(ent).partition(":")
        if system in APP_SYSTEMS and right:
            out.setdefault(system, set()).add(right)
    return out


class AppTarget(Protocol):
    async def find(self, account: str) -> Optional[Dict[str, Any]]: ...
    async def create(self, account: str, person: Dict[str, Any]) -> None: ...
    async def delete(self, account: str) -> None: ...
    async def current_rights(self, account: str) -> Set[str]: ...
    async def set_active(self, account: str, active: bool) -> None: ...
    async def grant(self, account: str, rights: Set[str]) -> None: ...
    async def revoke(self, account: str, rights: Set[str]) -> None: ...


# --- Odoo (XML-RPC) -------------------------------------------------------------

class OdooTarget:
    def __init__(self):
        self.url, self.db = settings.ODOO_URL, settings.ODOO_DB
        self.user, self.password = settings.ODOO_USER, settings.ODOO_PASSWORD
        self._uid: Optional[int] = None

    def _call(self, model: str, method: str, *args, **kwargs):
        if self._uid is None:
            common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
            self._uid = common.authenticate(self.db, self.user, self.password, {})
            if not self._uid:
                raise RuntimeError("authentification Odoo refusee")
        models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")
        return models.execute_kw(self.db, self._uid, self.password, model, method, list(args), kwargs)

    async def _run(self, *args, **kwargs):
        return await asyncio.to_thread(self._call, *args, **kwargs)

    async def find(self, account):
        rows = await self._run("res.users", "search_read", [("login", "=", account)],
                               fields=["id", "active"], context={"active_test": False})
        return rows[0] if rows else None

    async def create(self, account, person):
        name = " ".join(p for p in (person.get("first_name"), person.get("last_name")) if p) or account
        values = {"name": name, "login": account}
        if person.get("email"):
            values["email"] = person["email"]
        await self._run("res.users", "create", [values])

    async def set_active(self, account, active):
        user = await self.find(account)
        if user:
            await self._run("res.users", "write", [user["id"]], {"active": active})

    async def delete(self, account):
        user = await self.find(account)
        if user:
            partner = (await self._run("res.users", "read", [user["id"]], fields=["partner_id"]))[0]["partner_id"]
            await self._run("res.users", "unlink", [user["id"]])
            if partner:
                await self._run("res.partner", "unlink", [partner[0]])

    async def current_rights(self, account):
        user = await self.find(account)
        if not user:
            return set()
        group_ids = (await self._run("res.users", "read", [user["id"]], fields=["groups_id"]))[0]["groups_id"]
        groups = await self._run("res.groups", "read", group_ids, fields=["name"]) if group_ids else []
        return {g["name"] for g in groups}

    async def _group_ids(self, rights: Set[str], create: bool) -> List[int]:
        ids = []
        for right in sorted(rights):
            found = await self._run("res.groups", "search", [("name", "=", right)])
            if found:
                ids.append(found[0])
            elif create:
                ids.append(await self._run("res.groups", "create", {"name": right}))
        return ids

    async def grant(self, account, rights):
        user = await self.find(account)
        groups = await self._group_ids(rights, create=True)
        if user and groups:
            await self._run("res.users", "write", [user["id"]], {"groups_id": [(4, g) for g in groups]})

    async def revoke(self, account, rights):
        user = await self.find(account)
        groups = await self._group_ids(rights, create=False)
        if user and groups:
            await self._run("res.users", "write", [user["id"]], {"groups_id": [(3, g) for g in groups]})


# --- Keycloak (API d'administration) ------------------------------------------------

class KeycloakTarget:
    def __init__(self):
        self.base = settings.KEYCLOAK_URL.rstrip("/")
        self.realm = settings.KEYCLOAK_REALM
        self._token: Optional[str] = None

    async def _request(self, method: str, path: str, allow: tuple = (409,), **kwargs) -> httpx.Response:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if self._token is None:
                response = await client.post(
                    f"{self.base}/realms/master/protocol/openid-connect/token",
                    data={"grant_type": "password", "client_id": "admin-cli",
                          "username": settings.KEYCLOAK_ADMIN_USER, "password": settings.KEYCLOAK_ADMIN_PASSWORD})
                response.raise_for_status()
                self._token = response.json()["access_token"]
            response = await client.request(method, f"{self.base}/admin/realms/{self.realm}{path}",
                                            headers={"Authorization": f"Bearer {self._token}"}, **kwargs)
            if response.status_code >= 400 and response.status_code not in allow:
                raise RuntimeError(f"Keycloak {method} {path} : HTTP {response.status_code}")
            return response

    async def find(self, account):
        users = (await self._request("GET", "/users", params={"username": account, "exact": "true"})).json()
        return {"id": users[0]["id"], "active": users[0].get("enabled", True)} if users else None

    async def create(self, account, person):
        await self._request("POST", "/users", json={
            "username": account, "enabled": True, "email": person.get("email"),
            "firstName": person.get("first_name") or "", "lastName": person.get("last_name") or "",
        })

    async def set_active(self, account, active):
        user = await self.find(account)
        if user:
            await self._request("PUT", f"/users/{user['id']}", json={"enabled": active})

    async def delete(self, account):
        user = await self.find(account)
        if user:
            await self._request("DELETE", f"/users/{user['id']}")

    async def current_rights(self, account):
        user = await self.find(account)
        if not user:
            return set()
        roles = (await self._request("GET", f"/users/{user['id']}/role-mappings/realm")).json()
        return {r["name"] for r in roles}

    async def _roles(self, rights: Set[str], create: bool) -> List[Dict[str, Any]]:
        roles = []
        for right in sorted(rights):
            response = await self._request("GET", f"/roles/{right}", allow=(404,))
            if response.status_code == 404 and create:
                await self._request("POST", "/roles", json={"name": right})
                response = await self._request("GET", f"/roles/{right}")
            if response.status_code == 200:
                role = response.json()
                roles.append({"id": role["id"], "name": role["name"]})
        return roles

    async def grant(self, account, rights):
        user = await self.find(account)
        roles = await self._roles(rights, create=True)
        if user and roles:
            await self._request("POST", f"/users/{user['id']}/role-mappings/realm", json=roles)

    async def revoke(self, account, rights):
        user = await self.find(account)
        roles = await self._roles(rights, create=False)
        if user and roles:
            await self._request("DELETE", f"/users/{user['id']}/role-mappings/realm", json=roles)


# --- Intranet (PostgreSQL) ------------------------------------------------------------

class IntranetTarget:
    async def _conn(self):
        import asyncpg
        return await asyncpg.connect(settings.INTRANET_DB_URL, timeout=10)

    async def find(self, account):
        conn = await self._conn()
        try:
            row = await conn.fetchrow("SELECT id, is_active FROM users WHERE username = $1", account)
            return {"id": row["id"], "active": row["is_active"]} if row else None
        finally:
            await conn.close()

    async def create(self, account, person):
        conn = await self._conn()
        try:
            await conn.execute(
                "INSERT INTO users (username, email, first_name, last_name, department, job_title, is_active) "
                "VALUES ($1, $2, $3, $4, $5, $6, true) ON CONFLICT (username) DO NOTHING",
                account, person.get("email") or f"{account}@example.com", person.get("first_name"),
                person.get("last_name"), person.get("department"), person.get("job_title"))
        finally:
            await conn.close()

    async def set_active(self, account, active):
        conn = await self._conn()
        try:
            await conn.execute("UPDATE users SET is_active = $2, updated_at = now() WHERE username = $1",
                               account, active)
        finally:
            await conn.close()

    async def delete(self, account):
        conn = await self._conn()
        try:
            await conn.execute("DELETE FROM users WHERE username = $1", account)
        finally:
            await conn.close()

    async def current_rights(self, account):
        conn = await self._conn()
        try:
            rows = await conn.fetch(
                "SELECT p.name FROM user_permissions up JOIN users u ON u.id = up.user_id "
                "JOIN permissions p ON p.id = up.permission_id WHERE u.username = $1", account)
            return {r["name"] for r in rows}
        finally:
            await conn.close()

    async def grant(self, account, rights):
        conn = await self._conn()
        try:
            for right in sorted(rights):
                await conn.execute("INSERT INTO permissions (name) VALUES ($1) ON CONFLICT (name) DO NOTHING", right)
                await conn.execute(
                    "INSERT INTO user_permissions (user_id, permission_id, granted_by) "
                    "SELECT u.id, p.id, 'gateway' FROM users u, permissions p WHERE u.username = $1 AND p.name = $2 "
                    "ON CONFLICT (user_id, permission_id) DO NOTHING", account, right)
        finally:
            await conn.close()

    async def revoke(self, account, rights):
        conn = await self._conn()
        try:
            await conn.execute(
                "DELETE FROM user_permissions up USING users u, permissions p "
                "WHERE up.user_id = u.id AND up.permission_id = p.id AND u.username = $1 AND p.name = ANY($2::text[])",
                account, sorted(rights))
        finally:
            await conn.close()


def default_targets() -> Dict[str, AppTarget]:
    return {"odoo": OdooTarget(), "keycloak": KeycloakTarget(), "intranet": IntranetTarget()}


Undo = List[tuple]  # [(libelle, fabrique de coroutine)] : etapes a defaire en cas d'echec (PRV-05)

# Systeme non raccorde (service arrete, nom inconnu, port ferme) : signale, sans faire echouer la demande.
UNREACHABLE = (OSError, httpx.TransportError)


class TargetError(RuntimeError):
    """Un systeme joignable a refuse une operation : la demande doit etre annulee."""

    def __init__(self, system: str, message: str):
        super().__init__(f"{system} : {message}")
        self.system = system


class LeaverIncomplete(TargetError):
    """Les désactivations réussies sont conservées et vérifiées au prochain passage."""

    def __init__(self, report: Dict[str, str]):
        self.report = report
        super().__init__("depart", "Désactivation non confirmée : " + ", ".join(
            system for system, status in report.items() if status.startswith("à vérifier")))


async def leaver_targets(account: str) -> Dict[str, AppTarget]:
    available = default_targets()
    if settings.LEAVER_PROFILE == "full":
        return available
    # Profil léger : Odoo et Keycloak ne sont pas lancés, seul l'intranet est requis.
    return {name: target for name, target in available.items() if name == "intranet"}


async def _deactivate(account, targets, guard):
    report = {}
    incomplete = False
    for system, target in targets.items():
        try:
            state = await target.find(account)
            if state is None:
                report[system] = "compte absent"
                continue
            if state.get("active") is False:
                report[system] = "déjà désactivé"
                continue
            if state.get("active") is not True:
                raise RuntimeError("État inconnu")
            await guard()
            if await target.set_active(account, False) is False:
                raise RuntimeError("Refus de la cible")
            after = await target.find(account)
            if not after or after.get("active") is not False or after.get("id") != state.get("id"):
                raise RuntimeError("Relecture non concluante")
            report[system] = "compte desactive"
        except Exception as exc:
            logger.warning("Départ incomplet", system=system, reason=type(exc).__name__)
            report[system] = f"à vérifier ({type(exc).__name__})"
            incomplete = True
    if incomplete:
        raise LeaverIncomplete(report)
    return report


async def propagate(request_type: str, account: str, person: Dict[str, Any], granted: Iterable[str],
                    revoked: Iterable[str] = (), targets: Optional[Dict[str, AppTarget]] = None,
                    undo: Optional[Undo] = None) -> Dict[str, str]:
    """Applique la demande aux applications ; renvoie l'etat par systeme (lisible dans la console).

    Un départ ne réactive jamais un compte. Pour les autres demandes, chaque succès est compensable. Un systeme injoignable des le premier
    appel est ignore (« non raccorde ») ; un refus d'un systeme joignable leve TargetError.
    """
    live = targets is None

    async def guard():
        if live:
            await require_writes()

    if request_type == "leaver":
        return await _deactivate(account, await leaver_targets(account) if live else targets, guard)

    targets = targets if targets is not None else default_targets()
    undo = undo if undo is not None else []
    to_grant, to_revoke = rights_by_system(granted), rights_by_system(revoked)
    report: Dict[str, str] = {}
    for system, target in targets.items():
        rights, removed = to_grant.get(system, set()), to_revoke.get(system, set())
        if not rights and not removed:
            continue
        try:
            account_state = await target.find(account)
        except UNREACHABLE as exc:
            logger.warning("Systeme cible injoignable", system=system, account=account, error=str(exc))
            report[system] = "non raccorde (injoignable) : rien d'ecrit"
            continue
        except Exception as exc:
            raise TargetError(system, (str(exc).splitlines() or [""])[0][:300]) from exc
        try:
            steps = []
            before: Set[str] = set()
            if rights and not account_state:
                await guard()
                await target.create(account, person)
                undo.append((f"{system} : suppression du compte", lambda t=target: t.delete(account)))
                steps.append("compte cree")
            else:
                before = await target.current_rights(account) if account_state else set()
                if rights and account_state and not account_state.get("active", True):
                    await guard()
                    await target.set_active(account, True)
                    undo.append((f"{system} : désactivation du compte", lambda t=target: t.set_active(account, False)))
                    steps.append("compte reactive")
            if rights:
                await guard()
                await target.grant(account, rights)
                new = rights - before
                if new and account_state:
                    undo.append((f"{system} : retrait des droits ({', '.join(sorted(new))})",
                                 lambda t=target, r=new: t.revoke(account, r)))
                steps.append("droits : " + ", ".join(sorted(rights)))
            if removed and (account_state or rights):
                await guard()
                await target.revoke(account, removed)
                held = removed & before
                if held:
                    undo.append((f"{system} : rétablissement des droits ({', '.join(sorted(held))})",
                                 lambda t=target, r=held: t.grant(account, r)))
                steps.append("retires : " + ", ".join(sorted(removed)))
            report[system] = " ; ".join(steps)
        except Exception as exc:
            logger.warning("Propagation refusee", system=system, account=account, error=str(exc))
            raise TargetError(system, (str(exc).splitlines() or [""])[0][:300]) from exc
    return report
