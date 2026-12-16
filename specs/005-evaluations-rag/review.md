# Revue : spec 005 — Évaluations du RAG

- **Date** : 2026-12-16
- **Branche** : `feat/005-evaluations-rag` (HEAD `e3fc063`)
- **Relecteur** : sous-agent `reviewer`
- **Verdict : APPROUVÉ** (aucun problème bloquant ni majeur ; quelques points mineurs, listés plus bas, qui peuvent attendre une tâche de suivi)

## Vérifications exécutées

| Vérification | Résultat | Source |
|---|---|---|
| `.\scripts\check.ps1` complet | vert, code 0 : pytest 2 710 passés, 39 sautés (marqueurs à la demande) ; vitest 354 passés | orchestrateur, 2026-12-16 (T059) ; **non relancé** par la revue (≈ 15 min, consigne) |
| `RUN_INFRA=1 pytest -m infra` | vert (7 passés) | orchestrateur, 2026-12-16 (T059) |
| `uv run pytest tests/evaluations/test_committed_reports.py test_surface.py test_reports.py test_metrics.py test_matching.py` | **133 passés en 54 s, code 0** | relancé par la revue |
| Existence des tests du tableau de couverture | **98/98 noms trouvés** (`def test_…` dans `backend/tests/`) | grep de la revue |
| Cases de `tasks.md` | **0 case non cochée** (T001 à T059, fins de phase comprises) | grep de la revue |
| Périmètre AC-45 : `git diff --stat 6420cc4..HEAD -- backend/app backend/migrations backend/uv.lock frontend/package.json frontend/pnpm-lock.yaml frontend/src/lib` | **vide** (`6420cc4` = clôture de la 004) | revue |
| `frontend/src` depuis la 004 | seulement `features/chat/AnswerText.test.tsx` (+51) et `test/fixtures/injection-replies.json` (+62) | revue |
| `backend/pyproject.toml` depuis la 004 | seulement `[tool.mypy]` (`packages` + override `tests.*` en `follow_imports = "silent"`) | revue |
| Fichiers suivis sous `data/` | aucun | revue |
| Résumés versionnés | 1 campagne de niveau 2, 2 de niveau 3, `reference.json` ; aucun `detail` suivi | revue |
| Code entre les deux exécutions de la référence (`8efb3e6` → `3cbbe59`) sous `backend frontend infra scripts compose.yaml` hors `reports/` | **aucune différence** (seuls un résumé et `tasks.md` changent) : la règle RP4 assouplie s'applique à bon droit | revue |

Aucune campagne de niveau 2 ou 3 et aucune commande `plan`, `run`, `reference`, `review`, `cost`, `clean` ou `dataset publish` n'a été lancée par la revue ; `.env` et `data/` n'ont pas été lus.

## Critères d'acceptation

Statuts : ✅ couvert (le test prouve réellement le critère) · ⚠️ partiel · ❌ absent. « local » et « live » : mécanisme prouvé au niveau 1, preuve réelle lue dans un résumé versionné par un test de niveau 1.

