# Revue de la spec 030 : suppression d'une organisation

**Verdict : prête**. Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours dans un vrai Chrome.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_organization_deletion.py::test_an_owner_alone_schedules`, `DeleteOrganization.test.tsx` | Prouvé |
| AC-2 | `test_organization_deletion.py::test_the_exact_name`, `::test_three_counts`, `DeleteOrganization.test.tsx`, parcours | Prouvé |
| AC-3 | `test_suspended_routes.py::test_every_organization_route_is_refused` (toutes les routes, quatre rôles) | Prouvé |
| AC-4 | `test_suspended_runs.py`, `test_suspended_worker.py` | Prouvé, avec des modèles et un Google factices |
| AC-5 | `test_organization_deletion.py`, `useOrganizations.test.tsx`, `SuspendedOrganization.test.tsx`, parcours (Bob coupé à son clic suivant) | Prouvé |
| AC-6 | `test_organization_deletion.py::test_invitations_end` | Prouvé |
| AC-7 | `test_organization_deletion.py::test_cancelling_brings_all_back`, `test_suspended_worker.py::test_no_job_and_no_folder_is_taken`, parcours | Prouvé |
| AC-8 | `test_suspended_routes.py::test_from_its_date_on_it_does_not_exist`, `test_organization_erasure.py::test_cancelling_and_erasing_together` | Prouvé |
| AC-9, AC-10 | `test_organization_erasure.py::test_nothing_is_left` : toute la base comparée avant et après, et le dossier des originaux | Prouvé |
| AC-11 | `test_organization_erasure.py::test_resumes_after`, `::test_a_forgotten_table_stops_the_erasure` | Prouvé |
| AC-12 | `test_organization_deletion_logs.py`, `test_organization_erasure.py::test_the_worker_erases_and_tells_no_name` | Prouvé |
| AC-13 | `test_organization_erasure.py::test_retention_goes_on` | Prouvé |
| AC-14 | `App.test.tsx` (clavier), parcours à 320 pixels | Prouvé, sauf un vrai lecteur d'écran |

## Pas vu

- Un vrai lecteur d'écran.
- L'effacement d'une très grosse organisation : le travail se fait par lots, mais sa durée n'a pas été mesurée.

## Écarts acceptés

- Ceux du journal de `tasks.md` : la tâche du worker est rendue au lieu de porter une issue `suspended` ; l'effacement rend aussi le code d'erreur d'un lot.
- Un membre dont l'écran reste ouvert sur l'organisation suspendue ne voit pas l'annulation avant de recharger la page.
- Une personne sans autre organisation utilisable peut encore couper sa connexion Drive depuis cet écran (006, FR-9), ce que le plan ne disait pas.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
