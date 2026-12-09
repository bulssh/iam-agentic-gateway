"""Demandes d'acces : creation, approbation, execution (CU1 a CU4).

Chemin unique d'une demande :
  1. creation : une operation AWAITING_APPROVAL dans provisioning_operations
     et une instance de workflow, dans la meme transaction ;
  2. decisions des niveaux dans la console (WorkflowEngine) ;
  3. apres la derniere approbation, execution via MidPoint ; l'operation
     passe a SUCCESS ou FAILED (relance possible par un ingenieur IAM).

Seul ce service ecrit dans les cibles, et seulement apres approbation.
"""
import json
import re
import unicodedata
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional

import structlog
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.request_context import current_request_id

from app.services.audit_service import ActorType, AuditService, Category
from app.services.identity_service import IdentityService
from app.services.workflow_engine import RequestType, WorkflowEngine, WorkflowError

logger = structlog.get_logger()

OPERATION_TYPES = {
    RequestType.JOINER: "CREATE",
    RequestType.MOVER: "UPDATE",
    RequestType.LEAVER: "DISABLE",
    RequestType.ACCESS: "ASSIGN_ROLE",
}

ACCOUNT_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{1,62}$"


class AccessRequest(BaseModel):
    """Contenu d'une demande, tel que saisi dans la console ou propose par l'agent IA."""
    request_type: RequestType
    account_id: Optional[str] = Field(default=None, pattern=ACCOUNT_ID_PATTERN)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=255)
    department: Optional[str] = Field(default=None, max_length=100)
    job_title: Optional[str] = Field(default=None, max_length=150)
    manager: Optional[str] = Field(default=None, max_length=100)
    start_date: Optional[str] = Field(default=None, max_length=10)
    roles: List[str] = Field(default_factory=list, max_length=20)
    roles_to_remove: List[str] = Field(default_factory=list, max_length=50)
    justification: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_by_type(self):
        t = self.request_type
        if t == RequestType.JOINER:
            missing = [f for f in ("first_name", "last_name", "department", "job_title", "manager") if not getattr(self, f)]
            if missing:
                raise ValueError(f"Champs requis pour une arrivee : {', '.join(missing)}")
        elif not self.account_id:
            raise ValueError("Identifiant du compte requis")
        if t == RequestType.MOVER and not (self.department or self.job_title):
            raise ValueError("Une mutation indique le nouveau service ou le nouveau poste")
        if t == RequestType.ACCESS:
            if not self.roles:
                raise ValueError("Une demande d'acces indique au moins un role")
            if not (self.justification or "").strip():
                raise ValueError("Une demande d'acces doit etre justifiee")
        return self


def suggest_account_id(first_name: str, last_name: str) -> str:
    """Identifiant par defaut prenom.nom, sans accents (la regle d'attributs pourra le remplacer)."""
    def clean(value: str) -> str:
        value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return f"{clean(first_name)}.{clean(last_name)}"[:63]


# Executeur : appele apres la derniere approbation. Remplacable dans les tests.
Executor = Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]


async def _load_identity(username: str) -> Optional[Dict[str, Any]]:
    """Identite du miroir (reference), pour la creer dans MidPoint si elle n'y est pas encore."""
    from app.core.database import async_session

    async with async_session() as session:
        row = (await session.execute(text("""
            SELECT i.username, i.first_name, i.last_name, i.email, i.department, i.job_title, i.employee_id,
                   COALESCE(i.attributes->'roles', '[]'::jsonb) AS roles
            FROM identities i WHERE i.username = :u
        """), {"u": username})).mappings().first()
    return dict(row) if row else None


async def _role_descriptions(names: List[str]) -> Dict[str, str]:
    from app.core.database import async_session

    if not names:
        return {}
    async with async_session() as session:
        rows = (await session.execute(text(
            "SELECT name, COALESCE(description, '') AS d FROM business_roles WHERE name = ANY(:n)"),
            {"n": list(names)})).all()
    return {r.name: r.d for r in rows}


