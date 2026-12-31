# Structure du backend

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Structure
```
app/
├── main.py                create_app(models, *, settings, catalog, http_transport, clock, store, embedder) : factory, lifespan
│                          (LLM_MODEL validé, masquage des clés, purge du transit des dépôts, moteur, client httpx, fournisseur Google,
│                          AgentRegistry), routers /api ; production : OriginalStore.from_settings, EmbeddingClient(settings)
├── core/config.py         Settings (pydantic-settings, lit ../.env) ; clés en SecretStr (EMBEDDING_SERVICE_KEY comprise, ≥ 32 car.) ;
│                          refuse COOKIE_SECURE=false en prod ; EMBEDDING_SERVICE_HOST : IPv4 de boucle locale seulement
├── core/llm/              catalog.py (ModelEntry, PLATFORM_CATALOG, model_status), factory.py (get_chat_model(entry, settings) :
│                          SEUL constructeur de modèle, SEUL import des paquets de fournisseurs), errors.py (classify_provider_error,
│                          refusal_status), costs.py (réserve, coût réel, réponse vide ou coupée ; spec 012),
│                          metered.py (MeteredModel, SEUL modèle donné à un agent, et Account ; spec 013)
├── core/authz.py          rôles → permissions (SEUL endroit où les rôles sont nommés), require(perm), require_authenticated(perm),
│                          PUBLIC_ROUTES ; spec 004 : KnowledgeBaseRole, KB_ROLE_PERMISSIONS, KB_CREATOR_ROLE, kb_access,
│                          require_kb(perm, administer=…) (porte des bases), can_manage_kb_member ;
│                          spec 009 : agent_actions, require_agent(action), AgentContext, assignable_kb_roles ;
│                          spec 013 : spending_limit_for (quelle limite suit un rôle)
├── core/clock.py          Clock (Protocol) + SystemClock : toute décision temporelle passe par l'horloge injectée
├── core/errors.py         ApiError(status, code, message, *, existing_document=None, spending=None, workflow=None) →
│                          {code, message[, existing_document][, spending][, workflow]}
├── core/security_log.py   security_event() (journal plateforme `forge.security`, champs fermés), RedactQueryFilter,
│                          SecretRedactionFilter (toute valeur SecretStr → [redacted] sur forge.agents et forge.security),
│                          without_texts (trace sans le texte des exceptions), hide_contents
├── core/aio.py            selector_loop_factory (psycopg async sous Windows), whatever_happens (à finir même si la requête est annulée)
├── auth/                  provider.py (IdentityProvider), google.py (OIDC : code + PKCE + state + nonce),
│                          sessions.py (login_requests, sessions hachées), users.py (upsert par google_sub),
│                          dependencies.py (CurrentSessionDep : cookie → session → CSRF → set_user),
│                          copilot_links.py (liens du copilote, spec 042), people.py
├── db/                    engine.py, tables.py (Table Core, Vector(1024)), context.py (RequestDb : une transaction par requête,
│                          set_user / set_organization, record_denial, commit_and_raise,
│                          release : valider et rendre la connexion avant une longue attente ; alias RequestDbDep ;
│                          organization_transaction : transaction courte hors requête, pour le journal d'usage)
├── services/              organizations, memberships (invariant « au moins un Propriétaire », FOR UPDATE ; départ et passage
│                          Invité → knowledge_bases.revoke_all_memberships), invitations, audit,
│                          shown_sources (seul lieu qui donne le nom de la base d'une source ; spec 026),
│                          conversations (find / create avec model_id et bases, history, append_exchange, open_citation,
│                          checkpoint_key), model_gateway (read_rules, update_rules, usable_models, decide (…, confidential),
│                          not_permitted_for_confidential, record_run, RagRunUsage),
│                          spending (spec 013 : reserve, settle, open_run, RunAccount, PrepaidAccount, limites, vues ;
│                          la limite d'une personne s'écrit dans memberships.set_spending_limit),
│                          knowledge_bases (bases, membres, invariant « au moins un Propriétaire de base », require_readable,
│                          readable_now, confidential_scope, vue de gestion), documents (dépôt en flux, liste, original, suppression),
│                          file_checks (signatures, texte, noms), zip_directory, storage (OriginalStore, journal forge.storage),
│                          search (recherche filtrée dans le SQL, still_citable, embed_question, journal forge.search),
│                          configured_agents (spec 009 : configuration, partages, propriétaire, départs),
│                          agent_drafts (spec 015 : brouillon, publication, versions, essai, copie),
│                          spec 012 : analyses (plan, accord, refus, arrêt, bail, fin), document_access (DocumentAccess :
│                          liste, recherche et lecture avec les droits de la personne),
│                          spec 033 : missions (préparation, offre, accord, états, révisions, fin),
│                          spec 035 : calculations (tables d'une personne, calcul, reprise, classeur),
│                          spec 036 : result_files (résultat relu, fichier, journal),
│                          spec 018 : workflows (configuration), workflow_runs (exécution, validation, fin),
│                          person_runs (verrou de la personne, une exécution au travail, trois attentes),
│                          spec 020 : workflow_access (verrou et droits relus), people (personnes que l'on peut désigner)
├── drive/                 spec 006, SEUL accès à Google Drive : oauth.py, tokens.py (TokenCipher, AccessTokens), client.py
│                          (DriveClient), transport.py (GoogleOnlyTransport), log.py (forge.drive, champs fermés)
├── calculation/           spec 035, paquet pur : sheet_reader et values (tableaux), recipe (recette contrôlée), engine (calcul),
│                          words (phrases), workbook (Excel relu avant l'envoi), process (enfant sans réseau, InPlace pour les tests)
├── agents/method/         spec 039 : variables (aide, un appel) ; agents/mission/frozen (plan qui a servi) ;
│                          services : methods (configuration, lancement), method_plans (contrôle, réponses), method_texts (nettoyage)
├── agents/choice/         spec 038 : facts (champs fermés), rules (règle pure et versionnée), reader (un appel, borné) ;
│                          agents/mission/crew (modèle de chaque tâche) ; services/usage (totaux du mois) ; routes/choices
│                          spec 040 : answers (réponses préremplies) ; capabilities/actions (registre fermé) ; services/forge
│                          (bases, confidentialité), forge_actions (recherche des noms) ; routes/forge
├── result_files/          spec 036, paquet pur : content (blocs), word, layout et slides (PowerPoint), charts (natifs), names,
│                          check (fichier rouvert et comparé)
├── web/                   spec 037, SEUL accès au web : addresses, fetch (Fetcher : adresse vérifiée, robots.txt), page (texte
│                          visible), engine (Brave), session (WebSession : règles, compteurs, paiement), errors ;
│                          services : web_settings (réglage), web_access (pages servies comme des documents)
│                          spec 044 : services/outside (ce que l'exécution prend hors de Forge), mission_services (services
│                          ouverts), mission_exports (dépôt) ; agents/mission/services (tâches), offered (offre au plan) ;
│                          tool_servers/arguments (paramètres), tables (tableau d'une réponse)
│                          spec 041 : outgoing/ (adresses, un texte à compléter → un message par ligne), drive/gmail_send
│                          (seul appel d'envoi), core/email_seal (lot chiffré, empreintes), services/email_batches (lire,
│                          corriger, confirmer), email_sending (le suivant), email_journal ; ingestion/email_expiry (worker)
│                          spec 045 : outgoing/rule (genres, contrôle mot à mot), services/email_rules (essai, activation,
│                          fins, ce qui part sans clic)
├── public_data/           spec 051, SEUL accès à data.gouv.fr : reading (texte → champs, non fiable), client (quatre outils du
│                          serveur MCP officiel), download (GET épinglé) ; services/public_data (réglage, refus, provenance)
├── applications/          spec 051 : catalog (livré, à l'étude) ; services/applications (état réel, sans réseau) ; voir docs/connecteurs.md
├── data_sources/          spec 052, SEUL accès aux bases des organisations : network (adresse, TLS), client (transaction en lecture
│                          seule, contrôle du rôle), catalog (ce que le rôle lit), query (demande → SQL), sheet (lignes → Excel) ;
│                          services/data_sources (droits, réglages, refus, journal)
│                          spec 053 : services/drive_files (parcourir, prendre, droits redemandés avant chaque lecture)
├── registry/              spec 054, SEUL accès au registre MCP officiel : client (toutes les pages, ou rien), reading (fiche →
│                          ce qui est gardé), sync (une mise à jour, par le worker) ; tool_servers/state (état calculé) ;
│                          services/registry (recherche, demande de mise à jour)
├── ingestion/             worker.py (python -m app.ingestion.worker, rôle forge_worker), jobs.py (réservation, bail, écriture
│                          tout ou rien), reader.py (DocumentReader, ParsedDocument, ReadError), reader_process.py (enfant spawn),
│                          docling_reader.py, archive_limits.py, sentences.py, chunker.py, embedder.py (Embedder, TokenCounter,
│                          SentenceTransformerEmbedder, model_dir), embedding_service.py (service, EmbeddingClient,
│                          python -m app.ingestion.embedding_service), local_models.py (download / check),
│                          workflow_expiry.py (spec 018 : fin des validations sans réponse et des exécutions coupées)
├── agents/registry.py     AGENTS {name: AgentSpec(…, uses_knowledge_bases, persistence,
│                          max_output_tokens, requires_known_price, requires_approval, parallel_calls, retries, listed)} + AgentRegistry (fabrique de modèles,
│                          cache des clients seuls ; get(name, entry, account) : graphe compilé par exécution, SANS checkpointer)
├── agents/checkpoints.py  conversation_checkpointer(settings, organization_id, user_id) : AsyncPostgresSaver d'une exécution
├── agents/studio.py       graphes exposés à LangGraph Studio (modèle par défaut de la plateforme) : assistant_graph, rag_graph,
│                          analyst_graph
├── agents/assistant/      graph.py (NAME, DESCRIPTION, REQUIRED_CAPABILITIES, build) · prompts.py · tools.py
├── agents/rag/            graph.py (StateGraph fixe, sans outil) · prompts.py (RAG_PROMPT_VERSION) · citations.py (pur) ·
│                          context.py (RagContext, RetrievalError)
├── agents/analyst/        spec 012 : graph.py (StateGraph fixe : understand, search, select, puis read, write, verify) ·
│                          prompts.py · context.py (Preparing, Analyzing, Proposal, Analyzed)
├── agents/blocks/         spec 012, parties réutilisables : limits.py (Limits, Meter, exceptions), search.py, read.py,
│                          write.py (write, verify), prompts.py (READ_ et WRITE_PROMPT_VERSION)
├── agents/workflow/       spec 018 : graph.py (StateGraph à un nœud `step`) · context.py · search.py · steps.py · prompts.py ·
│                          cost.py (coût maximal)
├── agents/proposal/       spec 021 : prompts.py · answer.py (AnswerNeed, contrôle de la réponse) · agent.py (deux essais, coût maximal)
├── api/analysis_runs.py   spec 012 : flux `preparation` et `analysis`, fin écrite une seule fois ; api/events.py : sse, model_ref, run_account, paying, RunStream (spec 013)
├── api/usable_models.py   spec 020 : vue d'un modèle, modèles utilisables (agents et workflows)
├── api/workflow_streams.py spec 018 : flux d'un segment (lancement ou accord), fin écrite une seule fois
├── api/proposal_stream.py spec 021 : flux d'une demande de proposition, une seule fin
├── api/dependencies.py    ClockDep, CatalogDep, SettingsDep, StoreDep, EmbedderDep
├── api/routes/            health, auth, organizations, members, invitations, audit, models (règles de l'organisation),
│                          agents (modèles utilisables, invoke + stream SSE, et configured_router : modèles et stream d'un
│                          agent configuré), configured_agents (gestion et partage), conversations (ouvrir une citation),
│                          knowledge_bases, documents, search (inclus AVANT knowledge_bases dans main.py),
│                          analyses (approve, refuse, stop ; spec 012), spending (ma dépense, vue d'ensemble, limites ; spec 013),
│                          workflows (gestion, partage, administration, modèles, lancement), workflow_runs (validation, arrêt, sources ; spec 018),
│                          workflow_proposals (modèles et coût, demande ; spec 021)
└── schemas/               modèles Pydantic = contrat API (miroir : frontend/src/lib/api.ts) ; models.py : catalogue, règles, ModelRef ;
                           knowledge_bases.py, documents.py, search.py (CitedSource envoyée,
                           Citation avec son passage, CitationView), agents.py (RagResult, RagFinal),
                           analyses.py (AnalysisPlan, AnalysisProgress, AnalysisFinal, ApproveRequest),
                           spending.py (MySpending, SpendingOverview, SpendingLimits, SpendingRefusal),
                           workflows.py (WorkflowInput et ses blocs, LaunchPreview, WorkflowRun, WorkflowFinal, règles d'enchaînement),
                           workflow_proposals.py (ProposalOptions, ProposalRequest, ProposalFinal)
migrations/                Alembic (env.py synchrone, rôle forge_owner) : 0001 tables, 0002 RLS + droits + SECURITY DEFINER,
                           0003 règles de modèles (organizations) et conversations.model_id, 0004 bases, membres, documents,
                           ingestion_jobs, chunks, confidential_model_ids, app_claim_ingestion_job, 0005 conversation_knowledge_bases,
                           conversation_messages, checkpoints / checkpoint_blobs / checkpoint_writes, 0006 tables Drive et
                           app_claim_drive_mount, 0007 rôles des titulaires lus par le worker, 0008 mots exacts, 0009 contexte des
                           vecteurs, 0010 agents configurés, leurs bases, leurs partages et conversations.configured_agent_id,
                           0011 analyses et analysis_documents, 0012 dépenses, 0013 workflows, leurs bases, leurs exécutions et leurs
                           deux fonctions, 0014 expiration qui saute une exécution impossible à terminer, 0015 un seul dossier Drive par réservation,
                           0016 fin des exécutions coupées et app_end_workflow_runs, 0017 partage des workflows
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
├── agents/                graphe RAG, prompt, citations ; spec 012 : bench.py (banc sans API), parties et graphe de l'Analyste ;
│                          spec 018 : graphe, consignes, Chercher et coût maximal d'un workflow
├── auth/ · api/ · services/
├── models/                @pytest.mark.models : vrais Docling, OCR et bge-m3 (test_local_models.py), RUN_MODELS=1
├── infra/                 @pytest.mark.infra posé test par test : Docker réel (projet compose forge-smoke), RUN_INFRA=1 ;
│                          les lectures statiques de dev.ps1 n'ont pas de marqueur
├── live/                  @pytest.mark.live : vrais fournisseurs (test_models_live.py, test_rag_live.py), RUN_LIVE=1 ;
│                          spec 019 : essai des exemples de workflows (workflow_trial.py), RUN_EXAMPLES_TRIAL=1 en plus ;
│                          spec 021 : essai des propositions (proposal_trial.py), RUN_PROPOSAL_TRIAL=1 en plus
└── evaluations/           outil d'évaluation du RAG (spec 005, ADR-0006) : voir « Évaluations du RAG » plus bas
```
