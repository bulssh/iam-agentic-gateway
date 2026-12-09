"""Tables de gouvernance et de l'agent IA, colonnes de traçabilité.

Ajoute les 9 tables du dossier d'architecture (section « Modèle de données ») et
les colonnes de traçabilité de l'audit et des opérations. Les colonnes et
tables existantes ne sont pas modifiées : le code actuel continue de fonctionner.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NEW_TABLES = [
    # Miroir en lecture des identités MidPoint (base de compare_with_peers).
    """
CREATE TABLE identities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    midpoint_oid VARCHAR(64) UNIQUE,
    employee_id VARCHAR(50) UNIQUE,
    username VARCHAR(100) UNIQUE,
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    email VARCHAR(255),
    department VARCHAR(100),
    job_title VARCHAR(150),
    manager_id UUID REFERENCES identities(id),
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    hire_date DATE,
    end_date DATE,
    last_login_at TIMESTAMP WITH TIME ZONE,
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE business_roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT,
    sensitivity VARCHAR(20) NOT NULL DEFAULT 'normal',
    entitlements JSONB NOT NULL DEFAULT '[]'::jsonb,
    midpoint_role_oid VARCHAR(64),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE identity_entitlements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    identity_id UUID NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    target_system VARCHAR(50) NOT NULL,
    account_name VARCHAR(255),
    entitlement VARCHAR(150) NOT NULL,
    source VARCHAR(20) NOT NULL DEFAULT 'role',
    business_role_id UUID REFERENCES business_roles(id),
    granted_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE,
    UNIQUE (identity_id, target_system, entitlement)
)
    """,
    """
CREATE TABLE sod_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(150) NOT NULL UNIQUE,
    entitlement_a VARCHAR(150) NOT NULL,
    entitlement_b VARCHAR(150) NOT NULL,
    severity VARCHAR(20) NOT NULL DEFAULT 'high',
    explanation TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CHECK (entitlement_a <> entitlement_b)
)
    """,
    """
CREATE TABLE risk_assessments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id UUID REFERENCES provisioning_operations(id) ON DELETE CASCADE,
    score SMALLINT NOT NULL CHECK (score BETWEEN 0 AND 100),
    level VARCHAR(10) NOT NULL CHECK (level IN ('low', 'medium', 'high', 'critical')),
    factors JSONB NOT NULL DEFAULT '[]'::jsonb,
    justification TEXT,
    facts JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommendation VARCHAR(20),
    llm_provider VARCHAR(50),
    llm_model VARCHAR(100),
    degraded BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE findings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind VARCHAR(30) NOT NULL,
    severity VARCHAR(10) NOT NULL DEFAULT 'medium',
    identity_id UUID REFERENCES identities(id) ON DELETE SET NULL,
    summary TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    detected_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind VARCHAR(20) NOT NULL,
    goal TEXT NOT NULL,
    on_behalf_of VARCHAR(100),
    steps JSONB NOT NULL DEFAULT '[]'::jsonb,
    conclusion JSONB,
    status VARCHAR(20) NOT NULL DEFAULT 'running',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP WITH TIME ZONE
)
    """,
    """
CREATE TABLE action_plans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_run_id UUID REFERENCES agent_runs(id) ON DELETE SET NULL,
    requested_by VARCHAR(100) NOT NULL,
    request_text TEXT NOT NULL,
    actions JSONB NOT NULL DEFAULT '[]'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'validated', 'modified', 'rejected')),
    workflow_instance_id UUID,
    decided_by VARCHAR(100),
    decided_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    """
CREATE TABLE llm_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(50) NOT NULL UNIQUE,
    base_url VARCHAR(255) NOT NULL,
    model VARCHAR(100) NOT NULL,
    api_key_encrypted TEXT,
    is_active BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
)
    """,
    # Un seul fournisseur actif à la fois.
    "CREATE UNIQUE INDEX uq_llm_providers_active ON llm_providers (is_active) WHERE is_active",
]

NEW_COLUMNS = [
    "ALTER TABLE audit_logs ADD COLUMN actor_type VARCHAR(20) NOT NULL DEFAULT 'human'",
    "ALTER TABLE audit_logs ADD COLUMN on_behalf_of VARCHAR(100)",
    "ALTER TABLE audit_logs ADD COLUMN request_id VARCHAR(64)",
    "ALTER TABLE provisioning_operations ADD COLUMN requested_by VARCHAR(100)",
    "ALTER TABLE provisioning_operations ADD COLUMN request_id VARCHAR(64)",
]

NEW_INDEXES = [
    "CREATE INDEX idx_identities_department ON identities (department)",
    "CREATE INDEX idx_entitlements_identity ON identity_entitlements (identity_id)",
    "CREATE INDEX idx_entitlements_entitlement ON identity_entitlements (entitlement)",
    "CREATE INDEX idx_risk_operation ON risk_assessments (operation_id)",
    "CREATE INDEX idx_findings_status ON findings (status, severity)",
    "CREATE INDEX idx_audit_request ON audit_logs (request_id)",
    "CREATE INDEX idx_audit_actor_type ON audit_logs (actor_type)",
]

DROP_ORDER = [
    "action_plans",
    "agent_runs",
    "findings",
    "risk_assessments",
    "sod_rules",
    "identity_entitlements",
    "business_roles",
    "identities",
    "llm_providers",
]


def upgrade() -> None:
    for ddl in NEW_TABLES + NEW_COLUMNS + NEW_INDEXES:
        op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_audit_request")
    op.execute("DROP INDEX IF EXISTS idx_audit_actor_type")
    for column in ("actor_type", "on_behalf_of", "request_id"):
        op.execute(f"ALTER TABLE audit_logs DROP COLUMN IF EXISTS {column}")
    for column in ("requested_by", "request_id"):
        op.execute(f"ALTER TABLE provisioning_operations DROP COLUMN IF EXISTS {column}")
    for table in DROP_ORDER:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