async def midpoint_executor(operation: Dict[str, Any], service=None, load_identity=None,
                            role_descriptions=None) -> Dict[str, Any]:
    """Execute l'operation approuvee via MidPoint (hub vers LDAP, Odoo, intranet).

    MidPoint ne connait au depart ni les roles metier ni les 200 identites du jeu : les roles
    sont crees a la volee (meme nom que le role metier), et une identite absente de MidPoint y est
    creee depuis le miroir avant un droit ponctuel, une mutation ou un depart. Une arrivee deja
    presente (relance apres un echec partiel) n'est pas recreee.
    """
    from app.models.provision import OperationType, ProvisioningRequest
    from app.services.midpoint_provision_service import get_midpoint_provision_service

    load_identity = load_identity or _load_identity
    role_descriptions = role_descriptions or _role_descriptions
    data = operation["input_attributes"]
    request_type = RequestType(operation["request_type"])
    attributes = {
        k: v for k, v in {
            "firstname": data.get("first_name"), "lastname": data.get("last_name"),
            "email": data.get("email"), "department": data.get("department"),
            "title": data.get("job_title"), "manager": data.get("manager"),
        }.items() if v
    }
    service = service or await get_midpoint_provision_service()
    account_id = operation["account_id"]
    result: Dict[str, Any] = {}

    async def assign(roles: List[str]) -> List[str]:
        descriptions = await role_descriptions(roles)
        done = []
        for role in roles:
            await service.ensure_role(role, descriptions.get(role) or f"Role metier {role}")
            if await service.assign_role(account_id, role):
                done.append(role)
        return done

    exists = await service.user_exists(account_id)
    if request_type == RequestType.JOINER:
        if exists:
            result = {"success": True, "account_id": account_id, "message": "Deja present dans MidPoint"}
        else:
            result = await service.execute(ProvisioningRequest(
                operation=OperationType.CREATE, target_systems=[], account_id=account_id, attributes=attributes))
        return {"midpoint": result, "assigned_roles": await assign(data.get("roles", []))}

    if not exists:
        identity = await load_identity(account_id)
        if not identity:
            raise RuntimeError(f"Identite inconnue du miroir et de MidPoint : {account_id}")
        await service.execute(ProvisioningRequest(
            operation=OperationType.CREATE, target_systems=[], account_id=account_id, attributes={
                k: v for k, v in {
                    "firstname": identity.get("first_name"), "lastname": identity.get("last_name"),
                    "email": identity.get("email"), "department": identity.get("department"),
                    "title": identity.get("job_title"), "employee_id": identity.get("employee_id"),
                }.items() if v}))
        current = identity.get("roles") or []
        if isinstance(current, str):
            current = json.loads(current)
        await assign([r for r in current if r not in (data.get("roles_to_remove") or [])])

    if request_type == RequestType.ACCESS:
        return {"assigned_roles": await assign(data.get("roles", []))}

    op_type = {RequestType.MOVER: OperationType.UPDATE, RequestType.LEAVER: OperationType.DISABLE}[request_type]
    result = await service.execute(ProvisioningRequest(
        operation=op_type, target_systems=[], account_id=account_id, attributes=attributes,
    ))
    if request_type == RequestType.MOVER:
        await assign(data.get("roles", []))
        for role in data.get("roles_to_remove", []):
            await service.remove_role(account_id, role)
    return {"midpoint": result}


