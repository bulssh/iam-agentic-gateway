"""Journal d'audit en ajout seul (AUD-01 a AUD-04, SEC-08, NF-08, NF-10).

Chaque entree porte :
- l'acteur et son type (human, ai-agent, system), et pour qui agit l'agent ;
- l'identifiant de la requete HTTP (NF-08) ;
- une empreinte SHA-256 chainee a l'entree precedente : une ligne modifiee
  ou retiree se voit a la verification. La base refuse UPDATE, DELETE et
  TRUNCATE (migration 0005).

L'audit ne doit jamais faire echouer l'action metier : une erreur d'ecriture
est journalisee dans les logs applicatifs et l'action continue.
"""
import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.core.request_context import current_client_ip, current_request_id
from app.models.audit import AuditSearchRequest

logger = structlog.get_logger()

# Verrou consultatif qui serialise le chainage des empreintes.
_CHAIN_LOCK_ID = 7_412_398


class Category(str, Enum):
    """Categories de la colonne event_type (enum auditeventtype)."""
    PROVISION = "PROVISION"
    RECONCILIATION = "RECONCILIATION"
    WORKFLOW = "WORKFLOW"
    AUTH = "AUTH"
    SYSTEM = "SYSTEM"
    ERROR = "ERROR"


class ActorType(str, Enum):
    HUMAN = "human"
    AI_AGENT = "ai-agent"
    SYSTEM = "system"


SEVERITIES = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}

_HASHED_FIELDS = (
    "created_at", "event_type", "action", "severity", "status", "actor", "actor_type", "on_behalf_of",
    "request_id", "operation_id", "account_id", "target_system", "details",
)


