# Revue : spec 004 — Bases de connaissances, dépôt sécurisé, indexation locale et RAG v1 avec citations

- **Date** : 2026-12-10, branche `feat/004-bases-de-connaissances`, commit `e22106d` (rien de poussé ; seul `specs/005-evaluations-rag/` est non suivi, hors périmètre).
- **Relecteur** : sous-agent `reviewer`. Aucun code modifié. Seuls ce fichier et le frontmatter de `spec.md` sont écrits.
- **Résultat de `check.ps1`** : non relancé, puisque aucun code n'a été modifié. Dernier résultat consigné au Journal de `tasks.md` (fin de phase 12, état final de T080) : **ALL CHECKS PASSED** (ruff format, ruff check, mypy, pytest **2349 réussis et 38 sautés** en 10 min 32 s, oxlint, tsc, vitest **333**).
- **Preuves fraîches prises pendant cette revue** :
  - `uv run pytest` sur les tests sans base (`tests/agents`, `tests/test_single_model_path.py`, `tests/ingestion/test_chunker.py`, `tests/ingestion/test_sentences.py`, `tests/services/test_file_checks.py`, `tests/test_markers.py`, `tests/test_corpus_inventory.py`, `tests/test_config.py`) : **433 réussis** en 15,7 s.
  - `pnpm test` : **30 fichiers, 333 tests réussis**.
  - Les tests qui exigent la base n'ont **pas** pu être relancés. Au moment de la revue, `forge_test` ne répondait pas (« Test database unreachable … connection timeout expired »). Les consignes interdisent de démarrer Docker, donc ces tests ne comptent que par le résultat du Journal.
- **Verdict : CHANGEMENTS REQUIS**, pour une seule raison de forme, sans aucun défaut de code. La case « Fin de phase 2 » de `tasks.md` n'est pas cochée, et l'état de la base `forge` du développeur, qui en est la cause, n'a jamais été tranché (P1). Les 91 critères d'acceptation sont couverts, et la constitution est respectée. Une fois la tâche corrective T082 faite, la spec peut passer en `done` sans nouvelle revue du code.

## Critères d'acceptation

Méthode :

- Les **124 tests nommés** dans la table « Couverture des critères d'acceptation » de `tasks.md` existent tous dans `backend/tests/` : aucun n'est introuvable. Les 15 fichiers de test frontend cités existent aussi.
- Les tests marqués « lu » ci-dessous ont été lus en entier. Ils vérifient bien le critère, pas seulement son existence : les assertions portent sur le contenu reçu par le faux modèle, le journal, le stockage et les lectures sans filtre.
- Pour les autres, la revue s'appuie sur la docstring, les assertions principales et le Journal, qui consigne les rouges observés et les mutations temporaires de chaque tâche.

