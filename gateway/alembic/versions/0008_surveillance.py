"""IA niveau 2 : surveillance de nuit et rapport priorise (CU6, IA-04, IA-05, IA-10).

- agent_runs (kind = 'monitoring') porte chaque passage de surveillance : resume,
  compteurs, mode degrade, modele utilise.
- findings recoit ce qu'il faut pour suivre un constat d'une nuit a l'autre :
  empreinte stable, derniere detection, priorite, explication, action proposee,
  demande ouverte par un humain a partir de la proposition.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

COLUMNS = [
    "ADD COLUMN run_id UUID REFERENCES agent_runs(id) ON DELETE SET NULL",
    "ADD COLUMN fingerprint VARCHAR(200)",
    "ADD COLUMN last_seen_at TIMESTAMP WITH TIME ZONE DEFAULT now()",
    "ADD COLUMN rule_priority SMALLINT NOT NULL DEFAULT 0",
    "ADD COLUMN priority SMALLINT NOT NULL DEFAULT 0",
    "ADD COLUMN explanation TEXT",
    "ADD COLUMN proposed_action JSONB",
    "ADD COLUMN operation_id UUID REFERENCES provisioning_operations(id) ON DELETE SET NULL",
    "ADD COLUMN decided_by VARCHAR(100)",
    "ADD COLUMN comment TEXT",
]


def upgrade() -> None:
    for column in COLUMNS:
        op.execute(f"ALTER TABLE findings {column}")
    op.execute("ALTER TABLE findings ADD CONSTRAINT findings_status_check CHECK (status IN "
               "('open', 'dismissed', 'action_opened', 'resolved'))")
    op.execute("ALTER TABLE findings ADD CONSTRAINT findings_severity_check CHECK (severity IN "
               "('low', 'medium', 'high', 'critical'))")
    op.execute("CREATE INDEX idx_findings_priority ON findings(status, priority DESC)")
    op.execute("CREATE INDEX idx_findings_fingerprint ON findings(fingerprint)")
    op.execute("CREATE INDEX idx_agent_runs_kind ON agent_runs(kind, started_at DESC)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_agent_runs_kind")
    op.execute("DROP INDEX IF EXISTS idx_findings_fingerprint")
    op.execute("DROP INDEX IF EXISTS idx_findings_priority")
    op.execute("ALTER TABLE findings DROP CONSTRAINT IF EXISTS findings_severity_check")
    op.execute("ALTER TABLE findings DROP CONSTRAINT IF EXISTS findings_status_check")
    for column in reversed(COLUMNS):
        name = column.split()[2]
        op.execute(f"ALTER TABLE findings DROP COLUMN IF EXISTS {name}")
