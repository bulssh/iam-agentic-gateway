"""
Reglages IA (IA niveau 0, IA-11) : fournisseur LLM, quota, embeddings.

  - GET    /settings                 : fournisseurs (sans cle), fournisseur actif, quota, embeddings
  - PUT    /providers/{name}         : creer ou modifier un fournisseur (cle chiffree en base)
  - POST   /providers/{name}/activate: activer ("env" = revenir aux variables d'environnement)
  - DELETE /providers/{name}
  - POST   /test                     : verification du modele actif (sortie JSON, puis appel d'outil)
  - POST   /reindex                  : reconstruit la base vectorielle depuis PostgreSQL
La cle API n'est jamais renvoyee ni journalisee.
"""
from typing import Literal, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.ai.embeddings import get_embedder
from app.ai.llm_client import LLMClient, LLMError, active_provider, is_local
from app.core.config import settings
from app.core.crypto import EncryptionUnavailable, encrypt
from app.core.database import get_session
from app.core.qdrant_store import AUDIT_COLLECTION, REQUEST_COLLECTION, audit_text, qdrant_store, request_text
from app.core.rbac import Permission
from app.core.security import require_permission
from app.services.audit_service import AuditService, Category

router = APIRouter()
logger = structlog.get_logger()

NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,49}$"


class ProviderBody(BaseModel):
    base_url: str = Field(pattern=r"^https?://[^\s]+$", max_length=255)
    model: str = Field(min_length=1, max_length=100)
    # None : cle inchangee ; "" : cle effacee
    api_key: Optional[str] = Field(default=None, max_length=500)
    structured_output: Literal["json_schema", "json_object"] = "json_schema"


class ConnectionTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool
    message: str


@router.get("/settings")
async def get_ai_settings(
    _: dict = Depends(require_permission(Permission.CONFIG_READ)),
    session=Depends(get_session),
):
    rows = (await session.execute(text("""
        SELECT name, base_url, model, api_key_encrypted IS NOT NULL AS has_key, structured_output, is_active,
               updated_at
        FROM llm_providers ORDER BY name
    """))).all()
    active = await active_provider(session)
    embedder = get_embedder()
    return {
        "active": {"name": active.name, "base_url": active.base_url, "model": active.model,
                   "has_key": bool(active.api_key), "structured_output": active.structured_output,
                   "local": is_local(active)},
        "providers": [{"name": r.name, "base_url": r.base_url, "model": r.model, "has_key": r.has_key,
                       "structured_output": r.structured_output, "is_active": r.is_active,
                       "updated_at": r.updated_at.isoformat() if r.updated_at else None} for r in rows],
        "env_default": {"base_url": settings.LLM_BASE_URL, "model": settings.LLM_MODEL,
                        "has_key": bool(settings.LLM_API_KEY), "structured_output": "json_object" if settings.LLM_STRUCTURED_OUTPUT == "json_object"
                        else "json_schema"},
        # Modele local : les limites Groq ne s'appliquent pas, seuls les compteurs sont affiches.
        "usage": {**await LLMClient(session, active).usage(active.model), "applied": not is_local(active)},
        "embeddings": {"model": embedder.name if embedder else None, "dim": embedder.dim if embedder else None,
                       "vector_store": await qdrant_store.stats()},
        "encryption_available": bool(settings.APP_ENCRYPTION_KEY),
    }


