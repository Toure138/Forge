# Commandes de Forge

Les règles essentielles sont dans `CLAUDE.md`, à la racine.

## Commandes

```powershell
.\scripts\dev.ps1                 # base Docker + rôles + migrations + 4 fenêtres : backend :8000, frontend :5173, service d'embeddings, worker
.\scripts\check.ps1               # TOUTES les vérifications (exige Docker ; une fois, à la fin de la spec)
.\scripts\check.ps1 -Phase -Tests api/test_x.py,services   # à la demande : tests de sécurité + ceux nommés (sous backend/tests), et tout le frontend
.\scripts\check.ps1 -OneByOne    # les mêmes, tests backend l'un après l'autre : plus lent, moins de mémoire
.\scripts\db-reset.ps1            # détruit et recrée la base locale (confirmation)
docker compose up -d db           # base Postgres seule
docker compose --profile local-llm up -d ollama   # modèle local optionnel (voir README ; jamais chargé pendant une indexation)

# Backend (dans backend/)
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory   # --loop obligatoire sous Windows
uv run python -m app.ingestion.embedding_service   # service d'embeddings : seul processus qui charge bge-m3
uv run python -m app.ingestion.worker              # worker d'ingestion (rôle forge_worker) ; à garder allumé : il termine aussi les workflows sans réponse après 24 h, et ceux qu'un arrêt du serveur a coupés
uv run python -m app.ingestion.search_backfill status  # avancement du rattrapage des mots exacts (rôle forge_worker)
uv run python -m app.ingestion.context_refresh status|enqueue --organization <id> [--limit N]  # reprise des vecteurs vers EMBEDDING_INPUT_POLICY (rôle forge_worker)
uv run python -m app.ingestion.local_models check  # modèles locaux (data/models/) ; `download` : ≈ 2,9 Go, accord de l'utilisateur
uv run alembic upgrade head       # migrations
uv run pytest                     # tests unitaires et d'API (faux modèles, FakeReader, FakeEmbedder, faux Google, base Docker, gratuits)
$env:RUN_INFRA=1; uv run pytest -m infra   # tests d'infrastructure (Docker réel, projet séparé)
$env:RUN_MODELS=1; uv run pytest -m models # vrais Docling, OCR et bge-m3 (minutes, Go de RAM, aucun modèle Ollama chargé ; accord de l'utilisateur)
$env:RUN_LIVE=1; uv run pytest -m live     # tests contre les vrais fournisseurs configurés (payants ; RUN_MODELS=1 aussi pour tests/live/test_rag_live.py)
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py   # vrai Google Drive, guidé (README ; accord de l'utilisateur)
$env:RUN_LIVE=1; $env:RUN_EXAMPLES_TRIAL=1; uv run pytest -s tests/live/test_workflow_examples_live.py   # essai des cinq exemples de workflows avec Gemini : payant, 8,14 $ au plus, accord de l'utilisateur ; textes dans data/workflow-examples/, un exemple qui a déjà son fichier n'est pas rejoué
$env:RUN_LIVE=1; $env:RUN_PROPOSAL_TRIAL=1; uv run pytest -s tests/live/test_workflow_proposals_live.py   # essai de dix besoins avec Gemini : payant, 3 $ au plus, nouvel accord de l'utilisateur à chaque fois ; textes dans data/workflow-proposals/, un besoin qui a déjà son fichier n'est pas renvoyé
uv run ruff format . ; uv run ruff check --fix . ; uv run mypy
$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev   # LangGraph Studio, sans statistique ni appel à pypi.org
uv add <pkg>                      # jamais pip install

# Évaluations du RAG (dans backend/ ; spec 005, ADR-0006)
uv run python -m tests.evaluations check             # cohérence du jeu (version, effectifs, erreurs nommées)
uv run python -m tests.evaluations run --level 1     # campagne gratuite (faux modèles, forge_test) : aussi dans check.ps1
uv run python -m tests.evaluations plan --level 2|3 [--models …] [--cap 5] [--reference 1|2]   # annonce + code de confirmation
uv run python -m tests.evaluations run --level 2|3 … --confirm <code donné par l'utilisateur>   # campagne réelle (forge_eval)
uv run python -m tests.evaluations show|review|reference|compare|cost …   # détail, relecture, référence, comparaison, coût réel
uv run python -m tests.evaluations claims <campagne>  # spec 008 : affirmations à relire, sans le verdict du juge
uv run python -m tests.evaluations review-claim <campagne> <affirmation> juste|faux
uv run python -m tests.evaluations clean [--cache]   # vide forge_eval (et le cache des lectures et vecteurs)
uv run python -m tests.evaluations dataset publish   # publie la version du jeu (après relecture de l'utilisateur)
uv run python -m tests.evaluations export-fixtures   # réponses obéissantes pour le test de l'interface

# Frontend (dans frontend/)
pnpm dev | pnpm test | pnpm lint | pnpm build
pnpm add <pkg>                    # jamais npm ou yarn
```
