"""Matrice RBAC de la gateway (exigence AUT-02 du cahier des charges).

Six roles, repris du tableau des acteurs (section 4.1) :

- admin        : tous les droits ;
- iam_engineer : lecture et ecriture sur les comptes, pas sur la configuration ;
- manager      : approbation de son niveau uniquement ;
- hr           : approbation de son niveau uniquement (arrivees, mutations, departs) ;
- auditor      : lecture seule (journaux, rapports de risque) ;
- ai_agent     : lecture et ouverture de workflows, jamais d'ecriture directe.

Les routes demandent une *permission*, jamais un role : la correspondance
role -> permissions est definie ici et nulle part ailleurs.
"""
from enum import Enum


class Role(str, Enum):
    ADMIN = "admin"
    IAM_ENGINEER = "iam_engineer"
    MANAGER = "manager"
    HR = "hr"
    AUDITOR = "auditor"
    AI_AGENT = "ai_agent"


class Permission(str, Enum):
    # Tableau de bord, etat des services
    SYSTEM_READ = "system:read"
    # Arret d'urgence et reprise du provisionnement
    SYSTEM_CONTROL = "system:control"
    # Connecteurs, regles, politiques, planification, reglages
    CONFIG_READ = "config:read"
    CONFIG_WRITE = "config:write"
    # Comptes de la console (gateway_users)
    USERS_MANAGE = "users:manage"
    # Identites et comptes dans MidPoint et les cibles
    IDENTITIES_READ = "identities:read"
    IDENTITIES_WRITE = "identities:write"
    # Reconciliation
    RECONCILE_READ = "reconcile:read"
    RECONCILE_RUN = "reconcile:run"
    # Workflows d'approbation
    WORKFLOW_READ = "workflow:read"
    WORKFLOW_OPEN = "workflow:open"
    WORKFLOW_APPROVE = "workflow:approve"
    WORKFLOW_ADMIN = "workflow:admin"
    # Journal d'audit et analyses de risque
    AUDIT_READ = "audit:read"
    RISK_READ = "risk:read"


P = Permission

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.IAM_ENGINEER: frozenset({
        P.SYSTEM_READ, P.CONFIG_READ,
        P.IDENTITIES_READ, P.IDENTITIES_WRITE,
        P.RECONCILE_READ, P.RECONCILE_RUN,
        P.WORKFLOW_READ, P.WORKFLOW_OPEN,
        P.AUDIT_READ, P.RISK_READ,
    }),
    Role.MANAGER: frozenset({
        P.SYSTEM_READ, P.IDENTITIES_READ,
        P.WORKFLOW_READ, P.WORKFLOW_OPEN, P.WORKFLOW_APPROVE,
        P.RISK_READ,
    }),
    Role.HR: frozenset({
        P.SYSTEM_READ, P.IDENTITIES_READ,
        P.WORKFLOW_READ, P.WORKFLOW_OPEN, P.WORKFLOW_APPROVE,
    }),
    Role.AUDITOR: frozenset({
        P.SYSTEM_READ, P.CONFIG_READ, P.IDENTITIES_READ,
        P.RECONCILE_READ, P.WORKFLOW_READ,
        P.AUDIT_READ, P.RISK_READ,
    }),
    Role.AI_AGENT: frozenset({
        P.IDENTITIES_READ, P.RECONCILE_READ,
        P.WORKFLOW_READ, P.WORKFLOW_OPEN,
        P.AUDIT_READ, P.RISK_READ,
    }),
}

# Roles qui ne peuvent pas ouvrir de session dans la console : le compte de
# l'agent IA est un compte de service, utilise uniquement en interne.
NON_INTERACTIVE_ROLES = frozenset({Role.AI_AGENT})

# Role requis a chaque niveau d'approbation d'un workflow.
APPROVAL_LEVEL_ROLES: dict[int, Role] = {
    1: Role.MANAGER,
    2: Role.HR,
    3: Role.ADMIN,
}

ROLE_DESCRIPTIONS: dict[Role, tuple[str, str]] = {
    Role.ADMIN: ("Administrateur", "Configure la plateforme, les connecteurs et les regles. Tous les droits."),
    Role.IAM_ENGINEER: ("Ingenieur IAM", "Lance les provisionnements et la reconciliation, traite les ecarts. Pas de configuration."),
    Role.MANAGER: ("Manager", "Approuve ou refuse les demandes de son equipe (niveau 1)."),
    Role.HR: ("Responsable RH", "Valide les arrivees, mutations et departs (niveau 2)."),
    Role.AUDITOR: ("Auditeur", "Consulte les journaux et les rapports de risque. Lecture seule."),
    Role.AI_AGENT: ("Agent IA", "Compte de service : lecture et ouverture de workflows, jamais d'ecriture directe."),
}


def parse_roles(values) -> set[Role]:
    """Convertit une liste de chaines en roles connus ; les inconnus sont ignores."""
    roles = set()
    for value in values or []:
        try:
            roles.add(Role(value))
        except ValueError:
            continue
    return roles


def permissions_for(roles) -> frozenset[Permission]:
    perms: set[Permission] = set()
    for role in parse_roles(roles):
        perms |= ROLE_PERMISSIONS[role]
    return frozenset(perms)


def has_permission(roles, permission: Permission) -> bool:
    return permission in permissions_for(roles)
