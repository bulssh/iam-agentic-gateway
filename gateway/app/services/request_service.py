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
from datetime import date, datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional

import structlog
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.request_context import current_request_id
from app.services.write_guard import require_writes, writes_enabled

from app.services.audit_service import ActorType, AuditService, Category
from app.services.identity_service import IdentityService
from app.services.workflow_engine import RequestType, WorkflowEngine, WorkflowError

logger = structlog.get_logger()

# Message d'une demande approuvee dont l'execution attend le retour de MidPoint (mode degrade, PRV-06)
DEFERRED_PREFIX = "MidPoint injoignable : execution reportee, relancee automatiquement a son retour."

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
        if self.start_date is not None:
            if date.fromisoformat(self.start_date).isoformat() != self.start_date:
                raise ValueError("Format requis : AAAA-MM-JJ")
        if t != RequestType.MOVER and self.roles_to_remove:
            raise ValueError("Le retrait de rôles est réservé aux mutations")
        if t == RequestType.LEAVER and self.roles:
            raise ValueError("Une demande de départ ne peut pas attribuer de rôles")
        if set(self.roles).intersection(self.roles_to_remove):
            raise ValueError("Un rôle ne peut pas être ajouté et retiré simultanément")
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
    first, last = clean(first_name), clean(last_name)
    login = f"{first}.{last}"[:63]
    if not first or not last or not re.fullmatch(ACCOUNT_ID_PATTERN, login) or login.endswith("."):
        raise WorkflowError("Indiquez un identifiant de compte valide", 422)
    return login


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


async def _role_details(names: List[str]) -> Dict[str, Dict[str, Any]]:
    """{role: {"description": ..., "entitlements": [...]}} depuis business_roles."""
    from app.core.database import async_session

    if not names:
        return {}
    async with async_session() as session:
        rows = (await session.execute(text(
            "SELECT name, COALESCE(description, '') AS d, entitlements FROM business_roles WHERE name = ANY(:n)"),
            {"n": list(names)})).all()
    out = {}
    for r in rows:
        ents = r.entitlements
        if isinstance(ents, str):
            ents = json.loads(ents)
        out[r.name] = {"description": r.d, "entitlements": list(ents or [])}
    return out


def _entitlements(details: Dict[str, Dict[str, Any]], roles: List[str]) -> List[str]:
    return sorted({e for role in roles for e in (details.get(role) or {}).get("entitlements", [])})


class MidPointUnavailable(RuntimeError):
    """MidPoint ne repond pas : l'execution est reportee (mode degrade, PRV-06)."""


class ExecutionRolledBack(RuntimeError):
    """Une étape a échoué et les annulations ont été tentées (PRV-05)."""

    def __init__(self, error: str, undone: List[str], not_undone: List[str]):
        super().__init__(
            f"Échec du provisionnement : {error.rstrip('.')}. "
            f"Annulations réussies : {' / '.join(undone) or 'aucune'}. "
            f"Annulations échouées : {' / '.join(not_undone) or 'aucune'}."
        )
        self.undone, self.not_undone = undone, not_undone


async def _rollback(undo: List[tuple], guard) -> tuple:
    undone, not_undone = [], []
    for label, action in reversed(undo):
        try:
            await guard()
            if await action() is False:
                raise RuntimeError("La cible a refusé l'annulation")
            undone.append(label)
        except Exception as exc:  # on continue : chaque etape est tentee
            logger.error("Annulation impossible", step=label, error=str(exc))
            not_undone.append(label)
    return undone, not_undone


async def _ldap_account_exists(account_id: str) -> bool:
    """Recherche exacte par uid dans OpenLDAP ; une erreur remonte (état inconnu)."""
    from app.connectors.ldap_connector import LDAPConnector

    ldap = LDAPConnector()

    def search() -> bool:
        conn = ldap._get_connection()
        try:
            return ldap_find(conn) is not None
        finally:
            conn.unbind()

    def ldap_find(conn):
        from ldap3 import SUBTREE
        from ldap3.utils.conv import escape_filter_chars
        conn.search(search_base=ldap.users_ou, search_filter=f"(uid={escape_filter_chars(account_id)})",
                    search_scope=SUBTREE, attributes=["uid"])
        return conn.entries[0] if conn.entries else None

    import asyncio
    return await asyncio.to_thread(search)


