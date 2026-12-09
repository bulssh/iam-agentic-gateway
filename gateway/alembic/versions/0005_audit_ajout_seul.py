"""Audit en ajout seul, chaine d'empreintes (SEC-08, NF-08, NF-10).

- audit_logs : numero d'ordre, empreinte de l'entree precedente et de
  l'entree courante (SHA-256) ; toute modification se voit a la verification.
- Triggers : UPDATE, DELETE et TRUNCATE refuses sur audit_logs.
- actor_type limite a human, ai-agent, system.
- system_states : auteur de la derniere modification.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE audit_logs ADD COLUMN seq BIGSERIAL")
    op.execute("ALTER TABLE audit_logs ADD COLUMN prev_hash CHAR(64)")
    op.execute("ALTER TABLE audit_logs ADD COLUMN entry_hash CHAR(64)")
    op.execute("CREATE UNIQUE INDEX uq_audit_logs_seq ON audit_logs(seq)")
    op.execute("CREATE INDEX idx_audit_actor ON audit_logs(actor)")
    op.execute("UPDATE audit_logs SET actor_type = 'system' WHERE actor_type NOT IN ('human', 'ai-agent', 'system')")
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_actor_type "
        "CHECK (actor_type IN ('human', 'ai-agent', 'system'))"
    )
    op.execute("""
CREATE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs est en ajout seul : % interdit', TG_OP;
END;
$$ LANGUAGE plpgsql
""")
    op.execute("""
CREATE TRIGGER trg_audit_logs_no_update_delete
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()
""")
    op.execute("""
CREATE TRIGGER trg_audit_logs_no_truncate
BEFORE TRUNCATE ON audit_logs
FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only()
""")
    op.execute("ALTER TABLE system_states ADD COLUMN updated_by VARCHAR(100)")


def downgrade() -> None:
    op.execute("ALTER TABLE system_states DROP COLUMN IF EXISTS updated_by")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update_delete ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_actor_type")
    op.execute("DROP INDEX IF EXISTS idx_audit_actor")
    op.execute("DROP INDEX IF EXISTS uq_audit_logs_seq")
    for column in ("entry_hash", "prev_hash", "seq"):
        op.execute(f"ALTER TABLE audit_logs DROP COLUMN IF EXISTS {column}")
