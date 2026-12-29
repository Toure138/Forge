---
spec: "034"
status: in-progress
created: 2026-12-29
---

# Tâches 034

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — En parallèle

- [x] **T001** `blocks/limits.py` : `Meter` sûr à plusieurs appels (réservations en cours, attente, `halt`). Tests : `test_limits` existants et `test_mission_parallel.py`. (FR-2, FR-3)
- [x] **T002** `blocks/read.py` : `read_documents` avec des places ; résultats dans l'ordre des documents. (FR-1)
- [x] **T003** `mission/graph.py` : nœud `execute`, trois tâches au plus, résultats rangés par position, parts réparties d'avance. (FR-1 à FR-3 ; AC-1, AC-2)
- [x] **T004** Reprise des lectures et des recherches, consignes communes, ordre des lectures qui reçoivent un texte. Test : `test_mission_reuse.py`. (FR-5 ; AC-3)
- [x] **T005** Résultat trop long : résumé et partie utile. (FR-4 ; AC-3)

## Phase 2 — Attendus et vérification

- [x] **T006** Schémas et préparation : attendus, langue, prompt de préparation v2. (FR-7)
- [x] **T007** Rédaction : déclaration `@n`, retirée du texte ; prompts de lecture et de rédaction v2. (FR-8)
- [x] **T008** `rag/numbers.py` : nombres d'une phrase ; `mission/checks.py` : règles, causes, état. Test : `test_mission_checks.py`. (FR-8, FR-10 ; AC-5)
- [x] **T009** Nœud `verify` et arrêt avancé. Test : `test_mission_verify.py`. (FR-6, FR-10 ; AC-4, AC-5)
- [x] **T010** Avis du modèle, compris dans le coût maximal. (FR-9 ; AC-6)

## Phase 3 — Révision

- [x] **T011** `mission/revision.py` : outil, prompt, contrôle dans l'accord. Test : `test_mission_revision.py`. (FR-12 à FR-14 ; AC-8)
- [x] **T012** Nœud `revise` : causes, deux au plus, meilleur résultat, étiquette. (FR-11 à FR-14 ; AC-7, AC-8)

## Phase 4 — API

- [x] **T013** Migration 0029, `tables.py`, droits des rôles. Tests : `tests/db`. (P11)
- [x] **T014** `services/missions.py`, `mission_runs.py` : état, causes, révisions, coût maximal, événement `revision`, réglages. Tests : `test_mission_runs.py`, `test_mission_rights.py`, `test_mission_history.py`. (FR-10, FR-15 ; AC-2, AC-4)
- [x] **T015** Journal d'usage. Test : `test_mission_logs.py`. (FR-19 ; AC-9)

## Phase 5 — Banc

- [x] **T016** Quatre variantes et campagne gratuite. (FR-16 ; AC-10)
- [x] **T017** Suite de chaque issue dans le rapport. (FR-17, FR-18 ; AC-11)

## Phase 6 — Écran

- [ ] **T018** `lib/api.ts`, `lib/missions.ts` : contrat et événement `revision`. (FR-15, FR-19)
- [ ] **T019** Attendus, tâches ensemble, révision, état final, historique. (FR-7, FR-10, FR-15, FR-19 ; AC-9)
- [ ] **T020** Journal d'audit : libellés. (FR-19)

## Phase 7 — Fin

- [ ] **T021** Documentation : architecture, règles, tests, `.env.example`, ADR-0026.
- [ ] **T022** Parcours à la main dans le navigateur, puis `review.md`.
