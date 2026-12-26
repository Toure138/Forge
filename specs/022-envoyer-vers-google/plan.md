# Plan technique : spec 022 — Envoyer le résultat d'un workflow vers Google Docs ou Sheets

> Écrit le 2026-12-26 par l'agent, recommandations acceptées d'avance par l'utilisateur. ADR : [ADR-0018](../../docs/adr/0018-envoi-vers-google-fichiers-crees-par-forge.md).

## Résumé de l'approche

Forge scelle le résultat final d'une exécution (HMAC) au moment où il l'envoie au navigateur. Pour envoyer, le navigateur renvoie ce résultat scellé avec le type de fichier, le titre et le choix des sources. Le serveur vérifie le sceau, l'exécution, le réglage de l'organisation, la confidentialité et les droits, puis crée le fichier avec une autorisation Google limitée aux fichiers créés par Forge (`drive.file`) : un HTML écrit par Forge et converti en Doc par Drive, ou un Sheet créé avec ses valeurs. Aucun modèle d'IA, aucun texte conservé.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 022, décisions Q1 à Q9 |
| II. TDD | ✅ | Un test par AC, gardes de sécurité vues rouges |
| III. Pas de vrai LLM en test | ✅ | Aucun modèle ; faux Google pour tout, sauf AC-16 (live, accord) |
| IV. Agents déterministes | ✅ | Aucun agent |
| V. Un seul chemin vers le modèle | ✅ | Sans objet |
| VI. Contrat API | ✅ | `schemas/result_exports.py`, `schemas/drive.py`, `api.ts` dans la même tâche |
| VII. Simplicité | ✅ | Deux appels Google, pas de file d'attente, pas de reprise |
| VIII. Observabilité | ✅ | Journal d'audit sans texte ; événements `drive.log` fermés |
| IX. Sécurité | ✅ | `drive.file`, sceau, jetons chiffrés, aucun contenu journalisé |
| X. Isolation | ✅ | `result_exports` avec `organization_id` et RLS forcé ; exécution d'autrui = inexistante |
| XI. Aucune élévation | ✅ | Droits relus à l'envoi ; Invité exclu ; réglage réservé à Propriétaire et Admin |
| XII. Documents = données | ✅ | Le texte du résultat est échappé, jamais du HTML ; liens en texte ; aucune formule |

## Choix

### P1. Le sceau du résultat

