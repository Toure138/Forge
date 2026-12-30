---
spec: "029"
created: 2026-12-30
---

# Tâches 029 — Lire son agenda

## Phase 1 — Autorisation et réglage

- [x] **T001** Migration 0036, tables, droits. Test : `test_migrations.py`, `test_isolation.py`, `test_db_roles.py`. (P1, P2, P10)
- [x] **T002** But `calendar`, service, routes, permissions. Test : `test_calendar_connection.py`. (FR-1, FR-15 ; AC-1)
- [x] **T003** Réglage, audit, fiche de support. Test : `test_calendar_setting.py`. (FR-14 ; AC-9)

## Phase 2 — Google et accès

- [x] **T004** Faux agenda. Test : `test_fake_calendar.py`.
- [x] **T005** `calendar.py` : période, pages, choix. Test : `test_calendar_client.py`. (FR-3, FR-4 ; AC-2)
- [x] **T006** Texte d'un événement. Test : `test_event_text.py`. (FR-7 ; AC-5)
- [x] **T007** Références et accès communs aux deux sources, `CalendarAccess`. Test : `test_calendar_access.py`, et ceux des courriels. (FR-10, FR-11, FR-17)

## Phase 3 — Workflow

- [x] **T008** Bloc, règles, lancement. Test : `test_calendar_runs.py`. (FR-2, FR-3, FR-5, FR-13 ; AC-3)
- [x] **T009** Graphe, attente, résultat, sources, journal d'usage. (FR-6, FR-9 à FR-11, FR-18 ; AC-4 à AC-6)
- [x] **T010** Droits en cours de route, envoi du résultat. Test : `test_calendar_rights.py`. (FR-13 à FR-16 ; AC-8, AC-9)
- [x] **T011** Injection et journaux. Test : `test_calendar_injection.py`, `test_calendar_logs.py`, `SECURITY`. (FR-8, FR-12, FR-17, FR-18 ; AC-5, AC-7, AC-10)

## Phase 4 — Écran

- [x] **T012** `lib/api.ts`, mots, erreurs, journal.
- [x] **T013** Ligne d'autorisation et réglage. (FR-1, FR-14)
- [x] **T014** Éditeur, lancement. (FR-3, FR-5, FR-13 ; AC-3)
- [x] **T015** Validation (privé retiré), résultat et sources. (FR-6, FR-9, FR-11, FR-19 ; AC-4, AC-10)

## Phase 5 — Fin

- [x] **T016** Documentation.
- [x] **T017** Parcours au navigateur, 360 px et sombre.
- [x] **T018** `review.md`, statut `review`.
