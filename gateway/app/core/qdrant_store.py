"""
Base vectorielle Qdrant : recherche par similarite (journal d'audit, demandes passees).

PostgreSQL reste la source de verite : chaque point Qdrant porte l'identifiant
de la ligne d'origine (meme UUID) et la base peut etre reconstruite a tout
moment (POST /api/v1/ai/reindex). Les vecteurs viennent du modele d'embedding
local (app.ai.embeddings), plus jamais d'un hachage.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import structlog

from app.ai.embeddings import get_embedder
from app.core.config import settings

logger = structlog.get_logger()

AUDIT_COLLECTION = "audit_logs"
REQUEST_COLLECTION = "access_requests"
COLLECTIONS = (AUDIT_COLLECTION, REQUEST_COLLECTION)


# Description en francais des actions du journal : la recherche par le sens (AUD-03)
# compare la question de l'auditeur a ces phrases, pas aux codes techniques.
ACTION_PHRASES = {
    "login": "connexion a la console", "login_failed": "echec de connexion a la console",
    "logout": "deconnexion", "password_changed": "changement de mot de passe",
    "user_created": "creation d'un compte de la console", "user_deactivated": "desactivation d'un compte de la console",
    "user_roles_changed": "modification des roles d'un compte de la console",
    "provision_success": "provisionnement execute sur les systemes cibles",
    "provision_failure": "echec de provisionnement", "leaver_deleted": "suppression des comptes d'un depart",
    "role_assigned_out_of_circuit": "attribution d'un role hors circuit d'approbation",
    "role_removed_out_of_circuit": "retrait d'un role hors circuit d'approbation",
    "discrepancy_delete": "suppression d'un compte lors de la reconciliation",
    "discrepancy_disable": "desactivation d'un compte lors de la reconciliation",
    "discrepancy_create": "creation d'un compte lors de la reconciliation",
    "discrepancy_revoke": "retrait d'un droit lors de la reconciliation",
    "discrepancy_ignore": "ecart de reconciliation ignore",
    "request_access_created": "demande d'acces ouverte", "request_joiner_created": "demande d'arrivee ouverte",
    "request_mover_created": "demande de mutation ouverte", "request_leaver_created": "demande de depart ouverte",
    "approval_granted": "approbation d'une demande", "approval_rejected": "refus d'une demande",
    "request_expired": "demande expiree", "request_cancelled": "demande annulee",
    "risk_assessed": "analyse de risque d'une demande par l'agent IA",
    "monitoring_report": "rapport de surveillance de nuit de l'agent IA",
    "agent_tool_call": "appel d'outil par l'agent IA", "llm_unavailable": "modele de langage indisponible",
    "emergency_stop": "arret d'urgence du provisionnement",
}


def _moment(created_at: Any) -> Optional[str]:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        when = created_at if isinstance(created_at, datetime) else datetime.fromisoformat(str(created_at))
    except (TypeError, ValueError):
        return None
    hour = when.astimezone(ZoneInfo("Europe/Paris")).hour
    if hour >= 22 or hour < 6:
        return "pendant la nuit, hors des heures de bureau"
    if hour < 8 or hour >= 19:
        return "en dehors des heures de bureau"
    return "pendant les heures de bureau"


def audit_text(entry: Dict[str, Any]) -> str:
    action = entry.get("action") or ""
    phrase = ACTION_PHRASES.get(action) or action.replace("_", " ")
    parts = [phrase, f"par {entry.get('actor')}" if entry.get("actor") else None,
             "agent IA" if entry.get("actor_type") == "ai-agent" else None,
             f"compte {entry.get('account_id')}" if entry.get("account_id") else None,
             f"systeme {entry.get('target_system')}" if entry.get("target_system") else None,
             f"statut {entry.get('status')}" if entry.get("status") else None,
             _moment(entry.get("created_at")) if entry.get("created_at") else None,
             entry.get("event_type"), action]
    details = entry.get("details") or {}
    if isinstance(details, dict):
        parts += [f"{k}: {v}" for k, v in details.items() if isinstance(v, (str, int, float)) and len(str(v)) < 200]
    return " | ".join(str(p) for p in parts if p not in (None, "", []))


def request_text(request: Dict[str, Any]) -> str:
    """Texte d'une demande d'acces : type, service, poste, roles, justification."""
    data = request.get("input_attributes") or request
    parts = [
        f"type: {request.get('request_type')}",
        f"service: {data.get('department')}" if data.get("department") else None,
        f"poste: {data.get('job_title')}" if data.get("job_title") else None,
        f"roles: {', '.join(data.get('roles') or [])}" if data.get("roles") else None,
        f"retraits: {', '.join(data.get('roles_to_remove') or [])}" if data.get("roles_to_remove") else None,
        f"justification: {data.get('justification')}" if data.get("justification") else None,
    ]
    return " | ".join(p for p in parts if p)


class QdrantStore:
    def __init__(self):
        self._client = None
        self._dim: Optional[int] = None

    async def connect(self, location: Optional[str] = None) -> bool:
        """Connexion et creation des collections ; location=':memory:' pour les tests."""
        embedder = get_embedder()
        if embedder is None:
            logger.warning("Qdrant non utilise : aucun modele d'embedding")
            return False
        try:
            from qdrant_client import AsyncQdrantClient
            from qdrant_client.models import Distance, VectorParams

            client = (AsyncQdrantClient(location=location) if location
                      else AsyncQdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT, timeout=5))
            existing = {c.name: c for c in (await client.get_collections()).collections}
            for name in COLLECTIONS:
                if name in existing:
                    info = await client.get_collection(name)
                    size = info.config.params.vectors.size
                    if size != embedder.dim:
                        # Ancienne collection (vecteurs par hachage, autre dimension) : on la recree.
                        await client.delete_collection(name)
                    else:
                        continue
                await client.create_collection(name, vectors_config=VectorParams(size=embedder.dim,
                                                                                 distance=Distance.COSINE))
            self._client, self._dim = client, embedder.dim
            logger.info("Qdrant connecte", collections=COLLECTIONS, dim=embedder.dim)
            return True
        except Exception as exc:
            logger.warning("Qdrant indisponible, recherche par similarite desactivee", error=str(exc))
            self._client = None
            return False

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    async def upsert(self, collection: str, items: List[Dict[str, Any]]) -> int:
        """items : [{id (UUID PostgreSQL), text, payload}]."""
        embedder = get_embedder()
        if not self._client or embedder is None or not items:
            return 0
        from qdrant_client.models import PointStruct

        try:
            vectors = await embedder.embed([i["text"] for i in items])
            await self._client.upsert(collection, points=[
                PointStruct(id=str(i["id"]), vector=v, payload={**i.get("payload", {}), "pg_id": str(i["id"]),
                                                                  "text": i["text"]})
                for i, v in zip(items, vectors)
            ])
            return len(items)
        except Exception as exc:
            logger.warning("Indexation vectorielle impossible", collection=collection, error=str(exc))
            return 0

    async def search(self, collection: str, text: str, limit: int = 5,
                     exclude_id: Optional[str] = None) -> List[Dict[str, Any]]:
        embedder = get_embedder()
        if not self._client or embedder is None:
            return []
        try:
            from qdrant_client.models import Filter, HasIdCondition

            vector = (await embedder.embed([text]))[0]
            query_filter = Filter(must_not=[HasIdCondition(has_id=[exclude_id])]) if exclude_id else None
            result = await self._client.query_points(collection, query=vector, limit=limit,
                                                     query_filter=query_filter, with_payload=True)
            return [{"pg_id": p.payload.get("pg_id"), "score": round(float(p.score), 4), **p.payload}
                    for p in result.points]
        except Exception as exc:
            logger.warning("Recherche vectorielle impossible", collection=collection, error=str(exc))
            return []

    # --- Compatibilite avec l'audit -----------------------------------------

    async def index_audit_log(self, entry: Dict[str, Any]) -> bool:
        return bool(await self.upsert(AUDIT_COLLECTION, [{
            "id": entry["db_id"], "text": audit_text(entry),
            "payload": {k: entry.get(k) for k in ("event_type", "action", "actor", "actor_type", "account_id",
                                                  "created_at")},
        }]))

    async def search_logs(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        hits = await self.search(AUDIT_COLLECTION, query, limit)
        return [{"db_id": h["pg_id"], "summary": h.get("text"), "score": h["score"]} for h in hits]

    async def stats(self) -> Dict[str, Any]:
        if not self._client:
            return {"status": "disconnected"}
        try:
            counts = {name: (await self._client.count(name)).count for name in COLLECTIONS}
            return {"status": "connected", "dim": self._dim, "points": counts}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}


qdrant_store = QdrantStore()
