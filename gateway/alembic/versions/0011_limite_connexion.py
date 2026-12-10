"""Fenêtres de débit persistantes pour la connexion à la console.

Revision ID: 0011
Revises: 0010
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE login_rate_limits (
            client_key varchar(64) PRIMARY KEY,
            attempts integer NOT NULL CHECK (attempts > 0),
            expires_at timestamptz NOT NULL
        )
    """)
    op.create_index("ix_login_rate_limits_expires_at", "login_rate_limits", ["expires_at"])


def downgrade() -> None:
    op.drop_table("login_rate_limits")
