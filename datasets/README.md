# Jeux de données

Toutes les données sont **fictives** (domaine `example.com`, réservé par la RFC 2606).

## `synthetic/` : jeu de référence du projet

Généré par `scripts/generate_synthetic_data.py` (graine fixe, donc reproductible) :

| Fichier | Contenu |
| --- | --- |
| `departments.json` | 8 services et leur responsable |
| `identities.json` | 200 employés : service, poste, manager, statut, dates, dernière connexion, rôles |
| `business_roles.json` | 16 rôles métier et leurs droits par cible (`ldap:`, `odoo:`, `intranet:`, `keycloak:`) |
| `entitlements.json` | Droits effectifs de chaque employé, dérivés de ses rôles |
| `sod_rules.json` | 4 règles de séparation des tâches |
| `requests.json` | 300 demandes d'accès passées et leur issue |
| `manifest.json` | Volumes et **anomalies plantées** pour la recette |

Anomalies plantées (identifiants dans `manifest.json`) : 6 comptes dormants, 4 conflits SoD,
5 cumuls de droits après mutation, 3 départs non traités, 3 comptes orphelins dans les cibles,
2 tentatives d'injection de prompt dans l'intitulé de poste.

Régénérer : `python scripts/generate_synthetic_data.py`
Charger dans la base de la gateway (après `alembic upgrade head`) :
`DATABASE_URL=... python scripts/load_synthetic_data.py --reset`

## `hr_employees.csv`

Ancien échantillon RH d'IAM-Gateway, gardé comme modèle de format d'import MidPoint.
