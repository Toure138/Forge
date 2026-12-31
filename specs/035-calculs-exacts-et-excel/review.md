# Revue de la spec 035 : Calculs exacts sur des tableaux et fichier Excel

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, puis un parcours dans le navigateur avec un modèle factice et le vrai processus de calcul.

Chemins : `C` = `backend/tests/calculation/`, `G` = `backend/tests/agents/test_mission_calculate.py`, `A` = `backend/tests/api/`, `F` = `frontend/src/features/chat/Calculations.test.tsx`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `C/test_sheet_reader.py` (classeur, CSV, nombres, dates, valeurs ambiguës, fichier piégé) | Prouvé |
| AC-2 | `C/test_sheet_reader.py::test_a_limit_refuses_the_whole_table`, `G::test_no_table_or_too_many` | Prouvé |
| AC-3 | `C/test_engine.py::test_every_operation_equals_its_reference`, `C/test_sheet_reader.py::test_two_currencies_make_two_columns` | Prouvé |
| AC-4 | `C/test_recipe.py::test_a_wrong_recipe_is_refused_whole`, `G::test_a_wrong_recipe_is_asked_once_more_only` | Prouvé |
| AC-5 | `C/test_engine.py::test_a_match_tells_who_is_alone_and_who_comes_twice` | Prouvé |
| AC-6 | `C/test_engine.py::test_the_same_recipe_always_gives_the_same_result` | Prouvé |
| AC-7 | `G::test_a_made_up_number_is_told`, `A/test_calculation_views.py` (nombre faux signalé, étapes, lignes d'un total) ; `F` | Prouvé |
| AC-8 | `C/test_workbook.py` (vraies valeurs, rien d'actif, fichier abîmé), `A/test_calculation_views.py::test_the_workbook_holds_true_numbers` | Prouvé |
| AC-9 | `A/test_calculation_rights.py` (Bob, Alice, Gina ; base, document, contenu ou original perdus ; conversation supprimée ou expirée) | Prouvé |
| AC-10 | `G` (cinq lignes, cellule piégée, modèle non permis, droit perdu en route) | Prouvé |
| AC-11 | `A/test_calculation_logs.py` | Prouvé |
| AC-12 | `F` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |

Rapidité : `C/test_process.py::test_fifty_thousand_rows_and_a_join_take_less_than_ten_seconds`. Migration 0030 : aller et retour, contraintes et droits des rôles (`tests/db`).

## Pas vu

- **Aucun vrai modèle** : ni la qualité des recettes proposées, ni celle des textes écrits à partir d'un calcul.
- Le fichier Excel ouvert dans Excel lui-même : il a été rouvert par `openpyxl`, avec les bonnes valeurs.

## Écarts acceptés

- Ouvrir un calcul prend 1 à 3 secondes, même petit : le processus isolé démarre à chaque fois. C'est le prix de « rien n'est gardé » et d'un calcul qui ne peut pas prendre la mémoire de l'API.
- Un document modifié ferme les calculs déjà faits sur lui : le nombre affiché ne pourrait plus être expliqué.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
