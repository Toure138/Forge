# Revue de la spec 034 : Missions en parallèle, vérifiées et révisées

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, puis un parcours dans le navigateur avec un modèle factice.

**La décision de FR-17 n'est pas prise** : elle demande une campagne réelle, avec l'accord et le code de l'utilisateur.

Chemins : `A` = `backend/tests/api/`, `G` = `backend/tests/agents/`, `F` = `frontend/src/features/chat/MissionConversation.test.tsx`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `G/test_mission_parallel.py::test_three_tasks_at_most_and_the_same_result`, `::test_eight_documents_take_half_the_time`, `::test_a_call_waits_for_the_others_before_it_is_refused` | Prouvé |
| AC-2 | `G/test_mission_parallel.py` (arrêt, base perdue, limite pendant trois tâches) ; `A/test_mission_rights.py::test_right_lost_between_two_tasks` | Prouvé |
| AC-3 | `G/test_mission_reuse.py` (une lecture pour toutes ses tâches, droits du moment, nombres gardés d'un résultat trop long) | Prouvé |
| AC-4 | `G/test_mission_verify.py::test_it_stops_once_everything_is_there` ; `A/test_mission_runs.py::test_tasks_that_became_useless_are_not_paid` | Prouvé |
| AC-5 | `G/test_mission_checks.py::test_each_defect_names_its_item`, `G/test_mission_verify.py` (attendu absent, cause, droit perdu) ; `A/test_mission_runs.py::test_what_is_still_missing_is_told` | Prouvé |
| AC-6 | `G/test_mission_verify.py::test_an_opinion_only_adds_doubts`, `::test_without_an_opinion_nothing_changes` | Prouvé |
| AC-7 | `G/test_mission_revision.py` (réaction à chaque cause, deux révisions au plus, rien de refait) ; `A/test_mission_runs.py::test_a_revision_is_shown_paid_and_logged` | Prouvé |
| AC-8 | `G/test_mission_revision.py::test_a_revision_never_widens_what_was_approved` et les trois suivants | Prouvé |
| AC-9 | `F` (tâches ensemble, plan revu, incomplet, historique) ; `A/test_mission_logs.py`, `A/test_mission_history.py`, `AuditLogPanel.test.tsx` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |
| AC-10 | `backend/tests/missions/test_free_campaign.py::test_every_mode_carries_out_its_missions` | Prouvé |
| AC-11 | `backend/tests/missions/test_results.py` (suite de chaque issue), `test_real_campaign.py` (rien ne part sans le code) | Prouvé |

Migration 0029 : aller et retour, contraintes et droits des rôles (`tests/db/test_migrations.py`, `test_db_roles.py`, `test_isolation.py`).

## Pas vu

- **Aucun vrai modèle** : ni la qualité des éléments attendus, ni l'utilité d'une révision, ni le gain de temps réel.
- La campagne qui décide de garder les Missions ou non.

## Écarts acceptés

- Les noms des tâches ajoutées ne sont pas montrés : ils peuvent venir d'un document. L'écran dit « Tâche ajoutée » et sa capacité.
- Un droit perdu pendant la Mission dit « non trouvé », comme ce qui n'existe pas.
- Avec `MISSIONS_VERIFY=false`, un résultat est dit « complet » dès que toutes ses tâches sont finies : ce réglage sert au banc.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
