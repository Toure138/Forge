# Commandes de Forge

Les règles essentielles sont dans `CLAUDE.md`, à la racine.

## Commandes

```powershell
.\scripts\dev.ps1                 # base Docker + rôles + migrations + 4 fenêtres : backend :8000, frontend :5173, service d'embeddings, worker
.\scripts\check.ps1               # TOUTES les vérifications (exige Docker ; une fois, à la fin de la spec)
.\scripts\check.ps1 -Phase -Tests api/test_x.py,services   # à la demande : tests de sécurité + ceux nommés (sous backend/tests), et tout le frontend
.\scripts\check.ps1 -OneByOne    # les mêmes, tests backend l'un après l'autre : plus lent, moins de mémoire
.\scripts\demo.ps1                # démonstration : cinq parcours dans un vrai navigateur, données fictives (-Open : seulement ouvrir Forge)
.\scripts\db-reset.ps1            # détruit et recrée la base locale (confirmation)
docker compose up -d db           # base Postgres seule
docker compose --profile local-llm up -d ollama   # modèle local optionnel (voir README ; jamais chargé pendant une indexation)

# Backend (dans backend/)
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory   # --loop obligatoire sous Windows
uv run python -m app.ingestion.embedding_service   # service d'embeddings : seul processus qui charge bge-m3
uv run python -m app.ingestion.worker              # worker d'ingestion (rôle forge_worker) ; à garder allumé : il termine aussi les workflows sans réponse après 24 h, les accès de support échus, et ceux qu'un arrêt du serveur a coupés
uv run python -m app.ingestion.search_backfill status  # avancement du rattrapage des mots exacts (rôle forge_worker)
uv run python -m app.ingestion.context_refresh status|enqueue --organization <id> [--limit N]  # reprise des vecteurs vers EMBEDDING_INPUT_POLICY (rôle forge_worker)
uv run python -m app.ingestion.local_models check  # modèles locaux (data/models/) ; `download` : ≈ 2,9 Go, accord de l'utilisateur
uv run alembic upgrade head       # migrations
uv run pytest                     # tests unitaires et d'API (faux modèles, FakeReader, FakeEmbedder, faux Google, base Docker, gratuits)
$env:RUN_INFRA=1; uv run pytest -m infra   # tests d'infrastructure (Docker réel, projet séparé)
$env:RUN_MODELS=1; uv run pytest -m models # vrais Docling, OCR et bge-m3 (minutes, Go de RAM, aucun modèle Ollama chargé ; accord de l'utilisateur)
$env:RUN_LIVE=1; uv run pytest -m live     # tests contre les vrais fournisseurs configurés (payants ; RUN_MODELS=1 aussi pour tests/live/test_rag_live.py)
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py   # vrai Google Drive, guidé (README ; accord de l'utilisateur)
$env:RUN_LIVE=1; $env:RUN_EXPORT_TRIAL=1; uv run pytest -m live -s tests/live/test_result_export_live.py   # envoi réel d'un résultat fictif vers Google Docs et Sheets, guidé : compte Google de test, accord de l'utilisateur (voir plus bas)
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

# Banc d'essai des missions (dans backend/ ; spec 032)
uv run python -m tests.missions check                # le jeu est cohérent et publié
uv run python -m tests.missions run --free           # toute la chaîne, faux modèles, forge_test : gratuit
uv run python -m tests.missions plan --part tuning|measured [--modes alone,question,analyst,witness,graph,graph-one-by-one,graph-unverified,graph-plain,replayed] [--budget equal|capped] [--completes <campagne>]
uv run python -m tests.missions run --real … --confirm <code donné par l'utilisateur>   # campagne réelle (forge_eval)
uv run python -m tests.missions report <campagne> [<campagne> …]   # comparaison et décision face au témoin
uv run python -m tests.missions plan --modes single-balanced,single-strong,automatic[,automatic-cache,automatic-shares] [--model …] [--fast …] [--strong …]   # spec 038 : un modèle, deux rangs, le choix automatique
uv run python -m tests.missions requests plan|run [--model …] [--confirm <code>]        # 60 demandes dont le mode ou l'action est connu
uv run python -m tests.missions conversations plan|run [--model …] [--tokens N] [--confirm <code>]   # 5 longues conversations, avec et sans résumé
uv run python -m tests.missions show|review <campagne> <mission> <mode> <série> …   # réponse gardée, verdict d'une personne

# Frontend (dans frontend/)
pnpm dev | pnpm test | pnpm lint | pnpm build
pnpm add <pkg>                    # jamais npm ou yarn
pnpm build:extension              # extension du copilote (spec 042) dans dist-extension/
node src/extension/runReadPage.mjs   # lecteur de page contrôlé dans un vrai Chrome, pages fictives, sans réseau
node src/extension/runHands.mjs      # gestes du copilote (spec 043) contrôlés de même, pages piégées comprises
```

