"""Schéma initial : reprise des tables utiles d'IAM-Gateway.

Reprend à l'identique le DDL de l'ancien app/db/migrations.py pour les 18 tables
encore utilisées par le code, sans les 6 tables mortes (account_state_cache,
approval_roles, ai_configuration, app_users, app_profiles, app_user_permissions)
et sans aucun compte par défaut (exigence SEC-01).

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

ENUMS = {
    "operationtype": ["CREATE", "UPDATE", "DELETE", "DISABLE", "ENABLE", "ASSIGN_ROLE", "REVOKE_ROLE", "SYNC"],
    "operationstatus": ["PENDING", "IN_PROGRESS", "SUCCESS", "FAILED", "AWAITING_APPROVAL", "APPROVED", "REJECTED", "ROLLED_BACK"],
    "auditeventtype": ["PROVISION", "RECONCILIATION", "WORKFLOW", "AUTH", "SYSTEM", "ERROR"],
    "auditseverity": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
}

TABLES = [
    """
CREATE TABLE IF NOT EXISTS provisioning_operations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    correlation_id VARCHAR(100),
    operation_type operationtype NOT NULL DEFAULT 'CREATE',
    status operationstatus NOT NULL DEFAULT 'PENDING',
    source_system VARCHAR(100),
    target_systems VARCHAR(500),
    account_id VARCHAR(255),
    identity_type VARCHAR(50),
    input_attributes JSONB,
    calculated_attributes JSONB,
    error_message TEXT,
    rollback_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    event_type auditeventtype NOT NULL DEFAULT 'SYSTEM',
    source_system VARCHAR(100),
    target_system VARCHAR(100),
    account_id VARCHAR(255),
    operation_id UUID,
    action VARCHAR(100) NOT NULL DEFAULT '-',
    severity auditseverity DEFAULT 'INFO',
    status VARCHAR(50),
    actor VARCHAR(255),
    actor_ip VARCHAR(50),
    details JSONB,
    changes JSONB,
    error_details JSONB
)
    """,
    """
CREATE TABLE IF NOT EXISTS reconciliation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    target_system VARCHAR(100),
    targets JSONB DEFAULT '[]',
    status VARCHAR(50) NOT NULL DEFAULT 'pending',
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    total_users INTEGER DEFAULT 0,
    processed_users INTEGER DEFAULT 0,
    discrepancies_found INTEGER DEFAULT 0,
    total_accounts INTEGER DEFAULT 0,
    matched_accounts INTEGER DEFAULT 0,
    unmatched_gateway INTEGER DEFAULT 0,
    unmatched_target INTEGER DEFAULT 0,
    discrepancy_details JSONB,
    error_message TEXT,
    triggered_by VARCHAR(100)
)
    """,
    """
CREATE TABLE IF NOT EXISTS workflows (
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
    """,
    """
CREATE TABLE IF NOT EXISTS rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL UNIQUE,
    description TEXT,
    target_system VARCHAR(100) NOT NULL,
    rule_type VARCHAR(50) DEFAULT 'attribute_mapping',
    identity_type VARCHAR(50) NOT NULL DEFAULT 'employee',
    priority INTEGER DEFAULT 100,
    is_active BOOLEAN DEFAULT true,
    conditions JSONB,
    attribute_mappings JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100),
    version INTEGER DEFAULT 1
)
    """,
    """
CREATE TABLE IF NOT EXISTS rule_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id UUID,
    version INTEGER NOT NULL,
    name VARCHAR(255),
    attribute_mappings JSONB,
    conditions JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100),
    change_description TEXT
)
    """,
    """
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
)
    """,
    """
CREATE TABLE IF NOT EXISTS target_account_states (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id UUID,
    target_system VARCHAR(100),
    account_id VARCHAR(255),
    status VARCHAR(50),
    attributes JSONB,
    error_message TEXT,
    provisioned_at TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE IF NOT EXISTS discrepancies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID,
    identity_id VARCHAR(255),
    target_system VARCHAR(100),
    discrepancy_type VARCHAR(50),
    gateway_value JSONB,
    target_value JSONB,
    resolved BOOLEAN DEFAULT false,
    resolved_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE IF NOT EXISTS workflow_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL UNIQUE,
    description TEXT,
    trigger_type VARCHAR(50) NOT NULL,
    trigger_conditions JSONB,
    approval_levels JSONB NOT NULL,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100)
)
    """,
    """
CREATE TABLE IF NOT EXISTS workflow_instances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_config_id UUID,
    operation_id UUID,
    status VARCHAR(50) NOT NULL DEFAULT 'pending',
    current_level INTEGER DEFAULT 1,
    request_data JSONB,
    approvals JSONB,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE,
    expires_at TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE IF NOT EXISTS approval_levels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_config_id UUID,
    level INTEGER NOT NULL,
    approver_type VARCHAR(50),
    approver_role VARCHAR(100),
    timeout_hours INTEGER DEFAULT 48,
    auto_approve_on_timeout BOOLEAN DEFAULT false
)
    """,
    """
