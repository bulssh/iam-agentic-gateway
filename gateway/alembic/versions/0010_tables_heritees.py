"""Suppression des tables heritees du projet de base, jamais utilisees.

- rollback_actions : le rollback (PRV-05) defait les etapes a partir d'un journal tenu
  pendant l'execution ; le resultat est garde dans provisioning_operations.
- target_account_states : l'etat des comptes reels vient des connecteurs (reconciliation).
- vector_log_entries : l'index vectoriel est dans Qdrant, reconstructible depuis audit_logs.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_vector_audit")
    for table in ("rollback_actions", "target_account_states", "vector_log_entries"):
        op.execute(f"DROP TABLE IF EXISTS {table}")


def downgrade() -> None:
    # Memes definitions que 0001 (tables vides)
    op.execute("""
CREATE TABLE IF NOT EXISTS rollback_actions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id UUID,
    target_system VARCHAR(100),
    action_type VARCHAR(50),
    previous_state JSONB,
    new_state JSONB,
    status VARCHAR(50) DEFAULT 'pending',
    executed_at TIMESTAMP WITH TIME ZONE,
    error_message TEXT
)""")
    op.execute("""
CREATE TABLE IF NOT EXISTS target_account_states (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id UUID,
    target_system VARCHAR(100),
    account_id VARCHAR(255),
    status VARCHAR(50),
    attributes JSONB,
    error_message TEXT,
    provisioned_at TIMESTAMP WITH TIME ZONE
)""")
    op.execute("""
CREATE TABLE IF NOT EXISTS vector_log_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    audit_log_id UUID,
    qdrant_point_id VARCHAR(255),
    embedding_text TEXT,
    indexed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)""")
    op.execute("CREATE INDEX IF NOT EXISTS idx_vector_audit ON vector_log_entries(audit_log_id)")
