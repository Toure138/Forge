---
spec: "040"
created: 2026-12-30
---

# Tâches 040 — Un seul agent pour piloter Forge

## Phase 1 — Une discussion

- [x] **T001** Migration 0035, tables, droits. Test : `tests/db/test_migrations.py`, `test_isolation.py`. (P2)
- [x] **T002** Trouver, créer, bases actives, étiquette qui reste. (FR-5, FR-6 ; AC-3)
- [x] **T003** Mémoire commune et page d'historique. (FR-1, FR-21 ; AC-1)
- [x] **T004** Message `forge` : réponse directe et question. Test : `tests/api/test_forge_discussion.py`. (FR-1, FR-2 ; AC-1)
- [x] **T005** Message `forge` : analyse et Mission, modèle du plan, demandes précédentes de tous les modes. (FR-1, FR-16 ; AC-1)
- [x] **T006** Message `forge` : agent partagé. (FR-8)
- [x] **T007** Fichiers joints, citations, résultats et suppression d'une discussion `forge`. (FR-3, FR-21 ; AC-2)
- [x] **T008** `GET /forge`, autre base proposée. Test : `test_forge_bases.py` dans `SECURITY`. (FR-5 à FR-7, FR-17 ; AC-3, AC-8)

## Phase 2 — Les actions

- [ ] **T009** Registre fermé des actions, gestes réservés. Test : `tests/agents/test_actions.py` dans `SECURITY`. (FR-9, FR-12 ; AC-5)
- [ ] **T010** Faits et règle `choice-v2`. (FR-8, FR-18)
- [ ] **T011** Trouver par les mots, avec les droits. Test : `test_forge_actions.py`. (FR-11, FR-14, FR-19 ; AC-4, AC-6, AC-9)
- [ ] **T012** `ChoiceView.action`, suite d'une Mission. (FR-10, FR-15 ; AC-4, AC-7)
- [ ] **T013** Réponses préremplies, action ouverte. (FR-8, FR-21 ; AC-7, AC-11)
- [ ] **T014** Copilote. Test : `test_copilot_forge.py` dans `SECURITY`. (FR-20 ; AC-10)
- [ ] **T015** Injection et journaux : `test_forge_injection.py`, `test_forge_logs.py` dans `SECURITY`, inventaires. (FR-17, FR-18, FR-21 ; AC-8, AC-11)
- [ ] **T016** Banc : 20 demandes d'action. (mesure)

## Phase 3 — Écran

- [ ] **T017** `lib/api.ts`, mots, messages.
- [ ] **T018** `ForgeConversation` : un tour par message. (FR-1, FR-2, FR-13 ; AC-1)
- [ ] **T019** Bases modifiables, confidentialité. (FR-5 à FR-7 ; AC-3)
- [ ] **T020** `ActionCard`, écrans préremplis. (FR-8 à FR-10, FR-14, FR-15 ; AC-4)
- [ ] **T021** Historique d'une discussion mêlée, menu, `FORGE_HOME`. (FR-1, FR-3, FR-21, FR-22 ; AC-2)
- [ ] **T022** Extension : carte « Ouvrir dans Forge ». (FR-20 ; AC-10)
- [ ] **T023** Clavier et annonces. (FR-22 ; AC-12)

## Phase 4 — Fin

- [ ] **T024** Documentation.
- [ ] **T025** Parcours au navigateur, 360 px et sombre.
- [ ] **T026** `review.md`, statut `review`.
