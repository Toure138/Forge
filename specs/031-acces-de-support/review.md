# Revue de la spec 031 : accès de support de l'opérateur

**Verdict : prête**. Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours dans un vrai Chrome avec trois personnes.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_support_access.py::test_nobody_is_an_operator_by_default`, `::test_only_a_designated_account_operates`, `::test_an_operator_enters_no_organization` (toutes les routes d'organisation), `App.test.tsx` | Prouvé |
| AC-2 | `test_support_access.py::test_the_answer_never_tells_whether_a_code_works`, `::test_a_request_is_checked`, `::test_ten_requests_an_hour`, `test_support_functions.py`, `SupportPanel.test.tsx`, parcours | Prouvé |
| AC-3 | `test_support_access.py::test_the_code_belongs_to_the_owners`, `SupportSettings.test.tsx`, parcours | Prouvé |
| AC-4 | `test_support_access.py::test_an_owner_alone_decides`, `::test_a_refusal`, parcours | Prouvé |
| AC-5 | `test_support_access.py::test_a_request_waits_a_week`, `::test_a_member_never_has_a_support_access` | Prouvé |
| AC-6 | `test_support_access.py::test_an_end_is_immediate` (chaque fin), `test_support_end.py`, `SupportBanner.test.tsx`, `App.test.tsx`, parcours (Bob voit le bandeau sans bouton, Carole ne voit rien) | Prouvé |
| AC-7 | `test_support_sheet.py::test_the_causes_and_exact_numbers`, `::test_the_errors_are_the_last_hundred_of_thirty_days`, `SupportPanel.test.tsx`, parcours | Prouvé |
| AC-8 | `test_support_sheet.py::test_the_sheet_is_a_closed_list` (un texte témoin dans chaque champ libre), `::test_an_unexpected_field_is_never_shown` | Prouvé |
| AC-9 | `test_support_functions.py::test_forge_support_reaches_nothing_else`, `test_support_access.py::test_an_operator_enters_no_organization`, `::test_a_member_never_has_a_support_access` | Prouvé |
| AC-10 | `test_support_logs.py::test_every_step_is_told_and_no_text`, parcours (journal de Bob) | Prouvé |
| AC-11 | `test_support_access.py::test_a_suspended_organization_closes_everything`, `test_organization_erasure.py::test_nothing_is_left` | Prouvé |
| AC-12 | `SupportSettings.test.tsx`, parcours (balise d'image affichée en texte) | Prouvé |
| AC-13 | `SupportSettings`, `SupportBanner`, `SupportPanel` (clavier), parcours à 320 pixels, clavier seul | Prouvé, sauf un vrai lecteur d'écran |

**Durée de la fiche** : avec 10 000 documents, de 0,02 à 0,11 s selon la partie, pour une limite de 2 s (mesuré une fois, sur ce poste).

## Trouvé pendant le parcours, corrigé

- Après un arrêt depuis le bandeau, les réglages disaient encore « Accès de support accepté. ».

## Pas vu

- Un vrai lecteur d'écran.
- La liste des demandes de l'opérateur ne se relit pas seule : il appuie sur « Actualiser ».

## Écarts acceptés

- Un Propriétaire dont l'écran est déjà ouvert voit le bandeau d'un accès accepté par un autre au plus une minute après, ou dès qu'il revient sur la page.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
