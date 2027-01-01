# Revue : spec 022 — Envoyer le résultat d'un workflow vers Google Docs ou Sheets

2026-12-26 · commit relu `c37e1b9` (branche `feat/022-envoyer-vers-google`, diff relu `1be0429..HEAD`) · **Tests lancés** : ceux de chaque tâche, verts d'après le Journal de `tasks.md`. Cinq gardes de sécurité ont été vues rouges : sceau, formule, confidentialité, droits Drive et titre journalisé. Une garde de plus est notée dans le Journal : `exportFileUrl` (T021), et un contrôle de `parents` (T016).

Relancés pendant la revue :
- **Interface** : `ExportDialog`, `WorkflowResult`, `useExportAuthorization`, `MyDrivePanel`, `OrganizationSettings` et `App` (vitest, 6 fichiers, **105 tests verts**).
- **Serveur, sans base** : `test_seal.py`, `test_export_content.py`, `test_result_export_schemas.py` et `services/test_export_client.py` (**40 tests verts**).

Les tests qui demandent une base n'ont pas pu être relancés : Docker était arrêté pendant la revue. Leurs résultats sont ceux du Journal.

**Check complet : à la vérification finale** (règle du 2026-12-26). · **Verdict : APPROUVÉ**

Statut de la spec : `review`, pas `done`. Le code ne demande aucune correction bloquante. La spec passe en `done` quand le `check.ps1` final est vert, comme la 021. AC-16 (vrai Google) a été mis de côté par l'utilisateur et ne conditionne pas la clôture (Q9). En revanche, le point I1 doit être vérifié lors de cet essai.

## Critères d'acceptation

