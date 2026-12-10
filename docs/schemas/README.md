# Schémas du compte rendu final

Douze schémas tirés du code de `main` (état du 10 décembre 2026, après la recette du profil complet), dans un style unique et sobre, pour être insérés
dans le CR final. Chaque schéma existe en **SVG** (vectoriel, net à toute taille : à préférer dans Word 365) et en
**PNG** haute résolution (×3, pour les versions de Word qui gèrent mal le SVG).

| N° | Fichier | Légende proposée |
|---|---|---|
| 1 | [01-architecture.svg](svg/01-architecture.svg) | Architecture globale en couches : console, gateway FastAPI, données, MidPoint (vers OpenLDAP) et applications alimentées par la gateway |
| 2 | [02-deploiement.svg](svg/02-deploiement.svg) | Déploiement Docker Compose : profil léger et ajouts du profil complet, ports exposés et liens vers les cibles |
| 3 | [03-circuit-approbation.svg](svg/03-circuit-approbation.svg) | Circuit d'approbation unique dans la console pour les arrivées, mutations, départs et droits ponctuels, jusqu'à l'exécution |
| 4 | [04-cycle-vie-demande.svg](svg/04-cycle-vie-demande.svg) | Cycle de vie d'une demande (statuts de `provisioning_operations`), annulation et exécution reportée comprises |
| 5 | [05-analyse-risque.svg](svg/05-analyse-risque.svg) | Séquence de l'analyse de risque d'une demande (IA niveau 1), avec le mode dégradé |
| 6 | [06-copilote.svg](svg/06-copilote.svg) | Boucle du copilote (IA niveau 3) : outils en liste blanche, plan validé par un humain |
| 7 | [07-surveillance.svg](svg/07-surveillance.svg) | Surveillance de nuit (IA niveau 2) : des règles au rapport priorisé et à la décision humaine |
| 8 | [08-modele-donnees.svg](svg/08-modele-donnees.svg) | Modèle de données de la base PostgreSQL de la gateway (tables principales et clés étrangères) |
| 9 | [09-carte-donnees.svg](svg/09-carte-donnees.svg) | Carte des données multi-modèles : relationnel + JSONB, vectoriel, clé-valeur, annuaires cibles |
| 10 | [10-securite.svg](svg/10-securite.svg) | Frontières de confiance et contrôles de sécurité aux quatre passages |
| 11 | [11-reconciliation.svg](svg/11-reconciliation.svg) | Réconciliation : référence, comptes réels, sept types d'écart et résolution humaine |
| 12 | [12-execution-cibles.svg](svg/12-execution-cibles.svg) | Exécution d'une demande approuvée : MidPoint et OpenLDAP, propagation vers Odoo, Keycloak et l'intranet, annulation (rollback) et mode dégradé |

## Régénérer

Les schémas sont décrits en Python (coordonnées explicites, sans placement automatique) dans `src/` :
`src/svgkit.py` porte le style commun, un fichier `src/dNN_*.py` par schéma.

```bash
docs/schemas/build.sh            # SVG dans docs/schemas/svg/, PNG dans docs/schemas/png/ (non versionné)
```

Après une évolution du code (nouvelle table, nouveau circuit...), modifier le fichier du schéma concerné puis relancer.

## Conventions

- Bleu : utilisateurs et console ; gris : services ; violet : IA ; ocre : données ; vert : MidPoint et cibles.
- Pointillés : élément externe ou optionnel (profil complet, fournisseur LLM), ou lien indirect.
- Jaune : mode dégradé ou remarque ; rouge : refus, échec ou zone non fiable.
