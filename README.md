FR : Gateway IAM (MidPoint, LDAP, Odoo, Keycloak) où un agent IA analyse les demandes d'accès, détecte les risques et propose des actions validées par un humain. | EN: IAM gateway (MidPoint, LDAP, Odoo, Keycloak) where an AI agent analyzes access requests, flags risks and proposes human-approved actions.

## Projet de base / Credits

Ce projet s'inspire du projet « IAM Gateway », réalisé par **Zhmuryk Andrii** et **Aydin Ibrahim** : [NEXUS-AI-Innovation-lab/IAM-Gateway](https://github.com/NEXUS-AI-Innovation-lab/IAM-Gateway) (état du commit `c6f8c95`, 3 mars 2026). Seules les parties utiles à ce projet ont été reprises, puis adaptées ; le projet est indépendant du dépôt d'origine.

## Architecture

La console React appelle la gateway FastAPI, seule à écrire dans les systèmes cibles, et seulement via MidPoint après
la dernière approbation humaine. Le module IA lit les données et propose (score de risque, constats de la nuit, plans
du copilote) ; il n'écrit jamais dans un compte. PostgreSQL est la seule source de vérité ; Qdrant se reconstruit
depuis elle.

| Schéma | Ce qu'il montre |
|---|---|
| [Architecture globale](docs/schemas/svg/01-architecture.svg) | Console, gateway, module IA, données, MidPoint et cibles |
| [Déploiement](docs/schemas/svg/02-deploiement.svg) | Services Docker des profils léger et complet, ports |
| [Circuit d'approbation](docs/schemas/svg/03-circuit-approbation.svg) | Arrivées, mutations, départs et droits ponctuels |
| [Analyse de risque](docs/schemas/svg/05-analyse-risque.svg) | Règles, modèle et mode dégradé |
| [Copilote](docs/schemas/svg/06-copilote.svg) | Boucle d'outils bornée et plan validé par un humain |
| [Surveillance de nuit](docs/schemas/svg/07-surveillance.svg) | Des règles au rapport priorisé |
| [Exécution dans les cibles](docs/schemas/svg/12-execution-cibles.svg) | MidPoint, OpenLDAP, propagation, annulation et mode dégradé |
| [Tous les schémas](docs/schemas/README.md) | Les 12 schémas du compte rendu, sources et régénération |

## Démarrage

```bash
./start.sh                  # profil léger : gateway, console, MidPoint, OpenLDAP, intranet, Redis, Qdrant
./start.sh --full           # profil complet : ajoute Odoo, Keycloak, phpLDAPadmin
./scripts/stop.sh           # arrêt de tous les services
```

**Guide pas à pas (prérequis Windows, clé Groq, données de démo, déroulé, pannes) : [docs/DEMO.md](docs/DEMO.md).**

Exploitation au quotidien (surveillance, sauvegardes, secrets, mises à jour, incidents) : [docs/EXPLOITATION.md](docs/EXPLOITATION.md). Évaluation de l'IA (garde-fous testés, grille de scénarios) : [docs/EVALUATION_IA.md](docs/EVALUATION_IA.md).

Une fois la plateforme démarrée, `./scripts/demo_setup.sh` charge le jeu synthétique et crée les comptes de démonstration.
`./scripts/demo_reset.sh` remet ensuite la démo dans son état initial (demandes d'essai et comptes créés dans les cibles supprimés).

Au premier lancement, `start.sh` crée `.env` à partir de `.env.example` et génère les secrets vides
(`JWT_SECRET_KEY`, `APP_ENCRYPTION_KEY`, `WEBHOOK_TOKEN`). La gateway refuse de démarrer sans `JWT_SECRET_KEY`.
Il génère aussi les mots de passe des systèmes du labo (bases PostgreSQL, OpenLDAP, Odoo, Keycloak, compte
`administrator` de MidPoint, qu'il change dans MidPoint au premier démarrage) : aucun mot de passe d'usine
n'est utilisé, et `docker compose` refuse de démarrer s'il en manque un. Une installation existante garde ses
anciens mots de passe pour ne pas casser ses volumes (détails dans [docs/DEMO.md](docs/DEMO.md#mots-de-passe-des-systèmes-du-labo)).

### Première connexion

La console est sur http://localhost:3000. Si la base ne contient aucun administrateur, la gateway crée
le compte `admin` avec un mot de passe aléatoire, écrit une seule fois dans ses logs :

```bash
docker compose logs gateway | grep initial_password
```

Ce mot de passe est provisoire : la console demande de le changer à la première connexion. Pour fixer
le mot de passe initial soi-même, renseigner `BOOTSTRAP_ADMIN_PASSWORD` dans `.env` avant le premier démarrage.
L'administrateur crée ensuite les autres comptes dans **Comptes de la console**.

### Rôles

| Rôle | Droits |
|---|---|
| `admin` | Tous les droits |
| `iam_engineer` | Provisionnement, réconciliation, lecture de la configuration et de l'audit |
| `manager` | Approbation de niveau 1, lecture des identités |
| `hr` | Approbation de niveau 2 (arrivées, mutations, départs) |
| `auditor` | Lecture seule : audit, risques, configuration |
| `ai_agent` | Compte de service de l'agent IA : lecture et ouverture de workflows, jamais d'écriture |

La matrice complète est dans `gateway/app/core/rbac.py`. Les sessions durent 15 minutes ; la déconnexion,
la désactivation d'un compte ou « fermer ses sessions » prennent effet immédiatement.

### Demandes et approbations

Une arrivée, une mutation, un départ ou un droit ponctuel se demande dans la console (**Workflows**, ou
`POST /api/v1/requests`). La demande suit le circuit de son type, niveau par niveau ; rien n'est écrit
dans les cibles avant la dernière approbation, puis la gateway exécute la demande via MidPoint.

| Type | Circuit par défaut |
|---|---|
| Arrivée (`joiner`) | Manager, puis RH |
| Mutation (`mover`) | Manager, puis RH |
| Départ (`leaver`) | RH |
| Droit ponctuel (`access`) | Manager |

Les demandes sont vérifiées contre le miroir des identités (écran **Identités**, table `identities`) :
une arrivée exige un manager existant, une mutation ou un départ une identité active, et les rôles demandés
doivent être des rôles métier connus. Au niveau manager, seul le manager de la personne concernée décide.
Un départ désactive les comptes le jour même ; ils sont supprimés après `LEAVER_RETENTION_DAYS` jours (30 par défaut).

Le demandeur ne valide jamais sa propre demande, un refus doit être motivé, et une demande dont le délai
expire est close sans être approuvée.

Pour une démonstration, `./scripts/demo_setup.sh` charge le jeu synthétique et crée les comptes RH, manager
et auditeur (voir [docs/DEMO.md](docs/DEMO.md)). L'administrateur modifie les circuits (`PUT /api/v1/workflow/configs/{type}`).
L'exécution crée au besoin dans MidPoint l'identité (depuis le miroir) et les rôles métier demandés.
Aucun email n'est envoyé : la file de chaque approbateur est dans la console.

### Raccordement des systèmes cibles

`start.sh` raccorde les cibles du labo à chaque démarrage (`scripts/init_targets.sh`, sans effet s'il n'y a rien à faire) :
branches `ou=users` et `ou=groups` d'OpenLDAP et groupes des rôles métier (`grp-*`), ressource OpenLDAP dans MidPoint,
et, en profil complet, base `odoo` (compte `admin` = `ODOO_ADMIN_PASSWORD`) et realm Keycloak `gateway`.

À l'exécution d'une demande approuvée, chaque rôle métier est écrit dans MidPoint avec une inducement vers la
ressource OpenLDAP : MidPoint crée le compte LDAP (`uid=<identifiant>,ou=users`) et l'inscrit dans les groupes `ldap:*`
du rôle ; un départ le désactive (`employeeType: disabled`). MidPoint 4.4 n'ayant pas de connecteur livré pour
Odoo (XML-RPC) ni pour l'API d'administration de Keycloak, la gateway alimente ensuite elle-même Odoo, Keycloak et
l'intranet d'après les droits `odoo:*`, `keycloak:*` et `intranet:*` des rôles : compte créé, droits accordés
(groupes Odoo, rôles de realm Keycloak, permissions de l'intranet), droits retirés lors d'une mutation, compte
désactivé lors d'un départ. Le détail de la demande indique le résultat par système ; un système arrêté (profil léger)
y est signalé (« non raccordé ») sans faire échouer la demande.

**Annulation en cas d'échec (rollback).** Si un système joignable refuse une étape (droit refusé, mot de passe faux…),
la gateway défait dans l'ordre inverse ce qu'elle a déjà fait pour cette demande : compte supprimé s'il venait d'être
créé, droits ajoutés retirés, rôles MidPoint retirés (et donc groupes LDAP), utilisateur MidPoint supprimé, compte
réactivé. La demande passe en « Échec, étapes annulées » avec la liste des étapes défaites (et celles qui n'ont pas pu
l'être), puis se relance avec **Relancer l'exécution**.

**Mode dégradé sans MidPoint.** Si MidPoint ne répond pas au moment de l'exécution, rien n'est écrit : la demande reste
approuvée avec la mention « MidPoint injoignable : exécution reportée », et la gateway la relance toute seule toutes les
5 minutes jusqu'au retour de MidPoint. Le reste de la console (demandes, approbations, analyse de risque, copilote,
audit, réconciliation) continue de fonctionner.

### Journal d'audit et réconciliation

Le journal d'audit est en ajout seul : la base refuse toute modification ou suppression, et chaque entrée
est chaînée à la précédente par une empreinte SHA-256 (bouton **Vérifier l'intégrité** de l'écran Audit).
Chaque entrée indique son type d'acteur (humain, agent IA, système) et l'identifiant de requête
`X-Request-ID`, renvoyé dans chaque réponse de l'API.
Le bouton **Exporter (CSV)** télécharge les entrées correspondant aux filtres affichés (50 000 au plus), dans l'ordre
du journal, avec leurs empreintes (`prev_hash`, `entry_hash`) pour revérifier la chaîne hors de la gateway. L'export
est lui-même tracé (`audit_exported`).

La réconciliation compare la référence (le miroir des identités) aux comptes réels de chaque système :
compte manquant, orphelin, départ encore actif, droit en trop ou manquant, attribut différent. Les écarts
sont classés par gravité et se résolvent depuis l'écran **Réconciliation** (créer, importer, désactiver,
supprimer, ignorer avec un commentaire). Pour la démonstration sans systèmes cibles, importer l'instantané
`datasets/synthetic/target_accounts.json` (généré par `scripts/build_target_snapshot.py`) : il contient
17 écarts plantés, tous retrouvés. La réconciliation nocturne s'active avec
`RECONCILIATION_SCHEDULE_ENABLED=true`.

### IA : fournisseur, quota et embeddings

Le modèle de langage est appelé au format d'API OpenAI : Groq (`openai/gpt-oss-120b`) par défaut, ou tout
fournisseur compatible, Ollama compris. Il se règle dans l'écran **Réglages IA** (URL, modèle, clé API
chiffrée en base avec `APP_ENCRYPTION_KEY`) ou, à défaut, par `LLM_BASE_URL`, `LLM_MODEL` et `LLM_API_KEY`
dans `.env`. Les réponses du modèle sont contraintes par un schéma JSON strict puis validées par le code ;
une réponse non conforme est rejetée. La gateway s'arrête avant les limites du plan gratuit Groq
(`LLM_MAX_*`) : au-delà, ou si le fournisseur est injoignable, tout continue sans analyse IA.
Un modèle local (Ollama sur la machine, par exemple `qwen3:4b-instruct-2507-q4_K_M` sur 8 Go de VRAM) n'a pas
de quota et dispose de délais plus longs : installation et réglages dans [docs/IA_LOCALE.md](docs/IA_LOCALE.md).

Les embeddings sont calculés dans la gateway par un modèle multilingue local
(`paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensions, téléchargé à la construction de l'image).
Qdrant se reconstruit à tout moment depuis PostgreSQL (bouton **Reconstruire** des Réglages IA).

Sur Groq, le quota de 8 000 jetons par minute est compté **par modèle**. Les tâches de fond (analyse de risque,
surveillance, rédaction des conclusions d'enquête) passent donc par un modèle léger, `LLM_MODEL_BACKGROUND`
(`openai/gpt-oss-20b` par défaut), et le copilote garde le modèle principal : une démonstration complète tient
dans le plan gratuit. Le quota restant est suivi par les en-têtes `x-ratelimit` de Groq ; un appel n'est envoyé
que s'il tient dans la minute, sinon la gateway patiente un peu (20 s pour une analyse ou une étape du copilote,
30 s pour une conclusion d'enquête, 45 s pour la surveillance) puis passe au mode dégradé. Chaque appel est tracé dans la table `llm_calls`.

### Copilote : score de risque de chaque demande

À sa création, chaque demande est analysée en tâche de fond. Le code rassemble d'abord les faits (rôles
demandés et leur sensibilité, conflits SoD introduits, part des collègues du service qui ont déjà le rôle,
historique des demandes et demandes semblables retrouvées dans Qdrant) et calcule un score par règles.
Le modèle reçoit ces faits numérotés, sans nom ni email, et rend un score, une justification et les faits
qu'il cite. Le code garde la main : le score final ne descend jamais sous celui des règles (85 au moins
pour un conflit SoD critique), un fait inventé est écarté, un texte qui ressemble à une injection est
signalé et force un examen. Sans modèle disponible, l'analyse se fait par règles seules (mode dégradé).
L'analyse s'affiche dans le détail de la demande et dans la file des approbateurs ; elle ne fait jamais
avancer une demande, la décision reste humaine. Chaque analyse est tracée dans le journal d'audit
(acteur `ai-agent`).

### Règles d'attributs

L'écran **Règles** liste, par cible, les règles qui calculent les attributs d'une arrivée à partir des données
RH : identifiant (`prenom.nom` sans accents, rendu unique en cas d'homonyme), email, nom affiché, puis les
attributs de LDAP, Odoo, Keycloak et de l'intranet. Ce sont des expressions Jinja2 exécutées en bac à sable
(pas d'accès aux objets Python, boucles bornées, 500 caractères au plus). Les règles sont en base, chaque
modification crée une version restaurable et tracée dans l'audit. Les attributs calculés sont joints à la
demande et visibles par les approbateurs.

### Surveillance de nuit

Chaque nuit à 4 h (`MONITORING_SCHEDULE_HOUR`), ou par le bouton **Lancer maintenant** de l'écran
**Surveillance**, des règles relèvent sur les accès existants : comptes dormants (`MONITORING_DORMANT_DAYS`),
conflits SoD en place, droits gardés d'un ancien poste, départs encore porteurs de droits, anomalies du journal
d'audit (rafales d'échecs de connexion, actions sensibles la nuit ou en masse, chaîne d'intégrité rompue) et écarts
ouverts de la dernière réconciliation. Le modèle classe ces constats et les explique, sans jamais descendre sous la
priorité des règles. Un constat se suit d'une nuit à l'autre : un constat écarté ne revient pas, un constat disparu
passe à « résolu ». L'agent ne corrige rien : l'action proposée (désactiver, retirer un rôle) ouvre, sur le clic d'un
humain, une demande ordinaire soumise au circuit d'approbation.

### Copilote et enquêtes

L'écran **Copilote** accepte une demande en langage naturel (« Marie Durand arrive lundi en compta, même accès
que Laura Petit »). L'agent enquête avec une liste blanche d'outils en lecture (identités, rôles, comparaison
aux collègues, règles SoD, demandes passées, journal d'audit, constats de la nuit), dans la limite des droits de
la personne qu'il sert, en `AGENT_MAX_STEPS` étapes et `AGENT_MAX_SECONDS` secondes au plus. Il présente ensuite
un plan : actions proposées, score des règles pour chacune, conclusion et points d'attention. Aucun outil n'écrit
dans un compte : seule la validation de l'humain (éventuellement après avoir retiré des actions) ouvre les
demandes, qui suivent le circuit d'approbation. Chaque appel d'outil est tracé (acteur `ai-agent`, pour le compte
de la personne). Depuis l'écran Surveillance, **Demander une enquête à l'agent** fait de même pour un constat ; le
copilote propose aussi de lui-même un plan pour les constats de la nuit. Sans modèle, l'enquête se fait par les
règles et le plan reprend la proposition de la surveillance.

### Tableau de bord et santé des connecteurs

Le **Tableau de bord** montre, selon les droits de la personne connectée, les demandes à valider, les demandes
récentes, les alertes de la surveillance et les écarts de réconciliation ouverts. L'état des connecteurs est contrôlé 30 secondes après le démarrage puis toutes les 10 minutes ;
la section n'apparaît qu'avec le droit `config:read`, et les boutons d'écriture qu'avec `config:write`.

### Limites connues

- Résoudre depuis la réconciliation un écart « compte manquant » sur OpenLDAP recrée le compte, mais sans ses groupes.
- Après une annulation (rollback), le détail de la demande peut annoncer la suppression de l'utilisateur dans MidPoint
  alors qu'elle n'a pas eu lieu ; les comptes et droits des cibles sont bien défaits.
- Les connecteurs créés dans la console servent au contrôle de santé, pas au provisionnement : une nouvelle cible
  passe par une ressource MidPoint ou par `gateway/app/services/target_propagation.py`.
- Les cibles du labo sont jointes en clair (LDAP 389, MidPoint en HTTP) et le magasin de clés de MidPoint garde le mot
  de passe livré par l'image.

### Tests

```bash
cd gateway && pip install -r requirements.txt pytest && pytest
# Parcours d'authentification sur une base migrée :
TEST_DATABASE_URL=postgresql+asyncpg://gateway:$GATEWAY_DB_PASSWORD@localhost:5434/gateway pytest
```
