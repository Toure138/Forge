---
spec: "039"
status: in-progress
created: 2026-12-30
---

# Tâches 039

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — Le plan figé

- [x] **T001** Migration 0034 (`workflows.method`, `missions.executed`, `method_id`, `from_method`), `tables.py`. Tests : `tests/db`. (FR-2, FR-12)
- [x] **T002** Plan réellement exécuté, écrit à la fin d'une mission complète. Test : `test_mission_executed.py`. (FR-2 ; AC-1)
- [x] **T003** `method_texts.py` : reconnaître et retirer. Test : `test_method_texts.py`. (FR-4 ; AC-3)
- [x] **T004** Schémas, contrôle du plan et des variables, réponses mises à leur place. Test : `tests/services/test_method_plan.py`. (FR-5, FR-6, FR-8 ; AC-4, AC-5)

## Phase 2 — Créer, changer, partager

- [ ] **T005** Agent `variables`, son coût. Test : `test_method_variables.py`. (FR-3 ; AC-2)
- [ ] **T006** Brouillon, aide, création. Test : `test_methods.py`. (FR-1 à FR-5 ; AC-1 à AC-4)
- [ ] **T007** Lire, changer ; routes d'un workflow fermées à une méthode. (FR-6 ; AC-4)
- [ ] **T008** Liste, administration, suppression, confirmation avant un partage. (FR-12 à FR-14 ; AC-3, AC-8)

## Phase 3 — Lancer

- [ ] **T009** `GET` et `POST /methods/{id}/launch`. Test : `test_method_launch.py`. (FR-7, FR-8, FR-10 ; AC-5)
- [ ] **T010** Accord, exécution, correction, historique d'une mission venue d'une méthode. (FR-9, FR-11, FR-12 ; AC-6, AC-7)
- [ ] **T011** `test_method_rights.py` dans `SECURITY`, inventaires. (FR-9, FR-10, FR-12 ; AC-6, AC-8)
- [ ] **T012** Journal, ses propres lancements. Test : `test_method_logs.py` dans `SECURITY`. (FR-15, FR-16 ; AC-9)
- [ ] **T013** Banc : mode `replayed`. Test : `tests/missions`. (mesure)

## Phase 4 — Écran

- [ ] **T014** `lib/api.ts`, messages, variables côté écran.
- [ ] **T015** « Enregistrer comme méthode » et l'éditeur. (FR-1, FR-3, FR-4, FR-6 ; AC-2, AC-3)
- [ ] **T016** Liste, fiche, partage. (FR-7, FR-12, FR-13, FR-15)
- [ ] **T017** Lancement, puis la conversation. (FR-7, FR-10 ; AC-5, AC-6)
- [ ] **T018** Clavier et annonces. (FR-17 ; AC-10)

## Phase 5 — Fin

- [ ] **T019** Documentation.
- [ ] **T020** Parcours au navigateur, 360 px et sombre.
- [ ] **T021** `review.md`, statut `review`.
