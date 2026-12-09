"""Authentification : comptes de la console, revocation des sessions.

- gateway_users : changement de mot de passe force, verrouillage apres echecs,
  colonne `role` historique alignee sur la matrice RBAC.
- revoked_tokens : jetons revoques (deconnexion, revocation par un admin).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE gateway_users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE gateway_users ADD COLUMN failed_login_count INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE gateway_users ADD COLUMN locked_until TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE gateway_users ADD COLUMN password_changed_at TIMESTAMP WITH TIME ZONE")
    # Tout jeton emis avant cette date est refuse (reinitialisation, « deconnecter partout »).
    op.execute("ALTER TABLE gateway_users ADD COLUMN tokens_valid_after TIMESTAMP WITH TIME ZONE")
    # Les roles font foi dans `roles` (JSONB). `role` garde le role principal pour l'affichage.
    op.execute("ALTER TABLE gateway_users ALTER COLUMN role SET DEFAULT 'auditor'")
    op.execute("UPDATE gateway_users SET roles = jsonb_build_array(role) WHERE roles IS NULL OR roles = '[]'::jsonb")
    op.execute("ALTER TABLE gateway_users ALTER COLUMN roles SET NOT NULL")
    op.execute(
        "ALTER TABLE gateway_users ADD CONSTRAINT ck_gateway_users_roles_array "
        "CHECK (jsonb_typeof(roles) = 'array')"
    )
    op.execute("""
CREATE TABLE revoked_tokens (
    jti VARCHAR(64) PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL
)
""")
    op.execute("CREATE INDEX idx_revoked_tokens_expires ON revoked_tokens(expires_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS revoked_tokens")
    op.execute("ALTER TABLE gateway_users DROP CONSTRAINT IF EXISTS ck_gateway_users_roles_array")
    op.execute("ALTER TABLE gateway_users ALTER COLUMN roles DROP NOT NULL")
    op.execute("ALTER TABLE gateway_users ALTER COLUMN role SET DEFAULT 'viewer'")
    for column in ("tokens_valid_after", "password_changed_at", "locked_until", "failed_login_count", "must_change_password"):
        op.execute(f"ALTER TABLE gateway_users DROP COLUMN IF EXISTS {column}")