## Extension du copilote

Spec 042. Pour Chrome ou Edge, sur son propre poste :

1. `pnpm build:extension` dans `frontend/` (pour un autre Forge que `http://localhost:5173` : `$env:FORGE_ORIGIN = 'https://…'` avant).
2. `chrome://extensions` (ou `edge://extensions`), « Mode développeur », « Charger l'extension non empaquetée », dossier `frontend/dist-extension`.
3. Forge → « Organisation » : ouvrir le copilote, fermé par défaut. Puis « Mes navigateurs » → « Relier ce navigateur ».
4. Sur une page, clic sur l'icône de Forge. Chaque question coûte un appel au modèle choisi.
5. Pour agir (spec 043) : « Organisation » → « Agir sur les pages » et la liste des sites, puis relier de nouveau le navigateur en cochant « Il pourra aussi agir sur les pages ». « Agir sur la page » coûte un ou deux appels.

Après une nouvelle construction, cliquer la flèche de rechargement de l'extension. Son identifiant vient de la clé publique du manifeste : il ne change pas. L'extension n'est publiée dans aucun magasin.

## Fichiers joints

Spec 017. Le worker et le service d'embeddings doivent tourner : sinon un fichier joint reste « En attente ». Limites, à régler dans `.env` (voir `.env.example`), sans dépasser celles de la plateforme : `ATTACHMENT_MAX_FILE_BYTES` (20 Mo), `ATTACHMENT_MAX_PER_CONVERSATION` (10), `ATTACHMENT_PERSONAL_QUOTA_BYTES` (1 Go), `ATTACHMENT_READ_MAX_PAGES` (200), `ATTACHMENT_READ_TIMEOUT_SECONDS` (600).

Spec 047 : un fichier avec du texte est lu pendant son dépôt, sans worker ni service d'embeddings (`ATTACHMENT_IMMEDIATE_SECONDS`, `ATTACHMENT_KEPT_DAYS`). Le worker ne sert plus qu'aux images et aux scans, et à effacer ce qui est échu.

## Aperçus des images et des PDF

Spec 028. Le worker les fait après chaque lecture. Pour les documents lus avant la 028, une fois par organisation, le worker démarré :

```powershell
uv run python -m app.ingestion.preview_backfill enqueue --organization <id>   # --limit N pour commencer petit
uv run python -m app.ingestion.preview_backfill status --organization <id>
```

La commande peut se relancer : un document déjà fait, ou impossible à montrer, n'est pas repris. Limites, à baisser seulement, dans `.env` (voir `.env.example`) : `PREVIEW_PAGE_MAX_SIDE` (1 600), `PREVIEW_THUMBNAIL_MAX_SIDE` (320), `PREVIEW_MAX_BYTES` (1 Mo), `PREVIEW_DOCUMENT_MAX_BYTES` (100 Mo), `PREVIEW_MAX_SOURCE_PIXELS` (100 millions), `PREVIEW_TIMEOUT_SECONDS` (120).

## Essai réel de l'envoi vers Google

Spec 022, AC-16. Il crée deux fichiers (un Doc et un Sheet) dans le Drive d'un **compte Google de test**, à partir d'un résultat fictif. Il ne se lance **jamais sans l'accord de l'utilisateur pour ce lancement** : ni `pytest`, ni `check.ps1`, ni `pytest -m live` seul ne le démarrent (il faut `RUN_LIVE=1` **et** `RUN_EXPORT_TRIAL=1`). Il ne conditionne pas la clôture de la spec (Q9). Aucun modèle n'est appelé, rien n'est payé.

**Préparer** : la même console Google que pour le test réel de Drive (README, « Test avec le vrai Google ») : l'URI de redirection `http://localhost:<LIVE_DRIVE_RELAY_PORT>/callback` (8765 par défaut), le compte de test déclaré comme utilisateur de test du projet ; dans le `.env` de la racine, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` et `LIVE_DRIVE_ACCOUNT_A` (le compte de test). Sans eux, l'essai est sauté. Docker démarré, aucun autre `pytest` en cours, une fenêtre de navigation privée connectée au compte de test.

**Lancer**, depuis `backend/` :

```powershell
$env:RUN_LIVE=1; $env:RUN_EXPORT_TRIAL=1; uv run pytest -m live -s tests/live/test_result_export_live.py
```

