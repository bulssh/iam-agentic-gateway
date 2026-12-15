"""Authentification et autorisation de la gateway (AUT-01, AUT-02, AUT-03).

- Mots de passe haches avec bcrypt.
- JWT signe (HS256), duree courte (15 min par defaut), avec un identifiant
  unique (jti) pour la revocation.
- Chaque requete relit le compte en base : un compte desactive, un role retire
  ou une session revoquee prennent effet immediatement.
- Les routes exigent une permission de la matrice RBAC (app.core.rbac).
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

import bcrypt
import jwt
import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.rbac import Permission, has_permission, permissions_for

logger = structlog.get_logger()

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/admin/token")

_CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Identifiants invalides ou session expiree",
    headers={"WWW-Authenticate": "Bearer"},
)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def get_password_hash(password: str) -> str:
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("Le mot de passe dépasse 72 octets UTF-8")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


MIN_PASSWORD_LENGTH = 12


def password_policy_error(password: str) -> Optional[str]:
    """Politique minimale : 12 caracteres, au moins une lettre et un chiffre."""
    if len(password.encode("utf-8")) > 72:
        return "Le mot de passe dépasse 72 octets UTF-8"
    if (
        len(password) < MIN_PASSWORD_LENGTH
        or not any(c.isalpha() for c in password)
        or not any(c.isdigit() for c in password)
    ):
        return f"Mot de passe trop faible : {MIN_PASSWORD_LENGTH} caracteres minimum, avec lettres et chiffres"
    return None


def check_password_policy(password: str) -> None:
    error = password_policy_error(password)
    if error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES))
    # iat en secondes fractionnaires : permet de comparer finement a tokens_valid_after.
    payload = {**data, "iat": now.timestamp(), "exp": expire, "jti": str(uuid.uuid4())}
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
    except jwt.PyJWTError as e:
        logger.info("Jeton refuse", reason=type(e).__name__)
        raise _CREDENTIALS_ERROR


async def is_token_revoked(session: AsyncSession, jti: str) -> bool:
    result = await session.execute(text("SELECT 1 FROM revoked_tokens WHERE jti = :jti"), {"jti": jti})
    return result.first() is not None


async def revoke_token(session: AsyncSession, jti: str, username: str, expires_at: datetime) -> None:
    await session.execute(
        text("""
            INSERT INTO revoked_tokens (jti, username, expires_at)
            VALUES (:jti, :username, :expires_at)
            ON CONFLICT (jti) DO NOTHING
        """),
        {"jti": jti, "username": username, "expires_at": expires_at},
    )
    # Menage : un jeton expire n'a plus besoin d'etre liste.
    await session.execute(text("DELETE FROM revoked_tokens WHERE expires_at < now()"))
    await session.commit()


async def _load_principal(token: str, session: AsyncSession) -> dict:
    payload = decode_token(token)
    if await is_token_revoked(session, payload["jti"]):
        raise _CREDENTIALS_ERROR

    row = (await session.execute(
        text("""
            SELECT username, roles, is_active, must_change_password, tokens_valid_after
            FROM gateway_users WHERE username = :username
        """),
        {"username": payload["sub"]},
    )).first()
    if row is None or not row.is_active:
        raise _CREDENTIALS_ERROR
    if row.tokens_valid_after and float(payload.get("iat", 0)) < row.tokens_valid_after.timestamp():
        raise _CREDENTIALS_ERROR

    roles = list(row.roles or [])
    return {
        "username": row.username,
        "roles": roles,
        "permissions": sorted(p.value for p in permissions_for(roles)),
        "must_change_password": bool(row.must_change_password),
        "jti": payload["jti"],
        "exp": datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
    }


async def get_current_user_allow_password_change(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Utilisateur courant, meme s'il doit encore changer son mot de passe initial."""
    return await _load_principal(token, session)


async def get_current_user(
    principal: dict = Depends(get_current_user_allow_password_change),
) -> dict:
    """Utilisateur courant ; bloque tant que le mot de passe initial n'a pas ete change."""
    if principal["must_change_password"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="password_change_required")
    return principal


def require_permission(*permissions: Permission):
    """Dependance FastAPI : exige toutes les permissions indiquees."""
    async def checker(current_user: dict = Depends(get_current_user)) -> dict:
        missing = [p for p in permissions if not has_permission(current_user["roles"], p)]
        if missing:
            logger.info("Acces refuse", username=current_user["username"], missing=[p.value for p in missing])
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission insuffisante")
        return current_user
    return checker
