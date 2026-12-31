# Revue de la spec 033 : Missions, un plan en graphe approuvé puis exécuté

**Verdict : prête**. Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours complet dans le navigateur avec un modèle factice.

Chemins : `A` = `backend/tests/api/`, `G` = `backend/tests/agents/`, `F` = `frontend/src/features/chat/MissionConversation.test.tsx`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `G/test_capabilities.py` (déclaration complète, démarrage refusé, mêmes fonctions que les workflows) ; tests des workflows inchangés et verts | Prouvé |
| AC-2 | `A/test_mission_rights.py::test_missions_that_are_off_do_not_exist`, `::test_missions_are_for_owners_admins_and_members` ; `ChatPanel.test.tsx` (sélecteur) | Prouvé |
| AC-3 | `A/test_mission_plan.py::test_questions_are_asked_once`, `::test_nothing_to_approve` ; `F` (questions, question simple) | Prouvé |
| AC-4 | `G/test_mission_plan.py::test_a_wrong_plan_is_refused_whole`, `A/test_mission_plan.py::test_plan_that_breaks_a_rule_is_never_kept` | Prouvé |
| AC-5 | `A/test_mission_plan.py::test_plan_shows_all_that_an_approval_agrees_to`, `::test_approval_is_given_once_for_what_was_shown`, `A/test_mission_rights.py::test_mission_of_another_person_looks_missing` ; `F` (tout est visible, prix changé) | Prouvé |
| AC-6 | `A/test_mission_runs.py::test_cost_stays_under_what_was_announced`, `::test_without_budget_nothing_starts`, `::test_one_run_at_a_time` ; `G/test_mission_graph.py::test_the_real_cost_stays_under_the_announced_one` | Prouvé |
| AC-7 | `G/test_mission_graph.py::test_tasks_run_in_order_with_their_own_results_only` | Prouvé |
| AC-8 | `G/test_mission_graph.py::test_a_failed_task_skips_those_that_wait_for_it`, `A/test_mission_runs.py::test_failed_task_leaves_a_partial_result`, `::test_stop_and_disconnect_end_the_mission` ; `F` (incomplet, arrêter) | Prouvé |
| AC-9 | `G/test_mission_graph.py::test_invented_sources_are_removed`, `A/test_mission_runs.py::test_mission_without_a_result_says_why` | Prouvé |
| AC-10 | `A/test_mission_rights.py::test_right_lost_between_two_tasks`, `::test_every_base_lost_ends_the_mission` ; `G/test_mission_graph.py::test_a_document_lost_between_two_tasks_serves_no_more` ; `tests/db/test_isolation.py` | Prouvé |
| AC-11 | `G/test_capabilities.py::test_a_result_takes_the_strictest_mark`, `G/test_mission_graph.py::test_a_result_takes_the_strictest_label`, `::test_a_private_text_never_leaves` | Prouvé |
| AC-12 | `A/test_mission_rights.py::test_confidential_base_keeps_its_models` | Prouvé |
| AC-13 | `G/test_mission_graph.py::test_a_trapped_document_changes_nothing`, `G/test_mission_prompts.py`, `A/test_mission_rights.py::test_bases_come_from_the_person_alone` | Prouvé |
| AC-14 | `A/test_mission_logs.py`, `AuditLogPanel.test.tsx` (journal lu sans contenu) | Prouvé |
| AC-15 | `backend/tests/missions/test_free_campaign.py::test_every_mode_carries_out_its_missions` | Prouvé |
| AC-16 | `F` (liste ordonnée, focus, annonces) ; parcours réel au clavier, 360 px et grand écran sombre | Prouvé |

FR-25 : `A/test_mission_history.py` et `F` (plan en attente repris, Mission finie, fins sans résultat).

## Pas vu

- **Aucun vrai modèle.** La qualité des plans et des résultats est inconnue. Elle se mesure avec le banc de la 032, sur accord de l'utilisateur ; d'ici là, les Missions restent coupées par défaut.
- « Le plan arrive en moins de 30 secondes » : à mesurer avec un vrai modèle.

## Écarts acceptés

- Un plan que le modèle n'a pas su faire n'est pas gardé dans l'historique : l'écran dit pourquoi, et le plan qui attendait attend toujours.
- L'Analyste, les workflows et les Missions partagent leur règle « une seule exécution au travail » : le message d'attente nomme maintenant les trois.
- Le coût maximal d'une préparation est élevé avec un modèle cher (1,26 $ avec Claude Opus 5.5) : il prévoit deux essais au plus long. La dépense réelle est bien plus basse, et le montant est affiché avant l'envoi.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