@router.put("/providers/{name}")
async def upsert_provider(
    name: str,
    body: ProviderBody,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    import re

    if not re.match(NAME_PATTERN, name) or name == "env":
        raise HTTPException(status_code=400, detail="Nom invalide (minuscules, chiffres, - et _ ; « env » reserve)")
    key_sql, params = "", {"name": name, "url": body.base_url, "model": body.model, "mode": body.structured_output}
    if body.api_key is not None:
        try:
            params["key"] = encrypt(body.api_key) if body.api_key else None
        except EncryptionUnavailable as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        key_sql = ", api_key_encrypted = :key"
    exists = (await session.execute(text("SELECT 1 FROM llm_providers WHERE name = :name"), params)).first()
    if exists:
        await session.execute(text(f"""
            UPDATE llm_providers SET base_url = :url, model = :model, structured_output = :mode,
                updated_at = now(){key_sql}
            WHERE name = :name
        """), params)
    else:
        params.setdefault("key", None)
        await session.execute(text("""
            INSERT INTO llm_providers (name, base_url, model, api_key_encrypted, structured_output)
            VALUES (:name, :url, :model, :key, :mode)
        """), params)
    await session.commit()
    await AuditService(session).record(
        Category.SYSTEM, "llm_provider_saved", actor=current_user["username"], severity="WARNING",
        details={"provider": name, "base_url": body.base_url, "model": body.model,
                 "structured_output": body.structured_output,
                 "api_key": "inchangee" if body.api_key is None else ("effacee" if body.api_key == "" else "modifiee")},
    )
    return {"name": name, "saved": True}


@router.post("/providers/{name}/activate")
async def activate_provider(
    name: str,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    await session.execute(text("UPDATE llm_providers SET is_active = false WHERE is_active"))
    if name != "env":
        updated = await session.execute(
            text("UPDATE llm_providers SET is_active = true, updated_at = now() WHERE name = :n"), {"n": name})
        if updated.rowcount == 0:
            await session.rollback()
            raise HTTPException(status_code=404, detail="Fournisseur inconnu")
    await session.commit()
    await AuditService(session).record(Category.SYSTEM, "llm_provider_activated", actor=current_user["username"],
                                       severity="WARNING", details={"provider": name})
    return {"active": name}


@router.delete("/providers/{name}")
async def delete_provider(
    name: str,
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    deleted = await session.execute(text("DELETE FROM llm_providers WHERE name = :n"), {"n": name})
    if deleted.rowcount == 0:
        raise HTTPException(status_code=404, detail="Fournisseur inconnu")
    await session.commit()
    await AuditService(session).record(Category.SYSTEM, "llm_provider_deleted", actor=current_user["username"],
                                       severity="WARNING", details={"provider": name})
    return {"deleted": name}


# Outil factice du test : on verifie seulement que le modele sait demander un appel d'outil
# bien forme (le copilote et les enquetes en dependent). Il n'est jamais execute.
_TEST_TOOL = {"type": "function", "function": {
    "name": "consulter_compte",
    "description": "Renvoie la fiche d'un compte a partir de son identifiant.",
    "parameters": {"type": "object", "properties": {"login": {"type": "string", "description": "Identifiant"}},
                   "required": ["login"]}}}


@router.post("/test")
async def test_provider(
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    """Verifie le modele actif : une sortie JSON validee, puis un appel d'outil.

    Les deux capacites sont utiles : la premiere sert a l'analyse de risque et a la surveillance,
    la seconde au copilote et aux enquetes. Un petit modele local peut reussir l'une sans l'autre.
    """
    client = LLMClient(session)
    provider = await client.provider()
    base = {"provider": provider.name, "model": provider.model, "local": is_local(provider)}
    try:
        result, meta = await client.complete_json(
            "connection_test",
            "Tu verifies une connexion technique. Reponds en JSON.",
            "Reponds ok = true et un message court en francais.",
            {"verification": "connexion"},
            ConnectionTest,
            max_tokens=300,
        )
    except LLMError as exc:
        return {**base, "ok": False, "error": str(exc)}

    tools: dict = {"tools_ok": False}
    try:
        reply, tool_meta = await client.chat_with_tools(
            "connection_test_tools",
            [{"role": "system", "content": "Tu es un assistant IAM. Utilise les outils fournis."},
             {"role": "user", "content": "Consulte le compte dont l'identifiant est jdupont."}],
            [_TEST_TOOL],
            max_tokens=300,
        )
        call = next((c for c in reply["tool_calls"] if c["name"] == "consulter_compte"), None)
        tools = {"tools_ok": bool(call and call["arguments"].get("login")),
                 "tools_latency_ms": tool_meta["latency_ms"]}
        if not tools["tools_ok"]:
            tools["tools_error"] = "Le modele a repondu sans appeler l'outil attendu"
    except LLMError as exc:
        tools["tools_error"] = str(exc)
    return {"ok": result.ok, "message": result.message, **meta, **tools}


@router.post("/reindex")
async def reindex_vectors(
    current_user: dict = Depends(require_permission(Permission.CONFIG_WRITE)),
    session=Depends(get_session),
):
    """Reconstruit les collections Qdrant a partir de PostgreSQL (source de verite)."""
    if not qdrant_store.is_connected and not await qdrant_store.connect():
        raise HTTPException(status_code=503, detail="Base vectorielle ou modele d'embedding indisponible")
    counts = {AUDIT_COLLECTION: 0, REQUEST_COLLECTION: 0}
    batch = 64
    offset = 0
    while True:
        rows = (await session.execute(text("""
            SELECT id, event_type::text AS event_type, action, actor, actor_type, account_id, target_system,
                   status, details, created_at
            FROM audit_logs ORDER BY seq LIMIT :l OFFSET :o
        """), {"l": batch, "o": offset})).mappings().all()
        if not rows:
            break
        counts[AUDIT_COLLECTION] += await qdrant_store.upsert(AUDIT_COLLECTION, [{
            "id": r["id"], "text": audit_text(dict(r)),
            "payload": {"event_type": r["event_type"], "action": r["action"], "actor": r["actor"],
                        "actor_type": r["actor_type"], "account_id": r["account_id"],
                        "created_at": r["created_at"].isoformat() if r["created_at"] else None},
        } for r in rows])
        offset += batch
    offset = 0
    while True:
        rows = (await session.execute(text("""
            SELECT id, request_type, status::text AS status, account_id, input_attributes, created_at
            FROM provisioning_operations WHERE request_type IS NOT NULL ORDER BY created_at LIMIT :l OFFSET :o
        """), {"l": batch, "o": offset})).mappings().all()
        if not rows:
            break
        counts[REQUEST_COLLECTION] += await qdrant_store.upsert(REQUEST_COLLECTION, [{
            "id": r["id"], "text": request_text(dict(r)),
            "payload": {"request_type": r["request_type"], "status": r["status"], "account_id": r["account_id"],
                        "decision_reason": (r["input_attributes"] or {}).get("decision_reason")},
        } for r in rows])
        offset += batch
    await AuditService(session).record(Category.SYSTEM, "vector_store_reindexed", actor=current_user["username"],
                                       details=counts)
    return {"indexed": counts}
