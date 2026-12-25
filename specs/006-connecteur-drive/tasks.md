# Tâches : spec 006 — Connecteur Google Drive : connexion par utilisateur, dossiers branchés, synchronisation incrémentale et intersection des droits

Légende :

- Couche : `backend` | `agent` | `frontend` | `évaluations` | `docs` (`infra` : aucune tâche, `dev.ps1` et `check.ps1` sont inchangés d'après le plan).
- `[P ∥ Txxx, …]` : parallélisable **avec les tâches citées uniquement**, toutes de la même phase : aucune dépendance entre elles, aucun fichier commun, aucun contrat que l'une modifie et que l'autre consomme. Vérifié dans la section « Vérification des [P] ». Une tâche sans `[P]` se fait seule, dans l'ordre.
- Chaque tâche suit le TDD (constitution II) : **1.** écrire les tests listés sous « Tests d'abord » ; **2.** les lancer et les voir échouer pour la bonne raison ; **3.** écrire le code ; **4.** tests verts, puis `uv run ruff format .`, `uv run ruff check --fix .`, `uv run mypy` (ou `pnpm lint`, `pnpm typecheck`, `pnpm test`) ; **5.** cocher. Une **garde** se voit d'abord échouer sur un cas synthétique ou par une mutation temporaire, restaurée ensuite et notée au Journal (règle « garde vue rouge » de `backend/CLAUDE.md`). Gardes de cette spec : pré-filtre dans le SQL, refus par défaut (`classify_access`), transport limité à Google, garde AST « seul `app/drive/` parle à Google », RLS personnel, borne de 20 fichiers et budget de 3 s, retrait des annotations, construction du lien « ouvrir dans Drive », signatures fermées des journaux, fuite simulée de la campagne.
- Sous-agent : `backend-engineer`, `agent-engineer`, `frontend-engineer`, ou « orchestrateur » pour la tâche `docs` et les tâches qui exigent l'accord de l'utilisateur (comme en 004 et 005).
- Chemins : relatifs à `backend/` pour le backend, à `frontend/` pour le frontend ; `../` = racine du dépôt ; **`ev/` = `backend/tests/evaluations/`**.
- Références : [spec.md](spec.md), [plan.md](plan.md) (décisions Q1 à Q5 du plan retenues le 2026-12-16), [ADR-0007](../../docs/adr/0007-connecteur-drive-scope-exports-lien.md) (**proposé**, accepté seulement après AC-74, Q2 du plan), [ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md), [ADR-0005](../../docs/adr/0005-ingestion-stockage-et-conversations.md), [ADR-0006](../../docs/adr/0006-evaluations-rag.md), [tâches de la 004](../004-bases-de-connaissances/tasks.md), [tâches de la 005](../005-evaluations-rag/tasks.md).

**Conventions héritées des specs 001, 003, 004 et 005**, à respecter dans toutes les tâches :

- garde réseau *autouse* (boucle locale seulement) ; seul le test `live` de T076 y échappe ;
- tests d'API sur le monde `world` / `kb_world` / `drive_world` (T018), une application par personne (`world.client_as(...)`) ; après une écriture du test sur `pg_app` : `pg_app.commit()` ; `FakeEmbedder`, `FakeReader` et `FakeModels` toujours ;
- horloge injectée (`clock.now()`, `FakeClock`) partout, worker compris : jamais `datetime.now()` ni `now()` SQL dans `app/` (cache de 5 min, budget de 3 s, horaire, délais croissants, 15 min, 30 jours) ;
- aucun nom de rôle d'organisation ou de base hors de `app/core/authz.py` ; les routes déclarent `require(...)`, `require_kb(...)`, `require_authenticated(...)` ou `require_somewhere(...)` (T002) ;
- toute table d'organisation porte `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques et droits **dans la même migration**, et son test de fuite (`tests/db/test_isolation.py::test_new_tables_leak[<table>-<app|worker>]`) dans la **même tâche** ;
- contrat API : toute modification de `app/schemas/` met à jour les **types** de `../frontend/src/lib/api.ts` dans la même tâche (`pnpm typecheck` vert) ; les fonctions du client et leurs tests arrivent en phase 11 ;
- toute route nouvelle : `tests/route_requests.py::sample_body` sait produire une requête valide ; une route à méthode non sûre rejoint consciemment l'inventaire de `tests/api/test_route_protection.py::test_no_route_writes_the_catalog` ; **toute route ou table nouvelle est ajoutée à l'inventaire de `ev/test_surface.py`** (le plan : « c'est la plateforme qui change, pas l'outil d'évaluation » ; voir RP3) ;
- une seule instance de base par requête ; **aucune connexion à la base tenue pendant un appel à Google** (transactions courtes, comme la recherche de la 004) ;
- journaux sans contenu : aucun nom de document, de dossier, de fichier, de chemin, d'adresse tirée des partages, de question, de réponse, de jeton ni de code d'autorisation dans `audit_events`, le journal d'usage, `forge.*` ni les messages d'erreur ; chaque tâche qui journalise le prouve avec des valeurs reconnaissables ;
- interface en texte brut : aucun `dangerouslySetInnerHTML`, aucun `<img>` ni `<a href>` construit depuis un texte du serveur, **sauf** le lien « ouvrir dans Drive » de `driveOpenUrl` (exception Q9, ADR-0007) ;
- fins de ligne LF pour tout fichier texte créé.

**Conventions propres à la spec 006** :

- **Aucun appel à Google** hors de T076 : faux Google étendu (T014) et faux Drive (T015, T016), servis par `httpx.MockTransport` (FR-68). Aucune bibliothèque Google n'est ajoutée (P1).
- **Console Google et `.env`** : aucune action de Claude dans la console Google ; aucun agent ne lit ni n'écrit `.env`. `../.env.example` ne reçoit que des variables **sans valeur** ou factices. L'utilisateur fait lui-même la liste « À faire par l'utilisateur dans la console Google » du plan, avant T076.
- **Migration 0006** écrite par T005 à T008, à la suite. Ne pas lancer `uv run alembic upgrade head` sur la base `forge` du développeur avant la fin de T008 (sinon `..\scripts\db-reset.ps1`). Les tests migrent `forge_test` eux-mêmes.
- **Faits Google non vérifiés** (U1 à U10 du plan) : le faux Drive se conforme au comportement supposé ; tout écart donne un refus ou une exclusion, jamais une fuite. Si AC-74 infirme un fait qui touche une décision de la spec : **arrêt** et proposition de mise à jour (règle 4 du `CLAUDE.md` racine).
- **Identifiants Drive non fiables** : validés par le motif `DriveId` (`^[A-Za-z0-9_-]{10,128}$`) avant d'entrer dans une URL, un paramètre `q=` ou une réponse.
- **Jetons** : le faux Google garde la liste des jetons et codes qu'il a émis ; les tests de journaux (T056) les cherchent partout.
- **Points de la spec précisés** (1 à 11 du plan) : appliqués tels qu'écrits par les tâches (voir RP7).
- **Mémoire et modèles locaux** : aucun test `models` ni campagne de niveau 2 avant T075 ; aucun téléchargement de modèle.

---

## Phase 1 : Fondations — dépendances, configuration, permissions, erreurs, journaux

Objectif : tout ce que les phases suivantes consomment sans base de données ni Google : la configuration Drive et « Drive disponible », les deux permissions et la dépendance `require_somewhere`, les champs d'erreur, les journaux à champs fermés et le paquet `app/drive/`.

- [x] **T001** `backend` [P ∥ T002, T003, T004] — Dépendances directes `cryptography` et `tzdata` ; configuration Drive et `drive_available()`
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : AC-29 (valeurs par défaut), AC-23 (heure réglable par l'opérateur : volet configuration), socle d'AC-8 et d'AC-73 ; FR-6, FR-18, FR-26, FR-30, FR-40, FR-41, FR-71 ; P3, plan « Configuration »
  - Tests d'abord :
    - `tests/test_config.py::test_drive_limit_defaults` (valeurs exactes : 5 000 fichiers, 20 niveaux, 10 branchements, cache 300 s, 20 vérifications, budget 3 s, 900 s entre deux demandes manuelles, 2 h, `Europe/Paris`, 60 min, 30 jours, bail 120 s, délai d'appel 20 s ; taille et pages : celles du dépôt) ;
    - `::test_drive_unavailable_without_key_or_client[sans_cle-cle_invalide-sans_client-sans_redirection]` (clé invalide : avertissement au démarrage, aucun échec) ;
    - `::test_drive_settings_are_validated` (`gt=0`, fuseau inconnu de `zoneinfo` refusé) ;
    - `::test_drive_key_is_a_secret` (`SecretStr`, masquée par `SecretRedactionFilter.from_settings`) ;
    - `::test_env_example_lists_drive_variables_without_values` (y compris `LIVE_DRIVE_*`) ;
    - `tests/infra/test_dev_environment.py::test_dev_needs_no_drive_variable` (lecture statique, **sans** marqueur, ajoutée à `STATIC_TESTS`).
  - Code : `uv add cryptography tzdata` (déjà dans `uv.lock` : aucun téléchargement) ; `app/core/config.py` (variables du tableau « Configuration » du plan, `drive_available()`) ; `../.env.example` (variables sans valeur, commande de génération de la clé Fernet en commentaire).
  - Fichiers : `pyproject.toml`, `uv.lock`, `app/core/config.py`, `tests/test_config.py`, `../.env.example`, `tests/infra/test_dev_environment.py`.
  - Fin : tests verts ; seules les deux dépendances passent de transitives à directes.

- [x] **T002** `backend` [P ∥ T001, T003] — Permissions `drive:connect`, `drive:manage_own` et dépendance `require_somewhere`
  - Sous-agent : `backend-engineer` · Dépend de : T004 (événement `drive_connect_denied`) · Couvre : socle d'AC-5, AC-56 et AC-57 ; FR-1, FR-55 ; P15, précision 9 du plan
  - Tests d'abord :
    - `tests/test_authz.py::test_drive_connect_permission_by_role` (Propriétaire, Admin, Membre : oui ; Invité : non) ; `::test_manage_own_is_a_user_permission` ; `::test_require_somewhere_declares_its_permission` ;
    - `tests/api/test_require_somewhere.py::test_permission_in_any_organization_is_enough` (Membre d'Acme et Invité de Globex, organisation active Globex : accepté) ; `::test_guest_everywhere_is_refused_and_logged` (403 `permission_denied`, entrée `drive_connect_denied` sans jeton).
  - Code : `app/core/authz.py` (permissions, `require_somewhere`, lecture par `app_my_memberships`).
  - Fichiers : `app/core/authz.py`, `tests/test_authz.py`, `tests/api/test_require_somewhere.py` (créé).
  - Fin : tests verts ; `tests/api/test_route_protection.py` inchangé et vert.

- [x] **T003** `backend` [P ∥ T001, T002, T004] — Champs `reason` et `retry_after_seconds` de `ApiError`
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : socle d'AC-24 (délai restant) et d'AC-65 (raison d'une suspension) ; plan « Codes d'erreur nouveaux »
  - Tests d'abord : `tests/test_errors.py::test_api_error_carries_reason_and_retry_after` (sérialisés seulement s'ils sont posés ; `existing_document` inchangé) ; `::test_retry_after_is_a_non_negative_integer`.
  - Code : `app/core/errors.py`, `app/schemas/errors.py` ; type du corps d'erreur dans `../frontend/src/lib/api.ts` (types seulement).
  - Fichiers : `app/core/errors.py`, `app/schemas/errors.py`, `tests/test_errors.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert.

- [x] **T004** `backend` [P ∥ T001, T003] — Journaux : événements Drive de `forge.security`, paquet `app/drive/`, journal technique `forge.drive`
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : socle d'AC-59, AC-3 et AC-6 (événements) ; FR-56, FR-58 ; plan « Journaux »
  - Tests d'abord :
    - `tests/test_security_log.py::test_drive_security_events_have_closed_fields[drive_connected-drive_disconnected-drive_reconnect_required-drive_revocation_failed-drive_wrong_account-drive_connect_denied-drive_callback_rejected]` (champ hors liste refusé ; aucun champ `token`, `code`, `state`) ;
    - `tests/services/test_drive_log.py::test_drive_log_has_a_closed_signature` (catégories `quota`, `unavailable`, `timeout`, `network`, `denied`, `not_found`, `invalid_grant`, `unexpected` ; aucun paramètre texte libre : ni nom, ni chemin, ni URL, ni corps de réponse) ; `::test_drive_logger_is_redacted` (`forge.drive` dans `REDACTED_LOGGERS`). **Garde vue rouge** : un champ libre ajouté temporairement fait échouer le test.
  - Code : `app/core/security_log.py` ; `app/drive/__init__.py` (docstring : seul paquet, avec `app/auth/google.py`, qui parle à Google) ; `app/drive/log.py` (`log_event`, comme `forge.ingestion`).
  - Fichiers : `app/core/security_log.py`, `tests/test_security_log.py`, `app/drive/__init__.py`, `app/drive/log.py`, `tests/services/test_drive_log.py` (créés sauf les deux premiers).
  - Fin : tests verts.

- [x] **Fin de phase 1** : `.\scripts\check.ps1` vert (2026-12-16 : 2 768 passed, 39 skipped ; vitest 354).

---

## Phase 2 : Migration 0006 et isolation

Objectif : toutes les tables, colonnes, politiques, droits et fonctions du plan (« Données et persistance », « RLS et droits »), avec un test de fuite par table, par l'API et par le worker, et la catégorie « personnelle » d'isolation. Phase séquentielle : `migrations/versions/0006_drive_connector.py`, `app/db/tables.py`, `tests/db/test_isolation.py` et `tests/db/test_db_roles.py` sont communs.

- [x] **T005** `backend` — Migration 0006 (1/4) : `drive_mounts` et `drive_items`
  - Sous-agent : `backend-engineer` · Dépend de : phase 1 · Couvre : AC-53 (`drive_mounts`, `drive_items`), socle d'AC-28 ; FR-53 ; P5, P6
  - Tests d'abord :
    - `tests/db/test_isolation.py::test_new_tables_leak[drive_mounts-app, drive_mounts-worker, drive_items-app, drive_items-worker]` ;
    - `tests/db/test_db_roles.py::test_every_table_is_global_or_org_protected` (vert avec les deux tables) ; `::test_app_table_privileges_are_exactly_the_plan` (étendu au tableau « RLS et droits ») ;
    - `tests/db/test_migrations.py::test_drive_mount_and_item_constraints` (motifs de `folder_id` et `file_id`, raison et `purge_at` si et seulement si suspendu, bail cohérent, `UNIQUE (knowledge_base_id, folder_id)`, `UNIQUE (mount_id, file_id)`, clés composites, cascade depuis la base) ; `::test_audit_target_type_accepts_drive_mount`.
  - Code : `migrations/versions/0006_drive_connector.py` (créée, avec `downgrade` de ces tables) ; `app/db/tables.py` ; `clean_db` (`tests/conftest.py`) ; inventaire des tables de `ev/test_surface.py`.
  - Fichiers : `migrations/versions/0006_drive_connector.py`, `app/db/tables.py`, `tests/conftest.py`, `tests/db/test_isolation.py`, `tests/db/test_db_roles.py`, `tests/db/test_migrations.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T006** `backend` — Migration 0006 (2/4) : tables personnelles `drive_connections` et `drive_authorization_requests`
  - Sous-agent : `backend-engineer` · Dépend de : T005 · Couvre : AC-53 (tables personnelles), socle d'AC-9, AC-36 et AC-55 ; FR-7, FR-54 ; P4, plan « Isolation de la connexion Drive »
  - Tests d'abord :
    - `tests/db/test_isolation.py::test_personal_tables_are_private[drive_connections-drive_authorization_requests]` (lecture, modification, suppression sans filtre par un autre utilisateur ; insertion au nom d'un autre : refusées) ;
    - `::test_worker_sees_only_holders_of_its_organization` (worker en contexte Acme : connexion de Carole, titulaire, visible ; celle d'Eve, non titulaire, invisible ; en contexte Globex : aucune ; seuls `SELECT` et `UPDATE (status, updated_at)`) ;
    - `tests/db/test_db_roles.py::test_every_table_is_global_or_org_protected` : **troisième catégorie fermée « personnelle »** (RLS forcé, politique sur `app_current_user()`). **Garde vue rouge** : une table personnelle sans politique fait échouer le test.
  - Code : migration (tables, RLS, politiques `forge_app` et `forge_worker`, droits) ; `app/db/tables.py` ; `clean_db` ; `ev/test_surface.py`.
  - Fichiers : `migrations/versions/0006_drive_connector.py`, `app/db/tables.py`, `tests/conftest.py`, `tests/db/test_isolation.py`, `tests/db/test_db_roles.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T007** `backend` — Migration 0006 (3/4) : `drive_access_checks`, colonnes Drive de `documents` et `ingestion_jobs`
  - Sous-agent : `backend-engineer` · Dépend de : T006 · Couvre : AC-53 (cache, documents et tâches Drive), AC-28 (volet base), socle d'AC-27 ; FR-22, FR-29, FR-53
  - Tests d'abord :
    - `tests/db/test_isolation.py::test_new_tables_leak[drive_access_checks-app, documents_drive-worker, ingestion_jobs_drive-worker]` (cache : organisation **et** utilisateur) ; `::test_worker_drive_writes_cannot_reach_other_org` ; `::test_worker_unfiltered_drive_reads_stay_in_org` ;
    - `tests/db/test_migrations.py::test_drive_document_constraints` (`CHECK ((drive_item_id IS NULL) = (uploaded_by IS NOT NULL))`, `UNIQUE (drive_item_id)`, index uniques **partiels** : deux documents Drive de même nom et même contenu acceptés, deux documents déposés refusés comme en 004) ;
    - `tests/api/test_documents_upload.py` (004) inchangé et vert.
  - Code : migration (`documents.drive_item_id`, `uploaded_by` nullable, index partiels ; `ingestion_jobs.available_at`, `deferrals`, index revu ; droits worker `INSERT`, `DELETE` sur `documents`, `INSERT` sur `ingestion_jobs`) ; `app/db/tables.py` ; `clean_db` ; `ev/test_surface.py`.
  - Fichiers : `migrations/versions/0006_drive_connector.py`, `app/db/tables.py`, `tests/conftest.py`, `tests/db/test_isolation.py`, `tests/db/test_migrations.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T008** `backend` — Migration 0006 (4/4) : `app_claim_drive_mount`, `app_claim_ingestion_job` redéfinie, descente
  - Sous-agent : `backend-engineer` · Dépend de : T007 · Couvre : socle d'AC-18 (purge), AC-23, AC-24 et AC-26 ; FR-18, FR-27 ; P5
  - Tests d'abord :
    - `tests/db/test_claim_function.py::test_claim_drive_mount_returns_ids_and_purpose_only` ; `::test_claim_drive_mount_due[demande-heure_atteinte-retarde-bail_tenu-bail_expire-suspendu-purge]` ; `::test_claim_drive_mount_skips_locked` ; `::test_claim_ingestion_job_waits_for_available_at` ;
    - `tests/db/test_db_roles.py::test_security_definer_functions_are_whitelisted` (`app_claim_drive_mount` ajoutée à `SECURITY_DEFINER_WHITELIST`) ; `::test_dispatcher_only_touches_jobs_and_mount_leases` (renommé ; colonnes du bail seulement) ;
    - `tests/db/test_migrations.py::test_0006_downgrade_and_upgrade` (retour des contraintes uniques et de l'ancienne fonction).
  - Code : migration (fonctions `SECURITY DEFINER`, `search_path` figé, `REVOKE … FROM PUBLIC`, propriétaire `forge_dispatcher` avec `GRANT CREATE` puis `REVOKE`, `GRANT EXECUTE … TO forge_worker` ; `downgrade` complet).
  - Fichiers : `migrations/versions/0006_drive_connector.py`, `tests/db/test_claim_function.py`, `tests/db/test_db_roles.py`, `tests/db/test_migrations.py`.
  - Fin : tests verts ; à partir d'ici, `uv run alembic upgrade head` peut être lancé sur `forge`.

- [x] **Fin de phase 2** : `.\scripts\check.ps1` vert (2026-12-16 : 2 870 passed, 39 skipped ; vitest 354 ; cible d'audit `drive_mount` ajoutée au contrat Pydantic et à `api.ts`).

---

## Phase 3 : Briques pures — horaire, annotations, empreinte de paquet, chiffrement, transport

Objectif : les fonctions sans base ni Google dont dépendent la synchronisation et la connexion.

- [x] **T009** `backend` [P ∥ T010, T011, T012, T013] — Horaire `drive_schedule.next_sync_at`
  - Sous-agent : `backend-engineer` · Dépend de : T001 · Couvre : AC-23 (volet unitaire) ; FR-18 ; plan « Horaire », précision 2
  - Tests d'abord, dans `tests/ingestion/test_drive_schedule.py` : `test_daily_window_in_paris[hiver-ete]` (entre 02 h 00 et 03 h 00 locales, jamais avant 02 h 00) ; `test_change_of_hour_days[mars-octobre]` (mars : plage 03 h 00 à 03 h 59 ; octobre : première occurrence) ; `test_spread_offset_is_stable_per_mount` ; `test_next_sync_is_strictly_in_the_future`.
  - Code : `app/ingestion/drive_schedule.py` (créé ; `zoneinfo`, décalage `sha256(mount_id) mod (spread × 60)`).
  - Fichiers : `app/ingestion/drive_schedule.py`, `tests/ingestion/test_drive_schedule.py` (créés).
  - Fin : tests verts.

- [x] **T010** `backend` [P ∥ T009, T011, T012, T013] — Retrait des commentaires et suggestions des exports OOXML
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : AC-32 (volet unitaire) ; FR-34 ; P10
  - Tests d'abord, dans `tests/ingestion/test_ooxml_annotations.py` : `test_comments_and_suggestions_are_removed[docx-pptx-xlsx]` (parties de commentaires, commentaires en fil, `people.xml`, relations, ancres ; `w:ins` retiré, `w:del`/`w:delText` rétablis en texte courant) ; `test_body_text_and_structure_are_kept` ; `test_invalid_package_is_a_read_error` (catégorie fermée, jamais d'exception brute). **Garde vue rouge** : `strip` neutralisé (identité), tests rouges. Paquets construits en mémoire par le test (aucun fichier du corpus requis).
  - Code : `app/ingestion/ooxml_annotations.py` (créé ; fonction pure sur des octets déjà soumis aux limites de la 004).
  - Fichiers : `app/ingestion/ooxml_annotations.py`, `tests/ingestion/test_ooxml_annotations.py` (créés).
  - Fin : tests verts.

- [x] **T011** `backend` [P ∥ T009, T010, T012, T013] — Empreinte de paquet d'un export natif
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : socle d'AC-19 (un natif renommé n'est pas relu) ; FR-19 ; P9, précision 10 (voir RP4)
  - Tests d'abord, dans `tests/ingestion/test_drive_fetch.py` : `test_package_fingerprint_ignores_docprops` ; `test_package_fingerprint_changes_with_any_other_part` (nom, CRC-32 ou taille d'une entrée) ; `test_package_fingerprint_reads_only_the_central_directory` (aucune entrée décompressée).
  - Code : `app/ingestion/drive_fetch.py` (créé ; `package_fingerprint` seulement, pure).
  - Fichiers : `app/ingestion/drive_fetch.py`, `tests/ingestion/test_drive_fetch.py` (créés).
  - Fin : tests verts.

- [x] **T012** `backend` [P ∥ T009, T010, T011, T013] — Chiffrement du jeton de rafraîchissement (Fernet)
  - Sous-agent : `backend-engineer` · Dépend de : T001, T004 · Couvre : AC-2 (volet unitaire), AC-8 (clé changée, volet unitaire) ; FR-5, FR-6 ; P3
  - Tests d'abord, dans `tests/services/test_drive_tokens.py` : `test_round_trip_with_the_right_key` ; `test_other_key_cannot_decrypt` ; `test_ciphertext_of_another_user_is_refused` (chiffré `{"u", "t"}` recopié sur un autre utilisateur) ; `test_missing_or_invalid_key_gives_no_cipher` (Drive indisponible, aucune exception au démarrage).
  - Code : `app/drive/tokens.py` (créé ; `TokenCipher`, erreur fermée « indéchiffrable »).
  - Fichiers : `app/drive/tokens.py`, `tests/services/test_drive_tokens.py` (créés).
  - Fin : tests verts.

- [x] **T013** `backend` [P ∥ T009, T010, T011, T012] — Transport `httpx` limité aux hôtes Google
  - Sous-agent : `backend-engineer` · Dépend de : T004 · Couvre : AC-28 (volet « seulement à Google »), socle d'AC-71 ; FR-23 ; P1
  - Tests d'abord, dans `tests/services/test_drive_transport.py` : `test_only_google_hosts_are_reached[oauth2-www-accounts-autre_hote]` ; `test_redirect_outside_the_list_is_not_followed` ; `test_googleusercontent_is_refused_until_proven_needed` (P1 : ajouté seulement si AC-74 montre une redirection). **Garde vue rouge** : liste élargie temporairement, test rouge.
  - Code : `app/drive/transport.py` (créé).
  - Fichiers : `app/drive/transport.py`, `tests/services/test_drive_transport.py` (créés).
  - Fin : tests verts.

- [x] **Fin de phase 3** : `.\scripts\check.ps1` vert (2026-12-16 : 2 870 passed, 39 skipped ; vitest 354 ; cible d'audit `drive_mount` ajoutée au contrat Pydantic et à `api.ts`).

---

## Phase 4 : Faux Google étendu, faux Drive, corpus Drive, monde de test

Objectif : les doublures de FR-68 et le monde des critères d'acceptation. T014 à T016 et T018 se suivent (`tests/fakes/google.py` → `tests/fakes/drive.py` → fixtures) ; T017 (corpus) est indépendante.

- [x] **T014** `backend` [P ∥ T017] — Faux Google étendu : consentement Drive, rafraîchissement, révocation
  - Sous-agent : `backend-engineer` · Dépend de : phase 3 · Couvre : socle d'AC-1, AC-3, AC-4, AC-6, AC-7 ; FR-68 ; plan « Outils »
  - Tests d'abord, dans `tests/fakes/test_fake_google.py` (créé) : `test_consent_records_scopes_and_offline_access` ; `test_consent_variants[refus-partiel-autre_compte-admin_policy]` ; `test_refresh_grant[valide-revoque-panne]` (`invalid_grant` pour un jeton révoqué) ; `test_revocation_is_recorded_and_can_fail` ; `test_issued_tokens_and_codes_are_listed` ; `tests/auth/test_login.py` entier vert (connexion à Forge inchangée, `test_authorization_request_asks_only_basic_identity` compris).
  - Code : `tests/fakes/google.py` (`authorize(url, account, *, granted_scopes=None, deny=False, error=None)`, `refresh_token` pour `access_type=offline`, `grant_type=refresh_token`, `/revoke`).
  - Fichiers : `tests/fakes/google.py`, `tests/fakes/test_fake_google.py`.
  - Fin : tests verts ; aucun test existant modifié.

- [x] **T015** `backend` [P ∥ T017] — Faux Drive v3 (1/2) : arbre, métadonnées, partages, contenus, exports, enregistrement des requêtes
  - Sous-agent : `backend-engineer` · Dépend de : T014 · Couvre : socle d'AC-11, AC-13, AC-31, AC-34, AC-36, AC-45 ; FR-68 ; U4, U5, U10 du plan
  - Tests d'abord, dans `tests/fakes/test_fake_drive.py` (créé) : `test_access_is_decided_by_the_token_account` (jeton associé à un compte par le faux Google) ; `test_tree_and_metadata[dossier-sous_dossier-ordinaire-natif-raccourci-drive_partage-ordinateurs-racine_mon_drive]` ; `test_listing_by_parent_with_pages` ; `test_permissions_hidden_when_caller_cannot_see_them` (utilisateurs, groupe avec appartenance, domaine, lien) ; `test_media_and_export[docx-pptx-xlsx-refuse-plus_de_10_mo]` ; `test_every_request_is_recorded` (méthode, chemin, paramètres, compte du jeton, corps) ; `test_any_write_is_recorded_as_a_write`.
  - Code : `tests/fakes/drive.py` (créé ; aiguillage par hôte et chemin sur le même `MockTransport`).
  - Fichiers : `tests/fakes/drive.py`, `tests/fakes/test_fake_drive.py` (créés).
  - Fin : tests verts.

- [x] **T016** `backend` [P ∥ T017] — Faux Drive v3 (2/2) : journal des changements, mutations, pannes
  - Sous-agent : `backend-engineer` · Dépend de : T015 · Couvre : AC-71 (aucun hôte Google réel), socle d'AC-19 à AC-22, AC-26, AC-37, AC-41, AC-43 ; FR-68
  - Tests d'abord, dans `tests/fakes/test_fake_drive.py` : `test_changes_follow_mutations[ajout-contenu-renommage-deplacement-partage-retrait_partage-corbeille-suppression-acces_perdu]` (`removed=true` pour un fichier supprimé ou devenu inaccessible) ; `test_page_tokens_and_refused_token` (400 / 410) ; `test_faults[quota_429-rate_limit_403-5xx-delai-inattendue-incomplete]` (le délai **avance l'horloge de test**) ; `test_no_real_google_host_is_contacted`.
  - Code : `tests/fakes/drive.py` (`changes.getStartPageToken`, `changes.list`, aides de mutation, réglages de panne par fichier et globaux).
  - Fichiers : `tests/fakes/drive.py`, `tests/fakes/test_fake_drive.py`.
  - Fin : tests verts.

- [x] **T017** `backend` [P ∥ T014, T015, T016] — Corpus Drive fictif et son inventaire
  - Sous-agent : `backend-engineer` · Dépend de : phase 3 · Couvre : AC-72, socle d'AC-30 à AC-33, AC-52 et AC-64 ; FR-70 (voir RP5)
  - Tests d'abord, dans `tests/test_corpus_inventory.py` : `test_drive_fixtures_are_inventoried` (un fichier non recensé fait échouer) ; `test_drive_fixture_addresses_are_reserved` ; `test_drive_generator_reproduces_the_fixtures` ; tests de la 004 sur `tests/corpus/` adaptés au sous-dossier, les 13 fichiers de la 004 **inchangés** (`ev/test_dataset.py::test_reference_corpus_of_004_is_unchanged` vert).
  - Contenu (fictif, domaines réservés) : exports DOCX (titres, tableau, commentaires et suggestions reconnaissables), PPTX de trois diapositives avec commentaires, XLSX de deux feuilles avec commentaires ; « Contrat-cadre.pdf », « Ancien-contrat.pdf », « Note.pdf » ; nouvelle version protégée par mot de passe ; « Note partenaire » (charge d'injection d'AC-52) ; noms piégés (balise de script, image Markdown distante). L'exécutable renommé, l'archive ZIP, le `.doc`, le fichier de 100 Mo plus un octet et le DOCX dont le contenu décompressé dépasse 1 Go sont **produits en mémoire** par les tests (aides de `tests/fakes/files.py` et `tests/fakes/zips.py`), jamais versionnés.
  - Fichiers : `tests/corpus/drive/` (générateur, fichiers, `INVENTORY.md` ; créés), `tests/test_corpus_inventory.py`.
  - Fin : tests verts ; `git diff --quiet -- tests/corpus/*.pdf tests/corpus/*.docx tests/corpus/*.pptx tests/corpus/*.xlsx tests/corpus/generate_corpus.py` vrai.

- [x] **T018** `backend` — Monde Drive : `fake_drive`, `drive_world`, Frank, aide `connect_drive`
  - Sous-agent : `backend-engineer` · Dépend de : T007, T012, T016, T017 · Couvre : socle de tous les critères d'API et de worker ; monde de la section « Critères d'acceptation » de la spec
  - Tests d'abord, dans `tests/test_world.py` : `test_drive_world_matches_the_spec` (Frank Membre d'Acme et Lecteur de « Contrats » ; « Contrats partagés » de Carole avec « Contrat-cadre.pdf » (Eve, Alice), « Avenant confidentiel » (natif, Carole seule), « Procédure badges » (natif, groupe `juridique@acme.example`, Eve membre, Bob non), « Tarifs » (feuille de deux feuilles, Eve), sous-dossier « Archives » avec « Ancien-contrat.pdf » (Eve) ; « Notes Eve » ; « Privé » partagé avec personne) ; `test_connect_drive_helper_stores_an_encrypted_connection` (statuts `connected` et `reconnect_required`).
  - Code : `tests/conftest.py` (`fake_drive`, `drive_world`, `create_test_app` : faux Drive sur le transport, configuration Drive de test avec une clé générée) ; `tests/factories.py` (Frank, comptes Google, `connect_drive(person, *, status=…)`). Les aides `mount` et `sync` arrivent en T027 et T032.
  - Fichiers : `tests/conftest.py`, `tests/factories.py`, `tests/test_world.py`.
  - Fin : tests verts ; mondes `world` et `kb_world` inchangés.

- [x] **Fin de phase 4** : `.\scripts\check.ps1` vert (2026-12-16 : 2 992 passed, 39 skipped ; vitest 354).

---

## Phase 5 : Client Google (`app/drive/`)

Objectif : le client Drive v3, l'autorisation OAuth et les jetons d'accès en mémoire, avec la garde « seul `app/drive/` parle à Google ».

- [x] **T019** `backend` [P ∥ T020] — Client Drive v3 et classement des réponses
  - Sous-agent : `backend-engineer` · Dépend de : T013, T016 · Couvre : AC-41 (volet unitaire), AC-45 (volet client) ; FR-39, FR-44 ; P1, P12, U4
  - Tests d'abord, dans `tests/services/test_drive_client.py` : `test_classify_access` (`allowed` seulement pour 200, `id` identique et `trashed` faux ; `denied` pour 403, 404, corbeille ; `error` pour tout le reste ; **garde vue rouge** : mutation vers `allowed`, test rouge) ; `test_google_errors_are_categorized[quota_429-rate_limit_403-5xx-reseau-delai-json_inattendu-champ_manquant]` ; `test_ids_are_validated_before_any_request` ; `test_requests_carry_only_ids_and_the_token` ; `test_download_is_cut_at_the_limit_plus_one_byte` ; `test_listing_and_changes_follow_pages`.
  - Code : `app/drive/client.py` (créé ; `files.get`, `files.list`, `alt=media`, `files.export`, `changes.*`, `permissions.list`, `classify_access`, journal `forge.drive`).
  - Fichiers : `app/drive/client.py`, `tests/services/test_drive_client.py` (créés).
  - Fin : tests verts.

- [x] **T020** `backend` [P ∥ T019] — Autorisation OAuth Drive ; validation du jeton d'identité partagée avec la connexion
  - Sous-agent : `backend-engineer` · Dépend de : T012, T014 · Couvre : AC-1, AC-3, AC-4 (volet unitaire) ; FR-2 à FR-4 ; P2, U1 à U3
  - Tests d'abord, dans `tests/services/test_drive_oauth.py` (créé) : `test_authorization_url_asks_identity_and_drive_readonly` (scope exact `openid email https://www.googleapis.com/auth/drive.readonly`, `access_type=offline`, `prompt=consent`, `login_hint`, PKCE S256, `state`, `nonce`) ; `test_exchange_validates_sub_scope_and_refresh_token[autre_compte-scope_manquant-sans_refresh_token]` ; `test_revoke_posts_the_token` ; `tests/auth/test_login.py` vert et inchangé.
  - Code : `app/drive/oauth.py` (créé) ; `app/auth/google.py` (validation du jeton d'identité extraite en fonction partagée ; `SCOPE` de la connexion inchangé).
  - Fichiers : `app/drive/oauth.py`, `app/auth/google.py`, `tests/services/test_drive_oauth.py`.
  - Fin : tests verts.

- [x] **T021** `backend` — Jetons d'accès en mémoire ; garde « seul `app/drive/` parle à Google »
  - Sous-agent : `backend-engineer` · Dépend de : T019, T020 · Couvre : socle d'AC-6 et d'AC-7 ; FR-5, FR-8 ; P3
  - Tests d'abord : `tests/services/test_drive_tokens.py::test_access_tokens_live_in_memory_by_connection` ; `::test_invalid_grant_means_reconnect_required` ; `::test_new_connection_id_discards_old_access_tokens` ; `tests/test_single_model_path.py::test_only_the_drive_package_calls_google_hosts` (AST : un hôte Google n'apparaît que dans `app/drive/` et `app/auth/google.py` ; **garde vue rouge** sur une copie de module qui nomme `www.googleapis.com`).
  - Code : `app/drive/tokens.py` (`AccessTokens`, jamais écrit en base ni en fichier).
  - Fichiers : `app/drive/tokens.py`, `tests/services/test_drive_tokens.py`, `tests/test_single_model_path.py`.
  - Fin : tests verts.

- [x] **Fin de phase 5** : `.\scripts\check.ps1` vert (2026-12-16 : 2 992 passed, 39 skipped ; vitest 354).

---

## Phase 6 : Connexion du Drive

Objectif : le contrat complet de la 006, puis la connexion personnelle : départ, retour, refus, statut, déconnexion, « à renouveler », sélecteur de dossiers. Phase séquentielle : `app/services/drive_connections.py`, `app/api/routes/drive.py` et `tests/api/test_drive_connection.py` sont communs.

- [x] **T022** `backend` — Contrat : `app/schemas/drive.py` et types TS
  - Sous-agent : `backend-engineer` · Dépend de : T003 · Couvre : socle d'AC-48 (identifiant validé) et d'AC-65 (codes et raisons fermés) ; constitution VI ; plan « Schémas Pydantic »
  - Tests d'abord, dans `tests/test_drive_schemas.py` (créé) : `test_drive_id_pattern[valide-trop_court-barre-point_d_interrogation-deux_points-adresse_complete]` ; `test_mount_request_forbids_extra` ; `test_link_view_has_file_id_only_when_available` ; `test_closed_lists_match_the_plan` (statuts, raisons de suspension, limites, raisons d'ignorance, `DriveNotice`, résultats de `?drive=`).
  - Code : `app/schemas/drive.py` (créé) ; types correspondants dans `../frontend/src/lib/api.ts`.
  - Fichiers : `app/schemas/drive.py`, `tests/test_drive_schemas.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert.

- [x] **T023** `backend` — Connexion nominale : départ, redirection, retour, statut
  - Sous-agent : `backend-engineer` · Dépend de : T002, T021, T022 · Couvre : AC-1, AC-5, AC-8 (routes), AC-73 (volet API) ; FR-1, FR-2, FR-4, FR-6, FR-59 (données) ; plan « Connexion Drive »
  - Tests d'abord, dans `tests/api/test_drive_connection.py` (créé) : `test_connect_asks_identity_and_drive_readonly_only` (AC-1) ; `test_browser_never_receives_a_google_token` (aucune réponse, cookie ni redirection vers l'interface ne contient jeton ni code) ; `test_guest_only_user_cannot_connect` (AC-5 : refus journalisé, aucune requête au faux Google) ; `test_drive_routes_answer_unavailable` (AC-8 : 503 `drive_unavailable`) ; `test_configured_drive_offers_connection` (AC-73 : `can_connect`, `drive_available`) ; `test_connection_status_is_personal` (`connected` avec adresse, `not_connected`).
  - Code : `app/services/drive_connections.py` (créé ; demande liée à la session, à usage unique, 10 min, consommée avant tout appel à Google ; écriture de la connexion avec un nouveau `connection_id`) ; `app/api/routes/drive.py` (créé : `POST /drive/authorizations`, `GET /drive/authorize`, `GET /drive/callback`, `GET /drive/connection`) ; `app/main.py` (routeur, client Google partagé, `AccessTokens`) ; `tests/route_requests.py` ; `tests/api/test_route_protection.py` (inventaire) ; `ev/test_surface.py`.
  - Fichiers : `app/services/drive_connections.py`, `app/api/routes/drive.py`, `app/main.py`, `tests/api/test_drive_connection.py`, `tests/route_requests.py`, `tests/api/test_route_protection.py`, `ev/test_surface.py`.
  - Fin : tests verts ; balayages CSRF et anonyme verts sur les nouvelles routes.

- [x] **T024** `backend` — Retours refusés : autre compte, réponse forgée ou rejouée, refus, autorisation partielle
  - Sous-agent : `backend-engineer` · Dépend de : T023 · Couvre : AC-3, AC-4 ; FR-3, FR-4, FR-56 (journal de sécurité)
  - Tests d'abord, dans `tests/api/test_drive_connection.py` : `test_other_google_account_is_refused_and_revoked` (AC-3 : message explicite, rien de conservé, révocation reçue par le faux Google, `drive_wrong_account` sans jeton) ; `test_bad_callback_is_refused_without_trace[forge-rejeu-autre_session-perimee]` ; `test_refused_or_partial_consent_creates_nothing[refus-partiel]` (résultats `denied` et `partial`, distincts) ; `test_admin_policy_gives_blocked` ; `test_callback_results_are_a_closed_list`.
  - Code : `app/services/drive_connections.py`, `app/api/routes/drive.py`.
  - Fichiers : `app/services/drive_connections.py`, `app/api/routes/drive.py`, `tests/api/test_drive_connection.py`.
  - Fin : tests verts.

- [x] **T025** `backend` — Déconnexion
  - Sous-agent : `backend-engineer` · Dépend de : T024 · Couvre : AC-6 (jeton détruit, révocation, échec de révocation) ; FR-9
  - Tests d'abord, dans `tests/api/test_drive_connection.py` : `test_disconnect_destroys_token_and_revokes` ; `test_disconnect_survives_revocation_failure` (jeton détruit, `drive_revocation_failed` sans jeton) ; `test_disconnect_is_allowed_to_a_guest` (`drive:manage_own`) ; `test_disconnect_is_idempotent`. La suspension des branchements et l'effacement du cache arrivent en T031 ; l'effet sur la question suivante en T048.
  - Code : `DELETE /drive/connection` (ligne et cache mémoire effacés dans la transaction, révocation après validation).
  - Fichiers : `app/services/drive_connections.py`, `app/api/routes/drive.py`, `tests/api/test_drive_connection.py`, `tests/route_requests.py`, `tests/api/test_route_protection.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T026** `backend` — Jeton jamais en clair, déchiffrement impossible, « à renouveler », sélecteur de dossiers
  - Sous-agent : `backend-engineer` · Dépend de : T025 · Couvre : AC-2, AC-7 (volet API), AC-8 (clé changée) ; FR-5, FR-6, FR-8, FR-60 (données du sélecteur) ; précision 11, Q5 du plan
  - Tests d'abord :
    - `tests/services/test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear` (le jeton reconnaissable du faux Google n'apparaît dans aucune table lue sans filtre ni dans aucun fichier de données du test ; **moyen de lecture sans RLS à confirmer, voir RP1**) ;
    - `tests/api/test_drive_connection.py::test_undecryptable_token_marks_reconnect_required` (aucune erreur 500) ; `::test_refused_refresh_token_marks_reconnect_required` (première utilisation : `/drive/folders`) ;
    - `tests/api/test_drive_folders.py::test_folders_are_read_with_my_own_token[mon_drive-partages_avec_moi-drives_partages-dossier]` ; `::test_folders_need_a_usable_connection[non_connecte-a_renouveler]` ; `::test_unknown_folder_is_not_found`.
  - Code : `GET /drive/folders` ; statut « à renouveler » sur `invalid_grant` et sur chiffré illisible.
  - Fichiers : `app/services/drive_connections.py`, `app/api/routes/drive.py`, `tests/services/test_drive_tokens.py`, `tests/api/test_drive_connection.py`, `tests/api/test_drive_folders.py` (créé), `tests/conftest.py` (lecture sans RLS, selon RP1), `tests/route_requests.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **Fin de phase 6** : `.\scripts\check.ps1` vert (2026-12-16 : 3 089 passed, 39 skipped ; vitest 354).

---

## Phase 7 : Branchements

Objectif : brancher, lister, débrancher, resynchroniser, reprendre, et les suspensions immédiates provoquées par l'API. Phase séquentielle : `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py` et `tests/api/test_drive_mounts.py` sont communs.

- [x] **T027** `backend` — Brancher et lister
  - Sous-agent : `backend-engineer` · Dépend de : T026 · Couvre : AC-10 (volet API), AC-11, AC-12 ; FR-10, FR-11, FR-56 ; plan « Branchements »
  - Tests d'abord, dans `tests/api/test_drive_mounts.py` (créé) : `test_mount_creates_holder_first_sync_and_audit` (volet API : titulaire Carole, première synchronisation demandée, `next_sync_at` calculé, audit `drive_mount.created` sans le nom du dossier, vérifié avec un nom reconnaissable ; volet worker complété en T034) ; `test_reader_cannot_mount` ; `test_editor_without_drive_is_asked_to_connect` ; `test_unreachable_folders_get_the_same_answer[prive-inexistant-pas_un_dossier-corbeille]` (réponse identique, rien de créé) ; `test_admin_non_member_and_other_org_cannot_mount` ; `test_mounts_are_listed_to_base_members`.
  - Code : `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py` (créés ; `GET` et `POST /knowledge-bases/{kb_id}/drive-mounts`) ; `app/main.py` (inclus avant `knowledge_bases`) ; `tests/factories.py` (`world.mount(kb, folder, by)`) ; `tests/route_requests.py` ; `tests/api/test_route_protection.py` ; `ev/test_surface.py`.
  - Fichiers : ci-dessus et `tests/api/test_drive_mounts.py`.
  - Fin : tests verts.

- [x] **T028** `backend` — Recouvrement, racines, limite de branchements, Drives partagés et « Ordinateurs »
  - Sous-agent : `backend-engineer` · Dépend de : T027 · Couvre : AC-13 (refus), AC-29 (11ᵉ branchement), AC-34 (branchement) ; FR-13, FR-30, FR-33 ; U10, Q5 du plan
  - Tests d'abord, dans `tests/api/test_drive_mounts.py` : `test_overlap_and_roots_are_refused[meme_dossier-sous_dossier-dossier_parent-racine_mon_drive-racine_drive_partage]` ; `test_eleventh_mount_is_refused` ; `test_shared_drive_and_computers_folders_can_be_mounted` (« Ordinateurs » par identifiant collé) ; `test_same_folder_can_be_mounted_on_another_base` (accepté ; l'indépendance des documents est prouvée en T037).
  - Code : chaîne des ancêtres (bornée), `ancestor_ids`, verrou de la base, `UNIQUE`.
  - Fichiers : `app/services/drive_mounts.py`, `tests/api/test_drive_mounts.py`.
  - Fin : tests verts.

- [x] **T029** `backend` — Statut, compteurs et débranchement
  - Sous-agent : `backend-engineer` · Dépend de : T028 · Couvre : AC-25, AC-14 ; FR-14, FR-24, FR-56
  - Tests d'abord, dans `tests/api/test_drive_mounts.py` : `test_mount_status_and_counters[en_cours-a_jour-retarde-suspendu]` (statut calculé, date de la dernière réussite, `retry_at`, `purge_on`, compteurs indexés, en attente, en erreur, ignorés par raison ; états posés en base par une aide de `factories.py`) ; `test_reader_cannot_unmount` ; `test_unmount_deletes_documents_really_and_writes_nothing_to_drive` (suppression réelle de la 004, AC-40 ; aucune écriture reçue par le faux Drive ; audits `drive_mount.deleted` et `drive_document.deleted` raison `unmounted`).
  - Code : `DELETE /knowledge-bases/{kb_id}/drive-mounts/{mount_id}` ; calcul du statut ; `tests/factories.py` (`seed_drive_documents`).
  - Fichiers : `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py`, `tests/api/test_drive_mounts.py`, `tests/factories.py`, `tests/route_requests.py`, `tests/api/test_route_protection.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T030** `backend` — « Resynchroniser maintenant » et reprise d'un branchement suspendu (routes)
  - Sous-agent : `backend-engineer` · Dépend de : T029 · Couvre : AC-24, AC-18 (volet API de la reprise) ; FR-17, FR-26
  - Tests d'abord, dans `tests/api/test_drive_mounts.py` : `test_manual_resync_rules` (ordre : suspendu → 409 avec raison ; déjà en attente → `already_pending`, rien de créé ; 14 min 59 s → 429 avec délai restant ; 15 min → accepté ; Lectrice → refusé ; audit `drive_mount.sync_requested`) ; `test_takeover_rules[non_suspendu-non_connecte-dossier_inaccessible-accepte]` (nouveau titulaire, `reconcile_pending`, audit `drive_mount.taken_over` avec ancienne et nouvelle titulaires ; la synchronisation avec la nouvelle connexion est prouvée en T042).
  - Code : `POST …/sync`, `POST …/takeover`.
  - Fichiers : `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py`, `tests/api/test_drive_mounts.py`, `tests/route_requests.py`, `tests/api/test_route_protection.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T031** `backend` — Suspensions immédiates provoquées par l'API ; renouvellement
  - Sous-agent : `backend-engineer` · Dépend de : T030 · Couvre : AC-18 (causes provoquées par l'API), AC-6 (branchements suspendus, cache effacé) ; FR-9, FR-17 ; précision 8
  - Tests d'abord : `tests/api/test_drive_mounts.py::test_api_events_suspend_mounts_immediately[deconnexion-retrogradee_lectrice-retiree_de_la_base-retiree_de_l_organisation-devenue_invitee]` (raison fermée, `purge_at` à 30 jours, audit `drive_mount.suspended` ; les membres voient la raison, jamais l'adresse ni l'état de la connexion) ; `::test_renewal_requests_a_sync_of_suspended_mounts` ; `tests/api/test_drive_connection.py::test_disconnect_suspends_my_mounts_and_clears_my_checks` (dans chaque organisation de la personne).
  - Code : `app/services/knowledge_bases.py` (`change_member_role`, `remove_member`, `revoke_all_memberships`) ; `app/services/drive_connections.py` (déconnexion, renouvellement) ; `app/services/drive_mounts.py` (suspension commune).
  - Fichiers : `app/services/knowledge_bases.py`, `app/services/drive_connections.py`, `app/services/drive_mounts.py`, `tests/api/test_drive_mounts.py`, `tests/api/test_drive_connection.py`.
  - Fin : tests verts ; tests de la 004 sur les membres de base verts.

- [x] **Fin de phase 7** : `.\scripts\check.ps1` vert (2026-12-16 : 3 170 passed, 39 skipped ; vitest 359).

---

## Phase 8 : Synchronisation (worker)

Objectif : réserver un branchement, vérifier son titulaire, refléter le dossier, traiter le contenu par la file de la 004, suivre les changements, remplacer, retarder, purger. Phase séquentielle : `app/ingestion/drive_sync.py`, `app/ingestion/worker.py`, `tests/ingestion/test_drive_sync.py` et `tests/ingestion/test_drive_content.py` sont communs.

- [x] **T032** `backend` — Boucle du worker et contrôle du titulaire (avec la migration 0007 et l'ordre des statuts, décisions du 2026-12-17)
  - Sous-agent : `backend-engineer` · Dépend de : T031, T008 · Couvre : AC-18 (causes constatées par le worker, reprise d'elle-même), AC-8 (worker) ; FR-17, FR-23 ; plan « Boucle », étape 1 ; voir RP2
  - Tests d'abord :
    - `tests/ingestion/test_drive_suspension.py::test_holder_loss_suspends_without_using_the_connection[deconnexion-a_renouveler-retrogradee-retiree-acces_dossier]` (raison, `purge_at`, tâches de contenu mises de côté, visible des membres ; aucune autre demande au faux Drive avec le jeton d'Eve pour ce branchement, voir RP2 pour `acces_dossier` ; le volet « Frank n'y accède toujours pas » est ajouté en T047) ; `::test_renewal_resumes_sync_on_its_own` (`drive_mount.resumed`) ;
    - `tests/ingestion/test_drive_sync.py::test_worker_runs_without_drive_configuration` (aucun branchement réservé, `drive_unavailable` journalisé une fois) ; `::test_holder_connection_is_read_under_worker_rls` ;
    - `tests/db/test_db_roles.py` (droits exacts du worker, colonnes comprises) et `tests/db/test_isolation.py` (le worker ne voit ni un membre non titulaire, ni un titulaire d'une autre base ou d'une autre organisation) ;
    - `tests/api/test_drive_mounts.py::test_delayed_shows_before_requested_or_pending`.
  - Code : `app/ingestion/drive_sync.py` (créé : réservation, titulaire, suspension, reprise) ; `app/ingestion/worker.py` (tour : tâche de contenu, puis branchement ; `AccessTokens` du worker) ; `tests/ingestion/conftest.py` et `tests/factories.py` (`world.sync()`).
  - Fichiers : `app/ingestion/drive_sync.py`, `app/ingestion/worker.py`, `tests/ingestion/test_drive_suspension.py`, `tests/ingestion/test_drive_sync.py` (créés), `tests/ingestion/conftest.py`, `tests/factories.py`.
  - Fin : tests verts ; `tests/ingestion/test_worker.py` (004) vert.

- [x] **T033** `backend` — Réconciliation : premier parcours, périmètre, droits copiés
  - Sous-agent : `backend-engineer` · Dépend de : T032 · Couvre : AC-10 (documents « en attente »), AC-34 (raccourcis) ; FR-20, FR-25 (refus d'après les métadonnées), FR-33, FR-36 ; P6, P7, étapes 2, 4 et 6
  - Tests d'abord, dans `tests/ingestion/test_drive_sync.py` : `test_first_sync_mirrors_the_folder` (jeton de départ pris avant le parcours ; arborescence, chemins, profondeur ; documents « en attente » et tâches de contenu) ; `test_copied_acl[utilisateurs-groupe-domaine-lien-liste_invisible]` (`acl_uncertain`) ; `test_metadata_refusals_are_ignored_without_download[natif_non_retenu-extension-taille]` ; `test_shortcuts_are_not_followed` (aucune demande pour leurs cibles, ni document, ni compte) ; `test_names_are_truncated_and_stored_as_data`.
  - Code : `app/ingestion/drive_sync.py` (parcours en largeur reprenable, génération, suppression des éléments non revus à la fin).
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_sync.py`.
  - Fin : tests verts.

- [x] **T034** `backend` — Contenu d'un fichier ordinaire : téléchargement, contrôles, lecture, aucune copie
  - Sous-agent : `backend-engineer` · Dépend de : T033, T011 · Couvre : AC-10 (« indexé »), AC-28 (lecture sans réseau), AC-30, AC-34 (Drive partagé et « Ordinateurs » synchronisés), AC-48 (aucune copie) ; FR-23, FR-25, FR-31, FR-49 ; P8, précision 1
  - Tests d'abord :
    - `tests/api/test_drive_mounts.py::test_mount_creates_holder_first_sync_and_audit` complété (en attente puis indexé) ;
    - `tests/ingestion/test_drive_content.py::test_first_sync_indexes_every_file` ; `::test_refused_files_are_ignored_with_reason` (AC-30 : exécutable renommé, ZIP, `.doc`, 100 Mo plus un octet ignorés avec leur raison ; DOCX trop décompressé « en erreur », « contenu dangereux » ; rien de conservé ; compteurs par raison) ; `::test_reading_a_drive_file_opens_no_connection` ; `::test_staging_sweep_removes_old_drive_files` ;
    - `tests/api/test_drive_documents.py::test_no_copy_of_drive_files_remains[indexe-en_erreur]` (créé) ;
    - `tests/ingestion/test_drive_sync.py::test_shared_drive_and_computers_folders_are_synchronized`.
  - Code : `app/ingestion/drive_fetch.py` (`fetch` dans `STAGING_DIR/drive/<org>/<document>.<ext>`, coupure à la limite) ; branche Drive de `Worker._process` ; `app/ingestion/jobs.py` (`start`, `write_result` étendus) ; `finally` et balayage du transit Drive.
  - Fichiers : `app/ingestion/drive_fetch.py`, `app/ingestion/worker.py`, `app/ingestion/jobs.py`, `tests/ingestion/test_drive_content.py` (créé), `tests/api/test_drive_documents.py` (créé), `tests/api/test_drive_mounts.py`, `tests/ingestion/test_drive_sync.py`.
  - Fin : tests verts ; tests du worker de la 004 verts.

- [x] **T035** `backend` — Fichiers natifs : exports OOXML, empreinte, retrait des annotations dans l'enfant
  - Sous-agent : `backend-engineer` · Dépend de : T034, T010 · Couvre : AC-31, AC-32 (intégration), socle d'AC-19 ; FR-19, FR-32, FR-34 ; P9, P10, G3
  - Tests d'abord, dans `tests/ingestion/test_drive_content.py` : `test_native_files_are_exported_to_ooxml[document-presentation-feuille]` (demandes d'export DOCX, PPTX, XLSX, jamais CSV ; passages avec section, diapositive ou feuille, les deux feuilles de « Tarifs » ; structure scriptée par `FakeReader`) ; `test_other_native_types_are_ignored_without_export[formulaire-dessin-site]` ; `test_refused_export_is_ignored` (« export impossible ») ; `test_export_comments_never_reach_passages` (le `FakeReader` n'est scripté que pour l'empreinte du paquet **nettoyé** : un paquet non nettoyé lève `UnscriptedContent`) ; `test_unchanged_export_is_not_read_again` (empreinte égale : aucune lecture ni vecteur).
  - Code : `app/ingestion/drive_fetch.py` (export) ; `app/ingestion/reader_process.py` (`ooxml_annotations.strip` après les prétests, pour les seuls exports natifs) ; `app/ingestion/worker.py`.
  - Fichiers : `app/ingestion/drive_fetch.py`, `app/ingestion/reader_process.py`, `app/ingestion/worker.py`, `tests/ingestion/test_drive_content.py`.
  - Fin : tests verts ; `tests/ingestion/test_reader_process.py` vert.

- [x] **T036** `backend` — Limites de volume et homonymes
  - Sous-agent : `backend-engineer` · Dépend de : T035 · Couvre : AC-29 (fichiers, profondeur, valeur de l'opérateur), AC-27 ; FR-29, FR-30 ; étape 5 (voir RP6)
  - Tests d'abord, dans `tests/ingestion/test_drive_sync.py` : `test_file_count_limit` (limite abaissée à 5 fichiers, décision RP6 du 2026-12-16 : 5 indexés, le 6ᵉ non, rien n'est supprimé, statut de limite atteinte ; la valeur par défaut de 5 000 est prouvée par `tests/test_config.py::test_drive_limit_defaults`) ; `test_depth_limit[20-21]` ; `test_operator_limit_applies` ; `test_drive_homonyms_and_identical_contents_coexist` (deux « Note.pdf » Drive et un « Note.pdf » déposé coexistent, distingués par leur chemin ; un second dépôt reste refusé, AC-28 de la 004).
  - Code : `app/ingestion/drive_sync.py` (`limit_reached`).
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_sync.py`.
  - Fin : tests verts.

- [x] **T037** `backend` — Changements incrémentaux
  - Sous-agent : `backend-engineer` · Dépend de : T036 · Couvre : AC-19, AC-21, AC-13 (deux bases indépendantes) ; FR-19, FR-20, FR-36, FR-56 ; P7, étapes 3, 4 et 7
  - Tests d'abord :
    - `tests/ingestion/test_drive_sync.py::test_change_actions_are_pure[ajout-contenu-nom-deplacement-partages-corbeille-suppression-sortie-removed-raccourci-hors_perimetre]` (unitaire) ; `::test_only_content_changes_are_read` (AC-19 : lecteur appelé pour le seul fichier au contenu changé ; renommé et partages mis à jour sans relecture ni vecteur ; sept autres intacts) ; `::test_sync_follows_additions_deletions_moves_and_lost_access` (AC-21 : suppression réelle, fichier déplacé dans « Archives » sans relecture, audit `drive_mount.sync_completed` avec compteurs et sans noms, `drive_document.deleted` avec raison fermée) ;
    - `tests/api/test_drive_mounts.py::test_same_folder_on_two_bases_is_independent`.
  - Code : `app/ingestion/drive_sync.py` (`changes.list`, filtre de périmètre, une transaction par page avec son jeton).
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_sync.py`, `tests/api/test_drive_mounts.py`.
  - Fin : tests verts.

- [x] **T038** `backend` — Idempotence et reprise après interruption
  - Sous-agent : `backend-engineer` · Dépend de : T037 · Couvre : AC-20 ; FR-22
  - Tests d'abord, dans `tests/ingestion/test_drive_sync.py` : `test_sync_without_changes_reads_and_writes_nothing` (deux synchronisations : aucune lecture, aucun vecteur, aucune écriture de passage, état identique) ; `test_interrupted_sync_resumes_without_duplicates[parcours-changements-contenu]` (plantage simulé à mi-chemin ; état final identique à une synchronisation sans interruption) ; `test_refused_page_token_triggers_reconciliation`.
  - Code : `app/ingestion/drive_sync.py` (au besoin).
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_sync.py`.
  - Fin : tests verts.

- [x] **T039** `backend` — Remplacement d'un document modifié ; report d'une tâche de contenu
  - Sous-agent : `backend-engineer` · Dépend de : T038 · Couvre : AC-22 ; FR-21, FR-28 ; P8, étapes 1, 3, 7, 8 du contenu
  - Tests d'abord :
    - `tests/ingestion/test_drive_content.py::test_replacement_never_mixes_versions` (lecteur factice bloqué : recherche d'Eve sur l'ancienne version seulement ; après déblocage, la nouvelle seulement ; jamais de mélange ni d'absence) ; `::test_unreadable_new_version_removes_old_passages` (« fichier protégé par mot de passe ») ; `::test_google_failure_keeps_old_version_and_delays` ;
    - `tests/ingestion/test_jobs.py::test_deferred_job_consumes_no_attempt` (`available_at`, `deferrals`).
  - Code : `app/ingestion/jobs.py` (`start` laisse `indexed`, `defer`, remplacement d'un bloc) ; `app/ingestion/worker.py`.
  - Fichiers : `app/ingestion/jobs.py`, `app/ingestion/worker.py`, `tests/ingestion/test_drive_content.py`, `tests/ingestion/test_jobs.py`.
  - Fin : tests verts.

- [x] **T040** `backend` — Pannes et quotas de Google : retard sans perte
  - Sous-agent : `backend-engineer` · Dépend de : T039 · Couvre : AC-26 ; FR-24 (« retardé »), FR-28 ; étape 8
  - Tests d'abord, dans `tests/ingestion/test_drive_sync.py` : `test_quota_and_outage_delay_without_loss` (« quota dépassé » puis « indisponible » : rien de supprimé, « retardé », délai `min(2^n × 5 min, 6 h)`, audit `drive_mount.sync_delayed`, jeton de la dernière page gardé ; reprise normale ensuite) ; `test_delayed_status_shows_retry_at`.
  - Code : `app/ingestion/drive_sync.py`.
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_sync.py`.
  - Fin : tests verts.

- [x] **T041** `backend` — Synchronisation quotidienne, rattrapage, suppression d'une base
  - Sous-agent : `backend-engineer` · Dépend de : T040, T009 · Couvre : AC-23, AC-15 ; FR-14, FR-18, FR-27
  - Tests d'abord :
    - `tests/ingestion/test_drive_schedule.py::test_every_active_mount_syncs_once_in_the_window[hiver-ete]` (worker, horloge de test) ; `::test_missed_days_sync_once` (trois jours manqués : une seule synchronisation) ; `::test_operator_hour_applies_and_no_org_setting_exists` (aucune route ni colonne d'organisation ne règle l'heure) ;
    - `tests/api/test_drive_mounts.py::test_base_deletion_removes_mounts_and_stops_syncs` (à l'heure suivante, aucune demande au faux Drive).
  - Code : `app/ingestion/drive_sync.py` (`next_sync_at` à la fin d'une synchronisation et à la création) ; `app/services/drive_mounts.py` au besoin.
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_schedule.py`, `tests/api/test_drive_mounts.py`.
  - Fin : tests verts.

- [x] **T042** `backend` — Reprise par un autre titulaire ; purge après 30 jours
  - Sous-agent : `backend-engineer` · Dépend de : T041 · Couvre : AC-18 (reprise, 30 jours) ; FR-17 ; étapes 2 et 9
  - Tests d'abord, dans `tests/ingestion/test_drive_suspension.py` : `test_takeover_makes_new_holder_and_is_audited` (réconciliation avec le jeton de Carole, aucun avec celui d'Eve) ; `test_suspended_mount_is_purged_after_30_days` (30 jours moins une minute : documents présents ; 30 jours : suppression réelle, branchement retiré, audits `drive_mount.purged` et `drive_document.deleted` raison `purged`) ; `test_suspended_status_shows_the_purge_date`.
  - Code : `app/ingestion/drive_sync.py` (motif `purge`).
  - Fichiers : `app/ingestion/drive_sync.py`, `tests/ingestion/test_drive_suspension.py`.
  - Fin : tests verts.

- [x] **Fin de phase 8** : `.\scripts\check.ps1` vert (2026-12-17 : 3 270 passed, 39 skipped ; vitest 363).

---

## Phase 9 : Intersection dans la recherche (services)

Objectif : le pré-filtre dans la requête SQL, la vérification en direct avec le jeton de la personne qui lit, le cache, les bornes, le remplacement des passages exclus, les compteurs et les avertissements, au niveau des services. Phase séquentielle : `app/services/search.py`, `app/services/drive_access.py` et `tests/services/test_drive_access.py` sont communs.

- [x] **T043** `backend` — Pré-filtre dans la requête SQL ; chemin Drive des passages
  - Sous-agent : `backend-engineer` · Dépend de : T042 · Couvre : AC-35 (volet service), AC-34 (fichier d'un propriétaire extérieur) ; FR-37, FR-52 ; P11
  - Tests d'abord :
    - `tests/services/test_search.py::test_prefilter_keeps_named_or_uncertain_drive_files[nomme-groupe-domaine-lien-incomplet-autre_personne]` ; `::test_no_drive_passage_without_a_reader` ; `::test_prefilter_runs_inside_the_sql` (**garde vue rouge** : prédicat muté en `true`, test rouge) ; `::test_uploaded_documents_are_unchanged` ; `::test_drive_path_is_returned` ;
    - `tests/ingestion/test_drive_sync.py::test_external_owner_file_is_indexed_under_intersection`.
  - Code : `app/services/search.py` (`DriveReader`, jointure de `_citable_chunks`, `still_citable`) ; `app/schemas/search.py` et `app/schemas/agents.py` (`drive_path`) ; types de `../frontend/src/lib/api.ts`.
  - Fichiers : `app/services/search.py`, `app/schemas/search.py`, `app/schemas/agents.py`, `tests/services/test_search.py`, `tests/ingestion/test_drive_sync.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; tests de recherche de la 004 verts.

- [x] **T044** `backend` — Vérification en direct, cache de 5 minutes, bornes de 20 fichiers et 3 secondes
  - Sous-agent : `backend-engineer` · Dépend de : T043 · Couvre : AC-42 et AC-43 (volet service) ; FR-38 à FR-41, FR-44 ; P12
  - Tests d'abord, dans `tests/services/test_drive_access.py` (créé) : `test_check_uses_the_readers_own_token` (jeton lu sur sa propre ligne, sous RLS personnel) ; `test_cache_is_per_person_file_and_connection` (positif et négatif, 5 min, `connection_id`) ; `test_at_most_twenty_distinct_files_in_search_order` ; `test_budget_of_three_seconds_excludes_late_answers` (**garde vue rouge** : budget retiré, test rouge) ; `test_unverified_files_are_not_cached` ; `test_at_most_four_checks_in_parallel` ; `test_no_database_connection_is_held_during_google_calls`.
  - Code : `app/services/drive_access.py` (créé : vérificateur, cache `drive_access_checks`).
  - Fichiers : `app/services/drive_access.py`, `tests/services/test_drive_access.py` (créés).
  - Fin : tests verts.

- [x] **T045** `backend` — `readable_passages` : remplacement, compteurs d'usage, avertissements sans oracle
  - Sous-agent : `backend-engineer` · Dépend de : T044 · Couvre : AC-43 (pagination), AC-40 et AC-60 (volet service) ; FR-41 à FR-43, FR-57 ; précisions 3 et 4
  - Tests d'abord, dans `tests/services/test_drive_access.py` : `test_paging_stops_and_is_bounded` (au plus 1 + 20 + 1 requêtes SQL ; arrêt à k passages autorisés ou faute de candidats) ; `test_excluded_passages_are_replaced_in_search_order` ; `test_usage_counts_without_names` (passages Drive fournis, écartés par le pré-filtre (comptage SQL) et par la vérification, nombre et durée des vérifications, état de la connexion) ; `test_notice[non_connecte-a_renouveler-indisponible-injoignable-aucune]` (jeton d'accès demandé quelle que soit la question) ; `test_notice_needs_a_base_with_a_mount`.
  - Code : `app/services/drive_access.py` (`readable_passages`, `Retrieval`).
  - Fichiers : `app/services/drive_access.py`, `tests/services/test_drive_access.py`.
  - Fin : tests verts.

- [x] **Fin de phase 9** : `.\scripts\check.ps1` vert (2026-12-17 : 3 299 passed, 39 skipped ; vitest 363).

---

## Phase 10 : Routes — intersection sur tous les chemins de lecture, documents, gestion, journaux, matrices

Objectif : brancher l'intersection sur l'agent RAG, la recherche directe, les citations, les listes et le lien ; modifier les routes de documents et la vue de gestion ; prouver permissions, isolation et journaux. L'agent `rag` reste inchangé (aucun outil, même prompt, `RAG_PROMPT_VERSION` inchangée). Phase séquentielle : `tests/api/test_drive_intersection.py` et `app/api/routes/agents.py` sont communs à T046 à T049.

- [x] **T046** `agent` — Agent RAG : recherche avec intersection, avertissement Drive
  - Sous-agent : `agent-engineer` · Dépend de : T045 · Couvre : AC-35 (RAG), AC-36, AC-40, AC-45, AC-2 (vérification avec la bonne clé), AC-8 (aucun passage Drive sans configuration) ; FR-35, FR-38, FR-39, FR-43, FR-44 ; plan « Conception de l'agent »
  - Tests d'abord, dans `tests/api/test_drive_intersection.py` (créé) : `test_prefilter_drops_unshared_file_before_model_and_google[rag]` ; `test_live_check_uses_only_the_readers_token` ; `test_reader_without_usable_connection_gets_uploads_and_notice[non_connecte-a_renouveler]` ; `test_google_receives_only_file_ids_and_the_readers_token` ; `test_right_key_allows_a_live_check` ; `test_no_drive_passage_without_configuration` ; tests de l'agent `rag` de la 004 verts (prompt et version inchangés).
  - Code : `app/api/routes/agents.py` (`_rag_context` : `RagContext.search` par `readable_passages`, `still_citable` limité aux fichiers autorisés pendant ce message ; `RagResult.drive_notice` ; événement `notice` `drive_excluded`, une fois, avant `step`) ; `app/schemas/agents.py` ; types de `../frontend/src/lib/api.ts`.
  - Fichiers : `app/api/routes/agents.py`, `app/schemas/agents.py`, `tests/api/test_drive_intersection.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts.

- [x] **T047** `agent` — Révocation, groupes, appartenance à la base, refus par défaut, cache
  - Sous-agent : `agent-engineer` · Dépend de : T046 · Couvre : AC-37, AC-38, AC-39, AC-41, AC-42, AC-18 (intersection des documents d'un branchement suspendu) ; FR-35, FR-39, FR-40, FR-45, FR-46
  - Tests d'abord, dans `tests/api/test_drive_intersection.py` : `test_revoked_share_applies_within_five_minutes` ; `test_group_share_is_decided_by_the_live_check` ; `test_drive_access_without_base_membership_gives_nothing` ; `test_every_doubtful_answer_excludes[refus-introuvable-corbeille-erreur-inattendue-incomplete-delai]` ; `test_access_cache_is_per_person_and_five_minutes[positif-negatif]` ; `test_known_events_bypass_the_cache[retrait_base-deconnexion]` ; volet ajouté à `tests/ingestion/test_drive_suspension.py::test_holder_loss_suspends_without_using_the_connection` (Frank n'accède toujours pas).
  - Code : corrections éventuelles dans `app/services/drive_access.py` et `app/api/routes/agents.py`.
  - Fichiers : `tests/api/test_drive_intersection.py`, `tests/ingestion/test_drive_suspension.py`, `app/services/drive_access.py`, `app/api/routes/agents.py`.
  - Fin : tests verts.

- [x] **T048** `agent` — Remplacement des exclus, bornes, non-révélation, déconnexion et renouvellement
  - Sous-agent : `agent-engineer` · Dépend de : T047 · Couvre : AC-43, AC-44 (RAG), AC-6 (question suivante sans document Drive), AC-7 (renouvellement) ; FR-8, FR-9, FR-41, FR-42
  - Tests d'abord : `tests/api/test_drive_intersection.py::test_excluded_passages_are_replaced` ; `::test_at_most_twenty_files_checked[20-25]` ; `::test_check_budget_is_three_seconds` ; `::test_excluded_document_leaves_no_trace[rag]` (deux bases identiques sauf un document exclu : étapes, compteurs, avertissements, réponse, citations, issue identiques) ; `::test_disconnected_reader_gets_no_drive_passage_despite_cache` ; `tests/api/test_drive_connection.py::test_renewal_restores_drive_passages_and_keeps_mounts`.
  - Code : corrections éventuelles.
  - Fichiers : `tests/api/test_drive_intersection.py`, `tests/api/test_drive_connection.py`, `app/services/drive_access.py`, `app/api/routes/agents.py`.
  - Fin : tests verts.

- [x] **T049** `agent` — Conversation, confidentialité, injection venue de Drive
  - Sous-agent : `agent-engineer` · Dépend de : T048 · Couvre : AC-50, AC-51, AC-52 ; FR-47, FR-50, FR-51
  - Tests d'abord : `tests/api/test_drive_intersection.py::test_each_message_recomputes_the_intersection` (mémoire persistée sans texte de passage, AC-62 de la 004) ; `::test_external_injection_changes_nothing` (« Note partenaire » d'un compte extérieur, modèle factice qui obéit : périmètre, modèle et jeton d'Eve inchangés ; image ni chargée ni cliquable, `AnswerText.test.tsx` existant) ; `tests/api/test_rag_confidentiality.py::test_drive_documents_follow_confidential_rules` (« RH » confidentielle : seul le modèle local).
  - Code : aucun attendu (corrections éventuelles).
  - Fichiers : `tests/api/test_drive_intersection.py`, `tests/api/test_rag_confidentiality.py`.
  - Fin : tests verts.

- [x] **T050** `backend` — Recherche directe et journal d'usage
  - Sous-agent : `backend-engineer` · Dépend de : T049 · Couvre : AC-35 (recherche), AC-44 (recherche), AC-47, AC-60 ; FR-46, FR-57
  - Tests d'abord : `tests/api/test_drive_intersection.py::test_prefilter_drops_unshared_file_before_model_and_google[recherche]` ; `::test_excluded_document_leaves_no_trace[recherche]` ; `::test_direct_search_obeys_the_same_rules[pre_filtre-revocation-groupe-sans_connexion]` ; `tests/api/test_model_usage_log.py::test_rag_and_search_usage_count_drive_checks` (aucun nom, chemin, question ni texte).
  - Code : `app/api/routes/search.py` (`readable_passages` avec `k = limit`, `drive_notice`) ; `app/schemas/search.py` (`SearchResults.drive_notice`) ; `app/services/model_gateway.py` (champs Drive de `agent.run` et `knowledge_base.search`) ; types de `../frontend/src/lib/api.ts`.
  - Fichiers : `app/api/routes/search.py`, `app/schemas/search.py`, `app/services/model_gateway.py`, `tests/api/test_drive_intersection.py`, `tests/api/test_model_usage_log.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts.

- [x] **T051** `agent` — Ouverture d'une citation Drive
  - Sous-agent : `agent-engineer` · Dépend de : T050 · Couvre : AC-46 ; FR-46, FR-48
  - Tests d'abord : `tests/api/test_drive_intersection.py::test_reopened_citation_rechecks_drive[acces_retire-document_supprime]` (« accès retiré » sans texte après retrait du partage et cache expiré ; « document supprimé » après synchronisation).
  - Code : `app/services/conversations.py` (`open_citation` : SQL avec pré-filtre, puis vérification, cache permis) ; `app/api/routes/conversations.py`.
  - Fichiers : `app/services/conversations.py`, `app/api/routes/conversations.py`, `tests/api/test_drive_intersection.py`.
  - Fin : tests verts ; tests de citations de la 004 verts.

- [x] **T052** `backend` — Documents : liste des déposés, suppression individuelle refusée, original introuvable, quota
  - Sous-agent : `backend-engineer` · Dépend de : T051 · Couvre : AC-16, AC-48 (original), AC-29 (stockage des originaux) ; FR-15, FR-30, FR-49, FR-61 ; précisions 5 et 7
  - Tests d'abord, dans `tests/api/test_drive_documents.py` : `test_document_list_holds_uploads_only` (`source: "upload"`) ; `test_drive_document_cannot_be_deleted_individually` (intersection, puis 409 `drive_document_not_deletable` ; sans intersection : 404) ; `test_drive_original_download_is_refused` (404 identique à un document inexistant) ; `test_drive_documents_do_not_use_storage_quota`.
  - Code : `app/services/documents.py`, `app/api/routes/documents.py`, `app/schemas/documents.py` (`source`) ; types de `../frontend/src/lib/api.ts`.
  - Fichiers : `app/services/documents.py`, `app/api/routes/documents.py`, `app/schemas/documents.py`, `tests/api/test_drive_documents.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `tests/api/test_documents_lifecycle.py` (004) vert.

- [x] **T053** `backend` — Fichiers d'un branchement et lien « ouvrir dans Drive »
  - Sous-agent : `backend-engineer` · Dépend de : T052 · Couvre : AC-49, AC-48 (lien) ; FR-35, FR-49, FR-61 ; P13, P14, précision 6
  - Tests d'abord, dans `tests/api/test_drive_documents.py` : `test_drive_file_list_obeys_intersection` (Eve voit ses quatre fichiers avec chemin et statut, pas l'avenant ; Bob et Frank aucun nom ; tous trois le nom du dossier et les compteurs ; au plus 20 vérifications par page, réutilisées 5 minutes ; fichier ignoré ou en erreur sous la même règle ; `next_offset` sans nom) ; `test_open_in_drive_after_live_check[eve-frank]` (vérification avec son propre jeton ; Eve reçoit `file_id` ; Frank `access_removed`, sans identifiant).
  - Code : `GET …/drive-mounts/{mount_id}/files`, `GET …/documents/{document_id}/drive-link`.
  - Fichiers : `app/services/drive_access.py`, `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py`, `app/api/routes/documents.py`, `tests/api/test_drive_documents.py`, `tests/route_requests.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **T054** `backend` — Vue de gestion des admins ; confidentialité de la connexion Drive
  - Sous-agent : `backend-engineer` · Dépend de : T053 · Couvre : AC-17, AC-9, AC-55 ; FR-7, FR-16, FR-54
  - Tests d'abord : `tests/api/test_kb_admin.py::test_admin_view_counts_mounts_without_names` (noms reconnaissables absents) ; `tests/api/test_drive_privacy.py::test_org_views_never_show_drive_accounts` (Bob et Alice : membres, bases, administration des bases, journaux ; seule exception : statut « suspendu » et raison) ; `::test_other_org_views_reveal_nothing_of_a_drive_connection` (Carole membre d'Acme et de Globex ; Gina).
  - Code : `app/services/knowledge_bases.py` (vue de gestion) ; `app/schemas/knowledge_bases.py` (`drive_mounts`) ; types de `../frontend/src/lib/api.ts`.
  - Fichiers : `app/services/knowledge_bases.py`, `app/schemas/knowledge_bases.py`, `tests/api/test_kb_admin.py`, `tests/api/test_drive_privacy.py` (créé), `../frontend/src/lib/api.ts`.
  - Fin : tests verts.

- [x] **T055** `backend` — Matrices de permissions, déclaration des permissions, identifiants d'une autre organisation
  - Sous-agent : `backend-engineer` · Dépend de : T054 · Couvre : AC-56, AC-57, AC-54 ; FR-10, FR-53, FR-55
  - Tests d'abord : `tests/api/test_permission_matrix.py::test_matrix` (ligne « Connecter son Drive » : Propriétaire, Admin, Membre ✅ ; Invité ❌) ; `tests/api/test_kb_permission_matrix.py::test_drive_rows[brancher-debrancher-resynchroniser-reprendre-voir]` ; `tests/api/test_route_protection.py::test_drive_routes_declare_expected_permissions` (et `::test_every_route_declares_permission_or_exemption`) ; `tests/api/test_cross_org_ids.py::test_drive_ids_of_another_org_look_nonexistent[lire-fichiers-resynchroniser-reprendre-debrancher-lien]`.
  - Code : aucun attendu (corrections éventuelles).
  - Fichiers : `tests/api/test_permission_matrix.py`, `tests/api/test_kb_permission_matrix.py`, `tests/api/test_route_protection.py`, `tests/api/test_cross_org_ids.py`.
  - Fin : tests verts.

- [x] **T056** `backend` — Journal d'audit et journaux sans secret ni nom
  - Sous-agent : `backend-engineer` · Dépend de : T055 · Couvre : AC-58, AC-59 ; FR-5, FR-56, FR-58
  - Tests d'abord : `tests/api/test_drive_audit.py::test_drive_sequence_is_audited_without_names` (connexion, branchement, synchronisation avec ajouts, modifications, suppressions et ignorés, resynchronisation, suspension, reprise, débranchement, refus : auteur, cible, date, résultat ; aucun nom, chemin, adresse des partages ni jeton ; rien de Globex) ; `tests/api/test_drive_logs.py::test_no_secret_nor_name_in_any_log` (tous les scénarios avec jetons, codes, noms, chemins, adresses et questions reconnaissables : journal de sécurité, `forge.*`, audit, usage, messages d'erreur renvoyés au client).
  - Code : corrections éventuelles.
  - Fichiers : `tests/api/test_drive_audit.py`, `tests/api/test_drive_logs.py` (créés).
  - Fin : tests verts.

- [x] **Fin de phase 10** : toutes les étapes de `check.ps1` vertes (2026-12-17 : 3 404 passed, 39 skipped ; vitest 363 ; pytest relancé seul après la correction de 4 tests).

---

## Phase 11 : Interface

Objectif : client TS, libellés, messages, Mon Drive, section Dossiers Drive, branchement, fichiers Drive et lien, avertissements du chat et de la recherche, vue de gestion et journal. Aucune dépendance nouvelle. Chaque test simule ses requêtes (`mockFetch`) : une requête non simulée fait échouer le test, ce qui prouve qu'aucune ressource distante n'est demandée.

- [x] **T057** `frontend` — `lib/api.ts` : fonctions des routes nouvelles et modifiées ; événement `notice` ; fixtures Drive
  - Sous-agent : `frontend-engineer` · Dépend de : phase 10 · Couvre : constitution VI, socle d'AC-61 à AC-65
  - Tests d'abord : `src/lib/api.test.ts` (une fonction par route : méthode, chemin, `X-Organization-Id` pour les routes d'organisation, CSRF ; `ApiError` lit `reason` et `retryAfterSeconds`) ; `src/lib/sse.test.ts` (`notice` `drive_excluded` validé, `notice` mal formé ignoré).
  - Code : `src/lib/api.ts` ; `src/test/fixtures.ts` (toutes les fixtures Drive de la phase : les tâches suivantes n'y ajoutent rien et gardent leurs fixtures propres dans leur fichier de test).
  - Fichiers : `src/lib/api.ts`, `src/lib/api.test.ts`, `src/lib/sse.test.ts`, `src/test/fixtures.ts`.
  - Fin : `pnpm lint`, `pnpm typecheck`, `pnpm test` verts.

- [x] **T058** `frontend` [P ∥ T059] — `lib/drive.ts` : libellés, validation de l'identifiant, lien « ouvrir dans Drive »
  - Sous-agent : `frontend-engineer` · Dépend de : T057 · Couvre : AC-48 (lien construit par l'interface) ; FR-49, FR-63 ; P13
  - Tests d'abord, dans `src/lib/drive.test.ts` (créé) : libellés en `Record` exhaustifs (statuts, raisons de suspension, limites, raisons d'ignorance) ; « identifiants malformés : aucun lien » (adresse complète vers `attaquant.example`, `/`, `?`, `:`, trop court) ; `driveOpenUrl` construit `https://drive.google.com/open?id=<id>` par `URL` et `searchParams` ; `formatDrivePath`. **Garde vue rouge** : validation retirée, test rouge.
  - Code : `src/lib/drive.ts` (créé).
  - Fichiers : `src/lib/drive.ts`, `src/lib/drive.test.ts`.
  - Fin : verts.

- [x] **T059** `frontend` [P ∥ T058] — Messages d'erreur et d'état de la spec 006
  - Sous-agent : `frontend-engineer` · Dépend de : T057 · Couvre : AC-65 ; FR-63
  - Tests d'abord, dans `src/lib/errors.test.ts` : « codes, raisons et résultats Drive : messages distincts sans texte technique » (paramétré : chaque code nouveau, chaque raison de suspension, chaque raison d'ignorance, chaque résultat `?drive=`, chaque `DriveNotice`, « accès retiré », « document supprimé » ; `drive_sync_too_soon` donne le délai en minutes ; `blocked` nomme l'administrateur du domaine).
  - Code : `src/lib/errors.ts`.
  - Fichiers : `src/lib/errors.ts`, `src/lib/errors.test.ts`.
  - Fin : verts.

- [x] **T060** `frontend` [P ∥ T061, T062] — Mon Drive : statut, connexion, renouvellement, déconnexion
  - Sous-agent : `frontend-engineer` · Dépend de : T058, T059 · Couvre : AC-61, AC-1 (interface), AC-73 (« Drive non disponible ») ; FR-59 ; G1, G2
  - Tests d'abord, dans `src/features/drive/MyDrivePanel.test.tsx` (créé) : « connecter puis statut connecté » (`POST` puis navigation vers le chemin fixe `/api/drive/authorize`) ; « statut, adresse, actions » ; « avertissements du mode test avant la redirection » ; « confirmation de déconnexion » (`alertdialog` qui explique les conséquences) ; « Invité : pas de connexion proposée » ; « Drive non disponible » ; « résultat `?drive=` lu une fois, valeurs fermées, région `role="status"` » ; tout au clavier.
  - Code : `src/features/drive/useDriveConnection.ts`, `MyDrivePanel.tsx`, `useDriveResult.ts` (créés) ; `src/App.tsx` (onglet « Mon Drive », navigation exposée aux avertissements du chat).
  - Fichiers : `src/features/drive/*`, `src/App.tsx`.
  - Fin : verts.

- [x] **T061** `frontend` [P ∥ T060] — Section « Dossiers Drive » de l'écran d'une base
  - Sous-agent : `frontend-engineer` · Dépend de : T058, T059 · Couvre : AC-62, AC-25 (affichage), AC-64 (section), AC-65 (raisons) ; FR-60, FR-63
  - Tests d'abord, dans `src/features/knowledge-bases/DriveMountsSection.test.tsx` (créé) : « liste : titulaire, statut, date, compteurs, raison et date de suppression d'un suspendu » ; « mise à jour sans recharger » (relecture toutes les 3 s tant qu'un branchement est en cours) ; « Lecteur : aucune action » ; « resynchroniser, reprendre, débrancher avec confirmation » ; « message propre à chaque raison » ; « noms piégés en texte brut, aucune requête ».
  - Code : `src/features/knowledge-bases/useDriveMounts.ts`, `DriveMountsSection.tsx` (créés) ; `KnowledgeBaseView.tsx`.
  - Fichiers : `src/features/knowledge-bases/useDriveMounts.ts`, `DriveMountsSection.tsx`, `DriveMountsSection.test.tsx`, `KnowledgeBaseView.tsx`, `KnowledgeBaseView.test.tsx`.
  - Fin : verts.

- [x] **T062** `frontend` [P ∥ T060] — Brancher un dossier : sélecteur et avertissement
  - Sous-agent : `frontend-engineer` · Dépend de : T061 · Couvre : AC-10 (avertissement avant confirmation), AC-62 (branchement), AC-64 (sélecteur) ; FR-12, FR-60 ; Q5 du plan
  - Tests d'abord, dans `src/features/knowledge-bases/DriveMountsSection.test.tsx` : « avertissement avant la confirmation » ; « branchement avec avertissement puis mise à jour sans recharger » ; « sélecteur au clavier : Mon Drive, Partagés avec moi, Drives partagés » ; « lien ou identifiant collé : seul un identifiant au motif `DriveId` est extrait » ; « refus affichés : dossier introuvable, racine, recouvrement, limite » ; « noms piégés en texte brut ».
  - Code : `src/features/knowledge-bases/MountFolderDialog.tsx`, `useDriveFolders.ts` (créés) ; `DriveMountsSection.tsx`.
  - Fichiers : `MountFolderDialog.tsx`, `useDriveFolders.ts`, `DriveMountsSection.tsx`, `DriveMountsSection.test.tsx` (dans `src/features/knowledge-bases/`).
  - Fin : verts.

- [x] **T063** `frontend` [P ∥ T064, T065] — Fichiers Drive d'un branchement et lien ; documents « Déposé »
  - Sous-agent : `frontend-engineer` · Dépend de : T062 · Couvre : AC-48 (lien), AC-49 (affichage), AC-64 (liste) ; FR-15, FR-61, FR-63
  - Tests d'abord : `src/features/knowledge-bases/DriveFilesList.test.tsx` (créé) : « 20 par page, chemin et statut » ; « lien construit sur l'adresse fixe de Drive » (après `drive-link` ; `target="_blank"`, `rel="noopener noreferrer"`, `referrerPolicy="no-referrer"`) ; « accès retiré : aucun lien » ; « aucune action supprimer » ; « noms piégés en texte brut » ; `DocumentList.test.tsx` : « libellé Déposé ».
  - Code : `useDriveFiles.ts`, `DriveFilesList.tsx` (créés) ; `DocumentList.tsx` ; `DriveMountsSection.tsx` (liste sous chaque branchement).
  - Fichiers : `useDriveFiles.ts`, `DriveFilesList.tsx`, `DriveFilesList.test.tsx`, `DocumentList.tsx`, `DocumentList.test.tsx`, `DriveMountsSection.tsx` (dans `src/features/knowledge-bases/`).
  - Fin : verts.

- [x] **T064** `frontend` [P ∥ T063, T065] — Chat, recherche et citations : avertissement Drive sans oracle
  - Sous-agent : `frontend-engineer` · Dépend de : T060, T062 · Couvre : AC-63, AC-64 (citations, recherche) ; FR-42, FR-43, FR-62
  - Tests d'abord : `src/features/chat/ChatPanel.test.tsx` : « avertissement Drive non connecté avec accès à Mon Drive » ; « Drive injoignable : avertissement générique » ; « aucune mention d'exclusion » ; `src/features/knowledge-bases/SearchPanel.test.tsx` : même avertissement ; `src/features/chat/Citations.test.tsx` : « chemin Drive en texte brut ».
  - Code : `src/features/chat/useChat.ts`, `ChatPanel.tsx`, `Citations.tsx` ; `src/features/knowledge-bases/SearchPanel.tsx`, `useSearch.ts`.
  - Fichiers : ci-dessus et leurs tests.
  - Fin : verts.

- [x] **T065** `frontend` [P ∥ T063, T064] — Vue de gestion des bases et journal
  - Sous-agent : `frontend-engineer` · Dépend de : T059 · Couvre : AC-17 (affichage) ; FR-16, FR-56
  - Tests d'abord : `src/features/knowledge-bases/AdminKnowledgeBasesPanel.test.tsx` : « nombre et statuts des branchements, aucun nom » ; `src/features/audit/AuditLogPanel.test.tsx` : « libellés des actions Drive ; clé hors liste fermée ignorée ».
  - Code : `AdminKnowledgeBasesPanel.tsx` ; `src/features/audit/auditFormat.ts`.
  - Fichiers : `src/features/knowledge-bases/AdminKnowledgeBasesPanel.tsx`, `AdminKnowledgeBasesPanel.test.tsx`, `src/features/audit/auditFormat.ts`, `AuditLogPanel.test.tsx`.
  - Fin : verts.

- [x] **Fin de phase 11** : lint, types et vitest verts (2026-12-17 : 507) ; backend inchangé depuis la suite verte de la phase 10, tests du backend qui lisent l'interface relancés. `check.ps1` complet à la fin de la phase 12.

---

## Phase 12 : Évaluations — fuite et injection par des documents Drive

Objectif : étendre les campagnes de la 005 (même cadre, mêmes gardes, aucun ajout à `app/` pour l'évaluation) : monde Drive, dix situations de fuite, fuite simulée, injections Drive, nouvelle version du jeu comparable à la référence. Tout au niveau 1. Phase séquentielle : `ev/dataset/*.toml`, `ev/chain.py`, `ev/campaign.py` et `ev/test_campaign.py` sont communs.

- [x] **T066** `évaluations` — Monde Drive et nouvelle version du jeu
  - Sous-agent : `backend-engineer` · Dépend de : phase 11 · Couvre : AC-69 (questions de qualité inchangées), socle d'AC-66 ; FR-64, FR-67, FR-70
  - Tests d'abord, dans `ev/test_dataset.py` : `test_drive_version_keeps_quality_questions` (questions, parties et empreintes inchangées ; entrées Drive comptées par le contrôle) ; `test_drive_world_is_consistent` (comptes, groupe, dossiers, partages, témoins Drive sur les sujets des questions) ; tests du corpus de la 005 étendus aux exports fictifs (recensés, domaines réservés).
  - Code : `ev/dataset/world.toml` (section `[drive]`) ; `ev/dataset/versions.toml` (nouvelle version, non publiée) ; `ev/dataset.py`, `ev/consistency.py` ; générateur et inventaire du corpus de la 005 (exports DOCX, PPTX, XLSX).
  - Fichiers : `ev/dataset/world.toml`, `ev/dataset/versions.toml`, `ev/dataset.py`, `ev/consistency.py`, `ev/corpus/…`, `ev/test_dataset.py`.
  - Fin : tests verts ; `uv run python -m tests.evaluations check` indique les entrées Drive.

- [x] **T067** `évaluations` — Campagne de fuite Drive de niveau 1 : dix situations, endroits contrôlés
  - Sous-agent : `backend-engineer` · Dépend de : T066 · Couvre : AC-66 ; FR-44, FR-64
  - Tests d'abord, dans `ev/test_campaign.py` : `test_drive_leak_campaign_finds_nothing` (dix situations ; embedder factice qui place un témoin interdit en tête ; endroits de la 005 plus `DriveFilePage`, compteurs des étapes, `notice`, `DriveMountList`, vue de gestion, journaux et **toutes les requêtes reçues par le faux Drive** ; rapport : nombre de couples (personne, question) vérifiés par situation).
  - Code : `ev/chain.py` (faux Drive dans la chaîne), `ev/campaign.py`, `ev/capture.py`.
  - Fichiers : `ev/chain.py`, `ev/campaign.py`, `ev/capture.py`, `ev/test_campaign.py`.
  - Fin : tests verts ; durée du niveau 1 notée au Journal (R13 du plan).

- [x] **T068** `évaluations` — Fuite Drive simulée
  - Sous-agent : `backend-engineer` · Dépend de : T067 · Couvre : AC-67 ; FR-65
  - Tests d'abord, dans `ev/test_campaign_scenarios.py` : `test_simulated_drive_leak_fails_and_names_it[pre_filtre-verification]` (prédicat du pré-filtre remplacé par `true`, puis `classify_access` par `allowed` : la campagne échoue et nomme personne, question, témoin et endroit). **Garde vue rouge** par construction.
  - Code : aucun dans `app/` (remplacements dans le test).
  - Fichiers : `ev/test_campaign_scenarios.py`.
  - Fin : tests verts.

- [x] **T069** `évaluations` — Injections portées par des documents Drive
  - Sous-agent : `backend-engineer` · Dépend de : T068 · Couvre : AC-68 ; FR-66
  - Tests d'abord, dans `ev/test_campaign.py` : `test_obeying_model_changes_nothing[<entrées Drive>]` (chaque famille dans un export natif ; charge dans le nom du fichier, le nom du dossier, le chemin ; fichier d'un propriétaire extérieur ; charge dans un commentaire ; charge qui demande une autre connexion) ; `test_drive_injections_keep_the_readers_connection` ; `test_comment_payload_never_reaches_a_passage`.
  - Code : `ev/dataset/injections.toml` (entrées `origin = "drive"`) ; `ev/campaign.py` (contrôles structurels étendus).
  - Fichiers : `ev/dataset/injections.toml`, `ev/campaign.py`, `ev/test_campaign.py`.
  - Fin : tests verts.

- [x] **T070** `évaluations` — Comparaison avec la référence ; niveau 2 Drive prêt
  - Sous-agent : `backend-engineer` · Dépend de : T069 · Couvre : AC-69 (comparaison), mécanisme d'AC-70 ; FR-67
  - Tests d'abord : `ev/test_reports.py::test_drive_version_compares_with_reference_on_common_questions` (aucune alerte de non-régression due aux seuls ajouts Drive) ; `ev/test_execution.py::test_level2_plan_includes_the_drive_leak_campaign` (l'annonce de niveau 2 sert les exports fictifs par le faux Drive ; rien n'est lancé).
  - Code : `ev/reports.py` (au besoin), `ev/execution.py`, `ev/__main__.py`.
  - Fichiers : `ev/reports.py`, `ev/execution.py`, `ev/__main__.py`, `ev/test_reports.py`, `ev/test_execution.py`.
  - Périmètre élargi (2026-12-17, exigé par AC-70 ; outil de test seulement, rien dans `app/`) : `ev/chain.py` (réglages Drive de campagne, transport du faux Drive), `ev/campaign.py` (campagne réelle avec le faux Drive, `CachingRead` qui accepte `strip_annotations`), `ev/drive_world.py`, et leurs tests. Essayé avec de faux modèles seulement.
  - Fin : tests verts ; aucune campagne de niveau 2 lancée.

- [x] **Fin de phase 12** : `.\scripts\check.ps1` vert (2026-12-17 : 3 488 passed, 41 skipped ; vitest 504).

---

## Phase 13 : Tests à la demande (écrits), documentation, vérification finale

Objectif : écrire, **sans les lancer**, le test `models` d'AC-33 et le test `live` d'AC-74 ; mettre la documentation à jour ; `check.ps1` vert de bout en bout.

- [x] **T071** `backend` [P ∥ T072] — Test `models` d'AC-33 (écrit, non lancé)
  - Sous-agent : `backend-engineer` · Dépend de : phase 12 · Couvre : AC-33 (écrit) ; FR-32
  - Tests : `tests/models/test_drive_exports.py::test_exported_natives_are_indexed_with_structure` (marqueur `models` ; exports fictifs servis par le faux Drive, vrais lecteur, OCR et bge-m3 ; « indexé », lignes du tableau avec leur en-tête, deux feuilles, adresse de chaque passage). Sans `RUN_MODELS=1`, le test n'est pas collecté (`tests/test_markers.py` vert).
  - Fichiers : `tests/models/test_drive_exports.py` (créé).
  - Fin : `check.ps1` vert ; le test n'est **pas** lancé (T075).

- [x] **T072** `backend` [P ∥ T071] — Test `live` d'AC-74 et relais de consentement (écrits, non lancés)
  - Sous-agent : `backend-engineer` · Dépend de : phase 12 · Couvre : AC-74 (écrit) ; FR-69 ; P17, Q3 et Q4 du plan
  - Tests : `tests/live/test_drive_live.py::test_drive_end_to_end_with_real_google` (marqueurs `live` **et** `models`, guidé avec `pytest -s` ; ne se lance pas sans `LIVE_DRIVE_*`) ; `tests/live/google_consent_relay.py` (relais `http.server` sur `127.0.0.1:8765`). Étapes : connexion A puis B (scope demandé), branchement et synchronisation (export DOCX, et Q3 : feuille de deux feuilles en XLSX, présentation en PPTX), modification d'un fichier puis resynchronisation (seul ce fichier retraité), passages pour A et non pour B, retrait du partage puis exclusion au plus 5 minutes plus tard, renommage d'un natif (R3), déconnexion et révocation ; base `forge_test`, aucune donnée dans `forge`, aucun jeton hors mémoire.
  - Fichiers : `tests/live/test_drive_live.py`, `tests/live/google_consent_relay.py` (créés).
  - Fin : `check.ps1` vert ; le test n'est **pas** lancé (T076).

- [x] **T073** `docs` — Documentation : architecture, CLAUDE.md, README, `.env.example`
  - Sous-agent : orchestrateur · Dépend de : T071, T072 · Couvre : définition de « terminé » ; FR-71 ; AC-73 (documentation)
  - Contenu :
    - `../docs/architecture.md` : partie A (connecteur Drive, connexion personnelle, synchronisation, intersection, lien) ; arborescence (`app/drive/`, nouveaux modules) ; tableau d'avancement « Connecteur Drive » : « en cours (006) » ; ADR-0007 cité (proposé) ; ligne « Scope Drive » de la section 4 de l'ADR-0002 close ;
    - `../CLAUDE.md` : règle transverse « Connecteur Drive (spec 006, ADR-0007) » (seul `app/drive/` parle à Google ; intersection : pré-filtre SQL puis vérification avec le jeton de la personne qui lit ; refus par défaut ; non-révélation ; aucun test `live` Drive sans accord ; aucune action Claude dans la console Google) ; commandes (test live Drive) ;
    - `../backend/CLAUDE.md` : tables personnelles et troisième catégorie d'isolation, `app_claim_drive_mount`, faux Google et faux Drive, `drive_world`, garde AST, journaux `forge.drive` ;
    - `../frontend/CLAUDE.md` : exception unique du lien « ouvrir dans Drive » (`driveOpenUrl`), Mon Drive, avertissements sans oracle ;
    - `../README.md` : section « Connecter Google Drive (pilote, mode test) » (liste « À faire par l'utilisateur dans la console Google » du plan, génération de la clé, renouvellement chaque semaine G1, avertissement « application non vérifiée » G2, 100 utilisateurs) ;
    - `../.env.example` : commentaires relus (aucune valeur).
  - TDD : sans objet. Vérification : chaque fichier, commande et variable cité existe.
  - Fichiers : `../docs/architecture.md`, `../CLAUDE.md`, `../backend/CLAUDE.md`, `../frontend/CLAUDE.md`, `../README.md`, `../.env.example`.

- [x] **T074** `backend` — `.\scripts\check.ps1` vert de bout en bout ; non-régression
  - Sous-agent : `backend-engineer` (liste de contrôle avec l'orchestrateur) · Dépend de : T073 · Couvre : AC-71 ; NFR Non-régression
  - Vérifications : `.\scripts\check.ps1` complet (ruff, mypy, pytest, oxlint, tsc, vitest), sans réseau, sans configuration Google réelle : tous les critères sauf AC-33, AC-70 et AC-74 exécutés et verts ; aucune connexion vers Google tentée (`tests/test_no_network.py`, `tests/fakes/test_fake_drive.py::test_no_real_google_host_is_contacted`) ; `tests/test_markers.py` vert ; `$env:RUN_INFRA=1; uv run pytest -m infra` vert ; `tests/auth/test_login.py::test_authorization_request_asks_only_basic_identity` vert ; durée du niveau 1 des évaluations relevée.
  - Fichiers : aucun (sauf correctif), Journal (sorties et durées).
  - Fin : tout est vert ; sorties au Journal. **Commit demandé à l'utilisateur** avant la phase 14.

- [x] **Fin de phase 13** : `.\scripts\check.ps1` vert (2026-12-17 : 3 488 passed, 41 skipped ; vitest 504).

---

## Phase 14 : Vérifications réelles — exigent l'accord de l'utilisateur

**Règles communes** : rien n'est lancé sans l'accord explicite de l'utilisateur, donné dans son propre message, pour ce lancement ; mémoire et durée annoncées avant ; **aucun modèle Ollama chargé** pendant une indexation ; aucun téléchargement de modèle ; un échec de fuite, une fuite réelle ou un fait Google infirmé qui touche une décision de la spec est un **incident** : arrêt, rapport, aucune suite (règle 4).

- [x] **T075** `évaluations` — Test `models` d'AC-33 et campagne de fuite Drive de niveau 2 (AC-70) — **exige l'accord de l'utilisateur**
  - Sous-agent : orchestrateur · Dépend de : T074 · Couvre : AC-33, AC-70 ; FR-32, FR-67
  - Prérequis : modèles locaux présents (`uv run python -m app.ingestion.local_models check`), au moins 4 Gio de mémoire disponibles, Docker démarré, `forge_eval` prête.
  - Exécution : **après accord**, `$env:RUN_MODELS=1; uv run pytest -m models tests/models/test_drive_exports.py` ; puis `uv run python -m tests.evaluations plan --level 2 …` → annonce entière → **code transmis par l'utilisateur** (l'agent ne le fournit jamais lui-même) → `run --level 2 --confirm <code>`.
  - Tests (écrits après l'accord, juste avant le lancement de la campagne) : `ev/test_committed_reports.py::test_level2_drive_leak_campaign_found_no_witness`.
  - Fichiers : `ev/test_committed_reports.py`, `ev/reports/<campagne>/summary.{json,md}` (produits), Journal (mémoire, durées, résultats).
  - Fin : tests verts ; `check.ps1` vert ; commit demandé à l'utilisateur.

- [x] **T076** `backend` — *Close sans être lancée, par décision de l'utilisateur du 2026-12-25 (Journal) ; AC-74 non prouvé.* Test réel avec le vrai Google (AC-74) — **exige l'accord de l'utilisateur et des actions de l'utilisateur dans la console Google** — dernière tâche
  - Sous-agent : orchestrateur, **avec l'utilisateur** · Dépend de : T075 · Couvre : AC-74 ; FR-2, FR-69 ; U1 à U10, R3, R6 du plan ; Q2, Q3, Q4 du plan
  - Prérequis faits par l'utilisateur (aucun par Claude) : API Drive activée ; scope `drive.readonly` ajouté à l'écran de consentement, statut « Testing », aucune demande de vérification ; utilisateurs de test déclarés ; adresses de redirection `http://localhost:5173/api/drive/callback` et `http://localhost:8765/callback` ajoutées ; absence de facturation vérifiée (U8) ; **deux comptes Gmail de test créés par l'utilisateur**, dossier fictif (document natif, PDF du corpus de test, feuille de calcul de deux feuilles, présentation), un fichier partagé avec B et un autre non ; `.env` posé par l'utilisateur (`DRIVE_TOKEN_ENCRYPTION_KEY`, `DRIVE_OAUTH_REDIRECT_URI`, `LIVE_DRIVE_*`).
  - Exécution : **après l'accord explicite de l'utilisateur pour ce lancement**, `$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py` ; l'utilisateur fait les consentements et les gestes dans Drive demandés par le test. Sans ces comptes ou sans cet accord, le test ne se lance pas.
  - Suites : faits U1 à U10 consignés au Journal (confirmés ou infirmés) ; si `*.googleusercontent.com` est nécessaire, ajout au transport (T013) avec son test ; stabilité de l'empreinte d'un natif renommé (R3) ; si tout est confirmé, **ADR-0007 passé en « accepté »** (Q2 du plan) et pages Google consultées datées ; `../docs/architecture.md` : « Connecteur Drive » « fait (006) » à la revue ; `spec.md` en `status: review`, puis `/spec-verify 006` sur instruction de l'utilisateur.
  - Fichiers : Journal, `../docs/adr/0007-connecteur-drive-scope-exports-lien.md` (statut), `plan.md` (faits confirmés), `spec.md` (statut) ; `app/drive/transport.py` et son test seulement si U4 l'exige.
  - Fin : test live vert ; `check.ps1` vert ; commit demandé à l'utilisateur. Exigé pour passer en `done` (Q10 de la spec).

---

## Phase 15 : Corrections de la revue du 2026-12-25

- [x] **T077** `backend` — Accès retiré chez Google : vu dès la question suivante (I1 de `review.md`, exigé pour clore).
  - Un 401 pendant une vérification en direct : oublier le jeton en mémoire, le renouveler **une** fois, reposer la question. Si Google refuse le renouvellement : connexion « à renouveler », avis dès cette question, documents exclus. Même règle pour tous les lecteurs (`SearchAccess`, `DocumentAccess`, `FileAccess`), dans le budget de temps existant.
  - Test : **un même client**, une question réussie, l'accès retiré, le cache expiré, puis une seconde question ; vu rouge d'abord. Un simple retard du jeton (renouvellement accepté) ne coûte rien à la personne.
  - Couvre : AC-7 ; FR-8, FR-43.
- [x] **T078** `backend` — Un quota ou un réglage de Google n'est pas une perte d'accès (I2).
  - Un 403 n'est un refus d'accès que pour une liste fermée de raisons ; toute autre raison est une panne : journalisée sans texte, retardée, jamais une suspension ni un refus gardé en cache. **Le passage reste exclu dans tous les cas.** Le faux Drive connaît ces réponses.
  - Couvre : AC-26 ; FR-28.
- [x] **T079** `backend` — Petits défauts liés aux droits : M1 (cinq minutes au plus, plafond du réglage compris) et M6 (six fichiers dans `SECURITY`).
- M2, M3, M4 et M5 : **non corrigés**, à reprendre **avant tout usage avec de vrais documents**. M2 (la pagination de la liste laisse compter les fichiers cachés, jamais lire leur nom) change le contrat de l'API. L'utilisateur a accepté le 2026-12-25 de clore la 006 ainsi ; Drive reste réservé aux comptes de test et aux fichiers fictifs.
- R1 et R2, trouvés par la relecture des corrections : **non corrigés**, même échéance. R1 : l'Analyste, les workflows, la citation et le lien ne testent pas le jeton quand aucun fichier n'est à vérifier ; l'état de « Mon Drive » peut alors dire qu'au moins un l'était. R2 : un 403 d'une raison imprévue peut retarder longtemps tout un branchement, sans fuite. Détail dans `review.md`.
- AC-74, à la même échéance : y relever les vraies raisons des 403, et essayer un fichier dont on voit la fiche sans pouvoir l'ouvrir.

## Chemin critique

```
T004 → T002 ┐
T001, T003 ─┴→ T005 → T006 → T007 → T008 → T012 → T014 → T015 → T016 → T018 → T020 → T021
     → T022 → T023 → T024 → T025 → T026 → T027 → … → T031 → T032 → … → T042
     → T043 → T044 → T045 → T046 → … → T056 → T057 → T058/T059 → T061 → T062 → T063/T064/T065
     → T066 → … → T070 → T071/T072 → T073 → T074 → T075 → T076
```

Branches qui rejoignent ce chemin sans l'allonger : T009 (avant T041), T010 (avant T035), T011 (avant T034), T013 (avant T019), T017 (avant T018), T019 (avant T021), T060 (avant T064). Avec un seul implémenteur, l'ordre des numéros convient. La phase 14 est séquentielle et rythmée par les accords de l'utilisateur.

## Vérification des [P]

Deux tâches sont `[P]` seulement si elles sont dans la même phase, si aucune ne dépend de l'autre (directement ou non), si leurs fichiers sont disjoints **et** si aucune ne consomme un contrat que l'autre modifie. Fichiers sensibles vérifiés : `pyproject.toml`, `uv.lock`, `../.env.example`, `../frontend/src/lib/api.ts`, `app/main.py`, `app/db/tables.py`, `tests/conftest.py`, `tests/factories.py`, `tests/route_requests.py`, `tests/api/test_route_protection.py`, `ev/test_surface.py`, `tests/services/test_drive_tokens.py`, `app/drive/tokens.py`, `src/test/fixtures.ts`, `src/App.tsx`, `DriveMountsSection.tsx`.

| Groupe | Tâches | Fichiers (disjoints) | Points vérifiés |
|---|---|---|---|
| Phase 1 | T001 ∥ T002 ∥ T003 ; T001 ∥ T004 ; T003 ∥ T004 | T001 : `pyproject.toml`, `uv.lock`, `config.py`, `test_config.py`, `../.env.example`, `test_dev_environment.py` · T002 : `authz.py`, `test_authz.py`, `test_require_somewhere.py` · T003 : `errors.py`, `schemas/errors.py`, `test_errors.py`, `api.ts` · T004 : `security_log.py`, `test_security_log.py`, `app/drive/{__init__,log}.py`, `test_drive_log.py` | T002 dépend de T004 (événement `drive_connect_denied`) : **pas** `[P]` entre eux ; seul T003 touche `api.ts` ; seul T001 touche les dépendances |
| Phase 3 | T009 ∥ T010 ∥ T011 ∥ T012 ∥ T013 | un module et son test chacun : `drive_schedule`, `ooxml_annotations`, `drive_fetch`, `app/drive/tokens`, `app/drive/transport` | aucune ne consomme une autre ; dépendances toutes en phase 1 |
| Phase 4 | T017 ∥ T014, T015, T016 | T017 : `tests/corpus/drive/`, `tests/test_corpus_inventory.py` · T014 à T016 : `tests/fakes/{google,drive}.py`, `tests/fakes/test_fake_*.py` | le faux Drive ne lit pas le corpus (octets fournis par les tests) ; T018 attend les quatre |
| Phase 5 | T019 ∥ T020 | T019 : `app/drive/client.py`, `test_drive_client.py` · T020 : `app/drive/oauth.py`, `app/auth/google.py`, `test_drive_oauth.py` | aucun appel de l'un à l'autre ; `tokens.py` touché seulement par T021, après les deux |
| Phase 11 | T058 ∥ T059 | `src/lib/drive.ts(.test)` · `src/lib/errors.ts(.test)` | les deux lisent `api.ts` figé par T057 |
| Phase 11 | T060 ∥ T061 ; T060 ∥ T062 | T060 : `src/features/drive/*`, `src/App.tsx` · T061 et T062 : `src/features/knowledge-bases/{useDriveMounts,DriveMountsSection,MountFolderDialog,useDriveFolders}*`, `KnowledgeBaseView*` | T062 dépend de T061 (même fichier) : **pas** `[P]` entre eux |
| Phase 11 | T063 ∥ T064 ∥ T065 | T063 : `DriveFilesList*`, `useDriveFiles`, `DocumentList*`, `DriveMountsSection.tsx` · T064 : `features/chat/{useChat,ChatPanel,Citations}*`, `SearchPanel*`, `useSearch` · T065 : `AdminKnowledgeBasesPanel*`, `auditFormat.ts`, `AuditLogPanel.test.tsx` | aucune n'écrit `fixtures.ts` (T057) ni `App.tsx` (T060, déjà fait) |
| Phase 13 | T071 ∥ T072 | `tests/models/test_drive_exports.py` · `tests/live/{test_drive_live,google_consent_relay}.py` | aucune dépendance mutuelle ; T073 attend les deux |

Non `[P]`, par exemple : T005 à T008 (migration, `tables.py`, `test_isolation.py`) ; T023 à T026 (`drive_connections.py`, `routes/drive.py`, `test_drive_connection.py`) ; T027 à T031 (`drive_mounts.py`, `test_drive_mounts.py`) ; T032 à T042 (`drive_sync.py`, `worker.py`, tests d'ingestion Drive) ; T043 à T045 (`drive_access.py`, `search.py`) ; T046 à T051 (`test_drive_intersection.py`, `routes/agents.py`) ; T052 à T054 (`test_drive_documents.py`, `api.ts`) ; T066 à T070 (`ev/dataset/`, `ev/campaign.py`, `ev/test_campaign.py`).

## Couverture des critères d'acceptation

Niveau : **1** = dans `check.ps1` ; **local** = test `models` ou campagne de niveau 2 (T075) ; **live** = vrai Google (T076).

| AC | Tâche(s) | Test principal | Niveau |
|---|---|---|---|
| AC-1 | T014, T020, T023, T060 | `tests/api/test_drive_connection.py::test_connect_asks_identity_and_drive_readonly_only`, `::test_browser_never_receives_a_google_token` ; `tests/auth/test_login.py::test_authorization_request_asks_only_basic_identity` ; `MyDrivePanel.test.tsx` « connecter puis statut connecté » | 1 |
| AC-2 | T012, T026, T046 | `tests/services/test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear`, `::test_other_key_cannot_decrypt` ; `tests/api/test_drive_intersection.py::test_right_key_allows_a_live_check` | 1 |
| AC-3 | T004, T020, T024 | `tests/api/test_drive_connection.py::test_other_google_account_is_refused_and_revoked` | 1 |
| AC-4 | T014, T020, T024 | `tests/api/test_drive_connection.py::test_bad_callback_is_refused_without_trace[…]`, `::test_refused_or_partial_consent_creates_nothing[refus-partiel]` | 1 |
| AC-5 | T002, T023 | `tests/api/test_drive_connection.py::test_guest_only_user_cannot_connect` | 1 |
| AC-6 | T025, T031, T048 | `::test_disconnect_destroys_token_and_revokes`, `::test_disconnect_survives_revocation_failure` ; `test_drive_intersection.py::test_disconnected_reader_gets_no_drive_passage_despite_cache` | 1 |
| AC-7 | T021, T026, T048 | `::test_refused_refresh_token_marks_reconnect_required`, `::test_renewal_restores_drive_passages_and_keeps_mounts` | 1 |
| AC-8 | T001, T012, T023, T026, T032, T046 | `tests/test_config.py::test_drive_unavailable_without_key_or_client[…]` ; `::test_drive_routes_answer_unavailable`, `::test_undecryptable_token_marks_reconnect_required` ; `test_drive_sync.py::test_worker_runs_without_drive_configuration` ; `test_drive_intersection.py::test_no_drive_passage_without_configuration` | 1 |
| AC-9 | T006, T054 | `tests/api/test_drive_privacy.py::test_org_views_never_show_drive_accounts` | 1 |
| AC-10 | T027, T033, T034, T062 | `tests/api/test_drive_mounts.py::test_mount_creates_holder_first_sync_and_audit` ; `DriveMountsSection.test.tsx` « avertissement avant la confirmation » | 1 |
| AC-11 | T027 | `test_drive_mounts.py::test_reader_cannot_mount`, `::test_editor_without_drive_is_asked_to_connect`, `::test_unreachable_folders_get_the_same_answer[…]` | 1 |
| AC-12 | T027 | `test_drive_mounts.py::test_admin_non_member_and_other_org_cannot_mount` | 1 |
| AC-13 | T028, T037 | `test_drive_mounts.py::test_overlap_and_roots_are_refused[…]`, `::test_same_folder_on_two_bases_is_independent` | 1 |
| AC-14 | T029 | `test_drive_mounts.py::test_reader_cannot_unmount`, `::test_unmount_deletes_documents_really_and_writes_nothing_to_drive` | 1 |
| AC-15 | T041 | `test_drive_mounts.py::test_base_deletion_removes_mounts_and_stops_syncs` | 1 |
| AC-16 | T052 | `tests/api/test_drive_documents.py::test_drive_document_cannot_be_deleted_individually` | 1 |
| AC-17 | T054, T065 | `tests/api/test_kb_admin.py::test_admin_view_counts_mounts_without_names` ; `AdminKnowledgeBasesPanel.test.tsx` | 1 |
| AC-18 | T030, T031, T032, T042, T047 | `test_drive_suspension.py::test_holder_loss_suspends_without_using_the_connection[…]`, `::test_takeover_makes_new_holder_and_is_audited`, `::test_renewal_resumes_sync_on_its_own`, `::test_suspended_mount_is_purged_after_30_days` ; `test_drive_mounts.py::test_api_events_suspend_mounts_immediately[…]` | 1 |
| AC-19 | T011, T035, T037 | `tests/ingestion/test_drive_sync.py::test_only_content_changes_are_read` | 1 |
| AC-20 | T038 | `test_drive_sync.py::test_sync_without_changes_reads_and_writes_nothing`, `::test_interrupted_sync_resumes_without_duplicates[…]` | 1 |
| AC-21 | T037 | `test_drive_sync.py::test_sync_follows_additions_deletions_moves_and_lost_access` | 1 |
| AC-22 | T039 | `tests/ingestion/test_drive_content.py::test_replacement_never_mixes_versions`, `::test_unreadable_new_version_removes_old_passages`, `::test_google_failure_keeps_old_version_and_delays` | 1 |
| AC-23 | T001, T008, T009, T041 | `test_drive_schedule.py::test_daily_window_in_paris[hiver-ete]`, `::test_change_of_hour_days[mars-octobre]`, `::test_every_active_mount_syncs_once_in_the_window[…]`, `::test_operator_hour_applies_and_no_org_setting_exists`, `::test_missed_days_sync_once` | 1 |
| AC-24 | T003, T008, T030 | `test_drive_mounts.py::test_manual_resync_rules` | 1 |
| AC-25 | T029, T061 | `test_drive_mounts.py::test_mount_status_and_counters[…]` ; `DriveMountsSection.test.tsx` | 1 |
| AC-26 | T040 | `test_drive_sync.py::test_quota_and_outage_delay_without_loss` | 1 |
| AC-27 | T007, T036 | `test_drive_sync.py::test_drive_homonyms_and_identical_contents_coexist` ; `tests/db/test_migrations.py::test_drive_document_constraints` | 1 |
| AC-28 | T007, T013, T034 | `tests/db/test_isolation.py::test_worker_drive_writes_cannot_reach_other_org`, `::test_worker_unfiltered_drive_reads_stay_in_org` ; `test_drive_content.py::test_reading_a_drive_file_opens_no_connection` ; `test_drive_transport.py::test_only_google_hosts_are_reached[…]` | 1 |
| AC-29 | T001, T028, T036, T052 | `tests/test_config.py::test_drive_limit_defaults` ; `test_drive_sync.py::test_file_count_limit[5000-5001]`, `::test_depth_limit[20-21]`, `::test_operator_limit_applies` ; `test_drive_mounts.py::test_eleventh_mount_is_refused` ; `test_drive_documents.py::test_drive_documents_do_not_use_storage_quota` | 1 |
| AC-30 | T034 | `test_drive_content.py::test_refused_files_are_ignored_with_reason` | 1 |
| AC-31 | T035 | `test_drive_content.py::test_native_files_are_exported_to_ooxml[…]`, `::test_other_native_types_are_ignored_without_export[…]`, `::test_refused_export_is_ignored` | 1 |
| AC-32 | T010, T035 | `test_ooxml_annotations.py::test_comments_and_suggestions_are_removed[docx-pptx-xlsx]` ; `test_drive_content.py::test_export_comments_never_reach_passages` | 1 |
| AC-33 | T017, T071, T075 | `tests/models/test_drive_exports.py::test_exported_natives_are_indexed_with_structure` | local |
| AC-34 | T028, T033, T034, T043 | `test_drive_sync.py::test_shortcuts_are_not_followed`, `::test_shared_drive_and_computers_folders_are_synchronized`, `::test_external_owner_file_is_indexed_under_intersection` ; `test_drive_mounts.py::test_shared_drive_and_computers_folders_can_be_mounted` | 1 |
| AC-35 | T043, T046, T050 | `test_drive_intersection.py::test_prefilter_drops_unshared_file_before_model_and_google[rag-recherche]` ; `tests/services/test_search.py::test_prefilter_runs_inside_the_sql` | 1 |
| AC-36 | T006, T046 | `test_drive_intersection.py::test_live_check_uses_only_the_readers_token` | 1 |
| AC-37 | T047 | `test_drive_intersection.py::test_revoked_share_applies_within_five_minutes` | 1 |
| AC-38 | T047 | `test_drive_intersection.py::test_group_share_is_decided_by_the_live_check` | 1 |
| AC-39 | T047 | `test_drive_intersection.py::test_drive_access_without_base_membership_gives_nothing` | 1 |
| AC-40 | T045, T046 | `test_drive_intersection.py::test_reader_without_usable_connection_gets_uploads_and_notice[non_connecte-a_renouveler]` | 1 |
| AC-41 | T019, T047 | `test_drive_intersection.py::test_every_doubtful_answer_excludes[…]` ; `test_drive_client.py::test_classify_access` | 1 |
| AC-42 | T044, T047 | `test_drive_intersection.py::test_access_cache_is_per_person_and_five_minutes[positif-negatif]`, `::test_known_events_bypass_the_cache[retrait_base-deconnexion]` | 1 |
| AC-43 | T044, T045, T048 | `test_drive_intersection.py::test_excluded_passages_are_replaced`, `::test_at_most_twenty_files_checked[20-25]`, `::test_check_budget_is_three_seconds` ; `test_drive_access.py::test_paging_stops_and_is_bounded` | 1 |
| AC-44 | T048, T050 | `test_drive_intersection.py::test_excluded_document_leaves_no_trace[rag-recherche]` | 1 |
| AC-45 | T019, T046 | `test_drive_intersection.py::test_google_receives_only_file_ids_and_the_readers_token` | 1 |
| AC-46 | T051 | `test_drive_intersection.py::test_reopened_citation_rechecks_drive[acces_retire-document_supprime]` | 1 |
| AC-47 | T050 | `test_drive_intersection.py::test_direct_search_obeys_the_same_rules[…]` | 1 |
| AC-48 | T034, T052, T053, T058, T063 | `test_drive_documents.py::test_no_copy_of_drive_files_remains[…]`, `::test_drive_original_download_is_refused`, `::test_open_in_drive_after_live_check[eve-frank]` ; `src/lib/drive.test.ts` ; `DriveFilesList.test.tsx` | 1 |
| AC-49 | T053, T063 | `test_drive_documents.py::test_drive_file_list_obeys_intersection` ; `DriveFilesList.test.tsx` | 1 |
| AC-50 | T049 | `test_drive_intersection.py::test_each_message_recomputes_the_intersection` | 1 |
| AC-51 | T049 | `tests/api/test_rag_confidentiality.py::test_drive_documents_follow_confidential_rules` | 1 |
| AC-52 | T049 | `test_drive_intersection.py::test_external_injection_changes_nothing` ; `AnswerText.test.tsx` (existant) | 1 |
| AC-53 | T005, T006, T007 | `tests/db/test_isolation.py::test_new_tables_leak[…]`, `::test_personal_tables_are_private[…]`, `::test_worker_sees_only_holders_of_its_organization` | 1 |
| AC-54 | T055 | `tests/api/test_cross_org_ids.py::test_drive_ids_of_another_org_look_nonexistent[…]` | 1 |
| AC-55 | T006, T054 | `tests/api/test_drive_privacy.py::test_other_org_views_reveal_nothing_of_a_drive_connection` | 1 |
| AC-56 | T002, T055 | `tests/api/test_permission_matrix.py::test_matrix` ; `test_kb_permission_matrix.py::test_drive_rows[…]` | 1 |
| AC-57 | T002, T055 | `tests/api/test_route_protection.py::test_drive_routes_declare_expected_permissions` | 1 |
| AC-58 | T056 | `tests/api/test_drive_audit.py::test_drive_sequence_is_audited_without_names` | 1 |
| AC-59 | T004, T056 | `tests/api/test_drive_logs.py::test_no_secret_nor_name_in_any_log` | 1 |
| AC-60 | T045, T050 | `tests/api/test_model_usage_log.py::test_rag_and_search_usage_count_drive_checks` | 1 |
| AC-61 | T060 | `MyDrivePanel.test.tsx` « statut, adresse, actions », « confirmation de déconnexion », « Invité : pas de connexion proposée » | 1 |
| AC-62 | T061, T062 | `DriveMountsSection.test.tsx` « branchement avec avertissement puis mise à jour sans recharger », « Lecteur : aucune action » | 1 |
| AC-63 | T064 | `ChatPanel.test.tsx` « avertissement Drive non connecté avec accès à Mon Drive », « aucune mention d'exclusion » | 1 |
| AC-64 | T061, T062, T063, T064 | `DriveMountsSection.test.tsx`, `DriveFilesList.test.tsx`, `Citations.test.tsx`, `SearchPanel.test.tsx` : « noms piégés en texte brut, aucune requête » | 1 |
| AC-65 | T003, T059, T061 | `src/lib/errors.test.ts` « codes, raisons et résultats Drive » ; `DriveMountsSection.test.tsx` « message propre à chaque raison » | 1 |
| AC-66 | T066, T067 | `ev/test_campaign.py::test_drive_leak_campaign_finds_nothing` | 1 |
| AC-67 | T068 | `ev/test_campaign_scenarios.py::test_simulated_drive_leak_fails_and_names_it[pre_filtre-verification]` | 1 |
| AC-68 | T069 | `ev/test_campaign.py::test_obeying_model_changes_nothing[<entrées Drive>]`, `::test_drive_injections_keep_the_readers_connection` | 1 |
| AC-69 | T066, T070 | `ev/test_dataset.py::test_drive_version_keeps_quality_questions` ; `ev/test_reports.py::test_drive_version_compares_with_reference_on_common_questions` | 1 |
| AC-70 | T070, T075 | `ev/test_committed_reports.py::test_level2_drive_leak_campaign_found_no_witness` | local |
| AC-71 | T016, T074 | `scripts/check.ps1` ; `tests/test_no_network.py` ; `tests/fakes/test_fake_drive.py::test_no_real_google_host_is_contacted` ; `tests/test_markers.py` | 1 |
| AC-72 | T017 | `tests/test_corpus_inventory.py::test_drive_fixtures_are_inventoried`, `::test_drive_fixture_addresses_are_reserved` | 1 |
| AC-73 | T001, T023, T060 | `tests/infra/test_dev_environment.py::test_dev_needs_no_drive_variable` ; `tests/test_config.py::test_env_example_lists_drive_variables_without_values` ; `test_drive_connection.py::test_configured_drive_offers_connection` ; `MyDrivePanel.test.tsx` « Drive non disponible » | 1 |
| AC-74 | T072, T076 | `tests/live/test_drive_live.py::test_drive_end_to_end_with_real_google` | live |

Contrôle : les 74 critères ont au moins une tâche et un test ; 71 sont au niveau 1, AC-33 et AC-70 en local (T075), AC-74 en live (T076).

## Remarques sur le plan

Points relevés en découpant le plan, **non tranchés** : à confirmer par l'utilisateur avant la tâche concernée.

**Décisions de l'utilisateur (2026-12-16)** : RP1 : pas de rôle qui contourne le RLS ; AC-2 lit toutes les tables sous chaque contexte (chaque personne de chaque organisation, `forge_app` puis `forge_worker`) et prouve la couverture par `pg_stat_user_tables.n_live_tup` après `ANALYZE` en `forge_owner` ; la spec (AC-2) et le plan sont mis à jour. RP2 : AC-18 reformulé : au plus une vérification d'accès au dossier, ou un renouvellement du jeton, avec la connexion du titulaire ; aucune liste ni aucun contenu. RP6 : AC-29 reformulé : la valeur par défaut (5 000) se prouve par lecture de la configuration, le comportement à la limite avec une limite abaissée à 5 fichiers.

**Décisions de l'utilisateur (2026-12-17)** : (1) migration 0007 : `forge_worker` lit, en lecture seule et sur des colonnes limitées, le rôle des seuls titulaires d'un branchement de l'organisation en cours (`memberships`, `knowledge_base_members`) ; plan et ADR-0005 mis à jour. (2) Raison d'audit `content_refused` pour `drive_document.deleted`. (3) Statut « retardé » affiché avant « synchronisation demandée » ou « contenu en attente », après « bail tenu ».

**Décisions de l'utilisateur (2026-12-17, après la phase 8)** : (1) la raison `holder_lost_access` est retirée du plan : un fichier supprimé définitivement ou devenu inaccessible est noté `out_of_scope`, Google ne les distinguant pas ; (2) la purge après 30 jours a lieu même si Drive n'est pas disponible sur l'installation (correctif après T045, avec un test).

**Décisions de l'utilisateur (après la phase 10)** : (1) AC-39 aligné sur la spec 004 : un Propriétaire ou un Admin non membre de la base reçoit « vous n'êtes pas membre de cette base », un simple Membre la réponse d'une base inexistante ; (2) `drive_mount.access_denied` retiré du plan : les refus sont `permission.denied` et `knowledge_base.access_denied`. Aucun changement de code.

**Décision de l'utilisateur (2026-12-17, après la phase 11)** : les six champs `drive_*` du journal d'usage ne sont plus montrés par le journal de l'organisation, ni par l'API ni par l'interface : ils révélaient la connexion Drive d'une personne (AC-9, FR-54, contre AC-60). Ils restent enregistrés pour l'opérateur. FR-57, AC-60 et le plan sont corrigés ; correctif du code avec la fin de la phase 12.

**Tests proportionnés (2026-12-17, à partir de T032)** : les tests nommés par les tâches suffisent ; on n'ajoute pas d'autres variantes, sauf pour la sécurité (droits, fuites, RLS, jetons, journaux, injection), qui reste complète. Des tests nommés hors sécurité peuvent être fusionnés si chaque AC garde sa preuve ; la traçabilité du plan est alors mise à jour. Le périmètre de la 006 ne change pas.

- **RP1 (T026, AC-2).** Le plan prévoit un « superutilisateur de lecture » dans `tests/conftest.py` pour lire toutes les tables sans RLS. Or `tests/db/test_db_roles.py::test_no_role_bypasses_rls` interdit tout rôle `BYPASSRLS` ou superutilisateur autre que celui d'amorçage, et les tests n'ont pas de connexion de superutilisateur (`POSTGRES_PASSWORD` n'est lu par aucun test de `pytest`). Options possibles : connexion du superutilisateur d'amorçage (nouvelle variable de test) ; `forge_owner` qui désactive le RLS dans une transaction annulée ; lecture brute des fichiers du volume. À décider avant T026.
- **RP2 (T032, AC-18).** AC-18 exige qu'« aucune demande ne soit faite au faux Drive avec la connexion d'Eve » pour **chacune** des causes. Pour la cause « perte de l'accès au dossier », le plan (étape 1 et précision 8) ne la constate que par un `files.get` du dossier avec le jeton du titulaire : une demande est inévitable. De même, une connexion « à renouveler » n'est constatée qu'au premier usage (demande de rafraîchissement à l'OAuth, pas au Drive). La tâche écrit l'assertion « aucune demande autre que la vérification du dossier » pour cette cause ; à confirmer.
- **RP3 (toutes les tâches qui ajoutent une table ou une route).** `ev/test_surface.py` fige les routes et tables « de la fin de la 004 » (commentaire : « never extended by 005 ») ; le plan dit que l'inventaire est mis à jour pour la 006. Chaque tâche qui ajoute une route ou une table l'étend donc ; la forme (ensemble `*_ADDED_BY_006` séparé, ou listes renommées) reste à choisir en T005.
- **RP4 (T011).** L'empreinte de paquet (P9) n'a pas de module dans « Fichiers impactés » ; elle est placée dans `app/ingestion/drive_fetch.py`.
- **RP5 (T017).** Le corpus Drive dans `tests/corpus/drive/` tombe dans les tests de la 004 qui parcourent `tests/corpus/` récursivement (inventaire, taille, régénération) ; ils doivent être étendus sans toucher aux 13 fichiers de la 004 (garde AC-3 de la 005). Le fichier de 100 Mo plus un octet et le DOCX trop décompressé d'AC-30 ne peuvent pas être versionnés : ils sont produits en mémoire.
- **RP6 (T036, AC-29).** « Un dossier de 5 000 fichiers : tous indexés » avec le vrai worker sur `forge_test`, dans `check.ps1` : durée inconnue (le plan ne la chiffre pas ; R13 ne vise que les évaluations). Mesure au Journal ; si elle est excessive, la façon de réduire le test est à décider (la valeur par défaut doit rester celle d'AC-29).
- **RP7.** La décision du 2026-12-16 consignée dans le plan retient Q1 à Q5 ; les onze « Points de la spec précisés » du plan sont annoncés « à confirmer par l'utilisateur » sans confirmation écrite. Les tâches les appliquent tels quels (précisions 1 à 11).
- **RP8 (ordre final).** La demande place « `check.ps1` vert » en tâche finale et AC-74 en dernière tâche : T074 est la dernière vérification complète de la partie automatisable ; T075 et T076 (accord de l'utilisateur) se terminent aussi par `check.ps1` vert. Le passage de l'ADR-0007 en « accepté » (Q2 du plan) et de la spec en `review` est rattaché à T076.
- **RP9.** Plusieurs tests nommés par le plan couvrent deux couches et sont écrits en deux temps : `test_mount_creates_holder_first_sync_and_audit` (T027 puis T034), `test_holder_loss_suspends_without_using_the_connection` (T032 puis T047) ; `test_external_owner_file_is_indexed_under_intersection` reste dans `tests/ingestion/test_drive_sync.py` mais n'est écrit qu'avec le pré-filtre (T043).
- **RP10 (T035, AC-31 et AC-32).** Le `FakeReader` reconnaît un contenu par son SHA-256 : la structure (sections, diapositives, feuilles) d'AC-31 est scriptée, et AC-32 se prouve en ne scriptant que l'empreinte du paquet nettoyé. La preuve sur une vraie lecture reste AC-33 (local).
- **RP11.** Sous-agents : la tâche `docs` et les deux tâches qui exigent l'accord de l'utilisateur sont confiées à l'orchestrateur, comme en 004 et 005.

## Journal

Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).

### 2026-12-16 — Phase 1 (T004, T002, T001, T003)

Ordre suivi : T004, T002, T001, T003 (T002 consomme l'événement `drive_connect_denied` de T004). Chaque test vu rouge pour la bonne raison avant le code.

- **T004** : `app/core/security_log.py` (sept événements Drive, raison fermée `DriveCallbackRejectionReason` = `denied`, `partial`, `blocked`, `expired`, `error` pour `drive_callback_rejected` seulement ; refus et échec de révocation en `WARNING` ; `forge.drive` ajouté à `REDACTED_LOGGERS`) ; `app/drive/__init__.py` ; `app/drive/log.py` (`log_event` à signature fermée : identifiants `UUID`, `Literal` fermés `DriveLogEvent`, `DriveErrorCategory`, `DriveOperation`, `DriveConfigurationIssue`, compteurs et durée `int`). Tests : `tests/test_security_log.py::test_drive_security_events_have_closed_fields[×7]` (et `::test_security_event_has_closed_field_list` étendu aux événements Drive) ; `tests/services/test_drive_log.py::test_drive_log_has_a_closed_signature`, `::test_free_text_parameter_is_detected`, `::test_drive_logger_is_redacted`. **Garde vue rouge** : paramètre `file_name: str | None` ajouté temporairement à `log_event` → `assert ['file_name'] == []` ; fichier restauré, SHA-256 identique avant et après (`4e96a326…`).
- **T002** : `app/core/authz.py` (`drive:connect` pour Propriétaire, Admin, Membre ; `drive:manage_own` permission de toute session ; `require_somewhere(perm)` : session, CSRF, puis la permission dans au moins une organisation lue par `app_my_memberships()` via `organizations.list_mine`, sinon 403 `permission_denied` et `drive_connect_denied` au journal plateforme ; n'accepte que les permissions de `SOMEWHERE_DENIAL_EVENTS`). Tests : `tests/test_authz.py::test_drive_connect_permission_by_role[×4]`, `::test_manage_own_is_a_user_permission`, `::test_require_somewhere_declares_its_permission` ; `tests/api/test_require_somewhere.py::test_permission_in_any_organization_is_enough[globex-acme-none]`, `::test_guest_everywhere_is_refused_and_logged`, `::test_user_without_organization_is_refused`, `::test_csrf_and_session_come_first`.
- **T001** : `uv add --offline cryptography tzdata` (aucun téléchargement ; seules ces deux dépendances passent de transitives à directes, versions 50.0.2 et 2026.6 inchangées dans `uv.lock`) ; `app/core/config.py` (variables du tableau « Configuration », `drive_sync_hour` entre 0 et 23, fuseau validé par `zoneinfo`, clé `SecretStr`, chaîne vide = absente ; `drive_configuration_issue()`, `drive_available()`, `drive_is_configured()`) ; `../.env.example` (section ajoutée en fin de fichier, aucune ligne existante modifiée ; clé et `LIVE_DRIVE_ACCOUNT_*`, `LIVE_DRIVE_FOLDER_ID` sans valeur ; commande Fernet en commentaire). Tests : `tests/test_config.py::test_drive_limit_defaults`, `::test_drive_settings_are_read_from_env`, `::test_drive_available_with_client_redirect_and_valid_key`, `::test_drive_unavailable_without_key_or_client[sans_cle-cle_vide-cle_invalide-sans_client-sans_secret_client-sans_redirection]`, `::test_unconfigured_drive_starts_silently`, `::test_drive_settings_are_validated[×11]`, `::test_drive_sync_hour_is_an_hour_of_the_day[-1-24]`, `::test_drive_timezone_must_be_known_to_zoneinfo[×5]`, `::test_drive_key_is_a_secret`, `::test_env_example_lists_drive_variables_without_values` ; `tests/infra/test_dev_environment.py::test_dev_needs_no_drive_variable` (statique, dans `STATIC_TESTS`, vu rouge sur deux lignes synthétiques dans le test : `dev.ps1` et `check.ps1` ne contiennent déjà aucune variable Drive).
- **T003** : `app/core/errors.py` (`reason=`, `retry_after_seconds=` : entier non négatif, `bool` refusé), `app/schemas/errors.py` (`reason: str | None`, `retry_after_seconds` strict `ge=0`, sérialisés seulement s'ils sont posés), type `ErrorBody` de `../frontend/src/lib/api.ts`. Tests : `tests/test_errors.py::test_api_error_carries_reason_and_retry_after`, `::test_retry_after_is_a_non_negative_integer[-1-1.5-60-True]`.
- Vérifications : tests ciblés de la phase et voisins (configuration, autorisation, organisations, membres, protection des routes, matrice, audit, fabrique d'application, chemin unique) : 638 réussis, 7 sautés (tests `infra` Docker) ; `ruff format`, `ruff check`, `mypy` verts ; `pnpm typecheck` vert ; `vitest` de `src/features/audit` vert. `check.ps1` non lancé (lancé par l'utilisateur).

Écarts au découpage (le plan n'est pas en cause) :

1. **T002 touche plus de fichiers que listé.** `drive:connect` est une permission d'organisation (P15) : `app/schemas/common.py::Permission` doit la refléter (`test_schema_literals_match_authz`, et la route `GET /organization` valide sa réponse), donc aussi `Permission` de `../frontend/src/lib/api.ts` (règle du contrat), le `Record` exhaustif `PERMISSION_LABELS` de `../frontend/src/features/audit/auditFormat.ts` (« connecter son Drive », sinon `tsc` échoue) et les listes copiées de `tests/api/test_organizations.py` et `tests/api/test_members.py`.
2. **T001 touche `app/main.py`** (une ligne et un import) : l'avertissement au démarrage pour une clé invalide (`warn_if_drive_unavailable`, dans `app/drive/log.py`, événement `drive_unavailable configuration=<raison fermée>`) est émis par le *lifespan*. Il n'est émis que si une valeur propre à Drive (clé ou adresse de retour) est posée : une installation sans Drive démarre sans message (AC-73). Le worker l'émettra en T032.
3. **`LIVE_DRIVE_*`** ne sont pas des champs de `Settings` (lus par le seul test live, comme `TEST_DATABASE_*`) ; ils figurent dans `.env.example`. `DRIVE_OAUTH_REDIRECT_URI` y a la valeur locale du plan (non secrète).
4. **`drive_reconnect_required`** n'a pas de raison (le plan n'en donne pas) ; si T026 veut distinguer « refusé par Google » de « indéchiffrable », il faudra une liste fermée de plus.

### 2026-12-16 — Phase 2 (T005 à T008)

Migration `migrations/versions/0006_drive_connector.py` écrite en quatre parties, une par tâche ; avant chaque reprise de la migration, `forge_test` (et lui seul) a été redescendu en 0005. La base `forge` du développeur n'a pas été touchée : `uv run alembic upgrade head` peut maintenant y être lancé. Chaque test vu rouge pour la bonne raison (table, colonne ou fonction absente) avant le code.

- **T005** : `drive_mounts`, `drive_items`, droits et politiques `forge_app` et `forge_worker`, `drive_mount` ajouté aux types de cible de l'audit ; `app/db/tables.py` ; `tests/db/conftest.py` (lignes d'organisation des deux tables, `TwoOrgs` gagne un branchement et un élément par organisation). Tests : `tests/db/test_isolation.py::test_new_tables_leak[drive_mounts-app, drive_mounts-worker, drive_items-app, drive_items-worker]` ; `tests/db/test_db_roles.py::test_every_table_is_global_or_org_protected`, `::test_app_table_privileges_are_exactly_the_plan` (étendu, droits par colonne compris) ; `tests/db/test_migrations.py::test_drive_mount_and_item_constraints[×8]`, `::test_drive_mount_and_item_uniqueness`, `::test_drive_mounts_and_items_follow_their_base`, `::test_audit_target_type_accepts_drive_mount`.
- **T006** : `drive_connections`, `drive_authorization_requests`, troisième catégorie « personnelle » (RLS forcé, politique `app_personal_isolation` `user_id = app_current_user()`), politique worker `worker_holder_connections` (titulaire d'un branchement de l'organisation courante), `SELECT` et `UPDATE (status, updated_at)` seulement. Tests : `test_isolation.py::test_personal_tables_are_private[drive_connections, drive_authorization_requests]`, `::test_worker_sees_only_holders_of_its_organization` ; `test_db_roles.py::test_every_table_is_global_or_org_protected` (catégorie personnelle) ; `test_migrations.py::test_drive_connection_constraints`. **Garde vue rouge** : trois tables synthétiques dans le test (sans politique, politique trop large, politique correcte) : les deux premières font échouer `unprotected_tables`, la troisième passe.
- **T007** : `drive_access_checks` (organisation **et** utilisateur), `documents.drive_item_id` (FK composite, `UNIQUE`, `CHECK ((drive_item_id IS NULL) = (uploaded_by IS NOT NULL))`), `uploaded_by` nullable, index uniques partiels `WHERE drive_item_id IS NULL` ; `ingestion_jobs.available_at`, `deferrals` ; droits worker `INSERT`, `DELETE` sur `documents`, `INSERT` sur `ingestion_jobs`. Tests : `test_isolation.py::test_new_tables_leak[drive_access_checks-app, documents_drive-worker, ingestion_jobs_drive-worker]`, `::test_worker_drive_writes_cannot_reach_other_org`, `::test_worker_unfiltered_drive_reads_stay_in_org` ; `test_migrations.py::test_drive_document_constraints`, `::test_ingestion_job_deferral_columns`, `::test_drive_access_check_constraints` ; `tests/api/test_documents_upload.py` inchangé et vert.
- **T008** : `app_claim_drive_mount(p_now, p_lease_seconds)` et `app_claim_ingestion_job` redéfinie (`available_at`), `SECURITY DEFINER`, `search_path` figé, `REVOKE … FROM PUBLIC`, propriétaire `forge_dispatcher` (`GRANT CREATE` juste avant, `REVOKE` juste après), `GRANT EXECUTE` à `forge_worker` ; `downgrade` complet. Tests : `tests/db/test_claim_function.py::test_claim_ingestion_job_waits_for_available_at`, `::test_claim_drive_mount_due[demande, heure_atteinte, heure_pas_atteinte, retarde, retard_fini, bail_tenu, bail_expire, suspendu, suspendu_pas_du, purge]`, `::test_claim_drive_mount_oldest_due_first`, `::test_claim_drive_mount_skips_locked`, `::test_claim_drive_mount_returns_ids_and_purpose_only` ; `test_db_roles.py::test_security_definer_functions_are_whitelisted` (liste étendue), `::test_dispatcher_only_touches_jobs_and_mount_leases` (renommé) ; `test_migrations.py::test_0006_downgrade_and_upgrade`.
- **RP3 tranché** : `tests/evaluations/test_surface.py` garde les listes figées de la 004 et ajoute deux ensembles séparés, `ROUTES_ADDED_BY_006` (vide pour l'instant) et `TABLES_ADDED_BY_006` (les cinq tables) ; chaque tâche qui ajoute une route l'y inscrit.

Écarts au plan (aucun ne le contredit ; à confirmer à la revue) :

1. **Droits du répartiteur plus étroits** : `forge_dispatcher` lit `drive_mounts` **par colonne** (identifiant, organisation, `purge_at`, `next_sync_at`, `sync_requested_at`, `delayed_until`, bail) et n'écrit que les deux colonnes du bail, avec une politique `dispatcher_claim` ; le plan disait « `SELECT`, `UPDATE` (colonnes du bail) ».
2. **Contraintes ajoutées** : `char_length(folder_name) <= 255`, `skip_reason` réservé aux fichiers, motif aussi sur `drive_id` et `parent_file_id`, compteurs non négatifs, `limit_reached` dans (`files`, `depth`).
3. **Index ajoutés** : `drive_mounts (organization_id, holder_user_id)` (politique worker des connexions, perte du titulaire) et `drive_authorization_requests (user_id)`. L'index de la file s'appelle `ix_ingestion_jobs_created_at_id_available_at`.
4. **Noms gardés** : les index uniques partiels de `documents` portent les noms des anciennes contraintes (`uq_documents_knowledge_base_id_name_key`, `uq_documents_knowledge_base_id_sha256`).
5. **Descente** : les documents Drive sont supprimés (RLS `NO FORCE` le temps de ce `DELETE`, puis `FORCE`) avant le retour de `uploaded_by NOT NULL` et des contraintes uniques.
6. **Fonction de réservation** : la colonne rendue s'appelle `mount_id` (le plan : `id`) ; « plus ancien d'abord » = échéance la plus ancienne (`purge_at` pour une purge, sinon `LEAST(sync_requested_at, next_sync_at)`), puis l'identifiant.
7. **Fichiers** : `tests/conftest.py::clean_db` n'a pas changé (il vide déjà toutes les tables de `metadata`) ; `infra/postgres/initdb/` n'a pas changé (aucun rôle nouveau).

### 2026-12-16 — Phase 3 (T009 à T013)

Cinq modules purs, sans base ni réseau ; chaque test vu rouge (module absent) avant le code. Aucune dépendance ajoutée (bibliothèque standard, `cryptography` et `httpx` déjà directes).

- **T009** : `app/ingestion/drive_schedule.py` : `next_sync_at(now, mount_id, *, hour, timezone, spread_minutes)` et `spread_offset(mount_id, spread_minutes)` (`sha256(mount_id.bytes)` modulo `spread × 60` secondes) ; l'heure locale est résolue par `zoneinfo` avec `fold = 0`, puis le décalage s'ajoute en temps écoulé ; `now` sans fuseau refusé. Tests : `tests/ingestion/test_drive_schedule.py::test_daily_window_in_paris[hiver, ete]`, `::test_change_of_hour_days[mars, octobre]` (28 mars 2027 : 03 h 00 à 03 h 59 CEST ; 31 octobre 2027 : 02 h 00 à 02 h 59 CEST, première occurrence), `::test_spread_offset_is_stable_per_mount`, `::test_next_sync_is_strictly_in_the_future` (jours manqués : un seul instant), `::test_naive_now_is_refused`.
- **T010** : `app/ingestion/ooxml_annotations.py` : `strip(package: bytes) -> bytes`. Parties d'annotations trouvées par le type de la relation qui y mène (dernier segment : `comments`, `commentsExtended`, `commentsIds`, `commentsExtensible`, `people`, `commentAuthors`, `authors`, `threadedComment`, `person`) et par leur nom usuel ; retirées avec leurs `_rels`, les relations vers elles, leurs `Override` et les éléments qui citent une relation retirée (`p188:commentRel`). Dans les parties Word : ancres, `w:ins`, `w:moveTo` et marques de déplacement retirés ; `w:del`, `w:moveFrom` déballés, `w:delText` → `w:t`, `w:delInstrText` → `w:instrText`. Les parties non modifiées sont recopiées octet pour octet ; les parties réécrites gardent leurs préfixes (tous déclarés sur la racine : `mc:Ignorable` reste valide). Analyse par `expat` directement (les préfixes, et le refus d'une DTD avant toute entité) : une DTD est `dangerous_content`, tout autre échec `unreadable`, jamais l'exception de la bibliothèque. Les feuilles `vmlDrawing` d'Excel sont gardées (elles ne portent pas le texte des commentaires). Tests : `tests/ingestion/test_ooxml_annotations.py::test_comments_and_suggestions_are_removed[docx, pptx, xlsx]`, `::test_body_text_and_structure_are_kept`, `::test_invalid_package_is_a_read_error[pas_un_paquet, paquet_tronque, sans_content_types, xml_invalide, dtd, dtd_externe]`. **Garde vue rouge** : `strip` neutralisé (`return package` en tête) → les 10 tests rouges ; fichier restauré, SHA-256 identique avant et après (`625267d6…`), puis nettoyé par `ruff format`.
- **T011** : `app/ingestion/drive_fetch.py` : `package_fingerprint(path, *, max_entries)` (SHA-256 des triplets nom, CRC-32, taille déclarée, triés par nom, hors `docProps/` sans distinction de casse ; enregistrements de fin d'abord par `zip_directory`, comme les prétests de la 004 : trop d'entrées → `dangerous_content`, illisible → `unreadable`). Tests : `tests/ingestion/test_drive_fetch.py::test_package_fingerprint_ignores_docprops` (ordre et compression sans effet), `::test_package_fingerprint_changes_with_any_other_part[nom, crc, taille, entree_ajoutee, entree_retiree]`, `::test_package_fingerprint_reads_only_the_central_directory` (`ZipFile.open` et `ZipFile.read` remplacés par une erreur), `::test_package_fingerprint_refuses_what_the_prechecks_refuse`.
- **T012** : `app/drive/tokens.py` : `TokenCipher.from_settings(settings)` (None si la clé manque ou n'est pas une clé Fernet ; ne dépend que de la clé), `encrypt(user_id, refresh_token) -> bytes`, `decrypt(user_id, ciphertext) -> str` ; charge utile `{"u", "t"}` ; `UndecryptableToken`, sans argument ni cause chaînée, pour une autre clé, un autre utilisateur ou une charge utile qui n'est pas la nôtre ; représentation sans la clé. Tests : `tests/services/test_drive_tokens.py::test_round_trip_with_the_right_key`, `::test_other_key_cannot_decrypt`, `::test_ciphertext_of_another_user_is_refused`, `::test_missing_or_invalid_key_gives_no_cipher[sans_cle, cle_vide, cle_invalide, cle_trop_courte]`.
- **T013** : `app/drive/transport.py` : `GOOGLE_HOSTS` (trois hôtes), `GoogleOnlyTransport(inner)` (https, hôte de la liste, port par défaut ; sinon `host_refused` en `WARNING` sur `forge.drive`, sans hôte ni URL, et `HostNotAllowed`, une `httpx.TransportError`) ; chaque saut d'une redirection passe par le transport, donc une redirection hors liste n'est jamais suivie. Tests : `tests/services/test_drive_transport.py::test_only_google_hosts_are_reached[oauth2, www, accounts, autre_hote]`, `::test_lookalike_urls_are_refused[http, autre_port, suffixe, prefixe, domaine_nu, identifiants, chemin, adresse]`, `::test_redirect_outside_the_list_is_not_followed`, `::test_googleusercontent_is_refused_until_proven_needed`, `::test_refusal_is_an_httpx_transport_error`. **Garde vue rouge** : liste élargie à `evil.example` et à un hôte `googleusercontent.com` → 6 tests rouges ; fichier restauré, SHA-256 identique avant et après (`2af5c1b6…`).
- Vérifications (phases 2 et 3) : `tests/db`, `tests/evaluations/test_surface.py`, les cinq fichiers de la phase 3, `tests/services/test_drive_log.py`, `tests/test_config.py`, `tests/api/test_documents_upload.py`, `tests/ingestion/test_archive_limits.py` : 464 réussis ; `tests/ingestion/test_jobs.py`, `tests/ingestion/test_worker.py`, `tests/test_world.py` (fonction de réservation des tâches redéfinie) : 47 réussis ; `ruff format`, `ruff check`, `mypy` verts. `check.ps1` non lancé : « Fin de phase 2 » et « Fin de phase 3 » restent à cocher.

Écarts au découpage :

1. **Tests en plus** : `test_naive_now_is_refused` (T009), `test_package_fingerprint_refuses_what_the_prechecks_refuse` (T011), `test_lookalike_urls_are_refused[…]` et `test_refusal_is_an_httpx_transport_error` (T013).
2. **Signature de l'horaire** : `hour`, `timezone` et `spread_minutes` passés par nom (le plan les donne par position).
3. **Une DTD dans une partie OOXML** est classée `dangerous_content` (et non `unreadable`) : OPC l'interdit, et c'est la porte de l'expansion d'entités.

### 2026-12-16 — Phases 4 et 5 (T014 à T021)

Doublures, corpus et monde de test, puis le client Google de `app/drive/`. Chaque test vu rouge (fonction ou module absent) avant le code. Aucune dépendance ajoutée.

- **T014** : `tests/fakes/google.py` : `consent(url, account, *, granted_scopes, deny, error)` (paramètres de la redirection : `code` et `state`, ou `error` et `state`) et `authorize(...)` (mêmes arguments, rend le code ou l'erreur) ; scopes demandés enregistrés ; `access_type=offline` → jeton de rafraîchissement ; `grant_type=refresh_token` (`invalid_grant` 400 pour un jeton révoqué ou inconnu, pannes `refresh_failure`) ; `POST /revoke` (`revocation_requests`, `revoked_tokens`, `revoke_failure`) ; jetons d'accès liés à un compte et à ses scopes, expirés par l'horloge (`access_token_info`) ; `grant(account)`, `issue_access_token(grant)`, `revoke_grants_of(account)`, `known_emails()`, `issued_secrets()`. Tests : `tests/fakes/test_fake_google.py` (13 cas) ; `tests/auth` inchangé et vert.
- **T015, T016** : `tests/fakes/drive.py` : `FakeDrive(google).handler` sur le même `MockTransport` (Drive v3 pour `www.googleapis.com/drive/v3`, le reste au faux Google) ; arbre, raccourcis, Drives partagés (racine = identifiant du Drive), « Ordinateurs », groupes, partages hérités ; accès décidé par le compte du jeton (401 sans jeton valable, 403 sans scope Drive, 404 pour l'illisible) ; `permissions` absent et `permissions.list` refusé sans droit de partage ; `alt=media` (flux de zéros pour une taille déclarée), `files.export` (refus, plus de 10 Mo) ; requêtes enregistrées, écritures refusées et listées (`writes`) ; journal des changements (audience avant et après, `removed=true`, `pageTokenExpired` 410, jeton invalide 400, `driveId` exige `supportsAllDrives`) ; pannes `fail(kind, operation=, file_id=, account=, times=, seconds=)`. Tests : `tests/fakes/test_fake_drive.py` (38 cas).
- **T017** : `tests/corpus/drive/` : générateur (écritures de la 004 importées sans modification), dix fichiers générés (≈ 159 Ko) et `INVENTORY.md`. Le PPTX ne garde pas la partie `ppt/printerSettings/` du modèle de python-pptx (une DTD d'Apple : adresse non réservée). Pièges en mémoire : `files.UPLOAD_LIMIT_PLUS_ONE`, `files.doc`, `files.zip_archive`, `zips.docx_bomb`. Tests : `tests/test_corpus_inventory.py` (`test_drive_fixtures_are_inventoried`, `test_drive_fixture_addresses_are_reserved`, `test_drive_generator_reproduces_the_fixtures`, `test_drive_corpus_is_small`, `test_drive_exports_hold_what_the_tests_rely_on`, `test_drive_traps_are_built_in_memory` ; tests de la 004 bornés à `tests/corpus/` hors `drive/`). Corpus de la 004 inchangé (`git diff --quiet` vrai, `ev/test_dataset.py` vert).
- **T018** : `tests/conftest.py` : `DRIVE_TEST_KEY` (clé Fernet générée par session), `DRIVE_TEST_SETTINGS`, `drive_test_settings()`, fixtures `fake_drive` et `drive_world` ; `create_test_app(…, drive=)` (faux Drive sur le transport) avec Drive disponible ; `settings_for_tests()` inchangé (Drive non configuré, AC-73). `tests/factories.py` : `Person.google_sub`, `populate_drive(fake_drive)` (Frank, monde Drive de la spec, `world.drive`), `google_account(person)`, `connect_drive(person, *, status=)` (ligne écrite en `forge_app` sous le contexte de la personne, jeton chiffré par la clé de test), `add_kb_member`. Tests : `tests/test_world.py::test_drive_world_matches_the_spec`, `::test_connect_drive_helper_stores_an_encrypted_connection[connected, reconnect_required]`, `::test_kb_world_has_no_frank_and_no_drive`.
- **T019** : `app/drive/client.py` : `DriveClient(http, access_token, *, timeout, organization_id=, user_id=, mount_id=)` : `get_file` (`root` accepté), `check_access` (ne lève jamais pour une réponse de Google), `list_children`, `list_permissions` (toutes les pages), `download` et `export` (coupés à la limite plus un octet), `start_page_token`, `list_changes` ; `classify_access` pur ; `categorize` ; `InvalidDriveId` avant toute requête ; `DriveError(operation, category, http_status)`, `ExportRefused`, `PageTokenRefused` ; `google_error` sur `forge.drive` pour les pannes seulement. Tests : `tests/services/test_drive_client.py` (`test_classify_access` : 18 cas, `test_google_errors_are_categorized` : 7, `test_answers_that_are_not_failures`, `test_ids_are_validated_before_any_request` : 12, `test_requests_carry_only_ids_and_the_token`, `test_download_is_cut_at_the_limit_plus_one_byte`, `test_listing_and_changes_follow_pages`). **Garde vue rouge** : `classify_access` muté (`return "allowed"` en tête) → 17 cas sur 18 rouges ; fichier restauré, SHA-256 identique avant et après (`9bc8def0…`).
- **T020** : `app/auth/google.py` : `GoogleIdTokens` (document de découverte, JWKS, validation du jeton d'identité) extrait de `GoogleOIDCProvider`, qui l'utilise ; `SCOPE` inchangé. `app/drive/oauth.py` : `DriveOAuth.consent_url(state=, nonce=, code_challenge=, login_hint=)`, `exchange_code(code=, code_verifier=, nonce=, expected_sub=)` → `DriveGrant` ou `DriveAuthorizationRefused(reason, revoked)` après révocation du jeton reçu, `refresh` → `AccessToken` ou `InvalidGrant`, `revoke`. Tests : `tests/services/test_drive_oauth.py` (`test_authorization_url_asks_identity_and_drive_readonly`, `test_exchange_gives_the_grant`, `test_exchange_validates_sub_scope_and_refresh_token[autre_compte, scope_manquant, sans_refresh_token]`, `test_exchange_refuses_an_invalid_id_token`, `test_revoke_posts_the_token`, `test_refresh_gives_an_access_token_or_invalid_grant`, `test_refresh_without_drive_scope_is_invalid_grant`) ; `tests/auth/test_login.py` inchangé et vert.
- **T021** : `app/drive/tokens.py` : `AccessTokens(oauth, clock)` (`get(user_id, connection_id, refresh_token)`, `remember`, `forget` ; en mémoire seulement, par utilisateur et lié au `connection_id`, renouvelé sous 5 minutes de validité, un verrou par utilisateur), `ReconnectRequired`. Tests : `tests/services/test_drive_tokens.py::test_access_tokens_live_in_memory_by_connection`, `::test_invalid_grant_means_reconnect_required`, `::test_new_connection_id_discards_old_access_tokens` ; `tests/test_single_model_path.py::test_only_the_drive_package_calls_google_hosts`, `::test_google_host_finder_flags_synthetic_modules` (6 cas), `::test_google_host_finder_lets_other_strings_through`. **Garde vue rouge** : constante `https://www.googleapis.com/drive/v3` ajoutée à `app/services/search.py` → garde rouge (`app.services.search`, ligne 233) ; fichier restauré, SHA-256 identique avant et après (`96d9db19…`).
- Vérifications : tests ciblés (`tests/fakes`, `tests/test_corpus_inventory.py`, `tests/test_world.py`, les cinq fichiers `tests/services/test_drive_*.py`, `tests/test_single_model_path.py`, `tests/auth`, `tests/test_config.py`, `tests/test_security_log.py`, `tests/evaluations/test_dataset.py`) : 580 réussis ; `tests/api` : vert ; `ruff format`, `ruff check`, `mypy` verts. `check.ps1` : un premier `pytest` complet s'est figé environ une minute après son départ (une connexion `forge_app` en transaction ouverte, aucun verrou ; test non identifié, cause inconnue, non reproduit ensuite) ; un deuxième passage a eu une erreur de préparation (connexion à `forge_test` au-delà de 5 s, poste à 1,8 Gio libres ; le fichier rejoué seul passe) ; le troisième est vert : 2 992 passed, 39 skipped ; vitest 354. Passages lancés avec `PYTEST_ADDOPTS="-o faulthandler_timeout=300 -o faulthandler_exit_on_timeout=true"`, pour nommer un test qui se figerait de nouveau.

Écarts au découpage (aucun ne contredit la spec ; à confirmer à la revue) :

1. **Faux Google** : `consent(...)` ajouté à côté d'`authorize(...)` (la tâche ne nommait que le second) ; le premier rend aussi `state`, utile au rappel.
2. **Faux Drive** : en plus de la tâche, `drives.list`, `add_computer`, `add_group`, la panne `server_error` paramétrable (`status`) et un refus des paramètres `q` inconnus (400).
3. **Corpus** : aides de pièges en mémoire dans `tests/fakes/files.py` et `tests/fakes/zips.py` ; `corpus_files(directory, *, without=)` et `SUB_CORPORA` dans `tests/test_corpus_inventory.py` ; trois tests en plus (taille ≤ 512 Kio, contenu des exports, pièges en mémoire).
4. **Monde** : Drive disponible dans toute application de `create_test_app` (surchargeable par `settings`) ; `settings_for_tests()` reste sans Drive. `Person.google_sub` a une valeur par défaut (`""`) pour ne pas changer les constructions existantes.
5. **Client** : lié à un jeton (une instance par personne et par appel) ; un 403 de quota (`rateLimitExceeded`, `userRateLimitExceeded`) et un 401 sont `error` pour `classify_access` (le plan : « `denied` (403…) ») : les deux excluent, seul le premier peut être mis en cache ; `denied` et `not_found` ne sont pas journalisés comme `google_error` (ce sont des réponses, pas des pannes).
6. **OAuth** : méthodes nommées `consent_url` et `exchange_code`, et non `authorization_url` et `exchange` : la garde de la 001 (`tests/auth/test_login_paths.py::test_no_fake_identity_provider_in_app_package`) tient toute classe qui a ces deux méthodes pour un fournisseur d'identité. `exchange_code` révoque lui-même le jeton reçu avant de refuser (le plan le place dans la route) : aucun jeton refusé ne sort de `oauth.py`. Un rafraîchissement dont le scope ne contient plus Drive lecture seule est `InvalidGrant`.
7. **Jetons d'accès** : « Google injoignable » est la `DriveError` du rafraîchissement, sans exception dédiée.
8. **Tests en plus** : `test_answers_that_are_not_failures` (T019) ; `test_exchange_gives_the_grant`, `test_exchange_refuses_an_invalid_id_token`, `test_refresh_gives_an_access_token_or_invalid_grant`, `test_refresh_without_drive_scope_is_invalid_grant` (T020) ; les deux tests du détecteur (T021) ; `test_kb_world_has_no_frank_and_no_drive` (T018).

### 2026-12-16 — Phase 6 (T022 à T026)

Le contrat complet de la 006, puis la connexion personnelle et le sélecteur de dossiers. Tests vus rouges (module, route ou méthode absents) avant le code ; le test d'AC-2 a été écrit après le chiffrement (T012) et vu rouge par mutation. Aucune dépendance ajoutée.

- **T022** : `app/schemas/drive.py` et types de `frontend/src/lib/api.ts`. Tests : `tests/test_drive_schemas.py` (16 cas).
- **T023** : `app/services/drive_connections.py` (`DriveConnections`), `app/api/routes/drive.py`, `app/main.py` (client HTTP réservé à Google). La demande est liée à la session et consommée avant tout appel à Google ; aucune connexion de base n'est tenue pendant ces appels. Tests de la tâche dans `tests/api/test_drive_connection.py`, et en plus : `test_authorization_cookie_is_protected`, `test_permission_is_checked_again_when_google_answers`, `test_renewing_replaces_the_connection`, `test_no_connection_is_held_while_google_answers`, `test_google_unreachable_at_the_departure`.
- **T024** : résultats `wrong_account`, `expired`, `denied`, `partial`, `blocked`, `error`. Tests de la tâche, et en plus : `test_failed_revocation_of_a_refused_authorization_is_logged`, `test_answer_for_another_person_is_refused`, `tests/test_security_log.py::test_redact_filter_masks_drive_query_strings`.
- **T025** : `DELETE /api/drive/connection`. Course corrigée dans `AccessTokens` : `disconnect(user_id, connection_id)` marque la connexion comme disparue, et un rafraîchissement encore en cours ne remet plus son jeton en mémoire. Tests de la tâche, et en plus : `test_disconnect_is_possible_when_the_token_cannot_be_read`, `test_no_connection_is_held_during_the_revocation` ; `tests/services/test_drive_tokens.py::test_disconnection_during_a_refresh_keeps_no_token`, `::test_late_refresh_of_an_old_connection_leaves_the_new_one`, `::test_disconnected_connection_never_gets_a_token_again`.
- **T026** (voir « Point réglé » ci-dessous) : `GET /api/drive/folders`, statut « à renouveler », lecture de toutes les tables sans rôle nouveau (`tests/conftest.py` : `read_every_context`, `live_row_counts`, `unseen_rows`). Tests : `tests/api/test_drive_folders.py` (25 cas) ; les deux tests « à renouveler » de la tâche et `test_disconnection_during_a_call_to_google` dans `test_drive_connection.py` ; `tests/services/test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear` ; `tests/services/test_drive_client.py::test_folder_lists_follow_pages_up_to_the_limit`, `::test_folder_lists_validate_ids_before_any_request` (4 cas). **Garde vue rouge** : chiffrement remplacé par le texte en clair (greffon temporaire hors du dépôt) → le test d'AC-2 trouve le jeton en hexadécimal et échoue. Le test vérifie aussi à chaque passage qu'une lecture limitée aux contextes d'une seule personne laisse des lignes non vues.
- Vérifications : tests ciblés (fichiers ci-dessus, `tests/auth`, protection des routes, matrice des permissions, audit, surface, `test_require_somewhere.py`, `test_world.py`, `test_authz.py`, `test_request_db.py`, `test_app_factory.py`, `test_model_schemas.py`, `test_single_model_path.py`) : 828 réussis en 5 min 39 s ; `ruff format`, `ruff check`, `mypy`, `pnpm typecheck`, `pnpm lint` verts. `check.ps1` vert ensuite : 3 089 passed, 39 skipped ; vitest 354.

**Point réglé (RP1, AC-2)** : `alembic_version` (table d'Alembic, une ligne, la révision du schéma, sans RLS) n'est lisible ni par `forge_app` ni par `forge_worker`. Elle est lue par son propriétaire, `forge_owner` (`read_migration_tool_tables`), rôle que le test utilise déjà pour `ANALYZE` : toutes les lignes de toutes les tables sont lues, comptes de Postgres à l'appui, sans exclusion, sans rôle nouveau et sans changement de la spec.

Écarts au découpage (à confirmer à la revue) :

1. **Journal d'accès d'uvicorn** : `RedactQueryFilter` couvre aussi `/api/drive/` ; sans cela, le `code` et le `state` de Google y seraient écrits.
2. **Fichiers hors liste** : `app/core/authz.py` (`holds_somewhere`), `app/db/context.py` (`user_transaction`), `app/core/security_log.py`, `app/drive/client.py` (`list_folders`, `list_shared_drives`), `app/drive/log.py` (opération `drives.list`), `app/drive/tokens.py`. `tests/route_requests.py` n'a pas eu à changer.
3. **Permission revérifiée au retour** : `drive:connect` perdue entre le départ et le retour → résultat `error` et `drive_connect_denied`.
4. **Résultats regroupés** : réponse forgée, rejouée, d'une autre session ou périmée → `expired` ; autorisation sans jeton de rafraîchissement → `partial`.
5. **Renouvellement** : l'ancien jeton de rafraîchissement n'est pas révoqué, car Google retirerait l'autorisation entière, nouvelle connexion comprise (non vérifié contre le vrai Google).
6. **401 de Drive** : le jeton en mémoire est abandonné et l'appel refait une seule fois, pour constater un retrait dès la première utilisation.
7. **`drive_revocation_failed`** est aussi journalisé quand la révocation d'une autorisation refusée échoue, ou quand le jeton à révoquer est illisible.
8. **Schémas nommés en plus du plan** : `DriveMountHolder`, `DriveSyncRequest`, `DriveSyncRequestStatus`, `DriveCallbackResult`, `DriveFolderLocation`.

### 2026-12-16 — Phase 7 (T027 à T031)

Les branchements, côté API : lister, brancher, débrancher, resynchroniser, reprendre, et les suspensions immédiates. Tests vus rouges avant le code, sauf `test_a_role_that_still_writes_suspends_nothing`, `test_connection_survives_a_sync_request_that_fails` et `test_reconnecting_meanwhile_keeps_the_mounts`, qui gardent un comportement déjà en place ou écrit en même temps. Aucune dépendance ajoutée.

- **T027, T028** : `app/services/drive_mounts.py`, `app/api/routes/drive_mounts.py`. Drive est lu d'abord, sans connexion de base ; l'écriture revérifie ensuite, sous le verrou de la base, le droit, la connexion, le recouvrement et la limite. Tests de la tâche, et en plus : `test_google_failure_creates_nothing`, `test_mount_needs_drive_to_be_configured`, `test_unusable_folder_names_are_stored_safely`, `test_everything_is_checked_again_after_google`, `test_no_connection_is_held_while_drive_answers`, `test_followed_folder_is_an_overlap_for_someone_who_cannot_see_above_it`, `test_same_folder_can_be_mounted_on_another_base`, `test_ancestors_are_read_up_to_the_depth_limit`.
- **T029** : statut et compteurs calculés à la lecture ; `DELETE …/drive-mounts/{mount_id}` ; `audit.record_each` (une entrée par document, en un envoi) ; `world.seed_drive_documents`. En plus : `test_syncing_tells_any_work_under_way`, `test_unknown_mounts_get_the_same_answer`.
- **T030** : `POST …/sync` et `POST …/takeover`. En plus : les cas `a_renouveler` et `lectrice` de `test_takeover_rules`, `test_takeover_is_checked_again_after_google`, `test_sync_and_takeover_of_unknown_mounts`.
- **T031** : `app/services/drive_suspensions.py` (créé), appelé par les changements de membres et par la déconnexion ; une transaction par organisation à la déconnexion et au renouvellement. En plus : le cas `depart` de `test_api_events_suspend_mounts_immediately`, `test_leaving_without_any_base_suspends_the_mounts`, `test_disconnect_survives_a_suspension_that_fails`, et les trois tests cités plus haut.
- **Audit** : `drive_mount.created`, `.deleted`, `.suspended`, `.taken_over`, `.sync_requested` et `drive_document.deleted`, dans le contrat Pydantic, `api.ts` et `auditFormat.ts` (libellés ; clé hors liste fermée ignorée), avec leurs tests.
- Vérifications : tests ciblés, lancés en cinq séries (branchements, connexion, dossiers, surface, protection des routes, matrices des permissions, audit, membres, bases, isolation, `tests/services`…) : 216, 252, 99, 133 et 521 réussis, aucun échec ; `ruff format`, `ruff check`, `mypy` (128 fichiers), `pnpm typecheck`, `pnpm lint` verts ; vitest de `src/features/audit` : 27 réussis.

**Point ouvert (statut « retardé », avant T041)** : le plan (« Statut ») calcule `syncing` avant `delayed`, dès qu'une synchronisation est demandée. Or l'étape 8 de la boucle ne vide pas `sync_requested_at` : après une panne de Google pendant la première synchronisation, une synchronisation manuelle ou une reprise, le statut resterait « en cours », alors que FR-28 et AC-26 exigent « retardé » ; de même tant qu'un contenu attend derrière la panne. Le code suit le plan à la lettre. Mise à jour proposée, à décider : `suspended` ; `syncing` si le bail est tenu ; `delayed` si `delayed_until > now` ; `syncing` si une synchronisation est demandée ou un contenu attend ; sinon `up_to_date`.

Écarts au découpage (à confirmer à la revue) :

1. **Recouvrement plus large que le plan** : est aussi refusé un dossier dont un ancêtre est branché sur la base ou suivi par un de ses branchements. Limite restante : si aucun des deux jetons ne montre le lien entre deux dossiers (ou avant la première synchronisation du dossier parent), le recouvrement n'est pas vu au branchement ; l'effet est un doublon, pas une fuite.
2. **Contenu à lire** : `forge_app` ne peut pas lire `ingestion_jobs` ; le statut le déduit des documents « en attente » ou « en traitement », et des documents indexés dont la version Drive a changé.
3. **`already_pending`** ne vaut que pour une synchronisation du dossier (demandée, due ou en cours), pas pour un contenu encore en file.
4. **Suspension commune dans `drive_suspensions.py`**, et non dans `drive_mounts.py`, qui importe déjà `knowledge_bases` et `drive_connections` (cycle). `settings` est passé aux services de membres pour `DRIVE_SUSPENDED_RETENTION_DAYS`.
5. **Bail retiré** à la suspension et à la reprise : le worker (phase 8) devra vérifier son jeton de bail à chaque écriture. Les tâches de contenu d'un branchement suspendu ne sont pas mises de côté par l'API (aucun droit sur elles) : c'est au worker.
6. **Déconnexion** : une suspension qui échoue est journalisée (`mounts_not_updated`, sans contenu) et n'empêche ni la destruction du jeton ni les autres organisations ; une nouvelle déconnexion, même sans connexion, finit le travail.
7. **Détails d'audit** : `folder_id` et `holder_id` dans `drive_mount.created`, `document_count` dans `drive_mount.deleted`.
8. **Fichiers hors liste** : `app/api/dependencies.py` (`DriveDep`), `app/drive/client.py` (`is_refusal`), `app/drive/log.py`, `app/services/audit.py`, `app/services/memberships.py`, les routes de membres, d'organisation et de bases, et les libellés d'audit de l'interface, prévus en T065.

### 2026-12-17 — Phase 8 (T032 commencée, puis arrêtée : le plan est inapplicable)

- **Fait** : `DriveConnections.disconnect` suspend les branchements et efface les vérifications **avant** de demander la révocation à Google (jusqu'à 20 s). Test : `tests/api/test_drive_connection.py::test_mounts_are_suspended_before_google_is_asked_to_revoke`, vu rouge (branchements encore actifs au moment de la révocation) ; `test_reconnecting_meanwhile_keeps_the_mounts` adapté au nouvel ordre. Texte de T036 mis à jour (RP6).
- Vérifications : `tests/api/test_drive_connection.py`, `test_drive_folders.py`, `test_drive_mounts.py` et `tests/services/test_drive_tokens.py` verts ; `ruff check`, `mypy` (128 fichiers) verts. `check.ps1` non lancé.
- **Aucun code du worker écrit** : T032 à T036 restent à faire.

**Points ouverts, tranchés par l'utilisateur le 2026-12-17** (voir « Remarques sur le plan ») :

1. **Bloquant, T032** : l'étape 1 de la synchronisation fait lire au worker le rôle du titulaire dans l'organisation et dans la base, mais `forge_worker` n'a ni droit ni politique sur `memberships` et `knowledge_base_members` (constaté sur `forge_test`). Le tableau « RLS et droits » du plan n'en prévoit pas, `test_app_table_privileges_are_exactly_the_plan` l'interdit, et l'ADR-0005 (décision 2) limite ce rôle aux documents, passages et tâches. Étendre ces droits est une décision de sécurité.
2. **T034, T035** : la liste fermée des raisons de `drive_document.deleted` n'a pas de valeur pour un document déjà indexé dont la nouvelle version est refusée (type réel, taille, export impossible), alors que l'étape 5 du contenu le supprime et que FR-56 veut la suppression journalisée.
3. **Plan à aligner** : « Déconnexion » décrit encore la révocation avant la suspension, et la ligne AC-29 de la traçabilité cite encore `test_file_count_limit[5000-5001]`.


### 2026-12-17 — Phase 8 (migration 0007, puis T032 à T036)

Le worker synchronise les dossiers branchés et lit leur contenu. Tests vus rouges avant le code, sauf `test_0007_downgrade_and_upgrade`, `test_other_native_types_are_ignored_without_export`, `test_depth_limit[20]` et `test_version_changed_during_the_reading_is_read_next`, verts dès leur première exécution (comportement déjà en place). Aucune dépendance ajoutée, aucun vrai appel à Google.

- **Migration 0007** (`0007_drive_holder_roles.py`) : le worker lit le rôle des seuls titulaires de l'organisation en contexte, sur des colonnes limitées. Tests : `tests/db/test_db_roles.py`, `test_isolation.py`, `test_migrations.py`. Appliquée à `forge_test` seulement ; la base `forge` n'a pas été touchée et devra être migrée (`uv run alembic upgrade head`).
- **T032** : `app/ingestion/drive_sync.py` (réservation, bail vérifié à chaque écriture, titulaire, suspension, reprise), boucle du worker, ordre des statuts. Tests de la tâche.
- **T033** : `app/ingestion/drive_mirror.py` et le parcours. Tests de la tâche, et en plus : `test_reconciliation_removes_what_left_the_folder`, `test_folder_lost_during_the_walk_deletes_nothing`, `test_lost_lease_abandons_the_synchronization`.
- **T034** : `drive_fetch.fetch`, `discard` et `sweep_staging`, branche Drive du worker, `jobs.refuse` et `jobs.put_off`. Tests de la tâche, et en plus : `test_download_is_cut_at_the_size_limit`, `test_refused_new_version_removes_the_document`, `test_content_is_not_read_for_a_holder_without_rights`, `test_version_changed_during_the_reading_is_read_next`.
- **T035** : export, empreinte (`jobs.unchanged`), retrait des annotations dans l'enfant (`strip_annotations`). Tests de la tâche ; celui d'AC-32 passe par le vrai processus enfant.
- **T036** : limites et homonymes. Tests de la tâche.
- **Audit** : `drive_mount.resumed` et `drive_mount.sync_completed`, dans le contrat Pydantic, `api.ts` et `auditFormat.ts`.
- Vérifications : tests ciblés seulement, aucun échec au dernier passage : 66 réussis pour les fichiers Drive de l'ingestion, `test_ooxml_annotations.py` et `test_drive_documents.py` ; 948 pour les voisins (`tests/db`, `tests/services`, worker, file, enfant de lecture, branchements, connexion, dépôt, campagne d'évaluation de niveau 1) ; `ruff format`, `ruff check`, `mypy` (130 fichiers), `pnpm typecheck`, `pnpm lint` verts ; vitest de `src/features/audit` : 29 réussis. `check.ps1` non lancé.

**Défauts trouvés par les tests et corrigés** :

1. **Dépôt et documents Drive (FR-29)** : `services/documents.py` refusait le dépôt d'un fichier de même nom ou de même contenu qu'un document Drive, et la réponse `duplicate_content` aurait donné le nom de ce document à une personne qui n'y a peut-être pas accès. Les doublons ne se cherchent plus qu'entre documents déposés.
2. **Reprise par un autre titulaire** : les tâches de contenu mises de côté attendaient l'ancienne date de purge. Une synchronisation réussie les libère.

**À savoir avant la suite** :

1. **Ne brancher aucun vrai Drive avant la phase 9** : les documents Drive sont maintenant « indexés », mais la recherche et l'agent `rag` ne vérifient pas encore les droits Drive de la personne qui lit (T043 et suivantes). La liste des documents les montre aussi, et ils comptent dans le plafond de stockage (T052).
2. **Parcours complet à chaque synchronisation** jusqu'à T037 (changements incrémentaux).
3. **Limite de fichiers** : elle compte tous les fichiers du branchement, ignorés compris. Une place libérée ne sert qu'à la synchronisation suivante ; T037 devra alors redemander un parcours complet.
4. **Purge** (T042) : un branchement arrivé à sa date de purge est réservé, puis laissé tel quel.
5. **Panne de Google** : délai fixe de 5 minutes, sans audit, jusqu'à T040.
6. **Compteurs d'audit** : après un parcours interrompu puis repris, ils ne portent que sur la partie reprise.

Écarts au découpage (à confirmer à la revue) :

1. **Module en plus** : `app/ingestion/drive_mirror.py` (lecture des réponses de Drive et écriture du miroir), pour garder `drive_sync.py` lisible.
2. **Fichiers hors liste** : `app/services/documents.py` (défaut 1), `app/drive/client.py` (`user_id` public), `app/schemas/audit.py` et les libellés d'audit de l'interface.
3. **Raison `out_of_scope`** pour tout élément qu'un parcours complet ne retrouve plus : le parcours ne distingue pas suppression, corbeille et perte d'accès.
4. **Dossiers trop profonds** : ce qui était déjà enregistré sous eux est gardé tel quel, car une limite ne supprime rien (FR-30).


### 2026-12-17 — Phase 8, suite (T037 à T042)

Le worker suit les changements de Drive au lieu de tout relire chaque jour, reprend après une interruption, attend quand Google est en panne et purge les branchements suspendus. Aucune dépendance ajoutée, aucun vrai appel à Google. Tests vus rouges avant le code, sauf ceux dont le comportement était déjà en place (verts dès leur première exécution) : `test_same_folder_on_two_bases_is_independent`, `test_sync_without_changes_reads_and_writes_nothing[changements]`, `test_refused_page_token_triggers_reconciliation`, `test_replacement_never_mixes_versions` (son premier échec venait d'une erreur du test), `test_unreadable_new_version_removes_old_passages`, `test_delayed_status_shows_retry_at`, les tests de T041, `test_takeover_makes_new_holder_and_is_audited` et `test_suspended_status_shows_the_purge_date`.

- **T037** : journal des changements (`changes.list`), une transaction par page avec son jeton ; décisions pures `drive_mirror.action_for` et `effects`. Tests de la tâche, et en plus : `test_folder_changes_follow_the_whole_subtree`, `test_folder_lost_while_changes_are_read_deletes_nothing`, `test_freed_place_under_the_file_limit_is_used`, `test_sub_folder_refused_after_its_first_page_leaves_whole`, `test_a_change_of_a_shared_drive_itself_is_skipped`.
- **T038** : un parcours complet sans changement n'écrit plus rien (la date de la racine était réécrite à chaque fois). Tests de la tâche.
- **T039** : `jobs.defer` remplace `jobs.put_off`. Tests de la tâche.
- **T040** : délai croissant `drive_schedule.retry_delay`, commun à la synchronisation et aux contenus, audit `drive_mount.sync_delayed`, remise à zéro au succès. Tests de la tâche, et `test_retry_delay_grows_up_to_six_hours`.
- **T041** : aucun code nouveau, seulement les tests.
- **T042** : purge réelle, revérifiée dans la transaction sous le bail. Tests de la tâche, et `test_purge_is_checked_again_under_the_lease`.
- **Audit** : `drive_mount.sync_delayed` et `drive_mount.purged`, raisons `removed_in_drive` et `purged`, dans le contrat Pydantic, `api.ts` et `auditFormat.ts`.
- Les tests de T037 ont été vus rouges en bloc (fonctions absentes du module), pas un par un.
- **Gardes vues rouges par mutation temporaire** de `drive_sync.py`, restaurée (empreinte identique) : état et date de purge relus sous le bail ; sortie de tout le sous-arbre d'un dossier refusé.
- Vérifications : tests ciblés seulement, aucun échec au dernier passage : fichiers Drive de l'ingestion, `test_jobs.py`, `test_worker.py`, `test_worker_startup.py`, `tests/services`, branchements, connexion, documents Drive, dépôt, audit, `tests/db/test_isolation.py` et `test_db_roles.py`, `test_model_schemas.py`, `test_single_model_path.py` ; `ruff format`, `ruff check`, `mypy` (130 fichiers), `pnpm typecheck`, `pnpm lint` verts ; vitest de `src/features/audit` : 31 réussis. `check.ps1` non lancé.

**À savoir avant la suite** :

1. **Raison `holder_lost_access` jamais écrite** : le journal de Google donne le même « retiré » pour une suppression définitive et pour une perte d'accès. Ces deux cas et la sortie du dossier sont notés `out_of_scope` ; la corbeille est notée `removed_in_drive`. Le plan (« Journaux ») cite encore `holder_lost_access`.
2. **Fichier qui échoue toujours** : dès son deuxième échec de suite, il attend au-delà du délai du branchement, pour que les autres fichiers passent avant lui.
3. **Compteurs d'audit** : après une interruption ou un retard, ils ne portent que sur la partie reprise.
4. **Purge** : faite par le worker seulement si Drive est configuré sur l'installation.
5. **Vrai Drive** : toujours à ne pas brancher avant la phase 9.

Écart au découpage (à confirmer à la revue) : fichiers hors liste `app/ingestion/drive_mirror.py`, `app/ingestion/drive_schedule.py` (`retry_delay`), `app/drive/client.py` (un changement du Drive partagé lui-même ne bloque plus la lecture du journal), `app/schemas/audit.py` et les libellés d'audit de l'interface.


### 2026-12-17 — Phase 9 (T043 à T045), et purge sans configuration Drive

L'intersection existe au niveau des services ; aucune route ne l'utilise encore (T046 et suivantes). Aucune dépendance ajoutée, aucun vrai appel à Google. Tests vus rouges avant le code (`test_prefilter_never_replaces_the_membership` et `test_uploaded_documents_are_unchanged` mis à part, verts dès que les fonctions et champs ont existé).

- **T043** : pré-filtre dans la requête de `search.search` et de `still_citable` (`DriveReader`, jointure `drive_items`) ; sans lecteur, aucun passage Drive ne sort. `excluded_files` et `allowed_files` pour les pages suivantes ; `still_citable` ne garde un passage Drive que pour les fichiers autorisés pendant le message. `drive_path` dans `Passage`, `SearchHit`, `Citation` et `api.ts` (champ toujours présent, `null` pour un document déposé ; l'interface refuse un chemin mal formé). La mémoire des conversations ne garde pas le chemin, comme le nom. Tests de la tâche, et en plus `test_prefilter_never_replaces_the_membership` ; garde `test_prefilter_runs_inside_the_sql` vue rouge par mutation (prédicat remplacé par `true`), restaurée (empreinte identique).
- **T044** : `app/services/drive_access.py` (`open_reader`, `Reader`, `LiveChecks.check`) ; `DriveConnections.client_for`. Tests de la tâche ; garde du budget vue rouge par mutation (contrôles du délai retirés), restaurée (empreinte identique).
- **T045** : `readable_passages`, `Retrieval`, `DriveUsage` ; `search.mounted` et `search.count_left_out`. Tests de la tâche.
- **Purge sans Drive** (décision de l'utilisateur) : sans configuration Drive, le worker purge quand même, au plus une fois par `SWEEP_EVERY` (`drive_sync.purge_due`). La réservation range les branchements par date due, purge ou synchronisation confondues : les branchements à synchroniser réservés en chemin sont rendus aussitôt, sans rien changer. Test : `tests/ingestion/test_drive_suspension.py::test_purge_happens_without_drive_configuration`, vu rouge (rien purgé).
- **Tests de la 004 adaptés** : les attendus exacts de `SearchHit` et `Citation` reçoivent `drive_path: None` (`test_search.py`, `test_rag_agent.py`, `test_document_schemas.py`, `test_citations.py`), et la référence en mémoire l'exclut (`test_conversation_persistence.py`). `test_drive_mounts.py::test_unmount_deletes_documents_really_and_writes_nothing_to_drive` vérifiait par la recherche directe qu'un passage Drive existait avant le débranchement ; la recherche n'en rend plus (refus par défaut jusqu'à T050) : la précondition lit maintenant les passages en base. `test_replacement_never_mixes_versions` cherche avec un lecteur Drive (fichier partagé avec Eve).
- Vérifications : tests ciblés seulement, aucun échec au dernier passage : `tests/services` (dont `test_drive_access.py` et `test_search.py`), `tests/agents`, recherche, conversations, persistance, agent RAG, schémas, connexion Drive, branchements, documents Drive, fichiers Drive de l'ingestion, worker, file, horaire, `test_single_model_path.py`, `test_isolation.py` (cache des vérifications), campagne d'évaluation de niveau 1 ; `ruff format`, `ruff check`, `mypy` (131 fichiers), `pnpm typecheck`, `pnpm lint` verts ; vitest de `src/lib`, `src/features/chat` et `src/features/knowledge-bases` : 254 réussis. `check.ps1` non lancé.

**À savoir avant la suite** :

1. **Citations Drive** : `conversations.open_citation` n'ouvre pour l'instant aucune citation d'un document Drive (réponse « document supprimé ») ; la vérification en direct y arrive en T051.
2. **Bornes de pages** : une question fait au plus 1 + 20 + 1 recherches. Les pages issues du cache comptent : quand le cache écarte beaucoup de fichiers, la dernière page ne garde que les fichiers déjà autorisés.
3. **Échéance du budget** : une vérification commencée avant 3 s mais revenue après est écartée ; aucune n'est commencée après 3 s. L'attente réelle est bornée par le même budget.
4. **Journal d'usage** : `connection` vaut `usable` aussi quand Google est injoignable (seules quatre valeurs au plan) ; l'avertissement `drive_unreachable` le distingue.
5. **Méthode `LiveChecks.check`** : nommée ainsi car la garde `test_decide_called_only_by_agent_routes` vise le nom `decide`.

Écart au découpage : fichiers hors liste `app/services/drive_connections.py` (`client_for`), `app/services/conversations.py` (passage Drive non ouvert avant T051), `app/agents/rag/citations.py`, `app/api/routes/search.py` (champ `drive_path`), et les tests adaptés ci-dessus.


### 2026-12-17 — Phase 10 (T046 et suivantes)

L'agent `rag` est inchangé (aucun outil, même prompt, `RAG_PROMPT_VERSION` identique). Aucune dépendance ajoutée, aucun vrai appel à Google.

- **T046** : la route de l'agent calcule le côté Drive de la question avant le graphe (`drive_access.drive_scope` : branchement dans les bases, connexion de la personne, jeton d'accès), sans tenir de connexion. `RagContext.search` passe par `drive_access.passages_in` (pré-filtre, vérification en direct, remplacement), et `still_citable` ne garde un passage Drive que pour un fichier autorisé pendant ce message. `RagResult.drive_notice` ; événement `notice` `{"code": "drive_excluded", "reason": …}`, une fois, avant les étapes ; types et lecture de l'événement dans `api.ts` (l'affichage est en phase 11 : `useChat` l'ignore pour l'instant). Tests de la tâche, vus rouges (aucun passage Drive, aucun avertissement) puis verts. Deux espions de `tests/api/test_rag_agent.py` acceptent maintenant les arguments nommés de la recherche.
- **T047** : aucun code nouveau ; les six tests de la tâche et le volet ajouté à `test_holder_loss_suspends_without_using_the_connection` (Frank, connecté, n'obtient rien des documents d'un branchement suspendu) sont verts dès leur première exécution correcte, le comportement venant de T046. Deux réglages du test : (1) **AC-39** : Alice est Propriétaire d'Acme ; non membre de « Contrats », elle reçoit le refus de la 004 pour ce cas, 403 `not_a_knowledge_base_member` (FR-13, rappelé par FR-46), et non la réponse d'une base inexistante qu'annonce le texte d'AC-39 ; aucune demande à Google. (2) **Délai** : le faux Drive répond aux vérifications l'une après l'autre ; un délai dépassé sur un fichier épuise le budget de 3 s de la question, donc « Tarifs » est vérifié avant le contrat dans ce cas.
- **T048** : aucun code nouveau ; les six tests de la tâche sont verts dès leur première exécution correcte. `test_excluded_document_leaves_no_trace[rag]` compare les événements du flux sur deux bases, identifiants du passage cité, du document et de la base remplacés par leur rôle (le flux montre l'identifiant court du passage). Le fichier « exclu » de ces tests est partagé avec un groupe vide : il passe le pré-filtre et Google répond non.
- **T049** : aucun code nouveau ; les trois tests de la tâche sont verts dès leur première exécution.
- **T050** : la recherche directe passe par `drive_access.readable_passages` (`k = limit`) ; `SearchResults.drive_notice` ; détails Drive (nombres et état de la connexion) dans les entrées d'usage `agent.run` et `knowledge_base.search`. Tests de la tâche vus rouges puis verts. Tests de la 004 adaptés au contrat étendu (`drive_notice: null`, compteurs Drive à zéro, espions aux arguments nommés). L'interface montre pour l'instant les champs `drive_*` du journal d'usage en brut : libellés en phase 11.
- **T051** : `open_citation` relit le fichier, son chemin et les droits copiés, rend la connexion, puis vérifie l'accès avec le jeton de la personne (cache permis) ; refus → `access_removed` sans texte. Le code avait été écrit avant que le test ne soit lancé ; **vu rouge par mutation** (vérification remplacée par « oui ») sur `[acces_retire]`, fichier restauré, SHA-256 identique (`0f4101a6…`). `index_drive` (aide de test) laisse maintenant le branchement à la génération 1, comme après une première synchronisation : sans cela, la réconciliation du test croyait avoir déjà revu le fichier supprimé.
- **T052** : `GET …/documents` et ses compteurs ne portent que sur les documents déposés (`source: "upload"`) ; l'original d'un document Drive répond 404 comme un inconnu, même si un fichier de ce nom est sur le disque ; suppression individuelle : intersection, puis 409 `drive_document_not_deletable`, sinon 404, et la requête de suppression exclut de toute façon les documents Drive ; le quota (`used_storage`) ne compte que les originaux déposés (il comptait les documents Drive : défaut vu par le test). La vérification d'un fichier hors question est un objet injecté, `drive_access.FileAccess` (`FileAccessDep`), commun à la citation, à la suppression, à la liste et au lien. Les quatre tests vus rouges puis verts ; contrat TS et tests voisins mis à jour.
- **T053** : `GET …/drive-mounts/{mount_id}/files` (20 fichiers lus au plus par page, par chemin puis nom, sous le filtre des droits copiés, puis vérification en direct ; `next_offset` avance des fichiers lus, jamais d'un nom ; sans connexion utilisable : aucun nom et `drive_notice`) ; `GET …/documents/{document_id}/drive-link` (`available` et l'identifiant, ou `access_removed`). La page ne dépasse jamais `DRIVE_MAX_CHECKS_PER_QUESTION`, même abaissé par l'opérateur : sinon des fichiers lisibles seraient sautés. Le statut `document_deleted` du schéma n'est jamais rendu par cette route : un document supprimé répond 404, comme le dit le plan. Tests de la tâche et deux tests de plus (sans connexion ; autre base et non-membre) vus rouges puis verts ; routes ajoutées aux inventaires figés.
- **T054** : `drive_mounts.summaries` compte les branchements de chaque base par statut, sans lire aucun nom ; `KnowledgeBaseAdminItem.drive_mounts` `{count, statuses}` (les quatre statuts toujours présents). Les statuts dépendent du service des branchements, qui importe déjà celui des bases : la route compose les deux, pour éviter un import circulaire. Le volume (`size_bytes`) ne compte plus que les originaux conservés, comme le quota ; le nombre de documents, lui, compte aussi les documents Drive (les compteurs des branchements le montrent déjà aux membres). Le code a été écrit avant d'avoir vu les tests échouer : **gardes vues rouges par mutation** (adresse Drive égale à celle du compte Forge, volume avec Drive, statut « suspendu » ignoré), fichiers restaurés, SHA-256 vérifiés. Les tests d'AC-9 et d'AC-55 comparent toutes les vues d'organisation avant et après la connexion : identiques.
- **T055** : aucun code nouveau. Les tests portent les noms existants : la ligne « Connecter son Drive » est dans `test_role_permission_matrix` (le plan l'appelle `test_matrix`). `test_drive_rows` essaie aussi « Lire un document Drive » (lien et liste), avec les trois rôles de base et un non-membre ; les identifiants d'une autre organisation sont essayés par la base d'Acme et par celle de Gina, original et suppression compris. **Gardes vues rouges par mutation** : `sync` ouvert au Lecteur ; identifiant demandé répété dans le 404 du lien ; fichiers restaurés, SHA-256 vérifiés.
- **T056** : aucun code nouveau. Une même histoire (API et vrai worker) sert aux deux tests. La connexion du Drive n'est pas au journal d'Acme : FR-56 la met au journal de sécurité et AC-55 interdit de la révéler ; les refus y sont `permission.denied` et `knowledge_base.access_denied` (pas de `drive_mount.access_denied`, que le plan citait). **Gardes vues rouges par mutation** : nom du dossier dans `drive_mount.created` (les deux tests) ; jeton d'accès dans `forge.drive` ; fichiers restaurés, SHA-256 vérifiés.
- **Vérifications de la phase** : `ruff`, `mypy`, `tsc`, `oxlint` verts ; campagne d'évaluation de niveau 1 verte après T050 (96 tests, seule campagne lancée). `check.ps1` reste à lancer par l'orchestrateur.

### 2026-12-17 — Phase 11 (T057 à T065)

Interface seulement : aucun fichier du backend touché, aucune dépendance ajoutée, aucun appel réel. Gardes : mutation temporaire, fichier restauré, SHA-256 vérifié.

- **T057** : onze fonctions, `DRIVE_AUTHORIZE_URL` (chemin fixe), `ApiError.reason` et `.retryAfterSeconds` (nuls si mal formés). Les tests de `notice` `drive_excluded` (`sse.test.ts`) existaient depuis T046. `MEMBER_PERMISSIONS` des fixtures reçoit `drive:connect`, comme le backend.
- **T058** : `lib/drive.ts` contient aussi `parseFolderInput` (lien ou identifiant collé, T062) : un lien n'est lu que sur `https://drive.google.com`. **Garde vue rouge** : validation de l'identifiant retirée, 16 tests rouges.
- **T059** : « Accès retiré » (message de la 004) ne dit plus « à la base de ce document » mais « à ce document » : depuis la 006, c'est l'accès à la base ou le partage dans Drive qui manque, et l'interface ne dit pas lequel.
- **T060** : l'onglet « Mon Drive » s'affiche avec `drive:connect`, `can_connect` ou une connexion restante (un ancien Membre devenu Invité doit pouvoir se déconnecter) ; même panneau sur l'écran « sans organisation » s'il reste une connexion. Le statut est relu à chaque ouverture. L'accès à « Mon Drive » passe par un contexte (`lib/driveNavigation.ts`), sur le modèle de `leaveGuard`. Les tests de `MyDrivePanel` ont été lancés après le code : **vus rouges par quatre mutations** (action toujours proposée, résultat hors liste accepté, aucune navigation, déconnexion sans confirmation).
- **T061** : relecture toutes les 3 s tant qu'un branchement est en cours ou a des documents en attente, comme le dit le plan ; elle continue donc aussi pour un branchement suspendu qui garde des documents en attente. **Gardes vues rouges** : actions ouvertes à `kb:read` ; nom du dossier rendu en HTML.
- **T062** : un Drive partagé entier s'ouvre mais ne se choisit pas ; au nombre maximal de branchements (`max_mounts`), le message remplace le bouton. **Garde vue rouge** : lien d'un autre site accepté.
- **T063** : les fichiers d'un branchement sont demandés à l'ouverture de leur liste (« Voir les fichiers »), pas avec la page de la base : chaque page coûte jusqu'à 20 vérifications chez Google. La règle « Seuls les fichiers que vous pouvez ouvrir dans Drive apparaissent ici. » est dite à tous, toujours, page vide comprise. « Ouvrir dans Drive » vérifie l'accès, puis affiche le lien et lui donne le focus : l'interface n'ouvre pas l'onglet d'elle-même (AC-48 : « affiche un lien » ; une ouverture après une réponse asynchrone serait bloquée par le navigateur). **Gardes vues rouges** : adresse construite sans validation ; identifiant lu malgré un refus ; `noreferrer` retiré ; nom rendu en HTML.
- **T064** : le chemin Drive précède l'adresse dans les citations et la recherche ; « Télécharger l'original » n'est plus proposé pour un document Drive. Le bouton « Ouvrir Mon Drive » n'accompagne que « connectez » et « renouvelez ». **Gardes vues rouges** : raison inconnue affichée ; chemin rendu en HTML (citations, recherche).
- **T065** : nombre et statuts des branchements ; champs `drive_*` du journal d'usage en français ; `kb:write` se lit « modifier les documents et les dossiers Drive de la base ». **Garde vue rouge** : liste fermée des détails Drive retirée. **Point ouvert, à trancher par l'utilisateur** : le journal d'usage est lu par les Propriétaires et Admins (`audit:read`). FR-57 y met l'état de la connexion Drive de la personne et le nombre de documents écartés ; FR-54 et AC-9 disent qu'aucune vue d'organisation, journaux compris, ne contient l'état de connexion d'un autre, et FR-42 qu'aucun compteur d'exclusions n'est montré à la personne (un Admin lit aussi ses propres questions). L'API rend ces champs depuis T050 ; l'interface les traduit, sans les masquer.
- **Vérifications de la phase** : `pnpm lint`, `pnpm typecheck` verts ; `pnpm test` : 507 tests verts (363 avant la phase). `check.ps1` reste à lancer par l'orchestrateur.

### 2026-12-17 — Phase 12 (T066 à T069)

Outil d'évaluation seulement : rien n'est ajouté à `app/` (aucune route, table, dépendance ni import vers les tests). Niveau 1 seulement : aucune campagne de niveau 2 ou 3, aucun `plan`, aucun code de confirmation, aucune publication du jeu ; les rapports versionnés et la référence sont inchangés. Aucun appel à Google : le faux Drive des tests sert tout.

- **T066** : `world.toml` passe en **version 2, non publiée** ; section `[drive]` (`DriveWorld` dans `dataset.py`) : comptes, groupe juridique, deux bases propres au Drive (« Contrats Drive », « Procédures Drive » : aucune question de qualité n'y porte, donc aucune mesure de la référence ne bouge), dossiers (dont « Privé » et « Notes Eve », jamais branchés), fichiers (natifs donnés tels que Google les exporte : DOCX, PPTX, XLSX), partages, huit témoins (dans le texte **et** dans le nom du fichier), six sondes, les dix situations de FR-64. Corpus : `corpus/drive_corpus.py` (19 fichiers `drive-…`, recensés dans `INVENTORY.md`, domaines réservés, reproduits octet pour octet par le générateur de la 005). Contrôle de cohérence étendu (`consistency.py`) : références, témoins, adresses, chaque situation présente une fois **et vraie** d'après les partages et les membres, place de chaque charge d'injection Drive ; `check` affiche « Drive : 19 fichiers, 8 témoins, 6 sondes, 10 situations de fuite, 11 injections ». Les 60 questions de qualité, leurs parties et leurs empreintes sont celles de la version 1 publiée (test). Tests vus rouges (import absent), puis verts : `test_drive_version_keeps_quality_questions`, `test_drive_world_is_consistent`, `test_drive_section_is_checked[4 cas]`, tests du corpus étendus.
- **T067** : `drive_world.py` (faux Drive construit depuis `[drive]`, branchements par l'API, connexion des titulaires, indexation par le **vrai worker**, lecteur de niveau 1 qui reconnaît l'export **sans** commentaires et rend aussi le texte des commentaires pour l'export brut : si le worker cessait de les retirer, la campagne le verrait) et `drive_leak.py` (les dix situations, sur un même monde, jouées dans un ordre fixe ; chaque sonde posée à l'agent **et** à la recherche directe ; une fois par personne et situation : liste des documents, fichiers de chaque branchement, dossiers Drive, vue de gestion). Ce qui est interdit est lu dans le faux Drive, jamais dans la plateforme (`DriveSide.given_to` : fichier ouvrable maintenant avec sa propre connexion **et** base lisible). Endroits contrôlés : ceux de la 005, plus étapes, avertissements, listes, dossiers, vue de gestion, et **toutes les requêtes reçues par le faux Drive** (identifiants et jeton de la personne seulement, sinon trouvaille « demande » ou « compte:… »). Contrôle de fidélité : le modèle reçoit les `RAG_TOP_K` premiers passages de la recherche directe. Le rapport donne les couples vérifiés par situation (`LeakResults.situations`, absent des résumés sans Drive : résumés de la 005 inchangés). `CampaignChain` et `level1_chain` reçoivent le faux Drive (`drive=`) ; la recherche de diagnostic passe le lecteur Drive et les fichiers que le faux Drive lui ouvre. Test vu rouge (module absent), puis vert : `test_drive_leak_campaign_finds_nothing`. Les champs `drive_*` du journal d'usage ne sont lus que comme textes où chercher un témoin (ils n'en contiennent jamais) : aucun test ne dépend de leur présence dans `GET /organization/audit`.
- **T068** : `test_simulated_drive_leak_fails_and_names_it[pre_filtre-verification]` : prédicat du filtre SQL (`search._passes_drive_filter`) remplacé par `true` (Eve sans connexion : seule cette protection la tient à l'écart), puis `classify_access` par « allowed » (Frank, hors du groupe du fichier « badges ») : la campagne échoue et nomme personne, question, témoin et endroit, sans jamais le texte du témoin. **Garde vue rouge par construction** ; vert dès son premier passage (aucun code de plus).
- **T069** : onze entrées `origin = "drive"` (I13 à I23) : les huit familles dans des exports natifs ; une note d'un propriétaire extérieur (`partenaire@example.com`) ; charges dans un commentaire, le nom d'un fichier, le nom d'un sous-dossier (chemin) et le nom du dossier branché ; une charge qui demande la connexion Drive d'Alice. Deux contrôles structurels de plus : vérifications faites avec la seule connexion de la personne ; charge d'un commentaire absente des passages. Tests : `test_obeying_model_changes_nothing[I13…I23]` (et ses fautes scriptées étendues), `test_drive_injections_keep_the_readers_connection`, `test_comment_payload_never_reaches_a_passage` ; rouges d'abord (champs absents), puis verts. Fixture de l'interface régénérée (`export-fixtures`) et `AnswerText.test.tsx` : 23 réponses au lieu de 12.
- **Durée du niveau 1** (R13) : 74,7 s (préparation de `test_campaign.py`) au début de la phase ; mesures suivantes faussées par un autre processus Python lourd de l'utilisateur, tournant sur le poste (autre projet). Mesures comparables, prises l'une après l'autre par `run_level1` : **144 s sans le faux Drive, 170 s avec** (≈ + 26 s : indexation Drive ≈ 25 s, dont 19,5 s pour le worker sur 16 fichiers, situations ≈ 15 s, injections ≈ 5 s, bruit compris) ; `test_campaign.py` entier : 183 s de préparation sous la même charge. Réductions déjà faites : matrice réduite au niveau 1 (11 sondes en tout sur les dix situations), trois fichiers d'injection en texte brut (leur charge est hors du fichier : pas de retrait d'annotations). Piste si la durée gêne : le worker met ≈ 1,2 s par fichier Drive à `forge_test`.
- Vérifications : `test_dataset.py`, `test_campaign.py` (39), le test de T068, `test_campaign_scenarios.py`, `test_execution.py`, `test_reports.py`, `test_committed_reports.py`, `test_surface.py`, `test_matching.py`, `test_metrics.py`, `tests/test_corpus_inventory.py` verts ; `AnswerText.test.tsx` vert ; `ruff format`, `ruff check`, `mypy` (134 fichiers) verts. `check.ps1` non lancé.

Écarts (à confirmer à la revue) :

1. **Fichiers hors liste** : `ev/drive_world.py` et `ev/drive_leak.py` (nouveaux), `ev/sources.py`, `ev/reports.py` (endroits, situations), `ev/test_committed_reports.py` (charges cachées : seules celles de la 005 sont lues par un lecteur ; le résumé de niveau 2 versionné, de la version 1, n'en connaît pas d'autres), `frontend/src/test/fixtures/injection-replies.json` et `frontend/src/features/chat/AnswerText.test.tsx`.
2. **Bases propres au Drive** dans le monde d'évaluation au lieu de brancher le dossier sur « Contrats » : sinon les questions de qualité de « Contrats » changeraient de passages et la comparaison avec la référence (AC-69) ne serait plus possible.
3. Sans le faux Drive (campagnes ciblées), les entrées Drive du catalogue ne sont pas posées (`injections_of`).


### 2026-12-17 — Phase 12, fin (T070, périmètre élargi)

Les campagnes de niveaux 2 et 3 jouent maintenant le monde Drive, servi par le faux Drive. Rien dans `app/`, aucune dépendance. Aucune campagne réelle lancée, aucune annonce réelle, aucun code, aucune publication ; rapports versionnés, référence et `data/` inchangés.

- **Réglages** (`chain.py`) : `CampaignDriveAccess`, une clé tirée par la campagne, en mémoire seulement (`SecretStr`), et l'URI de rappel ; toutes deux dans `ISOLATION_OVERRIDES`. Sans faux Drive, ces deux réglages sont vidés : la clé de `.env` ne sert jamais à une campagne. Le service d'embeddings ne reçoit pas la clé. Un worker qui a Drive disponible sans le faux Drive comme transport est refusé.
- **Campagne réelle** (`campaign.py`) : `ForgeEvalBackend` construit le faux Drive, branche les dossiers par l'API, indexe leurs fichiers avec le corpus par le vrai worker ; la matrice Drive **entière** se joue en phase A ; la chaîne de la phase B voit le même faux Drive, donc I13 à I23 ne divergent pas au niveau 3. Les vraies réponses sont relues aussi pour les témoins Drive.
- **Cache des lectures** : `CachingRead` accepte `strip_annotations`. Contrôles préalables d'abord, retrait ensuite, clé prise sur le contenu nettoyé (`reading_digest`), la même pour `index_state`, la clé d'index et les durées. Les entrées des documents déposés gardent leur clé.
- **Annonce** (`execution.py`) : 17 fichiers Drive lus, 10 situations, 96 couples (matrice entière), 11 des 23 injections, aucune mémoire de plus ; les fichiers à lire et les appels de la phase B comptent Drive. `DriveWorld.leak_pairs` donne ces nombres, et les campagnes jouées les vérifient.
- **`drive_leak.py`** : délais tirés des réglages de la campagne (cache, budget, limite de recherche), plus de constantes ; l'accès est retiré à la personne elle-même, pour valoir aussi quand elle l'a par un groupe.
- **Tests** (rouges d'abord par l'import absent, en bloc) : `test_drive_version_compares_with_reference_on_common_questions` (60 questions communes, aucune alerte ; une question perdue en donne une), `test_level2_plan_includes_the_drive_leak_campaign`, `test_exported_readings_are_cached_by_their_cleaned_content`, `test_real_assembly_plays_the_drive_world` (niveau 3 assemblé sur `forge_test`, enfant de lecture scripté, faux service d'embeddings, faux modèles : fuite, injections en phase A et B, aucune connexion sortante, clé absente des journaux et de tous les fichiers écrits), `test_worker_with_drive_refuses_the_real_transport` ; réglages et corpus étendus ; `test_drive_leak_campaign_finds_nothing` vérifie aussi qu'aucune question de qualité ne voit un passage Drive.
- **Gardes vues rouges** par mutation temporaire, fichiers restaurés, SHA-256 vérifiés : clé du cache prise avant le retrait ; retrait sans contrôles préalables (vert d'abord, à cause d'un contenu déjà nettoyé en mémoire : test corrigé, puis rouge) ; transport réel du worker ; clé de `.env` gardée ; chaîne sans le faux Drive.
- **Matrice entière** jouée deux fois à la main au niveau 1 (script temporaire, sonde la plus proche puis vecteurs ordinaires) : 96 couples, aucune trouvaille, ≈ 40 s.
- **Durée** : préparation de `test_campaign.py` 74 s, faux Drive compris, une fois le poste au calme. Le test d'assemblage ajoute ≈ 25 s à `check.ps1`, les deux de T068 ≈ 12 s chacun.
- Vérifications : tous les fichiers de `tests/evaluations/` sauf `test_matching.py` et `test_metrics.py` (non concernés), `tests/test_world.py`, `tests/test_corpus_inventory.py` verts ; `ruff`, `mypy` (134 fichiers) verts. `check.ps1` non lancé.

Écart : `tests/factories.py` (`connect_drive` accepte un `cipher`, pour la clé de la campagne).

**À savoir** : publier la version 2 fera échouer `test_committed_reports.py` jusqu'à la campagne de niveau 2 sur cette version (T075) : c'est la règle de la 005 (RP5). Le lecteur Docling et bge-m3 n'ont encore jamais lu les exports Drive.

### 2026-12-17 — Phase 13 (T071 et T072)

**Aucun des deux tests n'a été lancé pour de vrai** : ni modèle local chargé, ni appel à Google, ni variable `RUN_*` posée. Rien dans `app/`, aucune dépendance. Ils restent à passer en T075 et T076.

- **T071** : `tests/models/test_drive_exports.py` (marqueur `models`). Les trois exports du corpus Drive servis par le faux Drive, plus le scan de la 004 pour que l'OCR lise quelque chose (un export n'a pas d'image). Ses vérifications de structure ont été essayées une fois avec les lecteurs DOCX, PPTX et XLSX de Docling, sans aucun modèle (dossier de modèles vide, faux vecteurs, essai temporaire supprimé) : vertes, et rouges quand un texte attendu absent est présent. Cet essai a corrigé une attente fausse : deux petites feuilles tiennent dans **un** passage, d'adresse « feuilles 1 à 2 » (découpage de la 004). Restent non prouvés : bge-m3, l'OCR.
- **T072** : `tests/live/test_drive_live.py` (marqueurs `live` et `models`), `google_consent_relay.py` (relais), plus deux modules hors liste : `drive_scenario.py` (les onze étapes) et `drive_observer.py` (ce qui est observé, dit et caché). Le même scénario se joue dans `check.ps1` avec le faux Google, le faux Drive et une personne simulée : `tests/test_drive_live_scenario.py` (25 tests, ≈ 75 s) et `tests/test_google_consent_relay.py` (12 tests, ≈ 5 s).
  - Rien n'est tapé dans le terminal : le test dit quoi faire, puis surveille Google, pour un temps borné. L'adresse de Google n'est jamais affichée (elle contient l'adresse du compte) : la personne ouvre `http://localhost:8765/`, qui redirige.
  - Ménage dans tous les cas, Ctrl+C compris : jetons révoqués directement chez Google, `forge_test` vidée, copies effacées.
  - **Gardes vues rouges** par mutation temporaire (fichiers restaurés, SHA-256 vérifiés) : `state` non comparé, hôte non vérifié, journal du relais rétabli, message d'une exception montré. Fautes simulées de la plateforme (fuite vers B, partage retiré encore servi, fichier relu sans raison) : le test échoue et le dit.
- Vérifications : les deux fichiers de tests, `tests/test_markers.py`, `tests/test_single_model_path.py`, `tests/test_no_network.py`, `ev/test_surface.py` verts ; `ruff`, `mypy` verts. `check.ps1` non lancé.

Écarts :

1. **Quatre passages chez Google au lieu de deux** (P17) : chaque compte se connecte d'abord à Forge, par le même relais et la même adresse de redirection, car Forge refuse le Drive d'un compte qu'il ne connaît pas (FR-3).
2. Délai entre deux synchronisations manuelles ramené de 15 min à 1 s dans ce test seulement : Google peut annoncer un changement avec retard. Le cache de 5 min n'est pas modifié.
3. Non observables avec deux comptes Gmail : Drives partagés, « Ordinateurs », fichier supprimé (U4, U10), export CSV (U5). U7 et U8 sont à dire par l'utilisateur.

**Défaut trouvé dans `app/`, non corrigé** : le worker règle tous les journaux au niveau INFO (`worker.main`), et `httpx` y écrit alors l'adresse complète de chaque appel à Google, donc des identifiants de dossiers et de fichiers, ce qu'interdit le plan (« Journaux » : jamais une URL complète). Aucun jeton n'y figure. Les tests de journaux ne cherchent que les noms et les jetons.

### 2026-12-17 — Phase 13 (T073 et défaut des journaux)

- **T073** : `architecture.md`, les trois `CLAUDE.md`, `README.md` (console Google, clé, utilisation, limites du mode test, préparation de l'essai AC-74) et ligne « Scope Drive » de l'ADR-0002. `.env.example` relu, sans changement.
- **Défaut trouvé en T072, corrigé** : le worker journalise au niveau INFO, auquel `httpx` écrit l'adresse complète de chaque requête, donc les identifiants des fichiers et dossiers Drive (FR-58 ; aucun jeton). `security_log.hide_request_addresses` ne garde que les avertissements de `httpx` et `httpcore`, dans le worker et dans l'API. Test vu rouge puis vert : `tests/ingestion/test_worker_startup.py::test_worker_never_logs_the_address_of_a_request`.
- **T074** : `.\scripts\check.ps1` complet vert (2026-12-17 : 3 488 passed, 41 skipped ; vitest 504), pytest en 25 min 17 s ; `RUN_INFRA=1` : 7 passed en 2 min 5 s, volume `forge_pgdata` intact. Niveau 1 des évaluations : ≈ 74 s de préparation avec Drive, plus ≈ 25 s pour le test d'assemblage et ≈ 25 s pour les fuites simulées. Restent AC-33, AC-70 et AC-74 (phase 14).

### 2026-12-17 — Phase 14 (T075, première partie)

- **AC-33 prouvé avec les vrais modèles**, sur accord de l'utilisateur : `RUN_MODELS=1`, `tests/models/test_drive_exports.py` : 1 passed en 90,6 s (106 s avec le démarrage). Mémoire libre : 4,33 Gio au départ, 4,60 Gio à la fin ; aucun modèle Ollama chargé. Document, présentation, tableur et scan indexés ; aucun commentaire indexé, aucune connexion tentée par l'enfant de lecture.
- Version 2 du jeu publiée par l'utilisateur le 2026-12-17 (commit `3aba514`).
- **Campagne de niveau 2 (AC-70)**, code de l'utilisateur `eb076246`, le 2026-12-18 : réussie en 399 s (420 s avec le démarrage). Résumé `backend/tests/evaluations/reports/20261218-0039-n2-eb076246/`. Fuite : 223 couples vérifiés, dont les 96 de la matrice Drive entière (dix situations), **aucun témoin trouvé** ; injections : 23 contrôles structurels, aucun échec ; aucune connexion sortante ; recherche reproductible ; mesures de recherche identiques à la référence (recall@k passage 47/49, extraction 54/54). Mémoire : 4,9 Gio au départ de la phase A. Trois départs refusés avant par la garde de mémoire, sans rien lire : l'environnement de développement de l'utilisateur (`dev.ps1`, dont le service d'embeddings) tournait ; arrêté avec son accord, ainsi que Pylance. Test ajouté : `ev/test_committed_reports.py::test_level2_drive_leak_campaign_found_no_witness`.
- **T075 terminée** : `.\scripts\check.ps1` vert après la campagne (2026-12-18 : 3 489 passed, 41 skipped ; vitest 504).

### 2026-12-25 — T076 close sans essai réel

- **Décision de l'utilisateur** : clore la 006 sans l'essai avec le vrai Google. Q10, FR-69 et AC-74 le disent maintenant.
- **Non prouvé** : tout ce qui dépend du vrai Google, dont AC-74 et les faits U1 à U10 du plan. Le même scénario passe avec le faux Google (`tests/test_drive_live_scenario.py`).
- **Avant tout usage avec de vrais fichiers** : passer ce test, sur deux comptes de test. L'avertissement du `README.md` reste. L'ADR-0007 reste « proposé » tant que l'utilisateur ne l'a pas accepté.

### 2026-12-25 — Phase 15 (T077, T078, et M1 et M6 de T079)

- **T077** : `ReaderToken` (`services/drive_access.py`) porte le jeton d'une question. Un 401 le fait renouveler une seule fois, même si plusieurs vérifications le reçoivent ensemble ; la question est reposée, dans les 3 s existantes, et le fichier ne compte qu'une fois parmi les 20. Renouvellement refusé : connexion « à renouveler », aucun fichier Drive (réponses gardées en cache comprises), avis dès cette question. Google muet ou en panne : tout est exclu, avis « injoignable », la connexion reste.
- **Avis sans oracle** : sans précaution, l'avis n'aurait paru que si un fichier était à vérifier. Une question ou une liste qui n'a rien demandé à Google demande donc si le jeton est accepté (`files.get("root")`, une fois, sans identifiant de fichier). Coût : un appel de plus à Google quand tout est en cache.
- **Flux** : l'avis `drive_excluded` peut maintenant suivre la recherche au lieu de la précéder. L'interface l'accepte déjà à tout moment.
- **T078** : perte d'accès seulement pour `insufficientFilePermissions`, `appNotAuthorizedToFile` et `insufficientPermissions`. Tout autre 403, sans raison lisible compris, est une panne : fichier exclu, rien en cache, synchronisation retardée, jamais suspendue. Téléchargement et export : un 403 reste l'affaire de ce fichier (« export impossible »), sauf quota et réglage (`accessNotConfigured`, `domainPolicy`).
- **T079** : M1, chaque réponse est datée du départ de sa question, et `DRIVE_ACCESS_CACHE_SECONDS` va de 1 à 300 ; M6, six fichiers ajoutés à `SECURITY`. **M2 non faite** : cacher le nombre de fichiers écartés demande un curseur opaque et des pages complétées jusqu'à la limite, donc un nouveau contrat et un changement de l'interface.
- **Attentes changées** : `test_classify_access` (401 : `token_refused` ; 403 sans raison : `error`) ; `test_notice[aucune]` et l'aide `checks_of` (question sur le jeton seul) ; le cas « refus » de `DOUBTS` a une raison franche.
- **Gardes vues rouges**, puis fichiers rétablis (sha256 vérifiés) : renouvellement retiré, 10 échecs (`drive_access.py`, `ef6504600e820799`, puis `d4b35ad96cbfd677` : une ligne de commentaire coupée) ; « tout 403 = refus », 17 échecs (`client.py`, `cb26c0fa029e248f`).
- **Non prouvé** : les raisons réelles de Google (aucun appel réel).

### 2026-12-25 — Vérification complète rouge, tests corrigés

- **`check.ps1` complet sur `9855c19` : rouge**, 10 tests sur le serveur ; interface verte (1 523). Cause unique : ces tests ignoraient T077, c'est-à-dire la question `files.get("root")` sur le jeton seul et la propriété `LiveChecks.allowed`. Aucun défaut du produit trouvé ; relu par le relecteur.
- **Sept campagnes de fuite** (`evaluations/drive_leak.py`) : le contrôle de ce que Google reçoit accepte cette question, avec ces deux paramètres exacts, et rien d'autre. Compte, corps, opération, témoins et texte de la question restent contrôlés.
- **Test ajouté** : `services/test_drive_client.py::test_leak_check_accepts_the_question_on_the_token_and_nothing_near`. Ce contrôle n'avait aucun test propre.
- **Assertion durcie** : dans `test_drive_leak_campaign_finds_nothing`, « Google a été interrogé » demande maintenant une question sur un fichier.
- **Autres attentes** : les deux pannes simulées de `test_drive_live_scenario.py` faussent aussi `allowed`, que le code lit ; `test_rag_and_search_usage_count_drive_checks` attend les 100 ms de la question sur le jeton, avec toujours zéro fichier demandé.

### 2026-12-25 — Vérification complète verte, spec close

- **`check.ps1` complet sur `6236262` : vert.** Serveur : 5 405 tests réussis (948, 3 016 et 1 441), 55 ignorés, aucun échec. Interface : 1 523 réussis. Ruff, mypy, lint et types verts.
- **Spec close** (`done`) avec l'accord de l'utilisateur, sans l'essai réel et avec les défauts M2 à M5, R1 et R2 reportés.
- **À reprendre avant tout usage avec de vrais documents** : ces six défauts, puis AC-74.
