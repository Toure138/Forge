# Tâches : spec 022 — Envoyer le résultat d'un workflow vers Google Docs ou Sheets

**État** : T001 à T022 faites (T022 : écrite, jamais lancée ; l'essai réel attend l'accord de l'utilisateur) ; restent T023 et T024. 24 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0018](../../docs/adr/0018-envoi-vers-google-fichiers-crees-par-forge.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Cinq, toutes de sécurité.
- **Interdits** : un appel à Google pendant une transaction ; un texte du résultat, un titre, un identifiant ou un lien de fichier, un nom de document ou un jeton dans un journal ou une erreur ; `dangerouslySetInnerHTML` ; une `formulaValue`. Aucun test `live` sans accord de l'utilisateur.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_permission_matrix.py`, `test_route_protection.py` et `test_surface.py` parmi ses tests.
- **Branche** : `feat/022-envoyer-vers-google`, partie de `feat/021-decrire-son-besoin`.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0018_result_export` et tables.
  - **Tests** — `tests/db/test_isolation.py` (`result_exports` isolée par organisation) ; `test_db_roles.py` (droits de `forge_app` sur les deux tables, aucun pour `forge_worker`) ; `tests/db/test_migrations.py` (montée et descente).
  - **Fichiers** — `migrations/versions/0018_result_export.py`, `app/db/tables.py`.
  - **FR-6, FR-14, FR-19. AC-4, AC-9, AC-12.**
- [x] **T002** `backend` — Permissions `results:export` et `results:manage_export`.
  - **Tests** — `test_permission_matrix.py`, `test_authz.py` (Invité sans aucune des deux, Membre sans la seconde).
  - **Fichiers** — `app/core/authz.py`.
  - **FR-14, FR-15. AC-9, AC-10.**
- [x] **T003** `backend` — Le contrat, des deux côtés.
  - **Tests** — `tests/test_result_export_schemas.py` (titre vide, blancs seuls, 200 et 201 signes, champ en trop, type inconnu) ; `lib/api.test.ts` « envoi : requête et réponse ».
  - **Fichiers** — `schemas/result_exports.py`, `schemas/drive.py`, `schemas/workflows.py` (`seal`), `schemas/organizations.py`, `schemas/audit.py`, `lib/api.ts`, `lib/errors.ts`.
  - **Attentes changées, acceptées** — `test_model_schemas.py` (actions du journal), `audit/AuditLogPanel.test.tsx` (libellés).
  - **FR-3, FR-25. AC-1, AC-14.**
- [x] **T004** `docs` — ADR-0018 accepté, `architecture.md` (flux, tables, feuille de route), `conventions.md` (règle d'envoi), `backend/regles.md`.
  - **Preuve** — relecture ; pas de test.

**Fin de phase 1** — commit et push.

## Phase 2 — Le sceau et le contenu

- [x] **T005** `backend` — Le sceau du résultat.
  - **Tests** — (S) `tests/test_seal.py` (même résultat : valide ; un caractère changé, autre exécution, autre personne, autre organisation : refusé ; clé absente : pas de sceau) ; `tests/api/test_workflow_runs.py::test_final_is_sealed`.
  - **Fichiers** — `app/core/seal.py`, `api/workflow_streams.py`.
  - **Garde** — `check` qui rend toujours vrai.
  - **FR-12, H1. AC-7.**
- [x] **T006** `backend` — Le Doc écrit par Forge.
  - **Tests** — (S) `tests/test_export_content.py` : `::test_document_shape` (titres, listes, tableau, code, formule, schéma, graphique en tableau, mention « incomplet ») ; `::test_nothing_from_the_result_is_html` (balises, `<script>`, image, lien actif : tout en texte échappé, lien « libellé (adresse) ») ; `::test_sources_section` (avec et sans).
  - **Fichiers** — `app/services/export_content.py`, `pyproject.toml` (`markdown-it-py` en direct).
  - **FR-7 à FR-11. AC-5, AC-6.**
- [x] **T007** `backend` — Le Sheet écrit par Forge.
  - **Tests** — (S) `test_export_content.py::test_one_tab_per_table`, `::test_numbers_stay_numbers`, `::test_no_formula_ever` (`=HYPERLINK`, `+`, `-`, `@` : `stringValue`) ; `::test_too_large`.
  - **Fichiers** — `app/services/export_content.py`.
  - **Garde** — un texte qui commence par `=` passé en `formulaValue`.
  - **FR-7, FR-10. AC-2, AC-5.**

**Fin de phase 2** — commit et push.

## Phase 3 — L'autorisation d'envoi

- [x] **T008** `backend` — OAuth : le but de la demande et la portée `drive.file`.
  - **Tests** — `tests/services/test_drive_oauth.py::test_export_scope` (portée demandée ; portée accordée sans `drive.file` refusée et révoquée ; autre compte refusé) ; tests existants de la 006 inchangés.
  - **Fichiers** — `app/drive/oauth.py`, `app/services/drive_connections.py` (`purpose` dans la demande en cours).
  - **FR-17, FR-18. AC-11.**
- [x] **T009** `backend` — Le service de l'autorisation d'envoi.
  - **Tests** — `tests/services/test_drive_export_connections.py` (remplacer, lire, retirer avec révocation, marquer à renouveler ; chiffré de la 006 refusé ici et inversement).
  - **Fichiers** — `app/services/drive_export_connections.py`, `app/drive/tokens.py` (but dans la charge chiffrée).
  - **FR-19, FR-20, FR-22, FR-26. AC-12.**
- [x] **T010** `backend` — Les routes de l'autorisation d'envoi et l'aiguillage du retour.
  - **Tests** — (S) `tests/api/test_drive_export_connection.py` (parcours complet avec le faux Google ; retour aiguillé vers `?drive_export=` ; connexion Drive intacte quand on retire l'autre et inversement ; rien dans le journal d'organisation) ; inventaires de routes.
  - **Fichiers** — `app/api/routes/drive.py`.
  - **FR-17 à FR-22, FR-25. AC-11, AC-12.**

**Fin de phase 3** — commit et push.

## Phase 4 — L'envoi

- [x] **T011** `backend` — Le client Google d'envoi.
  - **Tests** — `tests/services/test_export_client.py` (Doc : envoi multipart converti ; Sheet : création avec valeurs ; issues `created`, `refused`, `unreachable`, `uncertain` ; hôte hors liste refusé ; lien vérifié) ; `tests/fakes/test_fake_drive.py` (le faux Google enregistre les créations).
  - **Fichiers** — `app/drive/export.py`, `app/drive/transport.py`, `tests/fakes/drive.py`.
  - **FR-4, FR-23, FR-24. AC-3, AC-13.**
- [x] **T012** `backend` — Le service d'envoi : contrôles dans l'ordre du plan.
  - **Tests** — `tests/services/test_result_exports.py` (chaque refus de P3, chacun sans appel à Google ; titres des sources lus en base).
  - **Fichiers** — `app/services/result_exports.py`.
  - **FR-5, FR-6, FR-9, FR-12, FR-13. AC-4, AC-6, AC-7, AC-8.**
- [x] **T013** `backend` — Les routes d'envoi et de contrôle.
  - **Tests** — `tests/api/test_result_exports.py` : `::test_document_created_once_after_confirmation`, `::test_spreadsheet_one_tab_per_table`, `::test_one_file_per_confirmation`, `::test_failures`, `::test_check_says_why` ; inventaires de routes.
  - **Fichiers** — `app/api/routes/workflow_runs.py`.
  - **FR-1 à FR-6, FR-23, FR-24. AC-1, AC-2, AC-4, AC-13.**
- [x] **T014** `backend` — Le réglage d'organisation.
  - **Tests** — (S) `tests/api/test_result_export_setting.py` (Admin coupe, Membre refusé, Globex non touchée, défaut permis, journal du changement).
  - **Fichiers** — `app/api/routes/organizations.py`, `app/services/organizations.py`.
  - **FR-14. AC-9.**

**Fin de phase 4** — commit et push.

## Phase 5 — Sécurité

- [x] **T015** `backend` — Droits et isolation de l'envoi.
  - **Tests** — (S) `tests/api/test_result_export_rights.py` : base perdue, document Drive refusé, vérification Drive en échec, base devenue confidentielle, Invité, Admin sur l'exécution de Carole, Globex : refus attendus, aucun appel de création, messages sans nom.
  - **Gardes** — confidentialité non relue ; droits Drive non relus.
  - **FR-12, FR-13, FR-15, FR-16. AC-7, AC-8, AC-10.**
- [x] **T016** `backend` — Ce que reçoit Google.
  - **Tests** — (S) `tests/api/test_result_export_google_calls.py` : pour tous les envois des tests, seulement des créations ; portée `drive.file` ; aucun partage, dossier, lecture ni suppression.
  - **FR-4, FR-17. AC-3.**
- [x] **T017** `backend` — Les journaux.
  - **Tests** — (S) `tests/api/test_result_export_logs.py` : textes reconnaissables (titre, contenu, noms de documents), identifiant et lien du fichier, jeton, sceau : absents des journaux (DEBUG compris), des erreurs et de toutes les tables ; entrée attendue pour chaque issue ; Acme invisible depuis Globex.
  - **Garde** — le titre ajouté aux détails de l'entrée.
  - **FR-25, FR-26. AC-14.**

**Fin de phase 5** — commit et push.

## Phase 6 — Interface et clôture

- [x] **T018** `frontend` — Les boutons sous le résultat.
  - **Tests** — `WorkflowResult.test.tsx` « envoi : Docs toujours, Sheets avec un tableau, rien pour un Invité ni si l'organisation a coupé, inactifs avec la raison si confidentiel ».
  - **Fichiers** — `features/workflows/WorkflowResult.tsx`, `useExport.ts`.
  - **FR-1, FR-13 à FR-15. AC-2, AC-8, AC-9, AC-10.**
- [x] **T019** `frontend` — La confirmation et le résultat de l'envoi.
  - **Tests** — `ExportDialog.test.tsx` (contenu de la confirmation, titre modifiable et borné, sources, fermer sans envoyer, un seul envoi par clic, lien affiché, messages d'échec dont « peut-être créé », annonces, focus).
  - **Fichiers** — `features/workflows/ExportDialog.tsx`.
  - **FR-2, FR-3, FR-5, FR-6, FR-9, FR-23, FR-24. AC-1, AC-6, AC-13, AC-15.**
- [x] **T020** `frontend` — Autoriser dans une fenêtre à part, puis reprendre.
  - **Tests** — `useExportAuthorization.test.ts` (fenêtre ouverte après le POST, reprise avec le même titre, fenêtre bloquée, délai) ; `App.test.tsx` « retour `drive_export` dans la fenêtre ouverte par Forge ».
  - **Fichiers** — `features/workflows/useExportAuthorization.ts`, `App.tsx`.
  - **FR-17, FR-22. AC-11.**
- [x] **T021** `frontend` — Retirer son autorisation, régler l'organisation.
  - **Tests** — `MyDrivePanel.test.tsx` « autorisation d'envoi : affichée, retirée, la connexion Drive reste » ; test du panneau de réglages de l'organisation « permettre l'envoi vers Google ».
  - **Fichiers** — `features/drive/MyDrivePanel.tsx`, panneau des réglages de l'organisation.
  - **FR-14, FR-19, FR-20. AC-9, AC-12.**
- [x] **T022** `backend` — L'outil de l'essai réel, sans le lancer.
  - **Tests** — `tests/live/test_result_export_live.py` (`RUN_LIVE=1`, `RUN_EXPORT_TRIAL=1`), jamais lancé sans accord ; `docs/commandes.md`.
  - **AC-16.**
- [ ] **T023** `docs` — Parcours au navigateur, faux Google : 1 280 et 360 px, clavier seul ; captures ; Journal.
  - **AC-15.**
- [ ] **T024** `docs` — Clôture : `tasks.md`, `architecture.md` (« fait (022) »), relecture `/spec-verify 022` sans `check.ps1`.

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T003, T013, T019 | AC-9 | T014, T018, T021 |
| AC-2 | T007, T013, T018 | AC-10 | T002, T015, T018 |
| AC-3 | T011, T016 | AC-11 | T008, T010, T020 |
| AC-4 | T001, T012, T013 | AC-12 | T009, T010, T021 |
| AC-5 | T006, T007 | AC-13 | T011, T013, T019 |
| AC-6 | T006, T012, T019 | AC-14 | T003, T017 |
| AC-7 | T005, T012, T015 | AC-15 | T019, T023 |
| AC-8 | T012, T015, T018 | AC-16 | T022 (accord) |

## Journal

### 2026-12-26 — T001 à T003 (fondations : migration, permissions, contrat)

- **T001** : `migrations/versions/0018_result_export.py`, `app/db/tables.py`. `drive_authorization_requests.purpose` (`read` par défaut, CHECK `read`/`export`) ; `drive_export_connections` (copie de `drive_connections` : personnelle, RLS forcé sur `user_id = app_current_user()`, statuts `connected`/`reconnect_required`, forge_app SELECT/INSERT/UPDATE/DELETE, rien pour forge_worker) ; `result_exports` (RLS forcé, `app_org_isolation`, forge_app SELECT, INSERT, UPDATE (`outcome`, `finished_at`), `confirmation_id` unique, issue toujours avec sa date) ; clé composite `(organization_id, run_id)` vers `workflow_runs` ON DELETE CASCADE, d'où `uq_workflow_runs_organization_id_id` ajoutée par 0018 ; `organizations.result_export_enabled` (défaut vrai ; forge_app avait déjà UPDATE sur toute la table depuis 0002, rien à accorder, vérifié par `test_0018_downgrade_and_upgrade`). Descente : tout est retiré, schéma identique après remontée.
- **T002** : `results:export` (Propriétaire, Admin, Membre) et `results:manage_export` (Propriétaire, Admin) dans `app/core/authz.py` et `schemas/common.py`.
- **T003** : `schemas/result_exports.py` (requête, réponses, réglage, codes d'erreur fermés), `schemas/drive.py` (`DriveExportConnection`), `WorkflowFinal.seal`, `ActiveOrganization.result_export_enabled` (rempli depuis `OrgContext`, lu avec l'appartenance), deux actions d'audit ; `lib/api.ts` (types, `seal` lu dans `final`, fonctions des routes du plan), `lib/errors.ts` (un message par code), `auditFormat.ts` (libellés, permissions, détails fermés d'un envoi).
- **Écarts au plan** : `OrganizationRead` n'existe pas, c'est `ActiveOrganization` ; la route du réglage est `/api/organization/result-export` (comme les autres routes de l'organisation active), plan corrigé. Le statut en base de l'autorisation d'envoi reste `connected` (comme la 006) ; l'API dit `active` (traduction au service, T009).
- **Tests** (base jetable) : `tests/db/test_isolation.py`, `test_db_roles.py`, `test_migrations.py` : 301 réussis, 2 échecs attendus (`test_worker_logs_in_with_the_env_password`, `test_test_database_is_postgres_with_forced_rls` exigent la base nommée `forge_test`). `test_authz.py`, `test_result_export_schemas.py` (nouveau), `test_model_schemas.py`, `test_workflow_schemas.py`, `test_drive_schemas.py`, `evaluations/test_surface.py`, `api/test_permission_matrix.py`, `api/test_route_protection.py`, `api/test_organizations.py`, `api/test_members.py` : 659 réussis. Interface : `lib/api.test.ts`, `lib/errors.test.ts`, `features/audit/*` : 298 réussis ; `OrganizationSettings.test.tsx` : 7 réussis. ruff, mypy, `tsc -b`, oxlint : verts. Rouges vus avant la migration (tables absentes) et avant les schémas (import).
- **Attentes changées** : `test_migrations.py` (inventaire des tables, `test_0012` : la colonne de 0018 part aussi, `test_0017` comparé à 0017), `test_db_roles.py` (droits de forge_app), `test_isolation.py` (`result_exports`, `drive_export_connections`, nouveau `test_worker_never_reaches_the_sendings`), `test_surface.py` (tables de la 022), `test_authz.py`, `test_organizations.py`, `test_members.py` (permissions par rôle, `result_export_enabled`), `test_model_schemas.py` (actions), `AuditLogPanel.test.tsx` (libellés), fixtures de l'interface (`test/fixtures.ts`, `test/workflowRun.ts`, `OrganizationSettings.test.tsx`).
- `test_permission_matrix.py` : inchangé ; ses lignes viendront avec les routes (T013, T014).

### 2026-12-26 — T005 à T007 (le sceau et le contenu)

- **T005** : `app/core/seal.py` : `SealKey.from_settings` (HKDF-SHA256 de la clé Fernet décodée, `info=b"forge/result-seal/v1"` ; clé absente ou invalide : `None`, rien n'est scellé ; représentation sans la clé), `seal(final, *, key, run_id, user_id, organization_id)` (HMAC-SHA256 du JSON canonique `sort_keys`, séparateurs compacts, de `{organization_id, result: WorkflowFinal sans seal, run_id, user_id}` ; forme `v1.` + base64url, 46 signes), `check(...)` (`hmac.compare_digest` sur les octets ; sceau absent : refus). `workflow_streams._finish` remplit `seal` en dernier (`_sealed`). Le résultat relu depuis le JSON reçu par la page garde le même sceau (`cost_usd` reste un flottant après l'aller-retour).
- **T006, T007** : `app/services/export_content.py` : `document_of(final, *, with_sources, sources)`, `spreadsheet_of(final)`, `counts_of(final, sources)`, `Source(n, title)`, `ResultTooLarge`, `without_sources` (règle de `withoutSources.ts`), `number_of`. Formules mises de côté avant Markdown avec `rag.zones` (la règle de l'écran), puis remises telles qu'écrites ; `markdown-it-py` (`commonmark`, tables et barré, `html=False`) déclaré en direct dans `pyproject.toml`. HTML écrit par Forge seul (titres h1 à h3, `p`, `strong`, `em`, `s`, listes, tableaux, `pre`/`code` en Courier New, citation, `hr`), tout texte échappé ; lien « libellé (adresse) », lien automatique écrit une fois ; image : son texte alternatif ; « Résultat incomplet » en tête ; section « Sources » avec les titres donnés par l'appelant, triés par numéro. Sheet : un onglet par tableau, « Tableau N », en-tête en gras et figé, grille à la taille du tableau ; « Résultat incomplet » en note de la première cellule ; jamais de `formulaValue`.
- **Écarts au plan** : (1) un graphique de la 027 est toujours tiré d'un tableau Markdown du texte (son bloc ne dit que la ligne de ce tableau, sans données) : ce tableau est déjà dans le Doc et dans le Sheet, une seule fois, à sa place ; les blocs typés ne sont donc pas relus, et « Markdown, puis graphiques » du plan se lit « dans l'ordre du texte ». (2) Nombres : `numberValue` seulement pour une colonne dont toutes les cellules remplies sont des nombres nus au format de la 026 (`tableSort.ts` : signe, groupes de trois avec un seul séparateur, partie décimale ; `1,234` ambigu exclu) ; en plus, comme la 027 : pas de zéro en tête (`007` reste un texte) et 15 chiffres au plus. Une colonne avec unité (`12 €`, `5 %`) reste du texte, pour ne pas perdre l'unité que l'écran montre. (3) « Incomplet » dans un Sheet : une note sur la première cellule, pour ne pas décaler l'en-tête du premier onglet. (4) `seal` et `check` prennent la clé en argument (`key=SealKey`), construite par `SealKey.from_settings`.
- **Gardes vues rouges** : `check` qui rend toujours vrai : `test_seal.py` 8 échecs (résultat changé, autre contexte, sceau absent ou étranger) ; restauré, empreinte vérifiée (`ff50b0ec…bf8eef` avant et après). Une cellule qui commence par `=` passée en `formulaValue` : `test_no_formula_ever` 2 échecs (`=HYPERLINK(…)`, `=1+1`) ; restauré, empreinte vérifiée (`be46fc44…70ec72`).
- **Tests** (base jetable) : `tests/api/test_workflow_runs.py` (16, dont `test_final_is_sealed`), `tests/test_seal.py` (13, nouveau, S), `tests/test_export_content.py` (11, nouveau, S), `test_result_export_schemas.py`, `test_run_parts.py` : 48 réussis. Rouges vus avant le code (modules absents ; `final.seal` nul). ruff, `mypy app` : verts. Les deux nouveaux fichiers rejoignent `SECURITY`.

### 2026-12-26 — T008 à T010 (l'autorisation d'envoi)

- **T008** : `app/drive/oauth.py` : `DRIVE_FILE_SCOPE`, `DRIVE_EXPORT_SCOPE`, `DrivePurpose` (`read`, `export`) ; `consent_url`, `exchange_code` et `refresh` prennent `purpose` (défaut `read` : la 006 inchangée) ; à l'échange, la portée du but est exigée (`partial` sinon, jeton révoqué), même `sub` exigé. `app/services/drive_connections.py` : `PendingAuthorization.purpose` ; `start_authorization` et `pending_authorization` portent le but (une demande d'un but ne sert pas l'autre) ; `consume_authorization` rend aussi le but de la ligne supprimée, même inutilisable, pour revenir sur le bon écran.
- **T009** : `app/drive/tokens.py` : `TokenCipher.encrypt/decrypt(..., purpose)` ; charge `{"u", "p": "export", "t"}` pour l'envoi, inchangée (`{"u", "t"}`) pour la 006, donc les lignes existantes s'ouvrent toujours ; un chiffré d'un but est refusé pour l'autre. `AccessTokens(..., purpose)` (renouvellement avec la portée du but). `app/services/drive_export_connections.py` : `read_mine`, `delete_mine`, `replace`, `mark_reconnect_required`, `view` (`connected` → `active`), classe `DriveExportConnections` (`complete`, `remove` avec révocation, `refresh_token`, `to_be_renewed`) ; construite au démarrage (`app.state.drive_export`, `DriveExportDep`) sur le client OAuth de la 006.
- **T010** : `app/api/routes/drive.py` : `GET`/`DELETE /drive/export-connection`, `POST /drive/export-authorizations` (204 + même cookie, CSRF), `GET /drive/export-authorize` (302) ; toutes `drive:manage_own` ; `/drive/callback` suit le but de la demande consommée : `?drive_export=<résultat>` (même liste fermée). Retrait : 503 `drive_unreachable` si Google n'a pas révoqué, retirée chez nous quand même. Rien au journal d'audit de l'organisation ; journal de sécurité de la plateforme : mêmes événements de refus que la 006 (`drive_wrong_account`, `drive_callback_rejected`, `drive_revocation_failed`), aucun nouvel événement.
- **Inventaires** : `test_route_protection.py` (`PERSONAL_DRIVE_ROUTES`, `UNSAFE_ROUTES_REVIEWED`), `evaluations/test_surface.py` (`ROUTES_ADDED_BY_022`). `test_permission_matrix.py` inchangé (routes personnelles). `api/test_drive_export_connection.py` rejoint `SECURITY`.
- **Écarts au plan** : (1) le test de T008 est dans `tests/services/test_drive_oauth.py` (`tests/drive/` n'existe pas) ; (2) aucun nouvel événement de sécurité pour l'autorisation d'envoi donnée ou retirée (la liste fermée de `security_log` reste celle de la 006) ; (3) avec `drive:manage_own`, une personne seulement Invitée peut donner l'autorisation d'envoi, mais ne peut rien envoyer (`results:export` à l'envoi, T012) ; l'interface ne le lui propose pas (T018).
- **Tests** (base jetable) : `api/test_drive_export_connection.py` (8, nouveau, S), `services/test_drive_export_connections.py` (3, nouveau), `services/test_drive_oauth.py` (10, dont `test_export_scope`), `services/test_drive_tokens.py` : 35 réussis. Tests de la 006 inchangés : `api/test_drive_audit.py`, `test_drive_connection.py`, `test_drive_documents.py`, `test_drive_folders.py`, `test_drive_intersection.py`, `test_drive_logs.py`, `test_drive_mounts.py`, `test_drive_privacy.py`, `test_hybrid_drive.py` : 225 réussis. `test_route_protection.py`, `test_permission_matrix.py`, `evaluations/test_surface.py`, `test_drive_schemas.py`, `test_security_log.py`, `test_single_model_path.py` : 448 réussis. ruff, mypy (`app`) : verts. Rouges vus : imports absents (T008, T009), routes absentes en 404 (T010), puis trois inventaires (routes nouvelles).

### 2026-12-26 — T018 à T021 (l'interface)

- **T018** : `WorkflowResult.tsx` reçoit l'organisation et le nom du workflow (`WorkflowRun` et `WorkflowScreen` passent `organization` au lieu de `orgId`). Sous les boutons de copie, « Envoyer vers Google Docs » et, si le texte lu par l'écran (`readAnswer`) contient un tableau, à n'importe quelle profondeur, « Envoyer vers Google Sheets ». Rien sans `results:export`, ni si `result_export_enabled` est faux, ni sans texte, ni sans sceau. `useExport.ts` : `open(kind)` appelle `checkResultExport` au clic (rien au montage, comme le dit le plan) ; `result_confidential` (du contrôle ou de l'envoi) laisse les boutons visibles avec `aria-disabled` et la raison en description ; `result_export_disabled` les retire et met le focus sur le message. Compteurs comme `counts_of` du serveur (titres, tableaux, `citations`).
- **T019** : `ExportDialog.tsx` : dialogue en ligne (`role="dialog"`, nommé par son titre, décrit par la phrase sur la place du fichier), titre proposé « nom du workflow – date » (200 signes, jamais vide : « Donnez un titre au fichier. », envoyé sans les blancs de bord), phrase des compteurs, « Inclure les sources » (Docs avec des sources, cochée), « Envoyer » (`aria-disabled` pendant l'envoi ; un seul envoi à la fois par une garde dans `useExport`, `confirmation_id` neuf par envoi), « Annuler » et Échap (rien n'est envoyé ; focus rendu au bouton qui l'a ouvert). Après l'envoi : une seule région `role="status"` (« Le fichier est créé dans votre Google Drive. »), le lien « Ouvrir dans Google Docs / Sheets » prend le focus. Échec : message de `lib/errors.ts` en `role="alert"`, titre gardé, aucun nouvel essai seul. Lien : `exportFileUrl` (`lib/drive.ts`) refait l'adresse sur `https://docs.google.com/{document|spreadsheets}/d/<id>/edit` depuis un identifiant validé et du type demandé, sinon aucun lien.
- **T020** : `useExportAuthorization.ts` : POST `startDriveExportAuthorization`, puis `window.open` de l'adresse fixe `DRIVE_EXPORT_AUTHORIZE_URL` ; relecture de `getDriveExportConnection` toutes les 2 s, 5 min au plus (150 lectures), puis `expired` ; une lecture en échec est retentée au tour suivant ; annuler ou quitter arrête tout. Sans autorisation (`check.authorized` faux), la confirmation le dit avant (FR-17) et « Envoyer » ouvre la fenêtre ; après `export_not_authorized` ou `export_reconnect_required`, le message et « Autoriser Forge ». Une fois l'autorisation lue, l'envoi repart avec le titre du moment et un nouveau `confirmation_id`. Fenêtre bloquée : lien « Ouvrir la page de Google » (adresse fixe, `rel="opener"` pour que la page de retour se ferme). `App.tsx` : `?drive_export=` dans une fenêtre ouverte par Forge (`window.opener`) : `connected` dit « … Vous pouvez fermer cette fenêtre. » et la ferme ; toute autre valeur dit que l'autorisation n'a pas été donnée, sans raison, et ne ferme pas. Hors d'une telle fenêtre, le paramètre est retiré de l'adresse.
- **T021** : `ExportAuthorizationRow.tsx` et `useDriveExportConnection.ts` dans « Mon Drive » : section « Envoi vers Google Docs et Sheets », « État : Non autorisé / Autorisé / À renouveler », compte Google en texte, « Retirer » demandé d'abord (`ConfirmDialog`), puis relu ; `drive_unreachable` est dit, l'autorisation relue (retirée chez nous quand même). La connexion Drive n'est ni relue ni touchée. `OrganizationSettings.tsx` : avec `results:manage_export`, case « Permettre l'envoi vers Google » (`setResultExport`, annonce, case remise et message en cas de refus, `onChanged` pour relire l'organisation).
- **Écarts au plan** : (1) la reprise après l'autorisation, avec le même titre, est prouvée de bout en bout dans `ExportDialog.test.tsx` (« autorisation d'envoi : … ») ; `useExportAuthorization.test.ts` prouve la fenêtre après le POST, la relecture, la fenêtre bloquée, le délai, l'arrêt. (2) Page de retour : seul `connected` ferme la fenêtre ; un refus y reste affiché, pour être lu. (3) Aucun message entre fenêtres (`postMessage`) : la page d'origine ne se fie qu'à sa relecture. (4) `docs/frontend/drive.md` et `regles.md` ne sont pas modifiés (hors de `frontend/`) : la règle des liens et de la fenêtre à part est dans `frontend/CLAUDE.md`, à reporter dans `docs/frontend/drive.md` à la clôture (T024).
- **Attentes changées, acceptées** : `App.test.tsx` (route `GET /api/drive/export-connection` dans le faux serveur), `MyDrivePanel.test.tsx` (même route dans `open` et « statut illisible » ; « adresse piégée » compte les lectures de la connexion Drive seulement).
- **Rouges vus** : avant le code, 48 échecs sur les six fichiers (composants et hook absents, route non simulée). Garde : `exportFileUrl` qui rend l'adresse reçue telle quelle : `ExportDialog.test.tsx` « sources … un Sheet n'en a pas » échoue (un lien apparaît) ; restauré, empreinte vérifiée (`56a616f49e710519…` avant et après).
- **Tests** : `WorkflowResult.test.tsx`, `ExportDialog.test.tsx` (nouveau), `useExportAuthorization.test.ts` (nouveau), `App.test.tsx`, `MyDrivePanel.test.tsx`, `OrganizationSettings.test.tsx`, plus `WorkflowRun.test.tsx` et `WorkflowScreen.test.tsx` (signature de `WorkflowRun`) : 8 fichiers, 141 réussis. `pnpm lint` (oxlint), `pnpm typecheck` (`tsc -b`) : verts.

### 2026-12-26 — T011 à T014 (l'envoi)

- **T011** : `app/drive/export.py` : `GoogleExport(http)` (`app.state.google_export`, sur le client de Drive limité aux hôtes de Google), `create_document(token, title, html)` (envoi `multipart` vers `/upload/drive/v3/files`, `mimeType` Doc, frontière tirée au hasard) et `create_spreadsheet(token, title, sheets)` (`POST /v4/spreadsheets`). Délai 20 s (par requête et pour l'ensemble). Issues `Exported` : `created` (lien construit depuis l'identifiant du Doc, ou `spreadsheetUrl`, puis vérifié : https, hôte `docs.google.com`, sans port ni identifiants), `refused` (4xx ; 401 : `token_refused`), `unreachable` (connexion impossible, hôte refusé par le transport, 5xx), `uncertain` (délai ou coupure après le départ, réponse 2xx sans lien valable). Jamais de nouvel essai. `GOOGLE_HOSTS` gagne `sheets.googleapis.com` ; `DriveOperation` gagne `files.create` et `spreadsheets.create` (événement `google_error` : opération, catégorie, statut, rien d'autre). Faux Google (`tests/fakes/drive.py`) : les deux créations acceptées avec `drive.file` (ou tout Drive), enregistrées dans `created` et dans `requests` comme écritures ; `fail(..., operation="files.create")` simule refus, panne et coupure ; `tests/fakes/google.py` gagne `DRIVE_FILE`.
- **T012** : `app/services/result_exports.py` : `send` dans l'ordre de P3 ; la transaction de la requête porte les étapes 2 à 7 (bases) et les refus y sont journalisés par `record_denial` ; elle est relâchée avant la vérification des documents cités (`DocumentAccess.passages` sur les bases de l'exécution, vérification Drive en direct comprise) ; titres des sources lus en base (`document_name` des passages) ; étapes 8 et 9 dans une transaction courte, sous un verrou consultatif par personne et organisation (`INSERT … ON CONFLICT (confirmation_id) DO NOTHING`), réglage et confidentialité relus là (un envoi confirmé est refusé si l'organisation a coupé entre-temps) ; jeton d'accès puis création hors transaction ; issue et entrée d'audit dans une transaction courte. `check_export` pour la route de contrôle. Audit `workflow_run.result_exported`, cible `workflow` (l'identifiant du workflow), détails fermés `kind`, `reason`, `sections`, `tables`, `sources`, `with_sources`.
- **T013** : `GET /api/workflow-runs/{run_id}/exports/check` (`ResultExportCheck`, aucun appel à Google) et `POST /api/workflow-runs/{run_id}/exports` (201 `ResultExportDone`), `results:export` seule (pas `workflows:use`).
- **T014** : `PUT /api/organization/result-export` (`results:manage_export`), `organizations.set_result_export`, entrée `organization.result_export_changed` avec `{enabled}` seulement ; réponse `ActiveOrganization` avec la nouvelle valeur.
- **Inventaires** : `test_route_protection.py` (`UNSAFE_ROUTES_REVIEWED`, nouveau `test_result_export_routes_declare_expected_permissions`), `evaluations/test_surface.py` (`ROUTES_ADDED_BY_022`), `test_permission_matrix.py` (deux lignes `RESULTS_022` : « Envoyer le résultat d'une de ses exécutions vers Google », essayée par la route de contrôle sur une exécution terminée de l'acteur ; « Permettre ou couper l'envoi vers Google » ; 29 lignes, 248 cas), `test_drive_transport.py` (liste des hôtes). `api/test_result_export_setting.py` rejoint `SECURITY`.
- **Écarts au plan** : (1) les tests de T011 sont dans `tests/services/test_export_client.py` (`tests/drive/` n'existe pas ; chemin corrigé ci-dessus). (2) Les tests du service (T012) passent par sa route, qui lui donne le faux Google, la clé du sceau et l'horloge de l'application ; ils vérifient l'ordre en partant d'une exécution où tout refuse, puis en corrigeant un point à la fois. (3) Statuts : `workflow_run_not_found` 404, `result_not_recognized`, `result_has_no_table`, `result_too_large` 422, `result_export_disabled` 403, refus de l'étape 6 à 9 409, et les trois issues de Google (`export_refused`, `export_unreachable`, `export_uncertain`) 503, comme le contrat (« 503, codes de P5 »). (4) Une exécution « terminée avec un résultat » : `completed` ou `failed` ; `empty` (rien trouvé) répond 404. (5) Les refus avant de trouver l'exécution (404) ne sont pas journalisés : elle n'existe pas pour la personne. (6) Un jeton refusé au renouvellement ou à la création (401) rend 409 `export_reconnect_required` et marque l'autorisation « à renouveler » ; l'issue en base est `refused`. Une autorisation retirée pendant l'envoi (`ConnectionGone`) rend 409 `export_not_authorized`. (7) Un envoi resté sans issue (processus arrêté) cesse de bloquer après 2 minutes.
- **Rouges vus** : `test_export_client.py` (module absent) ; `test_result_export_setting.py` (route absente) ; inventaires (`test_no_route_writes_the_catalog`, `test_evaluation_stays_out_of_the_platform` : routes nouvelles). Le faux Google et le service ont été écrits avant leurs tests : leurs tests ont été vus rouges par mutation. Sceau non vérifié (`_sealed` toujours vrai) : `test_checks_in_the_order_of_the_plan` en échec (403 au lieu de 422 `result_not_recognized`) ; une confirmation rejouée et l'envoi en cours non vérifiés : `test_one_file_per_confirmation` en échec ; restauré, empreinte vérifiée (`9731e4f64335eee8` avant et après).
- **Tests** (base jetable) : `services/test_export_client.py` (13, nouveau), `fakes/test_fake_drive.py` (39), `services/test_drive_transport.py`, `test_drive_log.py`, `test_drive_client.py` : 138 réussis ; `services/test_result_exports.py` (3, nouveau), `api/test_result_exports.py` (5, nouveau), `api/test_result_export_setting.py` (2, nouveau, S) : 10 réussis ; `test_permission_matrix.py`, `test_route_protection.py`, `evaluations/test_surface.py`, `test_single_model_path.py`, `test_run_parts.py` : 426 réussis ; `api/test_drive_export_connection.py`, `test_organizations.py`, `test_workflow_runs.py` : 49 réussis. ruff, `mypy app` : verts.

### 2026-12-26 — T015 à T017 (sécurité) et T022 (l'essai réel, écrit, jamais lancé)

- **T015** : `tests/api/test_result_export_rights.py` (S, 6 tests). Carole envoie un résultat qui cite un document déposé et un document Drive de « Contrats » (dossier branché par elle, connexion Drive, vérification en direct). (1) Base perdue, document Drive refusé par Google, vérification en échec (500), vérification trop lente (délai), connexion Drive retirée : chaque fois 409 `result_access_lost`, la même réponse mot pour mot, aucun nom (bases, documents, titre), aucun appel de création, entrée `denied` ; remis en ordre (horloge avancée de 6 minutes : les réponses franches de Google sont gardées 5 minutes, règle de la 006), le même résultat part. (2) Base devenue confidentielle après le lancement, ou **pendant** la vérification des documents cités (relue juste avant l'appel) : 409 `result_confidential`, contrôle « inactif » avec la raison, aucun appel. (3) Dave, Invité, même pour sa propre exécution avec sa propre autorisation : 403 `permission_denied` (envoi, contrôle, exécution de Carole), journalisé `permission.denied` avec `results:export`. (4) Alice (Propriétaire), Bob (Admin) et Gina (Globex), chacun avec son autorisation, sur l'exécution de Carole avec son résultat scellé : réponse identique à celle d'une exécution inexistante, à l'envoi comme au contrôle ; aucune ligne `result_exports`. (5) AC-12 : Carole, aussi Membre de Globex qui a coupé l'envoi : depuis Globex, son exécution d'Acme n'existe pas et celle de Globex est refusée (403 `result_export_disabled`) ; depuis Acme, elle envoie.
- **T016** : `tests/api/test_result_export_google_calls.py` (S, 3 tests). L'autorisation d'envoi donnée par l'API, comme un navigateur (deux fois : après un jeton refusé, elle est redonnée), puis : Doc citant un document Drive, Sheet, refus avant Google, Google refuse, injoignable, muet, jeton refusé, dernier Doc. Portée demandée : identité et `drive.file`, rien d'autre ; chaque écriture reçue par le faux Google est une création (`POST` sur `/upload/drive/v3/files?uploadType=multipart&fields=id` ou `/v4/spreadsheets`, sans identifiant de fichier), faite avec un jeton de portée `drive.file` seule ; métadonnées du Doc : `name` et `mimeType` seuls (aucun dossier) ; corps du Sheet : `properties.title` et `sheets` seuls ; la seule lecture est le `files.get` du document cité, avec le jeton en lecture seule de la connexion Drive ; côté comptes Google, seulement des échanges et renouvellements de jetons, aucune révocation. Un refus de Forge (base confidentielle, Doc et Sheet) n'envoie rien du tout à Google, pas même un renouvellement. `tests/fakes/google.py` gagne `issued_info(token)` (portées d'un jeton, même révoqué).
- **T017** : `tests/api/test_result_export_logs.py` (S, 1 test). Mots inventés pour le titre, le contenu, une cellule, le document déposé et le document Drive ; sept envois (Doc et Sheet créés, refusé par Google, injoignable, muet, base confidentielle, document Drive refusé) : sept entrées `workflow_run.result_exported`, exactement les détails fermés de P7, par Carole, cible le workflow ; visibles d'Alice par `GET /api/organization/audit`, aucune depuis Globex. Ni ces mots, ni les identifiants et liens des deux fichiers créés, ni les sceaux, ni un jeton émis par le faux Google : dans aucun journal (DEBUG, SQLAlchemy compris), aucune erreur renvoyée, ni le journal d'audit ; puis chaque ligne de chaque table, lue sous tous les contextes (rien de manqué) : les noms des documents ne sont que là où ils ont été indexés (`documents`, `chunks`, et `drive_items` pour le fichier Drive), le reste nulle part ; `result_exports` a cinq lignes (les deux refus de Forge n'en écrivent pas).
- **T022** : `tests/live/test_result_export_live.py` : marqueur `live` et `RUN_EXPORT_TRIAL=1` (vérifié avant toute fixture), guidé (`-s`), sauté sans `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` ni `LIVE_DRIVE_ACCOUNT_A`. Il reprend le relais local et le port du test réel de Drive (`LIVE_DRIVE_RELAY_PORT`) : connexion à Forge, autorisation d'envoi (portée vérifiée), un envoi vers Docs et un vers Sheets (201, lien vérifié), chaque fichier ouvert par la personne au travers du relais, puis l'autorisation retirée ; clé de chiffrement tirée pour l'essai ; les deux fichiers restent dans le Drive du compte de test. `docs/commandes.md` : la commande et une section « Essai réel de l'envoi vers Google » (accord de l'utilisateur, compte de test). **Jamais lancé** (l'utilisateur a mis de côté tout essai réel avec Google) : seulement collecté, et vu sauté sans les variables, et avec `RUN_LIVE=1` seul. `tests/api/result_exports.py` : `final(..., key=)` pour sceller avec la clé de l'essai.
- **Partagé** : `tests/api/result_exports.py::drive_document` (un fichier du faux Drive dans le dossier branché, indexé comme le laisse le worker, avec ses passages).
- **Gardes vues rouges** (empreinte de `app/services/result_exports.py` : `9731e4f64335eee8…f25c` avant, et après chaque restauration) : (1) confidentialité non relue (`_confidential` rend toujours faux) : les deux cas de `test_a_base_become_confidential_is_never_sent` en échec ; seulement la relecture juste avant l'appel retirée (`block = None` dans `_start`) : le cas « pendant la vérification » en échec ; (2) droits Drive non relus (un refus ou un doute sur les documents cités ignoré, `titles = {}`) : `test_a_lost_right_refuses_with_one_general_message` en échec (201 au lieu de 409) ; (3) le titre ajouté aux détails de l'entrée : `test_every_outcome_is_logged_without_content` en échec. Hors gardes nommées, une mutation de contrôle de T016 (un dossier `parents` dans les métadonnées du Doc, `app/drive/export.py`) : en échec ; restauré, empreinte vérifiée (`f4a2002af1361205…48fd`).
- **Aucun défaut trouvé** dans le code des phases 1 à 4 ; aucun écart à la spec ni au plan. Précision : un document Drive autorisé reste accepté 5 minutes après un retrait de partage (cache des réponses franches de la 006, `DRIVE_ACCESS_CACHE_SECONDS`), comme pour toute lecture ; les tests avancent l'horloge.
- **Tests** (base jetable) : `test_result_export_rights.py` (6), `test_result_export_google_calls.py` (3), `test_result_export_logs.py` (1), plus `api/test_result_exports.py` (5), `services/test_result_exports.py` (3), `api/test_result_export_setting.py` (2), `fakes/test_fake_drive.py` (39) et `test_run_parts.py` (5) : 64 réussis, `test_result_export_live.py` sauté. ruff (format et check), `mypy app`, et mypy sur les nouveaux fichiers de tests : verts. Les trois nouveaux fichiers (S) rejoignent `SECURITY`.
