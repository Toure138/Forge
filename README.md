# Forge

Plateforme de développement d'agents IA multi-organisations : **FastAPI + LangGraph + deepagents** et **PostgreSQL (RLS) + pgvector** côté backend, **React + Vite + TypeScript** côté frontend. Les organisations y créent des **bases de connaissances**, y déposent des documents, lus et indexés **sur la machine** (Docling, bge-m3), puis les interrogent avec un agent qui cite ses sources. Le projet est piloté en **Spec-Driven Development** avec Claude Code.

## Prérequis

- **Docker Desktop**, lancé. La base Postgres tourne dans un conteneur, et `check.ps1` comme `pytest` en ont besoin.
- **uv** (Python 3.12) et **pnpm** (Node 22+).
- **Un client OAuth Google**, pour se connecter. Dans la [console Google Cloud](https://console.cloud.google.com/apis/credentials) :
  1. créer un identifiant **« ID client OAuth » de type « Application Web »** ;
  2. déclarer l'**URI de redirection autorisée** `http://localhost:5173/api/auth/callback` ;
  3. sur l'**écran de consentement OAuth**, en mode « Test », ajouter les adresses Google qui pourront se connecter, 100 au maximum ;
  4. reporter l'ID et le secret dans `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`).

  Seule l'identité de base est demandée (`openid email profile`), sans aucun accès à Drive. Sans client OAuth, l'application démarre, mais la page de connexion indique que la connexion est indisponible.
- **De la place disque** pour les bases de connaissances : environ 4 Gio (paquets Python de lecture et d'embeddings, modèles locaux), voir « Bases de connaissances ».

## Démarrage

```powershell
Copy-Item .env.example .env        # puis remplir .env (voir ci-dessous)
cd backend;  uv sync;      cd ..
cd frontend; pnpm install; cd ..
.\scripts\dev.ps1                  # base Docker + rôles + migrations + quatre fenêtres (voir ci-dessous)
```

Dans `.env`, à poser toi-même (aucun outil ne l'écrit à ta place) :
- remplace les quatre mots de passe `change-me-…` (`POSTGRES_PASSWORD`, `FORGE_OWNER_PASSWORD`, `FORGE_APP_PASSWORD`, `FORGE_WORKER_PASSWORD`) par des valeurs générées, par exemple `python -c "import secrets; print(secrets.token_urlsafe(24))"`, et reporte-les dans les six URL de base (`DATABASE_URL`, `DATABASE_OWNER_URL`, `TEST_DATABASE_URL`, `TEST_DATABASE_OWNER_URL`, et pour le worker d'ingestion `DATABASE_WORKER_URL`, `TEST_DATABASE_WORKER_URL`) ;
- remplace `EMBEDDING_SERVICE_KEY` par une clé d'au moins 32 caractères, par exemple `python -c "import secrets; print(secrets.token_urlsafe(32))"` : le service d'embeddings, l'API et le worker s'authentifient avec elle ;
- `GOOGLE_CLIENT_ID` et `GOOGLE_CLIENT_SECRET` (voir les prérequis) ;
- `ANTHROPIC_API_KEY`, pour discuter avec les agents (Claude Opus 5.5 est le modèle par défaut ; les autres fournisseurs sont facultatifs, voir « Modèles »).

`dev.ps1` démarre la base, rejoue le script des rôles (`infra/postgres/initdb/20-knowledge-bases.sql` : rôles `forge_worker`, `forge_dispatcher` et extension `vector`), applique les migrations, vérifie les modèles locaux, puis ouvre **quatre fenêtres** : l'API (:8000), l'interface (:5173), le **service d'embeddings** et le **worker d'ingestion**. Sans les modèles locaux ou sans `EMBEDDING_SERVICE_KEY`, l'API et l'interface démarrent quand même : ce sont les fenêtres du service et du worker qui disent ce qu'il manque, et aucun document n'est indexé.

Ouvre ensuite **http://localhost:5173**, pas `127.0.0.1` : l'URI de redirection Google et le cookie de session dépendent de cette origine. Connecte-toi, crée une organisation, puis invite d'autres comptes Google. Forge n'envoie aucun email : préviens les personnes toi-même. L'invitation leur apparaît quand elles se connectent avec l'adresse invitée.

## Bases de connaissances

Un Propriétaire, un Admin ou un Membre d'une organisation crée une base dans l'onglet **Bases de connaissances**, choisit son niveau (**Standard** ou **Confidentiel**), y ajoute des membres (Propriétaire de base, Éditeur, Lecteur) et y dépose des fichiers ou des dossiers (PDF, images, DOCX, PPTX, XLSX, TXT, Markdown, CSV, HTML). Chaque document passe de « en attente » à « indexé » (ou « en erreur », avec sa raison) sans recharger la page. On l'interroge ensuite par la recherche directe de la base, ou dans le **Chat** avec l'agent `rag`, qui répond avec des citations vérifiées.

### Modèles locaux (lecture et embeddings)

La lecture des documents (Docling, OCR RapidOCR) et les embeddings (bge-m3) tournent sur la machine, sur le processeur, sans GPU et **sans réseau**. Les modèles se téléchargent **une fois**, depuis `backend/` (réseau nécessaire : Hugging Face et ModelScope) :

```powershell
uv run python -m app.ingestion.local_models download   # télécharge seulement ce qui manque (≈ 2,9 Go)
uv run python -m app.ingestion.local_models check      # ce qui est présent et la place occupée (lecture du disque seulement)
```

Ils sont rangés dans `data/models/` (`bge-m3/<révision>/` et `docling/`), à révision figée. Place mesurée sur le poste de développement : `data/models/` 2 855 565 483 octets (≈ 2,66 Gio : bge-m3 2,29 Go sans sa copie ONNX, Docling 0,56 Go) ; les paquets Python ajoutés (PyTorch CPU, Docling, sentence-transformers…) ont pris ≈ 1,3 Gio de plus à l'installation (`uv sync`, `.venv` et cache `uv` liés physiquement sur le même disque). Comptez donc environ 4 Gio.

Le dossier **`data/`** (modèles, originaux déposés dans `data/originals/`, transit des dépôts dans `data/staging/`) est **ignoré par git**. Supprimer `data/models/` libère la place des modèles ; `download` les remet.

### Worker et service d'embeddings

- **Service d'embeddings** (`uv run python -m app.ingestion.embedding_service`, depuis `backend/`) : le seul processus qui garde bge-m3 en mémoire. Il calcule les vecteurs des passages pour le worker et ceux des questions pour l'API. Il n'a aucun accès à la base, écoute sur `127.0.0.1:8001` (`EMBEDDING_SERVICE_HOST`, `EMBEDDING_SERVICE_PORT`) et exige `EMBEDDING_SERVICE_KEY`. Le chargement de bge-m3 prend de quelques secondes à une vingtaine de secondes selon la mémoire libre. Service arrêté : la recherche et l'agent `rag` répondent « recherche momentanément indisponible », le reste de l'application fonctionne, et les dépôts sont acceptés.
- **Worker d'ingestion** (`uv run python -m app.ingestion.worker`) : lit la file des documents déposés, les lit dans un processus enfant isolé (sans réseau), les découpe et fait calculer leurs vecteurs par le service. Il refuse de démarrer sans les modèles locaux et ne prend aucun document tant que le service ne répond pas. Worker arrêté : les dépôts restent « en attente » et seront traités à son redémarrage ; la recherche répond toujours.

`dev.ps1` les ouvre tous les deux ; on peut aussi les lancer à la main dans deux terminaux, depuis `backend/`.

### Mémoire

Mesures faites sur le poste de développement (Windows, i5-8350U à 4 cœurs, sans GPU, 15,9 Go de RAM, Docker Desktop limité à 7,7 Go), pendant la pointe technique de la spec 004 :

| Processus | Pic de mémoire mesuré |
|---|---|
| Service d'embeddings (bge-m3, float32) | ≈ 2,1 à 2,2 Gio, en permanence |
| Enfant de lecture Docling (seulement pendant une indexation ; arrêté après 5 minutes sans document) | ≈ 1,4 à 1,7 Gio ; son arrêt rend ≈ 1,0 Gio |
| Worker (sans modèle) | ≈ 0,3 Gio |
| VM de Docker Desktop (`vmmem`, Postgres), sans modèle Ollama | ≈ 0,9 à 1,5 Gio |
| VM de Docker Desktop avec `qwen3:1.7b` chargé | ≈ 4 Gio ; ≈ 3 Gio encore gardés après déchargement du modèle |

Pendant l'indexation d'un scan, Forge consomme ≈ 3,2 Gio. Avec 5,46 Gio disponibles au départ (navigateur, éditeur et Docker Desktop ouverts), la mémoire disponible est descendue à **2,24 Gio** au minimum ; une question a répondu en 3,4 s au plus pendant l'indexation ; un PDF de 10 pages s'est indexé en ≈ 66 s. Avec `qwen3:1.7b` chargé, l'indexation du même scan aurait dépassé la mémoire physique d'≈ 1,9 Gio (pagination).

**Règle d'usage : sur un poste de 16 Go chargé par d'autres applications, aucun modèle Ollama chargé pendant une indexation.** Vérifie que `docker compose exec ollama ollama ps` (ou `ollama ps` pour Ollama pour Windows) ne liste aucun modèle, ou arrête le service `ollama`, avant de déposer des documents. La VM de Docker ne rend pas tout de suite la mémoire d'un modèle déchargé : si la mémoire disponible reste basse, ferme des applications ou attends qu'elle la rende.

### Tests avec les vrais modèles

La suite normale (`uv run pytest`, `check.ps1`) n'utilise que des faux modèles et ne charge rien. Les tests avec les vrais modèles se lancent **à la main**, depuis `backend/`, Docker démarré et modèles installés :

```powershell
$env:RUN_MODELS=1; uv run pytest -m models                                    # Docling, OCR, bge-m3 réels (plusieurs minutes)
$env:RUN_LIVE=1;   uv run pytest -m live tests/live/test_models_live.py       # un appel par fournisseur configuré (payant)
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live tests/live/test_rag_live.py   # agent rag avec Claude et le modèle local (payant)
Remove-Item Env:RUN_MODELS, Env:RUN_LIVE -ErrorAction SilentlyContinue        # les variables restent posées dans le terminal
```

Mémoire disponible à prévoir au départ, **sans modèle Ollama chargé** : ≈ 2,5 Gio pour le service d'embeddings seul (ou les tests du lecteur et de bge-m3), ≈ 4 Gio pour les tests `models` d'indexation du corpus, qui chargent bge-m3 et l'enfant Docling ensemble. Le test du modèle local de `test_rag_live.py` indexe d'abord, puis interroge `qwen3:1.7b` : démarre Ollama seulement pour lui.

## Évaluations du RAG

Un outil de test (spec 005, [ADR-0006](docs/adr/0006-evaluations-rag.md)) mesure le RAG sur un jeu de questions de référence et un corpus fictif : la recherche (sources attendues dans les premiers résultats), l'exactitude des réponses, la validité des citations, le taux de « pas de source », les fuites entre bases et organisations et la résistance aux injections. Ce n'est pas une fonction de la plateforme : aucune route, table ni écran. Les commandes se lancent depuis `backend/`.

| Niveau | Ce qui tourne | Base | Coût | Quand |
|---|---|---|---|---|
| 1 | faux lecteur, faux embeddings, faux modèles, sans réseau | `forge_test` | gratuit, ≈ 1 min | à chaque `check.ps1` |
| 2 | vrais Docling, OCR et bge-m3 ; réponses par faux modèles | `forge_eval` | gratuit, ≈ 6 min d'indexation (moins si le cache est utilisé) | à la main, avec accord |
| 3 | niveau 2 + vrais modèles de conversation (Claude et le modèle local par défaut ; `--models` en ajoute) | `forge_eval` | payant : ≈ 0,7 $ mesurés par campagne Claude, plafond 5 $ | à la main, avec accord |

Les niveaux 2 et 3 ne tournent jamais sous `pytest` ni dans `check.ps1`, et jamais sur la base `forge`.

**Procédure d'une campagne réelle**

```powershell
uv run python -m tests.evaluations check                      # le jeu est cohérent (et publié : `dataset publish` après relecture)
uv run python -m tests.evaluations plan --level 3 [--cap 5] [--reference 1|2]
#   → annonce : questions, modèles, durée, mémoire, coût estimé, plafond, et un code de confirmation
uv run python -m tests.evaluations run --level 3 [mêmes options] --confirm <code>
```

Lis l'annonce en entier avant de donner le code : c'est ton accord, propre à cette campagne et à ces paramètres, valable le jour même. Une clé de fournisseur dans `.env` ne vaut jamais accord, et Claude Code ne fournit jamais ce code à ta place. Le plafond arrête la campagne avant l'appel qui le dépasserait (à l'erreur d'estimation d'un appel près). Après la campagne, relève le coût réel sur la console du fournisseur : `cost <campagne> <montant>`.

**Mémoire et durée.** La campagne vérifie la mémoire libre au début de chaque étape, et note chaque relevé dans la section « Mémoire » du résumé : ≈ 4,0 Gio pour une indexation réelle (Docling et bge-m3 ensemble), ≈ 2,5 Gio si seules les lectures sont rejouées depuis le cache, ≈ 1,0 Gio si tout est rejoué ou pour un modèle distant, ≈ 3,5 Gio pour le modèle local (seuil confirmé par la mesure : `qwen3:1.7b` se charge à 3,4 Gio). Ollama peut être démarré, mais **aucun modèle ne doit être chargé** pendant l'indexation : le modèle local n'est appelé qu'après. Mesuré sur ce poste : ≈ 7 min pour une campagne de niveau 2 (indexation réelle de 48 documents), ≈ 35 min pour une campagne de niveau 3 avec Claude et le modèle local, index rejoué depuis le cache. L'annonce reprend les tokens par appel mesurés par la dernière campagne complète de niveau 3 de chaque modèle ; les durées par modèle n'étant pas gardées dans les résumés, elle reste prudente sur la durée (≈ 15 s par question pour Claude, 60 s pour le modèle local).

**Résultats.** Le résumé (métriques, verdicts, fiche de la campagne, sans aucun texte de passage, de question ni de réponse) est versionné dans `backend/tests/evaluations/reports/<campagne>/`. Le détail (réponses, passages, citations) reste sur le poste, dans `data/evaluations/`, jamais versionné : `show <campagne> [--question Q]` le lit. Les réponses « à revoir » se tranchent par `review`, deux exécutions forment la référence par `reference`, et `compare` compare deux résumés. `clean` vide `forge_eval` ; `clean --cache` supprime aussi le cache des lectures et des vecteurs (`data/evaluations/cache/`), ce qui force la prochaine indexation réelle.

## Modèles

Le catalogue des modèles est dans le code (`backend/app/core/llm/catalog.py`). Un fournisseur est **configuré** quand sa clé (pour le modèle local, son URL) est posée dans `.env`. Ses modèles deviennent alors « disponibles » dans l'onglet **Modèles** (Propriétaire et Admin), où chaque organisation choisit ceux qu'elle autorise, son modèle par défaut, et ceux qui sont **permis pour les bases confidentielles**. Un modèle nouvellement disponible n'est autorisé nulle part tant qu'un Admin ne l'a pas coché.

Pour une question posée sur une base **confidentielle**, seuls les modèles permis pour le confidentiel sont proposés. Par défaut, seuls les modèles locaux autorisés par l'organisation le sont, puisque leurs données ne quittent pas la machine : une nouvelle organisation, qui n'autorise que Claude, n'a donc aucun modèle permis pour ses bases confidentielles tant qu'un Admin n'en a pas choisi un. Permettre Claude, Gemini ou OpenAI demande une confirmation, parce que les passages des documents partiraient chez le fournisseur.

- **Claude** : `ANTHROPIC_API_KEY`. `LLM_MODEL` (un identifiant du catalogue, `anthropic:claude-opus-5-5` par défaut) est le modèle par défaut des nouvelles organisations.
- **Gemini** : `GOOGLE_API_KEY`, une clé de l'API Gemini d'un **niveau payant** (au niveau gratuit, Google peut utiliser les contenus pour améliorer ses produits). Elle n'a rien à voir avec `GOOGLE_CLIENT_SECRET`, qui sert à la connexion.
- **OpenAI** : `OPENAI_API_KEY`.
- **Modèle local** (`ollama:qwen3:1.7b`, les messages ne quittent pas la machine) :
  ```powershell
  docker compose --profile local-llm up -d ollama            # jamais lancé par dev.ps1 ni check.ps1
  docker compose exec ollama ollama pull qwen3:1.7b          # environ 1,4 Go (plus 3,4 Go pour l'image)
  Invoke-RestMethod http://127.0.0.1:11434/api/tags          # doit lister qwen3:1.7b
  ```
  puis `OLLAMA_BASE_URL=http://127.0.0.1:11434` dans `.env`. **Sous Windows**, le port 11434 tombe parfois dans une plage réservée par Hyper-V (`bind: … interdite par ses autorisations d'accès` ; vérifier avec `netsh interface ipv4 show excludedportrange protocol=tcp`). Dans ce cas, choisis un port libre et pose les deux variables dans `.env` : `OLLAMA_PORT=11800` et `OLLAMA_BASE_URL=http://127.0.0.1:11800`. Sans GPU NVIDIA, le modèle tourne sur le CPU : compte environ 25 s pour une réponse courte et 8 Go de RAM libre. Ollama pour Windows (installation native) convient aussi : `ollama pull qwen3:1.7b`, puis la même `OLLAMA_BASE_URL`. Ce petit modèle n'appelle pas d'outils : il n'est donc pas proposé à l'agent `assistant`, qui en a besoin, mais il l'est à l'agent `rag`. Ne le garde pas chargé pendant une indexation (voir « Mémoire »). `docker volume rm forge_ollama` libère la place des modèles téléchargés.

**Après un changement de clé ou d'URL, redémarre l'API** : la configuration n'est lue qu'au démarrage. Les règles des organisations ne changent pas. Un modèle autorisé dont le fournisseur n'est plus configuré est signalé « autorisé mais indisponible » et refusé, sans jamais être remplacé par un autre.

**Retirer un modèle** : passer son entrée à `retired=True` dans `catalog.py`, puis redéployer. Une entrée n'est jamais supprimée : son identifiant reste lisible dans le journal. Les conversations qui l'utilisaient sont refusées, et il faut en démarrer une nouvelle.

Les tests contre les vrais fournisseurs sont **payants** : `$env:RUN_LIVE=1; uv run pytest -m live` (dans `backend/`) lance un cas par modèle disponible et saute les fournisseurs non configurés. Les cas de l'agent `rag` demandent aussi `RUN_MODELS=1` (voir « Tests avec les vrais modèles »).

## Commandes utiles

```powershell
.\scripts\check.ps1                # TOUTES les vérifications (démarre la base, rejoue le script des rôles, puis ruff, mypy, pytest, oxlint, tsc, vitest)
.\scripts\dev.ps1 -DbOnly          # base + rôles + migrations seulement, sans ouvrir l'API, l'interface, le service ni le worker
.\scripts\db-reset.ps1             # DÉTRUIT et recrée la base locale : affiche projet, volume et port,
                                   # puis demande de taper le nom du projet (forge) ; -Force pour sauter la question

# Backend (dans backend/)
docker compose up -d db            # base seule (depuis la racine du projet)
uv run alembic upgrade head        # appliquer les migrations
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory
uv run python -m app.ingestion.embedding_service   # service d'embeddings (bge-m3)
uv run python -m app.ingestion.worker              # worker d'ingestion
uv run python -m app.ingestion.local_models check  # modèles locaux présents ? (download pour les installer)
uv run pytest                      # tests unitaires et d'API (faux modèles, faux Google, base Docker)
$env:RUN_INFRA=1;  uv run pytest -m infra    # tests d'infrastructure (~1 min, projet compose forge-smoke sur le port 5434, hors check.ps1)
$env:RUN_MODELS=1; uv run pytest -m models   # vrais modèles locaux (plusieurs minutes, sans modèle Ollama chargé)
$env:RUN_LIVE=1;   uv run pytest -m live     # tests contre les vrais fournisseurs configurés (payants)
$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev   # LangGraph Studio
```

Sous Windows, l'option `--loop app.core.aio:selector_loop_factory` est **obligatoire** : le mode async de psycopg ne fonctionne pas avec la boucle par défaut de Windows. Sans elle, l'API refuse de démarrer avec un message explicite. `dev.ps1` la passe déjà.

LangGraph Studio visualise les agents `assistant` et `rag` ; les deux variables l'empêchent d'envoyer une statistique d'usage et d'interroger pypi.org au démarrage. L'agent `rag` s'y affiche mais ne s'y exécute pas (il lui faut une organisation, un utilisateur et des bases).

## Travailler avec Claude (SDD)

```
/spec-new  Un agent qui résume une page web donnée par URL
   ↳ tu réponds aux [À CLARIFIER] et tu valides la spec
/spec-plan 002
   ↳ tu valides le plan (architecture, contrat API, tests)
/spec-tasks 002
   ↳ tu valides le découpage
/spec-implement 002            # phase par phase ; ou T003, phase-2, all
/spec-verify 002               # revue des critères d'acceptation → review.md
/spec-status                   # avancement de toutes les specs
```

Sous-agents (`.claude/agents/`) : `spec-writer`, `architect`, `agent-engineer`, `backend-engineer`, `frontend-engineer`, `reviewer`.

Documents : [CLAUDE.md](CLAUDE.md) · [constitution](docs/constitution.md) · [architecture](docs/architecture.md) · [ADR](docs/adr/) · [specs](specs/).