Bilan : 15 ✅, 0 ⚠️, 0 ❌, 1 non lancé (AC-16, hors clôture).

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `api/test_result_exports.py::test_document_created_once_after_confirmation` ; `ExportDialog.test.tsx` « dit le type, le titre… », « fermer sans envoyer n'envoie rien » | ✅ | Le contrôle n'appelle pas Google. On obtient un seul Doc, avec le titre gardé, `<h1>`, `<li>` et `<table>`, sur le compte de Carole. Le lien est refait depuis l'identifiant |
| AC-2 | `test_result_exports.py::test_spreadsheet_one_tab_per_table` ; `test_export_content.py::test_one_tab_per_table` (avec un bloc graphique), `::test_numbers_stay_numbers` ; `WorkflowResult.test.tsx` « Docs toujours ; Sheets seulement avec un tableau… » | ✅ | Deux onglets dans l'ordre, avec leur en-tête. `1 200` devient `numberValue` et `=1+1` reste du texte. Sans tableau : 422 `result_has_no_table`, sans appel à Google |
| AC-3 | (S) `api/test_result_export_google_calls.py::test_only_creations_with_drive_file`, `::test_a_refusal_asks_nothing_of_google` | ✅ | Toute écriture est un `POST` de création, sans identifiant de fichier et avec un jeton `drive.file` seulement. Les métadonnées du Doc se limitent à `{name, mimeType}`, et le corps du Sheet à `{properties.title, sheets}`. La seule lecture est le `files.get` en lecture seule du document cité. Aucune révocation. Portée demandée : identité et `drive.file` |
| AC-4 | `test_result_exports.py::test_one_file_per_confirmation` ; `services/test_result_exports.py` (étape 9) | ✅ | Deux requêtes simultanées donnent 201 et 409. Une confirmation rejouée donne 409 sans appel. Une nouvelle confirmation crée un nouveau fichier. Verrou consultatif et `ON CONFLICT (confirmation_id)` |
| AC-5 | (S) `test_export_content.py::test_document_shape`, `::test_nothing_from_the_result_is_html`, `::test_no_formula_ever` (5 cas) | ✅ | Tout est du texte échappé, un lien s'écrit « libellé (adresse) » et une image devient son texte alternatif. Il n'y a jamais de `formulaValue`. Dans un Sheet, la mention « incomplet » est une note (voir m2) |
| AC-6 | (S) `test_export_content.py::test_sources_section` ; `services/test_result_exports.py::test_source_titles_come_from_the_database` ; `ExportDialog.test.tsx` « sources : retirées si la case est décochée » | ✅ | Les titres viennent de la base, jamais de la page. Sans sources, ni numéro ni section |
| AC-7 | (S) `api/test_result_export_rights.py::test_a_lost_right_refuses_with_one_general_message` ; `services/test_result_exports.py::test_checks_in_the_order_of_the_plan` | ✅ | Cinq cas : base perdue, document refusé, vérification en échec, vérification lente, connexion Drive retirée. Ils donnent la même réponse, mot pour mot, sans nom et sans création (garde vue rouge) |
| AC-8 | (S) `test_result_export_rights.py::test_a_base_become_confidential_is_never_sent` (après le lancement, et pendant la vérification Drive) ; `WorkflowResult.test.tsx` « confidentiel : boutons visibles mais inactifs » ; `test_result_export_google_calls.py::test_a_refusal_asks_nothing_of_google` | ✅ | La confidentialité est relue juste avant l'appel (garde vue rouge). Comme le prévoit le plan P8, les boutons ne deviennent inactifs qu'après le premier clic (voir r1) |
| AC-9 | (S) `api/test_result_export_setting.py` (2 tests) ; `WorkflowResult.test.tsx` « rien … si l'organisation a coupé » ; `OrganizationSettings.test.tsx` ; `test_result_export_rights.py::test_her_authorization_follows_each_organization` | ✅ | Le réglage est permis par défaut et réservé à Propriétaire et Admin. Il est journalisé avec `{enabled}` seulement. Globex n'est pas touchée |
| AC-10 | (S) `test_result_export_rights.py::test_a_guest_may_not_send`, `::test_a_run_of_somebody_else_does_not_exist` ; `test_result_exports.py::test_check_says_why` | ✅ | Pour Dave : 403 `permission_denied`, journalisé `results:export`. Pour Alice, Bob et Gina, chacun avec son autorisation et le résultat scellé de Carole : même réponse qu'une exécution inexistante, au contrôle comme à l'envoi |
| AC-11 | (S) `api/test_drive_export_connection.py::test_full_path_…`, `::test_refusals_come_back_to_drive_export`, `::test_requests_of_one_purpose_never_serve_the_other` ; `services/test_drive_oauth.py::test_export_scope` ; `ExportDialog.test.tsx` « autorisation d'envoi … » (2 tests) ; `useExportAuthorization.test.ts` ; `App.test.tsx` | ✅ | Un autre compte ou une portée sans `drive.file` sont refusés, et le jeton est révoqué. L'envoi reprend avec le même titre. Une autorisation retirée chez Google propose « Autoriser Forge » |
| AC-12 | (S) `test_drive_export_connection.py::test_removing_one_leaves_the_other`, `::test_removal_when_google_cannot_be_reached` ; `services/test_drive_export_connections.py` ; `test_result_export_rights.py::test_her_authorization_follows_each_organization` ; `MyDrivePanel.test.tsx` | ✅ | Prouvé avec le faux Google, qui révoque jeton par jeton. Voir I1 pour le vrai Google |
| AC-13 | `test_result_exports.py::test_failures` ; `ExportDialog.test.tsx` (messages d'échec) ; parcours au navigateur (« peut-être créé ») | ✅ | Refus, panne réseau, 500 et délai dépassé : un seul appel à chaque fois, jamais de nouvel essai. Un jeton refusé rend l'autorisation « à renouveler » (voir m1 pour le 5xx) |
| AC-14 | (S) `api/test_result_export_logs.py::test_every_outcome_is_logged_without_content` | ✅ | Sept issues, chacune avec ses détails fermés. Titre, contenu, noms, identifiants et liens des fichiers, sceaux et jetons ne figurent dans aucun journal (DEBUG et SQL compris), aucune erreur et aucune table, lues sous tous les contextes. Globex ne voit rien (garde vue rouge) |
| AC-15 | `ExportDialog.test.tsx` (focus, `role="status"`, `role="alert"`, `aria-disabled`) ; parcours au navigateur à 1 280 et 360 px, clavier seul, thèmes clair et sombre (Journal T023, 29 captures) | ✅ | Le parcours a corrigé une perte de focus sur la case du réglage, avec un test vu rouge |
| AC-16 | `live/test_result_export_live.py` (`RUN_LIVE=1`, `RUN_EXPORT_TRIAL=1`) | non lancé | Mis de côté par l'utilisateur et sans effet sur la clôture (Q9). Le test est collecté et vu sauté. À compléter pour I1 |

## Constitution

Aucun écart.

- **III. Pas de vrai LLM** : aucun modèle n'intervient. L'essai réel exige `RUN_LIVE=1` **et** `RUN_EXPORT_TRIAL=1`, et il est sauté avant toute fixture.
- **IV et XII. Écriture externe sous validation humaine** : chaque envoi demande un clic sur « Envoyer » dans la confirmation, et il n'existe aucun « ne plus demander ». Le texte du résultat reste une donnée : HTML écrit par Forge seul, tout le reste échappé, liens en texte, aucune formule.
- **VI. Contrat API** : `schemas/result_exports.py`, `schemas/drive.py` et `WorkflowFinal.seal` sont repris à l'identique dans `lib/api.ts`. J'ai comparé `toWorkflowFinal`, `toCitedSource`, `toChartBlock` et `toWorkflowReading` champ par champ avec les schémas Pydantic : le résultat renvoyé est bien celui qui a été scellé (voir m5, sur le test qui manque).
- **IX. Sécurité** : `drive.file` seulement, et seulement des créations. Le sceau est un HMAC-SHA256, dont la clé est dérivée par HKDF avec un `info` propre et comparée en temps constant. Le sceau est lié à l'exécution, à la personne et à l'organisation. Les jetons sont chiffrés avec leur but (un chiffré de la 006 ne s'ouvre pas ici, ni l'inverse). Aucun secret dans le diff.
- **X. Isolation** : `result_exports` porte `organization_id`, avec RLS forcé (`app_org_isolation`) et les droits `forge_app` `SELECT, INSERT, UPDATE (outcome, finished_at)`. `drive_export_connections` est personnelle (RLS forcé sur `app_current_user()`). `forge_worker` n'a aucun droit sur ces tables. Tout cela est couvert par `test_isolation.py` (dont `test_worker_never_reaches_the_sendings`), `test_db_roles.py` et `test_migrations.py`.
- **XI. Permissions** : `results:export` (Propriétaire, Admin, Membre) et `results:manage_export` (Propriétaire, Admin). Aucun test de rôle dans le code. Les inventaires sont à jour : `test_route_protection.py` (dont `test_result_export_routes_declare_expected_permissions`), `test_permission_matrix.py` et `evaluations/test_surface.py`. Les sept nouveaux fichiers de tests (S) sont dans `SECURITY`.
- **Ordre du plan P3 et transactions** : vérifié dans le code (`services/result_exports.py:266-326`) et par `test_checks_in_the_order_of_the_plan`. Tous les refus précèdent toute création. La transaction de la requête est relâchée avant la vérification Drive en direct (`:311`). Les étapes 8 et 9 tiennent dans une transaction courte, validée avant l'appel (`:376-413`). L'issue est écrite ensuite (`:484-512`). Aucun appel à Google n'a lieu pendant une transaction.
- **Dépendances** : `markdown-it-py`, déjà présent par dépendance indirecte, est déclaré en direct, comme le justifie le plan.

## Problèmes

**Bloquant** : aucun.

**Important**

| N° | Où | Constat | Correction proposée |
|---|---|---|---|
| I1 | `services/drive_export_connections.py:204` (révocation), `services/drive_connections.py` (révocation de la 006) ; ADR-0018, décision 3 | **Risque non prouvé par les tests.** L'autorisation d'envoi et la connexion Drive utilisent le **même client OAuth**. Chez Google, une révocation (`oauth2.googleapis.com/revoke`) retire en général tout l'accord donné à ce client par cette personne, et pas seulement le jeton présenté. Si c'est le cas, retirer l'autorisation d'envoi couperait aussi la connexion Drive, et l'inverse aussi : FR-19 et AC-12 ne tiendraient pas avec le vrai Google. Il en irait de même pour un refus à l'échange (`partial`, `wrong_account`), qui révoque ce qui vient d'être reçu. Le faux Google révoque jeton par jeton, donc les tests ne peuvent pas le voir. L'essai réel ne le contrôle pas non plus | Ajouter une étape à `live/test_result_export_live.py`, à lancer avec l'essai AC-16 quand l'utilisateur donnera son accord : connexion Drive active, retrait de l'autorisation d'envoi, puis vérifier que la connexion Drive lit encore un fichier (et l'inverse). Si la révocation est globale, rouvrir l'ADR-0018 avant la mise en service. Deux options : (a) un second client OAuth, qui demande une action dans la console Google et donc l'accord de l'utilisateur ; (b) ne pas révoquer chez Google quand l'autre accord existe, ce qui suppose de modifier FR-20 |

**Mineur**

| N° | Où | Constat | Correction proposée |
|---|---|---|---|
| m1 | `backend/app/drive/export.py:182` ; `frontend/src/lib/errors.ts:201` | Une réponse 5xx est classée `unreachable`, avec le message « aucun fichier n'a été créé ». Or la requête est arrivée chez Google, et un 500 ou un 503 peut suivre une création. FR-24 demande de dire « peut-être créé » quand Forge ne sait pas. Comme rien n'est réessayé automatiquement (Q8), le risque se limite à un doublon dans le Drive de la personne | Classer 5xx en `uncertain`, en gardant `unreachable` pour « rien n'est parti ». Adapter `test_failures` (cas `server_error`) et `docs/backend/drive.md` |
| m2 | `backend/app/services/export_content.py:133` ; `spec.md` FR-11 | Dans un Sheet, « Résultat incomplet » est une note sur la cellule A1, que l'on ne voit qu'au survol. FR-11 demande la mention « en tête du fichier ». L'écart est expliqué dans le Journal (T006-T007, écart 3), mais la spec n'a pas été mise à jour (règle 4 du workflow) | Soit écrire la précision dans FR-11 (« pour un Sheet : une note sur la première cellule »), soit l'écrire en texte dans le titre du premier onglet (« Tableau 1 (incomplet) ») |
| m3 | `docs/architecture.md:69-78` (arborescence), `:126-191` (table des routes), `:313` (événement `final`) | `architecture.md` n'a qu'un paragraphe sur la 022 (`:415`). Il manque les sept routes dans la table des routes (`/workflow-runs/{run_id}/exports`, `/exports/check`, `/organization/result-export` et les quatre routes `/drive/export-*`), la migration `0018`, les nouveaux modules (`core/seal.py`, `drive/export.py`, `services/result_exports.py`, `services/export_content.py`, `services/drive_export_connections.py`) et le champ `seal` de `WorkflowFinal` dans le protocole SSE | Compléter ces trois endroits (tâche de documentation, à faire avec T024) |
| m4 | `frontend/src/features/workflows/useExport.ts:70` ; `backend/app/services/result_exports.py:260-263` | La confirmation compte `final.citations.length`, alors que le journal compte les numéros distincts (`len({cited.n})`). Si deux passages portent le même numéro, la confirmation et le journal donnent des nombres différents | `new Set(final.citations.map((c) => c.n)).size` |
| m5 | `frontend/src/lib/api.ts:2299-2323` ; `api.test.ts:1866` | Tout l'envoi suppose que le résultat reconstruit par `toWorkflowFinal` donne le même JSON canonique que celui que le serveur a scellé. La relecture montre que c'est le cas. Pourtant, aucun test ne le prouve : le test de l'interface vérifie avec `toMatchObject` (un sous-ensemble), et ceux du serveur construisent le JSON eux-mêmes. Un futur champ de `WorkflowFinal` ou de `AnswerBlock` oublié dans le miroir rendrait tout envoi `result_not_recognized`, sans qu'aucun test échoue | Dans `api.test.ts`, faire un test d'égalité stricte (`toEqual`) sur un `final` complet tel que le serveur l'écrit : bloc graphique `ready` avec `days`, source Drive avec `drive_path`, pages, `knowledge_base_name`, résultat incomplet. Ou bien une fixture JSON partagée, relue côté serveur par `check()` |
| m6 | `backend/app/services/result_exports.py:325` ; `backend/app/drive/export.py:151-166` | Si une exception imprévue survient après l'insertion de la ligne, la ligne reste sans issue et sans entrée au journal, la page reçoit un 500, et le résultat reste bloqué 2 minutes. C'est le cas par exemple de `httpx.DecodingError`, qui n'est ni une `TransportError` ni une `TimeoutException`, ou d'un défaut du code | Entourer `_create` d'un `except Exception` qui écrit l'issue `uncertain` et l'entrée `error` avant de relancer l'exception |

**Remarques** (aucune correction requise)

- **r1** (`WorkflowResult.tsx:196`, `useExport.ts:101`) : un résultat confidentiel ne montre ses boutons inactifs qu'après le premier clic, parce que le contrôle a lieu à l'ouverture de la confirmation (plan P8). Rien ne sort pour autant. On pourrait appeler `exports/check` dès l'affichage, ce qui ne coûte rien et n'appelle pas Google.
- **r2** : `drive:manage_own` permet à un Invité de donner son autorisation d'envoi, alors qu'il ne peut rien envoyer. C'est un écart accepté (Journal T008-T010, écart 3), et l'interface ne le lui propose pas.
- **r3** : un sceau n'expire pas. Il ne vaut que pour une exécution, une personne et une organisation, et toutes les vérifications sont refaites à l'envoi. Changer `DRIVE_TOKEN_ENCRYPTION_KEY` invalide tous les sceaux en cours (`result_not_recognized`, avec le message « Relancez le workflow »). C'est acceptable.
- **r4** : `tasks.md`, T024 (clôture) n'est pas cochée. C'est normal : cette revue en est l'étape « relecture ».

## Recommandations

1. **I1 en priorité**, avec l'essai réel AC-16, quand l'utilisateur donnera son accord. C'est le seul point où le faux Google peut différer du vrai sur une exigence de sécurité (FR-19). Sans cet essai, la mise en service de l'envoi reste à risque pour la connexion Drive.
2. Corriger m1, m4 et m6 (changements rapides avec test) et m5 (un test). Mettre à jour la spec pour m2 et `architecture.md` pour m3 avec T024.
3. **Vérification finale** : `check.ps1` complet une seule fois, quand toutes les specs prévues sont finies, puis fusion dans `main` (CLAUDE.md, « Quand tester quoi »). Ensuite, passer le statut de la spec à `done`.

### Tâches correctives

Aucune n'est bloquante. À ajouter à `tasks.md` si l'utilisateur les accepte :

- **T025** `backend` : classer 5xx en `uncertain` (m1) et écrire l'issue en cas d'exception imprévue (m6). Tests : `test_failures`, `services/test_export_client.py`.
- **T026** `frontend` : compter les numéros de sources distincts (m4), et test d'égalité stricte du `final` renvoyé (m5). Tests : `api.test.ts`, `ExportDialog.test.tsx`.
- **T027** `docs` : FR-11 pour le Sheet (m2), et `architecture.md` (m3 : routes, arborescence, `seal` dans le protocole SSE).
- **T028** `backend`, à lancer avec AC-16 et l'accord de l'utilisateur : étape « retirer l'une ne coupe pas l'autre chez Google » dans `live/test_result_export_live.py` (I1).

## Suites de la revue (2026-12-26, T025 à T028)

| N° | Suite | Preuve |
|---|---|---|
| I1 | **À vérifier avec le vrai Google.** Ce qui peut se vérifier sans Google est fait. (a) Aucun `include_granted_scopes` : chaque but demande son propre accord (`test_drive_oauth.py::test_no_incremental_authorization`). (b) Si Google révoque tout l'accord du client, l'autre accord se dégrade proprement : au premier usage, il passe « à renouveler », la personne est invitée à le redonner, puis il fonctionne à nouveau. Ni page d'erreur ni échec silencieux (`test_drive_export_connection.py::test_a_global_revocation_asks_for_the_other_again`, faux Google en révocation globale). (c) L'étape « retirer l'une ne coupe pas l'autre » est ajoutée à l'essai réel (`live/test_result_export_live.py::test_removing_one_leaves_the_other_at_google`), jamais lancée sans accord. (d) Le risque est écrit dans l'ADR-0018, « Conséquences ». Si l'essai montre une révocation globale, FR-19 ne tient pas : l'ADR-0018 est à rouvrir avant la mise en service | T028 |
| m1 | Un 5xx est classé `uncertain`. `unreachable` est gardé pour « rien n'est parti » | T025 |
| m2 | Le premier onglet devient « Tableau 1 (incomplet) », avec la note gardée sur A1. FR-11 est précisé | T027 |
| m3 | `architecture.md` est complété : arborescence, migration 0018, sept routes, `seal` du `final` | T027 |
| m4 | La confirmation compte les numéros distincts | T026 |
| m5 | `workflowFinal.case.json` est lu par pytest et vitest, avec une égalité stricte | T026 |
| m6 | Une exception imprévue écrit `uncertain` et l'entrée `error`, puis répond 503 `export_uncertain` | T025 |

## Correctif du 2027-01-01

Deux envois réels vers Google Sheets refusés le 2026-12-30, alors que Google Docs passait : le Sheet se crée désormais par Drive ([ADR-0045](../../docs/adr/0045-un-tableur-google-cree-par-drive.md)). Preuves : `services/test_export_client.py`, `test_export_content.py`, `api/test_result_exports.py`. Conversion par le vrai Google : non essayée.

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
