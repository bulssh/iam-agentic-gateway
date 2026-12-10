"""Connexion a la console et creation du premier administrateur."""
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rbac import NON_INTERACTIVE_ROLES, Role, parse_roles
from app.core.security import get_password_hash, verify_password

logger = structlog.get_logger()

# Hash factice : la verification prend le meme temps qu'un compte existe ou non.
_DUMMY_HASH = get_password_hash(secrets.token_urlsafe(16))


class LoginError(Exception):
    """Echec de connexion. Le message reste generique pour ne rien reveler."""


async def authenticate(session: AsyncSession, username: str, password: str) -> dict:
    # Sérialise le compteur d’échecs avec les connexions concurrentes au même compte.
    row = (await session.execute(
        text("""
            SELECT username, password_hash, roles, is_active, must_change_password,
                   failed_login_count, locked_until
            FROM gateway_users WHERE username = :username
            FOR UPDATE
        """),
        {"username": username},
    )).first()

    now = datetime.now(timezone.utc)
    if row is None:
        verify_password(password, _DUMMY_HASH)
        raise LoginError()

    if row.locked_until and row.locked_until > now:
        logger.warning("Connexion refusee : compte verrouille", username=username)
        raise LoginError()

    if not verify_password(password, row.password_hash):
        failures = (row.failed_login_count or 0) + 1
        locked_until = None
        if failures >= settings.LOGIN_MAX_FAILURES:
            locked_until = now + timedelta(minutes=settings.LOGIN_LOCK_MINUTES)
            failures = 0
            logger.warning("Compte verrouille apres echecs repetes", username=username)
        await session.execute(
            text("UPDATE gateway_users SET failed_login_count = :f, locked_until = :l WHERE username = :u"),
            {"f": failures, "l": locked_until, "u": username},
        )
        await session.commit()
        raise LoginError()

    roles = parse_roles(row.roles)
    if not row.is_active or not roles or roles & NON_INTERACTIVE_ROLES:
        raise LoginError()

    await session.execute(
        text("""
            UPDATE gateway_users
            SET failed_login_count = 0, locked_until = NULL, last_login = now()
            WHERE username = :u
        """),
        {"u": username},
    )
    await session.commit()
    return {
        "username": row.username,
        "roles": sorted(r.value for r in roles),
        "must_change_password": bool(row.must_change_password),
    }


async def ensure_bootstrap_admin(session: AsyncSession) -> Optional[str]:
    """Cree le premier administrateur si aucun admin actif n'existe.

    Renvoie le nom du compte cree, ou None si rien n'a ete fait. Sans
    BOOTSTRAP_ADMIN_PASSWORD, un mot de passe aleatoire est genere et ecrit
    une seule fois dans les logs ; il doit etre change a la premiere connexion.
    """
    existing = (await session.execute(
        text("""SELECT 1 FROM gateway_users WHERE is_active AND roles @> '["admin"]'::jsonb LIMIT 1""")
    )).first()
    if existing:
        return None

    username = settings.BOOTSTRAP_ADMIN_USERNAME
    password = settings.BOOTSTRAP_ADMIN_PASSWORD or secrets.token_urlsafe(18)
    await session.execute(
        text("""
            INSERT INTO gateway_users
                (username, email, password_hash, full_name, role, roles, must_change_password, is_active)
            VALUES (:u, :e, :h, 'Administrateur', 'admin', CAST(:roles AS jsonb), true, true)
            ON CONFLICT (username) DO UPDATE
                SET password_hash = EXCLUDED.password_hash, roles = EXCLUDED.roles, role = 'admin',
                    is_active = true, must_change_password = true,
                    failed_login_count = 0, locked_until = NULL
        """),
        {
            "u": username,
            "e": settings.BOOTSTRAP_ADMIN_EMAIL,
            "h": get_password_hash(password),
            "roles": json.dumps([Role.ADMIN.value]),
        },
    )
    await session.commit()
    if settings.BOOTSTRAP_ADMIN_PASSWORD:
        logger.warning("Premier administrateur cree avec BOOTSTRAP_ADMIN_PASSWORD", username=username)
    else:
        # Volontairement affiche une seule fois : c'est le seul moyen d'entrer dans une console neuve.
        logger.warning(
            "Premier administrateur cree : mot de passe initial a changer a la premiere connexion",
            username=username,
            initial_password=password,
        )
    return username
