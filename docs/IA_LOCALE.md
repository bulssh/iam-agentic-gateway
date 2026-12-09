# IA locale avec Ollama

Ce guide fait tourner le modèle de langage sur la machine hôte, avec un GPU local (exemple de référence : 8 Go de VRAM), au lieu de Groq. Il sert à deux choses : vérifier que la plateforme fonctionne avec une IA 100 % locale (test de faisabilité), puis enregistrer une démo locale avec un logiciel de capture d'écran. **La démo live reste sur Groq** : rien ne change tant que le fournisseur Ollama n'est pas activé dans **Réglages IA**.

La plateforme parle à Ollama par son API au format OpenAI : aucun code à modifier, tout se règle dans la console.

## 1. Modèles retenus pour 8 Go de VRAM

Le modèle doit tenir entièrement en VRAM **avec** son contexte, produire un JSON valide (analyse de risque, surveillance) et savoir appeler des outils (copilote, enquêtes).

| Modèle | Taille | Contexte conseillé | Pourquoi |
|---|---|---|---|
| [`qwen3:4b-instruct-2507-q4_K_M`](https://ollama.com/library/qwen3:4b-instruct-2507-q4_K_M) (**par défaut**) | 2,5 Go | 16 384 | Tient en VRAM avec un grand contexte, rapide, appel d'outils natif, pas de phase de raisonnement qui consommerait les jetons de sortie. C'est le préréglage « ollama » de l'écran Réglages IA. |
| [`ministral-3:8b`](https://ollama.com/library/ministral-3:8b) (option) | 6,0 Go | 8 192 | Français natif, appel d'outils, meilleure rédaction. Plus serré en VRAM : à valider avec `ollama ps` (voir étape 4). Demande Ollama 0.13.1 ou plus récent. |

À éviter sur 8 Go : `gpt-oss:20b` (le modèle de Groq, trop gros pour la VRAM, il déborderait sur le processeur) et les modèles « thinking » comme `qwen3:8b` par défaut (leur raisonnement rallonge chaque réponse et peut couper le JSON).

## 2. Installer Ollama sous Windows

1. Vérifier que le GPU apparaît dans le Gestionnaire des tâches, onglet *Performance*, et que son pilote est à jour (NVIDIA ou AMD).
2. Télécharger et installer Ollama pour Windows depuis [ollama.com/download](https://ollama.com/download). Il démarre tout seul (icône dans la barre des tâches) et écoute sur le port 11434.
3. Dans Git Bash ou PowerShell : `ollama --version` doit répondre.

La version Windows d'Ollama est le chemin le plus simple : Docker Desktop la joint directement par `host.docker.internal`. Sous WSL, voir la section 7.

## 3. Régler Ollama (une seule fois)

Par défaut, Ollama donne seulement **4 096 jetons de contexte** aux cartes de moins de 24 Go. Le copilote envoie la liste de ses outils et les résultats de ses recherches : avec 4 096 jetons, la demande serait tronquée sans message d'erreur. Il faut donc agrandir le contexte.

Quitter Ollama (clic droit sur son icône, *Quit*), puis ouvrir *Paramètres Windows > Système > Informations système > Paramètres système avancés > Variables d'environnement* et ajouter ces **variables utilisateur** :

| Variable | Valeur | Effet |
|---|---|---|
| `OLLAMA_CONTEXT_LENGTH` | `16384` (`8192` pour `ministral-3:8b`) | Contexte assez grand pour le copilote |
| `OLLAMA_FLASH_ATTENTION` | `1` | Moins de mémoire, plus rapide |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` | Divise par deux la mémoire du contexte |
| `OLLAMA_KEEP_ALIVE` | `30m` | Garde le modèle chargé 30 minutes (évite un rechargement pendant l'enregistrement) |

Relancer Ollama depuis le menu Démarrer.

## 4. Télécharger le modèle et vérifier qu'il est sur le GPU

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama run qwen3:4b-instruct-2507-q4_K_M --verbose "Présente-toi en une phrase."
ollama ps
```

- `--verbose` affiche la vitesse (`eval rate`, en jetons par seconde) : la noter pour le rapport.
- Dans `ollama ps`, la colonne **PROCESSOR** doit indiquer `100% GPU` et **CONTEXT** la valeur choisie. Si une part de CPU apparaît (par exemple `20%/80% CPU/GPU`), le modèle déborde de la VRAM : baisser `OLLAMA_CONTEXT_LENGTH` (16384 → 8192) ou prendre le modèle plus petit.

## 5. Brancher la plateforme

La plateforme tourne comme d'habitude (`./start.sh`).

1. Vérifier que la gateway voit Ollama :
   ```bash
   docker compose exec gateway python -c "import httpx; print(httpx.get('http://host.docker.internal:11434/api/version').text)"
   ```
   Une réponse du type `{"version":"..."}` confirme la liaison. Sinon, voir la section 6.
2. Dans la console, en `admin`, ouvrir **Réglages IA**, bloc *Ajouter ou modifier un fournisseur* : cliquer sur le préréglage **ollama** (URL `http://host.docker.internal:11434/v1`, modèle `qwen3:4b-instruct-2507-q4_K_M`, sortie *Objet JSON*), puis **Enregistrer**. Pas de clé API.
3. Dans *Fournisseurs enregistrés*, cliquer sur **Activer** en face de `ollama`. Un badge **local** apparaît à côté du fournisseur actif.
4. Cliquer sur **Tester la connexion**. Le test vérifie deux choses : une **sortie JSON** validée (analyse de risque, surveillance) et un **appel d'outils** (copilote, enquêtes). Les deux lignes doivent être vertes. Le premier appel charge le modèle en mémoire : compter jusqu'à une minute.
5. Facultatif : essayer la sortie *Schéma JSON strict*. Ollama sait contraindre la sortie à un schéma, ce qui rend un petit modèle plus fiable. Garder ce mode si le test reste vert, sinon revenir à *Objet JSON*.

**Revenir à Groq** : *Fournisseurs enregistrés*, **Activer** sur la ligne `env (par défaut)`.

Sans passer par la console, on peut aussi mettre dans `.env` : `LLM_BASE_URL=http://host.docker.internal:11434/v1`, `LLM_MODEL=qwen3:4b-instruct-2507-q4_K_M`, `LLM_STRUCTURED_OUTPUT=json_object`, puis relancer `./start.sh`. La console reste plus pratique pour basculer en cours de démonstration.

## 6. Si la gateway ne joint pas Ollama

Ollama n'écoute par défaut que sur `127.0.0.1`. Si l'étape 5.1 échoue, ajouter la variable utilisateur `OLLAMA_HOST` = `0.0.0.0:11434`, relancer Ollama, et accepter la demande du pare-feu Windows **pour les réseaux privés uniquement** (jamais public : n'importe qui sur le réseau pourrait sinon utiliser le modèle).

## 7. Variante WSL (seulement si la version Windows ne voit pas le GPU)

Dans Ubuntu sous WSL : `curl -fsSL https://ollama.com/install.sh | sh`, puis `OLLAMA_HOST=0.0.0.0:11434 OLLAMA_CONTEXT_LENGTH=16384 ollama serve`. Le GPU n'est vu sous WSL qu'avec une carte NVIDIA et le pilote Windows récent (CUDA pour WSL). Ollama ne doit tourner qu'à un seul endroit : quitter la version Windows avant, sinon le port 11434 est déjà pris.

## 8. Ce qui change avec un modèle local

| Point | Groq (démo live) | Ollama (local) |
|---|---|---|
| Quotas | Limites du plan gratuit respectées (`LLM_MAX_*`), attente ou mode dégradé | **Aucun quota** : les compteurs restent affichés et chaque appel reste tracé dans `llm_calls` |
| Délai par appel | 25 s (`LLM_TIMEOUT_SECONDS`) | 180 s (`LLM_LOCAL_TIMEOUT_SECONDS`) |
| Budget du copilote et des enquêtes | 150 s (`AGENT_MAX_SECONDS`) | 240 s (`AGENT_MAX_SECONDS_LOCAL`) |
| Tâches de fond | Modèle léger à part (`LLM_MODEL_BACKGROUND`) | Le même modèle pour tout : un seul chargé en VRAM, les appels passent l'un après l'autre |
| Qualité | gpt-oss-120b | Plus modeste : le code valide chaque sortie, et les règles restent le plancher (score SoD, mode dégradé) |

Un fournisseur est considéré comme local quand son URL vise la machine ou un réseau privé (`host.docker.internal`, `localhost`, IP privée), le port 11434, ou quand son nom commence par `ollama` (par exemple `ollama-vps` pour un serveur distant dédié).

## 9. Protocole du test de faisabilité et de l'enregistrement

À noter au fil du test (pour le rapport) : modèle, version d'Ollama, résultat de `ollama ps`, vitesse en jetons par seconde, latence des deux lignes de **Tester la connexion**.

1. **Analyse de risque** : créer une demande (scène 1 de [DEMO.md](DEMO.md)), vérifier que le panneau « Analyse du copilote » affiche un score et des raisons rédigées, sans « mode dégradé ».
2. **Copilote** : poser la question de la scène du copilote, vérifier qu'un plan est proposé.
3. **Surveillance** : lancer une analyse, vérifier les priorités et le texte.
4. **Enquête** sur un constat.
5. Dans **Réglages IA**, relever la consommation du jour (appels réussis, en échec).

Avant d'enregistrer : lancer une fois **Tester la connexion** pour charger le modèle (il reste en mémoire grâce à `OLLAMA_KEEP_ALIVE`), fermer les applications gourmandes en VRAM, et montrer `ollama ps` à l'écran au début pour prouver que tout tourne en local.
