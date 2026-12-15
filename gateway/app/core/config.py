"""
Configuration de la Gateway IAM via variables d'environnement.

Utilise pydantic-settings pour charger automatiquement les variables
d'environnement et le fichier .env. Valeurs par defaut pour dev local.

Sections :
  - Application : APP_NAME, DEBUG
  - Database : DATABASE_URL (PostgreSQL asyncpg)
  - Redis : REDIS_URL (cache, sessions, token blacklist)
  - LDAP : host, port, bind DN, base DN
  - SQL Target : base cible pour le provisionnement
  - Odoo : URL, DB, user, password (XML-RPC)
  - MidPoint : URL, user, password, MIDPOINT_ENABLED flag
  - Qdrant : URL (recherche semantique audit)
"""
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List
import os


class Settings(BaseSettings):
    """Configuration principale de l'application."""

    # Application
    APP_NAME: str = "Gateway IAM"
    DEBUG: bool = Field(default=False)

    # Database
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://gateway@localhost:5434/gateway"
    )
    REDIS_URL: str = Field(default="redis://localhost:6379/0")

    # MidPoint - Hub central IAM
    MIDPOINT_URL: str = Field(default="http://midpoint-core:8080/midpoint")
    MIDPOINT_USER: str = Field(default="administrator")
    MIDPOINT_PASSWORD: str = Field(default="")  # aucun mot de passe d'usine : .env (start.sh)
    MIDPOINT_ENABLED: bool = Field(default=True)  # Use MidPoint as central hub
    MIDPOINT_VERIFY_TLS: bool = Field(default=True)  # certificat verifie en HTTPS (False seulement en labo)

    # LDAP/AD
    LDAP_HOST: str = Field(default="localhost")
    LDAP_PORT: int = Field(default=10389)
    LDAP_BIND_DN: str = Field(default="cn=admin,dc=example,dc=com")
    LDAP_BIND_PASSWORD: str = Field(default="")
    LDAP_BASE_DN: str = Field(default="dc=example,dc=com")

    # Odoo
    ODOO_URL: str = Field(default="http://localhost:8069")
    ODOO_DB: str = Field(default="odoo")
    ODOO_USER: str = Field(default="admin")
    ODOO_PASSWORD: str = Field(default="")

    # SQL Target (Intranet)
    INTRANET_DB_URL: str = Field(
        default="postgresql://intranet@localhost:55432/intranet"
    )

    # Keycloak
    KEYCLOAK_URL: str = Field(default="http://localhost:8081")
    KEYCLOAK_REALM: str = Field(default="gateway")
    KEYCLOAK_CLIENT_ID: str = Field(default="gateway-client")
    KEYCLOAK_CLIENT_SECRET: str = Field(default="")
    KEYCLOAK_ADMIN_USER: str = Field(default="admin")
    KEYCLOAK_ADMIN_PASSWORD: str = Field(default="")

    # LLM : client au format OpenAI (Groq par defaut, Ollama possible). Valeurs par defaut ;
    # un fournisseur enregistre dans la console (Reglages IA) prend le dessus.
    LLM_BASE_URL: str = Field(default="https://api.groq.com/openai/v1")
    LLM_MODEL: str = Field(default="openai/gpt-oss-120b")
    # Modele des taches de fond (analyse de risque, surveillance) sur Groq : quota par minute distinct
    # de celui du copilote. Vide = meme modele pour tout.
    LLM_MODEL_BACKGROUND: str = Field(default="openai/gpt-oss-20b")
    LLM_API_KEY: str = Field(default="")
    LLM_TIMEOUT_SECONDS: float = Field(default=25.0)
    # Mode de sortie du fournisseur "env" : json_schema (Groq) ou json_object (Ollama)
    LLM_STRUCTURED_OUTPUT: str = Field(default="json_schema")
    # Modele local (Ollama sur la machine, un serveur prive) : pas de quota, mais generation plus lente
    LLM_LOCAL_TIMEOUT_SECONDS: float = Field(default=180.0)
    # Limites du plan gratuit Groq, par modele : la gateway attend ou s'arrete avant de les atteindre.
    LLM_MAX_REQUESTS_PER_MINUTE: int = Field(default=30)
    LLM_MAX_REQUESTS_PER_DAY: int = Field(default=1000)
    LLM_MAX_TOKENS_PER_MINUTE: int = Field(default=8000)
    LLM_MAX_TOKENS_PER_DAY: int = Field(default=200000)

    # Cle Fernet pour chiffrer les secrets en base (cles API des fournisseurs LLM)
    APP_ENCRYPTION_KEY: str = Field(default="")

    # Embeddings locaux (FastEmbed, multilingue, 384 dimensions)
    EMBEDDING_MODEL: str = Field(default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    EMBEDDING_CACHE_DIR: str = Field(default="/app/models")

    # Vector Store
    QDRANT_HOST: str = Field(default="localhost")
    QDRANT_PORT: int = Field(default=6333)

    # CORS
    CORS_ORIGINS: List[str] = Field(
        default=["http://localhost:3000", "http://localhost:3001", "http://localhost:8080"]
    )

    # JWT : aucun secret par defaut, le demarrage echoue s'il manque (voir validate_secrets)
    JWT_SECRET_KEY: str = Field(default="")
    JWT_ALGORITHM: str = Field(default="HS256")
    JWT_EXPIRE_MINUTES: int = Field(default=15)

    # Premier administrateur, cree au demarrage si aucun admin actif n'existe.
    # Sans mot de passe fourni, un mot de passe aleatoire est genere et ecrit une seule fois dans les logs.
    BOOTSTRAP_ADMIN_USERNAME: str = Field(default="admin")
    BOOTSTRAP_ADMIN_EMAIL: str = Field(default="admin@gateway.local")
    BOOTSTRAP_ADMIN_PASSWORD: str = Field(default="")

    # Protection de la connexion à la console
    LOGIN_MAX_FAILURES: int = Field(default=5, ge=1)
    LOGIN_LOCK_MINUTES: int = Field(default=15, ge=1)
    LOGIN_RATE_LIMIT: int = Field(default=60, ge=1)
    LOGIN_RATE_WINDOW_SECONDS: int = Field(default=60, ge=1)

    # Activer uniquement pour les réponses servies en HTTPS.
    HSTS_MAX_AGE_SECONDS: int = Field(default=0, ge=0)

    # Jeton partage exige sur les webhooks entrants (en-tete X-Gateway-Webhook-Token).
    # Vide = webhooks desactives.
    WEBHOOK_TOKEN: str = Field(default="")

    # Depart (CU3) : comptes desactives le jour meme, supprimes apres ce delai
    # Un lancement direct est conservateur tant que le profil léger n'est pas explicite.
    LEAVER_PROFILE: str = Field(default="full", pattern="^(light|full)$")
    LEAVER_RETENTION_DAYS: int = Field(default=30)

    # Reconciliation planifiee (REC-04) : systemes compares chaque nuit, source directe
    RECONCILIATION_SCHEDULE_ENABLED: bool = Field(default=False)
    RECONCILIATION_SCHEDULE_HOUR: int = Field(default=2)
    RECONCILIATION_SYSTEMS: str = Field(default="ldap,odoo")
    # Surveillance de nuit (IA niveau 2)
    MONITORING_SCHEDULE_ENABLED: bool = Field(default=True)
    MONITORING_SCHEDULE_HOUR: int = Field(default=4)
    MONITORING_DORMANT_DAYS: int = Field(default=90)
    MONITORING_AUDIT_WINDOW_HOURS: int = Field(default=24)
    MONITORING_FAILED_LOGINS: int = Field(default=5)
    MONITORING_BULK_ACTIONS: int = Field(default=20)
    MONITORING_MAX_FINDINGS_FOR_LLM: int = Field(default=40)
    # Enquetes et copilote (IA niveau 3) : bornes de la boucle d'agent (SIA-05)
    AGENT_MAX_STEPS: int = Field(default=6)
    AGENT_MAX_SECONDS: int = Field(default=150)
    AGENT_MAX_SECONDS_LOCAL: int = Field(default=240)  # modele local : chaque etape est plus lente

    # Logging
    LOG_LEVEL: str = Field(default="INFO")

    class Config:
        env_file = ".env"
        case_sensitive = True
        # Le .env de la racine sert aussi a Docker Compose (mots de passe des cibles) : variables en plus ignorees
        extra = "ignore"


settings = Settings()

_PLACEHOLDER_SECRETS = {"", "changeme", "change-me", "secret", "jwt-secret-change-in-production",
                        "jwt-secret-key-change-in-production"}
MIN_SECRET_LENGTH = 32


def validate_secrets(cfg: "Settings" = None) -> None:
    """Refuse de demarrer avec un secret JWT absent, trop court ou laisse a sa valeur d'exemple."""
    cfg = cfg or settings
    key = cfg.JWT_SECRET_KEY or ""
    if key.lower() in _PLACEHOLDER_SECRETS or len(key) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            "JWT_SECRET_KEY absent ou trop faible (32 caracteres minimum). "
            "Genere-le avec : python3 -c 'import secrets; print(secrets.token_urlsafe(48))'"
        )
