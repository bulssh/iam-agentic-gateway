"""Comptes de la console (table gateway_users).

Seule source des comptes qui peuvent se connecter a la gateway. Les roles
autorises sont ceux de la matrice RBAC (app.core.rbac).
"""
import json
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Role
from app.core.security import get_password_hash

logger = structlog.get_logger()

_USER_COLUMNS = """
    id, username, email, full_name, role, roles, is_active,
    must_change_password, created_at, last_login, locked_until
"""


def _primary_role(roles: List[str]) -> str:
    """Role affiche : le plus privilegie, dans l'ordre de la matrice."""
    for role in Role:
        if role.value in roles:
            return role.value
    return Role.AUDITOR.value


def _row_to_dict(row) -> Dict[str, Any]:
    return {
        "id": str(row.id),
        "username": row.username,
        "email": row.email,
        "full_name": row.full_name,
        "role": row.role,
        "roles": list(row.roles or []),
        "is_active": row.is_active,
        "must_change_password": row.must_change_password,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "last_login": row.last_login.isoformat() if row.last_login else None,
        "locked_until": row.locked_until.isoformat() if row.locked_until else None,
    }


class UserService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_all_users(self) -> List[Dict[str, Any]]:
        result = await self.session.execute(text(f"SELECT {_USER_COLUMNS} FROM gateway_users ORDER BY username"))
        return [_row_to_dict(r) for r in result]

    async def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        row = (await self.session.execute(
            text(f"SELECT {_USER_COLUMNS} FROM gateway_users WHERE username = :username"),
            {"username": username},
        )).first()
        return _row_to_dict(row) if row else None

    async def get_users_by_role(self, role: str) -> List[Dict[str, Any]]:
        result = await self.session.execute(
            text(f"""
                SELECT {_USER_COLUMNS} FROM gateway_users
                WHERE is_active AND roles @> CAST(:roles AS jsonb)
                ORDER BY username
            """),
            {"roles": json.dumps([role])},
        )
        return [_row_to_dict(r) for r in result]

    async def get_emails_by_role(self, role: str) -> List[str]:
        # Encore utilise par l'ancien workflow (remplace a l'etape « workflow unique »).
        return [u["email"] for u in await self.get_users_by_role(role) if u.get("email")]

    async def count_active_admins(self, excluding: Optional[str] = None) -> int:
        result = await self.session.execute(
            text("""
                SELECT count(*) FROM gateway_users
                WHERE is_active AND roles @> '["admin"]'::jsonb
                  AND (CAST(:excluding AS varchar) IS NULL OR username <> :excluding)
            """),
            {"excluding": excluding},
        )
        return int(result.scalar_one())

    async def create_user(
        self,
        username: str,
        email: str,
        password: str,
        roles: List[str],
        full_name: Optional[str] = None,
        must_change_password: bool = True,
    ) -> Dict[str, Any]:
        row = (await self.session.execute(
            text(f"""
                INSERT INTO gateway_users
                    (username, email, password_hash, full_name, role, roles, must_change_password)
                VALUES
                    (:username, :email, :password_hash, :full_name, :role, CAST(:roles AS jsonb), :must_change)
                RETURNING {_USER_COLUMNS}
            """),
            {
                "username": username,
                "email": email,
                "password_hash": get_password_hash(password),
                "full_name": full_name or username,
                "role": _primary_role(roles),
                "roles": json.dumps(sorted(set(roles))),
                "must_change": must_change_password,
            },
        )).first()
        await self.session.commit()
        return _row_to_dict(row)

    async def update_user(
        self,
        username: str,
        *,
        roles: Optional[List[str]] = None,
        is_active: Optional[bool] = None,
        email: Optional[str] = None,
        full_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        sets, params = [], {"username": username}
        if roles is not None:
            sets += ["roles = CAST(:roles AS jsonb)", "role = :role"]
            params.update(roles=json.dumps(sorted(set(roles))), role=_primary_role(roles))
        if is_active is not None:
            sets.append("is_active = :is_active")
            params["is_active"] = is_active
        if email is not None:
            sets.append("email = :email")
            params["email"] = email
        if full_name is not None:
            sets.append("full_name = :full_name")
            params["full_name"] = full_name
        if not sets:
            return await self.get_user_by_username(username)
        row = (await self.session.execute(
            text(f"UPDATE gateway_users SET {', '.join(sets)} WHERE username = :username RETURNING {_USER_COLUMNS}"),
            params,
        )).first()
        await self.session.commit()
        return _row_to_dict(row) if row else None

    async def set_password(self, username: str, password: str, must_change: bool) -> bool:
        result = await self.session.execute(
            text("""
                UPDATE gateway_users
                SET password_hash = :hash, must_change_password = :must_change,
                    password_changed_at = now(), tokens_valid_after = now(),
                    failed_login_count = 0, locked_until = NULL
                WHERE username = :username
                RETURNING id
            """),
            {"hash": get_password_hash(password), "must_change": must_change, "username": username},
        )
        await self.session.commit()
        return result.first() is not None

    async def revoke_all_sessions(self, username: str) -> bool:
        result = await self.session.execute(
            text("UPDATE gateway_users SET tokens_valid_after = now() WHERE username = :username RETURNING id"),
            {"username": username},
        )
        await self.session.commit()
        return result.first() is not None
