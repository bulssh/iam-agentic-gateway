"""Miroir des identites (table identities) : reference de la gateway.

- Valide une demande avant son ouverture (compte existant ou non, manager,
  roles metier connus) et y ajoute le manager, qui decide du niveau 1.
- Applique au miroir le resultat d'une demande executee (arrivee, mutation,
  depart, droit ponctuel) et la date de suppression d'un depart (CU3).
- Se resynchronise depuis MidPoint (lecture seule cote MidPoint).
"""
import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.entitlements import QUALIFIED_SQL, qualified
from app.services.workflow_engine import RequestType, WorkflowError

logger = structlog.get_logger()

_IDENTITY_COLUMNS = """
    i.id, i.midpoint_oid, i.employee_id, i.username, i.first_name, i.last_name, i.email,
    i.department, i.job_title, i.status, i.hire_date, i.end_date, i.last_login_at,
    i.attributes, i.synced_at, m.username AS manager
"""


def _identity_to_dict(row) -> Dict[str, Any]:
    return {
        "id": str(row.id), "midpoint_oid": row.midpoint_oid, "employee_id": row.employee_id,
        "username": row.username, "first_name": row.first_name, "last_name": row.last_name,
        "email": row.email, "department": row.department, "job_title": row.job_title,
        "status": row.status, "manager": row.manager,
        "hire_date": row.hire_date.isoformat() if row.hire_date else None,
        "end_date": row.end_date.isoformat() if row.end_date else None,
        "last_login_at": row.last_login_at.isoformat() if row.last_login_at else None,
        "delete_after": (row.attributes or {}).get("delete_after"),
        "synced_at": row.synced_at.isoformat() if row.synced_at else None,
    }


def split_entitlement(value: str) -> tuple[str, str]:
    system, _, name = value.partition(":")
    return (system, name) if name else ("midpoint", value)


