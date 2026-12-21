# Forge — instructions pour Claude

Plateforme de développement d'agents IA : **backend** Python (FastAPI + LangGraph + deepagents) et **frontend** React (Vite + TypeScript + Tailwind).

L'utilisateur pilote, Claude exécute. On travaille en **Spec-Driven Development (SDD)** : aucune fonctionnalité n'est codée sans une spec validée.

## Documents de référence (à lire avant toute modification non triviale)

- [docs/constitution.md](docs/constitution.md) : principes non négociables. En cas de conflit, ils l'emportent.
- [docs/architecture.md](docs/architecture.md) : vue d'ensemble et flux de données.
- [docs/adr/](docs/adr/) : décisions d'architecture déjà prises. Ne pas les remettre en cause sans un nouvel ADR.
- [specs/](specs/) : une spec par fonctionnalité (`NNN-slug/spec.md`, `plan.md`, `tasks.md`).
- [backend/CLAUDE.md](backend/CLAUDE.md) et [frontend/CLAUDE.md](frontend/CLAUDE.md) : conventions par couche.

## Workflow SDD

| Étape | Commande | Produit | Sous-agent | Statut après |
|---|---|---|---|---|
| 1. Spécifier | `/spec-new <idée>` | `specs/NNN-slug/spec.md` | `spec-writer` | `draft` |
| 2. Planifier | `/spec-plan NNN` | `plan.md` (+ ADR si besoin) | `architect` | `planned` |
| 3. Découper | `/spec-tasks NNN` | `tasks.md` | `architect` | `ready` |
| 4. Implémenter | `/spec-implement NNN [T00x\|phase\|all]` | code + tests, cases cochées | `backend-engineer`, `agent-engineer`, `frontend-engineer` | `in-progress` |
| 5. Vérifier | `/spec-verify NNN` | `review.md` | `reviewer` | `done` ou retour en 4 |
| Suivi | `/spec-status` | tableau d'avancement | — | — |

Règles de passage :

1. **Porte de validation humaine entre chaque étape.** À la fin d'une étape, résume ce qui a été produit, liste les questions ouvertes, puis **arrête-toi**. Ne passe à l'étape suivante que sur instruction explicite de l'utilisateur.
2. La spec décrit le **quoi et le pourquoi**, jamais le comment. Le comment va dans `plan.md`.
3. Toute ambiguïté devient un marqueur `[À CLARIFIER: question]` dans la spec. On ne devine pas. Une spec qui contient encore des marqueurs ne peut pas passer en `planned`.
4. Si l'implémentation révèle que la spec ou le plan est faux, **arrête-toi** et propose la mise à jour du document. Ne dérive pas en silence.
5. Le statut est porté par le frontmatter de `spec.md` (`status:`). Mets-le à jour à chaque étape.

