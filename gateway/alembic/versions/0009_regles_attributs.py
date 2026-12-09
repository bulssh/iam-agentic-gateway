"""Regles d'attributs en base, versionnees (RGL-01 a RGL-03).

Remplace les anciennes tables `rules`, `rule_versions` et `policy_configs` du
projet de base, jamais utilisees (le moteur gardait ses regles en memoire).

- attribute_rules : une regle = un attribut cible calcule par une expression
  Jinja2 executee en bac a sable. target_system 'identity' pour les attributs
  communs (login, email, nom affiche), sinon le systeme cible.
- attribute_rule_versions : chaque modification garde la version precedente.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from alembic import op
from sqlalchemy import text

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

DEFAULT_RULES = [
    # (cible, attribut, expression, priorite, description)
    ("identity", "login", "{{ first_name | normalize_name }}.{{ last_name | normalize_name }}", 100,
     "Identifiant de connexion prenom.nom, sans accents ni espaces"),
    ("identity", "email", "{{ login }}@example.com", 90, "Adresse email a partir de l'identifiant"),
    ("identity", "display_name", "{{ first_name | trim | title }} {{ last_name | trim | upper }}", 80,
     "Nom affiche : Prenom NOM"),
    ("ldap", "uid", "{{ login }}", 100, "Identifiant LDAP"),
    ("ldap", "cn", "{{ display_name }}", 90, "Nom commun LDAP"),
    ("ldap", "mail", "{{ email }}", 80, "Email LDAP"),
    ("ldap", "ou", "{{ department }}", 70, "Unite organisationnelle = service"),
    ("odoo", "login", "{{ email }}", 100, "Odoo se connecte par l'email"),
    ("odoo", "name", "{{ display_name }}", 90, "Nom dans l'ERP"),
    ("keycloak", "username", "{{ login }}", 100, "Identifiant SSO"),
    ("keycloak", "email", "{{ email }}", 90, "Email SSO"),
    ("intranet", "username", "{{ login }}", 100, "Identifiant intranet"),
]


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rule_versions")
    op.execute("DROP TABLE IF EXISTS rules")
    op.execute("DROP TABLE IF EXISTS policy_configs")
    op.execute("""
CREATE TABLE attribute_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    target_system VARCHAR(30) NOT NULL,
    target_attribute VARCHAR(60) NOT NULL,
    expression TEXT NOT NULL CHECK (length(expression) <= 500),
    priority INTEGER NOT NULL DEFAULT 50,
    is_active BOOLEAN NOT NULL DEFAULT true,
    description TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    updated_by VARCHAR(100) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    UNIQUE (target_system, target_attribute)
)""")
    op.execute("""
CREATE TABLE attribute_rule_versions (
    id BIGSERIAL PRIMARY KEY,
    rule_id UUID NOT NULL REFERENCES attribute_rules(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    expression TEXT NOT NULL,
    priority INTEGER NOT NULL,
    is_active BOOLEAN NOT NULL,
    description TEXT,
    changed_by VARCHAR(100) NOT NULL,
    changed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    UNIQUE (rule_id, version)
)""")
    conn = op.get_bind()
    for target, attribute, expression, priority, description in DEFAULT_RULES:
        rule_id = conn.execute(text("""
            INSERT INTO attribute_rules (target_system, target_attribute, expression, priority, description)
            VALUES (:t, :a, :e, :p, :d) RETURNING id
        """), {"t": target, "a": attribute, "e": expression, "p": priority, "d": description}).scalar()
        conn.execute(text("""
            INSERT INTO attribute_rule_versions (rule_id, version, expression, priority, is_active, description,
                                                 changed_by)
            VALUES (:r, 1, :e, :p, true, :d, 'system')
        """), {"r": rule_id, "e": expression, "p": priority, "d": description})


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS attribute_rule_versions")
    op.execute("DROP TABLE IF EXISTS attribute_rules")
