---
spec: "044"
created: 2026-12-30
---

# Tâches 044 — Courriels, agenda, Google Docs et outils externes dans une Mission

## Phase 1 — Règles et plan

- [x] **T001** Étiquette `server_confidential`, `may_call`, registre. Test : `test_capabilities.py`. (P1, P2 ; FR-1, FR-7)
- [x] **T002** Schémas : réglages des tâches, accords, résultat, `deposit`. (P3, P9, P11)
- [x] **T003** Règles du plan : un serveur, outil connu, paramètres contrôlés, révisions. Test : `test_mission_services_plan.py`. (FR-3, FR-5, FR-6 bis ; AC-3)
- [x] **T004** Prompts et outil de préparation, coûts. Test : `test_mission_prompts.py`, `test_mission_services_plan.py`. (P4 ; FR-2)
- [x] **T005** Migration 0037. Test : `test_migrations.py`, `test_isolation.py`, `test_db_roles.py`. (P11, P12)

## Phase 2 — Courriels et agenda

- [x] **T006** `Outside`, `OutsideAccess`. Test : `test_outside.py`. (P6 ; FR-6, FR-14)
- [x] **T007** Accord par liste dans le flux et en base. Test : `tests/api/test_mission_services.py`. (P9 ; FR-4, FR-9)
- [x] **T008** Tâches `mail` et `calendar`. Test : `tests/agents/test_mission_personal.py`. (P7 ; FR-4 à FR-6, FR-10 ; AC-2)
- [x] **T009** Ce qui est proposé, offre, droits relus. Test : `tests/api/test_mission_services.py`. (P4, P5 ; FR-2 ; AC-1)
- [x] **T010** Courriels et agenda par l'API, de la demande au résultat. Test : `tests/api/test_mission_services.py`. (AC-2)

## Phase 3 — Outils externes

- [x] **T011** Paramètres : du plan, ou écrits par le modèle ; contrôle du schéma. Test : `tests/agents/test_mission_tools.py`. (P8 ; FR-7)
- [x] **T012** Tâche `tool` : règle de sortie, accord groupé, appels, réponses. Test : `tests/agents/test_mission_tools.py`, `tests/api/test_mission_services.py`. (FR-7, FR-9, FR-10, FR-12 ; AC-3, AC-4)
- [x] **T013** Tableau reconnu, calcul. Test : `tests/agents/test_mission_tools.py`. (P10 ; FR-13 ; AC-7)
- [x] **T014** Toutes les paires entrée privée × sortie. Test : `test_mission_exits.py`. (AC-3)

## Phase 4 — Résultat, dépôt, méthode

- [x] **T015** Sources dans le résultat et l'historique, réouverture chez Google. Test : `test_mission_sources.py`. (P11 ; FR-12, FR-14)
- [x] **T016** Dépôt. Test : `test_mission_exports.py`. (P12 ; FR-8 ; AC-5)
- [x] **T017** Méthodes. Test : `test_method_services.py`. (P14 ; FR-15 ; AC-8)
- [x] **T018** Injection. Test : `test_mission_services_injection.py`. (FR-11 ; AC-6)
- [x] **T019** Journaux, `SECURITY`, inventaires de routes. Test : `test_mission_services_logs.py`. (FR-16 ; AC-9)

## Phase 5 — Écran

- [ ] **T020** `lib/api.ts`, mots, erreurs, journal d'usage.
- [ ] **T021** Plan : services, serveur et hôte, paramètres, motifs, dépôt voulu. (FR-3, FR-5)
- [ ] **T022** Carte d'accord : liste de courriels, d'événements, d'appels. (FR-4, FR-9, FR-17 ; AC-10)
- [ ] **T023** Résultat : sources, dépôt. (FR-8, FR-12, FR-17)

## Phase 6 — Fin

- [ ] **T024** Documentation.
- [ ] **T025** Parcours au navigateur, 360 px et sombre.
- [ ] **T026** Relecture de sécurité à part, puis `review.md`, statut `review`.
