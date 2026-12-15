"""Circuit d'approbation unique (WKF-01 a WKF-04), entierement dans la console.

Une demande ouvre une instance de workflow a partir de la configuration de son
type (joiner, mover, leaver, access). Chaque niveau exige un role de la
matrice RBAC ; la decision est liee au compte authentifie. Aucun email, aucun
jeton d'approbation : tout passe par l'API authentifiee.

Regles :
- un approbateur doit porter le role du niveau courant (admin couvre tout) ;
- au niveau manager, seul le manager de l'identite concernee decide (son equipe) ;
- le demandeur ne valide jamais sa propre demande (quatre yeux) ;
- un refus a n'importe quel niveau clot la demande ;
- un niveau depasse son delai : la demande expire (jamais d'approbation implicite).
"""
import json
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Role

logger = structlog.get_logger()


class RequestType(str, Enum):
    JOINER = "joiner"
    MOVER = "mover"
    LEAVER = "leaver"
    ACCESS = "access"


class WorkflowError(Exception):
    """Erreur metier du workflow ; `status_code` est repris par l'API."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


def _instance_to_dict(row) -> Dict[str, Any]:
    levels = list(row.levels or [])
    current = next((lvl for lvl in levels if lvl.get("level") == row.current_level), None)
    return {
        "id": str(row.id),
        "operation_id": str(row.operation_id),
        "request_type": row.request_type,
        "requested_by": row.requested_by,
        "request_id": row.request_id,
        "status": row.status,
        "current_level": row.current_level,
        "total_levels": row.total_levels,
        "current_level_name": current.get("name") if current and row.status == "pending" else None,
        "current_level_role": current.get("role") if current and row.status == "pending" else None,
        "levels": levels,
        "request_data": row.request_data or {},
        "started_at": _iso(row.started_at),
        "updated_at": _iso(row.updated_at),
        "completed_at": _iso(row.completed_at),
        "expires_at": _iso(row.expires_at),
        "closed_by": row.closed_by,
        # Derniere analyse de risque de l'agent (conseil, jamais une decision)
        "risk": ({"score": row._mapping["risk_score"], "level": row._mapping["risk_level"],
                  "degraded": row._mapping["risk_degraded"]}
                 if row._mapping.get("risk_score") is not None else None),
    }


_INSTANCE_COLUMNS = """
    id, operation_id, request_type, requested_by, request_id, status, current_level,
    total_levels, levels, request_data, started_at, updated_at, completed_at, expires_at, closed_by
