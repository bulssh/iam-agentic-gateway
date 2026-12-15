"""
Reconciliation : la reference (miroir des identites) face aux systemes reels.

La reference est le miroir `identities` + `identity_entitlements`, tenu a jour
par le circuit d'approbation. Pour chaque systeme cible, on compare les comptes
attendus aux comptes reellement presents et on enregistre les ecarts :

  - missing_account       : identite active, compte attendu absent du systeme
  - orphan_account        : compte sans identite dans la reference
  - leaver_still_active   : identite partie (supprimee) mais compte encore actif
  - disabled_still_active : identite desactivee mais compte encore actif
  - excess_entitlement    : droit present dans le systeme, absent de la reference
  - missing_entitlement   : droit attendu, absent du systeme
  - attribute_mismatch    : adresse mail differente

Les comptes reels viennent soit des connecteurs (source « live »), soit d'un
instantane JSON (source « snapshot », utilise pour le jeu synthetique et les
tests). Jobs et ecarts sont persistes en base (fin du cache memoire).

Resolution (REC-03) : creer, importer, desactiver, supprimer ou ignorer.
Les actions qui modifient un systeme passent par un executeur remplacable et
sont bloquees pendant l'arret d'urgence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional

import structlog
from sqlalchemy import text

from app.services.entitlements import qualified
from app.services.write_guard import require_writes, writes_enabled
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.audit_service import ActorType, AuditService, Category
from app.services.workflow_engine import WorkflowError

logger = structlog.get_logger()

SYSTEMS = ("ldap", "odoo", "intranet", "keycloak", "midpoint")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# Gravite et recommandation par type d'ecart
TYPES: Dict[str, Dict[str, str]] = {
    "leaver_still_active": {"severity": "critical", "recommendation": "disable"},
    "orphan_account": {"severity": "high", "recommendation": "delete"},
    "disabled_still_active": {"severity": "high", "recommendation": "disable"},
    "excess_entitlement": {"severity": "high", "recommendation": "revoke"},
    "missing_account": {"severity": "medium", "recommendation": "create"},
    "missing_entitlement": {"severity": "low", "recommendation": "grant"},
    "attribute_mismatch": {"severity": "low", "recommendation": "update"},
}

# Actions possibles selon le type d'ecart (ignore toujours possible, avec commentaire)
ALLOWED_ACTIONS: Dict[str, set] = {
    "missing_account": {"create"},
    "orphan_account": {"delete", "disable", "import"},
    "leaver_still_active": {"disable", "delete"},
    "disabled_still_active": {"disable"},
    "excess_entitlement": {"revoke", "import"},
    "missing_entitlement": {"grant"},
    "attribute_mismatch": {"update"},
}
SYSTEM_ACTIONS = {"create", "delete", "disable", "revoke", "grant", "update"}


@dataclass
class ActualAccount:
    """Compte reel normalise, quel que soit le systeme."""
    account_name: str
    active: bool = True
    email: Optional[str] = None
    entitlements: Optional[set] = None  # None : le systeme ne fournit pas les droits
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExpectedAccount:
    identity_id: str
    username: str
    account_name: str
    status: str
    email: Optional[str]
    entitlements: set


# --- Sources des comptes reels ----------------------------------------------

AccountSource = Callable[[str], Awaitable[List[ActualAccount]]]


def normalize(system: str, raw: Dict[str, Any]) -> Optional[ActualAccount]:
    """Ramene un compte brut (connecteur ou instantane) au format commun."""
    name = raw.get("account_name") or raw.get("uid") or raw.get("login") or raw.get("username") or raw.get("name")
    if not name:
        return None
    ents = raw.get("entitlements")
    return ActualAccount(
        account_name=str(name),
        active=bool(raw.get("active", raw.get("is_active", raw.get("enabled", True)))),
        email=raw.get("email") or raw.get("mail"),
        entitlements=set(ents) if isinstance(ents, list) else None,
        raw=raw,
    )


def snapshot_source(snapshot: Dict[str, List[Dict[str, Any]]]) -> AccountSource:
    """Source a partir d'un instantane {systeme: [comptes]}."""
    async def fetch(system: str) -> List[ActualAccount]:
        if system not in snapshot:
            raise LookupError(f"Systeme {system} absent de l'instantane")
        return [a for a in (normalize(system, r) for r in snapshot[system]) if a]
    return fetch


