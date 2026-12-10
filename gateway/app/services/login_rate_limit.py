"""Fenêtre de débit par adresse cliente, partagée entre les processus de l'API."""
import hmac

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session


async def consume_login_attempt(session: AsyncSession, client_host: str) -> int | None:
    """Réserve un essai et renvoie le délai d'attente si la fenêtre est saturée."""
    client = hmac.digest(settings.JWT_SECRET_KEY.encode(), client_host.encode(), "sha256").hex()
    limit = settings.LOGIN_RATE_LIMIT
    result = await session.execute(text("""
        INSERT INTO login_rate_limits (client_key, attempts, expires_at)
        VALUES (:client, 1, now() + CAST(:window AS integer) * interval '1 second')
        ON CONFLICT (client_key) DO UPDATE SET
            attempts = CASE WHEN login_rate_limits.expires_at <= now() THEN 1
                            ELSE LEAST(login_rate_limits.attempts + 1, :max_attempts) END,
            expires_at = CASE WHEN login_rate_limits.expires_at <= now() THEN EXCLUDED.expires_at
                              ELSE login_rate_limits.expires_at END
        RETURNING attempts, LEAST(CAST(:window AS integer),
            GREATEST(1, ceil(EXTRACT(EPOCH FROM (expires_at - now())))::integer)) AS retry_after
    """), {"client": client, "window": settings.LOGIN_RATE_WINDOW_SECONDS, "max_attempts": limit + 1})
    # LEAST : deux transactions concurrentes n'ont pas le même now(), le délai resterait sinon au-delà de la fenêtre.
    row = result.one()
    # La tentative compte même si l'authentification échoue ou si la requête est interrompue.
    await session.commit()
    return row.retry_after if row.attempts > limit else None


async def prune_login_rate_limits() -> None:
    async with async_session() as session:
        await session.execute(text("DELETE FROM login_rate_limits WHERE expires_at <= now()"))
        await session.commit()
