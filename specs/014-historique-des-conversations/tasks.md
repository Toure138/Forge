# Tâches : spec 014 — Historique des conversations, lisible par leur seul auteur

**État** : 12 tâches faites. 25 tâches en 7 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0021](../../docs/adr/0021-historique-suppression-reelle-et-expiration.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Sept, toutes de sécurité.
- **Interdits** : un titre, un mot cherché, une question, une réponse, un passage, un nom de document, de base ou d'agent, ou un paramètre d'outil dans un journal, une erreur ou une trace ; un mot cherché dans une adresse ; un titre dans un prompt ; une entrée d'audit pour renommer, supprimer, expirer ou partir ; une réponse relue sans le contrôle de **tous** ses documents ; un appel à un vrai modèle ou au vrai Google ; une lecture de la base `forge` ; `dangerouslySetInnerHTML`. L'agent ne modifie jamais `.env`.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_permission_matrix.py`, `test_route_protection.py` et `evaluations/test_surface.py` parmi ses tests.
- **Données** : Acme, Globex, Carole, Dave, Alice, Gina, bases « Contrats » et « Commercial », dossier Drive « Offres », agent « Juridique » (spec, exemples) ; modèles factices, faux Drive (`drive_world`), faux serveur MCP (024), horloge factice.
- **Branche** : `feat/014-historique-des-conversations`, partie de `feat/024-serveurs-mcp` terminée. Migration `0021_conversation_history`.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0021_conversation_history` : colonnes, droits de `forge_app`, clé de la mémoire de l'assistant.
  - **Contenu** — `conversations.title`, `title_key` (CHECK 1 à 100, paire NULL ensemble), `last_message_at NOT NULL`, index `ix_conversations_history` et `ix_conversations_last_message_at` ; `forge_app` `UPDATE (title, title_key, last_message_at)` et `DELETE` sur `conversations`. `conversation_messages.discarded` et `UPDATE (discarded)`. `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` : `conversation_id` générée, orphelins supprimés, clé composite `ON DELETE CASCADE`, index. `ix_analyses_conversation_id`. Dates d'avant la 014 (plan P1 : `FORCE` levé le temps des mises à jour ; `rag`, `configured`, `analyst` datées par leurs messages ; assistant et conversations vides à la date de la migration). Descente : tout retiré, `FORCE` intact.
  - **Tests** — `tests/db/test_isolation.py` (Globex ne voit, ne renomme ni ne supprime rien d'Acme, même sans filtre ; Alice ne renomme ni ne supprime une conversation de Carole ; un point de sauvegarde d'une conversation absente est refusé) ; `test_db_roles.py` (droits de colonne de `forge_app` : ni `model_id`, ni `agent_name`, ni `tool_server_id`) ; `tests/db/test_migrations.py::test_0021_legacy_dates_and_downgrade`, `::test_checkpoint_schema_matches_library_migrations` (toujours vert).
  - **Fichiers** — `migrations/versions/0021_conversation_history.py`, `app/db/tables.py`.
  - **FR-1, FR-18, FR-20, FR-22, FR-24, FR-28. AC-14, AC-15, AC-16, AC-18.**
- [x] **T002** `backend` — Les deux fonctions de `forge_expiry`.
  - **Contenu** — `app_expire_conversations(timestamptz, integer)` (`EXECUTE` `forge_worker`) et `app_delete_member_conversations(uuid)` (`EXECUTE` `forge_app`, organisation active, personne qui n'est plus membre) ; politiques et droits de colonne de `forge_expiry` sur `conversations` et `memberships` (plan, « Applicabilité vérifiée ») ; liste blanche des fonctions `SECURITY DEFINER`.
  - **Tests** — (S) `tests/db/test_conversation_functions.py` (expiration : toutes les organisations, seulement `<= cutoff`, limite, un nombre seulement ; départ : organisation active seule, rien si la personne est encore membre ; `forge_expiry` ne lit ni `title` ni un contenu) ; `test_db_roles.py` ; `test_migrations.py` (descente).
  - **Fichiers** — `migrations/versions/0021_conversation_history.py`.
  - **Garde** — `app_delete_member_conversations` sans la condition « n'est plus membre ».
  - **FR-22, FR-25, FR-28. AC-16, AC-17.**
- [x] **T003** `backend` [P] — Permission, durée de conservation, titres.
  - **Tests** — `test_permission_matrix.py`, `test_authz.py` (`conversations:manage_own` aux quatre rôles) ; `tests/test_config.py::test_conversation_retention_days` (365 par défaut ; 29 et 731 refusés sans la valeur) ; `tests/test_conversation_titles.py` (60 caractères coupés à la fin d'un mot, « … », retours à la ligne et caractères de format retirés, mot plus long que 60, vide ; clé sans accents ni majuscules ; renommage : bords retirés, 0 et 101 refusés, retour à la ligne refusé).
  - **Fichiers** — `app/core/authz.py`, `schemas/common.py`, `app/core/config.py`, `.env.example` (ligne commentée), `app/services/conversation_titles.py`.
  - **FR-3, FR-4, FR-5, FR-22. AC-1, AC-2, AC-3.**
- [x] **T004** `backend` — Le contrat, des deux côtés.
  - **Tests** — `tests/test_conversation_schemas.py` (`ConversationQuery` : 101 caractères, champ en trop : 422 ; `PastAnswer` : aucun champ de contenu hors de `shown` ; `AgentRef.kind`, `continuation.reason`, `status` fermés ; code SSE `conversation_deleted` ; détail `reason` d'`agent.run`) ; `lib/api.test.ts` « historique : liste, relecture, renommage, suppression » ; `lib/sse.test.ts` « conversation supprimée » ; `lib/errors.test.ts` ; `auditFormat.test.ts`.
  - **Fichiers** — `schemas/conversations.py`, `schemas/agents.py`, `schemas/analyses.py`, `schemas/audit.py`, `lib/api.ts`, `lib/sse.ts`, `lib/errors.ts`, `features/audit/auditFormat.ts`.
  - **FR-2, FR-7, FR-8, FR-10, FR-14, FR-20. AC-1, AC-4, AC-6, AC-10, AC-15.**
- [x] **T005** `docs` — ADR-0021 accepté (écrit avec le plan) ; `architecture.md` (routes, tables, droits, « Mémoire des conversations », protocole SSE, journaux, worker, feuille de route) ; `conventions.md` (règle de l'historique : auteur seul, droits du moment, suppression réelle) ; ADR-0002 (note sous D15), ADR-0003 (liste fermée : deux fonctions), ADR-0005 (décision 5 amendée) ; `docs/backend/base-de-donnees.md` (droits nouveaux, clé du checkpointer, `forge_expiry`) ; `docs/backend/regles.md` (`ClosedModel`, `ConversationGone`) ; `docs/frontend/bases-de-connaissances.md` (relecture) ; `docs/commandes.md` (`CONVERSATION_RETENTION_DAYS`, le worker doit tourner) ; `backend/CLAUDE.md` et `frontend/CLAUDE.md` (puces « Historique »).
  - **Preuve** — relecture ; pas de test.

**Fin de phase 1** — commit et push.

## Phase 2 — Lire la mémoire, contrôler les droits

- [x] **T006** `agent` [P] — Relire la mémoire de l'assistant sans modèle.
  - **Tests** — `tests/test_closed_model.py` (tout appel lève, synchrone, asynchrone, flux, outils liés ; aucun fournisseur importé) ; `tests/services/test_assistant_turns.py` (tours : questions et réponses seules ; appels d'outil, paramètres et réponses à phrases témoins, sous-agent `task`, blocs de raisonnement absents ; dernier message avec appel d'outil ou absent : « stopped » sans texte ; message de résumé ignoré) ; `tests/agents/test_assistant_reader.py` (conversation réelle écrite par des exécutions à modèles factices, avec la 024 : `registry.reader` relit tous les messages, aucun appel au modèle).
  - **Fichiers** — `app/core/llm/closed.py`, `app/agents/registry.py` (`reader`), `app/services/conversation_reading.py` (`assistant_turns`).
  - **Garde** — `ToolMessage` gardé dans les tours.
  - **FR-8. AC-4.**
- [x] **T007** `backend` [P] — Les droits du moment sur toutes les sources d'une réponse.
  - **Tests** — (S) `tests/services/test_answer_access.py` : `::test_each_cause_hides` (Carole retirée de « Contrats », document supprimé, base supprimée, passage disparu, Admin non membre : masquée, sans audit) ; `::test_drive_refused_failed_or_late` (partage perdu, faux Drive en erreur, plus de 3 s, Invité sans `drive:connect`) ; `::test_twenty_checks_at_most` (25 fichiers sur 20 échanges : 20 demandes au plus, réponses non vérifiées masquées) ; `::test_analysis_unread_document_hides` (trois lus, deux cités) ; `::test_no_source_shown_unchecked` ; `::test_access_back_shows_again`.
  - **Fichiers** — `app/services/answer_access.py`.
  - **Gardes** — un seul document vérifié au lieu de tous ; réponse Drive incertaine comptée lisible.
  - **FR-10, FR-11, FR-13, FR-26. AC-6, AC-7, AC-8, AC-17.**
- [x] **T008** `backend` — Ce qu'une personne voit.
  - **Tests** — `tests/services/test_conversation_visibility.py` (permission du type d'agent : Invitée, seulement « configured » ; 364 et 366 jours avec l'horloge factice, limite comprise ; `listed` sans question enregistrée, échange écarté seul ; `find` et l'ouverture d'une citation suivent la règle : 404 identique).
  - **Fichiers** — `app/services/conversations.py` (`visible`, `listed`, `find`, `_require_own`).
  - **FR-1, FR-17, FR-23, FR-27. AC-1, AC-13, AC-16.**

**Fin de phase 2** — commit et push.

## Phase 3 — L'historique

- [x] **T009** `backend` — Lister et filtrer.
  - **Tests** — `tests/services/test_conversation_list.py` (pages de 50 par curseur, ordre stable à date égale ; mots du titre seulement, sans accents ni majuscules, `%` et `_` cherchés tels quels ; titres d'avant la 014 calculés une fois, assistant compris ; agent configuré : nom actuel, `null` sans accès ; `deletable_count` avec les conversations cachées par la permission).
  - **Fichiers** — `app/services/conversations.py` (`list_page`, titres tardifs), `app/services/conversation_reading.py` (première question de l'assistant).
  - **FR-1 à FR-4, FR-19, FR-24. AC-1, AC-2, AC-11, AC-16.**
- [x] **T010** `backend` — Les routes de l'historique : lister, renommer, supprimer, tout supprimer.
  - **Tests** — `tests/api/test_conversation_history.py` : `::test_four_entries_sorted_titled` (une conversation par agent, un workflow, une sans question : quatre entrées ; aucun modèle appelé ; ni texte, ni base, ni modèle dans la réponse) ; `::test_pages_of_fifty` (120 : 50, 100, 120) ; `::test_filter_titles_only_accents` ; `::test_rename_rules` (titre piégé gardé tel quel, vide et 101 refusés, titre automatique jamais revenu après un message) ; `::test_configured_agent_renamed_unshared_deleted` ; `::test_delete_one_and_all` (404 ensuite ; « Tout supprimer » rend le nombre) ; inventaires de routes.
  - **Fichiers** — `app/api/routes/conversations.py`, `app/services/conversations.py` (`rename`, `delete_one`, `delete_all`).
  - **FR-1 à FR-5, FR-18, FR-19. AC-1, AC-2, AC-3, AC-11.**
- [x] **T011** `backend` — Rouvrir : les pages d'échanges de chaque agent.
  - **Tests** — (S) `tests/api/test_conversation_reading.py` : `::test_pages_of_twenty` (45 échanges : 20, 40, 45 ; `has_older`) ; `::test_assistant_without_tools_or_partial_text` (phrases témoins des paramètres et réponses d'outil de la 024 absentes de tout ce que le serveur envoie ; « stopped » sans texte) ; `::test_discarded_not_shown` ; `::test_analyst_results_and_none` (résultat, plan en attente, analyse refusée).
  - **Fichiers** — `app/services/conversation_reading.py` (pages), `app/services/analyses.py` (lecture), `app/api/routes/conversations.py` (`GET` ouverture et plus anciens).
  - **FR-7, FR-8, FR-9. AC-4, AC-5.**
- [x] **T012** `backend` — Rouvrir : réponses montrées ou masquées, et l'en-tête.
  - **Tests** — `test_conversation_reading.py` : `::test_hidden_answer_sends_nothing` (S : ni texte, ni sources, ni blocs, ni nom de document ou de base ; question gardée ; réponse sans source montrée ; accès rendu : réponse revenue) ; `::test_blocks_and_sources_recomputed` (« Juridique », graphique et cinq sources pour Carole ; Dave sans nom de base ; aucun bloc enregistré) ; `::test_header` (bases lisibles nommées, nombre des autres, Invité sans nom ; modèle ; `continuation` pour un modèle retiré par Alice, retiré du catalogue, non permis pour une base devenue confidentielle, et un agent inaccessible).
  - **Fichiers** — `app/services/conversation_reading.py`, `app/services/answer_access.py` (sources montrées, blocs), `app/api/routes/conversations.py`.
  - **FR-7, FR-10, FR-12 à FR-15. AC-6, AC-9, AC-10, AC-11.**

**Fin de phase 3** — commit et push.

## Phase 4 — Poursuivre

- [x] **T013** `backend` — Les échanges écartés, marqués en base.
  - **Tests** — `tests/api/test_discarded_exchanges.py` (flux du `rag` fermé entre l'écriture et `done` : marqué par le serveur ; `stopped_answer_ids` reçus : marqués ; identifiant d'autrui ou d'une autre conversation : rien ; à la relecture, échange absent ; au message suivant, le modèle factice ne le reçoit pas).
  - **Fichiers** — `app/api/routes/agents.py` (`_rag_events`, `_rag_response`, `_prepare`, `_prepare_configured`), `app/services/conversations.py` (`mark_discarded`, `history`).
  - **FR-9, FR-16. AC-5.**
- [x] **T014** `backend` — Poursuivre une conversation rouverte.
  - **Tests** — `tests/api/test_conversation_continue.py` : `::test_hidden_answer_not_given_to_the_model` (trois échanges, le deuxième cite un document illisible : premier et troisième échanges, deuxième question, pas la deuxième réponse ; même règle pour l'Analyste ; vérifications Drive dans les bornes du message) ; `::test_title_never_reaches_the_model` (titre piégé absent de tout ce que reçoit le modèle factice, pour chaque agent) ; `::test_model_unavailable_three_causes` (refus sans appel, aucun autre modèle) ; `::test_agent_unavailable_refused` ; `::test_message_moves_the_deadline` (`last_message_at` écrit, titre inchangé).
  - **Fichiers** — `app/api/routes/agents.py` (`_ask`, `_prepare`, `_start_rag`, `_stream_plan`), `app/services/conversations.py` (`create`, `history`), `app/services/analyses.py` (`history`), `app/services/answer_access.py` (bornes du message).
  - **FR-5, FR-14, FR-15, FR-16. AC-3, AC-10, AC-11, AC-12, AC-16.**

**Fin de phase 4** — commit et push.

## Phase 5 — Supprimer, conserver, partir

- [x] **T015** `backend` — Supprimer pendant une réponse ou une analyse.
  - **Tests** — (S) `tests/api/test_deletion_during_run.py` : assistant lent (avec un appel d'outil), `rag`, préparation et analyse de l'Analyste, pause de la 024 : suppression pendant l'exécution, puis aucune ligne de la conversation en base, `error` `conversation_deleted`, aucun autre appel au modèle, dépense comptée, `agent.run` `stopped` avec `reason: conversation_deleted` ; message d'un autre onglet : 404 ; `invoke` : 404.
  - **Fichiers** — `app/services/conversations.py` (`ConversationGone`), `app/api/routes/agents.py` (`stream`, `invoke`, `_rag_events`), `app/api/analysis_runs.py`, `app/services/analyses.py` (`keep_running`, `finish`, `close`), `app/services/tool_confirmations.py` (création), `app/services/model_gateway.py` (`reason`).
  - **Garde** — clé étrangère du checkpointer retirée.
  - **FR-18, FR-20, FR-21. AC-15.**
- [x] **T016** `backend` [P] — L'expiration par le worker.
  - **Tests** — (S) `tests/ingestion/test_conversation_expiry.py` (366 jours : cachée avant le passage, puis supprimée comme en AC-14 ; 364 : gardée ; ancienne sans date : comptée depuis la mise en service ; message au jour 300 : échéance repoussée ; deux organisations ; journal technique : le nombre et la durée seulement ; aucune entrée d'audit ; échec : classe seule, passage suivant).
  - **Fichiers** — `app/ingestion/conversation_expiry.py`, `app/ingestion/worker.py`.
  - **FR-22, FR-23, FR-24, FR-29. AC-16.**
- [x] **T017** `backend` [P] — Supprimer au départ.
  - **Tests** — (S) `tests/api/test_departure_conversations.py` (Carole part, ou Alice la retire : ses conversations d'Acme supprimées dans la même transaction, celles de Globex gardées, rien dans l'audit au-delà de `member.left` ou `member.removed` ; réinvitée : historique vide ; passée Invitée : rien supprimé ; Alice supprime « Contrats » ou « Juridique » : la conversation de Carole reste, réponses masquées ou poursuite refusée).
  - **Fichiers** — `app/services/memberships.py`, `app/services/conversations.py` (`delete_for_departure`).
  - **FR-25, FR-26. AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Sécurité

- [x] **T018** `backend` — Droits et isolation.
  - **Tests** — (S) `tests/api/test_conversation_rights.py` : pour chaque action (lister, filtrer, rouvrir, plus anciens, renommer, supprimer, tout supprimer, poursuivre, ouvrir une citation), Alice, Dave et Gina visant une conversation de Carole : réponse d'une conversation inexistante, rien modifié ; lecture sans filtre au nom de Globex : rien d'Acme ; Carole dans Globex : ses seules conversations de Globex ; `::test_guest_sees_configured_only`, `::test_guest_deletes_all` (AC-13) ; Alice, par toutes les vues d'administration, d'audit et de dépense : ni titre, ni nombre, ni date de conversation de Carole.
  - **Garde** — politique de `conversations` réduite à l'organisation.
  - **FR-17, FR-19, FR-27, FR-28. AC-13, AC-18.**
- [x] **T019** `backend` — La suppression ne laisse rien.
  - **Tests** — (S) `tests/api/test_conversation_deletion.py` : une conversation de chaque agent, textes témoins dans les questions, réponses, paramètres et réponses d'outil (024), un plan de l'Analyste en attente et une confirmation de la 024 en attente ; après suppression, lecture sans filtre de toutes les tables d'Acme (points de sauvegarde compris, octets) : aucun témoin, référence, base de conversation, mémoire ni analyse ; accord du plan : 404 ; clic de la confirmation : 404 ; entrées d'usage et dépense gardées ; « Tout supprimer » dans Acme : Globex intact.
  - **FR-18, FR-19, FR-21. AC-14.**
- [x] **T020** `backend` — Les journaux.
  - **Tests** — (S) `tests/api/test_conversation_logs.py` : titres, mots cherchés, questions, réponses, noms de documents, de bases et d'agent reconnaissables, pour chaque action de la spec réussie ou en échec (422, 404, suppression pendant une exécution, expiration, départ) : absents des journaux (DEBUG et journal des requêtes compris), des messages d'erreur et des traces ; aucune entrée d'audit pour renommer, supprimer, expirer ni partir.
  - **Garde** — titre ajouté au journal d'une erreur.
  - **FR-4, FR-29, FR-30. AC-2, AC-19.**

**Fin de phase 6** — commit et push.

## Phase 7 — Interface et clôture

- [x] **T021** `frontend` [P] — L'écran Historique.
  - **Tests** — `HistoryPanel.test.tsx` : liste (titre, agent, date ; « Agent non accessible ») ; « Afficher plus » ; filtre envoyé dans le corps, jamais dans l'adresse ; phrase de conservation avec la durée reçue ; titre piégé (balise, image distante, consigne) en texte, rien chargé ; vide et erreur ; clavier seul ; entrée du menu pour les quatre rôles.
  - **Fichiers** — `features/history/HistoryPanel.tsx`, `useHistory.ts`, `features/layout/useAppMenu.ts`, `App.tsx` ou `features/layout/AppFrame.tsx`.
  - **FR-1 à FR-4, FR-6, FR-22, FR-31. AC-1, AC-2, AC-3, AC-11, AC-20.**
- [x] **T022** `frontend` — Renommer, supprimer, tout supprimer.
  - **Tests** — `ConversationActions.test.tsx` : renommer (100 caractères, vide refusé, messages de `messageFor`) ; supprimer avec la phrase de FR-18 ; « Tout supprimer » avec le nombre ; « Annuler » par défaut ; fin annoncée (`role="status"`) et focus rendu à la liste ; clavier seul, 360 px.
  - **Fichiers** — `features/history/ConversationActions.tsx`, `HistoryPanel.tsx`, `useHistory.ts`.
  - **FR-5, FR-18, FR-19, FR-31. AC-3, AC-14, AC-20.**
- [x] **T023** `frontend` [P] — Rouvrir dans la Discussion.
  - **Tests** — `PastExchanges.test.tsx` (questions et réponses dans l'ordre ; sources et graphique d'une réponse montrée ; réponse masquée : texte de FR-10, annoncé ; « Réponse arrêtée » ; « Aucun résultat » ; « Messages plus anciens » garde la position et le focus) ; `useConversationHistory.test.tsx` (ouverture, pages, conversation inexistante).
  - **Fichiers** — `features/chat/PastExchanges.tsx`, `useConversationHistory.ts`, `ConversationLayout.tsx`.
  - **FR-6 à FR-10, FR-12, FR-13, FR-31. AC-4, AC-6, AC-9, AC-20.**
- [x] **T024** `frontend` — Poursuivre, ou repartir.
  - **Tests** — `ConversationResume.test.tsx` (en-tête : agent, modèle, bases et nombre ; `continuation` faux : phrase de FR-14 ou de FR-15, champ fermé, « Nouvelle conversation » vide ; vrai : message envoyé avec `thread_id`, sans `model_id` ni bases, pour l'assistant, `rag`, un agent configuré et l'Analyste) ; `useChat.test.tsx` « erreur conversation supprimée » ; `ChatPanel.test.tsx` « ouverture depuis l'historique ».
  - **Fichiers** — `features/chat/ChatPanel.tsx`, `ConfiguredConversation.tsx`, `AnalystConversation.tsx`, `useChat.ts`, `useAnalysis.ts`, `ConversationResume.tsx`.
  - **FR-14, FR-15, FR-20, FR-31. AC-10, AC-11, AC-15, AC-20.**
- [ ] **T025** `docs` — Parcours au navigateur avec les faux modèles et le faux Drive (1 280 et 360 px, clavier seul : historique, filtre, afficher plus, rouvrir, plus anciens, réponse masquée, renommer, supprimer, tout supprimer, poursuivre ; temps d'affichage de 1 000 conversations ; captures), Journal ; clôture : `tasks.md`, `architecture.md` (« fait (014) »), relecture `/spec-verify 014` sans `check.ps1`.
  - **AC-20.**

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T003, T004, T008, T009, T010, T021 | AC-11 | T009, T010, T012, T014, T021, T024 |
| AC-2 | T003, T009, T010, T020, T021 | AC-12 | T014 |
| AC-3 | T003, T010, T014, T021, T022 | AC-13 | T008, T018 |
| AC-4 | T004, T006, T011, T023 | AC-14 | T001, T019, T022 |
| AC-5 | T011, T013 | AC-15 | T001, T004, T015, T024 |
| AC-6 | T004, T007, T012, T023 | AC-16 | T001, T002, T008, T009, T014, T016 |
| AC-7 | T007 | AC-17 | T002, T007, T017 |
| AC-8 | T007 | AC-18 | T001, T018 |
| AC-9 | T012, T023 | AC-19 | T020 |
| AC-10 | T004, T012, T014, T024 | AC-20 | T021, T022, T023, T024, T025 |

## Journal

- T025 en cours : 44 tests frontend cibles et typecheck verts ; fixture locale de 1 000 conversations fictives preparee, typecheck et lint verts ; revue des AC redigee dans review.md. Le parcours au navigateur, les captures et la mesure de temps restent bloques car Computer Use ne detecte aucun navigateur ni application.

- T015 : suppression en cours de run couverte pour Assistant (stream et invoke, avec appel d'outil), RAG, preparation et analyse Analyste ; plus de resultat ni d'appel suivant, 404 ou erreur SSE conversation_deleted, cout engage et agent.run stopped conserves. Six scenarios nouveaux et regression ciblee des agents verts sur forge_test ; Ruff et mypy verts. La confirmation MCP en attente reste couverte par T019.

- T001 : test rouge sur la colonne de titre absente. Migration 0021, isolation de renommage et suppression, clé étrangère composite de chaque checkpoint et cascade, comparaison des schémas avec LangGraph et SQLAlchemy, relecture des dates historiques et aller-retour 0020/0021 verts. Fichiers de droits, isolation, permissions, protection des routes et surface verts ; ruff et mypy verts.
- T002 : deux tests rouges sur les fonctions absentes, puis verts avec les fonctions SECURITY DEFINER et privilèges de colonne. Garde de départ avec adhésion encore présente rouge, migration restaurée SHA-256 65ab9b8a9437f4afb0e3f91801f8c73855d922b77338c70c8c97f7b9cd476fca ; migration restaurée remontée sur forge_test et 33 tests ciblés verts.
- T003 : tests rouges titres et durée de conservation, permission des quatre rôles. Titres déterministes, clé normalisée, bornes de durée et permission ; 176 tests des fonctions, schémas de rôle et titres verts, quatre tests des permissions API verts. Typecheck et lint verts.
- T004 : schémas fermés côté backend, réponse masquée sans champs de contenu, code SSE et libellé de suppression côté frontend. Tests rouges du contrat vus, 14 tests backend et 286 tests frontend verts, mypy (231 fichiers), typecheck et lint verts.
- T005 : documentation des fondations et de la cible relue. Les routes, la lecture de la mémoire, les contrôles de droits et le worker restent à raccorder. Aucun modèle réel ni Google, aucun check global. La migration a été appliquée uniquement dans forge_test.

- T006 : tests rouges vus avant implémentation ; modèle fermé sans fournisseur, reconstruction des messages visibles et relecture réelle d'une conversation avec le faux MCP, trois tests verts. Garde des ToolMessage rouge et fichier restauré SHA-256 b06919f41563108e6347c5bb367cb39d4e849d0638cb7b1c254ae916decde53b ; test restauré vert. Le test d'intégration utilise la boucle de la requête sur Windows.
- T007 : 14 tests verts sur forge_test, dont les cinq causes SQL de masquage, tous les documents de l'Analyste, fichiers Drive refusés, en erreur ou tardifs, absence de droit Drive et limite 20. Gardes « un seul document » et « réponse Drive incertaine » rouges et fichier restauré SHA-256 23c0dc25a0a8abd2b37e49b6aa4591f641c9d14e081ef5dab5bb894dc7af59a0. Les références sans passage sont explicitement typées UUID en SQL.
- T008 : règle de visibilité et de liste, échéance incluse, permissions de chaque type d'agent, applicable aussi à find et à l'ouverture des citations. Tests rouges vus, tests ciblés de visibilité, accès et régression des conversations et confirmations MCP verts, sauf un jeu de données hérité sans last_message_at corrigé puis vérifié vert. Ruff et mypy verts (234 fichiers). Aucun modèle payant, vrai Google ou check global.

- T009 : tests rouges vus, pagination stable de 120 conversations (50, 50, 20), recherche de titres sans accents ni casse et caractères spéciaux échappés, calcul tardif une fois, comptage des conversations cachées par la permission. Trois tests verts.
- T010 : routes rouges avant implémentation ; quatre types d'agents, titres de l'assistant relus sans modèle, recherche, titre piégé rendu en texte, trois états du nom de l'agent configuré, suppression individuelle et totale limitée à la personne et à l'organisation. Inventaires de routes mis à jour et permissions déclarées.
- T011 : 45 échanges paginés (20, 20, 5), échanges écartés exclus, état réel de l'assistant relu sans texte d'outil, résultats de l'Analyste distingués de l'absence de résultat. Tests rouges vus, puis verts.
- T012 : réponses masquées sans texte ni sources, accès restauré, graphiques et sources recalculés, noms des bases lisibles seulement, modèle fixé et poursuite devenue impossible après retrait. Le fichier de tests de lecture rejoint SECURITY. Fin de phase 3 : 32 tests ciblés verts, ruff et mypy verts. Aucun fournisseur réel ni check global.

- T013 : r?ponses interrompues marqu?es comme ?cart?es en base c?t? serveur ou client, puis exclues de la m?moire et des citations ; 13 tests cibl?s verts.
- T014 : reprise RAG et Analyste avec v?rification actuelle des sources, limites Drive partag?es, titre ? la premi?re question et date du dernier message accept?e ; 99 tests de r?gression et 2 tests de reprise verts, ruff et mypy verts.
- T017 : d?part volontaire et retrait administratif raccord?s ? la suppression SQL dans la transaction du d?part ; r?adh?sion sans historique v?rifi?e dans deux tests, tests des membres cibl?s et mypy verts.
- T016 : suppression quotidienne par lots de 500 via le r?le worker et la fonction SQL de la migration 0021 ; journal technique born? au nombre et ? la dur?e, reprise au prochain passage en cas d?erreur. Le test 366/364 jours et le test cibl? de la boucle du worker sont verts ; mypy et ruff verts.
- T016 compl?ment : erreur simul?e suivie d?un nouveau passage apr?s un jour, sans fuite du texte de l?exception dans le journal ; 2 tests cibl?s verts.
- T018 en cours : isolation de lecture, pagination, renommage, suppression et liste v?rifi?e pour un Owner, un Invit? et une autre organisation ; 3 tests cibl?s verts.
- T018 : isolation v?rifi?e sur les routes de lecture, pagination, titre, citation, reprise, suppression et liste pour Owner, Invit? et autre organisation ; Invit? limit? aux agents configur?s, suppression globale personnelle, titre et nombre priv?s face ? l?administrateur. 7 tests de droits verts.
- T019 en cours : suppression des messages RAG et de la m?moire des checkpoints de l?Assistant v?rifi?e par lecture de toutes les tables accessibles aux r?les de test ; 2 tests verts.
- T019 compl?ment : suppression v?rifi?e par lecture de toutes les tables accessibles pour RAG, Assistant, Analyste avec plan en attente et agent configur? ; 4 tests verts. Le sc?nario de confirmation MCP et la conservation des journaux restent ? v?rifier.
- T019 : cinq tests de suppression verts pour RAG, Assistant, Analyste, agent configur? et confirmation MCP en attente ; lecture transversale des tables apr?s suppression, approbation et confirmation refus?es par 404, aucun appel MCP, journal d?usage conserv?.
- T020 : titre et r?ponse priv?s v?rifi?s absents des journaux DEBUG, de l?erreur 422/404 et des ?v?nements d?audit apr?s recherche, lecture, renommage et suppression ; test cibl? vert.
- T021 : ?cran Historique branch? sur POST /conversations/list, menu pour les quatre r?les, recherche dans le corps, pagination, titre affich? comme texte, date et dur?e de conservation ; 37 tests frontend cibl?s, typecheck et lint verts. La r?ouverture appartient ? T023.

- T022 : renommage et suppressions individuelles ou globales avec confirmation, nombre et message de retour ; libellé FR-18 exact, focus rendu à la liste, erreurs API traduites ; 40 tests frontend ciblés, typecheck et lint verts.

- T023 : historique rouvert dans Discussion, 20 échanges et pages antérieures, réponses masquées ou arrêtées, sources et graphiques relus, position et focus gardés ; 44 tests frontend ciblés, typecheck et lint verts. La poursuite appartient à T024.

- T024 : reprise avec fil et modèle fixés pour Assistant, RAG, agent configuré et Analyste ; identifiant de l’agent configuré fourni seulement si la poursuite est permise ; refus de reprise et disparition pendant l’envoi traités ; 153 tests frontend ciblés (un libellé de test corrigé puis revérifié), 11 tests backend ciblés sur forge_test, typecheck, lint, Ruff et mypy verts.
