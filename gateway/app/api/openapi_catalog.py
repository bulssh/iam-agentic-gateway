"""Exemples fictifs et erreurs métier par opération OpenAPI."""
from typing import Any, NamedTuple


class Operation(NamedTuple):
    description: str
    example: Any
    errors: dict[int, str] | None = None
    body: Any = None


EXAMPLE_ID = "00000000-0000-4000-8000-000000000001"
WORKFLOW_ID = "00000000-0000-4000-8000-000000000002"
EXAMPLE_DATE = "2026-01-15T10:00:00+00:00"
ACCOUNT = "alice.martin"
TEST_PASSWORD = "Exemple-fictif-2026"
MISSING_REQUEST = "Demande introuvable"
CLOSED_REQUEST = "Demande deja close"
MIDPOINT_DISABLED = "MidPoint is not enabled"
PROVISION_PAUSED = "Provisionnement arrete (arret d'urgence)"
MISSING_CONNECTOR = "Connecteur non trouve"
MISSING_USER = "Utilisateur introuvable"

MIDPOINT_USER = {"oid": EXAMPLE_ID, "name": ACCOUNT, "fullName": "Alice Martin"}
MIDPOINT_ROLE = {"oid": EXAMPLE_ID, "name": "employe"}
MIDPOINT_RESOURCE = {"oid": EXAMPLE_ID, "name": "Annuaire LDAP"}
SHADOW = {"oid": EXAMPLE_ID, "name": ACCOUNT}
RULE_BODY = {"target_system": "ldap", "target_attribute": "uid", "expression": "{{ first_name|lower }}"}
RULE = {**RULE_BODY, "id": EXAMPLE_ID, "version": 1, "priority": 50, "is_active": True, "updated_by": "admin"}
LEVEL = {"level": 1, "name": "Manager", "role": "manager", "timeout_hours": 24}
CONFIG = {"request_type": "access", "levels": [LEVEL], "description": "Approbation du manager"}
REQUEST_BODY = {"request_type": "access", "account_id": ACCOUNT, "roles": ["employe"], "justification": "Renfort temporaire"}
WORKFLOW = {
    "id": WORKFLOW_ID, "operation_id": EXAMPLE_ID, "request_type": "access", "status": "pending",
    "requested_by": "rh1", "current_level": 1, "total_levels": 1, "current_level_role": "manager",
    "current_level_name": "Manager", "levels": [LEVEL], "request_data": REQUEST_BODY, "started_at": EXAMPLE_DATE,
}
REQUEST = {
    "id": EXAMPLE_ID, "request_type": "access", "account_id": ACCOUNT, "status": "AWAITING_APPROVAL",
    "requested_by": "rh1", "created_at": EXAMPLE_DATE, "input_attributes": REQUEST_BODY, "workflow": WORKFLOW,
    "decisions": [],
}
RISK = {"id": EXAMPLE_ID, "score": 10, "level": "low", "rule_score": 10, "degraded": True,
        "justification": "Approbation requise", "recommendation": "review", "attention_points": [], "facts": []}
IDENTITY = {"id": EXAMPLE_ID, "username": ACCOUNT, "first_name": "Alice", "last_name": "Martin",
            "department": "FIN", "status": "active", "manager": "julie.bernard"}
RECON_JOB = {"id": EXAMPLE_ID, "status": "completed", "target_systems": ["ldap"], "source": "snapshot",
             "started_by": "admin", "started_at": EXAMPLE_DATE, "completed_at": EXAMPLE_DATE,
             "stats": {"total": 1, "by_severity": {"high": 1}}, "errors": []}
DISCREPANCY = {"id": WORKFLOW_ID, "job_id": EXAMPLE_ID, "target_system": "ldap", "account_name": ACCOUNT,
               "discrepancy_type": "missing_entitlement", "severity": "high", "status": "open",
               "recommendation": "grant", "allowed_actions": ["grant", "ignore"],
               "expected": {"entitlement": "ldap:grp-finance"}, "actual": None}


