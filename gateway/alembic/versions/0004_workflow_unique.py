"""Workflow unique : un seul circuit d'approbation, dans la console, sans email.

- workflows (jetons d'approbation par email) et approval_levels (doublon des
  niveaux) sont retires.
- workflow_configs : une configuration par type de demande (joiner, mover,
  leaver, access), niveaux en JSONB.
- workflow_instances : rattachee a l'operation, copie figee des niveaux,
  demandeur et identifiant de requete.
- approval_decisions : une decision par niveau, liee au compte authentifie.
- provisioning_operations : type de demande et resultat d'execution.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

DEFAULT_CONFIGS = [
    ("joiner", "Arrivee", "Arrivee d'un employe (CU1)", [
        {"level": 1, "role": "manager", "name": "Manager", "timeout_hours": 48},
        {"level": 2, "role": "hr", "name": "Responsable RH", "timeout_hours": 48},
    ]),
    ("mover", "Mutation", "Changement de poste (CU2)", [
        {"level": 1, "role": "manager", "name": "Manager", "timeout_hours": 48},
        {"level": 2, "role": "hr", "name": "Responsable RH", "timeout_hours": 48},
    ]),
    ("leaver", "Depart", "Depart d'un employe (CU3)", [
        {"level": 1, "role": "hr", "name": "Responsable RH", "timeout_hours": 24},
    ]),
    ("access", "Demande d'acces", "Droit supplementaire ponctuel (CU4)", [
        {"level": 1, "role": "manager", "name": "Manager", "timeout_hours": 48},
    ]),
]


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflows")
    op.execute("DROP TABLE IF EXISTS approval_levels")

    # Configurations : une par type de demande
    op.execute("DELETE FROM workflow_configs")
    op.execute("ALTER TABLE workflow_configs ADD COLUMN request_type VARCHAR(20)")
    op.execute("ALTER TABLE workflow_configs ADD CONSTRAINT uq_workflow_configs_request_type UNIQUE (request_type)")
    op.execute(
        "ALTER TABLE workflow_configs ADD CONSTRAINT ck_workflow_configs_levels "
        "CHECK (jsonb_typeof(approval_levels) = 'array' AND jsonb_array_length(approval_levels) BETWEEN 1 AND 5)"
    )
    insert = sa.text(
        "INSERT INTO workflow_configs (name, description, trigger_type, request_type, approval_levels, created_by) "
        "VALUES (:name, :description, 'request', :request_type, CAST(:levels AS jsonb), 'migration')"
    )
    for request_type, name, description, levels in DEFAULT_CONFIGS:
        op.get_bind().execute(insert, {
            "name": name, "description": description, "request_type": request_type, "levels": json.dumps(levels),
        })

    # Operations : type de demande, demandeur, resultat
    op.execute("ALTER TABLE provisioning_operations ADD COLUMN request_type VARCHAR(20)")
    op.execute("ALTER TABLE provisioning_operations ADD COLUMN execution_result JSONB")
    op.execute("CREATE INDEX idx_operations_request_type ON provisioning_operations(request_type)")
    op.execute("CREATE INDEX idx_operations_requested_by ON provisioning_operations(requested_by)")

    # Instances
    op.execute("DELETE FROM approval_decisions")
    op.execute("DELETE FROM workflow_instances")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN request_type VARCHAR(20) NOT NULL")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN requested_by VARCHAR(100) NOT NULL")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN request_id VARCHAR(64)")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN levels JSONB NOT NULL")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN total_levels INTEGER NOT NULL")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    op.execute("ALTER TABLE workflow_instances ADD COLUMN closed_by VARCHAR(100)")
    op.execute("ALTER TABLE workflow_instances ALTER COLUMN operation_id SET NOT NULL")
    op.execute(
        "ALTER TABLE workflow_instances ADD CONSTRAINT fk_workflow_instances_operation "
        "FOREIGN KEY (operation_id) REFERENCES provisioning_operations(id)"
    )
    op.execute(
        "ALTER TABLE workflow_instances ADD CONSTRAINT fk_workflow_instances_config "
        "FOREIGN KEY (workflow_config_id) REFERENCES workflow_configs(id)"
    )
    op.execute(
        "ALTER TABLE workflow_instances ADD CONSTRAINT ck_workflow_instances_status "
        "CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'expired'))"
    )
    op.execute("CREATE UNIQUE INDEX uq_workflow_instances_operation ON workflow_instances(operation_id)")
    op.execute("CREATE INDEX idx_workflow_instances_status_level ON workflow_instances(status, current_level)")

    # Decisions : une par niveau, par un compte authentifie
    op.execute("ALTER TABLE approval_decisions ALTER COLUMN workflow_instance_id SET NOT NULL")
    op.execute("ALTER TABLE approval_decisions ADD COLUMN approver_roles JSONB NOT NULL DEFAULT '[]'::jsonb")
    op.execute(
        "ALTER TABLE approval_decisions ADD CONSTRAINT fk_approval_decisions_instance "
        "FOREIGN KEY (workflow_instance_id) REFERENCES workflow_instances(id) ON DELETE CASCADE"
    )
    op.execute(
        "ALTER TABLE approval_decisions ADD CONSTRAINT ck_approval_decisions_decision "
        "CHECK (decision IN ('approved', 'rejected'))"
    )
    op.execute("CREATE UNIQUE INDEX uq_approval_decisions_level ON approval_decisions(workflow_instance_id, level)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_approval_decisions_level")
    op.execute("ALTER TABLE approval_decisions DROP CONSTRAINT IF EXISTS ck_approval_decisions_decision")
    op.execute("ALTER TABLE approval_decisions DROP CONSTRAINT IF EXISTS fk_approval_decisions_instance")
    op.execute("ALTER TABLE approval_decisions DROP COLUMN IF EXISTS approver_roles")
    op.execute("ALTER TABLE approval_decisions ALTER COLUMN workflow_instance_id DROP NOT NULL")

    op.execute("DROP INDEX IF EXISTS idx_workflow_instances_status_level")
    op.execute("DROP INDEX IF EXISTS uq_workflow_instances_operation")
    for constraint in ("ck_workflow_instances_status", "fk_workflow_instances_config", "fk_workflow_instances_operation"):
        op.execute(f"ALTER TABLE workflow_instances DROP CONSTRAINT IF EXISTS {constraint}")
    op.execute("ALTER TABLE workflow_instances ALTER COLUMN operation_id DROP NOT NULL")
    for column in ("closed_by", "updated_at", "total_levels", "levels", "request_id", "requested_by", "request_type"):
        op.execute(f"ALTER TABLE workflow_instances DROP COLUMN IF EXISTS {column}")

    op.execute("DROP INDEX IF EXISTS idx_operations_requested_by")
    op.execute("DROP INDEX IF EXISTS idx_operations_request_type")
    op.execute("ALTER TABLE provisioning_operations DROP COLUMN IF EXISTS execution_result")
    op.execute("ALTER TABLE provisioning_operations DROP COLUMN IF EXISTS request_type")

    op.execute("DELETE FROM workflow_configs WHERE created_by = 'migration'")
    op.execute("ALTER TABLE workflow_configs DROP CONSTRAINT IF EXISTS ck_workflow_configs_levels")
    op.execute("ALTER TABLE workflow_configs DROP CONSTRAINT IF EXISTS uq_workflow_configs_request_type")
    op.execute("ALTER TABLE workflow_configs DROP COLUMN IF EXISTS request_type")

    op.execute("""
CREATE TABLE approval_levels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_config_id UUID,
    level INTEGER NOT NULL,
    approver_type VARCHAR(50),
    approver_role VARCHAR(100),
    timeout_hours INTEGER DEFAULT 48,
    auto_approve_on_timeout BOOLEAN DEFAULT false
)
""")
    op.execute("""
CREATE TABLE workflows (
    id VARCHAR(100) PRIMARY KEY,
    workflow_id VARCHAR(255),
    operation_id VARCHAR(255),
    status VARCHAR(50) NOT NULL DEFAULT 'pending',
    current_level INTEGER DEFAULT 1,
    total_levels INTEGER DEFAULT 1,
    user_name VARCHAR(255),
    operation_name VARCHAR(255),
    pending_approvers TEXT,
    context JSONB DEFAULT '{}',
    approve_token VARCHAR(255),
    reject_token VARCHAR(255),
    email_sent BOOLEAN DEFAULT false,
    decided_at TIMESTAMP WITH TIME ZONE,
    decided_by VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE
)
""")
    op.execute("CREATE INDEX IF NOT EXISTS idx_workflows_status ON workflows(status)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_workflows_created ON workflows(created_at)")
