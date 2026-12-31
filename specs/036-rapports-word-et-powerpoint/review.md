# Revue de la spec 036 : Rapports Word et présentations PowerPoint

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, un parcours dans le navigateur avec un modèle factice, et les fichiers ouverts dans les vrais Word et PowerPoint.

Chemins : `P` = `backend/tests/result_files/`, `A` = `backend/tests/api/`, `F` = `frontend/src/features/files/ResultFiles.test.tsx`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `P/test_word.py`, `A/test_result_files.py::test_a_word_file_of_the_analyst` | Prouvé |
| AC-2 | `P/test_slides.py` (rien ne déborde, rien n'est perdu, trop de diapositives refusées) ; `F` | Prouvé |
| AC-3 | `P/test_charts.py::test_a_number_that_was_not_found_is_not_drawn`, `A/test_result_files.py::test_a_presentation_of_a_mission`, `tests/agents/test_mission_slides.py` | Prouvé |
| AC-4 | `P/test_word.py::test_a_text_from_right_to_left_is_written_so`, `P/test_content.py` ; vu dans Word et PowerPoint | Prouvé |
| AC-5 | `P/test_check.py`, `P/test_content.py::test_nothing_hidden_nor_active_goes_through`, `P/test_word.py::test_the_properties_say_nothing` | Prouvé |
| AC-6 | `P/test_check.py`, `A/test_result_files.py` (fichier refusé, « incomplet », noms sûrs) | Prouvé |
| AC-7 | `A/test_result_file_rights.py` | Prouvé |
| AC-8 | `A/test_result_file_rights.py::test_the_organization_stops_every_file` ; `F` ; parcours | Prouvé |
| AC-9 | `A/test_result_file_logs.py` | Prouvé |
| AC-10 | `F` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |

Migration 0031 : aller et retour, droits des rôles (`tests/db`).

## Corrigé pendant le parcours

- Le titre proposé est le premier titre du texte : il était écrit deux fois en tête du Word.
- Le journal affichait « Motif : — » pour une réussite.
- La fenêtre s'ouvrait en partie sous la zone de message : elle défile maintenant jusqu'à être visible. Corrigé après le parcours ; revu pendant celui de la 037 : elle s'affiche entière à 360 px.

## Pas vu

- **Aucun vrai modèle** : ni la qualité d'une présentation écrite par lui, ni sa façon de décider qu'une demande en veut une.

## Écarts acceptés

- Le jeu du banc d'essai (032) n'a pas de mission de plus : sa FR-1 en fixe 30, et chacune renchérit la campagne. Un test prouve que la note est la même pour un texte en diapositives.
- Le titre proposé pour un workflow vient de son nom et de la date : Forge n'a pas gardé le résultat, donc pas de titre à y lire.
- Un graphique occupe sa diapositive, et son tableau la suivante : la règle « rien ne déborde » passe avant la compacité.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
