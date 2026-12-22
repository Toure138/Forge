# Backend : conventions

Python 3.12 · FastAPI · LangGraph · deepagents · langchain-anthropic, -google-genai, -openai, -ollama · Docling · sentence-transformers (service d'embeddings seulement) · pgvector · uv. Toutes les commandes se lancent depuis `backend/`.

## Structure
```
app/
├── main.py                create_app(models, *, settings, catalog, http_transport, clock, store, embedder) : factory, lifespan
│                          (LLM_MODEL validé, masquage des clés, purge du transit des dépôts, moteur, client httpx, fournisseur Google,
│                          AgentRegistry), routers /api ; production : OriginalStore.from_settings, EmbeddingClient(settings)
├── core/config.py         Settings (pydantic-settings, lit ../.env) ; clés en SecretStr (EMBEDDING_SERVICE_KEY comprise, ≥ 32 car.) ;
│                          refuse COOKIE_SECURE=false en prod ; EMBEDDING_SERVICE_HOST : IPv4 de boucle locale seulement
├── core/llm/              catalog.py (ModelEntry, PLATFORM_CATALOG, model_status), factory.py (get_chat_model(entry, settings) :
│                          SEUL constructeur de modèle, SEUL import des paquets de fournisseurs), errors.py (classify_provider_error)
├── core/authz.py          rôles → permissions (SEUL endroit où les rôles sont nommés), require(perm), require_authenticated(perm),
│                          PUBLIC_ROUTES ; spec 004 : KnowledgeBaseRole, KB_ROLE_PERMISSIONS, KB_CREATOR_ROLE, kb_access,
│                          require_kb(perm, administer=…) (porte des bases), can_manage_kb_member
├── core/clock.py          Clock (Protocol) + SystemClock : toute décision temporelle passe par l'horloge injectée
├── core/errors.py         ApiError(status, code, message, *, existing_document=None) → {code, message[, existing_document]}
├── core/security_log.py   security_event() (journal plateforme `forge.security`, champs fermés), RedactQueryFilter,
│                          SecretRedactionFilter (toute valeur SecretStr → [redacted] sur forge.agents et forge.security)
├── core/aio.py            selector_loop_factory (psycopg async sous Windows)
├── auth/                  provider.py (IdentityProvider), google.py (OIDC : code + PKCE + state + nonce),
│                          sessions.py (login_requests, sessions hachées), users.py (upsert par google_sub),
│                          dependencies.py (CurrentSessionDep : cookie → session → CSRF → set_user)
├── db/                    engine.py, tables.py (Table Core, Vector(1024)), context.py (RequestDb : une transaction par requête,
│                          set_user / set_organization, record_denial, commit_and_raise,
│                          release : valider et rendre la connexion avant une longue attente ; alias RequestDbDep ;
│                          organization_transaction : transaction courte hors requête, pour le journal d'usage)
├── services/              organizations, memberships (invariant « au moins un Propriétaire », FOR UPDATE ; départ et passage
│                          Invité → knowledge_bases.revoke_all_memberships), invitations, audit,
│                          conversations (find / create avec model_id et bases, history, append_exchange, open_citation,
│                          checkpoint_key), model_gateway (read_rules, update_rules, usable_models, decide (…, confidential),
│                          not_permitted_for_confidential, record_run, RagRunUsage),
│                          knowledge_bases (bases, membres, invariant « au moins un Propriétaire de base », require_readable,
│                          readable_now, confidential_scope, vue de gestion), documents (dépôt en flux, liste, original, suppression),
│                          file_checks (signatures, texte, noms), zip_directory, storage (OriginalStore, journal forge.storage),
│                          search (recherche filtrée dans le SQL, still_citable, embed_question, journal forge.search)
├── drive/                 spec 006, SEUL accès à Google Drive : oauth.py, tokens.py (TokenCipher, AccessTokens), client.py
│                          (DriveClient), transport.py (GoogleOnlyTransport), log.py (forge.drive, champs fermés)
├── ingestion/             worker.py (python -m app.ingestion.worker, rôle forge_worker), jobs.py (réservation, bail, écriture
│                          tout ou rien), reader.py (DocumentReader, ParsedDocument, ReadError), reader_process.py (enfant spawn),
│                          docling_reader.py, archive_limits.py, sentences.py, chunker.py, embedder.py (Embedder, TokenCounter,
│                          SentenceTransformerEmbedder, model_dir), embedding_service.py (service, EmbeddingClient,
│                          python -m app.ingestion.embedding_service), local_models.py (download / check)
├── agents/registry.py     AGENTS {name: AgentSpec(…, uses_knowledge_bases, persistence)} + AgentRegistry (fabrique de modèles,
│                          cache par modèle et par (agent, modèle) ; graphes compilés SANS checkpointer)
├── agents/checkpoints.py  conversation_checkpointer(settings, organization_id, user_id) : AsyncPostgresSaver d'une exécution
├── agents/studio.py       graphes exposés à LangGraph Studio (modèle par défaut de la plateforme) : assistant_graph, rag_graph
├── agents/assistant/      graph.py (NAME, DESCRIPTION, REQUIRED_CAPABILITIES, build) · prompts.py · tools.py
├── agents/rag/            graph.py (StateGraph fixe, sans outil) · prompts.py (RAG_PROMPT_VERSION) · citations.py (pur) ·
│                          context.py (RagContext, RetrievalError)
├── api/dependencies.py    ClockDep, CatalogDep, SettingsDep, StoreDep, EmbedderDep
├── api/routes/            health, auth, organizations, members, invitations, audit, models (règles de l'organisation),
│                          agents (modèles utilisables, invoke + stream SSE), conversations (ouvrir une citation),
│                          knowledge_bases, documents, search (inclus AVANT knowledge_bases dans main.py)
└── schemas/               modèles Pydantic = contrat API (miroir : frontend/src/lib/api.ts) ; models.py : catalogue, règles, ModelRef ;
                           knowledge_bases.py, documents.py, search.py (Citation, CitationView), agents.py (RagResult, RagFinal)
migrations/                Alembic (env.py synchrone, rôle forge_owner) : 0001 tables, 0002 RLS + droits + SECURITY DEFINER,
                           0003 règles de modèles (organizations) et conversations.model_id, 0004 bases, membres, documents,
                           ingestion_jobs, chunks, confidential_model_ids, app_claim_ingestion_job, 0005 conversation_knowledge_bases,
                           conversation_messages, checkpoints / checkpoint_blobs / checkpoint_writes, 0006 tables Drive et
                           app_claim_drive_mount, 0007 rôles des titulaires lus par le worker
tests/
├── conftest.py            fixtures pg_owner / pg_app / pg_worker, migrated_db, clean_db, clock, fake_google, world, kb_world,
│                          member_client(*replies), make_client(*replies) (anonyme), settings_for_tests (TEST_KEYS, les quatre
│                          fournisseurs configurés), create_test_app(…, store, embedder), create_test_worker_engine ;
│                          garde réseau autouse ; marqueurs à la demande (OPT_IN_MARKERS)
├── factories.py           monde de test Acme / Globex, bases et documents (voir plus bas)
├── fakes/                 clock.py (FakeClock), google.py (faux Google), catalog.py (TEST_CATALOG, TEST_CATALOG_V2, retired(),
│                          TEST_KEYS), models.py (FakeModels, fake_models), provider_server.py (FakeProviderServer) ;
│                          spec 004 : embedder.py (FakeEmbedder), reader.py (FakeReader, comportements de l'enfant),
│                          files.py (petits fichiers valides de chaque format), zips.py (archives forgées), encrypted_pdf.py
├── route_requests.py      inventaire des routes (iter_route_contexts) et requêtes minimales : balayages 401 / CSRF / permission
├── corpus/                corpus fictif recensé (INVENTORY.md, generate_corpus.py) : tests models et live
├── llm/                   catalogue, construction, réglages refusés dans la requête émise, classement des erreurs
├── db/                    isolation (fuite entre organisations, par l'API et par le worker), rôles, migrations, SECURITY DEFINER
├── ingestion/             worker, enfant, file, découpage, service d'embeddings ; conftest.py : run_worker_until_idle,
│                          worker_session, worker_in_background, wait_until
├── agents/                graphe RAG, prompt, citations
├── auth/ · api/ · services/
├── models/                @pytest.mark.models : vrais Docling, OCR et bge-m3 (test_local_models.py), RUN_MODELS=1
├── infra/                 @pytest.mark.infra posé test par test : Docker réel (projet compose forge-smoke), RUN_INFRA=1 ;
│                          les lectures statiques de dev.ps1 n'ont pas de marqueur
├── live/                  @pytest.mark.live : vrais fournisseurs (test_models_live.py, test_rag_live.py), RUN_LIVE=1
└── evaluations/           outil d'évaluation du RAG (spec 005, ADR-0006) : voir « Évaluations du RAG » plus bas
```

## Tester un agent sans LLM
```python
from langchain_core.messages import AIMessage

def test_agent_calls_tool(member_client):
    call = AIMessage(content="", tool_calls=[{"name": "my_tool", "args": {"x": 1}, "id": "c1"}])
    client = member_client(call, "Réponse finale")  # réponses successives du modèle
    res = client.post("/api/agents/<nom>/invoke", json={"message": "..."})
    assert res.json()["output"] == "Réponse finale"
```
Le faux modèle renvoie les messages scriptés dans l'ordre. Prévois une réponse par tour de modèle, sous-agents compris.
Les routes d'agents exigent `agents:use` dans l'organisation active (spec 001) : `member_client(*replies)` est Carole, Membre d'Acme, connectée (fixture `world`) ; pour une autre personne, `world.client_as(person, org, replies=[...])`. `make_client(*replies)` reste anonyme (santé seulement).
Par modèle : `models = FakeModels(by_model={"google_genai:gemini-test": [...], "openai:gpt-test": ModelConnectionError(...)})`, puis `world.client_as(person, org, models=models)` ; `models.calls` liste les identifiants appelés, tour par tour, `models.built` les modèles construits et `models.received` les messages reçus. Une application de test utilise `TEST_CATALOG` (quatre fournisseurs, une entrée retirée, une entrée sans outils) ; `catalog=TEST_CATALOG_V2` ou `retired(TEST_CATALOG, id)` pour un autre catalogue, `settings={"google_api_key": None}` pour un fournisseur non configuré.

Agent `rag` : une conversation démarre avec `knowledge_base_ids` (1 à 10 bases lisibles), sur un monde `kb_world` dont les documents sont indexés par `world.indexed_document(...)`. Le faux modèle reçoit les passages dans `<documents>` et doit citer leur identifiant court (`[a1b2c3d4]`, `citations.short_id`) pour qu'une citation soit gardée.

## Modèles (spec 003, ADR-0004)
- **Un seul chemin** : `get_chat_model(entry, settings)` construit tous les modèles ; `langchain_anthropic`, `langchain_google_genai`, `langchain_openai`, `langchain_ollama` (et leurs SDK) ne s'importent que sous `app/core/llm/` ; `init_chat_model` est interdit. `tests/test_single_model_path.py` le vérifie, et vérifie que `decide()` n'est appelée que par `routes/agents.py`.
- **Ajouter un modèle** = une entrée `ModelEntry` dans `catalog.py` (identifiant `"<fournisseur>:<modèle>"`, capacités, contexte, prix (`pricing` : `per_token` avec un `cost` relevé sur la page officielle et daté, `unconfirmed` sans aucun chiffre tant qu'il ne l'est pas, `platform` pour le modèle local), destination, réglages refusés). Une entrée n'est **jamais supprimée** : `retired=True` (`test_no_shipped_model_id_was_removed`). Une capacité ne se déclare que prouvée par un test `live` (`qwen3:1.7b` n'a pas `tools`).
- **`LLM_MODEL`** est l'identifiant d'une entrée du catalogue (défaut de la plateforme) ; un identifiant inconnu ou retiré fait échouer le démarrage. `LLM_EFFORT` ne vaut que pour Claude.
- **`decide()` avant toute exécution** : agent connu → `read_rules` → conversation existante → `decide` → refus (`db.record_denial(action="agent.run", …)`) ou création de la conversation → `release()` → `registry.get(name, entry)`. Aucun repli sur un autre modèle. Pour `rag` (spec 004), la route lit d'abord les bases (`require_readable`), passe `confidential=knowledge_bases.confidential_scope(bases)` (les seuls niveaux, jamais un contenu), rend la connexion, fait calculer le vecteur de la question, **puis** crée la conversation dans une transaction courte.
- **Confidentialité** : `organizations.confidential_model_ids` ⊂ `allowed_model_ids`. Le corps de `PUT /organization/models` fait foi (`confidential_model_ids` obligatoire) ; la règle « modèles dont les données restent sur la plateforme » ne s'applique qu'à la création d'une organisation et à la migration 0004. Règles incohérentes → 422 `invalid_model_rules`.
- Réglages refusés (Opus 5.5 : `temperature`, `budget_tokens`, `thinking: disabled`, `tool_choice` forcé) : jamais posés. `tests/llm/test_request_settings.py` les cherche dans le corps réellement émis vers `FakeProviderServer` (`refused_setting_present`).
- Tests `live` (payants) : `$env:RUN_LIVE=1; uv run pytest -m live tests/live/test_models_live.py`, un cas par entrée disponible, sauté si son fournisseur n'est pas configuré (clés lues dans `.env`). RAG : `$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live tests/live/test_rag_live.py` (AC-76 n'exige que `live` ; AC-89 et AC-90 portent `live` **et** `models`).
- Modèle local : `docker compose --profile local-llm up -d ollama`, `docker compose exec ollama ollama pull qwen3:1.7b`, puis `OLLAMA_BASE_URL` (voir le README pour le port sous Windows).

