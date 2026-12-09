"""IA niveau 0 : journal des appels LLM (quota, mode degrade) et mode de sortie structuree.

- llm_calls : chaque appel au modele (but, fournisseur, modele, statut, jetons,
  duree). Sert au decompte des limites du fournisseur et a l'ecran Reglages IA.
- llm_providers.structured_output : json_schema (strict, Groq) ou json_object
  (fournisseurs sans schema strict, Ollama par exemple).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE llm_calls (
    id BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    purpose VARCHAR(50) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    model VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL CHECK (status IN (
        'ok', 'invalid_output', 'rate_limited', 'quota_exceeded', 'error', 'unavailable')),
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER,
    error TEXT
)""")
    op.execute("CREATE INDEX idx_llm_calls_created ON llm_calls(created_at DESC)")
    op.execute("ALTER TABLE llm_providers ADD COLUMN structured_output VARCHAR(20) NOT NULL DEFAULT 'json_schema' "
               "CHECK (structured_output IN ('json_schema', 'json_object'))")


def downgrade() -> None:
    op.execute("ALTER TABLE llm_providers DROP COLUMN structured_output")
    op.execute("DROP TABLE llm_calls")
