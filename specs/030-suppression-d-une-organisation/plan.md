# Plan technique : spec 030 — Suppression d'une organisation

> Écrit le 2026-12-29. ADR : [ADR-0025](../../docs/adr/0025-effacement-d-une-organisation.md). Part de `main` (`6b75acf`, migration 0024). Branche `feat/030-suppression-d-une-organisation`, migration `0026`, après la 042. Droits, clés et fonctions relevés sur `forge_test` migrée en 0024.

## Résumé de l'approche

Quatre colonnes sur `organizations` portent la décision. Le point de passage unique des routes (`require`) refuse une organisation suspendue ; les travaux en cours le découvrent là où ils vérifient déjà qu'ils sont vivants, et les fonctions de réservation du worker sautent ses tâches. À la date prévue, le worker appelle une fonction de Postgres qui efface par lots, puis il supprime les fichiers, puis la ligne de l'organisation : les clés étrangères refusent cette dernière suppression s'il reste quelque chose. Un nouveau rôle sans connexion, `forge_eraser`, possède ces fonctions et ne voit que les organisations condamnées.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 030, décisions Q1 à Q12 |
| II. TDD | ✅ | Un test par AC ; droits, fuite, effacement et journaux complets |
| III. Pas de vrai LLM en test | ✅ | Modèles factices, faux Google, faux serveur d'outils, horloge factice |
| IV. Agents déterministes | ✅ | Aucun agent nouveau ; confirmation humaine par le nom exact |
| V. Un seul chemin vers le modèle | ✅ | Inchangé |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` dans la même tâche |
| VII. Simplicité | ✅ | Aucune dépendance, aucun service ; un rôle Postgres de plus, justifié dans l'ADR-0025 |
| VIII. Observabilité | ✅ | Événements fermés du worker, identifiants seulement ; `agent.run` `stopped`, raison `organization_suspended` |
| IX. Sécurité | ✅ | Le nom est comparé par le serveur ; aucun nom dans les journaux |
| X. Isolation | ✅ | `forge_eraser` a des politiques limitées aux organisations condamnées ; test avec Globex |
| XI. Aucune élévation | ✅ | Permission nouvelle `organization:delete`, donnée au seul Propriétaire dans `authz.py` |
| XII. Documents = données | ✅ | Aucun contenu lu pour effacer |

## Choix

### P1. Les données (migration 0026)

- `organizations` reçoit :
  - `deletion_requested_by uuid` (→ `users`), `deletion_requested_at timestamptz`, `deletion_due_at timestamptz` ;
  - `deletion_started_at timestamptz` : posée par le premier lot effacé, jamais par l'API ;
  - `CHECK` : les trois premières toutes nulles ou toutes remplies, `due_at > requested_at`, `started_at` seulement si `due_at` est remplie.
- `erased_organizations` (FR-15) : `id uuid` clé primaire, `requested_by uuid`, `requested_at`, `erased_at`. Aucune clé étrangère. Table globale, à ajouter à `GLOBAL_TABLES` (`tests/db/test_db_roles.py`) ; RLS forcé quand même, avec une politique pour `forge_eraser` seul.
- La date prévue vaut la décision plus 14 jours : constante `DELETION_DELAY` du service, pas un réglage (Q2).

### P2. Les droits de chaque rôle Postgres

| Rôle | Ce qui change |
|---|---|
| `forge_app` | `UPDATE` sur toute la table `organizations` **remplacé** par une liste de colonnes : celles d'aujourd'hui et les trois de la décision, **sans** `deletion_started_at`. Aucun droit sur `erased_organizations` |
| `forge_self_reader` | rien de plus : `SELECT` sur `organizations` déjà donné. `app_my_memberships` rend aussi `deletion_due_at` (type de retour changé : `DROP` puis `CREATE`, droits rejoués). `app_my_pending_invitations` et `app_my_invitation` ignorent une organisation dont la suppression est programmée |
| `forge_dispatcher` | `SELECT (id, deletion_due_at)` sur `organizations` et sa politique ; `app_claim_ingestion_job` et `app_claim_drive_mount` redéfinies (P4) |
| `forge_worker` | `SELECT (id, deletion_due_at)` sur `organizations`, politique « organisation active » ; `EXECUTE` sur les trois fonctions de P5 |
| `forge_eraser` (**nouveau**, `NOLOGIN`, sans `BYPASSRLS`) | possède les fonctions de P5 ; `SELECT` des seules clés et `DELETE` sur les tables racines ; `SELECT` et `UPDATE (deletion_started_at)`, `DELETE` sur `organizations` ; `INSERT`, `SELECT`, `DELETE` sur `erased_organizations` |

- Politiques de `forge_eraser` : sur `organizations`, `USING (deletion_due_at IS NOT NULL)` ; sur chaque table racine, `USING (organization_id IN (SELECT id FROM organizations WHERE deletion_started_at IS NOT NULL))`. Même avec une erreur dans la fonction, la base refuse donc d'effacer une ligne d'une organisation non condamnée.
- Le rôle est créé par `infra/postgres/initdb/20-knowledge-bases.sql`, idempotent, déjà rejoué par `dev.ps1` et `check.ps1`. **En production, il se rejoue avant la migration**, comme pour la 013 et la 018.

### P3. Le refus des routes

- `OrgContext` est construit à un seul endroit, `authz.require`. `_membership` y lit aussi `deletion_due_at` :
  - date atteinte : `organization_not_found`, comme une organisation inexistante (FR-10), avant tout effacement ;
  - suppression programmée : 409 `organization_suspended` avec `deletion_due_at`, avant la permission ;
  - sinon, rien ne change.
- `require(permission, while_suspended=True)` : seules exceptions, `POST /organization/leave` et `DELETE /organization/deletion`. Le test de AC-3 parcourt **toutes** les routes à permission d'organisation et n'admet que ces deux-là.
- `organizations.list_mine(db, now=…)` rend les organisations suspendues avec leur date et retire celles dont la date est atteinte. Ses trois appelants :
  - `GET /organizations` : tout rendre ;
  - `authz.holds_somewhere` : ignorer les suspendues (connexions Drive et Gmail) ;
  - `drive_connections` (retrait d'une connexion personnelle) : garder les suspendues, sinon le retrait n'y agirait pas.
- Invitations : la réponse à une invitation se fait hors de `require` ; elle est couverte par les fonctions de P2, même si l'invitation a été créée au même moment que la décision.

### P4. Le travail en cours

`organizations.is_suspended(db)` est lue à ces points, qui existent déjà et ouvrent déjà une transaction :

| Travail | Point | Effet |
|---|---|---|
| Assistant, `rag`, agent configuré, essai | `conversations.require_alive` (avant et après chaque appel au modèle ou à un outil) | flux terminé par l'erreur `organization_suspended`, compte réglé, `agent.run` `stopped` |
| Analyse | `analyses.keep_running` (avant chaque appel) | ligne passée à `stopped` dans la même transaction, puis `False` |
| Workflow | `workflow_runs.keep_running` | idem |
| Proposition de workflow (021) | avant chaque essai de l'appel | erreur `organization_suspended` |
| Envoi vers Google (022) | relecture du réglage, juste avant l'envoi (`result_exports`) | refus, rien n'est envoyé |
| Courriels (023) | `organizations.mail_access_now` | refus, rien n'est lu |
| Tout appel payant | `spending.reserve` | refus : filet pour un travail oublié |

- `spending.settle` et le journal d'usage **restent permis** pendant la suspension : la dépense est comptée (FR-5).
- Worker :
  - `app_claim_ingestion_job` et la partie « synchroniser » de `app_claim_drive_mount` sautent les organisations suspendues. La partie « purger » continue : c'est une suppression due (FR-9), sans appel à Google ;
  - `jobs.renew_lease` rend une issue nouvelle, `suspended`, et `_holds_lease` refuse l'écriture finale. La tâche est rendue par `jobs.defer`, qui ne compte pas l'essai : après une annulation, le document est repris (FR-8) ;
  - `drive_sync._Lease` fait de même à chaque renouvellement et à chaque écriture.
- Une exécution qui attend un accord n'est pas touchée : elle garde sa propre échéance. Rien ne part sans l'accord, impossible pendant la suspension.

### P5. Effacer

Tâche du worker à côté des autres (`_erase_organizations`), au démarrage puis toutes les 5 minutes de l'horloge injectée. Trois fonctions `SECURITY DEFINER`, possédées par `forge_eraser`, exécutables par `forge_worker` seul (points 1, 3 et 4) :

1. `app_erase_organization(p_now, p_skip)` : prend une organisation dont la date est atteinte (`FOR UPDATE SKIP LOCKED`, la plus ancienne d'abord), pose `deletion_started_at`, efface **un lot** et rend `(organization_id, done)`. Ordre, chaque lot limité à la première table non vide :
   1. `conversations` (100) : messages, mémoire, analyses, confirmations et fichiers joints suivent par cascade ;
   2. `workflow_runs`, dont les lignes détachées d'un workflow supprimé, sans clé (500) ;
   3. `workflows`, `configured_agents` ;
   4. `documents` (20) : passages, aperçus et tâches suivent ;
   5. `drive_access_checks`, `knowledge_bases` : membres, dossiers Drive et leurs fichiers suivent ;
   6. `tool_servers`, `copilot_forbidden_sites` (042), `spending_reservations`, `person_spending` ;
   7. `invitations`, `memberships`, `audit_events` (5 000).
2. Quand `done` est vrai, `OriginalStore.remove_organization(id)` supprime le dossier `<originaux>/<organisation>`. Un fichier verrouillé fait remettre l'organisation au passage suivant. Les fichiers temporaires ne portent pas d'organisation ; `purge_staging` les efface déjà après une heure.
3. `app_finish_erasure(p_organization_id, p_now)` : refuse s'il reste une ligne de `workflow_runs`, seule table qu'aucune clé ne retient toujours (exécution détachée) ; supprime la ligne `organizations`, puis écrit la trace, dans la même transaction. S'il reste une ligne ailleurs, la clé étrangère refuse et rien n'est déclaré terminé (FR-14). Vérifié sur 0024 : toutes les autres tables d'organisation remontent à `organizations`.
4. `app_purge_erasures(p_cutoff)` : efface les traces de plus de 365 jours.

- `p_skip` passe les organisations dont l'effacement échoue toujours, pour qu'elles n'en bloquent pas d'autres (leçon de 0014).
- Chaque lot est une transaction courte : une panne reprend où elle s'est arrêtée, et les autres organisations ne sont pas bloquées.
- **Annulation contre effacement** (AC-8) : les deux verrouillent la ligne de l'organisation. L'annulation exige `deletion_due_at > now` **et** `deletion_started_at IS NULL` ; l'effacement exige `deletion_due_at <= p_now`. Même avec deux horloges décalées, une organisation entamée ne revient jamais.
- `platform_spending` n'est pas touchée (FR-13), et aucun appel à Google n'est fait (FR-12).
- Événements du worker : `organization_erased`, `organization_erasure_error`, `organization_erasure_locked`, avec l'identifiant et la classe de l'erreur.

### P6. Programmer et annuler

`app/services/organization_deletion.py` :

- `preview(db, now)` : date, et trois nombres filtrés par organisation (membres, bases, documents des bases) ; aucun nom.
- `schedule(db, name, now)` : verrou de la ligne en `FOR NO KEY UPDATE` (il n'attend pas les insertions qui référencent l'organisation), nom comparé **exactement**, trois colonnes, invitations en attente passées à `revoked`, une entrée d'audit avec leur nombre.
- `cancel(db, now)` : même verrou, conditions de P5, colonnes remises à nul, entrée d'audit.
- Audit : `organization.deletion_scheduled` et `organization.deletion_cancelled`. Un rôle insuffisant est déjà inscrit par `require` (`permission.denied`).

## Contrat API

| Méthode | Chemin | Permission | Requête | Réponse | Erreurs |
|---|---|---|---|---|---|
| GET | `/organizations` | `organization:list` | — | `OrganizationSummary` + `deletion: {due_at, can_cancel} \| null` | — |
| GET | `/organization/deletion` | `organization:delete` | — | `DeletionPreview {due_at, members, knowledge_bases, documents}` | 403 |
| POST | `/organization/deletion` | `organization:delete` | `{name}` | `OrganizationDeletion {due_at, can_cancel}` | 403 ; 409 `organization_name_mismatch`, `organization_suspended` |
| DELETE | `/organization/deletion` | `organization:delete`, même suspendue | — | 204 | 403 ; 404 après la date ; 409 `deletion_not_scheduled` |

- Toute autre route d'organisation : 409 `organization_suspended`, champ `deletion_due_at` ajouté à `ErrorBody`.
- `can_cancel` vient de la permission, calculée par le serveur : l'interface ne compare aucun rôle.
- SSE : `organization_suspended` rejoint `StreamErrorCode` et les raisons d'arrêt de l'analyse et du workflow.

## Frontend

- `useOrganizations` : nouvel état `suspended`. Au chargement, une organisation utilisable est préférée à une suspendue ; `GET /organization` n'est jamais appelée pour une suspendue.
- Un 409 `organization_suspended`, sur n'importe quel appel, recharge la liste, avec le même mécanisme que la fin de session (`onUnauthenticated`).
- `SuspendedOrganization.tsx` : « Cette organisation sera supprimée le <date>. », « Annuler la suppression » si `can_cancel`, « Quitter ». Le sélecteur d'organisation reste, avec la date à côté du nom.
- `DeleteOrganization.tsx`, dans les réglages : bouton, puis confirmation avec les trois nombres, la phrase de FR-3 et le champ du nom ; bouton inactif tant que le nom diffère. Aucune autre phrase.
- États : chargement, erreur, succès annoncé (`role="status"`), focus sur le titre de l'écran suivant. Couleurs de `index.css` seulement.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `infra/postgres/initdb/20-knowledge-bases.sql` | modifier | rôle `forge_eraser` |
| `backend/migrations/versions/0026_organization_deletion.py` | créer | P1, P2, P4, P5 |
| `backend/app/db/tables.py` | modifier | colonnes, `erased_organizations` |
| `backend/app/core/authz.py`, `core/errors.py` | modifier | permission, refus, `while_suspended`, champ de date |
| `backend/app/services/organization_deletion.py` | créer | P6 |
| `backend/app/services/organizations.py`, `drive_connections.py` | modifier | `list_mine`, `is_suspended`, `mail_access_now` |
| `backend/app/services/{conversations,analyses,workflow_runs,spending,result_exports,model_gateway}.py` | modifier | P4 |
| `backend/app/api/{analysis_runs,workflow_streams,proposal_stream}.py`, `routes/agents.py` | modifier | fin du flux et raison |
| `backend/app/api/routes/organizations.py`, `schemas/{organizations,common,agents,analyses,workflows,audit}.py` | modifier | contrat |
| `backend/app/ingestion/organization_erasure.py` | créer | P5 |
| `backend/app/ingestion/{worker,jobs,drive_sync}.py`, `services/storage.py` | modifier | P4, P5, `remove_organization` |
| `frontend/src/lib/{api,errors}.ts`, `features/audit/auditFormat.ts` | modifier | contrat |
| `frontend/src/features/organizations/{useOrganizations.ts,OrganizationSwitcher.tsx,OrganizationSettings.tsx}`, `App.tsx` | modifier | P3 côté écran |
| `frontend/src/features/organizations/{DeleteOrganization,SuspendedOrganization}.tsx` | créer | écrans |
| `docs/architecture.md`, `docs/backend/base-de-donnees.md`, `docs/conventions.md`, spec 001 (note sur FR-40) | modifier | documentation |

## Stratégie de test

| Critère | Test | Type |
|---|---|---|
| AC-1 | `api/test_organization_deletion.py::test_an_owner_alone_schedules` | API |
| AC-2 | `api/test_organization_deletion.py::test_the_exact_name_and_three_counts`, `DeleteOrganization.test.tsx` | API, UI |
| AC-3 | `api/test_suspended_routes.py::test_every_organization_route_is_refused` (parcours de toutes les routes, quatre rôles) | API, sécurité |
| AC-4 | `api/test_suspended_runs.py::test_runs_stop_and_are_paid`, `::test_nothing_leaves_for_google` ; `ingestion/test_suspended_worker.py::test_no_job_and_no_folder_is_taken`, `::test_a_job_at_work_is_given_back` | API, worker |
| AC-5 | `api/test_organization_deletion.py::test_the_list_tells_the_date`, `::test_a_member_leaves` ; `useOrganizations.test.tsx` | API, UI |
| AC-6 | `api/test_organization_deletion.py::test_invitations_end` (création au même moment comprise) | API |
| AC-7 | `api/test_organization_deletion.py::test_cancelling_brings_all_back` | API |
| AC-8 | `ingestion/test_organization_erasure.py::test_gone_at_the_due_date`, `::test_cancelling_and_erasing_together` (deux connexions) | base |
| AC-9 | `ingestion/test_organization_erasure.py::test_nothing_is_left` : chaque table d'organisation de `tables.metadata` a d'abord au moins une ligne d'Acme, puis plus aucune ; textes témoins ; dossier du disque | base, sécurité |
| AC-10 | `ingestion/test_organization_erasure.py::test_globex_and_accounts_are_untouched` ; `db/test_db_roles.py::test_eraser_sees_condemned_organizations_only` | base, sécurité |
| AC-11 | `ingestion/test_organization_erasure.py::test_resumes_after[between_batches\|locked_file\|database_down]` | worker |
| AC-12 | `ingestion/test_organization_erasure.py::test_the_trace` ; `api/test_organization_deletion_logs.py` | base, journaux |
| AC-13 | `ingestion/test_organization_erasure.py::test_retention_goes_on` | worker |
| AC-14 | `DeleteOrganization.test.tsx`, `SuspendedOrganization.test.tsx`, puis parcours au navigateur | UI |

- À mettre à jour consciemment : `SECURITY_DEFINER_WHITELIST` (trois fonctions), `GLOBAL_TABLES`, inventaires de routes et de permissions, `PERMISSIONS_BY_ROLE` de `test_members.py`, tests de migration.
- Rejoignent `SECURITY` (`tests/run_parts.py`) : `api/test_suspended_routes.py`, `api/test_suspended_runs.py`, `api/test_organization_deletion.py`, `api/test_organization_deletion_logs.py`, `ingestion/test_organization_erasure.py`, `ingestion/test_suspended_worker.py`.
- Une table future oubliée est attrapée deux fois : par `test_nothing_is_left`, qui exige une ligne dans chaque table, et par la clé étrangère de `app_finish_erasure`.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| N° | Risque | Mitigation |
|---|---|---|
| R1 | Un effacement irréversible touche une autre organisation | Politiques de `forge_eraser` limitées aux organisations condamnées ; test avec Globex ; la fonction ne reçoit pas d'identifiant à effacer |
| R2 | Une route ou un travail futur ignore la suspension | Refus dans `require` et non route par route ; test qui parcourt toutes les routes ; filet dans `spending.reserve` |
| R3 | `REVOKE UPDATE` sur `organizations` casse un réglage existant | Liste de colonnes relevée dans le code ; tests des réglages 003, 013, 022 et 023 relancés. Une future colonne modifiable demandera son `GRANT` |
| R4 | Cascade longue (milliers de passages) | Lots de 20 documents et 100 conversations, une transaction par lot |
| R5 | L'ancien code avec la base 0026, ou l'inverse | Même règle que 0017 : arrêter l'API et le worker avant de migrer |
| R6 | Retour arrière de 0026 | Refusé si une suppression est programmée : l'ancien code rouvrirait une organisation condamnée. Les traces sont perdues, noté dans la migration |
| R7 | Le worker arrêté retarde l'effacement au-delà de 24 heures | L'organisation est déjà inexistante pour tous (P3) ; reprise au démarrage |

## Volume

Environ 20 tâches en cinq phases : base et droits ; refus et décision ; travaux en cours ; effacement ; interface et documentation. Sous la limite de 30.

## ADR créés

- [ADR-0025](../../docs/adr/0025-effacement-d-une-organisation.md) — Effacer une organisation : rôle `forge_eraser`, par lots, journal d'audit compris.