CREATE TABLE IF NOT EXISTS approval_decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_instance_id UUID,
    level INTEGER NOT NULL,
    approver_id VARCHAR(255) NOT NULL,
    approver_name VARCHAR(255),
    decision VARCHAR(50) NOT NULL,
    comments TEXT,
    decided_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE IF NOT EXISTS gateway_users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(100) NOT NULL UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(255),
    role VARCHAR(50) NOT NULL DEFAULT 'viewer',
    roles JSONB DEFAULT '[]'::jsonb,
    permission_level INTEGER DEFAULT 1,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE IF NOT EXISTS connector_configurations (
    id VARCHAR(100) PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    connector_type VARCHAR(50) NOT NULL,
    connector_subtype VARCHAR(50) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    description TEXT,
    is_active BOOLEAN DEFAULT true,
    configuration JSONB NOT NULL DEFAULT '{}',
    last_health_status VARCHAR(50) DEFAULT 'unknown',
    last_health_check TIMESTAMP WITH TIME ZONE,
    last_health_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100),
    midpoint_resource_oid VARCHAR(255),
    midpoint_sync_status VARCHAR(50) DEFAULT 'not_synced',
    midpoint_last_sync TIMESTAMP WITH TIME ZONE,
    midpoint_sync_error TEXT
)
    """,
    """
CREATE TABLE IF NOT EXISTS policy_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL UNIQUE,
    policy_type VARCHAR(50),
    conditions JSONB,
    actions JSONB,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE IF NOT EXISTS system_states (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    key VARCHAR(255) NOT NULL UNIQUE,
    value JSONB,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE IF NOT EXISTS vector_log_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    audit_log_id UUID,
    qdrant_point_id VARCHAR(255),
    embedding_text TEXT,
    indexed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
]

# Colonnes ajoutées après coup dans l'ancien script ; idempotent.
ALTERS = [
    'ALTER TABLE provisioning_operations ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(100)',
    'ALTER TABLE provisioning_operations ADD COLUMN IF NOT EXISTS target_systems VARCHAR(500)',
    'ALTER TABLE provisioning_operations ADD COLUMN IF NOT EXISTS account_id VARCHAR(255)',
    'ALTER TABLE provisioning_operations ADD COLUMN IF NOT EXISTS input_attributes JSONB',
    'ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP',
    'ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS account_id VARCHAR(255)',
    "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS severity auditseverity DEFAULT 'INFO'",
    'ALTER TABLE reconciliation_jobs ADD COLUMN IF NOT EXISTS total_users INTEGER DEFAULT 0',
    'ALTER TABLE reconciliation_jobs ADD COLUMN IF NOT EXISTS processed_users INTEGER DEFAULT 0',
    'ALTER TABLE reconciliation_jobs ADD COLUMN IF NOT EXISTS discrepancies_found INTEGER DEFAULT 0',
    "ALTER TABLE reconciliation_jobs ADD COLUMN IF NOT EXISTS targets JSONB DEFAULT '[]'",
    'ALTER TABLE gateway_users ADD COLUMN IF NOT EXISTS permission_level INTEGER DEFAULT 1',
    'ALTER TABLE connector_configurations ADD COLUMN IF NOT EXISTS midpoint_resource_oid VARCHAR(255)',
    "ALTER TABLE connector_configurations ADD COLUMN IF NOT EXISTS midpoint_sync_status VARCHAR(50) DEFAULT 'not_synced'",
    'ALTER TABLE connector_configurations ADD COLUMN IF NOT EXISTS midpoint_last_sync TIMESTAMP WITH TIME ZONE',
    'ALTER TABLE connector_configurations ADD COLUMN IF NOT EXISTS midpoint_sync_error TEXT',
]

INDEXES = [
    'CREATE INDEX IF NOT EXISTS idx_operations_correlation ON provisioning_operations(correlation_id)',
    'CREATE INDEX IF NOT EXISTS idx_operations_status ON provisioning_operations(status)',
    'CREATE INDEX IF NOT EXISTS idx_operations_account ON provisioning_operations(account_id)',
    'CREATE INDEX IF NOT EXISTS idx_operations_created ON provisioning_operations(created_at)',
    'CREATE INDEX IF NOT EXISTS idx_rules_target ON rules(target_system)',
    'CREATE INDEX IF NOT EXISTS idx_workflows_status ON workflows(status)',
    'CREATE INDEX IF NOT EXISTS idx_workflows_created ON workflows(created_at)',
    'CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at)',
    'CREATE INDEX IF NOT EXISTS idx_audit_account ON audit_logs(account_id)',
    'CREATE INDEX IF NOT EXISTS idx_audit_event ON audit_logs(event_type)',
    'CREATE INDEX IF NOT EXISTS idx_audit_severity ON audit_logs(severity)',
    'CREATE INDEX IF NOT EXISTS idx_connectors_type ON connector_configurations(connector_type)',
    'CREATE INDEX IF NOT EXISTS idx_connectors_midpoint ON connector_configurations(midpoint_resource_oid)',
    'CREATE INDEX IF NOT EXISTS idx_recon_status ON reconciliation_jobs(status)',
    'CREATE INDEX IF NOT EXISTS idx_vector_audit ON vector_log_entries(audit_log_id)',
]

TABLE_NAMES = ['provisioning_operations', 'audit_logs', 'reconciliation_jobs', 'workflows', 'rules', 'rule_versions', 'rollback_actions', 'target_account_states', 'discrepancies', 'workflow_configs', 'workflow_instances', 'approval_levels', 'approval_decisions', 'gateway_users', 'connector_configurations', 'policy_configs', 'system_states', 'vector_log_entries']


def upgrade() -> None:
    for name, values in ENUMS.items():
        labels = ", ".join(f"'{v}'" for v in values)
        op.execute(f"CREATE TYPE {name} AS ENUM ({labels})")
    for ddl in TABLES + ALTERS + INDEXES:
        op.execute(ddl)


def downgrade() -> None:
    for name in reversed(TABLE_NAMES):
        op.execute(f"DROP TABLE IF EXISTS {name} CASCADE")
    for name in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {name}")