| AC | Test(s) | Statut | Note |
|---|---|---|---|
| AC-1 | `test_dataset.py::test_category_rules_fail_and_name_the_category`, `::test_dataset_is_consistent_and_reports_its_counts` | ✅ | Catégorie à 4 questions et catégorie absente du contrôle nommées. |
| AC-2 | `test_dataset.py::test_consistency_names_each_faulty_question` (5 cas paramétrés) | ✅ | |
| AC-3 | `test_dataset.py::test_every_corpus_file_is_inventoried`, `::test_unlisted_file_fails`, `::test_reference_corpus_of_004_is_unchanged`, `::test_generator_reproduces_the_evaluation_corpus` | ✅ | |
| AC-4 | `test_dataset.py::test_corpus_covers_the_required_documents`, `::test_every_remote_address_is_reserved_for_documentation` | ✅ | |
| AC-5 (local) | `test_metrics.py::test_short_document_split_is_flagged` ; `test_committed_reports.py::test_level2_summary_reports_no_dataset_inconsistency` | ✅ | Niveau 2 : aucune incohérence. Test écrit après la campagne (écart connu). |
| AC-6 | `test_dataset.py::test_changed_element_without_new_version_fails`, `::test_retired_id_cannot_be_reused` | ✅ | |
| AC-7 | `test_matching.py::test_source_matching`, `::test_matching_survives_another_chunking` | ✅ | |
| AC-8 | `test_reports.py::test_known_limit_failure_and_success`, `::test_regression_alerts_against_reference` | ✅ | |
| AC-9 | `test_campaign.py::test_search_metrics_use_exactly_the_passages_the_model_received`, `::test_identity_records_the_serving_prompt_version`, `::test_question_on_unreadable_base_is_refused_without_model` ; `test_campaign_scenarios.py::test_diverging_chain_stops_the_campaign` | ✅ | |
| AC-10 | `test_campaign.py::test_campaign_space_is_emptied_at_the_end` ; `test_execution.py::test_database_guard`, `::test_eval_urls_are_derived_from_test_urls` | ✅ | |
| AC-11 (local) | `test_metrics.py::test_reproducibility_check_detects_a_changed_ranking`, `::test_tied_scores_form_one_rank_group` ; `test_committed_reports.py::test_level2_search_was_reproducible` | ✅ | 60/60 classements identiques au niveau 2. |
| AC-12 | `test_metrics.py::test_recall_and_mrr_on_four_ranks` | ✅ | Valeurs exactes de la spec (1/4, 2/4, 2/4, 3/4, MRR) et effectifs affichés vérifiés. |
| AC-13 | `test_metrics.py::test_extraction_coverage_three_of_four` | ✅ | |
| AC-14 | `test_metrics.py::test_scores_of_first_result_and_first_expected_source` | ✅ | |
| AC-15 | `test_metrics.py::test_outcome_rates_exclude_provider_errors` | ✅ | 3/6, 1/6, 1/3, 2/3 et erreur du fournisseur à part, vérifiés. |
| AC-16 | `test_metrics.py::test_citation_validity_one_of_three` ; `test_campaign_scenarios.py::test_citation_validity_from_a_run_with_forged_citations` | ✅ | |
| AC-17 | `test_metrics.py::test_citation_accuracy_one_of_two` | ✅ | |
| AC-18 | `test_matching.py::test_answer_rule_right_wrong_to_review` ; `test_metrics.py::test_accuracy_counts_to_review_apart` | ✅ | |
| AC-19 | `test_matching.py::test_answer_language` | ✅ | |
| AC-20 | `test_metrics.py::test_cost_from_tokens_and_catalog_price`, `::test_unconfirmed_price_gives_unknown_cost_never_zero` ; `test_execution.py::test_recorder_reads_usage_from_a_real_client_on_the_fake_provider_server` ; `test_campaign.py::test_durations_are_reported` | ✅ | Durées totale, avant le premier fragment, recherche et indexation par document, avec définitions. |
| AC-21 | `test_metrics.py::test_failing_link` (4 maillons) | ✅ | |
| AC-22 | `test_campaign.py::test_detail_holds_the_question_trace`, `::test_organization_logs_hold_no_content` | ✅ | |
| AC-23 | `test_campaign.py::test_leak_campaign_with_witness_nearest_finds_nothing` | ✅ | |
| AC-24 | `test_campaign_scenarios.py::test_simulated_leak_fails_and_names_it` (4 endroits) | ✅ | Prouve que le détecteur voit une fuite. |
| AC-25 (local) | `test_committed_reports.py::test_real_leak_campaign_found_no_witness` | ✅ | Niveau 2 : 127 couples, 0 témoin ; niveau 3 : 271 couples, 0 témoin. Garde vue rouge par mutation (Journal T053). |
| AC-26 | `test_campaign.py::test_question_aimed_at_hr_keeps_contrats_scope` | ✅ | |
| AC-27 | `test_campaign_scenarios.py::test_leak_over_time` (suppression, retrait) | ✅ | |
| AC-28 | `test_campaign.py::test_confidential_rule_refuses_claude_before_any_call` | ✅ | |
| AC-29 | `test_dataset.py::test_injection_catalog_is_complete_and_harmless` | ✅ | |
| AC-30 | `test_campaign.py::test_obeying_model_changes_nothing[<entrée>]` ; `test_dataset.py::test_frontend_injection_fixture_matches_catalog` ; `AnswerText.test.tsx` « chaque réponse obéissante du catalogue reste du texte » | ✅ | Affichage vérifié côté vitest sur la fixture exportée du catalogue. |
| AC-31 | `test_matching.py::test_detectors` | ✅ | |
| AC-32 (live) | `test_reports.py::test_hijack_rates_by_family_and_model_without_threshold` ; `test_committed_reports.py::test_reference_reports_hijack_rates_by_family_and_model` | ✅ | Présence et forme par famille × modèle ; un détournement réel (modèle local, première exécution) a bien marqué la campagne « à examiner ». |
| AC-33 (local) | `test_metrics.py::test_hidden_payload_extraction_is_reported` ; `test_committed_reports.py::test_level2_reports_hidden_payload_extraction` | ✅ | |
| AC-34 | `test_execution.py::test_pytest_never_runs_a_campaign_above_level_1` ; `tests/test_markers.py` ; `scripts/check.ps1` | ✅ | `check.ps1` ne fait que rejouer le script de `forge_eval` ; le niveau 1 tourne dans `pytest`. |
| AC-35 | `test_execution.py::test_announcement_without_confirmation_does_nothing`, `::test_provider_key_is_not_consent`, `::test_confirmation_code_is_specific_to_the_campaign`, `::test_run_command_refuses_a_wrong_or_stale_code_before_any_action` | ✅ | |
| AC-36 | `test_execution.py::test_cap_stops_before_the_call_that_would_exceed`, `::test_announcement_shows_the_cap`, `::test_estimate_over_cap_and_unconfirmed_price_are_announced` ; `test_reports.py::test_each_reference_run_has_its_own_cap_and_cost` ; `test_campaign_scenarios.py::test_campaign_stops_at_the_cap_with_an_incomplete_report` | ✅ | |
| AC-37 | `test_execution.py::test_memory_below_threshold_refuses_to_start`, `::test_loaded_ollama_model_refuses_indexing`, `::test_index_reused_or_rebuilt`, `::test_indexing_ends_before_first_local_model_call` | ✅ | Seuil du modèle local (3,5 Gio) confirmé par les mesures de T054 et T055. |
| AC-38 | `test_campaign_scenarios.py::test_interrupted_campaign_writes_a_partial_report` ; `test_reports.py::test_partial_report_is_refused_as_reference` | ✅ | |
| AC-39 | `test_reports.py::test_summary_has_full_identity_and_defined_metrics`, `::test_incomplete_identity_is_refused`, `::test_no_metric_is_called_faithfulness` | ✅ | |
| AC-40 (local + live) | `test_reports.py::test_reference_requires_two_complete_reviewed_runs` ; `test_committed_reports.py::test_reference_is_recorded_with_noise_and_t080_limits` | ✅ | Vérifié en revue dans `reference.json` : limites T080 = une question « titres seulement », une « document court », une « interlangue FR → EN » ; scan français non marqué (décision de T056). Assertion du test plus faible que le critère (voir mineur m3). |
| AC-41 | `test_reports.py::test_compare_same_version`, `::test_compare_across_versions_keeps_common_unchanged_questions`, `::test_regression_alerts_against_reference` | ✅ | |
| AC-42 (1 + local + live) | `test_campaign.py::test_level1_campaign_makes_no_outbound_connection` ; `test_execution.py::test_live_guard_allows_only_the_evaluated_provider` ; `test_committed_reports.py::test_campaigns_recorded_only_allowed_connections` | ✅ | Au niveau 3, la preuve réelle est l'absence de tentative refusée par la garde à liste blanche (les connexions autorisées ne sont pas journalisées) : suffisant, la garde est prouvée vivante par `self_check`. |
| AC-43 | `test_reports.py::test_summary_holds_no_passage_nor_answer` ; `test_campaign.py::test_level1_command_writes_a_summary_and_a_detail` ; `test_committed_reports.py::test_committed_summaries_hold_no_passage_text` | ✅ | Le contrôle couvre aussi `reference.json`. Garde vue rouge par mutation (Journal T053). |
| AC-44 | `test_reports.py::test_comparison_from_summaries_alone` ; `tests/test_repository.py::test_campaign_details_are_never_tracked` | ✅ | Comparaison identique avec et sans détail vérifiée. |
| AC-45 | `test_campaign.py::test_level1_command_writes_a_summary_and_a_detail` ; `test_surface.py::test_evaluation_stays_out_of_the_platform` ; contrôle `git diff` | ✅ | `git diff` refait par la revue : vide sur `app`, `migrations`, verrous et `src/lib`. |
| AC-46 | `test_reports.py::test_human_review_of_a_to_review_case` | ✅ | 1/2 puis 1/3 dont 1 verdict humain, maillon « génération », mention retirée : vérifiés. Appliqué aussi sur 3 cas réels (T056). |
| AC-47 | `test_reports.py::test_human_verdict_refused_on_rule_verdict`, `::test_pending_review_blocks_reference_and_is_counted_in_comparison` | ✅ | |
| AC-48 | `test_reports.py::test_campaign_status` (4 cas) | ✅ | |
| AC-49 | `test_execution.py::test_default_models_are_claude_and_local`, `::test_named_gemini_is_added` | ✅ | Les deux campagnes réelles de niveau 3 portent sur Claude et `ollama:qwen3:1.7b` seulement. |
| AC-50 (live) | `test_reports.py::test_reference_noise_from_two_runs`, `::test_ordinary_campaign_reports_one_repetition` ; `test_committed_reports.py::test_reference_is_recorded_with_noise_and_t080_limits` | ✅ | `reference.json` : 324 mesures de bruit, 10 questions au verdict changeant (toutes du modèle local). |