**Taille et rythme** (décision de l'utilisateur du 2026-12-17) :

- **Petites specs** : 25 à 30 tâches au maximum. Au-delà, propose un découpage en plusieurs specs avant d'écrire `tasks.md`.
- **Tests proportionnés** : hors sécurité, un test par critère d'acceptation, plus les cas d'erreur importants ; pas de variantes qui ne prouvent rien de nouveau. Restent **complets** : permissions, fuites entre organisations et entre bases, RLS et droits des rôles Postgres, secrets et journaux, injection.
- **Questions groupées** : pose toutes les questions d'une spec et de son plan au début, en une seule fois, chacune avec une recommandation. Avant de faire valider un plan, vérifie qu'il est applicable (droits de chaque rôle Postgres, listes fermées, statuts) pour ne pas s'arrêter pendant l'implémentation.

**Changement rapide (hors SDD)** : un correctif de bug évident, une faute de frappe, un renommage, ou une modification de moins de 30 lignes sans changement de comportement visible. Fais-le directement, avec un test si c'est un bug. En cas de doute, demande s'il faut une spec.

## Commandes

```powershell
.\scripts\dev.ps1                 # base Docker + rôles + migrations + 4 fenêtres : backend :8000, frontend :5173, service d'embeddings, worker
.\scripts\check.ps1               # TOUTES les vérifications (exige Docker ; à lancer avant de dire « fini »)
.\scripts\db-reset.ps1            # détruit et recrée la base locale (confirmation)
docker compose up -d db           # base Postgres seule
docker compose --profile local-llm up -d ollama   # modèle local optionnel (voir README ; jamais chargé pendant une indexation)

# Backend (dans backend/)
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory   # --loop obligatoire sous Windows
uv run python -m app.ingestion.embedding_service   # service d'embeddings : seul processus qui charge bge-m3
uv run python -m app.ingestion.worker              # worker d'ingestion (rôle forge_worker)
uv run python -m app.ingestion.search_backfill status  # avancement du rattrapage des mots exacts (rôle forge_worker)
uv run python -m app.ingestion.local_models check  # modèles locaux (data/models/) ; `download` : ≈ 2,9 Go, accord de l'utilisateur
uv run alembic upgrade head       # migrations
uv run pytest                     # tests unitaires et d'API (faux modèles, FakeReader, FakeEmbedder, faux Google, base Docker, gratuits)
$env:RUN_INFRA=1; uv run pytest -m infra   # tests d'infrastructure (Docker réel, projet séparé)
$env:RUN_MODELS=1; uv run pytest -m models # vrais Docling, OCR et bge-m3 (minutes, Go de RAM, aucun modèle Ollama chargé ; accord de l'utilisateur)
$env:RUN_LIVE=1; uv run pytest -m live     # tests contre les vrais fournisseurs configurés (payants ; RUN_MODELS=1 aussi pour tests/live/test_rag_live.py)
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py   # vrai Google Drive, guidé (README ; accord de l'utilisateur)
uv run ruff format . ; uv run ruff check --fix . ; uv run mypy
$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev   # LangGraph Studio, sans statistique ni appel à pypi.org
uv add <pkg>                      # jamais pip install

# Évaluations du RAG (dans backend/ ; spec 005, ADR-0006)
uv run python -m tests.evaluations check             # cohérence du jeu (version, effectifs, erreurs nommées)
uv run python -m tests.evaluations run --level 1     # campagne gratuite (faux modèles, forge_test) : aussi dans check.ps1
uv run python -m tests.evaluations plan --level 2|3 [--models …] [--cap 5] [--reference 1|2]   # annonce + code de confirmation
uv run python -m tests.evaluations run --level 2|3 … --confirm <code donné par l'utilisateur>   # campagne réelle (forge_eval)
uv run python -m tests.evaluations show|review|reference|compare|cost …   # détail, relecture, référence, comparaison, coût réel
uv run python -m tests.evaluations clean [--cache]   # vide forge_eval (et le cache des lectures et vecteurs)
uv run python -m tests.evaluations dataset publish   # publie la version du jeu (après relecture de l'utilisateur)
uv run python -m tests.evaluations export-fixtures   # réponses obéissantes pour le test de l'interface

# Frontend (dans frontend/)
pnpm dev | pnpm test | pnpm lint | pnpm build
pnpm add <pkg>                    # jamais npm ou yarn
```

## Définition de « terminé »

Une tâche est terminée seulement si :

- `.\scripts\check.ps1` passe (ruff, mypy, pytest, oxlint, tsc, vitest) ;
- chaque critère d'acceptation couvert a au moins un test qui le prouve ;
- la case est cochée dans `tasks.md` ;
- la doc impactée est à jour (`architecture.md`, ADR, CLAUDE.md de la couche).

Ne déclare jamais une tâche terminée sans avoir lancé les vérifications. Si l'une échoue, dis-le avec la sortie.

## Conventions transverses

- **Langue** : specs, docs et échanges en français. Code, identifiants, commentaires et messages de commit en anglais.
- **Commits** : Conventional Commits avec la référence de la spec, par exemple `feat(agents): add web search tool [spec-003]`. Un commit par tâche ou par phase. Ne commite que sur demande de l'utilisateur.
- **Branches** : `feat/NNN-slug` par spec.
- **Contrat API** : les schémas Pydantic (`backend/app/schemas/`) font foi. Les types TS (`frontend/src/lib/api.ts`) les reflètent. Toute modification de l'un impose la mise à jour de l'autre dans la même tâche.
- **Secrets** : uniquement dans `.env`, qui n'est pas versionné. Ajoute toute nouvelle variable à `.env.example`.
- **Sécurité multi-organisations** (constitution X à XII, ADR-0003) : toute route déclare une permission (`require("perm")`), jamais un test de rôle ; toute table d'organisation porte `organization_id` avec RLS forcé dans la même migration ; une ressource d'une autre organisation répond comme une ressource inexistante. Détails dans [backend/CLAUDE.md](backend/CLAUDE.md).
- **LLM** (spec 003, ADR-0004) : un modèle se construit toujours via `app.core.llm.get_chat_model(entry, settings)`, à partir d'une entrée du catalogue (`app/core/llm/catalog.py` : Claude, Gemini, OpenAI, local Ollama). Seul `app/core/llm/` importe les paquets des fournisseurs. Ajouter un modèle = une entrée de catalogue, jamais supprimée ensuite (`retired=True`). Le modèle d'une exécution est choisi par `model_gateway.decide()` selon les règles de l'organisation. `LLM_MODEL` est l'identifiant d'une entrée du catalogue, le défaut de la plateforme (`anthropic:claude-opus-5-5`), et `LLM_EFFORT` règle l'effort des modèles Claude. Avec Claude Opus 5.5, ne passe pas `temperature`, `budget_tokens`, `thinking: disabled` ni un `tool_choice` forcé (`any` ou `tool`) : l'API les rejette en 400. Pour une sortie structurée, utilise `response_format` ou des outils en `auto`.
- **Bases de connaissances** (spec 004, ADR-0005) :
  - **Permissions de base** : une route d'une base déclare `require_kb("kb:read" | "kb:write" | "kb:manage")` (rôles de base Propriétaire de base, Éditeur, Lecteur, nommés seulement dans `app/core/authz.py`) ; une route à plusieurs bases vérifie chacune par `knowledge_bases.require_readable`. L'admin d'organisation gère sans lire : `knowledge_bases:administer` ne donne jamais la lecture d'une base dont on n'est pas membre. Une base invisible ou d'une autre organisation répond 404, identique à une base inexistante.
  - **Filtrage avant le modèle** : la recherche filtre l'appartenance aux bases **dans la requête SQL**, avant tout passage donné au modèle ; `decide()` reçoit la confidentialité calculée sur les seuls niveaux des bases lisibles ; l'agent `rag` n'a aucun outil et traite tout texte de document comme une donnée délimitée.
  - **Texte brut** : l'interface affiche réponses, passages et noms en texte React, jamais en HTML, jamais en image ni en lien construits depuis le serveur. Aucun journal ne contient de nom de document, de passage, de question ni de réponse.
  - **Modèles locaux** : seul le service d'embeddings charge bge-m3 ; l'API et le worker n'importent jamais `torch` ni `sentence_transformers`. Les tests injectent `FakeReader` et `FakeEmbedder`. Aucun téléchargement de modèle sans l'accord de l'utilisateur.
- **Connecteur Drive** (spec 006, ADR-0007) :
  - **Un seul paquet** : seul `backend/app/drive/` parle à Google Drive (la connexion à Forge reste dans `app/auth/google.py`). Aucun appel à Google pendant une transaction.
  - **Intersection** : un document Drive exige les droits sur la base **et** les droits Drive : filtre dans la requête SQL, puis vérification en direct avec le jeton de **la personne qui lit**, jamais celui du titulaire du dossier. Refus, erreur, retard ou doute excluent. Tout nouveau chemin de lecture passe par `app/services/drive_access.py`.
  - **Non-révélation** : rien ne dit à une personne qu'un document est exclu pour elle, et aucune vue d'organisation (journal compris) ne montre la connexion Drive de quelqu'un.
  - **Vrai Google** : les tests utilisent le faux Google et le faux Drive. Aucun test `live` Drive sans l'accord de l'utilisateur pour ce lancement ; Claude ne fait aucune action dans la console Google, ni sur les comptes, ni dans `.env`.
- **Recherche hybride** (spec 007, ADR-0008) : le sens et les mots exacts partent du même ensemble de passages admissibles. Les accès Drive des fichiers candidats sont vérifiés avec la connexion de la personne avant la fusion finale. La question est passée comme texte paramétré. Le rattrapage de la migration 0008 tourne par lots dans le worker, après le contenu et Drive. Son état est réservé à l'opérateur via la commande `search_backfill status`.
- **Évaluations du RAG** (spec 005, ADR-0006) : un outil de test (`backend/tests/evaluations/`), jamais une fonction de la plateforme (aucune route, table, écran ni dépendance).
  - **Niveaux** : le niveau 1 (faux modèles, sans réseau) tourne dans `check.ps1`. Les niveaux 2 (vrais lecteur et bge-m3) et 3 (vrais modèles de conversation, payant) ne sont **jamais** lancés par `pytest`, par `check.ps1` ni de la propre initiative de l'agent ; ils tournent sur la base dédiée `forge_eval`, jamais sur `forge`.
  - **Accord** : `plan` affiche l'annonce (questions, modèles, durée, mémoire, coût, plafond) et un code de confirmation. **L'agent ne fournit jamais lui-même ce code** : il montre l'annonce entière et attend que l'utilisateur transmette le code dans son propre message, campagne par campagne. Une clé de fournisseur configurée ne vaut jamais accord.
  - **Poste** : au moins 4 Gio libres avant une indexation réelle ; aucun modèle Ollama chargé pendant l'indexation ; plafond de 5 $ par campagne, sauf plafond fixé par l'utilisateur.
  - **Rapports** : le résumé (sans aucun texte de passage, de question ni de réponse) est versionné dans `backend/tests/evaluations/reports/` ; le détail reste dans `data/evaluations/`, jamais versionné.