async def live_source(system: str) -> List[ActualAccount]:
    """Source directe : interroge le connecteur du systeme."""
    if system == "midpoint":
        from app.services.midpoint_client import MidPointClient
        raws = await MidPointClient().get_all_accounts()
        raws = [{**r, "account_name": r.get("name") or r.get("username")} for r in raws]
    else:
        from app.connectors.connector_factory import ConnectorFactory
        raws = await ConnectorFactory().get_connector(system.upper()).list_accounts()
    return [a for a in (normalize(system, r) for r in raws) if a]


# --- Executeur des resolutions ----------------------------------------------

Resolver = Callable[[str, Dict[str, Any]], Awaitable[Dict[str, Any]]]


async def connector_resolver(action: str, discrepancy: Dict[str, Any]) -> Dict[str, Any]:
    """Applique une resolution sur le systeme cible via son connecteur."""
    from app.connectors.connector_factory import ConnectorFactory
    system = discrepancy["target_system"]
    connector = ConnectorFactory().get_connector(system.upper())
    account = discrepancy["account_name"]
    expected = discrepancy.get("expected") or {}
    if action == "create":
        attributes = {"email": expected.get("email")}
        if system != "ldap":
            return {"result": await connector.create_account(account, attributes)}

        # Le miroir contient des groupes nus et des droits historiques préfixés par « ldap: ».
        groups = set()
        for entitlement in expected.get("entitlements") or []:
            prefix, separator, name = entitlement.partition(":")
            if (not separator and prefix) or (prefix == "ldap" and name):
                groups.add(name if separator else prefix)

        result = await connector.create_account(account, attributes, if_absent=True)
        ordered_groups = sorted(groups)
        for group in ordered_groups:
            await require_writes()
            if not await connector.add_to_group(account, group):
                raise RuntimeError(f"Ajout de {account} au groupe LDAP {group} refusé")
        return {"result": result, "groups": ordered_groups}
    if action == "delete":
        return {"result": await connector.delete_account(account)}
    if action == "disable":
        return {"result": await connector.disable_account(account)}
    if action in ("grant", "revoke"):
        ent = ((discrepancy.get("expected") if action == "grant" else discrepancy.get("actual")) or {})["entitlement"]
        right = ent.split(":", 1)[-1]  # « ldap:grp-compta » -> groupe « grp-compta »
        method = connector.add_to_group if action == "grant" else connector.remove_from_group
        return {"result": await method(account, right), "entitlement": ent}
    if action == "update":
        return {"result": await connector.update_account(account, {"email": expected.get("email")})}
    raise WorkflowError(f"Action {action} non prise en charge par le connecteur", 501)


resolver: Resolver = connector_resolver


# --- Comparaison (fonction pure) --------------------------------------------

