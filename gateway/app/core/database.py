"""
Configuration de la base de donnees PostgreSQL (asyncpg).

Cree le moteur SQLAlchemy async et la factory de sessions.
La fonction get_session() est utilisee comme dependance FastAPI
pour injecter une session dans chaque endpoint.
"""
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
import structlog

from app.core.config import settings

logger = structlog.get_logger()

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    future=True
)

async_session = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


async def init_db():
    """Verifie que la base repond.

    Le schema est gere uniquement par Alembic (`alembic upgrade head`, lance au
    demarrage du conteneur) : plus de create_all ici, pour garder une seule
    source d'autorite sur le schema.
    """
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    logger.info("Database reachable")


async def get_session() -> AsyncSession:
    """Get database session."""
    async with async_session() as session:
        yield session