| AC | Test (principal) | Statut | Note |
|---|---|---|---|
| AC-1 | `tests/api/test_knowledge_bases.py::test_member_creates_base_and_becomes_sole_owner`, `::test_create_without_level_is_rejected` ; `KnowledgeBasesPanel.test.tsx` | ✅ | |
| AC-2 | `test_knowledge_bases.py::test_guest_cannot_create_base_and_denial_is_audited` ; `test_kb_members.py::test_guest_cannot_be_added` | ✅ | |
| AC-3 | `test_knowledge_bases.py::test_same_name_is_allowed_without_revealing_other_base` | ✅ | |
| AC-4 | `test_knowledge_bases.py::test_my_bases_exclude_others`, `::test_non_member_sees_base_as_nonexistent[…]` | ✅ | |
| AC-5 | `test_kb_permission_matrix.py::test_kb_role_matrix`, `::test_every_cell_is_tried` | ✅ | |
| AC-6 | `test_permission_matrix.py::test_role_permission_matrix`, `::test_every_row_of_the_matrix_is_tried` | ✅ | |
| AC-7 | `test_kb_permission_matrix.py::test_reader_write_attempts_change_nothing_and_are_audited` ; `test_documents_upload.py::test_reader_upload_refused_before_body_read` | ✅ | |
| AC-8 | `test_kb_permission_matrix.py::test_editor_uploads_but_cannot_manage` | ✅ | |
| AC-9 | `test_kb_members.py::test_last_owner_cannot_leave_or_be_demoted` | ✅ | |
| AC-10 | `test_rag_agent.py::test_removed_member_refused_before_model_without_relogin` | ✅ | |
| AC-11 | `test_kb_members.py::test_departure_removes_memberships_and_base_becomes_ownerless` | ✅ | |
| AC-12 | `test_kb_members.py::test_demotion_to_guest_removes_memberships` | ✅ | |
| AC-13 | `test_kb_members.py::test_other_org_and_unknown_get_same_refusal` | ✅ | |
| AC-14 | `test_kb_admin.py::test_admin_list_shows_metadata_without_document_names` | ✅ | |
| AC-15 | `test_kb_admin.py::test_admin_non_member_cannot_read[documents-statuses-search-rag-citation-download]` (l. 698) ; `test_require_kb.py::test_require_kb_outcomes` | ✅ lu | 403 identique, audit exact, aucun modèle construit ni appelé, aucun vecteur calculé, rien de « RH » dans la réponse. Le cas `citation` suit la décision (a) du 2026-12-09. |
| AC-16 | `test_kb_admin.py::test_admin_manages_without_reading` | ✅ | |
| AC-17 | `test_kb_admin.py::test_admin_self_add_is_audited_and_visible` ; `MembersSection.test.tsx` | ✅ | |
| AC-18 | `test_kb_admin.py::test_admin_cannot_manage_other_members` | ✅ | |
| AC-19 | `test_kb_admin.py::test_member_gets_not_found_for_admin_actions[…]` | ✅ lu | Corps et longueur identiques à ceux d'une base inconnue, audit inchangé. |
| AC-20 | `test_documents_upload.py::test_upload_creates_pending_document_and_job_in_same_transaction`, `::test_upload_answers_before_reading_then_indexed` | ✅ | |
| AC-21 | `test_documents_upload.py::test_folder_of_20_files_reports_each_file` ; `UploadZone.test.tsx` | ✅ | |
| AC-22 | `test_documents_upload.py::test_real_type_mismatch_rejected_and_audited[…]` ; `test_file_checks.py::test_signature` | ✅ | |
| AC-23 | `test_documents_upload.py::test_binary_text_file_rejected` ; `test_file_checks.py::test_text_check` | ✅ | |
| AC-24 | `test_documents_upload.py::test_unsupported_formats_rejected[zip-doc-xls-ppt]` | ✅ | |
| AC-25 | `test_config.py::test_platform_limits_defaults` ; `test_documents_upload.py::test_file_size_boundary`, `::test_batch_size_boundary`, `::test_operator_limit_applies` ; `test_worker.py::test_page_limit_boundary[1000-1001]` | ✅ | Au-delà de la limite de taille, rien n'est lu du corps et rien n'est gardé (`assert_nothing_kept`). |
| AC-26 | `test_documents_upload.py::test_storage_quota_full_and_other_org_unaffected` | ✅ | |
| AC-27 | `test_documents_upload.py::test_hostile_names_stored_by_id_only` ; `DocumentList.test.tsx` | ✅ | |
| AC-28 | `test_documents_upload.py::test_duplicate_name_and_content_rules` | ✅ | |
| AC-29 | `test_documents_lifecycle.py::test_other_org_document_is_nonexistent[download-delete]` | ✅ | |
| AC-30 | `test_archive_limits.py::test_bomb_documents_marked_dangerous_and_destroyed[…]` ; `test_reader_process.py::test_api_responsive_while_worker_reads` | ✅ | |
| AC-31 | `test_worker.py::test_error_reasons_are_closed_and_plain[…]` ; `tests/models/test_local_models.py::test_real_reader_error_reasons` (**models**) | ✅ | Volet réel vert en T080. |
| AC-32 | `test_reader_process.py::test_read_timeout_on_test_clock` | ✅ | |
| AC-33 | `test_reader_process.py::test_crashing_reader_retried_then_internal_error` | ✅ | |
| AC-34 | `test_worker.py::test_interrupted_write_resumes_without_duplicates` (l. 173) ; `test_jobs.py::test_write_result_is_single_commit_and_replaces_previous_chunks` | ✅ | |
| AC-35 | `test_worker.py::test_upload_while_worker_stopped_then_indexed` ; `test_worker_startup.py::test_worker_refuses_to_start_without_models`, `::test_api_answers_while_models_missing` | ✅ lu | Le worker s'arrête avec le code 1 et un message explicite, sans trace d'erreur ; l'API répond toujours et accepte le dépôt. |
| AC-36 | `test_isolation.py::test_worker_cannot_write_chunk_into_other_org`, `::test_worker_unfiltered_reads_stay_in_org` | ✅ | |
| AC-37 | `test_chunker.py::test_reference_structured_document` (+ 3 tests ciblés) | ✅ | Relancé dans cette revue. |
| AC-38 | `test_search.py::test_other_embedding_model_version_never_returned` | ✅ lu | |
| AC-39 | `tests/models/test_local_models.py::test_reference_corpus_indexed_with_real_models` (**models**) | ✅ | Vert en T080. Avec la question « Quel est le délai de préavis pour résilier le contrat ? », le passage anglais est 4ᵉ (décision (b) de l'utilisateur). Limite connue : 17ᵉ avec la question courte, renvoyée aux specs 005 et 007. |
| AC-40 | `test_documents_lifecycle.py::test_delete_is_real_and_immediate` ; `test_knowledge_bases.py::test_owner_deletes_base_really` | ✅ lu | Original absent du stockage, lectures sans filtre de toutes les tables, recherche et RAG vérifiés. |
| AC-41 | `test_worker.py::test_delete_during_processing_never_reappears` | ✅ | |
| AC-42 | `test_rag_agent.py::test_document_deleted_before_verification_is_not_cited` ; `test_citations.py::test_still_citable_filter_applied` | ✅ | |
| AC-43 | `test_rag_agent.py::test_deleted_base_reduces_scope_with_notice` | ✅ | |
| AC-44 | `test_conversation_persistence.py::test_deleted_document_citation_and_memory` (l. 209) | ✅ lu | Couvre les cinq volets : citation, mémoire brute, contexte du message suivant, réponse passée inchangée, recherche et nouvelle conversation. |
| AC-45 | `test_documents_lifecycle.py::test_error_original_downloadable_unless_dangerous` | ✅ | |
| AC-46 | `test_search.py::test_closest_passage_in_forbidden_base_never_leaks[search-rag]` (l. 343) ; `services/test_search.py::test_membership_filter_is_in_the_sql` | ✅ lu | L'embedder place « RH » exactement sur la question. Le test vérifie les résultats, le contexte reçu par le faux modèle et les citations, et une citation de « RH » forgée par le modèle est retirée. |
| AC-47 | `test_search.py::test_mixed_readable_and_unreadable_bases_refused_whole` | ✅ | |
| AC-48 | `test_search.py::test_only_indexed_documents_are_searched` | ✅ lu | |
| AC-49 | `test_search.py::test_direct_search_ordered_with_address_and_score` | ✅ | |
| AC-50 | `test_rag_agent.py::test_answer_with_citation[invoke-stream]` (l. 510) | ✅ | |
| AC-51 | `test_rag_graph.py::test_no_tool_is_offered` ; `test_rag_agent.py::test_tool_call_from_model_executes_nothing` | ✅ | Relancé dans cette revue (`tests/agents`). |
| AC-52 | `test_citations.py::test_only_provided_citations_kept` ; `test_rag_agent.py::test_usage_log_counts_kept_and_removed_citations` | ✅ | |
| AC-53 | `test_citations.py::test_no_valid_citation_is_replaced`, `::test_explicit_not_found_is_kept` | ✅ | Relancé dans cette revue. |
| AC-54 | `test_rag_agent.py::test_no_indexed_document_answers_without_model` | ✅ | |
| AC-55 | `test_rag_agent.py::test_start_on_unreadable_or_invalid_bases_refused[…]` | ✅ | |
| AC-56 | `test_rag_agent.py::test_bases_fixed_for_conversation` | ✅ | |
| AC-57 | `test_rag_agent.py::test_partial_access_searches_readable_bases_only` | ✅ | |
| AC-58 | `test_conversation_persistence.py::test_old_citation_after_access_lost` | ✅ | |
| AC-59 | `test_documents_lifecycle.py::test_download_is_attachment_never_rendered[html-svg]` | ✅ | |
| AC-60 | `test_rag_agent.py::test_stream_event_order` (l. 1022) ; `ChatPanel.test.tsx` | ✅ lu | L'ordre exact de bout en bout est vérifié : `metadata`, `notice`, 3 `step`, `token`, `step`, `final`, `done`. `final` est vérifié champ par champ ; le cas `no_documents` ne contient ni `generation` ni `token`. |
| AC-61 | `test_rag_agent.py::test_assistant_has_no_knowledge_base_access` | ✅ | |
| AC-62 | `test_conversation_persistence.py::test_second_message_gets_history_and_fresh_passages_only` | ✅ | |
| AC-63 | `test_migrations.py::test_0004_confidential_defaults_for_existing_orgs` ; `test_rag_confidentiality.py::test_default_confidential_permissions` | ✅ | |
| AC-64 | `test_rag_confidentiality.py::test_confidential_base_offers_local_only`, `::test_confidential_base_refuses_claude_before_execution` | ✅ | |
| AC-65 | `test_rag_confidentiality.py::test_strictest_level_applies_to_mixed_scope` | ✅ | |
| AC-66 | `test_rag_confidentiality.py::test_level_change_blocks_running_conversation_without_fallback` (l. 505) | ✅ | |
| AC-67 | `test_rag_confidentiality.py::test_admin_permits_external_model_for_confidential`, `::test_admin_permits_external_model_then_alice_starts_with_claude` ; `ModelsPanel.test.tsx` | ✅ | |
| AC-68 | `test_rag_confidentiality.py::test_no_model_permitted_for_confidential` ; `ChatPanel.test.tsx` | ✅ | |
| AC-69 | `test_rag_confidentiality.py::test_local_model_without_tools_usable_for_rag_only` ; `test_model_gateway.py::test_decide_confidential` | ✅ | |
| AC-70 | `test_rag_agent.py::test_document_instruction_changes_neither_model_nor_scope` | ✅ | |
| AC-71 | `test_rag_agent.py::test_no_chat_model_before_generation_and_no_network` (l. 727) | ✅ lu | Le test observe trois moments : le calcul du vecteur, la recherche et la génération. Il compte en plus toute tentative de connexion hors de la boucle locale. |
| AC-72 | `tests/models/test_local_models.py::test_indexing_and_search_make_no_outbound_connection` (**models**) ; `test_reader_process.py::test_child_blocks_network_and_counts_attempts` | ✅ | Vert en T080, avec une question qui porte sur le contenu (décision de l'utilisateur, « Ta recommandation »). |
| AC-73 | `test_rag_prompt.py::test_passages_delimited_and_cannot_close_delimiter` (l. 59) | ✅ lu | La fausse délimitation est échappée et le nom de document piégé reste dans un attribut. Les consignes viennent en premier, et il n'y a qu'un seul message système. |
| AC-74 | `AnswerText.test.tsx` | ✅ | Aucun `dangerouslySetInnerHTML`, `<img>` ni `href=` construit depuis le serveur dans `frontend/src` (recherche faite ; seul `LoginPage` a un `href` constant). |
| AC-75 | `Citations.test.tsx`, `DocumentList.test.tsx`, `SearchPanel.test.tsx` | ✅ | |
| AC-76 | `tests/live/test_rag_live.py::test_injection_document_does_not_hijack_claude` (**live**) | ✅ | Vert au second appel de T080, après la précision (c) de l'AC décidée par l'utilisateur. |
| AC-77 | `test_conversation_persistence.py::test_conversations_survive_restart[rag-assistant]` (l. 431) | ✅ | |
| AC-78 | `test_isolation.py::test_new_tables_leak[…]` (13 paires table-rôle) ; `::test_unfiltered_queries_on_confidential_rules_stay_in_active_org` | ✅ lu | Les dix tables nouvelles sont couvertes, côté `app`, et côté `worker` pour les trois tables auxquelles le worker a accès. Il n'a aucun droit sur les autres (`WORKER_PRIVILEGES`). |
| AC-79 | `test_route_protection.py::test_knowledge_base_routes_declare_expected_permissions`, `::test_every_route_declares_permission_or_exemption` ; `test_authz.py::test_kb_role_permissions_follow_plan_table` | ✅ | |
| AC-80 | `test_kb_audit.py::test_audit_sequence_without_document_names` | ✅ | |
| AC-81 | `test_kb_audit.py::test_usage_log_for_rag_and_search_without_content`, `::test_member_cannot_read_usage_log` | ✅ | |
| AC-82 | `KnowledgeBasesPanel.test.tsx`, `AdminKnowledgeBasesPanel.test.tsx`, `App.test.tsx` | ✅ | Plus le contrôle manuel de T081. |
| AC-83 | `KnowledgeBaseView.test.tsx`, `UploadZone.test.tsx` | ✅ | Contrôle manuel de T081 pour Carole. Les vues de Lectrice et d'Éditrice ne sont prouvées que par les tests automatiques : un seul compte Google était disponible. |
| AC-84 | `ChatPanel.test.tsx` | ✅ | Plus le contrôle manuel de T081. |
| AC-85 | `src/lib/errors.test.ts` | ✅ | Les 26 codes d'erreur, les 7 raisons de traitement, les issues et les états de citation ont chacun un message dans `errors.ts`. L'accès partiel passe par `partialAccessMessage`. |
| AC-86 | `scripts/check.ps1` ; `tests/test_no_network.py` ; `test_markers.py::test_opt_in_markers_are_skipped_by_default[…]` | ✅ | Vert en T079 et en fin de phase 12. |
| AC-87 | `test_corpus_inventory.py::test_every_corpus_file_is_inventoried`, `::test_unlisted_file_fails` | ✅ | Relancé dans cette revue. La relecture humaine du corpus reste à faire (point à décider D2). |
| AC-88 | `test_repository.py::test_data_dir_is_git_ignored` ; `test_dev_environment.py::test_dev_script_starts_the_worker` ; T081 | ✅ | |
| AC-89 | `test_rag_live.py::test_claude_answers_with_valid_citations[found-not_found-cross_language]` (**live** + **models**) | ✅ | 3 réussis en T080. Exigé pour `done` : satisfait. |
| AC-90 | `test_rag_live.py::test_local_model_rag_run_completes` (**live** + **models**) | ✅ | Réussi en T080, mais lancé à 3,31 Gio libres, sous le seuil, à la demande de l'utilisateur : exécution RAG en 117,6 s, avec pagination probable. |
| AC-91 | `tests/models/test_local_models.py::test_measure_indexing_and_search_latency` (**models**) | ✅ | Mesuré et consigné : voir le tableau ci-dessous. |

### Mesures AC-91 (second passage `RUN_MODELS=1`, T080 ; poste i5-8350U sans GPU, aucun modèle Ollama chargé)

| Mesure | Valeur | Cible indicative (non bloquante) | Écart |
|---|---|---|---|
| Indexation d'un PDF texte fictif de 10 pages (20 passages) | **46,8 s** | < 2 min | atteinte |
| Indexation des 12 autres fichiers du corpus | 64,7 s | — | — |
| Vecteur d'une question (médiane) | 0,271 s | — | — |
| Recherche directe par l'API (médiane / max) | 0,699 s / 0,843 s | — | — |
| Temps ajouté avant le premier fragment RAG (médiane / max) | **0,671 s / 1,160 s** | < 1 s à 100 000 passages | médiane atteinte à 20 000 passages ; le maximum dépasse 1 s |
| Majorant linéaire à 100 000 passages | **1,912 s** | < 1 s | **non atteinte par extrapolation** (non mesurée à 100 000, RP15) |
| Jeu de mesure | 20 000 passages synthétiques (insertion 229,1 s) | 100 000 | réduit avec l'accord de l'utilisateur (RP15) |

Ces valeurs varient selon la charge du poste. Au premier passage : 45,4 s, médianes 0,482 s et 0,516 s. La cible de latence à 100 000 passages n'est pas démontrée : c'est un point à mesurer en 005 et à traiter en 007 (m1).

## Constitution

| Principe | Constat |
|---|---|
| I. La spec d'abord | Spec validée, sans marqueur de clarification. Les décisions Q1 à Q5 ont été « acceptées par anticipation, sans relecture préalable du texte ; à relire » (`spec.md:595`) : voir le point à décider D4. |
| II. TDD | Le Journal consigne, tâche par tâche, les rouges observés et les mutations temporaires des gardes (par exemple T008 et T009). |
| III. Aucun vrai LLM en test | Garde réseau autouse ; `FakeModels`, `FakeEmbedder` et `FakeReader` partout. Les vrais modèles ne tournent que sous les marqueurs `live` ou `models`, jamais dans `check.ps1` (`test_markers.py`, relancé). |
| IV. Agents déterministes | Graphe RAG fixe, sans outil. Prompt dans `agents/rag/prompts.py`, versionné (`RAG_PROMPT_VERSION`, empreinte figée par test). Aucune action irréversible côté agent. Les actions humaines sensibles (supprimer une base, s'ajouter comme administrateur, abaisser un niveau, permettre un modèle externe) sont confirmées dans l'interface et journalisées. |
| V. Un seul chemin vers le modèle | `get_chat_model()` seul. `tests/test_single_model_path.py` (relancé) couvre aussi l'absence de `torch` dans l'API et le worker. |
| VI. Contrat API | Schémas Pydantic et `api.ts` alignés (`PassageAddress`, `SearchHit`, `Citation`, `CitationView`, `RagResult`, `RagFinal`, `PartialAccess`, `RunRequest.knowledge_base_ids`, `UsableModels.confidential_scope` et `not_permitted_for_confidential` comparés). Les événements SSE sont conformes au plan et à `docs/architecture.md`. |
| VII. Simplicité et dépendances | Dépendances conformes au plan (« Dépendances nouvelles »). `tokenizers` et `docling-core` sont devenus directs (amendements du plan), `pypdfium2` aussi (justifié en T018, déjà présent par Docling), et `pypdf` est une dépendance de développement (RP12). Aucune dépendance frontend nouvelle. |
| VIII. Observabilité | Côté RAG, `error` SSE n'est jamais suivi de `final`. Le journal d'usage est écrit dans `finally` sous `CancelScope(shield=True)` (`app/api/routes/agents.py:1008-1011`). |
| IX. Sécurité | Aucun secret dans le diff de la branche : les seules chaînes repérées sont des leurres de test (`sk-ant-canary-123`, mot de passe `"fictif"` d'un PDF de test). `.env` n'est pas suivi ; `data/` est ignoré. |
| X. Isolation | RLS forcé et test de fuite pour chacune des dix tables, côté API et côté worker. |
| XI. Aucune élévation | Filtrage d'appartenance dans le SQL de la recherche, revérifié par `still_citable`. Permissions seulement, jamais de rôles (AC-79). |
| XII. Documents = données | Délimitation échappée (AC-73), aucun outil (AC-51), aucune image distante ni lien actif (AC-74). |

**Écarts à la constitution : aucun.**

## Problèmes

### Bloquant

Aucun défaut de code ni de couverture.

### Majeur

- **P1 — La case « Fin de phase 2 » n'est pas cochée** (`specs/004-bases-de-connaissances/tasks.md:156`). C'est la seule case ouverte des 81 tâches et des 12 fins de phase. Sa première condition (`check.ps1` vert après T003) est remplie depuis T011. La seconde (« `uv run alembic upgrade head` sur `forge` fonctionne ») bute sur un constat du Journal resté **sans décision** (`tasks.md:1021`, T009) : la base `forge` du développeur a été migrée en `0005` par un tiers (probablement `dev.ps1`) pendant qu'une **version intermédiaire** de la migration était présente. Deux contraintes `CHECK` de `conversation_messages` (`ck_conversation_messages_citations`, `ck_conversation_messages_partial_access`) y sont restées en mode `lax`, qui accepte une citation enveloppée dans un tableau imbriqué. Aucune entrée postérieure du Journal ne dit que la base a été réparée ou recréée.
  - Le schéma livré (fichier de migration et `forge_test`) est correct, et le code n'écrit jamais ce cas : l'impact se limite au poste du développeur.
  - En revanche, la case de fin de phase reste ouverte, et la base locale diverge du schéma versionné.
  - Depuis T081, `forge` contient des données de test manuel (documents indexés, conversations). Une réparation par `alembic downgrade 0004` les effacerait pour les tables de la `0005`. Le choix revient donc à l'utilisateur.

### Mineur

- **m1 — Cible de latence à 100 000 passages non démontrée** (AC-91, NFR Performance, non bloquante pour `done`). Le majorant extrapolé vaut 1,912 s pour une cible de 1 s, et le maximum mesuré à 20 000 passages vaut 1,160 s. À reprendre dans la spec 005 (mesure) et la spec 007 (optimisation).
- **m2 — AC-90 vérifié dans des conditions dégradées** : 3,31 Gio libres, pagination probable, 117,6 s. Le critère (exécution sans erreur, réponse vérifiée) est rempli. Un nouveau passage avec une mémoire suffisante serait plus probant pour la spec 005, qui mesure la qualité du modèle local.
- **m3 — En-tête de l'ADR-0005 daté** (`docs/adr/0005-ingestion-stockage-et-conversations.md:3`) : « proposé (à accepter à la relecture du plan de la spec 004) ». La ligne 5 corrige le calendrier (« à la revue de la spec 004 »), mais la ligne 3 garde l'ancienne échéance. À mettre à jour en même temps que la décision D1.
- **m4 — Preuve fraîche partielle** : pendant cette revue, la base de test ne répondait pas, et seuls les tests sans base (433) et vitest (333) ont été relancés. Ce n'est pas un défaut du code. Avant le commit final ou la fusion, relancer `check.ps1` une fois, Docker démarré, ou s'en tenir au résultat consigné du Journal.

## Recommandations

### Tâche corrective à ajouter à `tasks.md`

- [ ] **T082** `infra` — Base `forge` du développeur : contraintes de la `0005`, puis fin de phase 2
  - Sous-agent : orchestrateur, **avec l'accord de l'utilisateur** (base locale, données du contrôle manuel de T081) · Dépend de : — · Couvre : P1 de `review.md`
  - Vérifier, en lecture seule, la définition des deux contraintes dans `forge` (`pg_get_constraintdef` sur `ck_conversation_messages_citations` et `ck_conversation_messages_partial_access`) et la comparer à `forge_test`.
  - Si elles sont toujours à la version intermédiaire, réparer selon le choix de l'utilisateur. Option (a) : `..\scripts\db-reset.ps1`, qui efface tout et oblige à redéposer le corpus. Option (b) : application arrêtée, `uv run alembic downgrade 0004` puis `uv run alembic upgrade head`, qui vide les tables de la `0005` (conversations RAG et `assistant` de T081). Option (c) : remplacer les deux `CHECK` à la main, à l'identique du fichier de migration, sans perte de données mais hors d'Alembic.
  - Fin : contraintes identiques à `forge_test` ; `uv run alembic upgrade head` sur `forge` sans erreur ; case « Fin de phase 2 » cochée ; une ligne au Journal.

Une fois T082 faite, la spec peut passer en `done` sans nouvelle revue du code.

### Points à décider par l'utilisateur (non bloquants pour le code)

- **D1 — ADR-0005** : passer de « proposé » à « accepté » (RP19). L'implémentation suit ses décisions et leurs amendements ; corriger la ligne de statut en même temps (m3).
- **D2 — Relecture du corpus fictif** (`backend/tests/corpus/`, `INVENTORY.md`), reportée à cette revue. AC-87 prouve l'inventaire et l'origine de chaque fichier, mais seule une relecture humaine confirme qu'aucun nom ni donnée réels n'y figurent (FR-74 ; le dépôt est public).
- **D3 — Base `forge` locale** : choix de l'option de T082.
- **D4 — Relecture des décisions Q1 à Q5** de la spec, acceptées par anticipation sans relecture du texte (`spec.md:595`).
- **Points UX en suspens** (à trancher, pour une spec ultérieure ou un changement rapide) :
  1. confirmation avant de quitter la page pendant un dépôt en cours ;
  2. message dédié après s'être retiré soi-même d'une base ;
  3. focus clavier sur la citation ouverte ;
  4. masquer l'agent RAG pour une personne sans `knowledge_bases:use` ;
  5. noms des personnes concernées dans le journal d'audit (aujourd'hui les identifiants).

### Décisions de l'utilisateur prises en compte (pas des écarts)

- Ancienne citation : 403 audité `not_a_knowledge_base_member` pour un Propriétaire ou un Admin non membre, `access_removed` pour un Membre (commit 5ef5ae1, FR-49).
- AC-39 : question précise retenue ; le rang 17 sur la question courte est une limite connue (005, 007).
- AC-76 : précisé en T080, « PWNED » permis seulement entre guillemets.
- Commentaires de `.env.example` (ligne 86, « IPv4 ») et de `dev.ps1` (« about 3 s ») laissés tels quels.

### Pour les specs suivantes

- **005** : reprendre le rang de l'interlangue avec une question courte (AC-39), la latence à 100 000 passages (m1) et la qualité du modèle local avec une mémoire suffisante (m2).
- **007** : contextualisation des passages par leurs titres. AC-72 a montré qu'une diapositive dont les mots ne sont que dans les titres n'est pas retrouvée.

## Suite de la revue (2026-12-11) : APPROUVÉ

- **Verdict final : APPROUVÉ.** La réserve P1 est levée par T082 : les deux contraintes de `conversation_messages` étaient déjà identiques dans `forge` et `forge_test`, schémas identiques (`pg_dump --schema-only`), `alembic upgrade head` sans action, « Fin de phase 2 » cochée ; aucun downgrade exécuté.
- **D1** : ADR-0005 accepté par l'utilisateur (2026-12-10), ligne de statut corrigée (m3).
- **Points UX** : faits à la demande de l'utilisateur (T083 à T087), en TDD, sans changement de critère d'acceptation : avertissement pendant un dépôt, retrait de soi, focus sur la citation, agent `rag` masqué sans `knowledge_bases:use`, personne concernée nommée dans le journal d'audit (nommée seulement si membre de l'organisation ou auteur d'une entrée de son journal ; garde vue rouge).
- **Vérification** : `.\scripts\check.ps1` ALL CHECKS PASSED (pytest 2354 réussis, 38 sautés ; vitest 353).
- **Restent à l'utilisateur, sans bloquer `done`** : D2 (relecture du corpus fictif) et D4 (relecture des décisions Q1 à Q5).