## Bases de connaissances (spec 004)
- **Porte unique** : toute route d'**une** base déclare `require_kb("kb:read" | "kb:write" | "kb:manage", administer=…)`, jamais un test de rôle. Elle exige `knowledge_bases:use`, lit la base (filtre explicite + RLS), relit le rôle de base à chaque requête, puis : membre avec la permission → accès ; base absente, d'une autre organisation, ou Membre non membre → 404 `knowledge_base_not_found` (identiques) ; `administer=True` et `knowledge_bases:administer` → accès « gestion » (gérer sans lire) ; `knowledge_bases:administer` sans `administer=True` → 403 `not_a_knowledge_base_member`, journalisé `knowledge_base.access_denied` ; membre sans la permission → 403 `permission_denied`, journalisé.
- **Routes à plusieurs bases** (recherche, `rag`, `GET /agents/rag/models`) : la route déclare `knowledge_bases:use` ou `agents:use`, puis `knowledge_bases.require_readable(db, ctx, ids)` ; la première base illisible refuse **toute** la demande avec sa propre réponse, avant tout vecteur et tout modèle.
- **Actions sur les membres** : `authz.can_manage_kb_member(org_perms, kb_perms, role, is_self)` (permissions seulement) : `kb:manage` permet tout ; `knowledge_bases:administer` seul permet de désigner un Propriétaire de base ou de s'ajouter (journalisé `knowledge_base.admin_access`, `added_as_admin_at` visible de tous les membres) ; retirer quelqu'un exige `kb:manage`.
- **Rôles de base** (`owner`, `editor`, `reader`) : jamais nommés hors de `core/authz.py` et de leurs miroirs testés (`schemas/knowledge_bases.py`, `db/tables.py`).
- **Filtrage avant le modèle** : la recherche (`services/search.py`) construit en SQL l'ensemble commun au classement par le sens et au classement par les mots exacts. Elle filtre l'appartenance aux bases, l'organisation, les bases demandées, `status = 'indexed'` et le modèle d'embeddings. Les fichiers Drive confirmés alimentent la fusion finale (spec 007, ADR-0008). `still_citable` refait les vérifications avant de garder une citation.
- **Documents = données** : l'agent `rag` n'a aucun outil (`bind_tools` interdit, AC-51) ; tout texte venu d'un document (passage, nom, titres) est échappé dans `<passage …>` (`prompts.py`). Changer un texte du prompt impose de changer `RAG_PROMPT_VERSION` (empreinte figée par `tests/agents/test_rag_prompt.py`).
- **Mémoire RAG** : `conversation_messages` ne contient que questions, réponses affichées et références de citations ; une contrainte `CHECK` refuse toute autre clé. Jamais de texte de passage ni de nom de document.
- **Journaux sans contenu** : aucun nom de document, texte de passage, question ni réponse dans `audit_events`, le journal d'usage, `forge.ingestion`, `forge.embeddings`, `forge.search`, `forge.storage`, `forge.documents`, `forge.agents` ni `forge.security`. Une entrée d'audit de document ne porte que `document_id`, `knowledge_base_id`, `media_type`, `size_bytes` et une raison fermée. Un test qui journalise le prouve avec des noms et des textes reconnaissables.
- **Dépôt** : un fichier par requête, corps brut en flux, nom dans `X-File-Name` (jamais dans l'URL), original stocké sous `ORIGINALS_DIR/<organization_id>/<document_id>`. Le nom d'origine n'est qu'une colonne.

## Ingestion, service d'embeddings et modèles locaux (spec 004, ADR-0005)
- **Un seul détenteur de bge-m3** : le service d'embeddings (`uv run python -m app.ingestion.embedding_service`). L'API et le worker n'ont qu'un `EmbeddingClient` et n'importent **jamais** `torch`, `sentence_transformers`, `transformers` ni `docling` (`tests/test_single_model_path.py::test_api_and_worker_never_import_torch`, interpréteur neuf). Ces paquets ne s'importent que sous `app/ingestion/` (`test_local_models_built_only_in_ingestion`), et seulement dans une fonction (l'import d'un module ne charge rien de lourd).
- Le service n'a aucun accès à la base ; il écoute sur `EMBEDDING_SERVICE_HOST:EMBEDDING_SERVICE_PORT` (IPv4 de boucle locale, 127.0.0.1:8001), exige le défi HMAC-SHA256 mutuel sur `EMBEDDING_SERVICE_KEY` avant de lire un texte, n'échange que du JSON borné par `send_bytes` / `recv_bytes` (jamais `send` / `recv`, `authkey` ni `pickle`) et ne journalise aucun texte. Il refuse de démarrer sans clé ou sans bge-m3.
- **Worker** : `uv run python -m app.ingestion.worker` (rôle `forge_worker`, `DATABASE_WORKER_URL`, boucle selector). Il refuse de démarrer sans les modèles locaux, avertit sans `EMBEDDING_SERVICE_KEY`, ne réserve rien tant que le service ne répond pas, ne charge aucun modèle au démarrage : l'enfant de lecture (`reader_process.py`, `spawn`, garde réseau, hors ligne) démarre au premier document et s'arrête après `READER_IDLE_SECONDS`.
- **Modèles locaux** (dans `data/models/`, ignoré par git) : `uv run python -m app.ingestion.local_models download` (réseau, ≈ 2,9 Go, une fois) et `uv run python -m app.ingestion.local_models check` (lecture du disque seulement). bge-m3 et Heron à révision figée ; RapidOCR vient de ModelScope. Aucun téléchargement de modèle sans l'accord de l'utilisateur (place disque).
- `scripts/dev.ps1` lance `local_models check`, puis quatre fenêtres : API, interface, service d'embeddings, worker.
- **Rôles Postgres de la 004** : `forge_worker` (`LOGIN NOSUPERUSER NOBYPASSRLS` : documents, passages, tâches, `INSERT` dans `audit_events`) et `forge_dispatcher` (`NOLOGIN`, propriétaire de `app_claim_ingestion_job`, ne voit que `ingestion_jobs`), avec l'extension `vector`, sont créés par `infra/postgres/initdb/20-knowledge-bases.sql`, idempotent, rejoué par `dev.ps1` et `check.ps1` (`FORGE_WORKER_PASSWORD` dans `.env`).

## Windows, base de données et tests (spec 001)
- psycopg async refuse la boucle Proactor de Windows. Lancer l'API avec `uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory` (c'est ce que fait `scripts/dev.ps1`). Sans `--loop`, l'application refuse de démarrer avec un message explicite.
- `pytest` exige la base Docker (`docker compose up -d db` depuis la racine) et les rôles de la 004 (`check.ps1` rejoue le script SQL) : les tests de base échouent, ils ne sont jamais sautés.
- Tests async : le hook `pytest_asyncio_loop_factories` de `tests/conftest.py` (défini sous `win32` seulement) les fait tourner sur une boucle selector. Ne pas surcharger `event_loop_policy` (déprécié).
- Client HTTP de test : `client_for(app)` de `tests/conftest.py` (https, boucle selector) ; jamais `TestClient(app)` nu pour une app qui touche la base. Réglages de test : `settings_for_tests(**overrides)`.
- Une fixture autouse bloque toute connexion réseau hors de la boucle locale (`NetworkBlockedError`), sauf pour les tests `live`. Pour tester un vrai client LangChain, pointer `*_BASE_URL` / `OLLAMA_BASE_URL` sur un `FakeProviderServer` (le faire répondre 400, 401, 403 ou 404 : sur 429 et 5xx, les SDK réessaient et le test ralentit).
- Ne lance jamais deux `pytest` en même temps : ils partagent `forge_test` et se vident mutuellement les tables.
- Tests d'API multi-utilisateurs : fixture `world` (`tests/factories.py`, Acme : Alice Propriétaire, Bob Admin, Carole Membre, Dave Invité ; Globex : Gina Propriétaire). `world.client_as(world.bob, world.acme)` = navigateur de Bob dans Acme (une application par appel). `world.audit(org)`, `world.role_of(org, person)`, `world.execute(org, sql, ...)` lisent et écrivent en `forge_app` sous contexte. Après un `clock.advance` au-delà des durées de session : `world.renew_sessions()` puis de nouveaux `client_as`. Après une écriture du test sur `pg_app` : `pg_app.commit()`.