async def midpoint_executor(operation: Dict[str, Any], service=None, load_identity=None,
                            role_details=None, propagate=None, ldap_lookup=None) -> Dict[str, Any]:
    """Execute l'operation approuvee : MidPoint (identite, annuaire LDAP) puis applications.

    Chaque role metier est ecrit dans MidPoint avec une inducement vers la ressource OpenLDAP
    (compte et groupes « ldap:* » du role) : l'affecter cree le compte LDAP. Une identite absente
    de MidPoint y est créée depuis le miroir avant un droit ponctuel ou une mutation. Un départ ne recrée rien ;
    une arrivee deja presente (relance apres un echec partiel) n'est pas recreee.
    Odoo, Keycloak et l'intranet sont ensuite alimentes par la gateway (target_propagation).

    MidPoint injoignable avant toute ecriture : MidPointUnavailable (execution reportee, PRV-06).
    En cas d'échec, les annulations sont tentées dans l'ordre inverse.
    ExecutionRolledBack (PRV-05) détaille les résultats. La demande peut être relancée.
    """
    from app.models.provision import OperationType, ProvisioningRequest
    from app.services import target_propagation
    from app.services.midpoint_provision_service import get_midpoint_provision_service

    live = service is None

    async def guard():
        if live:
            await require_writes()

    load_identity = load_identity or _load_identity
    ldap_lookup = ldap_lookup or _ldap_account_exists
    role_details = role_details or _role_details
    propagate = propagate or target_propagation.propagate
    data = operation["input_attributes"]
    request_type = RequestType(operation["request_type"])
    attributes = {
        k: v for k, v in {
            "firstname": data.get("first_name"), "lastname": data.get("last_name"),
            "email": data.get("email"), "department": data.get("department"),
            "title": data.get("job_title"), "manager": data.get("new_manager") or data.get("manager"),
        }.items() if v
    }
    try:
        service = service or await get_midpoint_provision_service()
        available = getattr(service, "is_available", None)
        if available is not None and not await available():
            raise MidPointUnavailable("MidPoint ne repond pas")
    except MidPointUnavailable:
        raise
    except Exception as exc:
        raise MidPointUnavailable(str(exc)[:200]) from exc

    account_id = operation["account_id"]
    requested = list(data.get("roles") or [])
    removed_roles = list(data.get("roles_to_remove") or [])
    person = {k: data.get(k) for k in ("first_name", "last_name", "email", "department", "job_title")}
    held: List[str] = []  # roles deja portes (miroir), pour ne pas retirer un droit encore justifie
    undo: List[tuple] = []

    identity = None
    if request_type != RequestType.JOINER:
        identity = await load_identity(account_id)
        if identity:
            held = identity.get("roles") or []
            if isinstance(held, str):
                held = json.loads(held)
            for key in person:
                person[key] = person[key] or identity.get(key)

    details = await role_details(sorted(set(requested) | set(removed_roles) | set(held)))

    async def mp(op_type, attrs=None) -> Dict[str, Any]:
        await guard()
        result = await service.execute(ProvisioningRequest(
            operation=op_type, target_systems=[], account_id=account_id, attributes=attrs or {}))
        # Un refus de MidPoint (compte LDAP introuvable, objet supprime...) arrive en success = False,
        # sans exception : sans ce controle, un depart serait marque reussi alors que l'annuaire
        # n'a pas ete desactive.
        if isinstance(result, dict) and result.get("success") is False:
            raise RuntimeError(f"MidPoint a refuse l'operation {op_type.value} sur {account_id}"
                               + (f" : {result['error']}" if result.get("error") else ""))
        return result

    async def assign(roles: List[str]) -> List[str]:
        done = []
        for role in roles:
            info = details.get(role) or {}
            ldap_groups = [e.split(":", 1)[1] for e in info.get("entitlements", []) if e.startswith("ldap:")]
            await guard()
            await service.ensure_role(role, info.get("description") or f"Role metier {role}",
                                      ldap_groups=ldap_groups)
            await guard()
            if await service.assign_role(account_id, role):
                undo.append((f"MidPoint : retrait du rôle {role}", lambda r=role: service.remove_role(account_id, r)))
                done.append(role)
        return done

    try:
        exists = await service.user_exists(account_id)
        granted_roles = list(requested)
        if request_type == RequestType.JOINER:
            if exists:
                result = {"success": True, "account_id": account_id, "message": "Deja present dans MidPoint"}
            else:
                result = await mp(OperationType.CREATE, attributes)
                undo.append(("MidPoint : suppression de l’utilisateur",
                             lambda: mp(OperationType.DELETE)))
            output = {"midpoint": result, "assigned_roles": await assign(requested)}
            output["targets"] = await propagate("joiner", account_id, person, _entitlements(details, requested),
                                                undo=undo)
            return output

        if request_type == RequestType.LEAVER:
            if not exists:
                # L'absence de l'objet MidPoint ne prouve pas l'absence de son compte LDAP :
                # l'annuaire est relu directement. Absent des deux : rien à désactiver côté MidPoint.
                try:
                    in_ldap = await ldap_lookup(account_id)
                except Exception:
                    in_ldap = None
                complete = True
                try:
                    report = await propagate("leaver", account_id, person, [], undo=undo)
                except target_propagation.LeaverIncomplete as exc:
                    report, complete = exc.report, False
                if in_ldap is False:
                    if not complete:
                        raise target_propagation.LeaverIncomplete(
                            {"midpoint": "compte absent (MidPoint et OpenLDAP)", **report})
                    return {"targets": {"midpoint": "compte absent (MidPoint et OpenLDAP)", **report}}
                raise target_propagation.LeaverIncomplete(
                    {"midpoint": "à vérifier (objet MidPoint absent, compte OpenLDAP "
                                 + ("présent)" if in_ldap else "non vérifié)"), **report})
            result = await mp(OperationType.DISABLE, attributes)
            return {"midpoint": result, "targets": await propagate("leaver", account_id, person, [], undo=undo)}

        if not exists:
            if not identity:
                raise RuntimeError(f"Identite inconnue du miroir et de MidPoint : {account_id}")
            await mp(OperationType.CREATE, {
                k: v for k, v in {
                    "firstname": identity.get("first_name"), "lastname": identity.get("last_name"),
                    "email": identity.get("email"), "department": identity.get("department"),
                    "title": identity.get("job_title"), "employee_id": identity.get("employee_id"),
                }.items() if v})
            undo.append(("MidPoint : suppression de l’utilisateur", lambda: mp(OperationType.DELETE)))
            kept = [r for r in held if r not in removed_roles]
            await assign(kept)
            granted_roles = kept + [r for r in requested if r not in kept]

        if request_type == RequestType.ACCESS:
            output = {"assigned_roles": await assign(requested)}
            output["targets"] = await propagate("access", account_id, person,
                                                _entitlements(details, granted_roles), undo=undo)
            return output

        result = await mp(OperationType.UPDATE, attributes)
        await assign(requested)
        for role in removed_roles:
            await guard()
            if await service.remove_role(account_id, role) is False:
                raise RuntimeError(f"Retrait de rôle non confirmé : {role}")
            undo.append((f"MidPoint : réattribution du rôle {role}", lambda r=role: service.assign_role(account_id, r)))
        remaining = [r for r in held if r not in removed_roles] + requested
        still = set(_entitlements(details, remaining))
        revoked = [e for e in _entitlements(details, removed_roles) if e not in still]
        return {"midpoint": result,
                "targets": await propagate("mover", account_id, person, _entitlements(details, granted_roles),
                                           revoked, undo=undo)}
    except target_propagation.LeaverIncomplete:
        raise
    except Exception as exc:
        undone, not_undone = await _rollback(undo, guard)
        raise ExecutionRolledBack(str(exc)[:300], undone, not_undone) from exc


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
        *,
        pending_events: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Si pending_events est fourni, l'appelant possède la transaction et publie après commit."""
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
        event = dict(
            category=Category.WORKFLOW, action=f"request_{request.request_type.value}_created", actor=requested_by,
            actor_type=actor_type, on_behalf_of=on_behalf_of, status="pending",
            operation_id=operation_id, account_id=account_id,
            details={k: v for k, v in data.items() if k in ("roles", "roles_to_remove", "department", "job_title",
                                                            "manager", "new_manager", "justification")},
        )
        if pending_events is None:
            await self.session.commit()
            await AuditService(self.session).record(**event)
        else:
            pending_events.append(event)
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
            if re.fullmatch(ACCOUNT_ID_PATTERN, attrs["login"]):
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
        await self.session.execute(text(
            "SELECT pg_advisory_xact_lock(hashtextextended(:account, 0))"
        ), {"account": account_id})
        existing = (await self.session.execute(
            text("""
                SELECT 1 FROM provisioning_operations
                WHERE account_id = :a AND completed_at IS NULL AND status IN ('AWAITING_APPROVAL', 'APPROVED', 'IN_PROGRESS')
                LIMIT 1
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
        if operation["status"] not in ("APPROVED", "FAILED", "ROLLED_BACK"):
            raise WorkflowError(f"Execution impossible au statut {operation['status']}", 409)
        if not operation["workflow"] or operation["workflow"]["status"] != "approved":
            raise WorkflowError("La demande n'a pas ete approuvee", 403)
        if not await writes_enabled(self.session):
            raise WorkflowError("Provisionnement arrete (arret d'urgence) : execution a relancer a la reprise", 503)

        # Compare aussi la version observée : un échec rapide peut rendre le même statut.
        claimed = (await self.session.execute(text("""
            UPDATE provisioning_operations o
            SET status = 'IN_PROGRESS', updated_at = clock_timestamp(), error_message = NULL
            WHERE o.id = CAST(:id AS uuid) AND o.status = CAST(:seen AS operationstatus)
              AND o.updated_at IS NOT DISTINCT FROM :version
              AND EXISTS (SELECT 1 FROM workflow_instances w
                          WHERE w.operation_id = o.id AND w.status = 'approved')
            RETURNING o.id
        """), {"id": operation_id, "seen": operation["status"],
               "version": datetime.fromisoformat(operation["updated_at"]) if operation["updated_at"] else None}
        )).scalar_one_or_none()
        if claimed is None:
            await self.session.rollback()
            raise WorkflowError("La demande a changé ou est déjà prise en charge", 409)
        await self.session.commit()
        try:
            result = await self.executor(operation)
        except MidPointUnavailable as exc:  # mode degrade (PRV-06) : rien n'a ete ecrit, execution reportee
            logger.warning("MidPoint injoignable : execution reportee", operation_id=operation_id, error=str(exc))
            await self._set_status(operation_id, "APPROVED", error=f"{DEFERRED_PREFIX} {str(exc)[:300]}")
            await self.session.commit()
            await AuditService(self.session).record(
                Category.PROVISION, f"{operation['request_type']}_execution_deferred", actor="gateway",
                actor_type=ActorType.SYSTEM, severity="WARNING", status="deferred", operation_id=operation_id,
                account_id=operation["account_id"], target_system="MIDPOINT", details={"error": str(exc)[:500]},
            )
            return await self.get(operation_id)
        except Exception as exc:  # refus d'une cible... (etapes deja faites defaites : PRV-05)
            rolled_back = isinstance(exc, ExecutionRolledBack)
            logger.error("Execution en echec", operation_id=operation_id, error=str(exc))
            error = str(exc) if rolled_back else str(exc)[:1000]
            report = getattr(exc, "report", None)
            await self._set_status(operation_id, "ROLLED_BACK" if rolled_back else "FAILED", error=error,
                                   result={"targets": report} if report is not None else None)
            await self.session.commit()
            await AuditService(self.session).record(
                Category.PROVISION,
                f"{operation['request_type']}_execution_" + ("rolled_back" if rolled_back else "failed"),
                actor="gateway", actor_type=ActorType.SYSTEM, severity="ERROR", status="failed",
                operation_id=operation_id, account_id=operation["account_id"], target_system="MIDPOINT",
                details={"targets": report, "error": str(exc)[:500], "undone": getattr(exc, "undone", None),
                         "not_undone": getattr(exc, "not_undone", None)},
            )
            return await self.get(operation_id)
        else:
            await self._set_status(operation_id, "SUCCESS", result=result, completed=True)
            midpoint = (result or {}).get("midpoint")
            midpoint_oid = midpoint.get("oid") if isinstance(midpoint, dict) else None
            await IdentityService(self.session).apply(
                RequestType(operation["request_type"]), operation["input_attributes"], midpoint_oid
            )
            logger.info("Demande executee", operation_id=operation_id)
        await self.session.commit()
        await AuditService(self.session).record(
            Category.PROVISION, f"{operation['request_type']}_executed", actor="gateway", actor_type=ActorType.SYSTEM,
            operation_id=operation_id, account_id=operation["account_id"], target_system="MIDPOINT",
            details={"targets": (result or {}).get("targets") or {}},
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


async def replay_deferred_executions() -> List[str]:
    """Tache planifiee (mode degrade, PRV-06) : execute les demandes approuvees en attente de MidPoint.

    S'arrete a la premiere qui est encore reportee : MidPoint n'est pas revenu, inutile d'insister.
    """
    from app.core.database import async_session

    async with async_session() as session:
        if not await writes_enabled(session):
            return []
        rows = (await session.execute(text("""
            SELECT o.id FROM provisioning_operations o
            JOIN workflow_instances w ON w.operation_id = o.id AND w.status = 'approved'
            WHERE o.status = 'APPROVED' ORDER BY o.updated_at
        """))).all()
    done = []
    for row in rows:
        async with async_session() as session:
            try:
                result = await RequestService(session).execute(str(row.id))
            except WorkflowError as exc:
                if exc.status_code == 409:
                    continue
                if exc.status_code == 503:
                    break
                raise
        if result and result["status"] == "APPROVED":
            break
        done.append(str(row.id))
    if done:
        logger.info("Demandes reportees executees", count=len(done))
    return done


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
            if not await writes_enabled(session):
                break
            result = await deleter(username)
            if result is False or (isinstance(result, dict) and result.get("success") is False):
                raise RuntimeError("Suppression refusée par la cible")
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