- `app/core/seal.py` : `seal(payload, *, run_id, user_id, organization_id) -> str` et `check(...) -> bool` (`hmac.compare_digest`). Clé : HKDF-SHA256 de `DRIVE_TOKEN_ENCRYPTION_KEY`, `info=b"forge/result-seal/v1"` (bibliothèque `cryptography`, déjà là). Charge : JSON canonique (`sort_keys`, séparateurs compacts) de `WorkflowFinal` sans `seal`.
- `WorkflowFinal` gagne `seal: str | None` : `None` quand la clé manque (l'envoi est alors « indisponible », comme Drive). `workflow_streams.py` le remplit en dernier.
- Un sceau ne vaut que pour la personne et l'organisation : copié dans une autre session, il est refusé.

### P2. L'autorisation d'envoi

- `drive_authorization_requests` gagne `purpose text NOT NULL DEFAULT 'read'` (`read` ou `export`). `start_authorization` et `consume_authorization` le portent.
- `app/drive/oauth.py` : `DRIVE_FILE_SCOPE`, et `consent_url(..., purpose)` choisit `drive.readonly` ou `drive.file`. À l'échange, la portée accordée doit contenir celle du but (FR-4 de la 006 généralisé). Même `sub` exigé.
- `drive_export_connections` : copie de `drive_connections` (par personne, sans `organization_id`, mêmes colonnes, statut `active` ou `reconnect_required`). Le chiffré porte `{"u": user_id, "p": "export", "t": refresh_token}` : un chiffré de l'une ne se déchiffre pas dans l'autre.
- `app/services/drive_export_connections.py` : lire, supprimer (révocation chez Google), remplacer, marquer « à renouveler ». Pas de montages : rien d'autre ne suit cette autorisation.
- `/drive/callback` aiguille selon `purpose` : `export` revient sur `/?drive_export=<résultat>` (même liste fermée de résultats).

### P3. L'envoi

`app/services/result_exports.py`, appelé par `POST /api/workflow-runs/{run_id}/exports`, dans cet ordre, **chaque refus avant tout appel à Google** :

1. Rôle : permission `results:export` (Propriétaire, Admin, Membre).
2. Exécution : la mienne, dans cette organisation, terminée (`completed`, ou `failed` avec un résultat) ; sinon 404 `workflow_run_not_found`.
3. Sceau : sinon 422 `result_not_recognized`.
4. Réglage : `organizations.result_export_enabled`, sinon 403 `result_export_disabled`.
5. Sheets sans tableau : 422 `result_has_no_table`.
6. Confidentialité : une base de `knowledge_base_ids` de l'exécution au niveau `confidential` maintenant → 409 `result_confidential`.
7. Droits : chaque base de l'exécution encore lisible (`kb:read`), et chaque document cité encore admissible par `document_access` et `drive_access` (vérification en direct de la 006). Un refus ou un doute → 409 `result_access_lost`, message général.
8. Autorisation d'envoi : absente → 409 `export_not_authorized` ; à renouveler → 409 `export_reconnect_required`.
9. Un seul envoi à la fois : ligne `result_exports` insérée avec `confirmation_id` unique (UUID créé par la confirmation) ; une ligne non finie de moins de 2 minutes pour la même exécution et la même personne → 409 `result_export_in_progress`. Même `confirmation_id` rejoué → 409, sans appel.
10. Transaction validée et relâchée, puis appel à Google ; issue écrite dans une transaction courte.

Les titres des sources viennent de la base de données (droits relus), jamais du navigateur.

### P4. Le contenu

- `app/services/export_content.py` : lit le texte avec `markdown-it-py` (préréglage `commonmark`, tables activées, `html=False`), et les blocs typés de la 027.
  - **Doc** : HTML écrit par Forge seulement, chaque texte échappé (`html.escape`). Titres `h1`–`h3`, `p`, `strong`, `em`, `ul`/`ol`, `table`, `pre`/`code` en police à chasse fixe, formule `$…$` gardée telle quelle en texte, schéma Mermaid en `pre`, graphique en tableau de ses données. Lien : `libellé (adresse)` en texte. Image : son texte alternatif. Mention « Résultat incomplet » en tête si `incomplete`. Section « Sources » si demandée.
  - **Sheet** : un onglet par tableau (Markdown, puis graphiques, dans l'ordre du texte), titre « Tableau N » ; cellules `numberValue` si le texte est un nombre au format de la 026, sinon `stringValue`. Jamais `formulaValue`. Résultat incomplet : premier onglet « Tableau 1 (incomplet) » et note « Résultat incomplet » sur sa cellule A1 (revue m2).
  - Compteurs pour la confirmation et le journal : sections (titres), tableaux, sources.
- Bornes : 50 onglets, 5 000 lignes par onglet, 2 Mo de HTML ; au-delà, 422 `result_too_large` (un résultat de la 018 reste bien en dessous).

### P5. Le client Google

- `app/drive/export.py` : `create_document(token, title, html)` (`POST /upload/drive/v3/files?uploadType=multipart`, `mimeType: application/vnd.google-apps.document`) et `create_spreadsheet(token, title, sheets)` (`POST https://sheets.googleapis.com/v4/spreadsheets`). Lien rendu : `https://docs.google.com/document/d/{id}/edit` ou `spreadsheetUrl`, vérifié (`https`, hôte `docs.google.com`).
- `GOOGLE_HOSTS` gagne `sheets.googleapis.com`. Délai : 20 s.
- Issues : `created`, `refused` (4xx, dont 401 → autorisation à renouveler), `unreachable` (connexion impossible, réponse 5xx avant envoi), `uncertain` (délai ou coupure après l'envoi de la requête). Aucun nouvel essai.

### P6. Le réglage d'organisation

`organizations.result_export_enabled boolean NOT NULL DEFAULT true`. `PUT /api/organization/result-export` (`results:manage_export`, Propriétaire et Admin), journal `organization.result_export_changed` (détail `enabled`). `ActiveOrganization` gagne `result_export_enabled` (lu avec l'appartenance, dans `OrgContext`).

### P7. Le journal

Audit, cible `workflow` : `workflow_run.result_exported` (`success`, `denied`, `error`), détails fermés : `kind`, `reason` (code), `sections`, `tables`, `sources`, `with_sources`. Ni titre, ni contenu, ni identifiant ou lien de fichier, ni nom de document. L'autorisation d'envoi n'y figure pas (FR-25).

### P8. L'interface

- `WorkflowResult.tsx` : boutons « Envoyer vers Google Docs » et, si un tableau existe, « Envoyer vers Google Sheets ». Cachés pour un Invité et si l'organisation a coupé l'envoi ; inactifs avec la raison si `result_confidential` est connu (le serveur le dit à l'ouverture de la confirmation : `GET /api/workflow-runs/{run_id}/exports/check`, sans appel à Google).
- `ExportDialog.tsx` : type, titre modifiable (200 caractères), compteurs, case « Inclure les sources », phrase sur la place du fichier, bouton « Envoyer ». Après l'envoi : lien « Ouvrir dans Google Docs », annonce `role="status"`. Échec : message de la liste fermée, titre gardé.
- `useExportAuthorization.ts` : sans autorisation, ouvre `/api/drive/export-authorize` dans une fenêtre à part après le POST CSRF, interroge `GET /api/drive/export-connection` toutes les 2 secondes pendant 5 minutes au plus, puis relance l'envoi avec le même titre. Fenêtre bloquée : un lien pour l'ouvrir.
- `App` : au chargement avec `?drive_export=…` dans une fenêtre ouverte par Forge, affiche « Vous pouvez fermer cette fenêtre » et la ferme.
- `MyDrivePanel` : ligne « Envoi vers Google Docs et Sheets » avec « Retirer ». Réglages de l'organisation : case « Permettre l'envoi vers Google ».

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| GET | `/api/drive/export-connection` | — | `DriveExportConnection` | — |
| DELETE | `/api/drive/export-connection` | — | 204 | 503 `drive_unreachable` (retirée chez nous quand même) |
| POST | `/api/drive/export-authorizations` | — | 204 + cookie | 403, 503 `drive_unavailable` |
| GET | `/api/drive/export-authorize` | — | 302 Google | 400 |
| GET | `/api/workflow-runs/{run_id}/exports/check` | — | `ResultExportCheck` | 404 |
| POST | `/api/workflow-runs/{run_id}/exports` | `ResultExportRequest` | 201 `ResultExportDone` | 403, 404, 409, 422, 503 (codes de P3 et P5) |
| PUT | `/api/organization/result-export` | `ResultExportSetting` (`enabled`) | 200 `ActiveOrganization` | 403 |

- `ResultExportRequest` : `kind: "document" | "spreadsheet"`, `title` (1 à 200, sans blancs seuls), `with_sources: bool`, `confirmation_id: UUID`, `result: WorkflowFinal` (avec `seal`).
- `ResultExportDone` : `url`, `kind`.
- `ResultExportCheck` : `allowed: bool`, `reason: "result_confidential" | "result_export_disabled" | null`, `authorized: bool`.
- `DriveExportConnection` : `status: "none" | "active" | "reconnect_required"`, `google_email: str | None`.
- `WorkflowFinal.seal: str | None`.

## Applicabilité vérifiée

- **Rôles Postgres** : `forge_app` a `SELECT, INSERT, UPDATE, DELETE` sur `drive_connections` (0006) ; même chose pour `drive_export_connections`. `result_exports` : `SELECT, INSERT, UPDATE (finished_at, outcome)` et RLS forcé (`app_org_isolation`, comme `workflow_shares` en 0017). `organizations` : `forge_app` y écrit déjà (renommage, règles de modèles) ; la nouvelle colonne suit. `forge_worker` : aucun droit nouveau.
- **Listes fermées** : `action` d'audit n'a pas de contrainte en base ; `target_type` garde `workflow`. `purpose` et le statut de connexion ont leur `CHECK`.
- **Permissions** : `results:export` (Propriétaire, Admin, Membre), `results:manage_export` (Propriétaire, Admin) ; `drive:manage_own` sert aux routes de l'autorisation d'envoi. Les inventaires (`test_permission_matrix`, `test_route_protection`, `test_surface`, `test_db_roles`) changent en conséquence, et seulement eux.
- **Migration** : `0018_result_export`.

## Données et persistance

| Objet | Contenu | Jamais |
|---|---|---|
| `drive_authorization_requests.purpose` | `read` ou `export` | — |
| `drive_export_connections` | personne, `sub`, adresse Google, jeton chiffré, statut, dates | jeton en clair |
| `result_exports` | organisation, personne, exécution, `confirmation_id`, type, issue, début, fin | titre, contenu, identifiant ou lien du fichier |
| `organizations.result_export_enabled` | booléen | — |

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0018_result_export.py`, `app/db/tables.py` | créer, modifier | P2, P3, P6 |
| `app/core/authz.py` | modifier | permissions |
| `app/core/seal.py` | créer | P1 |
| `app/schemas/result_exports.py`, `schemas/drive.py`, `schemas/workflows.py`, `schemas/organizations.py` | créer, modifier | contrat |
| `app/drive/oauth.py`, `drive/transport.py`, `drive/export.py` | modifier, créer | P2, P5 |
| `app/services/drive_connections.py`, `services/drive_export_connections.py` | modifier, créer | P2 |
| `app/services/export_content.py`, `services/result_exports.py` | créer | P3, P4 |
| `app/api/routes/drive.py`, `routes/workflow_runs.py`, `routes/organizations.py`, `api/workflow_streams.py` | modifier | routes, sceau |
| `frontend/src/lib/api.ts` | modifier | contrat |
| `frontend/src/features/workflows/{WorkflowResult,ExportDialog,useExport,useExportAuthorization}.tsx/ts` | modifier, créer | P8 |
| `frontend/src/features/drive/MyDrivePanel.tsx`, réglages de l'organisation, `App.tsx` | modifier | P8 |
| `docs/architecture.md`, `docs/conventions.md`, `docs/backend/regles.md`, `docs/commandes.md` | modifier | doc |

## Stratégie de test

| Critère | Test | Type |
|---|---|---|
| AC-1 | `tests/api/test_result_exports.py::test_document_created_once_after_confirmation` ; `ExportDialog.test.tsx` | API, UI |
| AC-2 | `test_result_exports.py::test_spreadsheet_one_tab_per_table` ; `test_export_content.py::test_numbers_stay_numbers` | API, unit |
| AC-3 | `tests/api/test_result_export_google_calls.py` (S) | API |
| AC-4 | `test_result_exports.py::test_one_file_per_confirmation` | API |
| AC-5 | `tests/test_export_content.py` (S : injection) | unit |
| AC-6 | `test_export_content.py::test_sources_section` | unit |
| AC-7, AC-8, AC-10 | `tests/api/test_result_export_rights.py` (S) | API |
| AC-9 | `tests/api/test_result_export_setting.py` (S) | API |
| AC-11, AC-12 | `tests/api/test_drive_export_connection.py` (S) | API |
| AC-13 | `test_result_exports.py::test_failures` | API |
| AC-14 | `tests/api/test_result_export_logs.py` (S) | API |
| AC-15 | `ExportDialog.test.tsx`, parcours au navigateur | UI |
| AC-16 | `tests/live/test_result_export_live.py` (`RUN_LIVE=1`, `RUN_EXPORT_TRIAL=1`) | live, accord |

Gardes vues rouges (sécurité seulement) : sceau non vérifié ; confidentialité non relue ; droits Drive non relus ; formule passée en `formulaValue` ; titre journalisé.

## Dépendances nouvelles

- `markdown-it-py` : déjà présent par dépendance indirecte (4.3.0), déclaré en direct (`uv add markdown-it-py`). Analyseur Markdown CommonMark avec tables, sans HTML brut.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Google convertit mal le HTML (tableaux, code) | HTML simple et sans style externe ; vérifié par AC-16 avec accord |
| La permission `drive.file` demande la vérification de l'application chez Google | Elle est « non sensible » ; en mode test, les comptes de test suffisent |
| Le sceau fuit dans un journal | Il n'est jamais journalisé ; test de journaux |
| Fenêtre surgissante bloquée | Lien de secours ; le titre est gardé |

## Questions

Aucune : les décisions de la spec (Q1 à Q9) suffisent.