class IdentityService:
    def __init__(self, session: AsyncSession):
        self.session = session

    # --- Lecture -------------------------------------------------------------

    async def get(self, username: str) -> Optional[Dict[str, Any]]:
        row = (await self.session.execute(
            text(f"""
                SELECT {_IDENTITY_COLUMNS} FROM identities i
                LEFT JOIN identities m ON m.id = i.manager_id
                WHERE i.username = :u
            """),
            {"u": username},
        )).first()
        return _identity_to_dict(row) if row else None

    async def entitlements(self, username: str) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text("""
                SELECT e.target_system, e.entitlement, e.source, e.account_name, e.granted_at, r.name AS role
                FROM identity_entitlements e
                JOIN identities i ON i.id = e.identity_id
                LEFT JOIN business_roles r ON r.id = e.business_role_id
                WHERE i.username = :u ORDER BY e.target_system, e.entitlement
            """),
            {"u": username},
        )
        return [
            {"target_system": r.target_system, "entitlement": r.entitlement, "source": r.source,
             "role": r.role, "granted_at": r.granted_at.isoformat() if r.granted_at else None}
            for r in result
        ]

    async def list(
        self, search: Optional[str] = None, department: Optional[str] = None,
        status: Optional[str] = None, limit: int = 100, offset: int = 0,
    ) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text(f"""
                SELECT {_IDENTITY_COLUMNS} FROM identities i
                LEFT JOIN identities m ON m.id = i.manager_id
                WHERE (CAST(:search AS varchar) IS NULL
                       OR i.username ILIKE :pattern OR i.last_name ILIKE :pattern OR i.first_name ILIKE :pattern)
                  AND (CAST(:department AS varchar) IS NULL OR i.department = :department)
                  AND (CAST(:status AS varchar) IS NULL OR i.status = :status)
                ORDER BY i.last_name, i.first_name LIMIT :limit OFFSET :offset
            """),
            {"search": search, "pattern": f"%{search}%" if search else None, "department": department,
             "status": status, "limit": limit, "offset": offset},
        )
        return [_identity_to_dict(r) for r in result]

    async def known_roles(self, names: List[str]) -> Dict[str, Dict[str, Any]]:
        if not names:
            return {}
        result = await self.session.execute(
            text("SELECT id, name, entitlements FROM business_roles WHERE name = ANY(:names)"),
            {"names": list(names)},
        )
        return {r.name: {"id": r.id, "entitlements": list(r.entitlements or [])} for r in result}

    # --- Validation d'une demande -------------------------------------------

    async def prepare(self, request_type: RequestType, data: Dict[str, Any]) -> Dict[str, Any]:
        """Verifie la demande contre le miroir et renvoie les donnees enrichies (manager, poste actuel)."""
        account_id = data["account_id"]
        identity = await self.get(account_id)

        if request_type == RequestType.JOINER:
            if identity is not None:
                raise WorkflowError(f"L'identite {account_id} existe deja")
            manager = await self.get(data.get("manager") or "")
            if manager is None or manager["status"] != "active":
                raise WorkflowError("Le manager indique n'est pas une identite active", 422)
        else:
            if identity is None:
                raise WorkflowError(f"Identite inconnue : {account_id}", 404)
            status = identity["status"]
            resumed_leaver = request_type == RequestType.LEAVER and status in ("left", "disabled")
            if status != "active" and not resumed_leaver:
                raise WorkflowError(f"L'identite {account_id} n'est pas active ({status})")
            if request_type == RequestType.MOVER and data.get("manager") and data["manager"] != identity["manager"]:
                # Le nouveau manager est applique apres execution ; le manager actuel decide du niveau 1.
                data["new_manager"] = data["manager"]
            data["manager"] = identity["manager"]
            data["current"] = {k: identity[k] for k in ("department", "job_title", "manager")}
            data["display_name"] = f"{identity['first_name']} {identity['last_name']}"

        if data.get("new_manager"):
            if data["new_manager"] == data["account_id"]:
                raise WorkflowError("Une identité ne peut pas être son propre responsable", 422)
            cycle = (await self.session.execute(text("""
                WITH RECURSIVE chain AS (
                    SELECT id, manager_id, username FROM identities WHERE username = :manager
                    UNION
                    SELECT i.id, i.manager_id, i.username FROM identities i JOIN chain c ON i.id = c.manager_id
                )
                SELECT 1 FROM chain WHERE username = :account
            """), {"account": data["account_id"], "manager": data["new_manager"]})).first()
            if cycle:
                raise WorkflowError("Ce changement crée un cycle hiérarchique", 422)
            manager = await self.get(data["new_manager"])
            if manager is None or manager["status"] != "active":
                raise WorkflowError("Le manager indique n'est pas une identite active", 422)

        if request_type != RequestType.LEAVER and not data.get("manager"):
            raise WorkflowError("Aucun manager connu pour cette identite : le niveau manager ne peut pas etre attribue", 422)

        requested = set(data.get("roles", [])) | set(data.get("roles_to_remove", []))
        unknown = requested - set(await self.known_roles(sorted(requested)))
        if unknown:
            raise WorkflowError(f"Roles metier inconnus : {', '.join(sorted(unknown))}", 422)
        return data

    # --- Application d'une demande executee ---------------------------------

    async def apply(self, request_type: RequestType, data: Dict[str, Any], midpoint_oid: Optional[str] = None) -> None:
        """Reporte dans le miroir le resultat d'une demande executee. Ne commite pas."""
        account_id = data["account_id"]
        if request_type == RequestType.JOINER:
            await self.session.execute(
                text("""
                    INSERT INTO identities (midpoint_oid, username, first_name, last_name, email, department,
                                            job_title, status, hire_date, manager_id, attributes)
                    VALUES (:oid, :u, :fn, :ln, :email, :dept, :job, 'active', :hire,
                            (SELECT id FROM identities WHERE username = :manager), '{}'::jsonb)
                """),
                {
                    "oid": midpoint_oid, "u": account_id, "fn": data.get("first_name"), "ln": data.get("last_name"),
                    "email": data.get("email"), "dept": data.get("department"), "job": data.get("job_title"),
                    "hire": date.fromisoformat(data["start_date"]) if data.get("start_date") else date.today(),
                    "manager": data.get("manager"),
                },
            )
            await self._grant(account_id, data.get("roles", []))
        elif request_type == RequestType.MOVER:
            await self.session.execute(
                text("""
                    UPDATE identities SET
                        department = COALESCE(:dept, department), job_title = COALESCE(:job, job_title),
                        manager_id = COALESCE((SELECT id FROM identities WHERE username = :manager), manager_id),
                        synced_at = now()
                    WHERE username = :u
                """),
                {"dept": data.get("department"), "job": data.get("job_title"),
                 "manager": data.get("new_manager"), "u": account_id},
            )
            await self._revoke(account_id, data.get("roles_to_remove", []))
            await self._grant(account_id, data.get("roles", []))
        elif request_type == RequestType.LEAVER:
            delete_after = (date.today() + timedelta(days=settings.LEAVER_RETENTION_DAYS)).isoformat()
            await self.session.execute(
                text("""
                    UPDATE identities SET status = 'disabled', end_date = current_date, synced_at = now(),
                        attributes = attributes || jsonb_build_object('delete_after', CAST(:d AS text))
                    WHERE username = :u
                """),
                {"d": delete_after, "u": account_id},
            )
            await self._clear_entitlements(account_id)
        elif request_type == RequestType.ACCESS:
            await self._grant(account_id, data.get("roles", []), source="request")

    async def _grant(self, username: str, roles: List[str], source: str = "role") -> None:
        for name, role in (await self.known_roles(roles)).items():
            for value in role["entitlements"]:
                system, entitlement = split_entitlement(value)
                await self.session.execute(
                    text(f"""
                        INSERT INTO identity_entitlements
                            (identity_id, target_system, account_name, entitlement, source, business_role_id)
                        SELECT id, CAST(:system AS varchar), CAST(:u AS varchar), CAST(:ent AS varchar),
                               CAST(:source AS varchar), :role_id
                        FROM identities i WHERE username = :u
                          AND NOT EXISTS (
                              SELECT 1 FROM identity_entitlements e
                              WHERE e.identity_id = i.id AND {QUALIFIED_SQL} = :qualified
                          )
                        ON CONFLICT (identity_id, target_system, entitlement) DO NOTHING
                    """),
                    {"system": system, "u": username, "ent": entitlement, "source": source,
                     "qualified": qualified(system, entitlement), "role_id": role["id"]},
                )

    async def _revoke(self, username: str, roles: List[str]) -> None:
        role_ids = [r["id"] for r in (await self.known_roles(roles)).values()]
        if role_ids:
            await self.session.execute(
                text("""
                    DELETE FROM identity_entitlements
                    WHERE identity_id = (SELECT id FROM identities WHERE username = :u)
                      AND business_role_id = ANY(:ids)
                """),
                {"u": username, "ids": role_ids},
            )

    # --- Departs a supprimer --------------------------------------------------

    async def due_for_deletion(self) -> List[str]:
        result = await self.session.execute(text("""
            SELECT username FROM identities
            WHERE status = 'disabled' AND attributes ? 'delete_after'
              AND CAST(attributes->>'delete_after' AS date) <= current_date
        """))
        return [r.username for r in result]

    async def mark_deleted(self, username: str) -> None:
        await self.session.execute(
            text("""
                UPDATE identities SET status = 'deleted', synced_at = now(),
                    attributes = attributes || jsonb_build_object('deleted_at', CAST(current_date AS text))
                WHERE username = :u
            """),
            {"u": username},
        )
        await self._clear_entitlements(username)

    async def _clear_entitlements(self, username: str) -> None:
        await self.session.execute(
            text("DELETE FROM identity_entitlements WHERE identity_id = (SELECT id FROM identities WHERE username = :u)"),
            {"u": username},
        )

    # --- Synchronisation depuis MidPoint ------------------------------------

    async def sync_from_midpoint(self, accounts: List[Dict[str, Any]]) -> Dict[str, int]:
        """Met a jour le miroir avec les utilisateurs MidPoint (format de MidPointClient._parse_user)."""
        created = updated = 0
        seen = set()
        for account in accounts:
            username = account.get("name")
            if not username:
                continue
            seen.add(username)
            params = {
                "oid": account.get("id"), "u": username, "fn": account.get("firstname"),
                "ln": account.get("lastname"), "email": account.get("email"),
                "dept": account.get("department"), "job": account.get("title"),
                "status": "active" if account.get("active", True) else "disabled",
                "emp": account.get("employeeNumber"),
            }
            row = (await self.session.execute(
                text("""
                    UPDATE identities SET midpoint_oid = COALESCE(:oid, midpoint_oid),
                        first_name = COALESCE(:fn, first_name), last_name = COALESCE(:ln, last_name),
                        email = COALESCE(:email, email), department = COALESCE(:dept, department),
                        job_title = COALESCE(:job, job_title),
                        status = CASE WHEN status = 'deleted' THEN status ELSE :status END,
                        synced_at = now()
                    WHERE username = :u RETURNING id
                """),
                params,
            )).first()
            if row:
                updated += 1
                continue
            await self.session.execute(
                text("""
                    INSERT INTO identities (midpoint_oid, employee_id, username, first_name, last_name, email,
                                            department, job_title, status)
                    VALUES (:oid, :emp, :u, :fn, :ln, :email, :dept, :job, :status)
                """),
                params,
            )
            created += 1
        missing = (await self.session.execute(
            text("SELECT count(*) FROM identities WHERE status <> 'deleted' AND NOT (username = ANY(:seen))"),
            {"seen": list(seen)},
        )).scalar_one()
        await self.session.commit()
        stats = {"created": created, "updated": updated, "missing_in_midpoint": int(missing)}
        logger.info("Miroir des identites synchronise", **stats)
        return stats
