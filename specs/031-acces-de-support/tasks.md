# Tâches : spec 031 — Accès de support de l'opérateur

> Découpées le 2026-12-29 depuis `plan.md`. Branche `feat/031-acces-de-support`, qui suit la 030. Commit et push à chaque fin de phase.

## Phase 1 — La base

- [x] **T001** `backend` — Migration `0027`, rôle `forge_support`, tables, droits, effacement étendu. `db/test_migrations.py`, `db/test_db_roles.py`, `db/test_isolation.py`, `ingestion/test_organization_erasure.py`. **P1, P2.**
- [x] **T002** `backend` — Les quatre fonctions. `db/test_support_functions.py` : fuite sans filtre, colonnes, accord (gardes vues rouges). **P3. AC-9.**

## Phase 2 — Le serveur

- [x] **T003** `backend` — Réglage, permissions, `require_operator`. `test_authz.py`, `test_config.py`, `api/test_permission_matrix.py`. **AC-1.**
- [x] **T004** `backend` — Côté organisation : code, liste, décisions, fin d'accès. `api/test_support_access.py`. **AC-3 à AC-6, AC-11.**
- [x] **T005** `backend` — Côté opérateur : demander, lister, lire la fiche. `api/test_support_access.py`, `api/test_support_sheet.py`. **AC-2, AC-7, AC-8, AC-9.**
- [x] **T006** `backend` — Fin par le worker ; journaux. `ingestion/test_support_end.py`, `api/test_support_logs.py`. **AC-6, AC-10.**

## Phase 3 — L'interface

- [x] **T007** `frontend` — Contrat, erreurs, journal.
- [x] **T008** `frontend` — `SupportSettings`, `SupportBanner`. **AC-3, AC-4, AC-6, AC-12, AC-13.**
- [x] **T009** `frontend` — `SupportPanel` et la fiche. **AC-2, AC-7, AC-13.**
- [ ] **T010** `docs` — `architecture.md`, `base-de-donnees.md`, `conventions.md`, `commandes.md`, `.env.example`.
- [ ] **T011** — Parcours dans Chrome (clavier, 320 pixels), `review.md`.

## Journal