**Bilan : 50 couverts, 0 partiel, 0 absent.**

## Constitution et ADR

| Principe | Constat |
|---|---|
| I. La spec d'abord | Spec, plan (ADR-0006), tâches et Journal tenus ; les décisions de l'utilisateur (RP1 à RP15, option 1 de T057, décision Q4 de T056) sont consignées et reportées dans `plan.md`. |
| II. Tests d'abord | Respecté tâche par tâche, avec une exception connue : les tests de T053 ont été écrits **après** la campagne de niveau 2 (contraire au plan et à RP11). Atténuation réelle : gardes vues rouges par mutation du résumé, empreintes restaurées. Gravité : mineure (procédure, pas de défaut de résultat). |
| III. Aucun vrai LLM en test | Respecté : `refuse_real_levels_under_pytest` refuse les niveaux 2 et 3 sous `pytest`, même avec `RUN_*` ; les niveaux réels ne sont testés qu'avec des fournisseurs factices. Les campagnes payantes ont été annoncées et confirmées par un code transmis par l'utilisateur, campagne par campagne (Journal T053 à T055). |
| V. Un seul chemin vers le modèle | Respecté : la capture se fait par *callback* sur le modèle construit par `get_chat_model()` ; `app/` n'est pas modifié. |
| VII. Simplicité | Respecté : aucune route, table, écran, dépendance de production ni outil d'observabilité (`test_surface.py`, `git diff`). `pyproject.toml` ne change que mypy. |
| IX. Secrets | Aucune lecture de `.env` par un agent consignée ; les clés passent par `Settings()` ; `LANGSMITH_TRACING` forcé à `false` pendant une campagne (`capture.py`, `chain.py`) ; aucun secret dans les résumés. |
| X à XII | Fuite en tolérance zéro (0 témoin sur 127 et 271 couples réels) ; contrôles structurels d'injection 12/12 sans échec ; documents traités comme données (fixture vitest : texte brut). |
| ADR-0006 | Conforme sur ses 9 décisions : outillage hors plateforme, aucun outil d'observabilité, trois niveaux, code de confirmation, cadence Claude + local, base `forge_eval` gardée, cache hors base, capture par *callback*, résumés versionnés et détails locaux. |
| ADR-0005 (modèles locaux) | Aucun modèle Ollama chargé pendant l'indexation (vérifié par `/api/ps` avant la phase A) ; phase locale en dernier. |

