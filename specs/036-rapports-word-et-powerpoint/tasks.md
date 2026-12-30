---
spec: "036"
status: in-progress
created: 2026-12-30
---

# Tâches 036

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — Les fichiers, sans rien d'autre

- [x] **T001** `pyproject.toml` : déclarer `python-docx` et `python-pptx`. `content.py` : du texte aux blocs. Test : `test_content.py`. (FR-2, FR-9)
- [x] **T002** `names.py` : nom de fichier sûr. Test : `test_names.py`. (FR-12 ; AC-6)
- [x] **T003** `charts.py` : données, échelle, courbe en image. Test : `test_charts.py`. (FR-2, FR-7)
- [x] **T004** `word.py` : styles, listes, tableaux, dessins, sources, mentions. Test : `test_word.py`. (FR-2, FR-3, FR-8, FR-11, FR-14, FR-17 ; AC-1, AC-4, AC-10)
- [x] **T005** `layout.py` : largeurs, coupes, suites. Test : `test_layout.py`. (FR-5 ; AC-2)
- [x] **T006** `slides.py` : titre, points, tableau, dessin, sources, limite. Test : `test_slides.py`. (FR-4 à FR-8 ; AC-2 à AC-4, AC-10)
- [x] **T007** `check.py` : rouvrir, comparer, refuser. Test : `test_check.py`, contenus piégés. (FR-9, FR-10 ; AC-5, AC-6)
- [x] **T008** Durée : 30 pages et 25 diapositives. Ouverture réelle dans Word et PowerPoint. (Rapidité, compatibilité)

## Phase 2 — API et droits

- [x] **T009** Migration 0031, `tables.py`, `authz.py` : réglage et permission. Tests : `tests/db`, matrice des permissions. (FR-15)
- [x] **T010** `conversation_reading.py` : un seul résultat, relu avec les droits du moment. (FR-13)
- [x] **T011** `services/result_files.py` et routes des conversations. Test : `test_result_files.py`. (FR-1, FR-3, FR-11, FR-12 ; AC-1)
- [x] **T012** Routes des workflows, avec le sceau. Test : `test_result_files.py`. (FR-1, FR-13)
- [x] **T013** Réglage de l'organisation, Excel compris. (FR-15 ; AC-8)
- [x] **T014** Droits. Test : `test_result_file_rights.py`, dans `SECURITY`. (FR-13 à FR-15 ; AC-7, AC-8)
- [x] **T015** Journal. Test : `test_result_file_logs.py`, dans `SECURITY`. (FR-16 ; AC-9)

## Phase 3 — Une présentation dans une Mission

- [x] **T016** `MissionPlan.slides`, consignes v4. Tests : `test_mission_plan.py`, `test_mission_prompts.py`. (FR-4)
- [x] **T017** Rédiger sous forme de diapositives, révision comprise. Test : `test_mission_slides.py`. (FR-4, FR-7 ; AC-3)
- [x] **T018** Banc des Missions : une présentation est notée comme un autre texte (`test_grading.py`). Le jeu ne change pas : la FR-1 de la 032 fixe 30 missions, et une de plus renchérirait la campagne. (032)

## Phase 4 — Écran

- [x] **T019** `lib/api.ts`, `lib/errors.ts` : contrat et messages. (FR-1)
- [x] **T020** `features/files/` : boutons et fenêtre (titre, sources, niveau). Test : `ResultFiles.test.tsx`. (FR-1, FR-3, FR-12, FR-14, FR-17 ; AC-10)
- [x] **T021** Sous l'Analyste, la Mission, l'historique et le workflow. (FR-1, FR-4)
- [x] **T022** Réglage de l'organisation, fiche de support, journal d'audit. (FR-15, FR-16 ; AC-8)

## Phase 5 — Fin

- [x] **T023** Documentation : architecture, règles, structure, tests.
- [x] **T024** Parcours à la main dans le navigateur, puis `review.md`.