Il est guidé (`-s`) : il donne des adresses locales à ouvrir (connexion à Forge, autorisation d'envoi limitée aux fichiers créés par Forge, puis chaque fichier créé), sans jamais afficher de jeton ni l'adresse d'un fichier. Il vérifie que Forge ne demande que l'identité et `drive.file`, que chaque envoi répond par un lien vers `docs.google.com`, et que tu as ouvert chaque fichier ; à toi de dire si le contenu est le bon (titres, liste, lien en texte et tableau dans le Doc ; un onglet « Tableau 1 », nombres et `=1+1` en texte dans le Sheet). À la fin, l'autorisation d'envoi est retirée (révoquée chez Google) et `forge_test` a été vidée au début ; **les deux fichiers restent dans le Drive du compte de test** : supprime-les après vérification.

Un second essai, dans le même fichier, vérifie le point I1 de la revue : `test_removing_one_leaves_the_other_at_google`. Il connecte le Drive en lecture et autorise l'envoi, retire l'autorisation d'envoi puis lit le Drive, et fait l'inverse en retirant la connexion Drive puis en envoyant un Doc. Il attend 60 s avant chaque contrôle. S'il échoue avec le message « Google a retiré tout l'accord du client OAuth », l'ADR-0018 est à rouvrir avant la mise en service. Un Doc « Essai Forge 022 (document) » reste dans le Drive du compte de test.


### Essai Gmail réel (spec 023)

À lancer uniquement avec l’accord explicite de l’utilisateur, pour cet essai. Activer l’API Gmail dans la console Google, déclarer la permission Gmail en lecture seule et le compte de test, puis préparer un courriel fictif comportant le mot ForgeMailTrial. L’URI de retour locale et les variables sont celles de l’essai Drive.

```powershell
$env:RUN_LIVE=1; $env:RUN_MAIL_TRIAL=1; uv run pytest -m live -s tests/live/test_mail_live.py
```

L’essai demande l’accord Gmail, lance un workflow de test sur sept jours, valide un seul courriel, vérifie le résultat et relit sa source, puis retire l’autorisation. Préparer le mot ForgeMailTrial dans l’objet du courriel et vérifier manuellement que son état non lu est inchangé. Le modèle est factice et aucun modèle payant n’est appelé. Il ne conditionne pas la clôture de la spec.

## Configuration MCP (spec 024)

L'exploitant renseigne `MCP_ALLOWED_HOSTS` (liste JSON de noms DNS exacts en minuscules) après vérification de chaque serveur. Exemple de forme : `MCP_ALLOWED_HOSTS=["tools.example.com"]`. La liste est vide par défaut. Une clé `DRIVE_TOKEN_ENCRYPTION_KEY` Fernet valide est également nécessaire. La plateforme n'autorise aucun serveur tant que ces deux conditions ne sont pas remplies. L'agent ne modifie jamais `.env` ; les essais utilisent les faux serveurs et résolveurs locaux.

### Registre MCP (spec 054)

Le worker copie le registre public, sans compte, après une première demande dans « Connecteurs ». `MCP_REGISTRY_ENABLED=false` le coupe. « Chercher sur Hugging Face » envoie les mots tapés à ce site ; `MCP_DISCOVERY_ENABLED=false` la coupe. Permettre un serveur trouvé là reste le choix de l'exploitant : ajouter son hôte à `MCP_ALLOWED_HOSTS`, puis redémarrer.

### Essai MCP public (spec 024)

Après accord explicite pour cet essai, choisir un serveur HTTPS public de démonstration et ajouter son
hôte à la liste de plateforme `MCP_ALLOWED_HOSTS`. Choisir un outil de lecture sans effet de bord
et un outil d'action qui sera refusé. Préparer uniquement des paramètres fictifs au format JSON.
Dans le terminal de test, renseigner `MCP_TRIAL_URL`, `MCP_TRIAL_READ`, `MCP_TRIAL_ACTION`,
`MCP_TRIAL_READ_ARGS` et `MCP_TRIAL_ACTION_ARGS`. Le modèle reste factice ; seule la lecture MCP
part vers le serveur. Dans une base `forge_test` :

```powershell
$env:RUN_LIVE = "1"
$env:RUN_MCP_TRIAL = "1"
uv run pytest tests/live/test_tool_server_live.py
Remove-Item Env:RUN_MCP_TRIAL
Remove-Item Env:RUN_LIVE
```

Ne pas lancer cet essai sans accord. Il n'est pas nécessaire à la clôture de la spec 024.

### Conservation des conversations (014)

CONVERSATION_RETENTION_DAYS vaut 365 par défaut (30 à 730). Le worker devra tourner pour exécuter
la purge horaire (raccordement prévu à la phase d'écriture). Les tests ne manipulent que forge_test.
