"""
Gateway IAM - Point d'entree principal de l'application.

Ce module constitue le coeur de la passerelle de provisionnement multi-cibles.
Il configure l'application FastAPI, enregistre tous les routeurs (API endpoints),
gere le cycle de vie (demarrage/arret) des services externes, et expose les
endpoints de sante et racine.

Services geres au demarrage :
    1. PostgreSQL : base de donnees principale (operations, audit, workflows)
    2. MemoryStore : cache local charge depuis PostgreSQL pour lectures rapides
    3. Redis : cache distribue pour sessions JWT et blacklist de tokens
    4. Qdrant : moteur de recherche vectorielle pour logs d'audit semantique
    5. APScheduler : planificateur de taches periodiques (reconciliation, sync)
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import structlog

# Import de tous les modules API definissant les routeurs REST
from app.api import agent, ai, monitoring, identities, provision, requests, rules, workflow, reconcile, admin, connectors, webhooks, midpoint, scheduler, users
from app.core.config import settings, validate_secrets
from app.core.request_context import RequestIdMiddleware
from app.api.openapi_doc import install_openapi
from app.core.security_headers import SecurityHeadersMiddleware, register_documentation, server_error
from app.core.database import async_session, init_db
from app.core.logging import setup_logging
from app.core.redis_client import redis_client
from app.core.qdrant_store import qdrant_store
from app.services.auth_service import ensure_bootstrap_admin
from app.services.scheduler_service import init_scheduler, shutdown_scheduler

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Gestionnaire du cycle de vie de l'application (startup/shutdown).

    Utilise le pattern asynccontextmanager de FastAPI :
    - Code avant 'yield' = demarrage (initialisation des services)
    - Code apres 'yield' = arret (liberation des ressources)

    Ordre de demarrage : Logs -> PostgreSQL -> Cache -> Redis -> Qdrant -> Scheduler
    Ordre d'arret : Scheduler -> Redis
    """
    # --- PHASE DE DEMARRAGE ---
    setup_logging()
    logger.info("Starting Gateway IAM", version=app.version)
    # Verifier PostgreSQL (le schema est cree par Alembic au demarrage du conteneur)
    validate_secrets()  # refuse de demarrer sans secret JWT solide
    await init_db()
    # Premier administrateur si la base n'en contient aucun (mot de passe dans les logs)
    async with async_session() as session:
        await ensure_bootstrap_admin(session)
    # Connecter Redis pour les sessions JWT et la blacklist de tokens revoques
    redis_ok = await redis_client.connect()
    logger.info("Redis connection", status="connected" if redis_ok else "unavailable")
    # Connecter Qdrant pour la recherche semantique dans les logs d'audit
    qdrant_ok = await qdrant_store.connect()
    logger.info("Qdrant connection", status="connected" if qdrant_ok else "unavailable")
    # Demarrer APScheduler pour les taches periodiques (sync Odoo->MidPoint, etc.)
    init_scheduler()
    logger.info("Scheduler initialized")
    yield  # L'application tourne ici jusqu'a l'arret
    # --- PHASE D'ARRET ---
    shutdown_scheduler()  # Arreter le scheduler (attendre fin des taches en cours)
    await redis_client.close()  # Fermer la connexion Redis
    logger.info("Shutting down Gateway IAM")


app = FastAPI(
    title="Gateway IAM - Passerelle de Provisionnement",
    description="""
    Passerelle intelligente pour le provisionnement multi-cibles des identites.

    ## Fonctionnalites
    * **Provisionnement multi-cibles** : AD/LDAP, SQL, Odoo, GLPI, Keycloak, Firebase
    * **Regles dynamiques** : Calcul d'attributs via YAML/JSON editables
    * **Workflow d'approbation** : Validation pre/post avec N niveaux
    * **Agent IA** : Assistance pour mapping et adaptation
    * **Reconciliation** : Synchronisation automatique avec MidPoint
    * **Audit** : Logs vectoriels avec recherche semantique
    """,
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)
register_documentation(app)
install_openapi(app)
app.add_exception_handler(Exception, server_error)

# Configuration CORS (Cross-Origin Resource Sharing)
# Necessaire pour que le frontend React (port 3000/80) communique avec le backend (port 8000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)
# Identifiant de requete propage dans les logs et l'audit (X-Request-ID)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

# =============================================================================
# ENREGISTREMENT DES ROUTEURS (ENDPOINTS API)
# Chaque routeur correspond a un module fonctionnel de la gateway.
# =============================================================================
app.include_router(provision.router, prefix="/api/v1/provision", tags=["Provisionnement"])  # CRUD comptes sur systemes cibles
app.include_router(rules.router, prefix="/api/v1/rules", tags=["Regles"])  # Regles de mapping d'attributs Jinja2
app.include_router(identities.router, prefix="/api/v1/identities", tags=["Identites"])  # Miroir des identites MidPoint
app.include_router(requests.router, prefix="/api/v1/requests", tags=["Demandes"])  # Arrivees, mutations, departs, droits
app.include_router(workflow.router, prefix="/api/v1/workflow", tags=["Workflow"])  # Approbations dans la console
app.include_router(reconcile.router, prefix="/api/v1/reconcile", tags=["Reconciliation"])  # Sync et divergences
app.include_router(admin.router, prefix="/api/v1/admin", tags=["Administration"])  # Auth, statut, arret urgence
app.include_router(connectors.router, prefix="/api/v1/connectors", tags=["Connecteurs"])  # CRUD connecteurs dynamiques
app.include_router(webhooks.router, tags=["Webhooks MidPoint"])  # Notifications entrantes MidPoint
app.include_router(midpoint.router, prefix="/api/v1", tags=["MidPoint Orchestration"])  # Pilotage MidPoint REST
app.include_router(scheduler.router, prefix="/api/v1/scheduler", tags=["Planification Sync"])  # Jobs APScheduler
app.include_router(users.router, prefix="/api/v1/users", tags=["Gestion Utilisateurs"])  # CRUD utilisateurs gateway
app.include_router(monitoring.router, prefix="/api/v1/monitoring", tags=["Surveillance"])  # Rapport de nuit de l'agent IA
app.include_router(agent.router, prefix="/api/v1/agent", tags=["Copilote"])  # Enquetes et plans a valider
app.include_router(ai.router, prefix="/api/v1/ai", tags=["IA"])  # Reglages IA : fournisseur LLM, quota, embeddings


@app.get("/health", tags=["Health"])
async def health_check():
    """Verification de l'etat de la gateway."""
    return {
        "status": "healthy",
        "version": app.version,
        "service": "Gateway IAM"
    }


@app.get("/", tags=["Root"])
async def root():
    """Point d'entree racine."""
    return {
        "message": "Gateway IAM - Passerelle de Provisionnement Multi-Cibles",
        "docs": "/docs",
        "health": "/health"
    }
