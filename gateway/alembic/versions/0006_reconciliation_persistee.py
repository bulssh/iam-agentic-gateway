"""Reconciliation persistee : jobs et ecarts en base (REC-01 a REC-04).

La reference est le miroir des identites (identities + identity_entitlements).
Chaque execution compare cette reference aux comptes reels d'un systeme et
enregistre les ecarts, leur gravite, leur recommandation et leur resolution.
Les anciennes tables (jamais alimentees par le code) sont remplacees.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS discrepancies")
    op.execute("DROP TABLE IF EXISTS reconciliation_jobs")
    op.execute("""
CREATE TABLE reconciliation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    status VARCHAR(20) NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'completed', 'failed')),
    target_systems JSONB NOT NULL DEFAULT '[]'::jsonb,
    source VARCHAR(20) NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'snapshot')),
    started_by VARCHAR(100) NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    completed_at TIMESTAMP WITH TIME ZONE,
    stats JSONB NOT NULL DEFAULT '{}'::jsonb,
    errors JSONB NOT NULL DEFAULT '[]'::jsonb
)""")
    op.execute("CREATE INDEX idx_recon_jobs_started ON reconciliation_jobs(started_at DESC)")
    op.execute("""
CREATE TABLE discrepancies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES reconciliation_jobs(id) ON DELETE CASCADE,
    target_system VARCHAR(50) NOT NULL,
    account_name VARCHAR(255) NOT NULL,
    identity_id UUID REFERENCES identities(id) ON DELETE SET NULL,
    discrepancy_type VARCHAR(40) NOT NULL CHECK (discrepancy_type IN (
        'missing_account', 'orphan_account', 'leaver_still_active', 'disabled_still_active',
        'excess_entitlement', 'missing_entitlement', 'attribute_mismatch')),
    severity VARCHAR(10) NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    expected JSONB,
    actual JSONB,
    recommendation VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'ignored', 'failed')),
    resolution VARCHAR(20),
    resolved_by VARCHAR(100),
    resolved_at TIMESTAMP WITH TIME ZONE,
    comment TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
)""")
    op.execute("CREATE INDEX idx_discrepancies_job ON discrepancies(job_id)")
    op.execute("CREATE INDEX idx_discrepancies_status ON discrepancies(status, severity)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS discrepancies")
    op.execute("DROP TABLE IF EXISTS reconciliation_jobs")
    op.execute("""
CREATE TABLE reconciliation_jobs (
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
)""")
    op.execute("CREATE INDEX IF NOT EXISTS idx_recon_status ON reconciliation_jobs(status)")
    op.execute("""
CREATE TABLE discrepancies (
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
)""")