# Les chemins relatifs sont précédés de /api/v1 dans le schéma.
OPERATIONS = {
    "GET /": Operation("Présente la passerelle et les adresses de sa documentation et de sa sonde.",
                       {"message": "Gateway IAM - Passerelle de Provisionnement Multi-Cibles",
                        "docs": "/docs", "health": "/health"}),
    "GET /health": Operation("Expose l’état de vie et la version du processus Gateway IAM.",
                              {"status": "healthy", "version": "1.0.0", "service": "Gateway IAM"}),
    "GET /provision/midpoint/users": Operation("Liste les comptes connus du hub MidPoint.",
                                              {"users": [MIDPOINT_USER], "count": 1}, {400: MIDPOINT_DISABLED}),
    "GET /provision/midpoint/users/{account_id}": Operation(
        "Consulte un compte MidPoint et dénombre ses projections vers les systèmes cibles.",
        {"user": MIDPOINT_USER, "shadows": [SHADOW], "provisioned_to": 1},
        {400: MIDPOINT_DISABLED, 404: "User not found in MidPoint"}),
    "GET /provision/midpoint/roles": Operation("Retourne les rôles du hub pour le diagnostic du provisionnement.",
                                              {"roles": [MIDPOINT_ROLE], "count": 1}, {400: MIDPOINT_DISABLED}),
    "POST /provision/midpoint/users/{account_id}/roles/{role_name}": Operation(
        "Attribue un rôle MidPoint en secours. L’action administrative est journalisée et suit l’état du bouton d’urgence.",
        {"success": True, "message": "Role employe assigned to alice.martin"},
        {400: MIDPOINT_DISABLED, 500: "Failed to assign role employe", 503: PROVISION_PAUSED}),
    "DELETE /provision/midpoint/users/{account_id}/roles/{role_name}": Operation(
        "Retire un rôle MidPoint en secours. L’action administrative est journalisée et suit l’état du bouton d’urgence.",
        {"success": True, "message": "Role employe removed from alice.martin"},
        {400: MIDPOINT_DISABLED, 500: "Failed to remove role employe", 503: PROVISION_PAUSED}),
    "GET /provision/midpoint/resources": Operation("Liste les ressources de provisionnement déclarées dans MidPoint.",
                                                  {"resources": [MIDPOINT_RESOURCE], "count": 1}, {400: MIDPOINT_DISABLED}),
    "GET /provision/midpoint/status": Operation(
        "Teste la connexion au hub et indique son activation, son URL et son compte de service.",
        {"enabled": True, "connected": True, "url": "http://midpoint-core:8080/midpoint", "user": "administrator"}),
    "GET /rules/": Operation("Liste les règles d’attributs, avec un filtre facultatif par système cible.", [RULE]),
    "POST /rules/": Operation("Valide puis enregistre la première version d’une règle d’attributs.",
                              RULE, {422: "Expression de règle invalide"}, RULE_BODY),
    "POST /rules/test": Operation("Évalue une expression isolée ou calcule tous les attributs des cibles demandées.",
                                  {"success": True, "value": "alice", "error": None},
                                  body={"expression": RULE_BODY["expression"], "data": {"first_name": "Alice"}}),
    "GET /rules/{rule_id}": Operation("Consulte la version courante d’une règle par son identifiant.", RULE,
                                     {404: "Regle introuvable"}),
    "PUT /rules/{rule_id}": Operation("Modifie une règle et crée une version lorsqu’un champ change.",
                                     {**RULE, "priority": 60, "version": 2},
                                     {404: "Regle introuvable", 422: "Expression de règle invalide"}, {"priority": 60}),
    "GET /rules/{rule_id}/versions": Operation("Affiche l’historique des versions, de la plus récente à la plus ancienne.",
                                              [{"version": 1, "expression": RULE_BODY["expression"], "priority": 50,
                                                "is_active": True, "changed_by": "admin", "changed_at": EXAMPLE_DATE}]),
    "POST /rules/{rule_id}/restore/{version}": Operation("Crée une nouvelle version à partir d’une version historique.",
                                                        {**RULE, "version": 3}, {422: "Version introuvable"}),
    "GET /identities/": Operation("Recherche dans le miroir des identités par nom, service ou état.", [IDENTITY]),
    "GET /identities/{username}": Operation("Retourne la fiche, les droits par cible et les dernières demandes.",
                                            {**IDENTITY, "entitlements": [], "requests": []}, {404: "Identite introuvable"}),
    "POST /identities/sync": Operation("Relit MidPoint et actualise le miroir de la gateway.",
                                       {"created": 1, "updated": 2, "missing_in_midpoint": 0}, {503: "MidPoint injoignable"}),
    "POST /requests/": Operation("Ouvre une demande d’accès ou de cycle de vie et déclenche son analyse de risque.",
                                  REQUEST, {404: "Identite inconnue", 409: "Une demande est deja en attente",
                                            422: "Identité, manager, rôle ou circuit invalide"}, REQUEST_BODY),
    "GET /requests/": Operation("Liste les demandes, avec un filtre par auteur ou état et une pagination.",
                                 [{"id": EXAMPLE_ID, "account_id": ACCOUNT, "request_type": "access",
                                   "status": "AWAITING_APPROVAL", "requested_by": "rh1", "workflow_status": "pending"}]),
    "GET /requests/{operation_id}": Operation("Consulte une demande, son circuit et ses décisions.", REQUEST,
                                               {404: MISSING_REQUEST}),
    "POST /requests/{operation_id}/execute": Operation(
        "Relance l’exécution d’une demande approuvée ou en échec. En cas d’indisponibilité de MidPoint, la demande reste approuvée.",
        {**REQUEST, "status": "SUCCESS", "workflow": {**WORKFLOW, "status": "approved"}},
        {403: "La demande n'a pas ete approuvee", 404: MISSING_REQUEST,
         409: "Execution impossible au statut courant", 503: PROVISION_PAUSED}),
    "GET /requests/{operation_id}/risk": Operation("Retourne la dernière analyse de risque. Le code 204 signale une analyse indisponible.", RISK),
    "POST /requests/{operation_id}/risk": Operation("Recalcule l’analyse de risque sans changer la décision de la demande.",
                                                    RISK, {404: MISSING_REQUEST}),
    "GET /workflow/configs": Operation("Affiche les niveaux d’approbation configurés pour chaque type de demande.", [CONFIG]),
    "PUT /workflow/configs/{request_type}": Operation("Remplace les niveaux d’un circuit pour les prochaines demandes.",
                                                      {"status": "success", "request_type": "access"},
                                                      {404: "Configuration introuvable", 422: "Role ou delai d'approbation invalide"},
                                                      {"levels": [LEVEL]}),
    "GET /workflow/approvals": Operation("Construit la file des demandes que le compte connecté peut traiter au niveau courant.", [WORKFLOW]),
    "GET /workflow/instances": Operation("Liste les circuits ouverts ou clos avec filtre d’état et pagination.", [WORKFLOW]),
    "GET /workflow/instances/{instance_id}": Operation("Consulte un circuit avec le détail des décisions et la capacité d’approbation du compte.",
                                                       {**WORKFLOW, "decisions": [], "can_decide": True}, {404: MISSING_REQUEST}),
    "POST /workflow/instances/{instance_id}/approve": Operation(
        "Approuve le niveau courant. La dernière approbation autorise l’exécution de la demande.",
        {**REQUEST, "status": "SUCCESS", "workflow": {**WORKFLOW, "status": "approved"}},
        {403: "Le demandeur ne peut pas valider sa propre demande", 404: MISSING_REQUEST, 409: CLOSED_REQUEST},
        {"comments": "Accès validé pour le renfort"}),
    "POST /workflow/instances/{instance_id}/reject": Operation("Refuse une demande à un niveau d’approbation, avec un motif obligatoire.",
                                                               {**REQUEST, "status": "REJECTED", "workflow": {**WORKFLOW, "status": "rejected"}},
                                                               {404: MISSING_REQUEST, 409: CLOSED_REQUEST,
                                                                422: "Un refus doit etre motive"}, {"comments": "Accès hors périmètre"}),
    "POST /workflow/instances/{instance_id}/cancel": Operation("Annule une demande en attente sur décision de son auteur ou d’un administrateur.",
                                                               {**REQUEST, "status": "REJECTED", "workflow": {**WORKFLOW, "status": "cancelled"}},
                                                               {403: "Seul le demandeur ou un administrateur peut annuler",
                                                                404: MISSING_REQUEST, 409: CLOSED_REQUEST}),
    "POST /reconcile/start": Operation("Compare les comptes réels au miroir, par lecture directe ou depuis un instantané.",
                                       RECON_JOB, {400: "Systeme inconnu : cible"},
                                       {"target_systems": ["ldap"], "snapshot": {"ldap": [{"uid": ACCOUNT, "active": True}]}}),
    "GET /reconcile/jobs": Operation("Parcourt l’historique paginé des comparaisons.", [RECON_JOB]),
    "GET /reconcile/jobs/{job_id}": Operation("Consulte le compte rendu d’une comparaison et les erreurs par cible.",
                                              RECON_JOB, {404: "Reconciliation introuvable"}),
    "GET /reconcile/summary": Operation("Agrège les écarts ouverts par gravité et identifie le dernier passage.",
                                        {"open_total": 1, "open_by_severity": {"high": 1}, "last_job": RECON_JOB}),
    "GET /reconcile/discrepancies": Operation("Liste les écarts filtrés par comparaison, état, gravité ou cible.", [DISCREPANCY]),
    "POST /reconcile/discrepancies/{discrepancy_id}/resolve": Operation(
        "Applique une action compatible avec l’écart et trace le résultat dans le journal d’audit.",
        {**DISCREPANCY, "status": "ignored", "resolution": "ignore", "resolved_by": "admin"},
        {400: "Un commentaire est obligatoire pour ignorer un ecart", 404: "Ecart introuvable",
         409: "Ecart deja traite", 501: "Action non prise en charge par le connecteur", 503: PROVISION_PAUSED},
        {"action": "ignore", "comment": "Exception approuvée"}),
}