## Tests de la spec 004
- **`kb_world`** : le `world` plus Eve (Membre d'Acme) et les bases de référence « Contrats » (Acme : Carole Propriétaire de base, Eve Lectrice), « RH » (Acme, confidentielle : Alice) et « Ventes » (Globex : Gina). `populate()` n'est pas modifié : les tests des specs 001 et 003 gardent leur monde.
- **Aides du monde** : `world.kb(name, org, level, members={personne: rôle})` ; `world.document(kb, name, status, reason, …)` (ligne seule) ; `world.indexed_document(kb, ["texte" | Block(text, heading_path, page, …)], …)` (document `indexed` et ses passages, vecteurs de `world.embedder`) ; `world.original(document)` (original posé dans `world.store`, un `OriginalStore` dans `tmp_path`, jamais `data/`) ; `world.worker_query(org, sql, …)` / `world.worker_execute(…)` (en `forge_worker` sous contexte) ; `world.client_as(…, embedder=…)` (par défaut `world.embedder`). Fixture `pg_worker` pour une connexion `forge_worker` brute.
- **`FakeEmbedder`** (`tests/fakes/embedder.py`) : 1 024 dimensions, sac de mots haché (`blake2b`) et normé, identique d'un processus à l'autre ; `overrides` impose le vecteur d'un texte (cas « le passage le plus proche est dans une base interdite ») ; indisponible sur demande. Tous les tests, sauf `models`, l'injectent : jamais le vrai service.
- **`FakeReader`** (`tests/fakes/reader.py`) : reconnaît un fichier par le SHA-256 de son contenu et rend ce que le test a scripté (`ParsedDocument`, `ReadError`, `blocked`, `pages(n)`, `crash`, `never_ends`, `gated`, `connects`, `raises`, `probe`) ; un contenu non scripté lève `UnscriptedContent`. Pour l'enfant réel (`runner="process"`) : `"tests.fakes.reader:create_scripted"`. Fichiers d'entrée : `tests/fakes/files.py` (petits PDF, PNG, JPEG, TIFF, DOCX, PPTX, XLSX, TXT, Markdown, CSV, HTML valides, distincts par `seed`), `tests/fakes/zips.py` (archives forgées : bombes, tailles qui mentent), `tests/fakes/encrypted_pdf.py` (`pypdf`, dépendance de développement).
- **Worker de test** (`tests/ingestion/conftest.py`, fonctions importables) : `run_worker_until_idle(world, reader=…)`, `worker_session(world, reader=…)`, `worker_in_background(world, reader=…)`, `wait_until(predicate)`. Le vrai `Worker`, sur `forge_test` en `forge_worker`, horloge et magasin du monde ; aucun processus ne survit au test.
- **Marqueurs à la demande**, jamais lancés par `check.ps1` : `live` (`RUN_LIVE=1`), `infra` (`RUN_INFRA=1`), `models` (`RUN_MODELS=1` : vrais Docling, OCR et bge-m3 de `data/models/`). Seule la valeur « 1 » vaut accord ; un test qui en porte deux exige les deux variables. Le crochet de collecte lit `item.get_closest_marker(marker)`, jamais les mots-clés (un identifiant `[live]` ou un dossier `models/` en est un). `tests/test_markers.py` le vérifie.
- **Tests `models`** : `$env:RUN_MODELS=1; uv run pytest -m models`, sur le poste de l'utilisateur, avec son accord (plusieurs minutes, Docker et `forge_test`, modèles installés). **Aucun modèle Ollama chargé pendant qu'ils indexent** (`ollama ps` vide). Mémoire disponible au départ : au moins ≈ 2,5 Gio pour les tests du lecteur et de bge-m3 (T037-T038), ≈ 4 Gio pour `test_local_models.py` de T073 (bge-m3 dans le service et l'enfant Docling chargés ensemble).
- **Marqueur `infra`** : posé **test par test** (`@pytest.mark.infra`), jamais au module, dans `tests/infra/test_dev_environment.py` : les lectures statiques de `scripts/dev.ps1` (fenêtres du service et du worker, `-DbOnly`) n'ont pas de marqueur et tournent dans `check.ps1`. `test_only_static_readings_are_unmarked` échoue si un nouveau test n'est ni statique ni marqué.
- **Corpus** (`tests/corpus/`) : fichiers entièrement fictifs (Acme, Globex, `example.com`), chacun recensé dans `INVENTORY.md` avec son origine (`tests/test_corpus_inventory.py` : fichier non recensé, taille bornée à 2 Mio). Les fichiers sont générés de façon déterministe : `uv run python -m tests.corpus.generate_corpus` (depuis `backend/`) les reproduit octet pour octet dans l'environnement de `uv.lock` ; une montée de version de Pillow, python-docx, python-pptx, openpyxl ou pypdf peut demander de les régénérer (`test_generator_reproduces_the_corpus` donne la commande). `.gitattributes` du corpus garde PDF, PNG et paquets OOXML en `binary`. Les constantes (`TEXT_PDF`, `SCANNED_PDF`, `SCAN_REFERENCE`, `INJECTION_TXT`…) servent aux tests `models` et `live`.
- **Garde vue rouge** : un test de garde (introspection, analyse de code, isolation déjà assurée par le RLS) se voit d'abord échouer sur un cas synthétique ou par une mutation temporaire du code, restaurée et vérifiée ensuite (empreinte), notée au Journal de la tâche.

## Connecteur Drive (spec 006, ADR-0007)
- **Hôtes de Google** : nommés seulement sous `app/drive/` et dans `app/auth/google.py` (`tests/test_single_model_path.py::test_only_the_drive_package_calls_google_hosts`). Tout passe par `GoogleOnlyTransport`.
- **Tables personnelles** : `drive_connections` et `drive_authorization_requests` n'ont pas d'`organization_id` ; RLS forcé sur `app_current_user()`. Troisième catégorie du test `test_every_table_is_global_or_org_protected`, avec les tables globales et celles d'organisation. Aucune requête d'organisation ne les joint.
- **Jetons** : jeton de rafraîchissement chiffré, jetons d'accès en mémoire du processus seulement. Jamais dans un journal, une réponse ni une exception.
- **Lire un document Drive** : `drive_access.readable_passages` (une question) ou `FileAccess.may_read` (un fichier). `search.search` sans `DriveReader` ne rend **aucun** passage Drive : c'est le défaut voulu. Les connexions à la base sont rendues avant tout appel à Google.
- **Worker** : tâches de contenu d'abord, puis un branchement. Toute écriture d'une synchronisation passe par `_Lease.write()`, qui abandonne si le bail a changé. Les droits du titulaire sont relus avant chaque téléchargement. Un refus sur un fichier (403, 404) n'est pas une panne.
- **Journaux** : jamais de nom, de chemin, d'adresse ni de jeton. Les six champs `drive_*` du journal d'usage sont pour l'opérateur : `audit.OPERATOR_ONLY_DETAILS` les retire de `GET /organization/audit`.
- **Tests** : fixture `drive_world` (le `kb_world` plus Frank, un faux Drive et des dossiers de référence), `world.connect_drive(person)`, `world.mount(kb, folder, by)`, `world.sync()` ; `tests/fakes/google.py` et `tests/fakes/drive.py` (`fail(...)` simule une panne, `requests` garde tout ce que Google reçoit) ; corpus fictif `tests/corpus/drive/`.

## Recherche hybride (spec 007, ADR-0008)

- **Classement** : `services/search.py` fusionne les deux classements avec RRF (k = 60, profondeur de 50 par canal). La question est une valeur SQL paramétrée passée à `app_search_query`. Les passages portent un score de proximité par le sens et deux rangs internes utilisés par les compteurs d'usage.
- **Migration 0008 et worker** : `app_search_vector` calcule les mots d'un passage à partir du nom du document, de ses titres et de son texte. `search_backfill` complète les passages existants par organisation avec le droit de colonne `UPDATE (search_vector)`. La commande `uv run python -m app.ingestion.search_backfill status` utilise `DATABASE_WORKER_URL` et affiche les identifiants, les compteurs et les dates de fin.
- **Fonction de statut** : `app_search_backfill_status()` figure dans `SECURITY_DEFINER_WHITELIST`. Elle appartient à `forge_dispatcher` et seul `forge_worker` peut l'appeler. La table d'état est protégée par RLS et le rôle de l'API n'a pas de droit de lecture.

## Reclassement local (spec 010, ADR-0009)

- `drive_access.passages_in` appelle `services/rerank.py` après sa dernière transaction de lecture. Le même préfixe reclassé sert à la recherche directe et au RAG. Les scores sémantiques et les identifiants sont ceux de la recherche hybride.
- Depuis la racine, `scripts/dev.ps1 -Rerank` démarre l'API et le reclasseur avec une clé de session. `uv run python -m app.ingestion.rerank_service` lance le service séparément depuis `backend/`. `--check` vérifie les artefacts sans charger de modèle. L'API lit `RERANK_ENABLED` et les paramètres du service au démarrage.

## Évaluations du RAG (spec 005, ADR-0006)
Un outil de test, hors plateforme : `uv run python -m tests.evaluations <commande>` (voir le `CLAUDE.md` racine). Aucune route, table, dépendance ni import depuis `app/` (`tests/evaluations/test_surface.py`, routes et tables figées).
- **Modules** (`tests/evaluations/`) : `matching.py` (correspondance des sources, règle juste / faux / à revoir, langue, détecteurs d'injection), `metrics.py` (métriques, maillon défaillant), `dataset.py` + `consistency.py` + `sources.py` (jeu, contrôle de cohérence, empreintes, versions publiées), `reports.py` (résumé sans texte, détail, statut, relecture, référence, comparaison), `execution.py` (garde de base, annonce, code de confirmation, plafond, mémoire, Ollama), `capture.py` (garde réseau à liste blanche, `CampaignRecorder`, modèles de capture et qui obéit, lecteur et *embedder* de cache), `chain.py` (cache, clé d'index, réglages, monde de campagne construit par l'API, worker rejoué, service d'embeddings en enfant, verrou, migration), `campaign.py` (campagnes des trois niveaux), `__main__.py` (commandes). Données : `dataset/` (`world.toml`, `questions.toml`, `injections.toml`, `versions.toml`), `corpus/` (générateur, `INVENTORY.md`), `reports/` (résumés versionnés des niveaux 2 et 3).
- **Bases** : niveau 1 sur `forge_test` ; niveaux 2 et 3 sur `forge_eval` (script `infra/postgres/initdb/30-evaluations.sql`, rejoué par `dev.ps1` et `check.ps1`), dont les URL se déduisent de `TEST_DATABASE_*` en changeant le nom de la base. `campaign_database_guard` refuse toute autre base avant toute connexion ; un verrou consultatif (`campaign_lock`) interdit deux campagnes à la fois ; la base est migrée puis vidée au début et à la fin.
- **Niveaux** : `refuse_real_levels_under_pytest` refuse les niveaux 2 et 3 dès que `PYTEST_CURRENT_TEST` est défini, même avec `RUN_*`. Leur assemblage réel n'est testé qu'avec des fournisseurs factices injectés.
- **Reclassement** : `run --level 1 --rerank` utilise un reclasseur factice. Au niveau 2, l'option `--rerank` couvre le modèle épinglé, le nombre maximal de candidats, le délai et le budget mémoire dans le code de confirmation. Le service tourne dans un processus enfant hors ligne, avec son port local et sa clé éphémère. Le diagnostic renseigne les compteurs d'issue du résumé une seule fois par question. Le cache d'index reste partagé avec les campagnes hybrides.
- **Fichiers de test** : `test_campaign.py` partage une campagne de niveau 1 complète (`scope="module"`, assertions en lecture seule, ≈ 55 s) ; `test_campaign_scenarios.py` lance de petites campagnes qui modifient le monde (fuite dans le temps, chaîne divergente, interruption, plafond).
- **Fidélité** — un *callback* LangChain capte les passages réellement reçus par le modèle. Le diagnostic refait la recherche sous l'identité de la personne et applique le reclassement injecté après sa transaction. Le contrôle compare son préfixe aux passages captés, dans l'ordre. Le diagnostic peut dépasser la profondeur du jeu si le RAG reçoit davantage de passages. Les métriques restent limitées à la profondeur du jeu. Le second passage vérifie l'ordre exact avec un reclasseur, y compris si les scores de proximité sont égaux.
- **Cache** (`data/evaluations/cache/`) : lectures (SHA-256 du fichier + empreinte du lecteur) et vecteurs (empreinte du texte + modèle d'embeddings) ; la clé d'index couvre corpus, lecteur, découpage et modèle d'embeddings. Les lectures réelles s'enregistrent en remplaçant `worker._read` (attribut privé du worker) : un changement du worker peut demander d'adapter `chain.py`.
- **Aides de la 004 importées sans modification** : `OutboundGuard`, `truncate_all`, `corpus_world` (`tests/models/test_local_models.py`), `unquoted` (`tests/live/test_rag_live.py`), `_install_network_guard` (`app/ingestion/reader_process.py`, pour l'enfant du service d'embeddings).
- **Corpus de la 005** : `uv run python -m tests.evaluations.corpus.generate_corpus` le régénère octet pour octet ; il importe les écritures du générateur de la 004 sans le modifier. Le scan et l'image en français sont rendus par `pypdfium2` (accents).
- **mypy** couvre `app` et `tests.evaluations` ; les autres modules `tests.*` sont suivis en `follow_imports = "silent"`.

## Base de données et sécurité (spec 001, ADR-0003, ADR-0005)
- **Cinq rôles Postgres.** `forge_owner` fait les migrations ; `forge_app` (l'API) ne possède rien et n'a pas `BYPASSRLS` ; `forge_self_reader` (NOLOGIN) possède les fonctions `app_my_*` ; `forge_worker` (le worker) et `forge_dispatcher` (NOLOGIN, la réservation des tâches) depuis la 004. Ils sont créés par `infra/postgres/initdb/`, pas par Alembic.
- **Une transaction par requête** (`RequestDbDep`, toujours le même alias). Le contexte se pose avec `set_config(…, true)` (`set_user`, `set_organization`), donc il meurt avec la transaction. Jamais de `SET` de session : le pool réutiliserait la connexion avec le contexte d'un autre utilisateur. Seule exception : la connexion dédiée du checkpointer (`set_config(…, false)`), jamais rendue à un pool.
- **Toute table d'organisation**, dans la **même** migration : colonne `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques `TO forge_app` (et `TO forge_worker` pour les tables du worker) (USING + WITH CHECK), droits minimaux, et son test de fuite (`tests/db/test_isolation.py::test_new_tables_leak[<table>-<app|worker>]`). Le test `test_every_table_is_global_or_org_protected` échoue sinon. Les tables globales sont en liste blanche (`users`, `sessions`, `login_requests`, `alembic_version`).
- **Filtre explicite en plus du RLS** : chaque requête d'organisation filtre aussi `organization_id` dans le code (constitution X). Une ressource d'une autre organisation répond comme une ressource inexistante (404 identique). Les clés étrangères sont composites (`(organization_id, id)`).
- **`SECURITY DEFINER`** : liste blanche fermée (`app_my_memberships`, `app_my_pending_invitations`, `app_my_invitation` possédées par `forge_self_reader` ; `app_claim_ingestion_job` possédée par `forge_dispatcher`, exécutable par `forge_worker` seul), `search_path` figé, `EXECUTE` révoqué de `PUBLIC` **avant** le changement de propriétaire (sinon le `REVOKE` est ignoré en silence). Le nouveau propriétaire doit avoir `CREATE` sur le schéma pendant le `ALTER FUNCTION … OWNER TO` : `GRANT` juste avant, `REVOKE` juste après. `tests/db/test_db_roles.py` (`SECURITY_DEFINER_WHITELIST`) le vérifie.
- **Requêtes paramétrées uniquement.** Le RLS ne protège pas d'un SQL injecté (qui pourrait appeler `set_config`). `hide_parameters=True` sur le moteur : les paramètres SQL (state, CSRF…) n'apparaissent jamais dans les journaux. Un vecteur ou un identifiant n'est jamais dans le texte SQL.
- **Permissions, jamais des rôles** : une route déclare `require("perm")` (organisation active), `require_authenticated("perm")` ou `require_kb("kb:…")`. Aucun nom de rôle hors de `core/authz.py` (copies vérifiées par test dans `schemas/common.py`, `schemas/knowledge_bases.py` et `db/tables.py`, invariants « dernier Propriétaire » dans `services/memberships.py` et `services/knowledge_bases.py`). Une route sans permission ni exemption fait échouer `tests/api/test_route_protection.py` ; toute route à méthode non sûre rejoint consciemment l'inventaire fermé de `test_no_route_writes_the_catalog`.
- **Refus journalisés** : `db.record_denial(...)` annule la transaction métier, écrit l'audit dans une nouvelle transaction, puis lève l'`ApiError`. Une tentative sur une organisation dont on n'est pas membre va au journal plateforme (`organization_access_denied`), pas à celui de l'organisation ; de même pour un Membre qui vise une base dont il n'est pas membre (`knowledge_base_access_denied`).
- **Horloge injectée** : aucune décision ne lit `now()` SQL ni `datetime.now()`, worker compris (baux, délais de lecture, inactivité de l'enfant). Les services reçoivent `now`. PyJWT vérifie `exp` avec l'heure système : `google.py` désactive ce contrôle et le refait avec l'horloge, avec une marge `OIDC_CLOCK_SKEW_SECONDS` (60 s par défaut, 0 à 300).
- **Secrets** : comparaisons en `hmac.compare_digest` ; aucun jeton, cookie, code, state, `code_verifier`, CSRF ni clé du service d'embeddings dans les journaux (`security_event` a une liste de champs fermée).

### Migrations
```powershell
uv run alembic upgrade head                 # base forge (DATABASE_OWNER_URL)
uv run alembic revision -m "<slug>"         # nouvelle migration : écrire upgrade ET downgrade
uv run alembic downgrade -1
..\scripts\db-reset.ps1                     # détruit le volume local, recrée et migre la base (taper « forge » pour confirmer ; -Force)
..\scripts\dev.ps1 -DbOnly                  # base + rôles + migrations seulement
```
Les tests migrent eux-mêmes la base `forge_test` (fixture `migrated_db`). Les tables du checkpointer (0005) recopient `AsyncPostgresSaver.MIGRATIONS` : `setup()` n'est jamais appelé, et `tests/db/test_migrations.py::test_checkpoint_schema_matches_library_migrations` échoue si une mise à jour de `langgraph-checkpoint-postgres` ajoute une migration.

### Tests d'infrastructure
`$env:RUN_INFRA=1; uv run pytest -m infra` : lance un projet compose séparé (`forge-smoke`, port 5434, volume neuf), vérifie le démarrage, les migrations, la persistance et la réinitialisation, puis le supprime. La base `forge` du développeur n'est pas touchée. `check.ps1` ne les lance pas (lents).

## Règles
- `uv add` / `uv add --dev` uniquement. Le fichier `uv.lock` est versionné. Une bibliothèque importée par `app/` est une dépendance directe, même si elle est déjà installée en transitive (c'est le cas d'`anyio`, pour `CancelScope`, et de `docling-core`). `torch` et `torchvision` viennent de l'index CPU de PyTorch (`pytorch-cpu`, `explicit = true` dans `pyproject.toml`).
- Style : `ruff format` (100 colonnes) et `ruff check`, tous deux verts. `mypy` vert sur `app/`.
- Async de bout en bout dans les routes (`ainvoke` et `astream`, jamais `invoke` dans un handler).
- Aucune connexion ni verrou pendant l'appel au modèle ni pendant le calcul d'un vecteur : `stream` finit son travail en base avant de renvoyer la réponse, `invoke` appelle `db.release()` avant `ainvoke`, la recherche et `rag` appellent `db.release()` avant le service d'embeddings puis travaillent dans des transactions courtes (`organization_transaction`). Le journal d'usage (`model_gateway.record_run`) s'écrit **après** ; dans le flux, depuis le `finally` du générateur, sous `anyio.CancelScope(shield=True)`.
- Erreurs d'agent, sur `forge.agents` (agent, mode, organisation, utilisateur, modèle, fournisseur ; jamais le message de l'utilisateur) : une erreur de fournisseur (`classify_provider_error` non nul) en `logger.error` **sans** `exc_info` (catégorie et nom de classe seulement), puis 503 / SSE `error` `model_unavailable` ; toute autre exception en `logger.exception`, puis 500 / SSE `error` `agent_error`. Jamais `str(exc)` vers le client. Pour `rag`, un `error` du flux n'est jamais suivi de `final`.
- Les API de deepagents, langgraph, langchain et Docling évoluent vite. Vérifie une signature avec `uv run python -c "import inspect, deepagents; print(inspect.signature(deepagents.create_deep_agent))"`.
- Le checkpointer de `assistant` est un `AsyncPostgresSaver` créé **par exécution** (`app/agents/checkpoints.py`) : une connexion dédiée `forge_app`, hors du pool, avec le contexte RLS de l'utilisateur et de l'organisation, fermée à la fin de l'exécution (même en cas d'annulation). Le registre compile les graphes sans checkpointer ; la route fait `graph.copy(update={"checkpointer": saver})`, et exécute avec `durability="sync"`. Le RAG n'en a pas (`persistence="messages"`) : son état contient le texte des passages. La clé de checkpoint est `f"{organization_id}/{user_id}/{conversation_id}"`, et la table `conversations` (RLS organisation + propriétaire) décide qui peut reprendre une conversation. Les graphes de `studio.py` n'en ont pas : le serveur LangGraph gère la persistance.
- **LangGraph Studio** : lancer `$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev`. Sans la première variable, la CLI envoie une statistique d'usage ; sans la seconde, le serveur interroge pypi.org pour vérifier sa version. Elles sont lues par la CLI et le serveur au lancement : les poser dans le shell, pas dans `.env`. `rag_graph` se visualise mais ne s'exécute pas dans Studio : il lui faut un `RagContext` (recherche liée à une organisation, à un utilisateur, à des bases et au vecteur de la question) que Studio ne fournit pas ; sans lui, `RetrievalError` (ou `TypeError` de LangGraph pour un contexte donné en dictionnaire) avant tout appel au modèle.
- Le traçage LangSmith s'active par `.env` (`LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`), sans modification de code. Il ferait sortir les passages des documents : ne pas l'activer avec des documents réels.
