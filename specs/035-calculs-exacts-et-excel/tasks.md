---
spec: "035"
status: in-progress
created: 2026-12-30
---

# Tâches 035

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — Calculer juste, sans rien d'autre

- [x] **T001** `calculation/values.py` : valeurs, unités, affichage, arrondi. (FR-2, FR-7)
- [x] **T002** `calculation/sheet_reader.py` : Excel et CSV, titres, masqués, formules, dates, limites. Test : `test_sheet_reader.py`. (FR-1 à FR-4 ; AC-1, AC-2)
- [x] **T003** `calculation/recipe.py` : opérations, contrôle étape par étape, problèmes en liste fermée. Test : `test_recipe.py`. (FR-5, FR-6 ; AC-4)
- [x] **T004** `calculation/engine.py` : les opérations, lignes écartées, lignes d'origine, empreinte. Test : `test_engine.py`. (FR-5, FR-7 à FR-9 ; AC-3, AC-5, AC-6)
- [x] **T005** `calculation/words.py` : recette en mots simples. (FR-10)
- [x] **T006** `calculation/workbook.py` : écrire, rouvrir, comparer. Test : `test_workbook.py`. (FR-13 à FR-15 ; AC-8)
- [x] **T007** `calculation/process.py` : enfant, délai, réseau coupé, réponse contrôlée. Test : `test_process.py`, mesure de durée et de mémoire. (Rapidité, mémoire)

## Phase 2 — Dans une Mission

- [x] **T008** `DocumentAccess.original()` : dépôt et Drive. Test : `test_document_access.py`. (FR-1)
- [x] **T009** Registre : `table`, `calculate` ; genres `tables`, `calculation`. Test : `test_capabilities.py`. (FR-1, FR-5)
- [x] **T010** Préparation : consigne v3, tâches acceptées, coût. Tests : `test_mission_plan.py`, `test_mission_prompts.py`. (FR-9)
- [x] **T011** Tâche « Lire un tableau ». Test : `test_mission_calculate.py`. (FR-1, FR-4, FR-17)
- [x] **T012** Tâche « Calculer » : consigne de la recette, un nouvel essai. (FR-6, FR-17, FR-18 ; AC-4, AC-10)
- [x] **T013** Rédiger depuis un calcul : `[Cn]`, documents d'origine, numéros. (FR-11)
- [x] **T014** Vérifier : nombres du calcul, causes nouvelles. Test : `test_mission_checks.py`. (FR-11 ; AC-7)

## Phase 3 — API

- [ ] **T015** Migration 0030, `tables.py`, droits. Tests : `tests/db`. (P8)
- [ ] **T016** Enregistrer, montrer dans la Mission et l'historique, fins et graphiques. (FR-10, FR-12)
- [ ] **T017** Routes du détail, des lignes d'un total et du classeur. Test : `test_calculation_views.py`. (FR-10, FR-13, FR-16 ; AC-6 à AC-8)
- [ ] **T018** Droits. Test : `test_calculation_rights.py`, dans `SECURITY`. (FR-16 à FR-18 ; AC-9, AC-10)
- [ ] **T019** Journal d'usage. Test : `test_calculation_logs.py`, dans `SECURITY`. (FR-19 ; AC-11)
- [ ] **T020** Banc des Missions : la variante du calcul (campagne gratuite). (032)

## Phase 4 — Écran

- [ ] **T021** `lib/api.ts`, `lib/missions.ts`, `lib/errors.ts` : contrat et libellés. (FR-10)
- [ ] **T022** « Calcul » : numéro qui l'ouvre, recette, écartées, lignes d'un total. (FR-10, FR-11, FR-20 ; AC-7, AC-12)
- [ ] **T023** Télécharger en Excel ; historique. (FR-13, FR-16, FR-20 ; AC-12)
- [ ] **T024** Journal d'audit : libellés. (FR-19)

## Phase 5 — Fin

- [ ] **T025** Documentation : architecture, règles, tests, `.env.example` si besoin.
- [ ] **T026** Parcours à la main dans le navigateur, puis `review.md`.
