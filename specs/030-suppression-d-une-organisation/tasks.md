# Tâches : spec 030 — Suppression d'une organisation

> Découpées le 2026-12-29 depuis `plan.md`. Branche `feat/030-suppression-d-une-organisation`, qui suit la 042. Seize tâches, cinq phases ; commit et push à chaque fin de phase. `[P]` : peut se faire en parallèle.

## Phase 1 — La base et les droits

- [x] **T001** `backend` — Migration `0026`, rôle `forge_eraser`, tables SQLAlchemy.
  - **Tests** — `db/test_migrations.py` (aller, retour refusé si une suppression est programmée) ; `db/test_db_roles.py` : colonnes modifiables par `forge_app`, liste blanche, tables globales.
  - **P1, P2. FR-15.**
- [x] **T002** `backend` — Fonctions : `app_my_memberships`, invitations, `app_claim_*`.
  - **Tests** — `db/test_self_reader_functions.py`, `db/test_claim_function.py` : une organisation suspendue est rendue avec sa date, ses invitations non ; aucune tâche ni dossier n'en est pris, la purge d'un dossier si.
  - **P2, P4. FR-5, FR-7.**
- [x] **T003** `backend` — Fonctions d'effacement.
  - **Tests** — `db/test_erasure_functions.py` : `forge_eraser` ne voit que les condamnées (garde vue rouge) ; seul `forge_worker` exécute ; `app_finish_erasure` refuse s'il reste une ligne.
  - **P5. FR-10, FR-14, FR-15. AC-10.**

## Phase 2 — Refuser et décider

- [x] **T004** `backend` — Refus dans `authz`, `list_mine`, `holds_somewhere`, `drive_connections`.
  - **Tests** — `api/test_suspended_routes.py::test_every_organization_route_is_refused` (garde vue rouge), copilote compris.
  - **P3. FR-4, FR-10. AC-3.**
- [x] **T005** `backend` — `services/organization_deletion.py` et ses routes.
  - **Tests** — `api/test_organization_deletion.py` : AC-1, AC-2, AC-5, AC-6, AC-7, AC-8 (date atteinte).
  - **P6. FR-1, FR-2, FR-6, FR-7, FR-8, FR-16.**
- [x] **T006** `backend` — Journaux : ni nom ni contenu. `api/test_organization_deletion_logs.py`. **AC-12.**

## Phase 3 — Le travail en cours

- [x] **T007** `agent` — Assistant, `rag`, agent configuré, essai, copilote : `conversations.require_alive`.
- [x] **T008** `agent` [P] — Analyse et workflow : `keep_running`.
- [x] **T009** `backend` [P] — Proposition, envoi vers Google, courriels, `spending.reserve`.
  - **Tests de T007 à T009** — `api/test_suspended_runs.py::test_runs_stop_and_are_paid`, `::test_nothing_leaves_for_google` (garde vue rouge). **P4. FR-5. AC-4.**
- [x] **T010** `backend` [P] — Worker : bail refusé, tâche rendue, synchronisation arrêtée.
  - **Tests** — `ingestion/test_suspended_worker.py`. **P4. FR-5, FR-8. AC-4.**

## Phase 4 — Effacer

- [x] **T011** `backend` — `OriginalStore.remove_organization`, `ingestion/organization_erasure.py`, tâche du worker.
  - **Tests** — `ingestion/test_organization_erasure.py` : AC-8 (deux connexions), AC-9 (`test_nothing_is_left`, garde vue rouge), AC-10, AC-11, AC-12, AC-13.
  - **P5. FR-10 à FR-15.**

## Phase 5 — L'interface et la fin

- [x] **T012** `frontend` — Contrat : `api.ts`, `errors.ts`, journal.
- [x] **T013** `frontend` — `useOrganizations`, sélecteur, `SuspendedOrganization`. **AC-5, AC-7, AC-14.**
- [x] **T014** `frontend` — `DeleteOrganization`. **AC-1, AC-2, AC-14.**
- [x] **T015** `docs` — `architecture.md`, `base-de-donnees.md`, `conventions.md`, note dans la spec 001 (FR-40), ADR-0025 accepté.
- [x] **T016** — Parcours dans un vrai Chrome (clavier, 320 pixels), puis `review.md`. **AC-14.**

## Journal

- **2026-12-29, phases 1 et 2.** Migration 0026, rôle `forge_eraser`, refus dans `authz`, service et routes. Tests des fichiers nommés verts ; `mypy` et `ruff` verts. Gardes vues rouges : politique de `forge_eraser` ouverte à tout (`test_the_eraser_sees_condemned_organizations_only`), refus retiré de `authz` (`test_every_organization_route_is_refused`).
  - `POST /api/copilot/links` et `/api/drive/*` n'ont pas d'organisation active : ils sont hors du parcours et couverts par `test_a_suspended_organization_gives_no_right`.
  - L'inventaire `tests/evaluations/test_surface.py` n'avait pas suivi la 042 ; corrigé ici.
- **2026-12-29, phase 3.** Un seul signal, `OrganizationSuspended`, levé par `organizations.require_open` aux points où chaque travail se savait déjà vivant. Tests nommés et voisins verts. Garde vue rouge en neutralisant `require_open` : neuf tests rouges (les deux de l'assistant n'ont pas été relancés ainsi : sans l'arrêt, leur modèle factice redemande un outil sans fin).
  - **Écart au plan, P4** : pas d'issue `suspended` dans `jobs`. La tâche est rendue par `jobs.defer` dès que son bail est refusé : l'appel ne change rien si le bail est vraiment perdu. L'analyse et le workflow lèvent le signal au lieu de changer leur ligne dans `keep_running` ; leur fin les note `interrupted` et `stopped`, comme un arrêt demandé par la personne.
  - Filet ajouté devant chaque question à Google sur un fichier (`drive_access`), que le plan ne nommait pas.
- **2026-12-29, phase 4.** Tests nommés et voisins verts. Garde vue rouge : une table retirée de la liste des racines fait échouer `test_nothing_is_left`, qui compare toute la base avant et après, ligne par ligne.
  - **Écart au plan, P5** : `app_erase_organization` rend une troisième valeur, le code d'erreur du lot qui échoue. Sans elle, le worker ne saurait pas quelle organisation passer, et `p_skip` ne servirait à rien.
- **2026-12-29, phase 5.** Interface, documentation et parcours dans Chrome (clavier, 320 pixels, thème sombre à 1 280). Tests des écrans touchés, `lint` et `typecheck` verts. Le signal de suspension vaut aussi pour une fin de flux, que le plan ne nommait pas.
