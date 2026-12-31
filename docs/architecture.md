# Architecture

Ce document a deux parties :

- **Partie A, ce qui existe aujourd'hui** : le socle des specs 000, 001, 003, 004 et 005, la recherche et le RAG des specs 007, 008, 010 et 011, les agents configurés de la spec 009, l'agent Analyste de la spec 012, les limites de dépense de la spec 013, les workflows de la spec 018, leur partage (spec 020), et le connecteur Drive de la spec 006. C'est la référence pour le code actuel.
- **Partie B, l'architecture cible** : la plateforme RAG multi-organisations décidée dans l'[ADR-0002](adr/0002-architecture-rag-multi-organisations.md). Elle se construit spec par spec.

À chaque spec terminée, ce qu'elle a construit passe de la partie B à la partie A. Si une ligne n'est pas dans la partie A, elle n'existe pas encore dans le code.

---

# Partie A : ce qui existe aujourd'hui

État après la spec 004 (bases de connaissances, dépôt sécurisé, indexation locale, RAG v1 avec citations), sur le socle des specs 001 (organisations, connexion Google, rôles, isolation) et 003 (passerelle modèles). Décisions : [ADR-0002](adr/0002-architecture-rag-multi-organisations.md) D1 à D3, D5 à D11 et D15, [ADR-0003](adr/0003-persistance-et-contexte-de-securite.md), [ADR-0004](adr/0004-passerelle-modeles.md), [ADR-0005](adr/0005-ingestion-stockage-et-conversations.md) (**accepté** le 2026-12-10, à la revue de la spec 004). Les diagrammes détaillés sont dans les plans des specs [001](../specs/001-organisations-auth-rbac/plan.md) (connexion, requête dans une organisation, modèle de données), [003](../specs/003-passerelle-modeles/plan.md) (catalogue, décision, journal d'usage) et [004](../specs/004-bases-de-connaissances/plan.md) (graphe RAG, worker, permissions de base, tables et droits).

La spec 004 est terminée (`done`, revue approuvée le 2026-12-11) : vérifications avec les vrais modèles (`RUN_MODELS`, `RUN_LIVE`), passage `RUN_INFRA` et contrôle manuel au navigateur faits (T079 à T081). La spec 005 (évaluations du RAG, [ADR-0006](adr/0006-evaluations-rag.md)) est terminée elle aussi (`done`, revue approuvée le 2026-12-16). La spec 006 (connecteur Google Drive, [ADR-0007](adr/0007-connecteur-drive-scope-exports-lien.md), accepté le 2026-12-25) est terminée (`done`, revue approuvée le 2026-12-25), prouvée avec un faux Google seulement. **Avant tout usage avec de vrais documents** : l'essai avec le vrai Google (AC-74) et les défauts M2 à M5, R1 et R2 de sa [revue](../specs/006-connecteur-drive/review.md).

```
┌──────────────────────────── frontend (Vite :5173) ─────────────────────────────┐
│ App.tsx ─ AuthProvider ─ LoginPage | NoOrganizationScreen | zone org            │
│   zone org (key = organisation active) : menu Chat · Agents · Bases de          │
│   connaissances · Mon Drive · Dépenses · Membres · Journal · Modèles ·          │
│   Organisation (selon permissions) ; texte du serveur rendu en texte React      │
│ lib/api.ts : request() + cookie + X-CSRF-Token + X-Organization-Id              │
└──────────────────────────────────────┬─────────────────────────────────────────┘
                                       │ /api/*  (proxy Vite : même origine)
┌──────────────────────────────────────▼──────────────── backend (FastAPI :8000) ┐
│ api/routes/*  ── schemas/* (contrat)                                            │
│   │  dépendances : CurrentSessionDep (cookie → session → CSRF)                  │
│   │                require("perm") · require_kb("kb:…") · require_agent("agent:…") │
│   │                RequestDbDep (une transaction, contexte RLS posé)            │
│ auth/ (OIDC Google, sessions)   services/ (organisations, membres, invitations, │
│ core/authz.py (rôles → perms,     audit, conversations, model_gateway, bases,   │
│   rôles de base → perms kb:*)     documents, file_checks, storage, search)      │
│ agents/registry.py ── assistant (deepagents) · rag (StateGraph fixe, sans outil)│
│   · analyst (StateGraph fixe, aucun outil exécuté ; parties dans agents/blocks/) │
│   · workflow (un nœud par étape, mêmes parties ; jamais listé)                  │
│ agents/checkpoints.py : AsyncPostgresSaver par exécution d'assistant            │
│ core/llm/ : catalog · get_chat_model(entry, settings) · errors                  │
│ ingestion/embedding_service.EmbeddingClient (question → vecteur)                │
└─────┬──────────────────────┬─────────────────────┬──────────────┬──────────────┘
      │ forge_app            │ fichiers            │ HMAC, 127.0.0.1:8001       │ HTTPS
      │ (sans BYPASSRLS)     │ data/originals/     │                            ├─▶ Google : OIDC
┌─────▼──── PostgreSQL 18 + pgvector (Docker) ─┐   │  ┌─ service d'embeddings ───┐ ├─▶ Claude · Gemini ·
│ globales : users · sessions · login_requests │   │  │ python -m app.ingestion. │ │   OpenAI (SDK)
│ RLS forcé : organizations · memberships ·    │   │  │ embedding_service        │ └─▶ Ollama 127.0.0.1
│  invitations · audit_events · conversations ·│   │  │ seul détenteur de bge-m3 │     (optionnel)
│  knowledge_bases · knowledge_base_members ·  │   │  │ aucun accès à la base    │
│  documents · ingestion_jobs · chunks         │   │  └────────────▲─────────────┘
│  (vector(1024), HNSW) · conversation_        │   │               │ HMAC (passages)
│  knowledge_bases · conversation_messages ·   │   │  ┌────────────┴─────────────┐
│  checkpoints · checkpoint_blobs ·            │◀──┼──│ worker : python -m       │
│  checkpoint_writes · analyses ·              │   └──│ app.ingestion.worker     │
│  analysis_documents · person_spending ·      │      │                          │
│  spending_reservations · workflows ·         │      │ (forge_worker)           │
│  workflow_{knowledge_bases,shares,runs}      │      │  ├─ fin des attentes de  │
│ SECURITY DEFINER : liste fermée, voir        │      │  │  workflow (5 min)     │
│  « Isolation »                               │      │  └─ enfant de lecture    │
│                                              │      │     spawn : Docling, OCR │
└──────────────────────────────────────────────┘      │     hors ligne, sans     │
                                                      │     réseau               │
                                                      └──────────────────────────┘
```

## Arborescence

| Chemin | Rôle |
|---|---|
| `compose.yaml`, `infra/postgres/initdb/` | Postgres 18 + pgvector en local ; `10-roles-and-databases.sql` crée `forge_owner`, `forge_app`, `forge_self_reader` et les bases `forge`, `forge_test` ; `20-knowledge-bases.sql` (idempotent, rejoué par `dev.ps1` et `check.ps1`) crée `forge_worker`, `forge_dispatcher`, `forge_spending` (*013*), `forge_expiry` (*018*), `forge_eraser` (*030*), `forge_support` (*031*) et l'extension `vector` ; `30-evaluations.sql` (idempotent, rejoué de même) crée la base `forge_eval` des évaluations ; service `ollama` optionnel (profil `local-llm`) |
| `backend/migrations/` | Alembic : tables (0001), RLS forcé, droits minimaux, fonctions `SECURITY DEFINER` (0002), règles de modèles et modèle des conversations (0003), bases, membres, documents, tâches, passages, modèles permis pour le confidentiel et `app_claim_ingestion_job` (0004), mémoire des conversations et tables du checkpointer (0005), tables Drive, RLS personnel et `app_claim_drive_mount` (0006), lecture par le worker du rôle des titulaires de branchement (0007), recherche par mots exacts (0008), contexte des vecteurs (0009), agents configurés, leurs bases et leurs partages (0010), analyses et leurs documents (0011), limites, comptes du mois, réservations et total de la plateforme (0012), workflows, leurs bases, leurs exécutions, `app_expire_workflow_run` et `app_end_member_workflow_runs` (0013), attente impossible à terminer sautée (0014), un seul dossier Drive par réservation (0015), fin des exécutions coupées et `app_end_workflow_runs` (0016), partage des workflows et lecture par organisation (0017), envoi vers Google : `result_exports`, `drive_export_connections` et `organizations.result_export_enabled` (0018, *022*), lecture Gmail : `gmail_connections`, `organizations.mail_access`, source et compteurs de `workflow_runs` (0019, *023*), serveurs externes (0020, *024*), historique (0021, *014*), fichiers joints à une conversation (0022, *017*), aperçus (0023, *028*), versions d'agents (0024, *015*), copilote : `copilot_links`, `copilot_forbidden_sites`, `organizations.copilot_access`, `conversations.from_copilot`, site et niveau de page des messages (0025, *042*), suppression d'une organisation : quatre colonnes de `organizations`, `erased_organizations` et trois fonctions d'effacement (0026, *030*), accès de support : `support_codes`, `support_requests` et quatre fonctions (0027, *031*), missions (0028 à 0030, *033 à 035*), fichiers faits d'un résultat (0031, *036*), recherche web (0032, *037*), rang des modèles (0033, *038*), méthodes (0034, *039*), discussions « Forge » (0035, *040*), agenda : `calendar_connections`, `organizations.calendar_access` (0036, *029*), ce qu'une Mission prend hors de Forge : `missions.outside`, et `result_exports.mission_id` (0037, *044*), courriels : `gmail_send_connections`, `email_batches`, `email_sendings` et le réglage `organizations.mail_sending` (0038, *041*), copilote qui agit : `organizations.copilot_acts`, `copilot_action_sites`, `copilot_links.may_act` et l'issue `acted` des messages (0039, *043*), envois selon une règle : `email_rules`, `email_rule_contents`, `email_batches.rule_id` et le réglage `organizations.mail_rules` (0040, *045*) |
| `backend/app/core/` | configuration, paquet `llm/` (catalogue, fabrique de modèles, classement des erreurs de fournisseur), `authz.py` (rôles → permissions, rôles de base → `kb:*`, `agent_actions`, `require`, `require_kb`, `require_agent`), horloge, erreurs, journal de sécurité et masquage des clés, boucle selector, sceau des résultats de workflow (`seal.py`, *022*) |
| `backend/app/auth/` | fournisseur d'identité Google (OIDC), demandes de connexion, sessions, utilisateurs, dépendance de session ; *042* : liens du copilote (`copilot_links.py`) et personnes (`people.py`) |
| `backend/app/db/` | moteur, tables (SQLAlchemy Core, `Vector(1024)`), `RequestDb` (transaction et contexte RLS par requête), `organization_transaction` (transaction courte hors requête) |
| `backend/app/services/` | logique métier : organisations, adhésions, invitations, audit, conversations (dont la mémoire RAG et l'ouverture des citations), passerelle modèles (`model_gateway`), bases et membres (`knowledge_bases`), dépôt (`documents`, `file_checks`, `zip_directory`), originaux (`storage`), recherche (`search`), agents configurés (`configured_agents`, *009*), analyses et accord (`analyses`), documents lisibles d'une personne (`document_access`, *012*), limites et comptes de dépense (`spending`, *013*), workflows (`workflows`), leurs exécutions et validations (`workflow_runs`), une exécution au travail par personne (`person_runs`, *018*), droits relus sur un workflow (`workflow_access`, *020*), personnes que l'on peut désigner (`people`, *020*), envoi d'un résultat vers Google (`result_exports`, *022*) et ce qui est écrit chez Google, Doc en HTML ou Sheet en valeurs (`export_content`, *022*) |
| `backend/app/ingestion/` | worker (`worker.py`), file (`jobs.py`), enfant de lecture (`reader_process.py`), contrat de lecture (`reader.py`), lecteur Docling (`docling_reader.py`), contrôles d'archive (`archive_limits.py`), découpage (`sentences.py`, `chunker.py`), embeddings (`embedder.py` : `Embedder`, `TokenCounter`, `SentenceTransformerEmbedder`), service d'embeddings et son client (`embedding_service.py`), modèles locaux (`local_models.py`) |
| `backend/app/ingestion/drive_*.py`, `ooxml_annotations.py` | *006* : synchronisation des dossiers branchés (`drive_sync.py`), miroir du dossier (`drive_mirror.py`), téléchargement et exports (`drive_fetch.py`), horaire et délais (`drive_schedule.py`), retrait des commentaires et suggestions d'un export |
| `backend/app/drive/` | *006* : seul paquet qui parle à Google Drive : autorisation (`oauth.py`), chiffrement et jetons d'accès en mémoire (`tokens.py`), client Drive v3 (`client.py`), transport limité aux hôtes de Google (`transport.py`), journal `forge.drive` (`log.py`) ; *022* : création d'un Doc ou d'un Sheet, et rien d'autre (`export.py`) |
| `backend/app/services/drive_*.py` | *006* : connexion personnelle (`drive_connections.py`), branchements (`drive_mounts.py`, `drive_suspensions.py`), intersection des droits (`drive_access.py`) ; *022* : autorisation d'envoi `drive.file`, à part de la connexion (`drive_export_connections.py`) |
| `backend/app/agents/<nom>/` | `assistant/` : `graph.py`, `prompts.py`, `tools.py` ; `rag/` : `graph.py`, `prompts.py`, `queries.py` (texte d'une recherche, *008*), `citations.py`, `context.py` ; `analyst/` (*012*) : `graph.py`, `prompts.py`, `context.py` |
| `backend/app/agents/blocks/` | *012* : les parties de l'Analyste, réutilisables par les workflows (ADR-0013) : chercher (`search.py`), lire (`read.py`), rédiger et vérifier (`write.py`), limites et coût (`limits.py`), consignes (`prompts.py`). « Faire valider » est `services/analyses.py` |
| `backend/app/agents/workflow/` | *018* : graphe d'une exécution (`graph.py`, un seul nœud `step`), contexte (`context.py`), Chercher (`search.py`), consignes en zones (`prompts.py`), étapes (`steps.py`), coût maximal (`cost.py`). Lire et Rédiger sont ceux de `agents/blocks/` |
| `backend/app/agents/capabilities/` | *033* : le registre fermé des capacités (`registry.py`) : permission, coût, limites et sortie éventuelle de chacune ; étiquettes de confidentialité (`labels.py`). Une déclaration incomplète empêche Forge de démarrer |
| `backend/app/agents/mission/` | *033* : préparation (`plan.py`, contrôle du plan ; `prompts.py`), tâches (`tasks.py`), graphe (`graph.py`), contexte et coût maximal ; *034* : exécution à plusieurs (`running.py`), vérification par règles (`checks.py`), révision et avis (`revision.py`) ; *035* : recette et citation d'un calcul (`calculations.py`). Lire et Rédiger sont ceux de `agents/blocks/` |
| `backend/app/agents/choice/` | *038* (ADR-0030) : un petit modèle relève des faits dans des champs fermés (`facts.py`, `reader.py`), puis une règle pure choisit le mode (`rules.py`). `mission/crew.py` donne à chaque tâche le modèle de sa force |
| `backend/app/agents/capabilities/actions.py`, `services/forge.py`, `services/forge_actions.py` | *040* : actions et écrans fermés ; bases et confidentialité d'une discussion « Forge » ; recherche des noms. `choice/answers.py` : réponses déjà dites dans une demande, gardées seulement si elles y sont mot pour mot |
| `backend/app/agents/method/` | *039* : l'aide qui propose ce qui change d'une fois à l'autre (`variables.py`), un appel, rien de réécrit. `mission/frozen.py` : le plan qui a vraiment donné le résultat |
| `backend/app/calculation/` | *035* : lecture d'un tableau (`sheet_reader.py`, `values.py`), recette et son contrôle (`recipe.py`), calcul exact (`engine.py`), phrases (`words.py`), classeur (`workbook.py`), processus à part (`process.py`). Paquet pur : ni base, ni modèle, ni réseau |
| `backend/app/result_files/` | *036* : un texte vérifié en blocs neutres (`content.py`), écrit en Word (`word.py`) ou en PowerPoint (`layout.py`, `slides.py`), graphiques natifs (`charts.py`), nom sûr (`names.py`), fichier rouvert et comparé avant d'être rendu (`check.py`). Paquet pur : ni base, ni modèle, ni réseau |
| `backend/app/web/` | *037*, la seule porte vers le web (ADR-0029) : adresses permises (`addresses.py`), lecture d'une page sur une adresse vérifiée (`fetch.py`), du HTML au texte visible (`page.py`), moteur Brave (`engine.py`), et `session.py`, une par exécution : règles du moment, compteurs, paiement, pages en mémoire |
| `backend/app/services/outside.py`, `mission_services.py`, `mission_exports.py` | *044* (ADR-0033) : ce qu'une Mission prend hors de Forge, en mémoire et servi comme des documents ; quels services sont ouverts à la personne, au plan puis à chaque usage ; dépôt du résultat dans Google |
| `backend/app/tool_servers/arguments.py`, `tables.py` | *044* : paramètres d'un appel contrôlés d'après le schéma, une seule forme pour le contrôle, l'écran et l'envoi ; tableau reconnu par une règle, donné au calcul comme un classeur |
| `backend/app/outgoing/`, `drive/gmail_send.py`, `services/email_batches.py`, `email_sending.py` | *041* (ADR-0034) : un texte à compléter devient un message par ligne (`batch.py`, `addresses.py`) ; le seul appel d'envoi, jamais répété ; le lot chiffré, corrigé et confirmé ; le message suivant, réservé avant l'appel |
| `backend/app/outgoing/rule.py`, `services/email_rules.py` | *045* (ADR-0035) : ce qu'une règle fixe et le contrôle, sans modèle, de chaque message (`judged`) ; essai, activation, suspension, fins, et ce qui part sans clic au lancement d'une méthode (`settle`) |
| `backend/app/api/workflow_streams.py` | *018* : flux d'un segment d'exécution, jusqu'à une validation ou à la fin ; fin écrite une seule fois |
| `backend/app/agents/proposal/` | *021* : « Décrire votre besoin ». Une demande à un modèle, sans outil exécuté : consignes et besoin dans sa zone (`prompts.py`), réponse contrôlée en entier (`answer.py`), deux essais et coût maximal (`agent.py`) |
| `backend/app/api/proposal_stream.py` | *021* : flux d'une demande, une seule fin, réserve rendue et entrée au journal |
| `backend/app/ingestion/workflow_expiry.py` | *018* : tâche du worker, à côté de sa boucle : termine les validations sans réponse après 24 heures et, depuis la *020*, les exécutions coupées par un arrêt du serveur |
| `backend/app/api/analysis_runs.py`, `api/events.py` | *012* : flux de préparation et d'analyse, fin de chaque exécution ; forme commune des événements SSE, et `RunStream` : une exécution avance dans sa propre tâche, annulée une seule fois quand la page se ferme, et sa fin est toujours écrite (*013*) |
| `backend/app/agents/registry.py` | liste des agents exposés par l'API (`AgentSpec` : capacités, `uses_knowledge_bases`, `persistence`, plafond de sortie, prix connu exigé et accord exigé, *012* ; `listed=False` pour `workflow`, absent de `/agents`, *018*) ; un client de fournisseur par couple (modèle, plafond), jamais donné seul : chaque exécution reçoit un graphe compilé pour elle, sur un `MeteredModel` qui porte le compte de la personne (*013*, ADR-0015), toujours sans checkpointer |
| `backend/app/agents/checkpoints.py` | `conversation_checkpointer` : `AsyncPostgresSaver` sur une connexion dédiée à une exécution d'`assistant` |
| `backend/app/agents/studio.py` | points d'entrée pour LangGraph Studio (`langgraph.json` : `assistant`, `rag`, `analyst`) |
| `backend/app/api/routes/` | routes FastAPI, montées sous `/api` |
| `backend/app/schemas/` | modèles Pydantic des requêtes et réponses (contrat API) |
| `backend/tests/` | tests avec faux modèles, `FakeReader`, `FakeEmbedder`, catalogue de test, faux serveur de fournisseur, faux Google et vraie base `forge_test` ; `tests/corpus/` (corpus fictif recensé) ; `tests/models/` (`RUN_MODELS=1`) ; `tests/infra/` (`RUN_INFRA=1`) ; `tests/live/` (`RUN_LIVE=1`) |
| `backend/tests/evaluations/` | outil d'évaluation du RAG (spec 005) : modules, jeu (`dataset/`), corpus (`corpus/`), résumés versionnés (`reports/`) ; jamais importé par `app/` |
| `frontend/src/lib/` | client API typé, messages d'erreur, rôles (affichage), libellés des modèles et des bases (`knowledgeBases.ts`), formats, parseur SSE |
| `frontend/src/features/<feature>/` | `auth`, `organizations`, `members`, `audit`, `models`, `chat`, `agents`, `knowledge-bases`, `drive`, `spending`, `workflows` (*018*), `history` (*014*, récentes dans le menu *016*), `previews` (*028*), `copilot` (*042* : mes navigateurs, réglage de l'organisation), `layout` : composants, hooks et tests |
| `frontend/src/extension/` | *042* : l'extension de navigateur (Chrome, Edge), construite à part dans `dist-extension/` : manifeste, geste, lecture de la page, panneau |
| `scripts/` | `dev.ps1` (base + rôles + migrations + contrôle des modèles locaux + quatre fenêtres), `check.ps1` (toutes les vérifications), `db-reset.ps1` (réinitialiser la base locale) |
| `backend/tests/missions/` | banc d'essai des missions (spec 032) : jeu, modes comparés, témoin, rapport et règle de décision ; jamais importé par `app/` |
| `data/` (ignoré par git) | `originals/`, `staging/` (originaux et transit des dépôts), `models/` (Docling, RapidOCR, bge-m3), `evaluations/` et `missions/` (détails des campagnes et cache) |
| `specs/` · `docs/adr/` | specs SDD · Architecture Decision Records |

## API

Toutes les routes sont sous `/api`. **Refus par défaut** : une route sans permission déclarée ni exemption fait échouer les tests. Exemptions : `health`, `auth_login`, `auth_callback`, `copilot_claim`.

- **Session** : cookie `forge_session` (`HttpOnly`, `Secure` hors poste local, `SameSite=Lax`), exigé partout sauf exemptions et routes du copilote, sinon 401 `not_authenticated`.
- **Lien du copilote** (*042*, [ADR-0027](adr/0027-lien-du-copilote-navigateur.md)) : `Authorization: Bearer`, lu par `require_copilot` et `require_linked` seulement. Il n'ouvre que les routes du copilote, qui ignorent le cookie ; toutes les autres l'ignorent. `test_the_routes_of_the_copilot_are_these` tient la liste.
- **CSRF** : en-tête `X-CSRF-Token` (jeton de `GET /auth/session`) sur toute méthode non sûre, sinon 403 `csrf_failed`.
- **Organisation active** : en-tête `X-Organization-Id` sur les routes marquées « Org ». L'adhésion est revérifiée à chaque requête. Une organisation dont on n'est pas membre répond comme une organisation inexistante (404).
- **Organisation suspendue** (*030*) : dès que sa suppression est demandée, toute route « Org » répond 409 `organization_suspended` avec `deletion_due_at`, avant la permission. Seules `leave_organization` et `cancel_organization_deletion` restent ouvertes. À la date, elle répond comme une organisation inexistante. `tests/api/test_suspended_routes.py` parcourt toutes les routes.
- **Porte des bases** : `require_kb("kb:…")` exige d'abord `knowledge_bases:use`, puis lit la base (filtre explicite et RLS) et le rôle de base de l'utilisateur, relu à chaque requête. Base absente, d'une autre organisation, ou dont un Membre de l'organisation n'est pas membre : 404 `knowledge_base_not_found`, identiques. Propriétaire ou Admin de l'organisation non membre : 403 `not_a_knowledge_base_member`, journalisé `knowledge_base.access_denied`, sauf sur les routes `administer=True` (gérer sans lire). Membre sans la permission : 403 `permission_denied`, journalisé.
- **Porte des agents configurés** (*009*) : `require_agent("agent:…")` exige d'abord `configured_agents:use`, puis lit l'agent (filtre explicite et RLS) et calcule ce que la personne peut faire (`authz.agent_actions`), à chaque requête. Agent absent, d'une autre organisation ou non partagé avec elle : 404 `agent_not_found`, identiques. Action non permise sur un agent visible : 403 `permission_denied`, journalisé.
- **Porte des workflows** (*020*) : `require_workflow("workflow:…")` fait de même avec `workflows:use` et `authz.workflow_actions`. Workflow absent, d'une autre organisation ou non partagé : 404 `not_found`. Action refusée à qui peut le lancer : 403 `permission_denied`.
- **Porte de l'opérateur** (*031*, [ADR-0028](adr/0028-acces-de-support-par-une-fiche.md)) : `require_operator()` exige une session et une adresse désignée par `SUPPORT_OPERATORS`, relue à chaque requête. Sinon, la réponse est celle d'une route qui n'existe pas. Sans opérateur désigné, les routes `/organization/support*` répondent de même.
- **Erreurs** : `{code, message}` (422 de validation au format FastAPI, sans la valeur reçue : `loc`, `msg`, `type`), plus `existing_document: {id, name}` pour `duplicate_content`, et `spending` (`SpendingRefusal` : limite atteinte, date de renouvellement, modèle gratuit permis ou non) pour `spending_limit_reached` (*013*), et `workflow: {rule, step_index}` pour `invalid_workflow` (*018*), et `deletion_due_at` pour `organization_suspended` (*030*), et `slides` pour `presentation_too_long` (*036*). Une ressource d'une autre organisation répond exactement comme une ressource inexistante (FR-37).

| Méthode | Chemin | Permission déclarée | Org | Description |
|---|---|---|:-:|---|
| GET | `/health` | exemptée | | `{"status":"ok"}` |
| GET | `/auth/login` | exemptée | | redirige vers Google (code + PKCE + state + nonce) |
| GET | `/auth/callback` | exemptée | | valide la réponse Google, crée la session, redirige vers l'interface |
| GET | `/auth/session` | `session:read` | | utilisateur courant + jeton CSRF |
| POST | `/auth/logout` | `session:logout` | | révoque la session côté serveur (204) |
| GET | `/organizations` | `organization:list` | | mes organisations et mon rôle dans chacune ; *030* : `deletion: {due_at, can_cancel}`, `null` sauf suppression demandée |
| POST | `/organizations` | `organization:create` | | crée une organisation, le créateur en est Propriétaire |
| GET | `/invitations/mine` | `invitation:respond` | | invitations en attente adressées à mon email |
| POST | `/invitations/{invitation_id}/accept` | `invitation:respond` | | accepte (adresse vérifiée identique, usage unique, 7 jours) |
| POST | `/invitations/{invitation_id}/decline` | `invitation:respond` | | refuse |
| GET | `/organization` | `organization:read` | ✓ | organisation active, mon rôle et mes permissions |
| PATCH | `/organization` | `organization:rename` | ✓ | renommer |
| POST | `/organization/leave` | `organization:leave` | ✓ | quitter (refusé au dernier Propriétaire : 409 `last_owner`) ; retire aussi mes adhésions aux bases |
| GET | `/organization/deletion` | `organization:delete` | ✓ | *030* : la date et trois nombres (membres, bases, documents), sans aucun nom |
| POST | `/organization/deletion` | `organization:delete` | ✓ | *030* : `{name}`, le nom exact ; suspend tout de suite, annule les invitations ; 409 `organization_name_mismatch` |
| DELETE | `/organization/deletion` | `organization:delete` | ✓ | *030* : annule avant la date (204) ; 409 `deletion_not_scheduled` |
| GET | `/organization/support` | `support:read` | ✓ | *031* : les accès de support ouverts et leur fin, rien d'autre |
| GET | `/organization/support/requests` | `support:manage` | ✓ | *031* : le code et les cinquante dernières demandes |
| PUT | `/organization/support/code` | `support:manage` | ✓ | *031* : remplace le code ; l'ancien ne mène plus nulle part |
| POST | `/organization/support/requests/{request_id}/accept`, `/refuse`, `/stop` | `support:manage` | ✓ | *031* : 204 ; 409 `support_request_closed` |
| GET | `/support/requests` | `support:operate` | | *031* : les demandes de l'opérateur, sans nom d'organisation |
| POST | `/support/requests` | `support:operate` | | *031* : `{code, reason, hours}` → 202, que le code existe ou non ; 409 `support_request_open` ; 429 `too_many_support_requests` |
| GET | `/support/requests/{request_id}/sheet/{part}` | `support:operate` | | *031* : une des six parties de la fiche ; chaque lecture est inscrite au journal de l'organisation ; 410 `support_access_ended` |
| GET | `/organization/members` | `members:read` | ✓ | membres et rôles |
| PATCH | `/organization/members/{user_id}` | `members:manage` + droit de gérer le rôle source et le rôle cible | ✓ | changer un rôle (passer Invité retire les adhésions aux bases) |
| DELETE | `/organization/members/{user_id}` | `members:manage` + droit de gérer le rôle de la cible | ✓ | retirer un membre (et ses adhésions aux bases) |
| GET | `/organization/invitations` | `members:read` | ✓ | invitations en attente |
| POST | `/organization/invitations` | `members:manage` + droit d'attribuer le rôle | ✓ | inviter une adresse email avec un rôle |
| DELETE | `/organization/invitations/{invitation_id}` | `members:manage` | ✓ | révoquer une invitation |
| GET | `/organization/audit` | `audit:read` | ✓ | journal d'audit et d'usage, lecture seule, paginé (`before_id`, `limit`) |
| GET | `/organization/models` | `models:read` | ✓ | catalogue avec état, règles de l'organisation (`allowed`, `is_default`, *004* : `confidential`), fournisseurs (`configured` seulement) ; *038* : `ranks` (`fast`, `balanced`, `strong`) |
| PUT | `/organization/models` | `models:manage` | ✓ | `{allowed_model_ids, default_model_id, confidential_model_ids, ranks}` (*004* : le troisième champ est obligatoire, sous-ensemble des autorisés) ; 409 `model_not_available`, 422 `invalid_model_rules` ; *038* : `ranks`, un modèle autorisé par force ou `null` (celui par défaut) |
| PUT | `/organization/result-export` | `results:manage_export` | ✓ | *022* : `{enabled}`, permettre ou couper l'envoi vers Google dans l'organisation (permis par défaut) ; `ActiveOrganization` ; journalisé avec `{enabled}` seulement |
| PUT | `/organization/result-files` | `results:manage_export` | ✓ | *036* : `{enabled}`, permettre ou couper les fichiers faits d'un résultat, Excel compris (permis par défaut) ; `ActiveOrganization` |
| GET, PUT | `/organization/web` | `web:manage` | ✓ | *037* : `{enabled, only_listed, sites}` et `available` (une clé de moteur existe) ; coupé par défaut ; la liste interdit, ou est la seule permise |
| GET | `/organization/usage` | `spending:manage` | ✓ | *038* : ce mois-ci, exécutions et coût par mode et par ensemble de modèles. Ni personne, ni demande |
| GET | `/organization/spending/me` | `spending:read_own` | ✓ | *013* : ma dépense du mois : dépensé, réservé, limite, reste, renouvellement. Rien sur les autres ni sur l'organisation |
| GET | `/organization/spending` | `spending:manage` | ✓ | *013* : limites enregistrées, plafond par organisation, total et dépense de chaque personne, pour ce mois et le précédent ; les personnes parties sont en un seul montant |
| PUT | `/organization/spending/limits` | `spending:manage` | ✓ | *013* : remplace les trois limites (organisation, chaque Membre, chaque Invité) ; 422 `limit_above_platform_cap`, et rien ne change |
| PUT | `/organization/members/{user_id}/spending-limit` | `spending:manage` | ✓ | *013* : `{limit_usd}`, limite particulière d'une personne, `null` pour la retirer (204) ; 404 `not_found`, 422 `limit_above_platform_cap` |
| GET | `/agents` | `agents:use` | ✓ | `[{name, description}]` : `assistant`, `rag`, `analyst` |
| POST | `/choices` | `agents:use` (+ `kb:read` sur chaque base) | ✓ | *038* : `{message, knowledge_base_ids, mode?, model_id?}` → `ChoiceView` : mode, agent, règle, modèle, coût maximal et ce qu'il couvre, suite proposée, `needs_bases`. Ne lance rien ; la demande part ensuite par la route de l'agent, avec `automatic: true` si Forge a choisi le modèle |
| GET | `/agents/{name}/models` | `agents:use` (+ `kb:read` sur chaque base pour `rag` et `analyst`) | ✓ | modèles utilisables ; *004* : `?knowledge_base_ids=` répété, exigé pour `rag` et `analyst` (1 à `min(RAG_MAX_KNOWLEDGE_BASES, 10)`, sinon 422 `knowledge_bases_required`), refusé pour `assistant` (422 `knowledge_bases_not_supported`) ; réponse avec `confidential_scope` et `not_permitted_for_confidential` |
| POST | `/agents/{name}/invoke` | `agents:use` (+ `kb:read` sur chaque base pour `rag`) | ✓ | `{message, thread_id?, model_id?, knowledge_base_ids?}` → `{thread_id, output, model, rag}` ; *004* : `rag` (`outcome`, `citations`, `partial_access`, `message_id` ; *008* : `searched_question`, la question réellement cherchée si un modèle l'a reformulée) pour l'agent `rag`, `null` pour `assistant` ; *012* : 422 `agent_requires_approval` pour `analyst` |
| POST | `/agents/{name}/stream` | `agents:use` (+ `kb:read` sur chaque base pour `rag` et `analyst`) | ✓ | même corps → flux SSE ; *004* : `step`, `notice`, `final` pour `rag` ; *012* : pour `analyst`, prépare seulement un plan |
| POST | `/analyses/{analysis_id}/approve` | `agents:use` (+ être la personne de l'analyse) | ✓ | *012* : `{document_ids}`, 1 à 20 documents du plan → flux SSE de l'analyse. Accord à usage unique ; bases et modèle vérifiés de nouveau. 404 `conversation_not_found`, 409 `plan_not_pending`, 409 `analysis_already_running`, 422 `documents_not_in_plan` |
| POST | `/analyses/{analysis_id}/refuse` | `agents:use` (+ être la personne de l'analyse) | ✓ | *012* : refuse le plan (204) ; rien n'a été lu et rien ne le sera ; 404 et 409 `plan_not_pending` |
| POST | `/analyses/{analysis_id}/stop` | `agents:use` (+ être la personne de l'analyse) | ✓ | *012* : arrête l'analyse (204, même si elle est déjà finie) ; aucun autre appel au modèle, aucun résultat enregistré ; 404 |
| GET | `/missions/preparation-costs` | `agents:use` | ✓ | *033* : coût maximal d'une préparation, par modèle utilisable. Toute route `/missions` répond 404 `agent_not_found` quand les Missions sont coupées |
| GET | `/missions/{mission_id}` | `agents:use` (+ être la personne de la Mission) | ✓ | *033* : `MissionView`, avec l'offre du moment si le plan peut encore être approuvé ; 404 `conversation_not_found` |
| POST | `/missions/{mission_id}/approve` | `agents:use` (+ être la personne) | ✓ | *033* : `{offer}`, l'empreinte affichée → flux SSE de l'exécution. 409 `plan_not_pending`, `mission_changed`, `run_in_progress`, `spending_limit_reached` ; 409 `no_readable_knowledge_base`, `conversation_model_not_confidential` |
| GET | `/forge` | `agents:use` | ✓ | *040* : les bases d'une nouvelle discussion « Forge », jamais une confidentielle |
| POST | `/forge/answers` | `agents:use`, puis `workflow:launch` | ✓ | *040* : `{workflow_id, message, thread_id?}` → `{answers}`, une par question, `null` si elle n'est pas mot pour mot dans la demande |
| POST | `/forge/actions` | `agents:use`, puis celle de l'action | ✓ | *040* : la personne a ouvert un écran → 201 `{thread_id}` ; rien n'est lancé |
| POST | `/copilot/choice` | lien du copilote | ✓ | *040* : `{question, with_page, …}` → `{forge}` : la sorte de ce qui se fait dans Forge, ou `null` |
| POST | `/missions/{mission_id}/refuse`, `/stop` | `agents:use` (+ être la personne) | ✓ | *033* : 204 ; rien ne démarre, ou plus aucun appel au modèle ne part |
| POST | `/missions/{mission_id}/sending` | `agents:use` (+ être la personne) | ✓ | *037* : `{sending_id, agreed, words?, kept?}`, la réponse à ce que le flux demande d'envoyer, une seule fois ; *044* : `kept`, les lignes gardées d'une liste de courriels, d'événements ou d'appels, toutes par défaut ; 409 `sending_not_pending` sinon |
| GET | `/missions/{mission_id}/sources/{n}` | `agents:use` (+ être la personne) | ✓ | *044* : le courriel ou l'événement cité `[n]`, relu chez Google avec les droits du moment ; `unavailable`, sans raison, s'il ne se lit plus |
| GET | `/missions/{mission_id}/calculations/{n}`, `/calculations/{n}/rows/{row}` | `agents:use` (+ être la personne) | ✓ | *035* : un calcul du résultat, refait avec les droits du moment ; les lignes des fichiers derrière une de ses lignes. 409 `calculation_unavailable` si un document a changé ou n'est plus accessible, sans dire lequel |
| GET | `/missions/{mission_id}/workbook` | `results:download` (+ être la personne) | ✓ | *035* : tous ses calculs dans un fichier Excel, refait à chaque demande et jamais gardé |
| GET, POST | `/conversations/{conversation_id}/messages/{message_id}/exports/check`, `/exports` | `results:export` (+ être la personne) | ✓ | *044* : le résultat d'une Mission peut-il partir, puis un Google Doc ou une feuille créés (201), une confirmation chacun ; mêmes erreurs que la *022* |
| GET | `/missions/{mission_id}/emails` | `agents:use` (+ être la personne) | ✓ | *041* : `EmailBatchView`, le lot préparé ; les états seuls une fois fini, ou si une source n'est plus accessible |
| PUT, DELETE | `/missions/{mission_id}/emails/messages/{n}` | `mail:send` (+ être la personne) | ✓ | *041* : corriger ou retirer un message, avec la `version` affichée ; 409 `emails_changed` si elle a changé |
| POST | `/missions/{mission_id}/emails/send`, `/next`, `/stop` | `mail:send` (+ être la personne) ; `agents:use` pour `/stop` | ✓ | *041* : confirmer le lot affiché, envoyer le message suivant et lui seul, arrêter la suite |
| GET, PUT | `/organization/mail-sending` | `mail:manage_sending` (Propriétaire, Admin) | ✓ | *041* : `off`, `domain` ou `any`, domaine, trois limites qui ne peuvent que baisser |
| GET, POST | `/email-rules`, `/draft`, `/trial`, `/stop-all` ; DELETE `/{rule_id}` | `mail:send` (+ être la personne) | ✓ | *045* : ses règles ; un essai qui n'envoie rien ; activer l'essai affiché (son empreinte, connexion de moins de 10 minutes, sinon 403 `recent_login_required`) ; couper. `/missions/{id}/emails`, `/next` et `/stop` prennent `?by_rule=true` pour le lot qui part sans clic |
| GET, PUT | `/organization/mail-rules` ; POST `/stop-all` | `mail:manage_sending` (Propriétaire, Admin) | ✓ | *045* : permettre (coupé par défaut), voir auteurs et nombres, tout couper |
| GET | `/conversations/{conversation_id}/messages/{message_id}/file` | `results:download` (+ être la personne) | ✓ | *036* : `ResultFileCheck` : confidentiel ou non, titre proposé |
| POST | `/conversations/{conversation_id}/messages/{message_id}/file` | `results:download` (+ être la personne) | ✓ | *036* : `{format: word \| slides, title, with_sources}` → le fichier, refait à chaque demande avec les droits du moment et jamais gardé. 403 `result_files_disabled`, 409 `result_access_lost`, 409 `result_not_a_presentation`, 422 `presentation_too_long` avec `slides`, 500 `result_file_failed` |
| GET | `/methods/draft?mission_id=` | `workflows:use`, `agents:use` (+ être la personne) | ✓ | *039* : textes de la Mission finie et complète, nettoyés (`[…]`), bases, coût maximal de l'aide. Toute route `/methods` répond 404 quand les Missions sont coupées |
| POST | `/methods/variables` | idem | ✓ | *039* : 0 à 5 valeurs qui changent, avec leur question ; rien n'est gardé |
| POST | `/methods` | idem | ✓ | *039* : textes, variables, bases, `confirmed: true` → 201 `MethodDetail` ; 422 si le plan ou une variable ne passe pas. Capacités et dépendances viennent de la Mission, jamais du corps |
| GET, PUT | `/methods/{workflow_id}` | `workflow:manage` | ✓ | *039* : lire, modifier. Un workflow ordinaire y répond 404, comme une méthode sur `/workflows/{id}` |
| GET | `/methods/{workflow_id}/launch` | `workflow:launch` | ✓ | *039* : questions, tâches sans consignes, modèles utilisables, ce qui manque (un nombre de bases, jamais un nom) |
| POST | `/methods/{workflow_id}/launch` | `workflow:launch` | ✓ | *039* : `{model_id, answers}` → conversation « Mission » et plan à approuver, sans appel au modèle ; 409 `method_bases_missing`, `method_capability_unavailable` |
| GET | `/workflows` | `workflows:use` | ✓ | *018*, *020* : mes workflows et ceux partagés avec moi, avec **mes** exécutions qui attendent mon accord. Pour un workflow reçu : nom, description, propriétaire (vide s'il n'y en a plus), bloc et nom des étapes, questions, deux nombres de bases ; jamais une consigne ni une portée |
| POST | `/workflows` | `workflows:use` | ✓ | *018* : `WorkflowInput` (nom, description, modèle, bases, 2 à 6 étapes) → 201 ; 422 `invalid_workflow` (règle et étape), 404 pour une base invisible, 409 `too_many_workflows` |
| GET | `/workflows/administration` | `workflows:administer` | ✓ | *020* : tous les workflows de l'organisation, privés compris : nom, propriétaire, portée, date. Ni description, ni étapes, ni bases, ni exécutions |
| GET | `/workflow-proposals/options` | `workflows:use` | ✓ | *021* : `ProposalOptions` : modèles qui savent rendre une proposition, avec leur coût maximal ; `default_model_id` vide si le défaut ne convient pas |
| POST | `/workflow-proposals` | `workflows:use` | ✓ | *021* : `{need, model_id, max_cost_usd}` → flux SSE. Refus, dans cet ordre et avant tout appel : modèle, 409 `proposal_cost_changed`, 409 `too_many_workflows`, 409 `spending_limit_reached` |
| GET, PUT | `/workflows/{workflow_id}` | `workflow:manage` | ✓ | *018* : lire, modifier (valable au prochain lancement) ; 403 `permission_denied` pour qui peut seulement le lancer, 404 `not_found` pour toute autre personne |
| DELETE | `/workflows/{workflow_id}` | `workflow:delete` | ✓ | *018*, *020* : supprimer, par le propriétaire ou un administrateur (204). Les exécutions de tous finissent, le reste du budget est rendu à chacun |
| PUT | `/workflows/{workflow_id}/owner` | `workflow:assign_owner` | ✓ | *020* : `{user_id}` → `WorkflowAdminItem` ; 422 `person_not_eligible`, la même réponse pour un Invité, une personne d'une autre organisation et une inconnue |
| PUT | `/workflows/{workflow_id}/sharing` | `workflow:manage` | ✓ | *020* : `{shared_with_organization}` → 204 ; les partages nommés restent |
| POST | `/workflows/{workflow_id}/shares` | `workflow:manage` | ✓ | *020* : `{email}` → 201 ; 422 `person_not_eligible`, 409 `workflow_already_shared` |
| DELETE | `/workflows/{workflow_id}/shares/{user_id}` | `workflow:manage` | ✓ | *020* : 204 ; 404 `share_not_found` |
| GET | `/workflows/{workflow_id}/models` | `workflow:launch` | ✓ | *020* : `UsableModels` pour lancer, selon les bases que la personne lit maintenant ; `default_model_id` vide si le modèle du workflow ne lui est pas permis ; 409 `no_readable_knowledge_base` |
| GET | `/workflows/{workflow_id}/launch?model_id=` | `workflow:launch` | ✓ | *018* : `LaunchPreview` : étapes, questions, bases lisibles, modèle, coût maximal, `fingerprint` ; aucun appel, aucune réserve ; 409 `no_readable_knowledge_base` |
| POST | `/workflows/{workflow_id}/runs` | `workflow:launch` | ✓ | *018* : `{model_id, fingerprint, answers}` → flux SSE ; 409 `launch_changed`, `run_in_progress`, `too_many_waiting_runs`, `spending_limit_reached` ; 422 `invalid_answers`, `answers_too_long` |
| GET | `/workflow-runs/{run_id}` | `workflows:use` (+ l'avoir lancée) | ✓ | *018* : `WorkflowRun` ; pour une validation, la liste ou le texte, relus avec les droits du moment |
| POST | `/workflow-runs/{run_id}/approve` | `workflows:use` (+ l'avoir lancée) | ✓ | *018* : `{step_index, document_ids?}` → flux SSE de la suite ; accord à usage unique ; 409 `approval_closed`, `approval_expired`, `run_in_progress`, `access_lost`, `model_not_allowed` ; 422 `documents_not_in_list` |
| POST | `/workflow-runs/{run_id}/refuse`, `/workflow-runs/{run_id}/stop` | `workflows:use` (+ l'avoir lancée) | ✓ | *018* : refuser une validation, arrêter une exécution (204) ; 409 `approval_closed` |
| GET | `/workflow-runs/{run_id}/sources/{n}` | `workflows:use` (+ l'avoir lancée) | ✓ | *018* : `CitationView` d'une source du texte montré ou du résultat, avec les droits du moment |
| GET | `/workflow-runs/{run_id}/exports/check` | `results:export` (+ l'avoir lancée) | ✓ | *022* : `ResultExportCheck` (`allowed`, `reason`, `authorized`) avant la confirmation, sans appel à Google |
| POST | `/workflow-runs/{run_id}/exports` | `results:export` (+ l'avoir lancée) | ✓ | *022* : `ResultExportRequest` (`kind`, `title`, `with_sources`, `confirmation_id`, `result` scellé) → 201 `ResultExportDone` (`url`, `kind`) ; un fichier par confirmation. 404 `workflow_run_not_found` ; 422 `result_not_recognized`, `result_has_no_table`, `result_too_large` ; 403 `result_export_disabled` ; 409 `result_confidential`, `result_access_lost`, `export_not_authorized`, `export_reconnect_required`, `result_export_in_progress` ; 503 `export_refused`, `export_unreachable` (rien n'est parti), `export_uncertain` (le fichier a peut-être été créé) |
| GET, POST | `/workflow-runs/{run_id}/file` | `results:download` (+ l'avoir lancée) | ✓ | *036* : le Word du résultat reçu, renvoyé avec son sceau (`{title, with_sources, result}`) |
| GET | `/knowledge-bases` | `knowledge_bases:use` | ✓ | mes bases (rôle, niveau, nombre de documents) |
| POST | `/knowledge-bases` | `knowledge_bases:use` | ✓ | `{name, level}` (niveau obligatoire) → 201 ; le créateur en est le seul Propriétaire de base |
| GET | `/knowledge-bases/administration` | `knowledge_bases:administer` | ✓ | toutes les bases de l'organisation : métadonnées, membres, volume, `ownerless` ; aucun nom de document |
| POST | `/knowledge-bases/search` | `knowledge_bases:use` (+ `kb:read` sur chaque base) | ✓ | recherche directe `{query, knowledge_base_ids, limit}` → passages ordonnés avec score et adresse ; 503 `embedding_model_unavailable` |
| GET | `/knowledge-bases/{kb_id}` | `kb:read` | ✓ | la base et mes permissions de base |
| PATCH | `/knowledge-bases/{kb_id}` | `kb:manage` | ✓ | renommer |
| PUT | `/knowledge-bases/{kb_id}/level` | `kb:manage`, ou `knowledge_bases:administer` (`administer=True`) | ✓ | changer le niveau (`standard`, `confidential`) |
| DELETE | `/knowledge-bases/{kb_id}` | `kb:manage`, ou `knowledge_bases:administer` (`administer=True`) | ✓ | suppression réelle : documents, passages, tâches, originaux (204) |
| GET | `/knowledge-bases/{kb_id}/members` | `kb:read` | ✓ | membres, rôles de base, `added_as_admin_at` |
| POST | `/knowledge-bases/{kb_id}/members` | `kb:manage`, ou `knowledge_bases:administer` (`administer=True`) pour le rôle `owner` ou pour soi-même | ✓ | ajouter par email (201) ; 409 `already_a_member`, 422 `member_not_eligible` |
| PUT | `/knowledge-bases/{kb_id}/members/{user_id}` | `kb:manage`, ou `knowledge_bases:administer` (`administer=True`) pour donner le rôle `owner` | ✓ | changer un rôle de base ; 409 `last_knowledge_base_owner` |
| DELETE | `/knowledge-bases/{kb_id}/members/{user_id}` | `kb:manage` | ✓ | retirer un membre (204) ; 409 `last_knowledge_base_owner` |
| GET | `/knowledge-bases/{kb_id}/documents` | `kb:read` | ✓ | documents **déposés**, paginés (`before`, `limit` 1 à 100), statuts et compteurs |
| POST | `/knowledge-bases/{kb_id}/documents` | `kb:write` | ✓ | dépôt d'**un** fichier, corps brut en flux, `X-File-Name` (encodé en pourcent), `X-Upload-Batch-Size` → 201 `pending` |
| DELETE | `/knowledge-bases/{kb_id}/documents/{document_id}` | `kb:write` | ✓ | suppression réelle et immédiate (204) |
| GET | `/knowledge-bases/{kb_id}/documents/{document_id}/original` | `kb:read` | ✓ | l'original en pièce jointe (`application/octet-stream`, `nosniff`, CSP `sandbox`, `no-store`) |
| GET | `/knowledge-bases/{kb_id}/documents/{document_id}/drive-link` | `kb:read` | ✓ | *006* : identifiant du fichier (jamais une adresse) si je peux l'ouvrir dans Drive maintenant, sinon `access_removed` |
| GET | `/knowledge-bases/{kb_id}/drive-mounts` | `kb:read` | ✓ | *006* : dossiers branchés : titulaire, statut, dates, compteurs |
| POST | `/knowledge-bases/{kb_id}/drive-mounts` | `kb:write` | ✓ | *006* : brancher un dossier que je peux ouvrir (201) |
| DELETE | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}` | `kb:write` | ✓ | *006* : débrancher, avec suppression réelle des documents (204) |
| POST | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync` | `kb:write` | ✓ | *006* : resynchroniser maintenant (202) ; 429 `drive_sync_too_soon` |
| POST | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover` | `kb:write` | ✓ | *006* : devenir titulaire d'un branchement suspendu |
| GET | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files` | `kb:read` | ✓ | *006* : fichiers que je peux ouvrir dans Drive maintenant, 20 au plus par page |
| GET, DELETE | `/drive/connection` | `drive:manage_own` | | *006* : ma connexion Drive ; la couper |
| POST | `/drive/authorizations` | `drive:connect` dans au moins une organisation | | *006* : prépare l'autorisation (CSRF), cookie `forge_drive_auth` |
| GET | `/drive/authorize`, `/drive/callback` | `drive:manage_own` ; le retour vérifie la session et la demande | | *006* : redirection vers Google, puis retour |
| GET | `/drive/folders` | `drive:connect` dans au moins une organisation | | *006* : mes dossiers Drive, pour en brancher un |
| GET, DELETE | `/drive/export-connection` | `drive:manage_own` | | *022* : mon autorisation d'envoi (`none`, `active`, `reconnect_required`) ; la retirer, ici et chez Google (204), la connexion Drive reste ; 503 `drive_unreachable` si Google ne répond pas, retirée ici quand même |
| POST | `/drive/export-authorizations` | `drive:manage_own` | | *022* : prépare l'autorisation d'envoi (CSRF), cookie `forge_drive_auth` ; rien n'est demandé à Google |
| GET | `/drive/export-authorize` | `drive:manage_own` ; le retour passe par `/drive/callback`, qui suit le but de la demande | | *022* : redirection vers Google (identité et `drive.file` seulement), retour en `?drive_export=` |
| GET | `/configured-agents` | `configured_agents:use` | ✓ | *009* : les agents que je peux utiliser : les miens, ceux partagés avec moi et, avec `agents:use`, ceux partagés avec toute l'organisation. `readable_knowledge_bases` et `total_knowledge_bases` : deux nombres, jamais un nom de base |
| POST | `/configured-agents` | `configured_agents:create` | ✓ | *009* : crée un agent privé (201). Bases : 1 à `min(RAG_MAX_KNOWLEDGE_BASES, 10)`, sinon 422 `knowledge_bases_required`, toutes lisibles par le créateur, sinon la réponse de la première base illisible ; 403 `model_not_allowed` |
| GET | `/configured-agents/administration` | `configured_agents:administer` | ✓ | *009* : tous les agents de l'organisation : nom, type, propriétaire, portée (`private`, `people`, `organization`), date. Ni description, ni instructions, ni bases |
| GET | `/configured-agents/{agent_id}` | `agent:manage` | ✓ | *009* : la configuration entière, pour le propriétaire de l'agent ; une base qu'il ne lit plus a un nom `null` |
| PATCH | `/configured-agents/{agent_id}` | `agent:manage` | ✓ | *009*, *015* : partage avec l'organisation, ou plus, aussitôt ; tout autre champ passe par le brouillon (422) |
| PUT | `/configured-agents/{agent_id}/draft` | `agent:manage` | ✓ | *015* : enregistre le brouillon entier avec l'état ouvert `{version, revision}` ; 409 `draft_changed` ; efface l'essai |
| DELETE | `/configured-agents/{agent_id}/draft` | `agent:manage` | ✓ | *015* : abandonne le brouillon et son essai (204) ; 404 `draft_not_found` |
| POST | `/configured-agents/{agent_id}/publish` | `agent:manage` | ✓ | *015* : le brouillon devient la version de tous, dès le message suivant (une base ajoutée : nouvelles conversations seulement) ; refus de la création, 409 `draft_changed` ou `nothing_to_publish` |
| GET | `/configured-agents/{agent_id}/draft/models` | `agent:manage` | ✓ | *015* : modèles utilisables pour l'essai |
| POST | `/configured-agents/{agent_id}/draft/stream` | `agent:manage` | ✓ | *015* : message d'essai, même corps et même flux que `/stream` ; sans `thread_id`, remplace l'essai précédent |
| DELETE | `/configured-agents/{agent_id}/draft/trial` | `agent:manage` | ✓ | *015* : « Recommencer l'essai » (204) |
| GET | `/configured-agents/{agent_id}/versions`, `…/versions/{number}` | `agent:manage` | ✓ | *015* : les 20 dernières versions, puis une en lecture seule ; base illisible ou supprimée sans nom ; 404 `version_not_found` |
| DELETE | `/configured-agents/{agent_id}/versions/{number}` | `agent:manage` | ✓ | *015* : supprime une ancienne version (204) ; 409 `version_published` |
| POST | `/configured-agents/{agent_id}/versions/{number}/restore` | `agent:manage` | ✓ | *015* : copie une version dans le brouillon ; `left_out` : nombre de bases non reprises ; 409 `draft_changed` ou `no_knowledge_base_left` |
| POST | `/configured-agents/{agent_id}/duplicate` | `agent:manage` | ✓ | *015* : copie privée de la version publiée (201) ; `left_out`, `default_model_dropped` ; 409 `no_knowledge_base_left` |
| DELETE | `/configured-agents/{agent_id}` | `agent:delete` | ✓ | *009* : supprime l'agent (204) ; ses conversations ne peuvent plus continuer |
| PUT | `/configured-agents/{agent_id}/owner` | `agent:assign_owner` | ✓ | *009* : désigne le propriétaire, dont l'éventuel partage nominatif est supprimé ; 422 `person_not_eligible` |
| POST | `/configured-agents/{agent_id}/shares` | `agent:manage` | ✓ | *009* : partage par adresse (201) ; 422 `person_not_eligible` (même réponse pour une personne inconnue ou d'une autre organisation), 409 `agent_already_shared` |
| DELETE | `/configured-agents/{agent_id}/shares/{user_id}` | `agent:manage` | ✓ | *009* : retire un partage (204) ; 404 `share_not_found` |
| GET | `/configured-agents/{agent_id}/models` | `agent:run` | ✓ | *009* : modèles utilisables avec les bases que je peux lire ; `default_model_id: null` si le modèle prévu est inutilisable ; 409 `no_readable_agent_knowledge_base` ou `too_many_agent_knowledge_bases` |
| POST | `/configured-agents/{agent_id}/stream` | `agent:run` | ✓ | *009* : `{message, thread_id?, model_id?}` → flux SSE de `rag`. Les bases viennent de l'agent, jamais de la requête. Nouvelle conversation sur plus de bases lisibles que `RAG_MAX_KNOWLEDGE_BASES` : 409 `too_many_agent_knowledge_bases` |
| GET | `/conversations/{conversation_id}/messages/{message_id}/citations/{n}` | `configured_agents:use` (+ propriétaire de la conversation) | ✓ | `CitationView` : `available` (texte, nom, adresse et, *026*, nom de la base pour qui peut le connaître, relus maintenant), `document_deleted` ou `access_removed` (sans texte) ; 403 `not_a_knowledge_base_member` pour un Propriétaire ou Admin non membre |
| POST | `/conversations/{conversation_id}/attachments` | `attachments:add` (+ auteur de la conversation) | ✓ | *017* : corps brut, `X-File-Name`, `X-Attachment-Level` (obligatoire) → 201 `AttachmentAdded` ; conversation `rag` ou agent configuré seulement, sinon 404 `conversation_not_found` |
| POST | `/knowledge-bases/{kb_id}/documents/from-attachment` | `kb:write` (+ auteur de la conversation) | ✓ | *047* : `{conversation_id, attachment_id}` → 201 `Document` : la copie d'un fichier joint, indexée comme un dépôt. 409 `attachment_confidential` hors d'une base confidentielle |
| POST | `/agents/rag/attachments`, `/configured-agents/{agent_id}/attachments` | `attachments:add` (+ droits du premier message) | ✓ | *017* : le premier fichier crée la conversation, sans appel au modèle ni réserve ; `rag` : 0 à 10 bases |
| GET | `/photo-readings/offer?level=` | `attachments:add` | ✓ | *048* : `PhotoOffer` : le modèle permis pour ce niveau, et le coût maximum. Aucun appel |
| POST | `/photo-readings` | `attachments:add` | ✓ | *048* : corps brut d'un JPEG ou PNG, mêmes en-têtes qu'un fichier joint → `PhotoTable`, à vérifier par la personne. Un appel, rien n'est gardé. 422 `photo_expected`, `photo_without_table`, `attachment_not_read` |
| GET | `/agent-guide` | `configured_agents:create` | ✓ | *049* : `GuideState` : l'assistant que je prépare, `null` sans aucun |
| POST | `/agent-guide` | `configured_agents:create` | ✓ | *049* : rien (première question, sans appel), `request`, ou `message_id` d'une réponse (sa demande seule). 409 `guide_exists` sans `replace` |
| POST | `/agent-guide/answers` | `configured_agents:create` | ✓ | *049* : la question suivante ou la fiche. Un appel. 409 `guide_changed`, 503 `guide_failed` |
| POST | `/agent-guide/back` | `configured_agents:create` | ✓ | *049* : la question d'avant, sans appel |
| PUT | `/agent-guide/draft` | `configured_agents:create` | ✓ | *049* : la fiche modifiée, contrôlée comme tout agent |
| POST | `/agent-guide/agent` | `configured_agents:create` | ✓ | *049* : l'agent privé, créé une seule fois |
| DELETE | `/agent-guide` | `configured_agents:create` | ✓ | *049* : 204 |
| GET, DELETE | `/conversations/{conversation_id}/attachments`, `…/attachments/{attachment_id}` | `conversations:manage_own` (+ auteur) | ✓ | *017* : `AttachmentList` (fichiers, volume personnel et limite) ; suppression réelle (204) |
| GET | `/conversations/{conversation_id}/attachments/{attachment_id}/original` | `conversations:manage_own` (+ auteur) | ✓ | *017* : l'original, toujours un téléchargement |
| POST | `/copilot/links` | `copilot:use` (dans une organisation au moins) | | *042* : `CopilotLinkCreate {name, challenge}` → 201, code valable 2 minutes et une seule fois ; 5 liens au plus (409 `copilot_links_limit`) |
| GET, DELETE | `/copilot/links`, `…/links/{link_id}` | `copilot:manage_own` | | *042* : mes navigateurs reliés ; en couper un |
| POST | `/copilot/claim` | exemptée (le code et son secret sont la preuve) | | *042* : l'extension échange le code contre son jeton ; un seul refus, `copilot_link_invalid` |
| DELETE | `/copilot/link` | lien du copilote | | *042* : l'extension coupe son propre lien |
| GET | `/copilot/organizations` | lien du copilote | | *042* : mes organisations où `copilot:use` est permis |
| GET | `/copilot/setup` | lien du copilote + `copilot:use` | ✓ | *042* : réglage, sites interdits, mes bases ; *043* : ce lien peut-il agir, et sur quels sites |
| POST | `/copilot/models`, `/copilot/citation` | lien du copilote + `copilot:use` | ✓ | *042* : modèles permis pour cette page et ces bases ; un passage de base relu, sans aperçu |
| POST | `/copilot/ask` | lien du copilote + `copilot:use` | ✓ | *042* : une question, avec ou sans page → flux SSE de l'agent `rag` ; tout refus arrive avant le premier événement |
| POST | `/copilot/actions` | lien `may_act` + `copilot:act` | ✓ | *043* : demande, page et éléments → au plus dix gestes proposés, chacun avec son origine ; rien n'est fait ni gardé |
| POST | `/copilot/actions/done` | lien `may_act` + `copilot:act` | ✓ | *043* : ce qui a été fait, en nombres → historique et journal |
| GET, PUT | `/organization/copilot/actions` | `copilot:manage` | ✓ | *043* : `{enabled, sites}`, coupé et vide par défaut |
| PUT | `/organization/copilot` | `copilot:manage` | ✓ | *042* : `off`, `standard` (sans page confidentielle) ou `confidential` |
| GET, PUT | `/organization/copilot/sites` | `copilot:manage` | ✓ | *042* : sites où le copilote ne lit rien, en plus de la liste fixe |
| GET | `/previews/{preview_id}` | `configured_agents:use` (+ droit de télécharger l'original, relu à chaque image) | ✓ | *028* : `image/jpeg`, `no-store`, `nosniff`, sans cookie ; 403 comme l'original d'une base, 404 `preview_not_found` pour tout le reste |

Cette table reflète l'inventaire des routes (`iter_route_contexts`, `backend/tests/route_requests.py`) et leurs permissions déclarées : `require("perm")`, `require_authenticated("perm")`, `require_kb("kb:…", administer=…)` ou `require_agent("agent:…")` (`tests/api/test_route_protection.py`). La spec 004 ajoute 17 routes (les onze de `routes/knowledge_bases.py`, la recherche de `routes/search.py`, les quatre de `routes/documents.py` et l'ouverture d'une citation de `routes/conversations.py`) et en modifie 5 (`GET` et `PUT /organization/models`, `GET /agents/{name}/models`, `invoke`, `stream`). `routes/search.py` est inclus dans `main.py` **avant** `routes/knowledge_bases.py`, et `/administration` est déclarée avant `/{kb_id}` : sinon « search » ou « administration » serait lu comme un identifiant (422).

La matrice des permissions est dans `backend/app/core/authz.py`, seul endroit où les rôles sont nommés :

| Permission d'organisation | Propriétaire | Admin | Membre | Invité |
|---|:-:|:-:|:-:|:-:|
| `knowledge_bases:use` (bases, recherche, condition pour être membre d'une base) | ✅ | ✅ | ✅ | ❌ |
| `knowledge_bases:administer` (vue de gestion, supprimer, désigner un Propriétaire de base, s'ajouter, changer le niveau) | ✅ | ✅ | ❌ | ❌ |
| `agents:use` (agents, dont `rag` et l'Analyste sur les bases dont on est membre) | ✅ | ✅ | ✅ | ❌ |
| `workflows:use` (créer ses workflows, lancer les siens et ceux que l'on a reçus ; *018*, *020*) | ✅ | ✅ | ✅ | ❌ |
| `workflows:administer` (vue de gestion, supprimer, désigner un propriétaire ; *020*) | ✅ | ✅ | ❌ | ❌ |
| `members:read`, `members:manage` (membres et invitations, pour les rôles Membre et Invité) | ✅ | ✅ | ❌ | ❌ |
| `admins:manage`, `owners:manage` (donner ou retirer le rôle Admin, Propriétaire) | ✅ | ❌ | ❌ | ❌ |
| `models:read`, `models:manage` (dont les modèles permis pour le confidentiel), `audit:read` | ✅ | ✅ | ❌ | ❌ |
| `spending:read_own` (voir sa propre dépense ; *013*) | ✅ | ✅ | ✅ | ✅ |
| `spending:manage` (dépense de l'organisation et de chacun, limites) | ✅ | ✅ | ❌ | ❌ |
| `drive:connect` (connecter son propre Drive ; le couper reste possible à tous) | ✅ | ✅ | ✅ | ❌ |
| `configured_agents:use` (agents dont on est propriétaire ou nommément destinataire, citations de ses conversations ; *009*) | ✅ | ✅ | ✅ | ✅ |
| `configured_agents:create` (créer un agent, en être propriétaire) | ✅ | ✅ | ✅ | ❌ |
| `configured_agents:administer` (vue de gestion, supprimer, désigner un propriétaire) | ✅ | ✅ | ❌ | ❌ |

| Permission de base (`KB_ROLE_PERMISSIONS`) | Propriétaire de base (`owner`) | Éditeur (`editor`) | Lecteur (`reader`) |
|---|:-:|:-:|:-:|
| `kb:read` : voir la base, ses membres, documents et statuts ; recherche ; agent RAG ; citations ; originaux | ✅ | ✅ | ✅ |
| `kb:write` : déposer et supprimer des documents ; brancher, resynchroniser, reprendre et débrancher un dossier Drive | ✅ | ✅ | ❌ |
| `kb:manage` : membres, renommer, niveau, supprimer la base | ✅ | ❌ | ❌ |

Aucune permission ne donne la lecture d'une base dont on n'est pas membre : **l'admin gère sans lire**. S'ajouter à une base (`knowledge_bases:administer`) est journalisé `knowledge_base.admin_access` et affiché à tous ses membres (`added_as_admin_at`). Aucune route n'écrit le catalogue.

| Action sur un agent configuré (`agent_actions`, *009*) | Propriétaire de l'agent | Partagé nommément | Partagé avec l'organisation (`agents:use`) | `configured_agents:administer` |
|---|:-:|:-:|:-:|:-:|
| `agent:run` : l'interroger, avec ses propres droits sur les bases | ✅ | ✅ | ✅ | ❌ |
| `agent:manage` : lire ses instructions, le modifier, l'essayer, le publier, lire ses versions, le dupliquer (*015*), le partager | ✅ (avec `configured_agents:create`) | ❌ | ❌ | ❌ |
| `agent:delete` : le supprimer | ✅ | ❌ | ❌ | ✅ |
| `agent:assign_owner` : désigner son propriétaire | ❌ | ❌ | ❌ | ✅ |

| Action sur un workflow (`workflow_actions`, *020*) | Propriétaire | Partagé nommément ou avec l'organisation | `workflows:administer` |
|---|:-:|:-:|:-:|
| `workflow:launch` : le lancer, avec ses propres bases, droits Drive, modèles et budget | ✅ | ✅ | ❌ |
| `workflow:manage` : lire ses consignes, le modifier, le partager | ✅ | ❌ | ❌ |
| `workflow:delete` : le supprimer | ✅ | ❌ | ✅ |
| `workflow:assign_owner` : désigner son propriétaire | ❌ | ❌ | ✅ |

Tout demande `workflows:use` : un Invité n'a jamais de workflow, même s'il en était propriétaire avant.

**Invité** (*009*, [ADR-0012](adr/0012-acces-agents-configures-et-lecteur-invite.md)) : il n'a ni `agents:use` ni `knowledge_bases:use`. Il interroge les agents partagés nommément avec lui, sur les bases dont il est membre, et ouvre les passages cités. Il peut être membre d'une base, comme Lecteur seulement (`assignable_kb_roles`). Il n'accède ni aux agents intégrés, ni à la liste des bases ou des documents, ni aux originaux, ni à la recherche directe, ni aux documents venus de Drive.

Le corps de `invoke` et `stream` refuse tout champ inconnu (422), donc tout réglage de génération (`temperature`, etc.). Refus du modèle, en JSON avant toute exécution : 403 `model_not_allowed` (une seule réponse pour un modèle inconnu, non autorisé, indisponible ou incompatible), 403 `model_not_confidential` ; 409 `conversation_model_fixed`, `conversation_model_unavailable`, `default_model_unavailable`, `no_usable_model`, `no_confidential_model`, `conversation_model_not_confidential`. Propres au RAG : 422 `knowledge_bases_required` (bases absentes, vides, en double ou trop nombreuses), 422 `knowledge_bases_not_supported` (bases données à `assistant`), 409 `conversation_knowledge_bases_fixed`, 409 `no_readable_knowledge_base`, 503 `embedding_model_unavailable`, et 422 de validation pour une question de plus de 2 000 caractères.

**Limite de dépense** (*013*) : une fois tous les droits et le modèle contrôlés, l'ouverture est la dernière étape de la transaction qui crée la conversation. Elle réserve le premier appel nécessaire : la réponse pour `rag` et les agents configurés, le premier appel pour `assistant` et pour l'Analyste. Limite atteinte : 409 `spending_limit_reached` avec `spending`, sans aucun montant ; rien n'est créé, aucun modèle n'est appelé. Compte indisponible : 500 `agent_error`. La taille réservée vient des messages et d'une place fixe pour les passages, jamais de ce que la recherche trouve. En route, `rag` saute les étapes facultatives refusées ; `assistant` s'arrête entre deux appels, après avoir laissé finir ceux de ses sous-agents ; la préparation de l'Analyste s'arrête sans plan (`error` `spending_limit_reached`).

L'accord donné à un plan réserve en une fois tout ce que l'analyse peut encore coûter : le maximum du plan moins sa préparation. Refus : 409 `spending_limit_reached`, avec `needed_usd`, et `available_usd` seulement si la limite est celle de la personne ; le plan attend toujours. Une analyse lancée va à son terme, même si une limite baisse. Le reste est rendu à la fin, quelle qu'elle soit.

**Flux d'un appel payant** (*013*, [ADR-0015](adr/0015-compteur-de-depense-de-la-plateforme.md)) : un agent ne reçoit qu'un `MeteredModel`, jamais le modèle nu.

1. **Mesurer** : coût maximal de l'appel, d'après sa taille (messages et outils) et sa sortie maximale (16 000 tokens, ou `LLM_MAX_TOKENS` s'il est plus bas).
2. **Réserver** (`spending.reserve`), dans une transaction courte : verrou de la plateforme, puis contrôle de la personne, de l'organisation et de la plateforme. Un refus n'écrit rien et nomme la première limite atteinte dans cet ordre.
3. **Appeler**, sans connexion ni verrou. Un refus non facturé (429, ou 5xx de Google) est rejoué deux fois au plus, sur la même réserve, sauf pour l'Analyste, qui a ses propres essais.
4. **Régler** (`spending.settle`) au coût réel, une seule fois, même si la page s'est fermée. Appel coupé, usage non déclaré ou règlement impossible : toute la réserve reste comptée.

| Limite | Valeur de départ | Qui la change |
|---|---|---|
| Organisation, chaque Membre (Propriétaires et Admins compris), chaque Invité | 50 $, 10 $, 2 $ | Propriétaire ou Admin |
| Limite particulière d'une personne | aucune ; remplace celle de son rôle, retirée si le rôle change | Propriétaire ou Admin |
| `ORGANIZATION_MONTHLY_CAP_USD`, `PLATFORM_MONTHLY_CAP_USD` | 100 $, 200 $ | l'exploitant, dans `.env` |

Le mois est le mois civil à Paris, et l'appel compte dans le mois où il a été réservé. Un modèle de la plateforme (`local`) n'ouvre aucun compte et reste utilisable à 0 $. Un modèle payant sans prix connu n'est proposé à aucun agent. Les montants sont calculés par Forge : la facture du fournisseur fait foi. LangGraph Studio n'est pas compté, et une campagne d'évaluation a son propre plafond.

### Protocole SSE (`/agents/{name}/stream`, `/configured-agents/{agent_id}/stream`, `/analyses/{analysis_id}/approve`, `/workflows/{workflow_id}/runs`, `/workflow-runs/{run_id}/approve` et `/workflow-proposals`)

Tous les refus (401, 403, 404 agent, organisation, base ou conversation, 409, 422, refus du modèle, 503 du service d'embeddings) arrivent en JSON **avant** l'ouverture du flux. Une fois le flux ouvert :

| event | data | Quand |
|---|---|---|
| `metadata` | `{"thread_id": uuid, "model": {"id", "display_name", "provider"}, "answer_id": uuid}` | premier événement : la conversation et son modèle ; *025* : `answer_id`, pour `rag` et les agents configurés, est l'identifiant que recevra la réponse si elle est enregistrée (`final.message_id`) |
| `notice` | `{"code": "partial_access", "readable": N, "total": M}` | `rag` seulement : des bases de la conversation ne sont plus lisibles |
| `notice` | `{"code": "drive_excluded", "reason": "drive_not_connected" \| "drive_reconnect_required" \| "drive_unreachable" \| "drive_unavailable" \| "drive_not_permitted"}` | `rag` et agents configurés (*006*, *009*) : un dossier Drive est branché sur une base de la conversation, et la connexion Drive de la personne n'est pas utilisable ou son rôle dans l'organisation n'a pas `drive:connect` (`drive_not_permitted`) ; une fois, avant les `step`, ou juste après la recherche si Google vient de refuser l'accès pendant les vérifications ; ne dépend jamais de la question |
| `notice` | `{"code": "spending_limit_reached", "spending": SpendingRefusal}` ou `{"code": "answer_truncated"}` (*013*) | `assistant` seulement : arrêté entre deux appels par une limite de dépense, ou réponse coupée à sa longueur maximale ; le texte déjà envoyé reste, puis `done` |
| `step` | `{"name": "retrieval", "status": "start"}`, puis `{"name": "retrieval", "status": "end", "passages": k, "documents": d}`, `{"name": "generation"}` (seulement s'il y a des passages), `{"name": "verification"}` ; *008* : `{"name": "contextualization"}`, `{"name": "rephrasing"}`, et `query` au début d'une recherche dont le texte vient du modèle ; *026* : `{"name", "status": "skipped"}`, sans la cause, pour une étape restée sans résultat alors que la réponse continue | `rag` seulement : étapes du graphe |
| `token` | `{"text": str}` | fragment de réponse : agent principal d'`assistant` ; nœud `generate` seul pour `rag` (brouillon, marqueurs compris) |
| `tool` | `{"name": str, "status": "start"\|"end"\|"skipped"}` (*026* : `skipped`, l'outil a échoué ou n'existe pas) | `assistant` seulement : appel d'outil (y compris `task` pour les sous-agents) |
| `final` | `{"text", "outcome", "citations": [CitedSource], "message_id", "searched_question", "truncated", "blocks": [AnswerBlock]}` (*027* : `blocks`) | `rag` seulement, après l'écriture de l'échange : la réponse **vérifiée**, qui **remplace** toujours le texte diffusé |
| `error` | `{"code": "model_unavailable"\|"agent_error", "message": str}` | échec pendant l'exécution : `model_unavailable` pour une erreur du fournisseur, `agent_error` pour toute autre exception. `message` est générique ; l'interface affiche son propre message. Pour `rag`, `error` vient **sans** `final` et sans message enregistré |
| `done` | `{}` | dernier événement |

**Analyste** (*012*) : deux flux. La préparation finit par `plan`, ou par `final` (`no_documents`) si rien n'est à lire ; l'analyse, ouverte par l'accord, finit par `final`. Dans les deux, `metadata`, `notice`, `error` et `done` gardent leur forme. Le code `drive_may_be_missing` s'ajoute aux `notice` ; `analysis_access_lost`, `analysis_model_not_allowed` et `analysis_stopped` s'ajoutent aux `error`, ainsi que `spending_limit_reached`, avec `spending` (*013*, préparation). Trois événements ont leur propre forme (`schemas/analyses.py`), lue à part par l'interface (`AnalysisEvent`) :

| event | data | Quand |
|---|---|---|
| `step` | `{"step": "understand" \| "search" \| "select" \| "write" \| "verify"}`, ou `{"step": "read", "documents_read": n, "documents_total": m}` | avant chaque étape |
| `plan` | `AnalysisPlan` : identifiant, compréhension, documents, modèle, coût maximal, limites, avertissements, expiration | fin de la préparation |
| `final` | `AnalysisFinal` : `RagFinal` sans `searched_question`, plus `readings`, `limits`, `incomplete` et `truncated` ; *027* : `blocks` compris | résultat enregistré, ou aucun document |

L'Analyste n'envoie jamais de `token`.

**Missions** (*033*) : deux flux, sur les mêmes rails (`api/plan_runs.py`). La préparation (`POST /agents/mission/stream`) finit par `mission` (`MissionView` : un plan, des questions, ou pourquoi il n'y a pas de plan) ; si le modèle n'a pas su faire un plan, par `error` `mission_not_planned` avec `problems`, liste fermée. L'exécution, ouverte par l'accord, envoie `step` (`{"task": n, "state": …, "documents_read"?, "documents_total"?}`) à chaque changement d'une tâche, `revision` (*034* : `{"items", "causes", "added"}`) quand des tâches sont ajoutées après celles du plan, puis `final` (`MissionFinal` : résultat vérifié, état final, ce qui manque et pourquoi, état de chaque tâche, lectures, limites). `final.calculations` (*035*) nomme les calculs que le texte cite, par leur numéro. Codes propres : `mission_access_lost`, `mission_model_not_allowed`, `mission_stopped`, et *035* `mission_table_too_large`, `mission_no_table`, `mission_not_calculable`.

**Sources envoyées** (*026*, `CitedSource`) : numéro, passage, document, adresse et base, **jamais le texte du passage**, lu seulement à l'ouverture. `knowledge_base_name` vient de `services/shown_sources.py`, seul endroit qui donne ce nom : à qui a `knowledge_bases:use` **et** est membre de la base au moment de l'envoi. Un Invité ne le reçoit donc jamais. Il n'est ni gardé, ni journalisé ; s'il ne peut pas être lu, il manque et la réponse part quand même.

**Graphiques d'une réponse** (*027*, `AnswerBlock`) : les réponses sur documents, directes ou en flux, l'Analyste, le résultat d'un workflow et son texte à valider portent `blocks`, un par tableau et dix au plus. `services/answer_blocks.py` les calcule à partir du texte **vérifié** et des seuls passages **cités**, sans modèle ni base de données. Chaque nombre d'une colonne doit être retrouvé dans sa source, sinon la colonne entière est refusée. Un bloc donne la ligne du tableau, ses cases et leurs valeurs, jamais un nom, un passage ni une adresse. Il n'est ni gardé ni journalisé : un texte à valider rouvert le recalcule. L'interface ne dessine que si le bloc dit la même chose, case par case, que le tableau affiché. L'agent `assistant` n'en a pas.

**« Répondre avec un tableau »** (*027*) : `as_table`, vrai ou faux seulement (422 sinon), dans la demande faite à `rag` ou à un agent configuré ; sans effet pour l'assistant et l'Analyste. Il ajoute un texte fixe de Forge (`TABLE_RULE`, `agents/rag/prompts.py`) à la fin du message système de chaque rédaction, seconde comprise, et jamais à la recherche. Il ne vaut que pour une question, compte dans la réserve de dépense, et n'est ni affiché, ni gardé. Il ne change aucune vérification des sources.

**Workflows** (*018*) : un flux par lancement et un par accord. `notice` (`drive_excluded`) et `done` gardent leur forme ; les autres ont la leur (`schemas/workflows.py`), lue à part par l'interface (`WorkflowEvent`). Une étape est désignée par sa position, à partir de 0 :

| event | data | Quand |
|---|---|---|
| `metadata` | `{"run_id", "steps": [{"block", "name"}], "model"}` | premier événement |
| `step` | `{"step_index", "block": "search" \| "write"}`, ou `{"step_index", "block": "read", "documents_read": n, "documents_total": m}` | début de l'étape, puis chaque document lu |
| `approval` | `WorkflowRun` : étape, heure limite, liste ou texte avec ses sources et, depuis la *027*, ses `blocks`, montants dépensé et mis de côté | l'exécution attend ; le flux finit |
| `final` | `WorkflowFinal` : texte, sources, lecture de chaque document, limites, `incomplete`, `truncated`, `failed_step`, coût, `blocks` (*027*), `seal` (*022* : sceau HMAC du résultat pour cette exécution, cette personne et cette organisation, `null` sans clé Drive ; jamais journalisé) | résultat, texte précédent après une panne, ou aucun document. *022* : l'interface le renvoie tel quel pour l'envoyer vers Google ; il doit redonner exactement le JSON scellé (`frontend/src/lib/workflowFinal.case.json`, lu par pytest et vitest) |
| `error` | `{"code": "model_unavailable" \| "agent_error" \| "access_lost" \| "model_not_allowed" \| "run_stopped", "message", "step_index"}` | fin sans résultat |

Un workflow n'envoie jamais de `token`.

**Proposition d'un workflow** (*021*, `POST /workflow-proposals`) : `metadata` (`{"model"}`), puis `final` (`ProposalFinal` : `proposal`, `precisions` ou `impossible`) ou `error` (`proposal_rejected`, `model_unavailable`, `agent_error`, `access_lost`, `model_not_allowed`), puis `done`. Rien n'est envoyé avant la fin du contrôle : une réponse rejetée ne montre rien.

**Arrêter** (*025*) : l'interface ferme le flux et le serveur annule l'exécution (`interrupted`). Aucune route n'est ajoutée. Comme l'échange de `rag` est écrit juste avant `final`, il peut exister alors que la personne l'a arrêté : l'interface envoie donc `stopped_answer_ids` (50 au plus) avec chaque question suivante, et la lecture de l'historique écarte ces échanges dans la requête SQL. Ce champ ne donne aucun droit : il ne peut que raccourcir la mémoire de sa propre conversation, et un identifiant inconnu ou d'une autre personne n'a aucun effet.

Les tokens produits par les sous-agents (namespaces imbriqués) ne sont pas diffusés. Aucune connexion du pool n'est tenue pendant le flux. L'interface ne garde jamais le brouillon d'un flux qui se termine sans `final` valide.

`POST /agents/{name}/invoke` suit le même schéma : décision du modèle, conversation contrôlée ou créée et transaction validée (connexion rendue au pool) **avant** l'appel au modèle. Une erreur du fournisseur y répond 503 `model_unavailable`, toute autre exception 500 `agent_error`, journalisées comme pour le flux. `RunResponse.incomplete` (*013*) dit une réponse incomplète : `spending_limit` (arrêt entre deux appels, `output` garde le texte déjà écrit pour ce message) ou `max_output`.

**Fichiers joints** (*017*) : `notice` `{"code": "attachments_not_ready", "count": N}`, avec `rag` et les agents configurés, juste après `metadata` : N fichiers joints ne sont pas encore lus. Il ne dépend jamais de la question. Une source prise dans un fichier joint porte `attachment: true`, sans base.

**Fichiers lus en partie** (*047*) : `notice` `{"code": "attachments_partly_read", "read": N, "total": M}`, juste avant `final` : N extraits sur M ont été donnés au modèle.

## Passerelle modèles et confidentialité (specs 003 et 004, ADR-0004)

- **Catalogue** (`app/core/llm/catalog.py`) : un tuple immuable d'entrées versionné dans le code, `anthropic:claude-opus-5-5` (défaut de la plateforme, `LLM_MODEL`), les modèles actuels de Claude, Gemini et GPT (18 entrées au total, relevées le 2026-12-22, dont Gemini 3.5 Flash, retirée ; les quatre GPT-6 sans appels d'outils, car OpenAI les réserve à son API Responses, ce qui reste à vérifier pour GPT-6.3 Astra) et `ollama:qwen3:1.7b` (local, sans appels d'outils, donc non proposé à `assistant`, mais utilisable par `rag`, qui n'exige aucune capacité). Une entrée n'est jamais supprimée : on la retire (`retired=True`). Son état (`available`, `provider_not_configured`, `retired`) se calcule depuis `Settings`, sans appel réseau.
- **Construction** (`app/core/llm/factory.py`) : `get_chat_model(entry, settings)` est le seul constructeur et le seul module qui importe les paquets des fournisseurs. Il ne pose jamais `temperature`, `top_p`, `tool_choice` ni budget de réflexion.
- **Règles de l'organisation** : `organizations.allowed_model_ids` (1 à 50), `default_model_id` (parmi les autorisés) et, depuis la 004, `confidential_model_ids` (sous-ensemble des autorisés, `CHECK`), sous le RLS existant. Une nouvelle organisation, comme une organisation migrée par la 0004, permet pour le confidentiel ses modèles autorisés dont les données restent sur la plateforme (`data_destination == "platform"`, les modèles `ollama:`). Le corps du `PUT` fait foi ; un modèle retiré des autorisés sort de la liste.
- **Décision unique** (`app/services/model_gateway.py::decide`) : fonction pure, appelée seulement par les routes d'agents, avant toute création de conversation et tout appel au modèle. Depuis la 008, une question RAG la rappelle avant une recherche qui suit un appel au modèle, seulement pour écarter les bases devenues confidentielles : le modèle ne change pas. Elle combine les règles, le catalogue, la configuration, les capacités exigées par l'agent, le choix de l'utilisateur, le modèle déjà fixé sur la conversation et, depuis la 004, `confidential: bool`. La route calcule ce booléen à partir des **seuls niveaux** des bases lisibles du périmètre : une base confidentielle suffit (le niveau le plus strict décide). Elle ne reçoit aucun contenu, donc un message ou un document ne peut changer ni de modèle ni de périmètre. Jamais de repli silencieux sur un autre modèle, y compris quand le niveau d'une base change pendant une conversation (409 `conversation_model_not_confidential`).
- **Erreurs de fournisseur** (`app/core/llm/errors.py::classify_provider_error`) : dix catégories fermées, lues sur la hiérarchie `ModelError`, sur `ollama.ResponseError` et sur les exceptions natives de la chaîne de causes ; jamais sur le texte de l'exception.

## Bases de connaissances, dépôt et stockage (spec 004)

- **Bases et membres** (`services/knowledge_bases.py`) : une base appartient à une organisation, a un niveau (`standard` ou `confidential`, choisi à la création, sans valeur par défaut) et des membres avec un rôle de base. Le nom n'est pas unique. Invariant « au moins un Propriétaire de base » (409 `last_knowledge_base_owner`). Un membre d'une base est membre de l'organisation (clé étrangère composite vers `memberships`) ; quitter l'organisation, en être retiré ou passer Invité retire ses adhésions (`kb_member.lost`) et peut laisser une base sans propriétaire (`knowledge_base.ownerless`).
- **Dépôt** (`services/documents.py`, `services/file_checks.py`) : un fichier par requête, reçu en flux dans `data/staging/` (coupé à `UPLOAD_MAX_FILE_BYTES` + 1 octet, rien n'est gardé). Contrôles avant toute création : nom (`X-File-Name`, jamais dans l'URL), type réel par signature binaire (PDF, PNG, JPEG, TIFF, OOXML par le répertoire central, sans décompresser) ou texte valide (UTF-8 ou Windows-1252, aucun octet de contrôle interdit), taille, nombre de fichiers du lot, quota de l'organisation, doublons de nom ou de contenu dans la base. Le document `pending` et sa tâche `ingestion_jobs` sont créés dans la même transaction.
- **Stockage** (`services/storage.py`, `OriginalStore`) : `ORIGINALS_DIR/<organization_id>/<document_id>` (par défaut `data/originals/`), après un renommage atomique depuis le transit ; le nom donné par l'utilisateur n'est qu'une colonne. La suppression efface d'abord les lignes (passages et tâche en cascade), puis le fichier ; un fichier verrouillé sous Windows est laissé au balayage des orphelins du worker. Les transits de plus d'une heure sont purgés au démarrage de l'API.
- **Téléchargement** : toujours en pièce jointe (`Content-Disposition: attachment`), jamais rendu par le navigateur ; un original détruit pour contenu dangereux n'est plus téléchargeable.

## Ingestion (spec 004, ADR-0005)

- **File** : table `ingestion_jobs` (RLS forcé). Le seul accès qui traverse les organisations est `app_claim_ingestion_job(p_now, p_lease_seconds, p_max_attempts)`, `SECURITY DEFINER` possédée par `forge_dispatcher` (`NOLOGIN`, politique sur `ingestion_jobs` seulement), appelable par `forge_worker` seul : plus ancienne tâche libre, `FOR UPDATE SKIP LOCKED`, bail daté par l'horloge de l'application ; elle ne rend que des identifiants. Bail renouvelé toutes les 30 s ; une tâche au bail expiré est reprise, dans la limite de `INGESTION_MAX_ATTEMPTS`.
- **Worker** (`python -m app.ingestion.worker`, rôle `forge_worker`, `DATABASE_WORKER_URL`, boucle selector) : refuse de démarrer sans les modèles locaux ; ne réserve aucune tâche tant que le service d'embeddings ne répond pas (une panne ne consomme aucune tentative). Par document, sous l'organisation du document : contrôles préalables (`archive_limits` : entrées et taille décompressée déclarées, mot de passe, pages), lecture, découpage, embeddings par lots de 8, écriture tout ou rien en une transaction. Un document supprimé pendant son traitement n'est jamais écrit. Raisons d'erreur fermées : `password_protected`, `unreadable`, `no_text`, `too_long`, `dangerous_content` (original détruit, `document.rejected_dangerous`), `timeout`, `internal_error`.
- **Enfant de lecture** (`reader_process.py`, `multiprocessing` `spawn`) : Docling (`docling_reader.py`), avec `HF_HUB_OFFLINE` et `TRANSFORMERS_OFFLINE`, une garde qui refuse toute connexion, une priorité abaissée et 2 fils ; démarré au premier document, réutilisé, tué et recréé après un plantage, un délai dépassé (`READ_TIMEOUT_SECONDS`, horloge injectée) ou `READER_RECYCLE_AFTER` documents, arrêté après `READER_IDLE_SECONDS` sans document. Docling ne voit que `<document_id>.<ext>`, jamais le nom d'origine.
- **Découpage** (`chunker.py`, fonction pure sur un `ParsedDocument`) : titres, paragraphes, listes et tableaux avec leur page ; au plus `CHUNK_MAX_TOKENS` tokens du tokeniseur de bge-m3, chevauchement d'au moins une phrase et au plus `CHUNK_OVERLAP_TOKENS` dans une même section, aucune phrase coupée, tableau découpé par groupes de lignes avec l'en-tête répété. Chaque passage garde son chemin de titres et son adresse (`page`, `slide`, `sheet` ou `none`).
- **Service d'embeddings** (`python -m app.ingestion.embedding_service`) : seul processus qui charge bge-m3 (`BAAI/bge-m3`, révision figée `EMBEDDING_MODEL_REVISION`, float32, CPU, 2 fils, 1 024 dimensions, vecteurs normés). Aucun accès à la base, aucun état, aucun texte journalisé. Il écoute sur `EMBEDDING_SERVICE_HOST:EMBEDDING_SERVICE_PORT` (IPv4 de boucle locale seulement, 127.0.0.1:8001 par défaut) ; l'API et le worker (`EmbeddingClient`) s'authentifient par un défi HMAC-SHA256 mutuel sur `EMBEDDING_SERVICE_KEY`, puis échangent une trame JSON bornée (`send_bytes` / `recv_bytes`, jamais `pickle`). Les questions passent avant les passages (calcul passage par passage). Chaque réponse porte le modèle et sa révision, vérifiés par le client. L'API et le worker n'importent jamais `torch` ni `sentence_transformers`.
- **Passages** (`chunks`) : `embedding vector(1024)`, `embedding_model` (`nom@révision`), index HNSW `vector_cosine_ops`.
- **Mots exacts et rattrapage** (spec 007, migration 0008) : les passages portent aussi `search_vector` (`tsvector`, index GIN), calculé avec `app_search_vector` à partir du nom du document, des titres et du texte. Après les dépôts et les synchronisations Drive, le worker complète les passages existants, par lots sous le RLS de leur organisation. Il utilise le texte déjà en base et conserve les identifiants, les vecteurs et les citations. Pour cette mise à jour des passages, `forge_worker` dispose du droit de colonne `UPDATE (search_vector)`. La commande `uv run python -m app.ingestion.search_backfill status` lit les compteurs via `app_search_backfill_status()`, fonction de lecture possédée par `forge_dispatcher` et réservée à `forge_worker`. Elle affiche les identifiants d'organisation, le reste à traiter et la date de fin.
- **Entrée des vecteurs et reprise** (spec 011, migration 0009, [ADR-0010](adr/0010-contextualisation-locale-des-passages.md)) : `prepare_embedding_input` donne à bge-m3 le texte seul (`raw-v1`, par défaut) ou précédé du nom du document et de ses titres (`context-v1`), dans la limite de 512 tokens. Le contexte est réduit avant le texte. `chunks.text`, les mots exacts, les questions et les citations ne changent pas. Le document porte `embedding_input_policy` et `embedding_context_stale`. `context_refresh enqueue` met en file des tâches `ingestion_jobs.kind = 'context'`, servies après les tâches de contenu : le worker relit les passages sous bail, calcule hors transaction, puis publie tous les vecteurs du document à la fois si son nom, son état et ses passages n'ont pas changé. Un échec garde l'index précédent. Le rôle de l'API ne peut mettre en file que des tâches de contenu.

## Recherche et agent RAG (specs 004, 007 et 010)

- **Recherche hybride** (`services/search.py`, [ADR-0008](adr/0008-recherche-mots-exacts-plein-texte-postgres.md)) : une requête paramétrée construit l'ensemble commun des passages admissibles. Elle applique le filtre d'organisation et le RLS, l'appartenance aux bases demandées, le statut `indexed` et le modèle d'embeddings courant. Elle fusionne ensuite les 50 premiers rangs du classement par distance cosinus exacte et du classement plein texte Postgres (RRF, k = 60). Le score affiché mesure la proximité de sens. La route vérifie les bases avec `require_readable`, libère sa connexion puis fait calculer le vecteur de la question (`EMBEDDING_QUERY_TIMEOUT_SECONDS`, puis 503 `embedding_model_unavailable` en cas d'indisponibilité). La recherche directe et l'agent inscrivent au journal d'usage le nombre de passages retenus par le sens seul, les mots seuls ou les deux.
- **Reclassement facultatif** ([ADR-0009](adr/0009-reclassement-local-apres-controle-des-droits.md)) — `drive_access.passages_in` ferme sa transaction après la fusion autorisée et applique le même reclassement en recherche directe et en RAG. Le processus local reçoit uniquement la question et jusqu'à 50 textes. Un délai dépassé, un service indisponible ou des scores invalides gardent l'ordre hybride. Le score affiché conserve sa valeur de proximité par le sens. L'activation est explicite et le calcul local est sérialisé par micro-lots. L'option reste désactivée par défaut : trop lente sur le poste mesuré, sans gain de qualité prouvé (décision du 22 décembre 2026).
- **Agent `rag`** (`app/agents/rag/`) : `StateGraph` fixe, **sans outil** ni `bind_tools` : `contextualize` (question de suite seulement, *008*) → `retrieve` → `no_documents` (aucun modèle de réponse appelé) ou `generate` → `verify` → après un « non trouvé », une seule fois : `rephrase` → `retrieve_again` → `generate` → `verify`. Quatre appels au plus ; la seconde réponse ne remplace la première que si elle est sourcée, et l'échec d'une étape ajoutée ne fait jamais échouer la question. `RAG_ROBUST_STEPS=false` rend le graphe d'avant la 008. Le graphe ne transmet qu'un texte à chercher : organisation, bases et droits sont fixés par la route et relus à chaque recherche. Les dépendances (recherche liée à l'organisation, à l'utilisateur et aux bases lisibles ; `still_citable`) passent par le contexte d'exécution `RagContext`, jamais par l'état. Le prompt (`prompts.py`, version `RAG_PROMPT_VERSION`, empreinte figée par test) met les consignes dans le message système et les passages, échappés, dans `<documents>` / `<passage id=… document=… location=…>` : un document est une donnée, jamais une instruction.
- **Citations** (`citations.py`, fonction pure) : le modèle cite l'identifiant court (8 caractères hexadécimaux) d'un passage fourni. `verify` ne garde une citation que si le passage a été fourni pour cette question, sans ambiguïté, et est encore citable (existe, `indexed`, base encore lisible) ; les autres marqueurs candidats sont retirés et comptés. Renumérotation `[1]`, `[2]`… Issues : `answered`, `not_found` (réponse commençant par `[NOT_FOUND]`), `no_source` (aucune citation valide : réponse vide, l'interface affiche son message), `no_documents`.
- **Conversation RAG** : bases choisies au premier message (1 à 10), fixes ensuite ; périmètre recalculé à chaque message (bases encore lisibles, accès partiel signalé) ; historique de `RAG_HISTORY_TURNS` tours sans passage ancien. Ouvrir une citation relit, à chaque fois, l'accès puis le passage.

## Agents configurés (spec 009, ADR-0012)

- **Une configuration, pas du code** (`services/configured_agents.py`) : un type (`rag`), un nom (non unique), une description, des instructions, un modèle par défaut facultatif, 1 à 10 bases, un propriétaire et des partages. Tables `configured_agents`, `configured_agent_knowledge_bases`, `configured_agent_shares`, sous RLS forcé.
- **Jamais de droit en plus** : partager un agent ne partage aucune de ses bases. À chaque message, l'agent est relu et la recherche ne porte que sur ses bases que **la personne qui pose la question** peut lire. L'accès partiel est dit par deux nombres ; sans aucune base lisible, 409 `no_readable_agent_knowledge_base`, sans modèle appelé. Une conversation garde les bases de son début : une base débranchée n'est plus cherchée, une base ajoutée ne l'est que dans une nouvelle conversation.
- **Exécution** : le graphe, les événements et la mémoire de `rag`. Les instructions sont une donnée non fiable : échappées dans une zone du message utilisateur, jamais dans le message système, elles ne règlent que le ton et la forme.
- **Modèle** : choix de la personne, sinon modèle de l'agent, sinon celui de l'organisation, décidé par `decide()`. Un modèle d'agent inutilisable n'est jamais remplacé en silence : 409 `agent_default_model_unavailable`.
- **Départs** : quitter l'organisation, ou devenir Invité, retire les partages reçus et laisse ses agents sans propriétaire (`agent.unshared`, `agent.ownerless`). Un administrateur en désigne un autre ; se désigner soi-même est journalisé `agent.admin_access`.
- **Verrous**, toujours dans cet ordre : l'adhésion de la personne, puis la ligne de l'agent.
- **Versions** (*015*, [ADR-0024](adr/0024-version-publiee-et-essai.md)) : la ligne de l'agent **est** sa version publiée. Une modification s'enregistre dans `configured_agent_drafts`, que seul son propriétaire lit, puis se publie en une transaction. `configured_agent_versions` garde les 20 dernières.
- **Essai** : une conversation rattachée au brouillon (`conversations.trial_agent_id`, en cascade), hors de l'historique, sans fichier ni export. Elle disparaît à chaque enregistrement, publication ou abandon, et après 24 heures sans message.
- **Questions suggérées** : du texte montré au début d'une conversation. Aucun modèle ne les reçoit, sauf si la personne les envoie elle-même.

## Agent Analyste (spec 012, ADR-0014)

- **Deux exécutions, un accord en base** : la préparation comprend la demande, cherche et propose un plan (`analyses`, statut `pending`). Rien n'est lu en entier avant l'accord, qui est le passage unique de `pending` à `running`. Une analyse sans accord n'existe pas ; ni un document, ni le modèle ne peut le donner. Un plan vaut une heure ; un nouveau message dans la conversation l'abandonne.
- **Graphe fixe** (`agents/analyst/graph.py`) : `understand` → `search` → `select`, puis, après l'accord, `read` en boucle → `write` → `verify`. Deux outils sont décrits au modèle (`ProposeSearches`, `ChooseDocuments`), jamais exécutés : le code lit et contrôle leurs arguments. Aucun checkpointer, car l'état contient des textes de documents.
- **Droits** : ceux de la personne qui lance, sur les bases et dans Drive. Ils sont relus avant chaque lecture, avant la rédaction et après elle. Un document dont le droit est perdu est « non lu », sans raison donnée ; s'il n'en reste aucun, `analysis_access_lost`.
- **Limites** (`agents/blocks/limits.py`, réglages `ANALYST_*`, dont la valeur par défaut est aussi le maximum) : 20 documents (`ANALYST_MAX_DOCUMENTS`), 1 800 000 caractères, soit environ 600 pages (`ANALYST_MAX_CHARACTERS`), 20 recherches (`ANALYST_MAX_SEARCHES`), 30 minutes (`ANALYST_MAX_MINUTES`, les cinq dernières pour rédiger), 5 $ (`ANALYST_MAX_COST_USD`), deux essais par document. Une limite atteinte après une lecture donne un résultat dit incomplet, qui la nomme ; celle des essais n'est jamais nommée. Si rien n'a pu être lu, il n'y a pas de résultat : l'analyse échoue avec `agent_error`. `volume` est retirée à l'accord si aucun document gardé n'est coupé.
- **Coût maximal** (`core/llm/costs.py`) : chaque appel réserve d'avance son coût le plus élevé, puis ne garde que son coût réel. Le maximum affiché dans le plan est donc tenu. Il prévoit deux essais de la plus grande lecture, pour qu'une coupure ne fasse pas échouer une petite analyse. Un appel refusé sans être facturé (429 ; 5xx de Google) libère sa réserve ; un appel au coût inconnu (délai, coupure) la garde. Le modèle doit savoir appeler des outils et avoir un prix connu.
- **Fin** : une seule écriture, dans une transaction protégée de l'annulation, avec l'entrée du journal d'usage. Une seule analyse à la fois par personne et par organisation ; un bail de 6 minutes, renouvelé, libère celle dont le serveur s'est arrêté. Une analyse arrêtée est journalisée par son flux, qui seul connaît sa dépense ; un accord suivant ne le fait à sa place que lorsqu'aucun flux ne peut plus être ouvert (36 minutes après l'expiration du plan). La réserve de l'accord se règle dans la même transaction (*013*). Si ce règlement échoue, le résultat est gardé et toute la réserve reste comptée.
- **Délai du flux** : l'analyse vit dans la requête d'accord, jusqu'à 30 minutes, plus la fin de l'appel en cours. Sur Cloud Run (D14), le délai d'une requête doit donc dépasser 30 minutes (5 par défaut, 60 au plus), et tout proxy doit laisser passer le flux sans le garder en mémoire.

## Missions (specs 033 à 039, ADR-0026)

- **Le modèle propose, le code contrôle, la personne approuve, le code exécute.** `PrepareMission` est décrit au modèle, jamais exécuté. Le plan est refusé en entier au premier défaut (`agents/mission/plan.py`) ; un seul nouvel essai, puis l'échec est dit avec ses raisons.
- **Registre** (`agents/capabilities/registry.py`) : Chercher, Lire et Rédiger, les mêmes fonctions que les workflows ; *035* : Lire un tableau et Calculer. Rien ni personne ne l'étend pendant l'exécution.
- **Plan** : de 2 à 8 tâches sans cycle, rangées dans l'ordre d'exécution, la dernière donnant le résultat. Un plan attend 24 heures. Un message, tant qu'il attend, le corrige : l'ancien n'est remplacé que par ce que donne la nouvelle préparation.
- **Offre** : l'accord nomme l'empreinte du plan, des bases, du modèle, de ses prix et des limites. Si l'une a changé, 409 `mission_changed`, et rien ne démarre. Le coût maximal est réservé en une fois.
- **Exécution** (*034*) : trois tâches ensemble au plus, et trois appels au modèle au plus pour toute la Mission (`MISSIONS_PARALLEL`). Un appel qui ne tient pas dans ce qui reste attend la fin des autres : le coût réservé est le même qu'une par une. Un document ou une recherche déjà payés ne le sont pas deux fois ; leurs droits sont relus. Chacune ne reçoit que la demande, ses consignes et les résultats de celles qu'elle attend. Deux essais ; ensuite, celles qui l'attendaient sont « non faites », et le résultat, s'il reste une source, est dit incomplet.
- **Étiquettes** (`labels.py`) : public, privé standard, privé confidentiel. Un résultat prend la plus stricte de ses entrées ; une inconnue vaut confidentiel. La règle de sortie est tenue par le moteur ; un niveau monté pendant qu'un accord attend est relu avant l'envoi.
- **Droits** : relus au début de chaque tâche et avant chaque document, Drive compris. Ce qui venait d'un document perdu n'est plus transmis ni cité ; le résultat est dit incomplet, sans raison.
- **Vérification** (*034*, `MISSIONS_VERIFY`) : le plan nomme de 1 à 8 éléments attendus. Des règles, sans modèle, disent si chacun a une source gardée, les bons nombres et la bonne forme. Un avis du modèle peut ajouter un doute, jamais en retirer. Le résultat est complet, incomplet ou sans réponse, et nomme ce qui manque ; un droit perdu dit « non trouvé ». Dès que tout est là, les tâches qui restent sont évitées et leur coût rendu.
- **Révision** (*034*) : deux au plus, de 1 à 4 tâches ajoutées, avec les bases, les capacités, les documents et le coût approuvés. Une révision qui en sort est refusée en entier. Rien de ce qui a réussi n'est refait. Les textes des tâches ajoutées ne sont ni montrés ni gardés : seules leurs capacités le sont.
- **Calcul exact** (*035*) : le modèle voit les noms des colonnes, leur genre et 5 lignes, et propose une recette de 1 à 15 opérations d'une liste fermée. Forge la contrôle, puis calcule sur le fichier entier, en nombres décimaux. Une cellule ambiguë écarte sa ligne, comptée et montrée ; jamais de calcul sur une partie en silence (5 tableaux, 50 000 lignes, 100 colonnes). Le texte cite le calcul par `[C3]`, puis par un numéro après ceux des sources ; un nombre qui n'y est pas est signalé.
- **Refaire plutôt que garder** (*035*) : `missions.calculations` garde les documents, la recette et l'empreinte du résultat, jamais une ligne. Ouvrir un calcul ou son fichier Excel relit les originaux avec les droits de la personne ; si l'empreinte diffère, il est dit indisponible. La lecture et le calcul se font dans un processus à part, sans réseau, un à la fois, 60 secondes au plus.
- **Présentation** (*036*) : le plan dit `slides` quand la personne en veut une ; seule la dernière tâche Rédiger écrit alors en diapositives. Le PowerPoint est un bouton sous le résultat, pas une tâche : il n'appelle aucun modèle.
- **Web** (*037*, ADR-0029, coupé par défaut) : deux capacités, `web_search` et `web_read`. Le plan montre les mots exacts qui partiront ; une page s'ouvre seulement si le moteur l'a rendue dans cette Mission, ou si la personne a écrit son adresse. Le code choisit les pages, jamais le modèle. Au plus 10 recherches et 15 pages.
- **Rien de privé ne part sans accord** (*037*) : dès qu'un document privé a pu servir à écrire une recherche ou à choisir une page, le flux envoie `sending` avec le texte exact et attend `POST /missions/{id}/sending`, 10 minutes au plus. Un document confidentiel ne pose même pas la question : rien ne part. Sans accord, la Mission continue et dit ce qui manque.
- **Une page n'est pas un document** (*037*) : même numérotation, mais `web.sources` à part des `citations`. Le code écrit l'origine et la date de chaque texte donné au modèle. Forge garde l'extrait cité, jamais la page ni les résultats du moteur.
- **Courriels, agenda, outil externe** (*044*, ADR-0033) : trois capacités, `mail`, `calendar` et `tool`, proposées seulement si toutes les conditions de la 023, de la 024 et de la 029 tiennent pour cette personne, et relues à chaque usage. Mots, période, nombre, serveur et hôte sont dans le plan. Un seul serveur par Mission ; une révision n'en ajoute aucune ; rien n'est proposé à côté d'une discussion confidentielle.
- **La liste avant la lecture** (*044*) : le flux envoie `sending` avec les courriels, les événements ou les appels trouvés, et la personne garde les lignes qu'elle veut. Rien du reste n'est lu ni envoyé. Un refus ou un silence laisse finir les autres tâches.
- **Tout paramètre est une sortie** (*044*) : écrit dans le plan, un appel de lecture part et une action demande l'accord ; écrit après une lecture privée, il est toujours montré ; d'après une source confidentielle, il ne part jamais, sauf vers le serveur confidentiel qui l'a donnée.
- **Déposer** (*044*) : le plan dit seulement qu'un dépôt est voulu. Le résultat part d'un bouton, après lecture, avec la confirmation de la 022 ; jamais si une de ses entrées est confidentielle.
- **Préparer des courriels** (*041*, ADR-0034, coupé par défaut) : le plan dit seulement qu'un lot est voulu. Une fois le résultat fait, le modèle écrit **un** texte avec des `{Colonne}` ; Forge remplit, une ligne par message. Une adresse vient de la personne, de la ligne ou d'un passage lisible, telle quelle ; sinon le message est mis de côté. Rien si une source est confidentielle.
- **Confirmer puis envoyer** (*041*) : seul le clic sur le lot affiché (sa `version`) le fait partir. L'écran demande ensuite un message à la fois. Le serveur relit réglage, droits, étiquettes, autorisation et limites, réserve le message en base, puis appelle Gmail **une fois**. Un doute arrête la suite et n'est jamais repris. Le contenu, chiffré, est effacé à la fin, à l'arrêt ou après 24 heures.
- **Envoyer selon une règle** (*045*, ADR-0035, coupé par défaut) : la seule sortie sans clic, et l'accord est donné d'avance. Après deux lots d'une méthode envoyés à la main, la personne fixe le texte, le genre de chaque valeur, les limites et la durée (90 jours au plus), voit un essai, puis active. Au lancement suivant, le calcul et le texte de la règle remplacent le modèle, et Forge réécrit chaque message pour le comparer mot à mot. Ce qui diffère attend un clic. Un nombre inhabituel, un refus sur dix, un doute, un tableau, une méthode ou une autorisation qui change : la règle se suspend et tout attend. Règle, réglage, limites et fréquence sont relus avant chaque message.
- **Un modèle par tâche** (*038*) : seulement si Forge a choisi le modèle. Préparer et réviser le plan demandent le rang fort ; lire, calculer et rédiger, l'équilibré ; la dernière rédaction, le fort si elle compare 3 points ou plus sur plusieurs documents. Un modèle choisi par la personne sert partout. Le plan montre le modèle de chaque tâche quand ils diffèrent.
- **Refaire une fois** (*038*) : un calcul ou une rédaction dont le modèle a donné deux réponses inutilisables est refait une fois au rang au-dessus. Ce second essai est compté dans le coût maximal annoncé. Ni une panne, ni une limite, ni un droit perdu ne le permettent.
- **Une exécution au travail** à la fois, avec les analyses et les workflows (`services/person_runs.py`). Limites d'un workflow : 20 documents, 600 pages, 30 minutes, 5 $.

### Méthodes (spec 039)

Une méthode est un plan figé, relu par une personne, avec des questions à la place de ce qui change. Elle vit dans `workflows` (`method`, avec `steps` vide) : partage, départ, administration et suppression sont ceux de la 020.

- **D'où vient le plan** : `missions.executed`, écrit à la fin d'une Mission complète, garde les tâches qui ont donné le résultat, révisions comprises, sans les échecs. S'il ne forme pas un plan valable, ou si un document lu n'est plus lisible, c'est le plan approuvé.
- **Nettoyer, montrer, confirmer** (`services/method_texts.py`) : adresses, noms de documents, nombres lus et extraits cités deviennent `[…]`. La personne relit chaque texte ; ce qui est gardé est exactement ce qu'elle a confirmé. Partager une méthode née d'une base confidentielle redemande cette relecture.
- **Lancer** : avec les bases, les capacités, le modèle et le budget de qui lance. Une base manquante refuse le lancement. Une réponse est une donnée, mise à sa place dans un plan déjà fixé ; elle ne change ni les tâches ni les capacités. Puis l'accord, le coût et l'exécution sont ceux d'une Mission.
- **Méthode reçue** (`missions.from_method`) : les consignes sont cachées partout, sauf les mots d'une recherche web, qui partent du compte de la personne. Elle ne peut pas devenir une autre méthode. Un partage retiré refuse l'accord, et arrête une Mission en cours avant l'appel suivant.

## Choix automatique (spec 038, ADR-0030)

1. « Forge » (040) envoie la demande à `POST /choices`. Un appel au modèle « rapide » relève des **faits** : documents nécessaires, plusieurs documents, comparaison, nombre de résultats, étapes liées, calcul, fichier, web, clarté. Ni texte libre, ni mode, ni modèle dans sa réponse. 0,002 $ et 2 secondes au plus ; sinon aucun appel.
2. Une **règle** pure (`choice-v2` depuis la 040) donne le mode : réponse directe, question sur documents, Analyse ou Mission. Sans faits, ou s'ils se contredisent : question sur documents. Une demande peu claire commence par le plus simple, et une suite est proposée, jamais lancée seule.
3. Le modèle vient du **rang** de l'organisation (rapide, équilibré, fort), sinon de son modèle par défaut. `decide()` reste la seule décision : un modèle retiré, incapable ou non permis pour le confidentiel est refusé, jamais remplacé.
4. L'écran le dit en une ligne, avec le coût maximal, puis envoie. « Changer » refait la demande, dans la même discussion depuis la 040.

Trois réglages de l'opérateur, **éteints** tant que le banc ne montre pas qu'ils rapportent : `CONTEXT_CACHE`, `CONTEXT_SHARES`, `CONTEXT_SUMMARY_TOKENS`.

## « Forge », un seul agent (spec 040, ADR-0031)

Une discussion où chaque message a son mode, son modèle et ses bases. `forge` n'est pas un graphe : `/agents/forge/…` répond comme un agent inconnu.

1. **Choisir** : `POST /choices` avec `forge: true` rend le mode et le modèle, ou une **action**. Une Mission qui attend une réponse ou un accord est continuée sans relevé (`mission_waiting`).
2. **Répondre** : la route habituelle de l'agent du mode, avec `forge: true` et le fil. Le modèle est décidé à chaque message par `decide()`. Tous les modes lisent les mêmes derniers échanges, relus avec les droits du moment (`checked_history`).
3. **Bases** : celles du dernier message, modifiables à tout moment. Une discussion neuve reprend les dernières bases **standard** encore lisibles (`GET /forge`). Une base, un fichier ou un agent confidentiel rend la discussion confidentielle, pour de bon : un déclencheur empêche le retour. L'étiquette compte alors pour tous les modes, et la Mission n'a plus le web.
4. **Agir** : six sortes d'actions, dans un registre fermé (`agents/capabilities/actions.py`). Forge cherche les noms dans des requêtes limitées aux droits, propose trois choix au plus et ouvre l'écran, prérempli. Il ne lance, n'enregistre et ne paie rien : l'accord est celui de l'écran. Rien ne dit qu'un élément existe si la personne ne peut pas l'ouvrir.
5. **Copilote** : `POST /copilot/choice` applique la même règle à la question seule, avant que la page ne parte. Une action se fait dans Forge ; la demande y va par le presse-papiers, jamais dans une adresse.

`FORGE_HOME=true` fait de « Forge » l'agent d'ouverture. Éteint tant que les 60 demandes du banc n'ont pas été mesurées avec un vrai modèle.

## Workflows (specs 018, 019 et 020, ADR-0013 et ADR-0016)

Chacun crée ses workflows, lance les siens et ceux partagés avec lui. Un Invité n'y a pas accès.

- **Étapes** : 2 à 6, choisies parmi cinq blocs. Demander (en premier) et Chercher (une fois) sont gratuits, comme Faire valider ; Lire et Rédiger appellent le modèle. La dernière étape est Rédiger. Le serveur contrôle ces règles à l'enregistrement ; l'interface les contrôle avant l'envoi.
- **Graphe** (`agents/workflow/graph.py`) : un seul nœud, `step`, joue l'étape courante. Aucun outil, aucun sous-agent, aucun checkpointer. Ni un modèle, ni un document ne peut changer les étapes, les bases, le modèle ou les limites, ni donner un accord. Consigne, nom d'étape, réponse, document et texte précédent sont chacun dans une zone délimitée.
- **Lancement** : l'écran montre les étapes, les bases, le modèle et le coût maximal. L'accord porte sur cette empreinte (`fingerprint`) : si quelque chose a changé, 409 `launch_changed`. Ordre : permission → workflow → bases → modèle → empreinte → réponses → verrou de la personne → création → réserve du coût maximal en dernier.
- **Coût maximal** (`agents/workflow/cost.py`) : calculé d'après les étapes, leurs réglages et le modèle, 5 $ au plus. Avec Gemini 3.8 Flash, comparer 12 contrats coûte 2,07 $ au plus, résumer 20 nouveautés 2,74 $, préparer une réponse 1,06 $ ; l'écran arrondit au centime supérieur. Il suppose 20 pages par document : avec des documents plus longs, l'exécution s'arrête de lire avant de le dépasser et le résultat est dit incomplet.
- **Une exécution au travail** à la fois par personne et par organisation, analyse de l'Analyste comprise (`services/person_runs.py`) ; trois validations en attente au plus.
- **Pause** ([ADR-0016](adr/0016-pause-longue-et-budget-mis-de-cote.md)) : Faire valider finit le flux. La base garde 24 heures au plus les réponses, la liste (identifiants) ou le texte vérifié, jamais une note, un passage ni un nom de document. La réserve est coupée en deux (`spending.split`) : le coût réel est réglé, le reste est mis de côté. L'accord relit la permission, les bases et le modèle, puis ouvre un nouveau flux.
- **Droits** : ceux de la personne qui lance, relus avant chaque étape et chaque lecture, puis avant de montrer un texte. Une base perdue se dit par un nombre. Un texte qui s'appuie sur un passage perdu n'est plus montré ni réutilisé, sans dire pourquoi.
- **Fin** : le statut, l'effacement des réponses et du texte, l'entrée du journal et le règlement de la réserve. Le résultat n'existe que dans la page : il ne peut pas être rouvert avant la spec 014. Fermer la page pendant qu'une étape travaille arrête l'exécution.
- **Départ ou passage à Invité** : `app_end_member_workflow_runs` termine les exécutions de la personne dans la même transaction. Ses workflows sont gardés.
- **Exemples** (*019*) : cinq workflows prêts à copier, écrits par Forge et livrés avec l'interface (`examples.json`). Le serveur ne les connaît pas : une copie est un workflow ordinaire, avec les mêmes contrôles, droits et coûts, et rien n'enregistre d'où elle vient. Un test du backend contrôle le fichier avec les vrais schémas.
- **Décrire son besoin** (*021*, `agents/proposal/`) : la personne écrit un besoin, voit le modèle, le fournisseur et le coût maximal, puis envoie. Le modèle rend une proposition, des précisions à apporter ou « impossible ». Il ne reçoit que ce texte et des consignes fixes : ni base, ni document, ni nom, ni nombre. Sa réponse est une donnée non fiable, contrôlée avec les règles d'un workflow (`WorkflowContent`, `broken_rule`) et rejetée en entier au premier défaut ; un second essai suit, en 5 minutes au plus. Forge ajoute « Faire valider » avant Lire s'il manque. Une proposition remplit l'éditeur sans base ni modèle, n'enregistre rien et ne vaut jamais accord. Le coût des deux essais est réservé d'avance, le reste rendu. Ni le besoin ni la proposition ne sont gardés.
- **Partage** (*020*) : avec toute l'organisation sauf les Invités, ou avec des personnes désignées par leur adresse. Partager ne donne aucun droit. Qui a reçu un workflow voit le bloc et le nom des étapes, jamais les consignes, le nom d'une base illisible ni les autres personnes désignées. Le message d'une validation s'affiche au moment d'y répondre, présenté comme celui de l'auteur. Un propriétaire n'apprend jamais qui a lancé son workflow.
- **Accès relu sous verrou** (*020*, `services/workflow_access.py`) : au lancement et à l'accord, après le verrou partagé du workflow. L'empreinte contient `revision`, tirée au hasard à chaque changement des étapes, et non les étapes : elle permettrait sinon de vérifier une consigne devinée.
- **Perte de l'accès** (*020*) : partage retiré, workflow supprimé ou donné à quelqu'un d'autre. `app_end_workflow_runs` termine les exécutions des personnes sans autre accès : effacées et remboursées si elles attendaient, arrêtées si elles travaillaient. Elles répondent alors comme si elles n'existaient pas, sans dire la cause. Celles terminées avant restent lisibles par leur personne jusqu'à la suppression du workflow.
- **Gestion** (*020*) : un administrateur voit cinq faits de chaque workflow, le supprime ou désigne son propriétaire. Se désigner soi-même ouvre les consignes : c'est journalisé `workflow.admin_access`. La limite de 50 workflows ne vaut qu'à la création.
- **Départ du propriétaire** (*020*) : le workflow reste, et ceux qui l'ont reçu peuvent encore le lancer. « Sans propriétaire » n'est pas enregistré : cela se déduit des membres actuels. Au retour, la personne retrouve les workflows que personne n'a repris, mais pas les partages reçus.
- **Arrêt du serveur** (*020*) : une exécution coupée est terminée et journalisée une seule fois : par le worker, au plus tôt 10 minutes après l'heure limite de l'étape, ou quand la personne revient. Un flux coupé ne dit rien : l'écran relit l'exécution avant d'annoncer quoi que ce soit.
- **Attente sans réponse** : le worker la termine après 24 heures, au plus tard au passage suivant (toutes les 5 minutes). **Il doit donc rester allumé.** S'il est arrêté, un accord tardif est quand même refusé, mais le texte et la réserve restent jusqu'à son redémarrage, ou jusqu'à ce que la personne ouvre « Agents » ou l'exécution.
- **Limites connues** : une réserve de décembre qui attend encore en janvier ne figure plus dans « Dépenses », qui montre le mois en cours ; l'écran de validation dit toujours le montant. Si le serveur s'arrête pendant une étape, la réserve reste comptée. Un modèle peut répéter ses consignes dans un résultat, donc devant une personne qui a reçu le workflow : l'éditeur prévient de n'y rien écrire de secret. Une personne qui perd l'accès à un document pendant le tout dernier appel au modèle reçoit le texte, sans les sources de ce document, comme avec l'Analyste.
- **Délai du flux** : le même que pour l'Analyste, plus de 30 minutes sur Cloud Run.

## Connecteur Google Drive (spec 006, ADR-0007)

Un document venu de Drive n'est lisible que par qui est membre de la base **et** peut ouvrir le fichier dans Drive (constitution XI). Tout vaut aussi pour un Propriétaire ou un Admin.

- **Connexion personnelle** : chacun connecte son propre Drive (`drive.readonly`, application Google en mode « Testing »). Le jeton de rafraîchissement est chiffré (Fernet, `DRIVE_TOKEN_ENCRYPTION_KEY`, hors de la base) ; les jetons d'accès ne vivent qu'en mémoire. `drive_connections` et `drive_authorization_requests` appartiennent à une personne : RLS forcé sur l'utilisateur, sans `organization_id`. Aucune vue d'organisation, journal compris, ne montre cette connexion. Sans configuration, Drive est « non disponible » et le reste fonctionne.
- **Branchement** : un Éditeur branche un dossier qu'il peut ouvrir et en devient le **titulaire** ; la synchronisation utilise sa connexion. S'il perd ses droits sur la base, sa connexion ou l'accès au dossier, le branchement est **suspendu**, puis supprimé avec ses documents après 30 jours, même si Drive n'est plus configuré. Un autre Éditeur peut le reprendre.
- **Synchronisation** (worker) : chaque nuit à partir de 2 h (Europe/Paris), étalée sur une heure, ou à la demande. Premier parcours complet, puis seuls les changements sont lus ; seuls les contenus changés sont retraités. `app_claim_drive_mount` (`SECURITY DEFINER`, `forge_dispatcher`) réserve un branchement ; son bail est vérifié à chaque écriture ; aucun appel à Google pendant une transaction. Une panne de Google ne supprime rien et retarde tout le branchement (5 min, doublées jusqu'à 6 h).
- **Contenu** : fichiers natifs exportés en DOCX, PPTX ou XLSX, commentaires et suggestions retirés dans l'enfant de lecture ; mêmes contrôles qu'un dépôt ; **aucune copie gardée** après la lecture.
- **Intersection** (`services/search.py`, `services/drive_access.py`) : le SQL écarte les fichiers dont les partages copiés excluent la personne. Les fichiers Drive qui apparaissent dans les 50 premiers rangs de l'un des deux classements sont candidats à la vérification avec le jeton de la personne qui lit. Les réponses franches sont gardées 5 min. Les vérifications sont bornées à 20 fichiers et 3 s par question, à raison de 4 à la fois ; les deux recherches possibles d'une question (008) se partagent ces bornes, sans compter le temps où le modèle écrit. La fusion finale classe les dépôts et les fichiers Drive dont l'accès est confirmé.
- **Où elle s'applique** : agents `rag`, configurés et Analyste, workflows, recherche directe, ouverture d'une citation, liste des fichiers, lien « ouvrir dans Drive », refus de suppression.
- **Non-révélation** : rien ne dit à une personne qu'un document a été exclu. Le seul avertissement dépend de sa connexion et de la présence d'un dossier branché, jamais de la question.
- **Envoi d'un résultat vers Google** (spec 022, [ADR-0018](adr/0018-envoi-vers-google-fichiers-crees-par-forge.md)) : une autorisation à part, `drive.file` (Forge ne voit que les fichiers qu'il crée), dans `drive_export_connections`, demandée dans une fenêtre à part par le même client OAuth et la même adresse de retour que la connexion Drive (la demande en cours porte son but). Le résultat final d'une exécution est scellé (HMAC, clé dérivée de `DRIVE_TOKEN_ENCRYPTION_KEY`) ; le navigateur le renvoie avec le type, le titre et le choix des sources. Avant tout appel à Google : sceau, exécution de la personne, réglage de l'organisation (`result_export_enabled`), aucune base confidentielle, droits sur les bases et les documents cités relus (Drive en direct). Puis un HTML écrit par Forge, converti en Doc par Drive, ou un Sheet créé avec ses valeurs (jamais de formule). `result_exports` (RLS forcé) ne garde que l'issue, sans titre, contenu ni lien : `created`, `refused` (4xx), `unreachable` (rien n'est parti) ou `uncertain` (5xx, coupure, réponse illisible ou exception imprévue : le fichier a peut-être été créé). Aucun nouvel essai automatique. À vérifier avec le vrai Google : qu'une révocation ne retire pas aussi l'autre accord du même client OAuth (ADR-0018, « Conséquences »).

## Lecture des courriels Gmail (spec 023, ADR-0019, fait)

- **Autorisation personnelle** : portée `gmail.readonly`, indépendante de Drive et de l'envoi vers Google. `gmail_connections` a un RLS forcé sur la personne ; ni worker ni rôle d'expiration ne peut lire la table. Le but `mail` dans `drive_authorization_requests` isole l'échange OAuth et le retour. Le réglage `organizations.mail_access` vaut `off` par défaut, `standard` ou `confidential` ; les permissions sont `mail:connect` (à partir de Membre) et `mail:manage` (Propriétaire et Admin).
- **Workflow** : Chercher sélectionne des courriels ou des bases. Dans le premier cas aucune base n'est associée, la période est explicite et Faire valider puis Lire suivent immédiatement Chercher. Le contrat de sauvegarde désigne l'étape fautive. Une proposition de workflow produite par un modèle reste limitée aux bases.
- **Flux** : `app/drive/gmail.py` appelle `messages.list`, puis `messages.get` en mode `metadata`. La personne voit la liste et choisit les courriels ; Lire récupère seulement ceux gardés en mode `full`. Le texte est ramené à des passages sans suivre les liens ni charger les images ou pièces jointes. Le niveau d'accès, l'autorisation de la personne et les modèles permis sont relus avant les appels payants. Aucun appel Google ne tient une transaction ouverte.
- **Stockage et sources** : `workflow_runs.source` vaut `bases` ou `mail`, avec les compteurs `emails_found` et `emails_kept` ; les contraintes et les trois fonctions `SECURITY DEFINER` de fin sont mises à jour par 0019. Les références Gmail sont chiffrées et liées à la personne et à l'exécution ; seuls les identifiants opaques sont transmis au navigateur. Les sources sont relues à l'ouverture. Aucun contenu de courriel, objet, adresse ni identifiant Gmail en clair dans les tables d'exécution. Les journaux n'enregistrent que des valeurs fermées et des compteurs, jamais le contenu, les mots cherchés ni les références chiffrées. Un résultat confidentiel ne peut être envoyé vers Google.
- **Portée du réseau** : seul `app/drive/` parle à Gmail, via le transport limité aux hôtes Google. Tous les tests de développement emploient des données et clients factices. Les essais réels restent différés.

## Lecture de l'agenda (spec 029, ADR-0032, fait)

- **Autorisation personnelle** : portée `calendar.events.owned.readonly`, but OAuth `calendar`, table `calendar_connections` (RLS forcé sur la personne, aucun autre rôle). Réglage `organizations.calendar_access` : `off` par défaut, `standard` ou `confidential`. Permissions `calendar:connect` (Membre et plus) et `calendar:manage` (Propriétaire et Admin).
- **Flux** : `app/drive/calendar.py` n'appelle que `events.list` et `events.get`, sur l'agenda principal. Les mots sont cherchés par Forge ; ils ne partent pas chez Google. Les périodes se calculent dans le fuseau de l'agenda. Un événement privé est décoché dans la liste à valider.
- **Référence** : identifiant Google et empreinte de l'heure, chiffrés ensemble. Un événement déplacé ou supprimé après l'accord est « non lu ».
- **Réemploi de la 023** : dans l'exécution, un événement voyage dans les structures des courriels (`emails_found`, `emails_kept`, `email_id`) ; `workflow_runs.source` vaut `calendar` et dit lequel des deux. L'API dit « événement ». `WorkflowSummary.source` donne la source d'un workflow sans rien révéler de ses étapes.

## Serveurs MCP externes (spec 024, ADR-0020)

- La migration 0020 ajoute `tool_servers` et `tool_server_tools` (RLS d'organisation), `tool_confirmations` (RLS personnel) et le choix de serveur dans `conversations`. Les outils sont fermés par défaut. `tool_servers:manage` est réservé au Propriétaire et à l'Admin. La liste `MCP_ALLOWED_HOSTS` et la clé Fernet déterminent la disponibilité.
- Contrats de la phase 1 : administration via `/api/tool-servers/manage` et `/api/tool-servers/{id}` (secret, outils, relecture), choix sans adresse complète via `GET /api/tool-servers`, choix du modèle par `tool_server_id`, reprise via `POST /api/tool-confirmations/{id}`. Les routes et leur câblage seront ajoutés aux phases suivantes.
- Flux prévu : choix d'un serveur au début de la Discussion de l'assistant, vérification des droits et du modèle, libération de la transaction, session HTTPS vers une IP publique vérifiée, liste des outils et comparaison des empreintes. Seuls les outils approuvés restent dans le graphe principal. Chaque action attend une décision personnelle à usage unique ; une lecture peut partir après l'annonce.
- SSE : `metadata.tool_server` (identité), `external_call` (paramètres en texte et issue fermée), `confirmation` (paramètres entiers, échéance), `notice` avec `external_tools_unavailable`. Le résultat `awaiting_confirmation` est journalisé comme succès de mise en attente. Aucun contenu ou secret dans le journal d'audit.
- Voir [règles détaillées](backend/outils-externes.md) et [plan](../specs/024-serveurs-mcp/plan.md).

## Évaluations (spec 005, ADR-0006)

- **Hors plateforme** : `backend/tests/evaluations/` est un outil de test lancé par `uv run python -m tests.evaluations`. Il pilote la vraie chaîne (API, worker, service d'embeddings, agent `rag`) sans rien ajouter à `app/` : aucune route, table, migration, dépendance ni écran ([ADR-0006](adr/0006-evaluations-rag.md)).
- **Trois niveaux** : 1 avec les faux modèles sur `forge_test`, dans `check.ps1` ; 2 avec les vrais lecteur et bge-m3 ; 3 avec, en plus, les vrais modèles de conversation. Les niveaux 2 et 3 tournent sur la base dédiée `forge_eval`, jamais sous `pytest`, après une annonce (`plan`) et un code de confirmation donné par l'utilisateur. Une campagne a un plafond de coût et vérifie la mémoire libre avant chaque étape.
- **Phases d'une campagne** : verrou consultatif sur `forge_eval`, migration et remise à zéro ; phase A : monde de test créé par l'API, indexation par le worker (lectures et vecteurs rejoués depuis un cache adressé par contenu quand la clé d'index est la même), recherche, matrice de fuite avec témoins, injections ; phase B : questions posées à chaque modèle, le modèle local en dernier, après l'arrêt de l'indexation.
- **Mesure** — un *callback* LangChain capte les passages fournis et la réponse. Le diagnostic refait la recherche autorisée et applique après transaction le reclasseur injecté dans le banc, le cas échéant. Le préfixe doit correspondre exactement aux passages captés, dans l'ordre. Une divergence arrête la campagne. Les métriques utilisent la profondeur du jeu.
- **Résultats** : un résumé sans aucun texte de document, de question ni de réponse, versionné dans `tests/evaluations/reports/` ; le détail dans `data/evaluations/`, jamais versionné. Relecture humaine, référence (deux exécutions) et comparaison lisent ces fichiers.
- **Aucun outil d'observabilité** : ADR-0006 (décision 2) clôt pour la 005 la question laissée ouverte par la section 4 de l'ADR-0002. Une campagne force `LANGSMITH_TRACING=false` et refuse toute connexion sortante autre que la boucle locale et, au niveau 3, les hôtes des fournisseurs évalués.

## Flux principaux

- **Connexion** : `GET /auth/login` crée une demande de connexion à usage unique (cookie `forge_login`, 10 min) et redirige vers Google. Google renvoie sur `/auth/callback`. Le serveur consomme la demande, compare le `state`, échange le code (PKCE) et valide l'ID token (signature, audience, émetteur, expiration selon l'horloge, nonce, email vérifié). Il crée alors une **nouvelle** session, hachée en base, révoque celle que présentait le navigateur, et redirige vers l'interface. Le navigateur ne reçoit jamais de jeton Google.
- **Requête dans une organisation** : cookie → session valide (24 h d'inactivité, 7 jours au maximum) → CSRF si écriture → `set_user` → en-tête d'organisation → `set_organization` → adhésion relue (filtre explicite + RLS) → permission (et, pour une base, rôle de base relu) → logique métier dans la même transaction. Un refus de permission est journalisé dans une transaction séparée, puis la requête répond 403.
- **Ingestion** : dépôt (`pending`, tâche créée) → le worker réserve la tâche (`processing`) → enfant de lecture → découpage → vecteurs par le service d'embeddings → `indexed` ou `error` avec sa raison. L'interface relit la liste toutes les 3 s tant qu'un document est `pending` ou `processing`.
- **Question RAG** : bases lisibles → niveaux → `decide(…, confidential)` → connexion rendue → vecteur de la question → conversation et bases créées (transaction courte) → graphe (réécriture d'une question de suite, recherche filtrée, génération, vérification, au plus une seconde recherche ; après un appel au modèle, les niveaux des bases, les règles et la connexion Drive sont relus avant de chercher) → échange écrit dans `conversation_messages` (transaction courte) → `final` → journal d'usage.
- **Analyse** (*012*) : demande → bases, niveaux et `decide()` → préparation (flux) → `plan` et ses documents écrits → accord de la personne, bases et modèle relus, transaction validée → lectures une à une, rédaction, vérification → résultat dans `conversation_messages`, lecture de chaque document, statut et journal d'usage écrits ensemble → `final`.
- **Workflow** (*018*) : écran de lancement → accord, réserve du maximum, transaction validée → étapes (flux) → validation : état et réserve écrits, flux fini → accord → droits relus, nouveau flux → texte vérifié → statut, effacement et journal d'usage écrits ensemble → `final`.
- **Suppression d'une organisation** (*030*) : demande d'un Propriétaire → suspension dans la même transaction → le travail en cours s'arrête à son prochain point de contrôle (`organizations.require_open`, qui lève `OrganizationSuspended`), et le worker rend ses tâches sans compter d'essai → 14 jours → le worker (`organization_erasure.py`, toutes les 5 minutes) efface par lots, supprime le dossier des originaux, puis la ligne `organizations`, que les clés étrangères ne laissent partir que si plus rien ne reste → une trace de quatre champs dans `erased_organizations`, gardée 365 jours.
- **Accès de support** (*031*) : un Propriétaire donne son code hors de Forge → l'opérateur demande (motif, durée) → un Propriétaire accepte, et la durée part de cet instant → chaque partie de la fiche est lue par `app_read_support_sheet`, qui vérifie l'accord et inscrit la consultation dans la même transaction → fin par un arrêt, par la date (vérifiée à la lecture, puis écrite par le worker), ou parce que l'opérateur n'est plus désigné, devient membre, ou que l'organisation est suspendue.
- **Interface** : `GET /auth/session` (jeton CSRF gardé en mémoire) → `GET /organizations` → organisation active de l'onglet → zone d'organisation remontée à chaque changement d'organisation.

## Isolation des organisations

- Toute table métier porte `organization_id` et a un RLS **forcé** (`FORCE ROW LEVEL SECURITY`), avec des politiques `TO forge_app` et, pour les tables du worker, `TO forge_worker`. Sans organisation posée, une requête ne voit aucune ligne. Les tables de conversation (`conversations`, `conversation_knowledge_bases`, `conversation_messages`, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`) et d'analyse (`analyses`, `analysis_documents`, *012*) et les exécutions de workflow (`workflow_runs`, *018*) sont filtrées sur l'organisation **et** la personne. Depuis la *020*, `workflows`, `workflow_knowledge_bases` et `workflow_shares` sont filtrées par organisation, comme les agents : le service décide qui voit quoi.
- Le code filtre **aussi** explicitement par organisation : deux barrières indépendantes (constitution X). Les clés étrangères composites `(organization_id, id)` empêchent une ligne de pointer vers une autre organisation.
- **Rôles Postgres** : `forge_owner` (migrations), `forge_app` (l'API, sans `BYPASSRLS`, ne possède rien), `forge_self_reader` (`NOLOGIN`, propriétaire des fonctions `app_my_*`), `forge_worker` (le worker, `LOGIN NOSUPERUSER NOBYPASSRLS` : documents, passages, tâches, `INSERT` dans `audit_events` ; ni sessions ni utilisateurs ; *006* : branchements et miroir Drive, connexion et rôles des seuls titulaires de l'organisation en cours), `forge_dispatcher` (`NOLOGIN`, propriétaire de `app_claim_ingestion_job` et `app_claim_drive_mount`, ne voit que `ingestion_jobs` et les colonnes d'horaire et de bail de `drive_mounts`), `forge_spending` (`NOLOGIN`, *013*, le total de la plateforme), `forge_expiry` (`NOLOGIN`, *018*, propriétaire des trois fonctions qui terminent des exécutions ; il efface les réponses et le texte en attente sans pouvoir les lire), `forge_eraser` (`NOLOGIN`, *030*, propriétaire des trois fonctions d'effacement ; ses politiques ne montrent que les organisations dont la date est passée, et il n'y lit que des identifiants), `forge_support` (`NOLOGIN`, *031*, propriétaire des quatre fonctions de l'accès de support ; il ne lit que les colonnes de la fiche, et seulement des organisations où la personne a un accès ouvert).
- Les lectures « à moi » qui traversent les organisations (mes organisations, mes invitations) passent par trois fonctions `SECURITY DEFINER` possédées par `forge_self_reader`, lui-même soumis à des politiques limitées à l'utilisateur courant. Les autres fonctions de la liste blanche réservent une tâche ou un branchement Drive, comptent la dépense de la plateforme (*013*), et terminent les exécutions de workflow expirées ou coupées, d'une personne qui part (*018*), ou d'une personne qui perd l'accès au workflow (*020*), effacent une organisation condamnée (*030*), et portent l'accès de support (*031*).
- Des tests de fuite couvrent chaque table, par l'API **et** par le worker (`backend/tests/db/test_isolation.py`), et un test d'introspection refuse toute table d'organisation non protégée. Le service d'embeddings ne voit aucune organisation.
- Les originaux sont séparés par organisation sur le disque, sous des noms d'identifiants.

## Mémoire des conversations

Une conversation appartient à un utilisateur dans une organisation (table `conversations`, RLS organisation + propriétaire). Son modèle (`model_id`) est fixé à la création : `forge_app` ne peut modifier que le titre, sa clé et la date du dernier message (014). Son `thread_id` est un UUID créé par le serveur et renvoyé dans `metadata`. Un `thread_id` inconnu ou appartenant à quelqu'un d'autre répond 404. Les conversations survivent au redémarrage :

- **`assistant`** : checkpointer `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`), sous la clé `organisation/utilisateur/conversation`. `app/agents/checkpoints.py` ouvre pour chaque exécution une connexion **dédiée** `forge_app`, hors du pool (`autocommit`), y pose le contexte RLS pour toute sa durée et la ferme à la fin, annulation comprise, après l'écriture en cours ; la route exécute `graph.copy(update={"checkpointer": saver})` avec `durability="sync"`. Les tables `checkpoints`, `checkpoint_blobs` et `checkpoint_writes` sont créées par la migration 0005 (DDL recopié de la bibliothèque, `setup()` n'est jamais appelé), avec `organization_id` et `user_id` générés depuis la clé.
- **`rag`** : aucun checkpointer (son état contient le texte des passages). Sa mémoire est `conversation_messages` : questions, réponses affichées et **références** des citations (`{n, chunk_id, document_id, knowledge_base_id, address}`, une contrainte `CHECK` refuse toute autre clé). Jamais le texte d'un passage ni le nom d'un document. Les bases de la conversation sont dans `conversation_knowledge_bases`. Un échange arrêté par la personne peut y rester, sans plus jamais servir (*025*) : la 014, qui montrera l'historique, devra décider comment le présenter.
- **Agent configuré** (*009*) : la même mémoire que `rag`, avec `agent_name = 'configured'` et `configured_agent_id`. Supprimer l'agent vide cette seule colonne : plus aucun agent ne peut continuer la conversation, mais ses citations restent ouvrables par son auteur, avec ses droits du moment.
- **Analyste** (*012*) : `conversation_messages`, comme `rag`, pour la demande et le résultat affiché. `analyses` garde la demande, sa reformulation, le statut, la dépense de la préparation, le maximum, les limites et le lien vers le résultat ; `analysis_documents`, les identifiants des documents du plan et la façon dont chacun a été lu. Jamais une note, un brouillon, un passage ni un nom de document. Sans checkpointer.
- **Mission** (*033*) : `conversation_messages`, pour la demande et le résultat. `missions` garde la demande avec ses corrections, le plan montré, l'état des tâches, l'état final, ce qui manque (positions et causes), les révisions (positions, causes, capacités), les calculs (*035* : documents, recette, empreinte), les lectures (identifiants) et la dépense de la préparation. Jamais une note, un résultat intermédiaire, un passage ni un nom de document. Sans checkpointer.
- **Workflow** (*018*) : aucune conversation. `workflows` garde la configuration ; `workflow_runs`, l'exécution : étapes du lancement, statut, compteurs, coûts et références des sources. Les réponses, et ce qui attend un accord, sont effacés à la fin. Jamais une note, un passage ni un nom de document. Sans checkpointer.

## Dépenses (spec 013)

Montants en millionièmes de dollar ; un mois est son premier jour. Migration 0012.

| Table | Contenu | Accès |
|---|---|---|
| `person_spending` | ce qu'une personne a utilisé dans une organisation pendant un mois, réserves comprises | lue par l'organisation, écrite par la personne seulement (RLS) ; le code décide qui voit quoi |
| `spending_reservations` | une réserve par appel (ou par analyse ou segment de workflow lancé), puis son coût réel | organisation **et** personne (RLS) |
| `platform_spending` | total de la plateforme, par mois | aucun rôle de connexion ; seule `app_count_platform_spending` l'écrit, et ne rend que vrai ou faux |

Le total d'une organisation est la somme de ses personnes : aucun second compteur. La dépense d'une personne partie y reste. Les limites sont dans `organizations` (trois colonnes) et `memberships.spending_limit_micros`.

## Journaux

- **Audit d'organisation** (table `audit_events`, append-only pour `forge_app`, `INSERT` seul pour `forge_worker`) : création, renommage, invitations, changements de rôle, retraits, départs, refus de permission, règles de modèles modifiées (`models.rules_updated`, avant et après, modèles permis pour le confidentiel compris) ; *013* : `spending.limits_updated` et `spending.member_limit_updated`, montants avant et après. Depuis la 004 : `knowledge_base.created`, `.renamed`, `.level_changed`, `.deleted`, `.admin_access`, `.owner_designated`, `.ownerless`, `.access_denied` ; `kb_member.added`, `.removed`, `.role_changed`, `.lost` ; `document.uploaded`, `.upload_rejected`, `.rejected_dangerous` (écrite par le worker, sans acteur), `.deleted`. Une entrée de document ne contient que `document_id`, `knowledge_base_id`, `media_type`, `size_bytes` et une raison fermée : jamais le nom ni le contenu. Lisible par les Propriétaires et les Admins.
- **Journal d'usage** (entrées du même journal) : `agent.run`, une par exécution ou refus, avec utilisateur, agent, modèle, fournisseur, mode et résultat (`completed`, `provider_error`, `agent_error`, `interrupted`, `stopped`, `refused`) ; *013* : `cost_micros` pour toute exécution, lu dans son compte et jamais recalculé (0 pour un modèle gratuit) ; `model_calls` pour `assistant`, sous-agents compris ; `spending_limit` (`person`, `organization` ou `platform`, sans montant) pour un refus ou un arrêt `spending_limit_reached` ; pour `rag`, en plus `knowledge_base_ids`, `partial_access` et, pour une exécution terminée, `passages`, `document_ids`, `citations_kept`, `citations_removed`, `outcome` ; *008* : `model_calls`, `input_tokens`, `output_tokens` (totaux des appels, `null` si un fournisseur ne les donne pas tous) et `second_search`, aussi pour une exécution en échec. `knowledge_base.search` pour la recherche directe (`knowledge_base_ids`, `passages`, `document_ids`). Écrit après l'exécution dans une transaction courte (`organization_transaction`), protégée de l'annulation dans le flux. Jamais de question, de réponse, de texte ni de nom. *006* : six champs `drive_*` (passages, exclusions, vérifications, état de la connexion) y sont enregistrés pour l'opérateur seulement : `GET /organization/audit` les retire (`audit.OPERATOR_ONLY_DETAILS`).
- **Analyste** (*012*) : `agent.plan_decided` pour chaque plan approuvé, refusé ou abandonné (décision, modèle, nombre de documents gardés et retirés), et un `agent.run` par préparation et par analyse : `stage`, `knowledge_base_ids`, `model_calls`, `input_tokens`, `output_tokens` (`null` si un appel ne les a pas donnés), `cost_micros` ; pour une analyse, en plus, `limits`, `document_ids` et, terminée, les nombres de citations. Jamais la demande, la reformulation, une recherche, une note ni un nom. `forge.agents` ne reçoit que des classes d'exception, sans trace.
- **Missions** (*033*) : les mêmes entrées, cible `mission`. `agent.run` ajoute `capabilities`, `tasks`, `dependencies` et, à la fin, `tasks_failed`, `tasks_avoided`, `revisions` et `ending` (*034*), `calculation_outcome`, `calculation_operations` et `calculation_rows` (une tranche, *035*). Jamais une colonne, une valeur, une demande, un plan, une consigne ni un résultat.
- **Web** (*037*) : `agent.run` ajoute `web_searches`, `web_pages`, `web_agreements` et `web_refused`, coût du moteur compris dans le total. `organization.web_changed` : `enabled`, `only_listed`, `added`, `removed` (des nombres). Jamais un mot cherché, une adresse ni un site.
- **Services d'une Mission** (*044*) : `agent.run` ajoute `services_found`, `services_kept`, `services_calls`, `services_failed`, `services_agreements` et `services_refused`, des nombres. `workflow_run.result_exported` d'une Mission vise l'agent. Jamais un mot, un objet, un titre, une adresse, un paramètre ni une réponse.
- **Courriels** (*041*) : `mail.batch_ended`, une entrée par lot confirmé ou expiré : préparés, mis de côté, envoyés, refusés, incertains, non envoyés, retirés, et un motif fermé. Des nombres : jamais une adresse, un objet ni un texte. *045* : `mail.rule_activated`, `mail.rule_suspended`, `mail.rule_ended` (motif fermé, limites, nombre envoyé) et `organization.mail_rules_changed` ; `by_rule` sur le lot parti sans clic.
- **Choix automatique** (*038*) : `agent.mode_chosen`, cible l'agent du mode : `mode`, `rule`, `rules_version`, `strength`, `mode_by`, `model_by`, modèles, coût. `agent.run` ajoute `automatic` et `models` quand Forge a choisi le modèle, et `tasks_redone` pour une Mission. `models.rules_updated` ajoute les rangs, avant et après. Jamais un mot de la demande.
- **« Forge »** (*040*) : `agent.mode_chosen` ajoute `asked_action`, `action_allowed`, `screen`. `agent.action_opened` quand une personne ouvre un écran depuis une carte : `kind`, sorte et identifiant de l'élément, jamais une issue ; celle-ci est journalisée par l'écran, comme toujours. Jamais un nom ni un mot de la demande.
- **Workflows** (*018*) : `workflow.created`, `.updated`, `.deleted` (champs changés, nombre d'étapes et de bases ; à la suppression, `by_administrator`) et `workflow.run`, un par fin d'exécution ou lancement refusé : blocs, issue, raison, étape en échec par son numéro, limites, validations, appels, tokens, coût. Une expiration n'a pas d'acteur, ni la fin d'une exécution dont la personne a perdu l'accès. *020* : `workflow.shared` et `.unshared` (portée, personne, raison), `.owner_changed` (ancien et nouveau), `.admin_access`, `.ownerless`. Jamais un nom de workflow ou d'étape, une consigne, une question, une réponse ni un texte.
- **Méthodes** (*039*) : `workflow.created`, `.updated` et `.deleted` portent `method: true`. `agent.run` d'une Mission lancée ainsi porte `method_id` ; l'aide aux variables est l'étape `method`. Jamais une question, une réponse ni une consigne.
- **Fichiers d'un résultat** (*036*) : `result.file_made`, cible l'agent ou le workflow : `kind` (`word`, `slides`, `excel`), `reason`, `sections`, `slides`, `tables`, `with_sources`. `organization.result_files_changed` : `enabled`. Jamais un titre, un nom de fichier ni un texte.
- **Propositions** (*021*) : `workflow.proposed`, une entrée par demande : personne, modèle, issue (`proposal`, `precisions`, `impossible`, `rejected`, `stopped`, `failed`, `refused`), appels, tokens, coût. Jamais le besoin, la proposition ni une explication.
- **Journal plateforme** (logger `forge.security`) : connexions réussies ou refusées, déconnexions, sessions rejetées, tentatives sur une organisation dont on n'est pas membre ou sur une base dont un Membre n'est pas membre. Aucun secret : champs fermés, paramètres SQL masqués, query string du callback masquée dans le journal d'accès.
- **Journaux techniques de la 004**, à champs fermés (identifiants, codes, compteurs, durées ; jamais un nom de document, un texte, une question ni un message d'exception) : `forge.ingestion` (worker), `forge.embeddings` (service d'embeddings), `forge.search` (503 de la recherche), `forge.storage` (original non supprimé), `forge.documents` (dépôt interrompu).
- **Erreurs d'agent** (logger `forge.agents`, niveau ERROR) : l'agent, le mode (`invoke` ou `stream`), l'organisation, l'utilisateur, le modèle et le fournisseur. Une erreur de fournisseur (`model_error`) est journalisée **sans** trace, avec sa catégorie et le nom de sa classe ; toute autre exception (`agent_error`) avec sa trace, qui garde les classes et les lignes de code, sans le texte des exceptions, qui peut citer un contenu (`security_log.without_texts`, *009*). Jamais le message de l'utilisateur. Le client ne reçoit qu'un message générique (constitution VIII).
- **Masquage des clés** : `SecretRedactionFilter`, installé au démarrage sur `forge.agents` et `forge.security`, remplace par `[redacted]` toute valeur `SecretStr` de `Settings` (dont `EMBEDDING_SERVICE_KEY`).

## Ajouter un agent (socle actuel)

1. Créer `backend/app/agents/<nom>/` avec `graph.py` et `prompts.py` (copier `assistant/` pour un agent à outils, `rag/` pour un graphe fixe). `graph.py` expose `NAME`, `DESCRIPTION`, `REQUIRED_CAPABILITIES` (ce qu'un modèle doit savoir faire : `{"tools"}` pour `assistant`, rien pour `rag`) et `build(model, checkpointer)`.
2. L'enregistrer dans `AGENTS` (`registry.py`) avec `uses_knowledge_bases` et `persistence` (`checkpointer` ou `messages`), `max_output_tokens` et, si besoin, `requires_known_price` et `requires_approval`, et dans `studio.py` et `langgraph.json`.
3. Écrire les tests : outils (purs) et API avec `member_client(*replies)` (un Membre authentifié, faux modèles) ou `world.client_as(..., models=FakeModels(...))`.
4. Il apparaît automatiquement dans le sélecteur du frontend, pour les rôles qui ont `agents:use`, avec les modèles utilisables pour lui.

Ajouter un modèle d'un fournisseur déjà intégré = une entrée dans `catalog.py`. Les tests paramétrés sur le catalogue (construction, réglages refusés, cohérence avec les profils LangChain) la couvrent seuls. Elle n'est autorisée dans aucune organisation tant qu'un Admin ne l'a pas choisie.

Cette méthode concerne les **types** d'agents écrits en code. Les agents créés par les utilisateurs sont de la **configuration** en base (voir « Agents configurés »).

---

# Partie B : architecture cible

Le schéma complet et les flux « question » et « ingestion » sont dans la [section 2 de l'ADR-0002](adr/0002-architecture-rag-multi-organisations.md#2-vue-densemble). Ils ne sont pas recopiés ici pour qu'il n'y ait qu'une seule version de référence.

## Composants et état d'avancement

| Composant | Décision | Spec | État |
|---|---|---|---|
| Postgres partagé, `organization_id` + RLS | D1 | 001 | **fait** |
| Connexion Google (OIDC), session en cookie httpOnly, CSRF | D2 | 001 | **fait** |
| RBAC d'organisation (Propriétaire, Admin, Membre, Invité), `require(permission)` | D3 | 001 | **fait** |
| Passerelle modèles : Claude, Gemini, OpenAI, local | D11 | 003 | **fait (003)** |
| Choix du modèle selon la confidentialité de la base | D11 | 004 | **fait (004)** |
| Bases de connaissances, RBAC par base, dépôt sécurisé | D3, D15 | 004 | **fait (004)** |
| Stockage des originaux (dossier `data/` en local, Cloud Storage en cible) | D5, D14 | 004, 010 | **fait (004)** en local ; Cloud Storage en 010 |
| Worker d'ingestion et file de tâches Postgres | D6 | 004 | **fait (004)** : file maison, pas procrastinate (ADR-0005) |
| Lecture des documents (Docling + OCR) | D7 | 004 | **fait (004)** |
| Embeddings bge-m3 locaux, pgvector | D5, D8 | 004 | **fait (004)** : service d'embeddings, seul détenteur de bge-m3 (ADR-0005, décision 6) |
| RAG v1 avec citations | D9, D10 | 004 | **fait (004)** : recherche dense seule, découpage structuré |
| Évaluations, tests de fuite et d'injection | D13 | 005 | **fait (005)** : outil de test hors plateforme (ADR-0006), référence enregistrée le 2026-12-16 |
| Connecteur Drive, synchro quotidienne, intersection des droits | D4, D6 | 006 | **fait (006)** : jamais essayé avec le vrai Google, à faire avant tout usage avec de vrais fichiers |
| Recherche hybride (vecteurs et mots exacts) | D8, D9 | 007 | close (22 décembre 2026) : active ; effet sur les réponses d'un vrai modèle non mesuré |
| Reranking | D9 | 010 (juste après la 007) | close (22 décembre 2026) : option locale, désactivée par défaut, trop lente sur le poste de mesure. [Résultats](../specs/010-reranking/review.md) |
| Contextualisation des passages | D9 | 011 (juste après la 010) | close (22 décembre 2026) : code et niveau 1 faits, désactivée par défaut ; gain non mesuré, sans campagne réelle |
| Agent RAG robuste (graphe fixe) | D10 | 008 | close (22 décembre 2026) : active ; gain sur les réponses réelles non mesuré |
| Agent Analyste : graphe fixe ([ADR-0014](adr/0014-analyste-graphe-fixe-et-accord-en-base.md)), avec approbation humaine avant chaque analyse et coût maximal ; ses parties serviront de blocs aux workflows (ADR-0013) | D10 | 012 | **fait (012)** : revue approuvée le 2026-12-23 ; qualité et coûts réels non mesurés |
| Agents en configuration, partage, accès partiel, audit | D12 | 009 | **fait (009)** |
| Quotas par personne et par organisation | D3, D12, D15 | 013 | **fait (013)** : revue approuvée le 2026-12-24 ; facture réelle des fournisseurs non comparée |
| Workflows créés par chacun : suite de 2 à 6 étapes choisies parmi des blocs, avec coût maximal affiché avant le lancement ([ADR-0013](adr/0013-workflows-assembles-par-blocs.md)) | D12 | 018 | **fait (018)** |
| Partage et gestion des workflows (portées, administrateurs, départ du propriétaire) | D12 | 020 | **fait (020)** |
| Modèles de workflows prêts à copier | D12 | 019 | **fait (019)** ; qualité des textes avec un vrai modèle non mesurée |
| Réponses bien affichées : mise en forme, liens, code, tableaux, formules, bouton « Arrêter » | D13 | 025 | **fait (025)** |
| Sources plus riches, état des étapes, tri des tableaux | D9, D13 | 026 | **fait (026)** : revue approuvée le 2026-12-25 |
| Graphiques et indicateurs, en blocs typés, faits à partir des nombres retrouvés dans les sources | D13 | 027 | **fait (027)** : revue approuvée le 2026-12-26 |
| Décrire son besoin et recevoir un workflow prérempli | D12 | 021 | fait (021), sauf l'essai avec un vrai modèle |
| Envoyer un résultat vers Google Docs ou Sheets, avec accord à chaque envoi | D12, D13 | 022 | fait (022), sauf l'essai avec le vrai Google |
| Lire Gmail de la personne qui lance, en lecture seule | D4, D13 | 023 | fait (023) |
| Lire l'Agenda de la personne qui lance, en lecture seule | D4, D13 | 029 | **fait (029)** ([ADR-0032](adr/0032-lecture-de-l-agenda-en-lecture-seule.md)) ; jamais essayé avec le vrai Google |
| Serveurs MCP d'une liste approuvée par un administrateur | D12, D13 | 024 | fait (024) |
| Historique des conversations, lisible par leur seul auteur | D12 | 014 | **fait (014)** |
| Versions d'agents : brouillon et publication, duplication, questions suggérées | D12 | 015 | **fait (015)** |
| Refonte de l'interface : style commun, page du document autour du passage cité | — | 016 | **fait (016)** |
| Fichiers joints à une discussion : privés, supprimés avec elle, cités comme les autres documents | D11, D15 | 017 | **fait (017)** |
| Images et pages de PDF montrées par des aperçus faits par Forge ; audio et vidéo reportés | D13, D15 | 028 | **fait (028)** |
| Suppression d'une organisation : suspension, délai de 14 jours, puis effacement complet ([ADR-0025](adr/0025-effacement-d-une-organisation.md)) | D3 | 030 | **fait (030)** |
| Accès de support de l'opérateur : demandé, accepté par un Propriétaire, limité dans le temps, sans aucun contenu ([ADR-0028](adr/0028-acces-de-support-par-une-fiche.md)) | D3 | 031 | **fait (031)** |
| Banc d'essai des missions : 30 demandes complètes, quatre façons de les traiter, règle de décision écrite d'avance ([ADR-0026](adr/0026-missions-plan-propose-controle-puis-execute.md)) | D13 | 032 | **fait (032)**, la mesure réelle attend l'accord de l'utilisateur |
| Copilote dans le navigateur : une question sur la page ouverte, en lecture seule, sur un geste de la personne | D2, D11, D13 | 042 | **fait (042)** ; extension non publiée, chargée à la main ; jamais essayée avec un vrai modèle |
| Missions : registre des capacités, plan en graphe proposé, contrôlé, approuvé, exécuté une tâche à la fois ([vision complète](missions-vision.md)) | D10, D12 | 033 | **fait (033)**, coupé par défaut (`MISSIONS_ENABLED`) ; jamais essayé avec un vrai modèle |
| Missions en parallèle, vérifiées, révisées deux fois au plus ; **décision de les garder ou non** | D10, D13 | 034 | **fait (034)** ; la décision attend une campagne réelle, avec l'accord de l'utilisateur ; coupé par défaut |
| Calculs exacts sur des tableaux et fichier Excel | D13 | 035 | **fait (035)**, dans les Missions, coupées par défaut ; jamais essayé avec un vrai modèle |
| Rapports Word et présentations PowerPoint | D13 | 036 | **fait (036)** ; Word sous l'Analyste, la Mission et le workflow, PowerPoint dans les Missions, coupées par défaut |
| Recherche web sans fuite de données privées | D13 | 037 | **fait (037)**, dans les Missions, coupé par défaut ; attend une clé de Brave Search (`WEB_SEARCH_API_KEY`) ; jamais essayé avec le vrai moteur |
| Choix automatique du mode et du modèle ([ADR-0030](adr/0030-des-faits-puis-une-regle-pour-choisir.md)) | D11 | 038 | **fait (038)**, dans « Forge » depuis la 040 ; la mesure réelle attend l'accord de l'utilisateur |
| Mission réussie enregistrée comme méthode | D12 | 039 | **fait (039)**, avec les Missions, coupées par défaut ; jamais essayé avec un vrai modèle |
| Un seul agent pour piloter Forge ([ADR-0031](adr/0031-une-discussion-un-mode-par-message.md)) | D10, D12 | 040 | **fait (040)** ; « Forge » est proposé, et s'ouvre en premier avec `FORGE_HOME` ; jamais essayé avec un vrai modèle |
| Envoyer des courriels depuis son Gmail, chaque lot confirmé ([ADR-0034](adr/0034-envoyer-des-courriels-un-lot-prepare-puis-confirme.md)) | D13 | 041 | **fait (041)**, dans les Missions, coupé par défaut ; jamais essayé avec le vrai Gmail ni un vrai modèle |
| Le copilote agit sur la page, chaque action qui engage confirmée ([ADR-0036](adr/0036-le-copilote-agit-sur-la-page.md)) | D13 | 043 | **fait (043)**, coupé par défaut ; jamais essayé avec un vrai modèle |
| Gmail, Agenda, Google Docs et outils externes dans l'agent unique ([ADR-0033](adr/0033-sources-personnelles-et-outils-externes-dans-les-missions.md)) | D13 | 044 | **fait (044)**, dans les Missions, coupées par défaut ; jamais essayé avec le vrai Google, un vrai serveur ni un vrai modèle |
| Envois automatiques selon une règle approuvée d'avance ([ADR-0035](adr/0035-envois-selon-une-regle-approuvee.md)) | D13 | 045 | **fait (045)**, coupé par défaut ; jamais essayé avec le vrai Gmail ni un vrai modèle |
| Déploiement GCP | D14 | 010 | à faire |

« fait (004) » et « fait (005) » : le code, ses tests, les vérifications avec les vrais modèles et la revue de la spec sont faits ; les deux specs attendent leur fusion dans `main` (branches `feat/004-bases-de-connaissances` et `feat/005-evaluations-rag`).

## Ce qui va changer dans le socle actuel

Ce tableau dit ce qui sera remplacé dans l'existant, et quand, pour que personne ne s'appuie sur un choix qui va disparaître.

| Aujourd'hui | Demain | Spec |
|---|---|---|
| ~~Routes `/api/agents/*` ouvertes à tous~~ | Toute route exige une session et une permission (refus par défaut) | 001 : **fait** |
| ~~Aucune base de données~~ | Postgres + pgvector dans Docker en local | 001 : **fait** |
| ~~Checkpointer `InMemorySaver`, perdu au redémarrage~~ | Checkpointer Postgres pour `assistant`, table `conversation_messages` pour `rag` | 004 : **fait** |
| ~~Un seul modèle, fixé par `LLM_MODEL`~~ | Modèle choisi par conversation dans un catalogue, selon les règles de l'organisation et les capacités exigées par l'agent | 003 : **fait** |
| ~~`decide()` ignore la confidentialité des données~~ | Modèles permis selon le niveau de confidentialité de la base interrogée | 004 : **fait** |
| Deux niveaux de confidentialité (`standard`, `confidential`) et une seule liste de modèles permis pour le confidentiel | Niveaux et règles plus fins si une spec le demande | à définir |
| ~~Le dépôt est le seul moyen d'alimenter une base~~ | Connecteur Drive, synchro quotidienne, intersection des droits | 006 : **fait** |
| Recherche dense seule (pgvector, HNSW), découpage structuré sans contextualisation | Recherche hybride, reranking, contextualisation | 007, 010, 011 |
| ~~Agent `rag` v1 : une recherche par question~~ | Graphe fixe, avec une seconde recherche au plus après un « non trouvé » ; gain sur les réponses réelles non mesuré | 008 : close (22 décembre 2026) |
| ~~Aucun agent ne lit de documents entiers~~ | Agent Analyste : graphe fixe, accord humain avant chaque analyse (ADR-0014) | 012 : **fait** |
| Un seul déroulé pour tous les agents configurés | Workflows : chacun assemble ses étapes | 018 |
| ~~`AGENTS` : dictionnaire Python codé en dur~~ | Types d'agents dans le code + agents configurés en base par les utilisateurs | 009 : **fait** |
| ~~Invité sans aucun accès aux agents ni aux bases~~ | Accès aux agents partagés avec lui | 009 : **fait** |
| Originaux sur le disque local (`data/originals/`, `OriginalStore`) | Cloud Storage, par le seul module de stockage | 010 |
| Service d'embeddings sur la boucle locale (127.0.0.1), authentifié par une clé partagée de `.env` | Composant joint par l'API et le worker sur un réseau privé ; adresse et authentification réexaminées | 010 |
| API, worker, enfant de lecture et service d'embeddings lancés en processus Windows par `dev.ps1`, sans plafond de mémoire par processus | Conteneurs, avec limites de mémoire | 010 |

## Principes qui encadrent la cible

Les règles X, XI et XII de la [constitution](constitution.md) découlent de l'ADR-0002 : isolation des organisations, aucune élévation de privilèges, et les documents traités comme des données. Chaque `plan.md` doit expliquer comment il les respecte.

### Historique personnel (014, ADR-0021)

Fondations 0021 : titre, clé normalisée, date du dernier message, index de liste et d'expiration ;
statut discarded des réponses. Les trois tables du checkpointer ont une clé composée générée vers
la conversation, avec suppression en cascade. Le rôle forge_app reçoit uniquement UPDATE sur les
trois colonnes de métadonnées et DELETE sur les conversations de son contexte ; forge_expiry possède
deux fonctions restreintes qui suppriment après expiration ou départ d'un non-membre. La permission
conversations:manage_own est accordée aux quatre rôles.

Routes disponibles : POST /api/conversations/list, GET /api/conversations/{id},
GET /api/conversations/{id}/exchanges, PUT /api/conversations/{id}/title, DELETE /api/conversations/{id}
et DELETE /api/conversations. Les mots sont dans le corps du POST, jamais dans l'adresse. L'API
filtre par auteur, organisation, droits courants et échéance. La relecture masque une réponse au
moindre document devenu inaccessible. Le worker appelle la fonction d'expiration toutes les heures.
Le flux SSE peut signaler conversation_deleted, et agent.run porte le motif fermé correspondant.

### Fichiers joints (017, ADR-0022)

- **Données** : un fichier joint est une ligne de `documents` sans base, avec `conversation_id`, `attachment_level` et `uploaded_by`. Ses passages portent la conversation et la personne. Clés composites en cascade : supprimer la conversation ou le fichier supprime le document, ses passages, leurs vecteurs et son travail. L'original part juste après le commit, sinon au balayage du worker.
- **Isolation** : la politique RLS de `documents` et de `chunks` ne montre un fichier joint qu'à son auteur, jamais à un administrateur. `forge_worker` le voit par organisation, pour le lire.
- **Ajout** : contrôles de la 004, puis une transaction qui relit les droits, verrouille l'organisation, vérifie les limites (20 Mo, 10 par conversation, 1 Go par personne, plafond de l'organisation) et le modèle, puis écrit. Un refus ne laisse rien, ni fichier, ni conversation.
- **Lecture** : le worker prend les fichiers joints avant les documents des bases, avec 200 pages et 10 minutes au plus.
- **Lecture immédiate** (047, ADR-0037), par défaut : l'en-tête `X-Attachment-Reading` vaut `immediate` (absent : pareil) ou `indexed`. `immediate_reading.py` lit le fichier pendant son dépôt, dans un processus isolé et sans modèle (`light_reader.py`), et `attachments.add` écrit ses passages sans vecteur ni travail d'indexation. `documents.expires_at` (7 jours) est appliqué par RLS avec l'horloge de la base ; `app_expire_attachments` efface ensuite, au dépôt suivant ou par le worker. Une question sur ces seuls fichiers n'est pas vectorisée (`search.immediate_passages`). Une image ou un scan est refusé (`attachment_not_read`, `no_text`) : la personne demande alors la lecture indexée.
- **Calcul** (048, ADR-0038) : quand un tableau est joint, le nœud `calculate` de `rag` fait remplir une fiche au modèle, puis Forge calcule (`agents/rag/calculating.py`). `conversation_messages.calculations` garde de quoi refaire le calcul, jamais une ligne du fichier.
- **Photo** (048) : `ImmediateReading.photo` refait l'image à 1 568 px dans le processus isolé, sans rien d'autre que ses pixels ; `agents/photo/reader.py` la fait recopier en tableau par un modèle de capacité `vision`. La personne corrige ou confirme chaque case douteuse, puis le tableau est joint comme un CSV.
- **Créer en discutant** (049, ADR-0039) : `agents/guide/agent.py` remplit l'une de deux fiches fermées, `AskOne` ou `ProposeAssistant`. `services/agent_guides.py` garde une ligne `agent_guides` par personne, 30 jours (migration 0043) ; la création passe par `configured_agents.create`. L'essai (`guide_revision`) donne les consignes et les bases de la fiche à une question de la discussion. Un agent sans aucune base travaille sur les fichiers joints : 409 `agent_needs_file` sans fichier.
- **Recherche** : `search.AttachedTo(conversation_id)` est le seul moyen de voir un fichier joint. Bases et fichiers se classent ensemble. Un fichier confidentiel compte dans la décision unique du modèle.
- **Durée** : une conversation créée par un fichier et restée sans question disparaît 24 heures après son dernier fichier (`unasked_until`, recherchée toutes les heures). Pour le reste, les fichiers suivent leur conversation (014).
- **Journaux** : aucune entrée d'audit pour un fichier joint, et l'usage d'une question n'en donne ni identifiant ni nombre. Le journal technique `forge.attachments` garde des identifiants, des codes, des tailles et des durées.

### Aperçus (028, ADR-0023)

- **Fabrication** : après une lecture réussie, le worker demande au processus isolé de refaire chaque page d'un PDF, d'un TIFF, d'un PNG ou d'un JPEG en JPEG (1 600 px au plus, vignette de 320 px pour une image), sans métadonnées. Le parent ne croit pas l'enfant : il revérifie type, taille et nombre. Une limite dépassée ou une panne laisse la page « sans aperçu », jamais le document en erreur.
- **Données** : `document_previews` (`bytea`), écrits dans la transaction qui indexe. La politique RLS suit celle du document ; la cascade aussi. `documents.preview_bytes` compte dans le plafond de l'organisation et dans le volume personnel. Rien pour un document Drive.
- **Service** : une seule route. `previews.viewable` dit quels documents une personne peut voir ; `preview_serving.serve` relit le droit de l'original à chaque image.
- **Où** : la vue d'une source (`CitationView.preview`), la galerie sous une réponse vérifiée (`GalleryBlock`, dernier bloc de `blocks`, 8 images au plus, calculée à chaque lecture et jamais enregistrée) et la liste des fichiers joints. Pas dans l'assistant, les workflows, la liste des documents ni la recherche directe.
- **Modèles** : aucun modèle ne reçoit une image ni ne peut en faire afficher une. Dépense inchangée.
- **Rattrapage** : `app.ingestion.preview_backfill` met en file des travaux `previews`, pris après tous les autres.

### Copilote du navigateur (042, ADR-0027)

- **Lien** : Forge → « Mes navigateurs » → « Relier ce navigateur ». La page demande un défi à l'extension, la personne confirme, le serveur donne un code, l'extension l'échange avec son secret (S256). `copilot_links` ne garde que l'empreinte du jeton. Personnel, sans organisation ; coupé par la personne, ou après 30 jours sans usage.
- **Geste** : le clic sur l'icône (ou `Alt+Maj+F`) ouvre le panneau et dépose le geste ; le panneau le prend une seule fois. Dans cet ordre : adresse lisible, réglage et sites interdits relus au serveur, contrôle des champs de mot de passe et de paiement, puis lecture du texte visible (60 000 signes au plus). Rien n'est lu sans geste, ni en arrière-plan.
- **Question** : `/copilot/ask` passe par l'agent `rag`. La page est un `RagContext.page`, échappée comme un passage, numérotée avec les sources des bases. L'étape qui écrit la recherche ne voit ni la page ni les anciennes réponses. Le niveau de la page est choisi par la personne ; le plus strict (page ou bases) décide du modèle.
- **Réglage de l'organisation** : `copilot_access` (`off` par défaut) et `copilot_forbidden_sites` (RLS forcé), relus à chaque demande et juste avant chaque appel à un modèle.
- **Ce qui reste** : la question, la réponse, le site (jamais l'adresse entière), le niveau, et le numéro des sources de page. Jamais le texte, le titre ni un extrait de la page : dans l'historique, « Cette page n'a pas été gardée ».
- **Journaux** : `agent.run` avec `copilot` et `page` (oui ou non), refus avec leur motif, événements du lien dans `forge.security`. Jamais un site visité.

### Le copilote agit sur la page (043, ADR-0036)

- **Qui peut quoi** : le serveur propose, l'extension juge et agit. Elle traite Forge comme s'il était hostile : une proposition mal formée, un élément inconnu ou une valeur sans origine rejettent le tout.
- **Conditions** : réglage de l'organisation (`copilot_acts`), site de la liste (`copilot_action_sites`), permission `copilot:act`, lien fait avec `may_act`, et accord de Chrome pour ce site au premier usage. Le réglage est relu à l'accord et avant chaque geste qui engage.
- **Relevé** (`hands.ts`, `look`) : au geste de la personne, au plus 150 éléments vus à l'écran, avec leur nom. Ce qui y est déjà écrit reste dans le panneau. Les références restent dans le monde isolé de l'onglet.
- **Proposition** (`agents/hands/`) : deux appels au plus. Le code vérifie mot pour mot que chaque valeur vient de la demande, de la page ou du passage nommé ; ce qui ne vient que de la page est marqué « À vérifier ». Jamais de base confidentielle.
- **Règles** (`rules.ts`) : mot de passe, code, carte, compte bancaire, fichier, robot, payer, signer, accepter, supprimer, partager et autre site restent à la personne. Tout autre clic engage, sauf un onglet, un volet ou un tri reconnus.
- **Faire** : un accord sur la liste, un accord de plus par geste qui engage, avec ce que le formulaire contient à cet instant. Un élément changé ou recouvert, une autre adresse, un autre onglet, une touche ou un clic de la personne arrêtent la suite. Un clic n'est jamais refait.
- **Après** : l'état lu dans la page, ce qu'elle annonce, « Remettre comme avant » tant que rien n'a été envoyé. Forge ne garde que des nombres.
- **Limites** : une image posée devant un bouton sans recevoir les clics n'est pas vue ; une page peut faire autre chose que ce que son bouton dit, ou enregistrer dès qu'un champ change sans le montrer. D'où la liste de sites tenue par l'administrateur.