def compare(system: str, expected: Iterable[ExpectedAccount], actual: Iterable[ActualAccount],
            known_accounts: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compare les comptes attendus et reels d'un systeme.

    `known_accounts` : tous les comptes de la reference pour ce systeme, y compris
    ceux des identites desactivees ou supprimees (nom de compte -> identite).
    """
    found: List[Dict[str, Any]] = []
    def by_name(accounts):
        result = {}
        for account in accounts:
            key = account.account_name.lower()
            if key in result:
                raise WorkflowError(f"Nom de compte ambigu sur {system} : {key}", 409)
            result[key] = account
        return result

    actual_by_name = by_name(actual)
    expected_by_name = by_name(expected)

    def add(kind: str, account_name: str, identity: Optional[Dict[str, Any]], exp: Any, act: Any) -> None:
        found.append({
            "target_system": system, "account_name": account_name,
            "identity_id": identity["identity_id"] if identity else None,
            "username": identity["username"] if identity else None,
            "discrepancy_type": kind, **TYPES[kind], "expected": exp, "actual": act,
        })

    for key, exp in expected_by_name.items():
        ident = {"identity_id": exp.identity_id, "username": exp.username}
        act = actual_by_name.get(key)
        if exp.status != "active":
            if act is not None and act.active:
                kind = "disabled_still_active" if exp.status == "disabled" else "leaver_still_active"
                add(kind, act.account_name, ident, {"status": exp.status}, {"active": True})
            continue
        if act is None:
            add("missing_account", exp.account_name, ident,
                {"entitlements": sorted(exp.entitlements), "email": exp.email}, None)
            continue
        if act.entitlements is not None:
            actual_rights = {qualified(system, v) for v in act.entitlements}
            expected_rights = {qualified(system, v) for v in exp.entitlements}
            for ent in sorted(actual_rights - expected_rights):
                add("excess_entitlement", act.account_name, ident, None, {"entitlement": ent})
            for ent in sorted(expected_rights - actual_rights):
                add("missing_entitlement", act.account_name, ident, {"entitlement": ent}, None)
        if exp.email and act.email and exp.email.lower() != act.email.lower():
            add("attribute_mismatch", act.account_name, ident, {"email": exp.email}, {"email": act.email})

    for key, act in actual_by_name.items():
        if key in expected_by_name:
            continue
        ident = known_accounts.get(key)
        if ident is None:
            add("orphan_account", act.account_name, None, None,
                {"active": act.active, "entitlements": sorted(act.entitlements or [])})
        elif act.active and ident["status"] != "active":
            kind = "disabled_still_active" if ident["status"] == "disabled" else "leaver_still_active"
            add(kind, act.account_name, ident, {"status": ident["status"]}, {"active": True})
    found.sort(key=lambda d: (SEVERITY_ORDER[d["severity"]], d["account_name"]))
    return found


# --- Service ------------------------------------------------------------------

_JOB_COLUMNS = "id, status, target_systems, source, started_by, started_at, completed_at, stats, errors"
_DISC_COLUMNS = """d.id, d.job_id, d.target_system, d.account_name, d.identity_id, i.username, d.discrepancy_type,
    d.severity, d.expected, d.actual, d.recommendation, d.status, d.resolution, d.resolved_by, d.resolved_at,
    d.comment, d.created_at, (SELECT j.source FROM reconciliation_jobs j WHERE j.id = d.job_id) AS job_source"""


def _iso(value):
    return value.isoformat() if value else None


def _job(row) -> Dict[str, Any]:
    return {"id": str(row.id), "status": row.status, "target_systems": row.target_systems, "source": row.source,
            "started_by": row.started_by, "started_at": _iso(row.started_at), "completed_at": _iso(row.completed_at),
            "stats": row.stats, "errors": row.errors}


def _disc(row) -> Dict[str, Any]:
    return {"id": str(row.id), "job_id": str(row.job_id), "target_system": row.target_system,
            "account_name": row.account_name, "identity_id": str(row.identity_id) if row.identity_id else None,
            "username": row.username, "discrepancy_type": row.discrepancy_type, "severity": row.severity,
            "expected": row.expected, "actual": row.actual, "recommendation": row.recommendation,
            "status": row.status, "resolution": row.resolution, "resolved_by": row.resolved_by,
            "resolved_at": _iso(row.resolved_at), "comment": row.comment, "created_at": _iso(row.created_at),
            "source": row.job_source,
            "allowed_actions": (sorted(ALLOWED_ACTIONS[row.discrepancy_type] | {"ignore"})
                                if row.job_source == "live" else ["ignore"])}


class ReconciliationService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def _reference(self, system: str):
        rows = (await self.session.execute(text("""
            SELECT i.id, i.username, i.email, i.status, e.account_name, e.entitlement
            FROM identity_entitlements e JOIN identities i ON i.id = e.identity_id
            WHERE lower(e.target_system) = :system
        """), {"system": system})).all()
        expected: Dict[str, ExpectedAccount] = {}
        for r in rows:
            name = r.account_name or r.username
            acc = expected.setdefault(name.lower(), ExpectedAccount(
                identity_id=str(r.id), username=r.username, account_name=name, status=r.status,
                email=r.email, entitlements=set()))
            if acc.identity_id != str(r.id):
                raise WorkflowError(f"Plusieurs identités pour {name} sur {system}", 409)
            acc.entitlements.add(qualified(system, r.entitlement))
        # Identites sans droit restant (depart, desactivation) : leur compte reste connu.
        known = {k: {"identity_id": v.identity_id, "username": v.username, "status": v.status}
                 for k, v in expected.items()}
        for r in (await self.session.execute(text("SELECT id, username, status FROM identities"))).all():
            if r.username:
                known.setdefault(r.username.lower(), {"identity_id": str(r.id), "username": r.username,
                                                      "status": r.status})
        return list(expected.values()), known

    async def run(self, systems: List[str], source: AccountSource, source_kind: str, started_by: str,
                  actor_type: ActorType = ActorType.HUMAN) -> Dict[str, Any]:
        systems = list(dict.fromkeys(s.lower() for s in systems)) or list(SYSTEMS[:2])
        unknown = [s for s in systems if s not in SYSTEMS]
        if unknown:
            raise WorkflowError(f"Systeme inconnu : {', '.join(unknown)}", 400)
        job_id = (await self.session.execute(text("""
            INSERT INTO reconciliation_jobs (target_systems, source, started_by)
            VALUES (CAST(:systems AS jsonb), :source, :by) RETURNING id
        """), {"systems": json.dumps(systems), "source": source_kind, "by": started_by})).scalar_one()
        await self.session.commit()

        errors: List[Dict[str, Any]] = []
        stats: Dict[str, Any] = {"by_system": {}, "by_severity": {}, "by_type": {}, "total": 0}
        for system in systems:
            try:
                actual = await source(system)
                expected, known = await self._reference(system)
                if not actual and any(e.status == "active" for e in expected):
                    raise RuntimeError("aucun compte renvoye alors que la reference en attend : comparaison annulee")
                found = compare(system, expected, actual, known)
            except Exception as exc:
                logger.error("Reconciliation impossible", system=system, error=str(exc))
                errors.append({"system": system, "error": str(exc)[:500]})
                continue
            for d in found:
                await self.session.execute(text("""
                    INSERT INTO discrepancies (job_id, target_system, account_name, identity_id, discrepancy_type,
                                               severity, expected, actual, recommendation)
                    VALUES (:job, :system, :account, CAST(:identity AS uuid), :type, :severity,
                            CAST(:expected AS jsonb), CAST(:actual AS jsonb), :recommendation)
                """), {"job": job_id, "system": system, "account": d["account_name"], "identity": d["identity_id"],
                       "type": d["discrepancy_type"], "severity": d["severity"],
                       "expected": json.dumps(d["expected"]), "actual": json.dumps(d["actual"]),
                       "recommendation": d["recommendation"]})
                stats["by_severity"][d["severity"]] = stats["by_severity"].get(d["severity"], 0) + 1
                stats["by_type"][d["discrepancy_type"]] = stats["by_type"].get(d["discrepancy_type"], 0) + 1
            stats["by_system"][system] = {"accounts": len(actual), "expected": len(expected), "discrepancies": len(found)}
            stats["total"] += len(found)

        status = "failed" if errors and len(errors) == len(systems) else "completed"
        await self.session.execute(text("""
            UPDATE reconciliation_jobs SET status = :status, completed_at = now(),
                stats = CAST(:stats AS jsonb), errors = CAST(:errors AS jsonb)
            WHERE id = :id
        """), {"status": status, "stats": json.dumps(stats), "errors": json.dumps(errors), "id": job_id})
        await self.session.commit()
        await AuditService(self.session).record(
            Category.RECONCILIATION, "reconciliation_run", actor=started_by, actor_type=actor_type,
            status=status, severity="WARNING" if stats["by_severity"].get("critical") else "INFO",
            details={"job_id": str(job_id), "systems": systems, "source": source_kind,
                     "discrepancies": stats["total"], "by_severity": stats["by_severity"], "errors": errors},
        )
        return await self.get_job(str(job_id))

    async def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        row = (await self.session.execute(
            text(f"SELECT {_JOB_COLUMNS} FROM reconciliation_jobs WHERE id = CAST(:id AS uuid)"), {"id": job_id}
        )).first()
        return _job(row) if row else None

    async def list_jobs(self, limit: int = 20, offset: int = 0) -> List[Dict[str, Any]]:
        rows = await self.session.execute(text(
            f"SELECT {_JOB_COLUMNS} FROM reconciliation_jobs ORDER BY started_at DESC LIMIT :l OFFSET :o"
        ), {"l": limit, "o": offset})
        return [_job(r) for r in rows]

    async def list_discrepancies(
        self, job_id: Optional[str] = None, status: Optional[str] = None, severity: Optional[str] = None,
        target_system: Optional[str] = None, limit: int = 200, offset: int = 0,
    ) -> List[Dict[str, Any]]:
        rows = await self.session.execute(text(f"""
            SELECT {_DISC_COLUMNS} FROM discrepancies d LEFT JOIN identities i ON i.id = d.identity_id
            WHERE (CAST(:job AS uuid) IS NULL OR d.job_id = CAST(:job AS uuid))
              AND (CAST(:status AS varchar) IS NULL OR d.status = :status)
              AND (CAST(:severity AS varchar) IS NULL OR d.severity = :severity)
              AND (CAST(:system AS varchar) IS NULL OR d.target_system = :system)
            ORDER BY CASE d.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     d.created_at DESC, d.account_name
            LIMIT :l OFFSET :o
        """), {"job": job_id, "status": status, "severity": severity, "system": target_system,
               "l": limit, "o": offset})
        return [_disc(r) for r in rows]

    async def get_discrepancy(self, discrepancy_id: str, for_update: bool = False) -> Optional[Dict[str, Any]]:
        lock = " FOR UPDATE OF d" if for_update else ""
        row = (await self.session.execute(text(f"""
            SELECT {_DISC_COLUMNS} FROM discrepancies d LEFT JOIN identities i ON i.id = d.identity_id
            WHERE d.id = CAST(:id AS uuid){lock}
        """), {"id": discrepancy_id})).first()
        return _disc(row) if row else None

    async def resolve(self, discrepancy_id: str, action: str, user: str, comment: Optional[str] = None,
                      on_behalf_of: Optional[str] = None) -> Dict[str, Any]:
        disc = await self.get_discrepancy(discrepancy_id, for_update=True)
        if disc is None:
            raise WorkflowError("Ecart introuvable", 404)
        if disc["status"] in ("resolved", "ignored"):
            raise WorkflowError(f"Ecart deja traite ({disc['status']})", 409)
        if action != "ignore" and disc.get("source") != "live":
            raise WorkflowError("Simulation en lecture seule. Relancez une collecte directe.", 409)
        if action not in disc["allowed_actions"]:
            raise WorkflowError(f"Action {action} impossible pour un ecart {disc['discrepancy_type']}", 400)
        if action == "ignore" and not (comment and comment.strip()):
            raise WorkflowError("Un commentaire est obligatoire pour ignorer un ecart", 400)
        if (action in SYSTEM_ACTIONS or action == "import") and not await writes_enabled(self.session):
            raise WorkflowError("Provisionnement arrete (arret d'urgence)", 503)

        if action == "create" and disc["target_system"] == "ldap":
            # Les rôles peuvent avoir changé depuis la détection de l'écart.
            accounts, _ = await self._reference("ldap")
            current = next((a for a in accounts if a.identity_id == disc["identity_id"]
                            and a.account_name == disc["account_name"] and a.status == "active"), None)
            if current is None:
                raise WorkflowError("Ce compte LDAP n'est plus attendu dans la référence", 409)
            disc["expected"] = {"email": current.email, "entitlements": sorted(current.entitlements)}

        status, result = ("ignored", None) if action == "ignore" else ("resolved", None)
        try:
            if action == "import":
                result = await self._import(disc)
            elif action in SYSTEM_ACTIONS:
                result = await resolver(action, disc)
                observed = result.get("result", result) if isinstance(result, dict) else result
                if observed is False or (isinstance(observed, dict) and observed.get("success") is False):
                    raise RuntimeError("Action refusée par le connecteur")
        except WorkflowError:
            raise
        except Exception as exc:
            status, result = "failed", {"error": str(exc)[:500]}

        await self.session.execute(text("""
            UPDATE discrepancies SET status = :status, resolution = :action, resolved_by = :user,
                resolved_at = now(), comment = :comment
            WHERE id = CAST(:id AS uuid)
        """), {"status": status, "action": action, "user": user, "comment": comment, "id": discrepancy_id})
        await self.session.commit()
        await AuditService(self.session).record(
            Category.RECONCILIATION, f"discrepancy_{action}", actor=user, on_behalf_of=on_behalf_of,
            status=status, severity="ERROR" if status == "failed" else "INFO",
            account_id=disc["account_name"], target_system=disc["target_system"].upper(),
            details={"discrepancy_id": discrepancy_id, "type": disc["discrepancy_type"],
                     "severity": disc["severity"], "comment": comment, "result": result},
        )
        return await self.get_discrepancy(discrepancy_id)

    async def _import(self, disc: Dict[str, Any]) -> Dict[str, Any]:
        """Adopte dans la reference un compte reel (orphelin ou droit en trop)."""
        actual = disc["actual"] or {}
        if disc["discrepancy_type"] == "excess_entitlement":
            await self.session.execute(text("""
                INSERT INTO identity_entitlements (identity_id, target_system, account_name, entitlement, source)
                VALUES (CAST(:identity AS uuid), :system, :account, :ent, 'reconciliation')
                ON CONFLICT DO NOTHING
            """), {"identity": disc["identity_id"], "system": disc["target_system"],
                   "account": disc["account_name"], "ent": actual["entitlement"]})
            return {"imported_entitlement": actual["entitlement"]}
        identity_id = (await self.session.execute(text("""
            INSERT INTO identities (username, status, attributes)
            VALUES (:u, 'active', CAST(:attrs AS jsonb))
            ON CONFLICT (username) DO UPDATE SET synced_at = now() RETURNING id
        """), {"u": disc["account_name"], "attrs": json.dumps({"imported_from": disc["target_system"]})})).scalar_one()
        for ent in actual.get("entitlements", []):
            await self.session.execute(text("""
                INSERT INTO identity_entitlements (identity_id, target_system, account_name, entitlement, source)
                VALUES (:identity, :system, :account, :ent, 'reconciliation') ON CONFLICT DO NOTHING
            """), {"identity": identity_id, "system": disc["target_system"], "account": disc["account_name"],
                   "ent": ent})
        await self.session.execute(text("UPDATE discrepancies SET identity_id = :i WHERE id = CAST(:d AS uuid)"),
                                   {"i": identity_id, "d": disc["id"]})
        return {"identity_id": str(identity_id)}

    async def summary(self) -> Dict[str, Any]:
        rows = (await self.session.execute(text("""
            SELECT severity, count(*) FROM discrepancies WHERE status IN ('open', 'failed') GROUP BY severity
        """))).all()
        last = await self.list_jobs(limit=1)
        return {"open_by_severity": {r[0]: r[1] for r in rows}, "open_total": sum(r[1] for r in rows),
                "last_job": last[0] if last else None}


async def scheduled_reconciliation() -> None:
    """Tache planifiee (REC-04) : reconciliation des systemes configures, source directe."""
    from app.core.config import settings
    from app.core.database import async_session

    systems = [s.strip() for s in settings.RECONCILIATION_SYSTEMS.split(",") if s.strip()]
    async with async_session() as session:
        await ReconciliationService(session).run(systems, live_source, "live", "scheduler", ActorType.SYSTEM)