"""


def can_decide(instance: Dict[str, Any], principal: Dict[str, Any]) -> bool:
    """Le compte peut-il decider du niveau courant de cette instance ?"""
    if instance["status"] != "pending":
        return False
    if instance["requested_by"] == principal["username"]:
        return False
    roles = set(principal.get("roles", []))
    if Role.ADMIN.value in roles:
        return True
    level_role = instance["current_level_role"]
    if level_role not in roles:
        return False
    if level_role == Role.MANAGER.value:
        # Un manager ne decide que pour son equipe : le manager de l'identite concernee.
        return instance["request_data"].get("manager") == principal["username"]
    return True


class WorkflowEngine:
    def __init__(self, session: AsyncSession):
        self.session = session

    # --- Configurations -----------------------------------------------------

    async def list_configs(self) -> List[Dict[str, Any]]:
        result = await self.session.execute(text("""
            SELECT id, request_type, name, description, approval_levels, is_active, updated_at
            FROM workflow_configs WHERE request_type IS NOT NULL ORDER BY request_type
        """))
        return [
            {
                "id": str(r.id), "request_type": r.request_type, "name": r.name,
                "description": r.description, "levels": r.approval_levels,
                "is_active": r.is_active, "updated_at": _iso(r.updated_at),
            }
            for r in result
        ]

    async def update_levels(self, request_type: RequestType, levels: List[Dict[str, Any]], username: str) -> None:
        normalized = []
        for index, level in enumerate(levels, start=1):
            role = level.get("role")
            if role not in {Role.MANAGER.value, Role.HR.value, Role.ADMIN.value}:
                raise WorkflowError(f"Role d'approbation invalide : {role}", 422)
            timeout = int(level.get("timeout_hours", 48))
            if not 1 <= timeout <= 720:
                raise WorkflowError("Delai d'un niveau entre 1 et 720 heures", 422)
            normalized.append({
                "level": index, "role": role,
                "name": (level.get("name") or role)[:100], "timeout_hours": timeout,
            })
        if not 1 <= len(normalized) <= 5:
            raise WorkflowError("Entre 1 et 5 niveaux d'approbation", 422)
        result = await self.session.execute(
            text("""
                UPDATE workflow_configs SET approval_levels = CAST(:levels AS jsonb), updated_at = now()
                WHERE request_type = :request_type RETURNING id
            """),
            {"levels": json.dumps(normalized), "request_type": request_type.value},
        )
        if result.first() is None:
            raise WorkflowError("Configuration introuvable", 404)
        await self.session.commit()
        logger.info("Niveaux d'approbation modifies", request_type=request_type.value, by=username)

    # --- Instances ----------------------------------------------------------

    async def open(
        self,
        operation_id: str,
        request_type: RequestType,
        requested_by: str,
        request_id: Optional[str],
        request_data: Dict[str, Any],
        commit: bool = True,
    ) -> Dict[str, Any]:
        config = (await self.session.execute(
            text("SELECT id, approval_levels FROM workflow_configs WHERE request_type = :t AND is_active"),
            {"t": request_type.value},
        )).first()
        if config is None:
            raise WorkflowError(f"Aucun circuit actif pour le type {request_type.value}", 422)
        levels = list(config.approval_levels)
        if request_type == RequestType.LEAVER and not request_data.get("manager") and any(
                level["role"] == Role.MANAGER.value for level in levels):
            raise WorkflowError("Un responsable est requis par ce circuit de départ", 422)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=int(levels[0].get("timeout_hours", 48)))
        row = (await self.session.execute(
            text(f"""
                INSERT INTO workflow_instances
                    (workflow_config_id, operation_id, request_type, requested_by, request_id,
                     status, current_level, total_levels, levels, request_data, expires_at)
                VALUES
                    (:config_id, :operation_id, :request_type, :requested_by, :request_id,
                     'pending', 1, :total, CAST(:levels AS jsonb), CAST(:data AS jsonb), :expires_at)
                RETURNING {_INSTANCE_COLUMNS}
            """),
            {
                "config_id": config.id, "operation_id": operation_id, "request_type": request_type.value,
                "requested_by": requested_by, "request_id": request_id, "total": len(levels),
                "levels": json.dumps(levels), "data": json.dumps(request_data, default=str),
                "expires_at": expires_at,
            },
        )).first()
        if commit:
            await self.session.commit()
        logger.info("Workflow ouvert", instance_id=str(row.id), request_type=request_type.value, by=requested_by)
        return _instance_to_dict(row)

    async def get(self, instance_id: str, for_update: bool = False) -> Optional[Dict[str, Any]]:
        lock = " FOR UPDATE" if for_update else ""
        row = (await self.session.execute(
            text(f"SELECT {_INSTANCE_COLUMNS} FROM workflow_instances WHERE id = CAST(:id AS uuid){lock}"),
            {"id": instance_id},
        )).first()
        return _instance_to_dict(row) if row else None

    async def list(self, status: Optional[str] = None, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text(f"""
                SELECT {_INSTANCE_COLUMNS}, r.score AS risk_score, r.level AS risk_level, r.degraded AS risk_degraded
                FROM workflow_instances w
                LEFT JOIN LATERAL (
                    SELECT score, level, degraded FROM risk_assessments
                    WHERE operation_id = w.operation_id ORDER BY created_at DESC LIMIT 1
                ) r ON true
                WHERE (CAST(:status AS varchar) IS NULL OR w.status = :status)
                ORDER BY w.started_at DESC LIMIT :limit OFFSET :offset
            """),
            {"status": status, "limit": limit, "offset": offset},
        )
        return [_instance_to_dict(r) for r in result]

    async def pending_for(self, principal: Dict[str, Any]) -> List[Dict[str, Any]]:
        """File de l'approbateur : instances en attente a son niveau, hors ses propres demandes."""
        pending = await self.list(status="pending", limit=500)
        return [i for i in pending if can_decide(i, principal)]

    async def decisions(self, instance_id: str) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text("""
                SELECT level, approver_id, approver_name, approver_roles, decision, comments, decided_at
                FROM approval_decisions WHERE workflow_instance_id = CAST(:id AS uuid) ORDER BY level
            """),
            {"id": instance_id},
        )
        return [
            {
                "level": r.level, "approver": r.approver_id, "approver_name": r.approver_name,
                "approver_roles": r.approver_roles, "decision": r.decision,
                "comments": r.comments, "decided_at": _iso(r.decided_at),
            }
            for r in result
        ]

    async def decide(
        self, instance_id: str, principal: Dict[str, Any], approve: bool, comments: Optional[str]
    ) -> Dict[str, Any]:
        """Enregistre la decision du niveau courant. Ne commite pas : l'appelant termine la transaction."""
        instance = await self.get(instance_id, for_update=True)
        if instance is None:
            raise WorkflowError("Demande introuvable", 404)
        if instance.get("expires_at") and datetime.fromisoformat(instance["expires_at"]) <= datetime.now(timezone.utc):
            raise WorkflowError("Délai de décision dépassé", 409)
        if instance["status"] != "pending":
            raise WorkflowError(f"Demande deja close ({instance['status']})")
        if instance["requested_by"] == principal["username"]:
            raise WorkflowError("Le demandeur ne peut pas valider sa propre demande", 403)
        if not can_decide(instance, principal):
            raise WorkflowError(
                f"Ce niveau doit etre valide par le role {instance['current_level_role']}", 403
            )
        if not approve and not (comments or "").strip():
            raise WorkflowError("Un refus doit etre motive", 422)

        level = instance["current_level"]
        await self.session.execute(
            text("""
                INSERT INTO approval_decisions
                    (workflow_instance_id, level, approver_id, approver_name, approver_roles, decision, comments)
                VALUES (CAST(:id AS uuid), :level, :approver, :approver, CAST(:roles AS jsonb), :decision, :comments)
            """),
            {
                "id": instance_id, "level": level, "approver": principal["username"],
                "roles": json.dumps(principal.get("roles", [])),
                "decision": "approved" if approve else "rejected", "comments": comments,
            },
        )

        if not approve:
            new_status, next_level, expires_at = "rejected", level, None
        elif level >= instance["total_levels"]:
            new_status, next_level, expires_at = "approved", level, None
        else:
            next_level = level + 1
            timeout = next(
                (int(lvl.get("timeout_hours", 48)) for lvl in instance["levels"] if lvl.get("level") == next_level), 48
            )
            new_status, expires_at = "pending", datetime.now(timezone.utc) + timedelta(hours=timeout)

        closed = new_status != "pending"
        await self.session.execute(
            text("""
                UPDATE workflow_instances
                SET status = :status, current_level = :level, expires_at = :expires_at, updated_at = now(),
                    completed_at = CASE WHEN :closed THEN now() ELSE completed_at END,
                    closed_by = CASE WHEN :closed THEN :username ELSE closed_by END
                WHERE id = CAST(:id AS uuid)
            """),
            {
                "status": new_status, "level": next_level, "expires_at": expires_at, "closed": closed,
                "username": principal["username"], "id": instance_id,
            },
        )
        logger.info(
            "Decision enregistree", instance_id=instance_id, level=level,
            decision="approved" if approve else "rejected", by=principal["username"], status=new_status,
        )
        return await self.get(instance_id)

    async def cancel(self, instance_id: str, principal: Dict[str, Any], can_cancel_any: bool) -> Dict[str, Any]:
        instance = await self.get(instance_id, for_update=True)
        if instance is None:
            raise WorkflowError("Demande introuvable", 404)
        if instance.get("expires_at") and datetime.fromisoformat(instance["expires_at"]) <= datetime.now(timezone.utc):
            raise WorkflowError("Délai de décision dépassé", 409)
        if instance["status"] != "pending":
            raise WorkflowError(f"Demande deja close ({instance['status']})")
        if instance["requested_by"] != principal["username"] and not can_cancel_any:
            raise WorkflowError("Seul le demandeur ou un administrateur peut annuler", 403)
        await self.session.execute(
            text("""
                UPDATE workflow_instances
                SET status = 'cancelled', completed_at = now(), updated_at = now(), closed_by = :u
                WHERE id = CAST(:id AS uuid)
            """),
            {"u": principal["username"], "id": instance_id},
        )
        return await self.get(instance_id)

    async def expire_overdue(self) -> List[str]:
        """Passe en « expire » les demandes dont le niveau courant a depasse son delai."""
        result = await self.session.execute(text("""
            UPDATE workflow_instances
            SET status = 'expired', completed_at = now(), updated_at = now(), closed_by = 'system'
            WHERE status = 'pending' AND expires_at < now()
            RETURNING operation_id
        """))
        operation_ids = [str(r.operation_id) for r in result]
        return operation_ids
