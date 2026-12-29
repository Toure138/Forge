# Tâches : spec 015 — Versions, brouillon, duplication et questions suggérées

20 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0024](../../docs/adr/0024-version-publiee-et-essai.md)

**Règles communes** : test d'abord ; seulement les fichiers de la tâche, avec ruff et mypy ou lint et typecheck ; commit et push en fin de phase. Pas de `check.ps1` (une fois, à la fin de toutes les specs). **(S)** : le fichier rejoint `SECURITY`. Interdits : un contenu d'agent, une question ou une réponse dans un journal ou une erreur ; un vrai modèle ; la base `forge`. Branche `feat/015-versions-d-agents`.

## Phase 1 — Données

- [x] **T001** `backend` — Migration 0024, `tables.py`, descente, fonction d'expiration. Tests : (S) `db/test_agent_versions.py`, `db/test_migrations.py`, `db/test_isolation.py`, `db/test_db_roles.py`. **FR-1, FR-13, FR-27. AC-1, AC-8, AC-18.**
- [x] **T002** `backend` + `frontend` — Le contrat : schémas, `lib/api.ts`, codes d'erreur, actions d'audit et leurs libellés. Tests : `test_configured_agent_schemas.py`, `lib/errors.test.ts`. **FR-4, FR-17. AC-2, AC-12.**

## Phase 2 — Brouillon et versions

- [x] **T003** `backend` — Création (version 1), lecture avec brouillon, liste avec questions et signalement. **FR-1, FR-2, FR-5, FR-18. AC-1, AC-12.**
- [x] **T004** `backend` — Enregistrer et abandonner ; `PATCH` réduit au partage ; tests de la 009 adaptés. **FR-4 à FR-7. AC-2, AC-5, AC-6.**
- [x] **T005** `backend` — Publier : contrôles, atomicité, audit, 20 versions. **FR-8, FR-9, FR-15. AC-3, AC-10.**
- [x] **T006** `backend` — Lister, ouvrir, supprimer une version, y revenir. **FR-15, FR-16. AC-10, AC-11.**
- [x] **T007** `backend` — Dupliquer. **FR-21 à FR-23. AC-14, AC-15.**
- [x] **T008** `backend` — Changement de propriétaire, départ, suppression. **FR-24, FR-26. AC-17.**

## Phase 3 — Messages et essai

- [x] **T009** `backend` — Version au journal d'usage ; publication pendant une réponse. **FR-10, FR-29. AC-4, AC-19.**
- [x] **T010** `backend` — L'essai : modèles, message, « Recommencer », exclusion de l'historique et des fichiers. **FR-11, FR-12, FR-14. AC-7, AC-9.**
- [x] **T011** `backend` — Suppression réelle de l'essai, réponse en cours, 24 heures. **FR-13. AC-8.**
- [x] **T012** `backend` — (S) droits de chaque action, inventaires de routes, journaux, question piégée jamais donnée au modèle. **FR-3, FR-20, FR-27 à FR-29. AC-13, AC-16, AC-17, AC-19.**

## Phase 4 — Interface du propriétaire

- [x] **T013** `frontend` — Brouillon : enregistrer, publier, abandonner, brouillon changé ailleurs, signalement dans la liste. **FR-5 à FR-8. AC-1, AC-3, AC-5, AC-6.**
- [x] **T014** `frontend` — Questions suggérées dans le formulaire et l'aperçu. **FR-17. AC-12.**
- [x] **T015** `frontend` — Versions : liste, lecture seule, supprimer, revenir. **FR-15, FR-16. AC-10, AC-11.**
- [x] **T016** `frontend` — Essai. **FR-11 à FR-13. AC-7.**
- [x] **T017** `frontend` — Dupliquer. **FR-22. AC-14, AC-15.**

## Phase 5 — Pour tous

- [x] **T018** `frontend` — Questions suggérées au début d'une conversation ; un clic remplit le champ. **FR-18 à FR-20. AC-12, AC-13.**

## Phase 6 — Clôture

- [x] **T019** — Documentation : architecture, ADR-0024, notes des ADR et specs touchés, `docs/backend`, `docs/frontend`.
- [x] **T020** — Parcours dans le navigateur (clavier, 360 px, deux thèmes), `review.md`. **FR-30. AC-20.**

## Journal

- **2026-12-29** : le modèle par défaut n'est contrôlé qu'à la publication, même inchangé. Un agent dont le modèle a été retiré par un administrateur ne peut donc plus être publié avant d'en changer (FR-8).
- **2026-12-29** : « Publier » et « Essayer » enregistrent d'abord ce qui est saisi. L'essai répond donc avec ce qui est à l'écran.
- **2026-12-29** : trouvé au passage, et corrigé dans les tests seulement : 17 routes de la 028 manquaient dans l'inventaire de la base, et trois permissions (014, 017, 024) dans `test_organizations.py`.
- **2026-12-29** : le parcours au navigateur a montré un focus perdu après la suppression d'une version, sur téléphone, et un ancien message relu au retour des versions : corrigés.