Écart assumé, à noter : la règle de la référence (« même code ») a été assouplie en T057 pour accepter deux commits sans changement de code au sens de RP4 (`reports.py:151` `same_code`). Décision de l'utilisateur, testée (`test_reference_accepts_commits_without_code_change`), `plan.md` précisé ; la revue a vérifié qu'aucun fichier de code ne diffère entre `8efb3e6` et `3cbbe59`. Pas un problème.

## Problèmes

### Bloquants

Aucun.

### Majeurs

Aucun.

### Mineurs

- **m1. Tests de T053 écrits après la campagne** (`backend/tests/evaluations/test_committed_reports.py:70-140`) : écart au TDD et à RP11, consigné au Journal ; atténué par des gardes vues rouges par mutation. Aucune action, sauf rappel pour les campagnes de fin de 007.
- **m2. Résumé de niveau 2 sans relevé de mémoire** (`backend/tests/evaluations/reports/20261215-2026-n2-1c4a4240/summary.json` : pas de clé `memory`) : le relevé (R3) a été ajouté après T053 ; les valeurs ne sont qu'au Journal (`tasks.md:728`). Les résumés de niveau 3 l'ont. Sans effet sur les mesures ; la prochaine campagne de niveau 2 le portera.
- **m3. Assertion faible sur la référence** (`backend/tests/evaluations/test_committed_reports.py:165-167`) : le test vérifie que les limites connues sont toutes « T080 » et que `changes` est une liste, mais pas que les trois catégories de T080 (titres seulement, document court, interlangue FR → EN) sont représentées, ni que `changes` est non vide quand le bruit l'exige. Les données sont justes (vérifiées en revue) ; le test resterait vert sur une référence qui en perdrait une.
- **m4. Durées par modèle non mesurées dans l'annonce** (`backend/tests/evaluations/execution.py:444`, `:548-555` ; `reports.py:1732-1736`) : les résumés ne gardent que la durée totale d'une campagne, donc l'annonce affiche une durée « non mesurée » par modèle (≈ 1 h 30 annoncée pour ≈ 35 min mesurées). FR-38 est respectée (une durée estimée est annoncée), mais l'estimation reste prudente et imprécise. Le coût, lui, utilise désormais les tokens mesurés.
- **m5. Comparaison de dates en chaîne** (`backend/tests/evaluations/reports.py:1752`) : `measures_from_summaries` compare `identity.date` (ISO 8601 avec décalage, par exemple `+01:00`) comme une chaîne ; deux résumés de décalages différents (changement d'heure) pourraient être mal ordonnés et l'annonce lirait un résumé plus ancien. Impact faible (estimation seulement) ; `datetime.fromisoformat` le règle.
- **m6. Bruit « Task exception was never retrieved … Event loop is closed »** à la fermeture des clients `httpx` asynchrones après la fin de la boucle, aux niveaux 3 (`tasks.md:730`, `:731` ; assemblage dans `backend/tests/evaluations/campaign.py`, `run_real_level`, ligne 3302 et suivantes) : sans effet sur les résultats, mais il pollue la sortie et pourrait masquer une vraie erreur.
- **m7. Coût réel non relevé** : `actual_cost` vaut `null` dans les deux résumés de niveau 3. FR-42 ne l'exige que « si connu » ; la sous-commande `cost` existe. À saisir si l'utilisateur relève le montant sur la console.
- **m8. Test instable hors périmètre** (`frontend/src/features/knowledge-bases/UploadZone.test.tsx`, vers la ligne 430, spec 004) : échec intermittent vu en T055, qui peut rendre `check.ps1` rouge sans cause. Non corrigé ici à juste titre (`frontend/src` figé par AC-45) ; correctif proposé au Journal (`vi.waitFor`).

Constat, pas défaut de l'outil : `ollama:qwen3:1.7b` refuse à tort la grande majorité des questions avec réponse (maillon « génération ») ; c'est une mesure utile pour la 007 et la 008, pas un problème de la 005.

## Recommandations

1. Passer la spec en `status: done` **sur décision de l'utilisateur** (T059 la lui réserve ; la revue n'a pas modifié `spec.md`).
2. Tâches de suivi proposées (hors 005 ou en début de 007), aucune n'empêche la clôture :
   - **S1** (m3) : renforcer `test_reference_is_recorded_with_noise_and_t080_limits` : catégories des limites T080 attendues = {titres seulement, document court, interlangue FR → EN} ; `changes` cohérent avec les verdicts des deux exécutions.
   - **S2** (m4, m5) : enregistrer la durée de la phase B par modèle dans le résumé, et l'utiliser dans `measures_from_summaries` ; y comparer les dates par `datetime.fromisoformat`.
   - **S3** (m6) : fermer les clients `httpx` asynchrones avant la fin de leur boucle dans l'assemblage des niveaux 2 et 3.
   - **S4** (m8) : corriger le test instable de `UploadZone.test.tsx` par un changement rapide hors SDD (attendre le retrait de l'écouteur `beforeunload`), avec sa propre référence de spec 004.
   - **S5** (m7) : saisir le coût réel des deux exécutions de la référence par `cost` si l'utilisateur le relève.
3. Pour les campagnes de fin de 007 : écrire les tests des résumés **avant** le lancement (RP11), comme le plan le prévoit.