def compute_hash(prev_hash: Optional[str], entry: Dict[str, Any]) -> str:
    payload = json.dumps({k: entry.get(k) for k in _HASHED_FIELDS}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(((prev_hash or "") + payload).encode("utf-8")).hexdigest()


def _row_to_dict(row) -> Dict[str, Any]:
    return {
        "id": str(row.id), "seq": row.seq, "prev_hash": row.prev_hash, "entry_hash": row.entry_hash,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "event_type": row.event_type, "action": row.action, "severity": row.severity, "status": row.status,
        "actor": row.actor, "actor_type": row.actor_type, "on_behalf_of": row.on_behalf_of,
        "request_id": row.request_id, "operation_id": str(row.operation_id) if row.operation_id else None,
        "account_id": row.account_id, "target_system": row.target_system, "actor_ip": row.actor_ip,
        "details": row.details or {},
    }


_COLUMNS = """
    id, seq, created_at, event_type, action, severity, status, actor, actor_type, on_behalf_of,
    request_id, operation_id, account_id, target_system, actor_ip, details, prev_hash, entry_hash
"""


class AuditService:
    def __init__(self, session: Optional[AsyncSession] = None):
        self.session = session

    # --- Ecriture -----------------------------------------------------------

    async def record(
        self,
        category: Category,
        action: str,
        *,
        actor: Optional[str],
        actor_type: ActorType = ActorType.HUMAN,
        on_behalf_of: Optional[str] = None,
        severity: str = "INFO",
        status: Optional[str] = "success",
        operation_id: Optional[str] = None,
        account_id: Optional[str] = None,
        target_system: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> Optional[str]:
        """Ajoute une entree, dans sa propre transaction (independante de l'action metier)."""
        severity = severity.upper() if severity and severity.upper() in SEVERITIES else "INFO"
        now = datetime.now(timezone.utc)
        entry = {
            "created_at": now.isoformat(),
            "event_type": Category(category).value, "action": action[:100], "severity": severity,
            "status": status, "actor": actor or "anonymous", "actor_type": ActorType(actor_type).value,
            "on_behalf_of": on_behalf_of, "request_id": request_id or current_request_id(),
            "operation_id": operation_id, "account_id": account_id, "target_system": target_system,
            "details": details or {},
        }
        try:
            # Transaction distincte de celle de l'appelant, sur le meme moteur que sa session.
            factory = (lambda: AsyncSession(self.session.bind, expire_on_commit=False)) if self.session else async_session
            async with factory() as session:
                async with session.begin():
                    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CHAIN_LOCK_ID})
                    prev = (await session.execute(
                        text("SELECT entry_hash FROM audit_logs WHERE entry_hash IS NOT NULL ORDER BY seq DESC LIMIT 1")
                    )).scalar()
                    entry_hash = compute_hash(prev, entry)
                    row = (await session.execute(
                        text("""
                            INSERT INTO audit_logs
                                (created_at, event_type, action, severity, status, actor, actor_type, on_behalf_of,
                                 request_id, operation_id, account_id, target_system, actor_ip, details,
                                 prev_hash, entry_hash)
                            VALUES
                                (:created_at, CAST(:event_type AS auditeventtype), :action,
                                 CAST(:severity AS auditseverity), :status, :actor, :actor_type, :on_behalf_of,
                                 :request_id, CAST(:operation_id AS uuid), :account_id, :target_system, :actor_ip,
                                 CAST(:details AS jsonb), :prev_hash, :entry_hash)
                            RETURNING id
                        """),
                        {
                            **entry, "created_at": now, "details": json.dumps(entry["details"], default=str, ensure_ascii=False),
                            "actor_ip": current_client_ip(), "prev_hash": prev, "entry_hash": entry_hash,
                        },
                    )).first()
            await self._index(entry, str(row.id))
            return str(row.id)
        except Exception as exc:
            logger.error("Ecriture d'audit en echec", action=action, error=str(exc))
            return None

    async def _index(self, entry: Dict[str, Any], db_id: str) -> None:
        """Indexation Qdrant pour la recherche en langage naturel (best effort)."""
        try:
            from app.core.qdrant_store import qdrant_store
            if qdrant_store.is_connected:
                await qdrant_store.index_audit_log({**entry, "db_id": db_id})
        except Exception as exc:
            logger.warning("Indexation de l'audit impossible", error=str(exc))

    async def record_dict(self, entry: Dict[str, Any]) -> Optional[str]:
        """Compatibilite avec les anciens appels memory_store.add_audit_log({...})."""
        kind = str(entry.get("type", "system")).lower()
        category = {
            "provision": Category.PROVISION, "workflow": Category.WORKFLOW,
            "reconciliation": Category.RECONCILIATION, "auth": Category.AUTH,
        }.get(kind, Category.SYSTEM)
        known = {"type", "action", "account_id", "actor", "status", "severity", "target_system"}
        targets = entry.get("target_systems")
        return await self.record(
            category, str(entry.get("action", kind)), actor=entry.get("actor"),
            status=entry.get("status"), severity=str(entry.get("severity", "INFO")),
            account_id=entry.get("account_id"),
            target_system=entry.get("target_system") or (",".join(targets) if isinstance(targets, list) else None),
            details={k: v for k, v in entry.items() if k not in known},
        )

    # --- Raccourcis historiques (provision, regles, reconciliation) --------

    async def log_provision_request(self, operation, user: Dict[str, Any]):
        return await self.record(Category.PROVISION, "provision_request", actor=user.get("username"),
                                 status="pending", account_id=getattr(operation, "account_id", None))

    async def log_provision_success(self, operation, result: Dict[str, Any]):
        return await self.record(Category.PROVISION, "provision_success", actor="system",
                                 actor_type=ActorType.SYSTEM, account_id=getattr(operation, "account_id", None),
                                 details={"result": result})

    async def log_provision_failure(self, operation, error: str):
        return await self.record(Category.PROVISION, "provision_failure", actor="system",
                                 actor_type=ActorType.SYSTEM, severity="ERROR", status="failed",
                                 account_id=getattr(operation, "account_id", None), details={"error": error})

    async def log_rollback(self, operation, user: Dict[str, Any]):
        return await self.record(Category.PROVISION, "rollback", actor=user.get("username"),
                                 severity="WARNING", account_id=getattr(operation, "account_id", None))

    async def log_rule_change(self, rule_id: str, action: str, user: str, details: Dict[str, Any]):
        actor = user.get("username") if isinstance(user, dict) else user
        return await self.record(Category.SYSTEM, f"rule_{action}", actor=actor,
                                 details={"rule_id": rule_id, **(details or {})})

    async def log_reconciliation_start(self, job_id: str, user: Dict[str, Any]):
        return await self.record(Category.RECONCILIATION, "reconciliation_start", actor=user.get("username"),
                                 details={"job_id": job_id})

    async def log_reconciliation_resolution(self, job_id: str, action: str, user: Dict[str, Any]):
        return await self.record(Category.RECONCILIATION, f"reconciliation_{action}", actor=user.get("username"),
                                 details={"job_id": job_id})

    async def log_config_change(self, action: str, user: Dict[str, Any], details: Dict[str, Any]):
        return await self.record(Category.SYSTEM, action, actor=user.get("username"), severity="WARNING",
                                 details=details)

    # --- Lecture -------------------------------------------------------------

    async def search(
        self,
        *,
        text_query: Optional[str] = None,
        categories: Optional[List[str]] = None,
        actor: Optional[str] = None,
        actor_type: Optional[str] = None,
        account_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        request_id: Optional[str] = None,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        where = """
            (CAST(:q AS varchar) IS NULL OR action ILIKE :pattern OR CAST(details AS text) ILIKE :pattern
                OR account_id ILIKE :pattern OR actor ILIKE :pattern)
            AND (CAST(:categories AS varchar[]) IS NULL OR CAST(event_type AS varchar) = ANY(CAST(:categories AS varchar[])))
            AND (CAST(:actor AS varchar) IS NULL OR actor = :actor)
            AND (CAST(:actor_type AS varchar) IS NULL OR actor_type = :actor_type)
            AND (CAST(:account_id AS varchar) IS NULL OR account_id = :account_id)
            AND (CAST(:operation_id AS varchar) IS NULL OR CAST(operation_id AS varchar) = :operation_id)
            AND (CAST(:request_id AS varchar) IS NULL OR request_id = :request_id)
            AND (CAST(:start AS timestamptz) IS NULL OR created_at >= :start)
            AND (CAST(:end AS timestamptz) IS NULL OR created_at <= :end)
        """
        params = {
            "q": text_query, "pattern": f"%{text_query}%" if text_query else None,
            "categories": [c.upper() for c in categories] if categories else None,
            "actor": actor, "actor_type": actor_type, "account_id": account_id,
            "operation_id": operation_id, "request_id": request_id, "start": start, "end": end,
        }
        total = (await self.session.execute(text(f"SELECT count(*) FROM audit_logs WHERE {where}"), params)).scalar_one()
        rows = await self.session.execute(
            text(f"SELECT {_COLUMNS} FROM audit_logs WHERE {where} ORDER BY created_at DESC, seq DESC "
                 "LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        )
        return {"total": int(total), "results": [_row_to_dict(r) for r in rows]}

    EXPORT_LIMIT = 50000
    EXPORT_FIELDS = ["seq", "created_at", "event_type", "action", "severity", "status", "actor", "actor_type",
                     "on_behalf_of", "account_id", "target_system", "operation_id", "request_id", "actor_ip",
                     "details", "prev_hash", "entry_hash"]

    async def export_csv(self, request: AuditSearchRequest) -> tuple[str, int]:
        """Journal filtre au format CSV pour un auditeur (AUD-04), du plus ancien au plus recent.

        Les empreintes prev_hash / entry_hash permettent de reverifier la chaine hors de la gateway.
        Une cellule commencant par = + - @ est prefixee d'une apostrophe (injection de formule).
        """
        import csv
        import io
        import json as _json

        result = await self.search(
            text_query=request.query, categories=request.event_types, actor=request.actor,
            actor_type=request.actor_type, request_id=request.request_id, account_id=request.account_id,
            operation_id=request.operation_id, start=request.start_date, end=request.end_date,
            limit=self.EXPORT_LIMIT, offset=0,
        )
        rows = sorted(result["results"], key=lambda r: r.get("seq") or 0)

        def cell(value: Any) -> str:
            if value is None:
                return ""
            if isinstance(value, (dict, list)):
                value = _json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
            value = str(value)
            return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value

        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
        writer.writerow(self.EXPORT_FIELDS)
        for row in rows:
            writer.writerow([cell(row.get(field)) for field in self.EXPORT_FIELDS])
        return "\ufeff" + buffer.getvalue(), len(rows)  # BOM : accents corrects a l'ouverture dans Excel

    async def search_logs(self, request: AuditSearchRequest) -> Dict[str, Any]:
        result = await self.search(
            text_query=request.query, categories=request.event_types, actor=request.actor,
            actor_type=request.actor_type, request_id=request.request_id, account_id=request.account_id,
            operation_id=request.operation_id, start=request.start_date, end=request.end_date,
            limit=request.limit, offset=request.offset,
        )
        semantic = None
        if request.query:
            try:
                from app.core.qdrant_store import qdrant_store
                semantic = await qdrant_store.search_logs(query=request.query, limit=10)
            except Exception:
                semantic = None
        return {**result, "semantic_matches": semantic}

    async def get_recent_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        return (await self.search(limit=limit))["results"]

    async def verify_chain(self) -> Dict[str, Any]:
        """Recalcule la chaine d'empreintes ; signale la premiere entree incoherente."""
        rows = await self.session.execute(text(f"SELECT {_COLUMNS} FROM audit_logs WHERE entry_hash IS NOT NULL ORDER BY seq"))
        prev = None
        count = 0
        for row in rows:
            entry = _row_to_dict(row)
            # created_at est hache sous sa forme ISO d'origine : on le reconstitue en UTC.
            entry["created_at"] = row.created_at.astimezone(timezone.utc).isoformat()
            entry["operation_id"] = str(row.operation_id) if row.operation_id else None
            if row.prev_hash != prev or compute_hash(prev, entry) != row.entry_hash:
                return {"valid": False, "checked": count, "broken_at_seq": row.seq}
            prev = row.entry_hash
            count += 1
        return {"valid": True, "checked": count, "broken_at_seq": None}

    # --- Etat du systeme (arret d'urgence) ----------------------------------

    async def get_system_state(self, key: str, default: Optional[str] = None) -> Optional[str]:
        value = (await self.session.execute(
            text("SELECT value FROM system_states WHERE key = :k"), {"k": key}
        )).scalar()
        if value is None:
            return default
        return value if isinstance(value, str) else json.dumps(value)

    async def set_system_state(self, key: str, value: str, updated_by: str) -> None:
        await self.session.execute(
            text("""
                INSERT INTO system_states (key, value, updated_by, updated_at)
                VALUES (:k, to_jsonb(CAST(:v AS text)), :u, now())
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                    updated_at = now()
            """),
            {"k": key, "v": value, "u": updated_by},
        )
        await self.session.commit()

    # --- Metriques du tableau de bord ---------------------------------------

    async def get_metrics(self) -> Dict[str, Any]:
        ops = await self.session.execute(text("""
            SELECT CAST(status AS varchar) AS status, count(*) AS n FROM provisioning_operations
            WHERE source_system IS DISTINCT FROM 'synthetic' GROUP BY status
        """))
        by_status = {r.status: int(r.n) for r in ops}
        pending = (await self.session.execute(
            text("SELECT count(*) FROM workflow_instances WHERE status = 'pending'")
        )).scalar_one()
        last_24h = (await self.session.execute(
            text("SELECT count(*) FROM audit_logs WHERE created_at > now() - interval '24 hours'")
        )).scalar_one()
        total = sum(by_status.values())
        success = by_status.get("SUCCESS", 0)
        return {
            "operations": {
                "total": total, "by_status": by_status,
                "success_rate": round(100 * success / total, 1) if total else None,
            },
            "workflows": {"pending": int(pending)},
            "audit": {"last_24h": int(last_24h)},
        }