class RequestService:
    def __init__(self, session: AsyncSession, executor: Optional[Executor] = None):
        self.session = session
        self.engine = WorkflowEngine(session)
        self.executor = executor or midpoint_executor

    async def create(
        self,
        request: AccessRequest,
        requested_by: str,
        request_id: Optional[str] = None,
        actor_type: ActorType = ActorType.HUMAN,
        on_behalf_of: Optional[str] = None,
    ) -> Dict[str, Any]:
        data = request.model_dump(mode="json", exclude_none=True)
        if request.request_type == RequestType.JOINER:
            data.update(await self._joiner_attributes(data))
        account_id = data.get("account_id") or suggest_account_id(request.first_name, request.last_name)
        data["account_id"] = account_id
        request_id = request_id or current_request_id() or uuid.uuid4().hex

        await self._ensure_no_pending(account_id)
        # Verification contre le miroir : compte, manager (decideur du niveau 1), roles metier.
        data = await IdentityService(self.session).prepare(request.request_type, data)

        row = (await self.session.execute(
            text("""
                INSERT INTO provisioning_operations
                    (correlation_id, operation_type, status, source_system, target_systems, account_id,
                     identity_type, input_attributes, requested_by, request_id, request_type)
                VALUES
                    (:request_id, CAST(:op_type AS operationtype), 'AWAITING_APPROVAL', 'console', 'MIDPOINT',
                     :account_id, 'employee', CAST(:data AS jsonb), :requested_by, :request_id, :request_type)
                RETURNING id
            """),
            {
                "request_id": request_id, "op_type": OPERATION_TYPES[request.request_type],
                "account_id": account_id, "data": json.dumps(data), "requested_by": requested_by,
                "request_type": request.request_type.value,
            },
        )).first()
        operation_id = str(row.id)
        await self.engine.open(
            operation_id=operation_id, request_type=request.request_type, requested_by=requested_by,
            request_id=request_id, request_data=data, commit=False,
        )
        await self.session.commit()
        logger.info("Demande creee", operation_id=operation_id, request_type=request.request_type.value,
                    account_id=account_id, by=requested_by, request_id=request_id)
        await AuditService(self.session).record(
            Category.WORKFLOW, f"request_{request.request_type.value}_created", actor=requested_by,
            actor_type=actor_type, on_behalf_of=on_behalf_of, status="pending",
            operation_id=operation_id, account_id=account_id,
            details={k: v for k, v in data.items() if k in ("roles", "roles_to_remove", "department", "job_title",
                                                            "manager", "new_manager", "justification")},
        )
        return await self.get(operation_id)

    async def _joiner_attributes(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Login, email et nom affiche calcules par les regles d'attributs (RGL-01), sauf saisie explicite.

        Les attributs par systeme cible sont gardes dans la demande pour que les
        approbateurs voient ce qui sera cree.
        """
        from app.services.rule_engine import RuleEngine
        engine = RuleEngine(self.session)
        try:
            identity = await engine.identity_attributes(data)
            context = {**data, **identity["attributes"]}
            if data.get("account_id"):
                context["login"] = data["account_id"]
            if data.get("email"):
                context["email"] = data["email"]
            targets = await engine.compute(context, rules=None)
        except Exception as exc:  # les regles n'empechent jamais une demande : repli prenom.nom
            logger.error("Regles d'attributs inapplicables", error=str(exc))
            return {}
        attrs = targets["attributes"].pop("identity", {})
        out: Dict[str, Any] = {"target_attributes": targets["attributes"]}
        if not data.get("account_id") and attrs.get("login"):
            if re.match(ACCOUNT_ID_PATTERN, attrs["login"]):
                out["account_id"] = attrs["login"]
            else:
                targets["errors"].append({"target_system": "identity", "attribute": "login",
                                          "error": f"Identifiant calcule invalide : {attrs['login'][:80]}"})
        if not data.get("email") and attrs.get("email"):
            out["email"] = attrs["email"]
        if attrs.get("display_name"):
            out["display_name"] = attrs["display_name"]
        if identity["errors"] or targets["errors"]:
            out["rule_errors"] = (identity["errors"] + targets["errors"])[:10]
        return out

    async def _ensure_no_pending(self, account_id: str) -> None:
        existing = (await self.session.execute(
            text("""
                SELECT 1 FROM provisioning_operations
                WHERE account_id = :a AND status = 'AWAITING_APPROVAL' LIMIT 1
            """),
            {"a": account_id},
        )).first()
        if existing:
            raise WorkflowError(f"Une demande est deja en attente pour {account_id}")

    async def get(self, operation_id: str) -> Optional[Dict[str, Any]]:
        row = (await self.session.execute(
            text("""
                SELECT o.id, o.request_type, o.operation_type, o.status, o.account_id, o.input_attributes,
                       o.requested_by, o.request_id, o.error_message, o.execution_result,
                       o.created_at, o.updated_at, o.completed_at, w.id AS workflow_id
                FROM provisioning_operations o
                LEFT JOIN workflow_instances w ON w.operation_id = o.id
                WHERE o.id = CAST(:id AS uuid)
            """),
            {"id": operation_id},
        )).first()
        if row is None:
            return None
        result = {
            "id": str(row.id), "request_type": row.request_type, "operation_type": row.operation_type,
            "status": row.status, "account_id": row.account_id, "input_attributes": row.input_attributes or {},
            "requested_by": row.requested_by, "request_id": row.request_id, "error_message": row.error_message,
            "execution_result": row.execution_result,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "workflow": None, "decisions": [],
        }
        if row.workflow_id:
            result["workflow"] = await self.engine.get(str(row.workflow_id))
            result["decisions"] = await self.engine.decisions(str(row.workflow_id))
        return result

    async def list(
        self, requested_by: Optional[str] = None, status: Optional[str] = None, limit: int = 50, offset: int = 0
    ) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text("""
                SELECT o.id, o.request_type, o.status, o.account_id, o.requested_by, o.created_at,
                       COALESCE(o.input_attributes->>'display_name',
                                concat_ws(' ', o.input_attributes->>'first_name', o.input_attributes->>'last_name'))
                           AS display_name,
                       w.id AS workflow_id, w.status AS workflow_status, w.current_level, w.total_levels
                FROM provisioning_operations o
                JOIN workflow_instances w ON w.operation_id = o.id
                WHERE (CAST(:by AS varchar) IS NULL OR o.requested_by = :by)
                  AND (CAST(:status AS varchar) IS NULL OR o.status = CAST(:status AS operationstatus))
                ORDER BY o.created_at DESC LIMIT :limit OFFSET :offset
            """),
            {"by": requested_by, "status": status, "limit": limit, "offset": offset},
        )
        return [
            {
                "id": str(r.id), "request_type": r.request_type, "status": r.status, "account_id": r.account_id,
                "display_name": r.display_name or r.account_id,
                "requested_by": r.requested_by, "created_at": r.created_at.isoformat() if r.created_at else None,
                "workflow_id": str(r.workflow_id), "workflow_status": r.workflow_status,
                "current_level": r.current_level, "total_levels": r.total_levels,
            }
            for r in result
        ]

    async def decide(
        self, instance_id: str, principal: Dict[str, Any], approve: bool, comments: Optional[str]
    ) -> Dict[str, Any]:
        """Decision sur le niveau courant ; execute la demande si c'etait la derniere approbation."""
        before = await self.engine.get(instance_id)
        decided_level = before["current_level"] if before else None
        instance = await self.engine.decide(instance_id, principal, approve, comments)
        operation_id = instance["operation_id"]
        if instance["status"] == "rejected":
            await self._set_status(operation_id, "REJECTED", error=f"Refusee par {principal['username']}")
        elif instance["status"] == "approved":
            await self._set_status(operation_id, "APPROVED")
        await self.session.commit()

        await AuditService(self.session).record(
            Category.WORKFLOW, "approval_granted" if approve else "approval_rejected",
            actor=principal["username"], operation_id=operation_id, account_id=instance["request_data"].get("account_id"),
            status=instance["status"],
            details={"level": decided_level, "comments": comments, "roles": principal.get("roles", [])},
        )

        if instance["status"] == "approved":
            try:
                await self.execute(operation_id)
            except WorkflowError as exc:
                if exc.status_code != 503:
                    raise
                # Arret d'urgence : la demande reste approuvee, a executer a la reprise.
        return await self.get(operation_id)

    async def cancel(self, instance_id: str, principal: Dict[str, Any], can_cancel_any: bool) -> Dict[str, Any]:
        instance = await self.engine.cancel(instance_id, principal, can_cancel_any)
        await self._set_status(instance["operation_id"], "REJECTED", error=f"Annulee par {principal['username']}")
        await self.session.commit()
        await AuditService(self.session).record(Category.WORKFLOW, "request_cancelled", actor=principal["username"],
                                    operation_id=instance["operation_id"],
                                    account_id=instance["request_data"].get("account_id"))
        return await self.get(instance["operation_id"])

    async def execute(self, operation_id: str) -> Dict[str, Any]:
        """Execute une demande approuvee (ou relance une execution en echec)."""
        operation = await self.get(operation_id)
        if operation is None:
            raise WorkflowError("Demande introuvable", 404)
        if operation["status"] not in ("APPROVED", "FAILED"):
            raise WorkflowError(f"Execution impossible au statut {operation['status']}")
        if not operation["workflow"] or operation["workflow"]["status"] != "approved":
            raise WorkflowError("La demande n'a pas ete approuvee", 403)
        if await AuditService(self.session).get_system_state("provisioning_enabled", "true") == "false":
            raise WorkflowError("Provisionnement arrete (arret d'urgence) : execution a relancer a la reprise", 503)

        await self._set_status(operation_id, "IN_PROGRESS")
        await self.session.commit()
        try:
            result = await self.executor(operation)
        except Exception as exc:  # MidPoint indisponible, refus de la cible...
            logger.error("Execution en echec", operation_id=operation_id, error=str(exc))
            await self._set_status(operation_id, "FAILED", error=str(exc)[:1000])
            await self.session.commit()
            await AuditService(self.session).record(
                Category.PROVISION, f"{operation['request_type']}_execution_failed", actor="gateway",
                actor_type=ActorType.SYSTEM, severity="ERROR", status="failed", operation_id=operation_id,
                account_id=operation["account_id"], target_system="MIDPOINT", details={"error": str(exc)[:500]},
            )
            return await self.get(operation_id)
        else:
            await self._set_status(operation_id, "SUCCESS", result=result, completed=True)
            midpoint_oid = ((result or {}).get("midpoint") or {}).get("oid")
            await IdentityService(self.session).apply(
                RequestType(operation["request_type"]), operation["input_attributes"], midpoint_oid
            )
            logger.info("Demande executee", operation_id=operation_id)
        await self.session.commit()
        await AuditService(self.session).record(
            Category.PROVISION, f"{operation['request_type']}_executed", actor="gateway", actor_type=ActorType.SYSTEM,
            operation_id=operation_id, account_id=operation["account_id"], target_system="MIDPOINT",
        )
        return await self.get(operation_id)

    async def expire_overdue(self) -> List[str]:
        operation_ids = await self.engine.expire_overdue()
        for operation_id in operation_ids:
            await self._set_status(operation_id, "REJECTED", error="Delai d'approbation depasse")
        await self.session.commit()
        for operation_id in operation_ids:
            await AuditService(self.session).record(Category.WORKFLOW, "request_expired", actor="scheduler",
                                        actor_type=ActorType.SYSTEM, status="expired", operation_id=operation_id)
        if operation_ids:
            logger.info("Demandes expirees", count=len(operation_ids))
        return operation_ids

    async def _set_status(
        self, operation_id: str, status: str, error: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None, completed: bool = False,
    ) -> None:
        await self.session.execute(
            text("""
                UPDATE provisioning_operations
                SET status = CAST(:status AS operationstatus), updated_at = now(),
                    error_message = :error,
                    execution_result = COALESCE(CAST(:result AS jsonb), execution_result),
                    completed_at = CASE WHEN :completed THEN now() ELSE completed_at END
                WHERE id = CAST(:id AS uuid)
            """),
            {
                "status": status, "error": error, "completed": completed, "id": operation_id,
                "result": json.dumps(result, default=str) if result is not None else None,
            },
        )


async def expire_overdue_requests() -> None:
    """Tache planifiee : expire les demandes dont le delai d'approbation est depasse."""
    from app.core.database import async_session

    async with async_session() as session:
        await RequestService(session).expire_overdue()


Deleter = Callable[[str], Awaitable[Any]]


async def midpoint_deleter(username: str) -> Any:
    from app.models.provision import OperationType, ProvisioningRequest
    from app.services.midpoint_provision_service import get_midpoint_provision_service

    service = await get_midpoint_provision_service()
    return await service.execute(ProvisioningRequest(
        operation=OperationType.DELETE, target_systems=[], account_id=username, attributes={},
    ))


async def purge_leavers(session: AsyncSession, deleter: Optional[Deleter] = None) -> List[str]:
    """Supprime les comptes des departs dont le delai de conservation est echu (CU3)."""
    deleter = deleter or midpoint_deleter
    identities = IdentityService(session)
    deleted = []
    for username in await identities.due_for_deletion():
        try:
            await deleter(username)
        except Exception as exc:
            logger.error("Suppression d'un depart en echec", username=username, error=str(exc))
            continue
        await identities.mark_deleted(username)
        await session.commit()
        await AuditService(session).record(Category.PROVISION, "leaver_deleted", actor="scheduler",
                                    actor_type=ActorType.SYSTEM, account_id=username, target_system="MIDPOINT")
        deleted.append(username)
    if deleted:
        logger.info("Departs supprimes apres conservation", count=len(deleted))
    return deleted


async def purge_leavers_job() -> None:
    from app.core.database import async_session

    async with async_session() as session:
        await purge_leavers(session)

