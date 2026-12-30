---
spec: "038"
status: in-progress
created: 2026-12-30
---

# Tâches 038

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — Rangs, faits, règle

- [x] **T001** Migration 0033 (`organizations`, `conversations.automatic`, `missions.models`), `tables.py`. Tests : `tests/db`. (FR-6)
- [x] **T002** Rangs dans les règles de modèles : service, schémas, routes, journal. Test : `test_model_rules.py`. (FR-6, FR-9 ; AC-4)
- [x] **T003** `facts.py` et `rules.py`. Test : `test_choice_rules.py`. (FR-1, FR-2, FR-14 ; AC-1, AC-9)
- [x] **T004** `reader.py`, consigne, agent caché. Test : `test_choice_reader.py`. (FR-2, FR-5 ; AC-1, AC-3, AC-9)
- [x] **T005** `POST /choices` : modèle, coût, journal. Tests : `test_choices.py`, `test_choice_logs.py` dans `SECURITY`, inventaires. (FR-3, FR-4, FR-9, FR-15 ; AC-2, AC-6, AC-10)

## Phase 2 — Un modèle par tâche

- [x] **T006** Le prix suit le modèle appelé. Test : `test_blocks_limits.py`. (FR-10)
- [x] **T007** `crew.py` et coûts. Test : `test_mission_crew.py`. (FR-7, FR-10 ; AC-4)
- [x] **T008** Exécution avec une équipe : plan, tâches, révision, avis. (FR-7 ; AC-4)
- [x] **T009** Refaire une fois, un rang au-dessus. (FR-8 ; AC-5)
- [x] **T010** Conversation automatique, offre, empreinte, accord, historique. Test : `tests/api/test_mission_crew.py`, dans `SECURITY`. (FR-7, FR-9, FR-10 ; AC-4, AC-6)
- [x] **T011** Recherche préparée par le rang rapide. Test : `test_rag_queries.py`. (FR-7)
- [x] **T012** Journal des modèles, `GET /organization/usage`. Test : `test_usage.py`. (FR-15 ; AC-10)

## Phase 3 — Banc

- [ ] **T013** Trois modes et leur décision. Test : `test_automatic.py`. (FR-12 ; AC-7)
- [ ] **T014** 40 demandes, contrôle, campagne avec code. Test : `test_requests.py`. (FR-13 ; AC-8)
- [ ] **T015** `CONTEXT_CACHE` et son compte. Test : `tests/llm`. (FR-11)
- [ ] **T016** `CONTEXT_SHARES`. Test : `test_blocks_write_from.py`. (FR-11)
- [ ] **T017** `CONTEXT_SUMMARY_TOKENS`, longues conversations, décision de FR-11. (FR-11 ; AC-7)

## Phase 4 — Écran

- [ ] **T018** `lib/api.ts` ; rangs dans l'écran « Modèles ». (FR-6 ; AC-4)
- [ ] **T019** « Automatique » : choisir, dire, envoyer. (FR-3 ; AC-2)
- [ ] **T020** Changer, revenir à « Automatique », bases manquantes, suite proposée. (FR-1, FR-4 ; AC-2)
- [ ] **T021** Modèle de chaque tâche, tâche refaite, historique. (FR-7, FR-8 ; AC-4)
- [ ] **T022** Totaux par mode, journal d'audit. (FR-15 ; AC-10)
- [ ] **T023** Clavier et annonces. (FR-16 ; AC-11)

## Phase 5 — Fin

- [ ] **T024** Documentation, `.env.example`.
- [ ] **T025** Parcours au navigateur, 360 px et sombre.
- [ ] **T026** `review.md`, statut `review`.
