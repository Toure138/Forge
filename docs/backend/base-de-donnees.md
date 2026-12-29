# Base de données et sécurité

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Base de données et sécurité (spec 001, ADR-0003, ADR-0005)
- **Neuf rôles Postgres.** `forge_owner` fait les migrations ; `forge_app` (l'API) ne possède rien et n'a pas `BYPASSRLS` ; `forge_self_reader` (NOLOGIN) possède les fonctions `app_my_*` ; `forge_worker` (le worker) et `forge_dispatcher` (NOLOGIN, la réservation des tâches) depuis la 004 ; `forge_spending` (NOLOGIN, le total de la plateforme) depuis la 013 ; `forge_expiry` (NOLOGIN, la fin des exécutions de workflow) depuis la 018 ; `forge_eraser` (NOLOGIN, l'effacement d'une organisation) depuis la 030 ; `forge_support` (NOLOGIN, l'accès de support) depuis la 031. Ils sont créés par `infra/postgres/initdb/`, pas par Alembic : sur une base existante, rejoue `20-knowledge-bases.sql` **avant** `alembic upgrade head`, en production aussi, sinon les migrations 0012, 0013, 0026 et 0027 échouent (`dev.ps1` et `check.ps1` le font).
- **Une transaction par requête** (`RequestDbDep`, toujours le même alias). Le contexte se pose avec `set_config(…, true)` (`set_user`, `set_organization`), donc il meurt avec la transaction. Jamais de `SET` de session : le pool réutiliserait la connexion avec le contexte d'un autre utilisateur. Seule exception : la connexion dédiée du checkpointer (`set_config(…, false)`), jamais rendue à un pool.
- **Toute table d'organisation**, dans la **même** migration : colonne `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques `TO forge_app` (et `TO forge_worker` pour les tables du worker) (USING + WITH CHECK), droits minimaux, et son test de fuite (`tests/db/test_isolation.py::test_new_tables_leak[<table>-<app|worker>]`). Le test `test_every_table_is_global_or_org_protected` échoue sinon. Les tables globales sont en liste blanche (`users`, `sessions`, `login_requests`, `alembic_version`).
- **Filtre explicite en plus du RLS** : chaque requête d'organisation filtre aussi `organization_id` dans le code (constitution X). Une ressource d'une autre organisation répond comme une ressource inexistante (404 identique). Les clés étrangères sont composites (`(organization_id, id)`).
- **`SECURITY DEFINER`** : liste blanche fermée (`app_my_memberships`, `app_my_pending_invitations`, `app_my_invitation` possédées par `forge_self_reader` ; `app_claim_ingestion_job` possédée par `forge_dispatcher`, exécutable par `forge_worker` seul ; `app_count_platform_spending` possédée par `forge_spending`, exécutable par `forge_app` et `forge_expiry` ; `app_expire_workflow_run`, exécutable par `forge_worker` seul, et `app_end_member_workflow_runs` et `app_end_workflow_runs` (0016), exécutables par `forge_app` seul, possédées par `forge_expiry` ; `app_erase_organization`, `app_finish_erasure` et `app_purge_erasures` (0026), exécutables par `forge_worker` seul, possédées par `forge_eraser` ; `app_request_support`, `app_my_support_requests` et `app_read_support_sheet`, exécutables par `forge_app` seul, et `app_end_support_accesses`, par `forge_worker`, possédées par `forge_support` (0027) ; la liste complète est dans `SECURITY_DEFINER_WHITELIST`), `search_path` figé, `EXECUTE` révoqué de `PUBLIC` **avant** le changement de propriétaire (sinon le `REVOKE` est ignoré en silence). Le nouveau propriétaire doit avoir `CREATE` sur le schéma pendant le `ALTER FUNCTION … OWNER TO` : `GRANT` juste avant, `REVOKE` juste après. `tests/db/test_db_roles.py` (`SECURITY_DEFINER_WHITELIST`) le vérifie.
- **Réserver une ligne** (`FOR UPDATE SKIP LOCKED` avec `LIMIT`) : jamais dans une sous-requête de la jointure d'un `UPDATE`. PostgreSQL peut la relire pour chaque ligne et en prendre plusieurs, selon ses statistiques. Le choix se fait dans une requête `AS MATERIALIZED` (0015, `search_backfill`), une valeur unique (`= (SELECT … LIMIT 1)`) ou une instruction à part (0014).
- **Requêtes paramétrées uniquement.** Le RLS ne protège pas d'un SQL injecté (qui pourrait appeler `set_config`). `hide_parameters=True` sur le moteur : les paramètres SQL (state, CSRF…) n'apparaissent jamais dans les journaux. Un vecteur ou un identifiant n'est jamais dans le texte SQL.
- **Permissions, jamais des rôles** : une route déclare `require("perm")` (organisation active), `require_authenticated("perm")` ou `require_kb("kb:…")`. Aucun nom de rôle hors de `core/authz.py` (copies vérifiées par test dans `schemas/common.py`, `schemas/knowledge_bases.py` et `db/tables.py`, invariants « dernier Propriétaire » dans `services/memberships.py` et `services/knowledge_bases.py`). Une route sans permission ni exemption fait échouer `tests/api/test_route_protection.py` ; toute route à méthode non sûre rejoint consciemment l'inventaire fermé de `test_no_route_writes_the_catalog`.
- **Refus journalisés** : `db.record_denial(...)` annule la transaction métier, écrit l'audit dans une nouvelle transaction, puis lève l'`ApiError`. Une tentative sur une organisation dont on n'est pas membre va au journal plateforme (`organization_access_denied`), pas à celui de l'organisation ; de même pour un Membre qui vise une base dont il n'est pas membre (`knowledge_base_access_denied`).
- **Horloge injectée** : aucune décision ne lit `now()` SQL ni `datetime.now()`, worker compris (baux, délais de lecture, inactivité de l'enfant). Les services reçoivent `now`. PyJWT vérifie `exp` avec l'heure système : `google.py` désactive ce contrôle et le refait avec l'horloge, avec une marge `OIDC_CLOCK_SKEW_SECONDS` (60 s par défaut, 0 à 300).
- **Secrets** : comparaisons en `hmac.compare_digest` ; aucun jeton, cookie, code, state, `code_verifier`, CSRF ni clé du service d'embeddings dans les journaux (`security_event` a une liste de champs fermée).
- **Analyses** (0011, *012*) : `analyses` et `analysis_documents`, politique « organisation **et** propriétaire », comme les conversations. `forge_app` ne peut modifier que `status`, `limits`, `lease_expires_at`, `finished_at`, `message_id` et `reading` : ni la demande, ni le maximum, ni les documents d'un plan déjà montré. Aucun `DELETE`. Deux index uniques partiels garantissent une seule analyse en cours par personne et un seul plan en attente par conversation. `document_id` n'a pas de clé étrangère : chaque lecture repasse par la requête filtrée. `forge_worker` n'y a aucun droit.
- **Dépenses** (0012, *013*, ADR-0015) : `person_spending` se lit par organisation (pour la somme) et s'écrit par personne ; `spending_reservations` suit « organisation **et** personne ». Aucun `DELETE` ; `forge_app` ne modifie que `used_micros`, `spent_micros` et `settled_at`. `platform_spending` est globale, sans aucun droit pour `forge_app` : `app_count_platform_spending` ajoute un montant sous un plafond et ne rend qu'un booléen, car un total lisible révélerait la dépense des autres organisations.
  - **Un seul verrou** : la ligne du mois de `platform_spending`, prise par `reserve` et `settle` avant toute lecture qui décide. `reserve` est la **dernière** étape de sa transaction ; aucune transaction ne prend ce verrou puis un autre d'une analyse ou d'une conversation. Attente bornée à 5 s, puis `SpendingUnavailable`.
  - **Retour arrière** : supprimer 0012 perd les dépenses enregistrées.
- **Workflows** (0013, 0014, 0016 et 0017, *018* et *020*, ADR-0016) : `workflow_runs`, politique « organisation **et** personne ». Depuis 0017, `workflows`, `workflow_knowledge_bases` et `workflow_shares` : politique « organisation » ; chaque requête passe par `authorize` ou nomme la personne. `forge_app` ne peut pas changer les étapes, le modèle, les bases ni le maximum d'une exécution. `forge_expiry` ne lit ni les étapes, ni les réponses, ni ce qui attend un accord : il les efface sans les voir. Un index unique partiel garantit une seule exécution au travail par personne et par organisation.
  - **Ordre des verrous**, toujours le même : personne (`person_runs.lock`) → adhésion → workflow → partages → exécutions, par identifiant → mois de la plateforme, du plus ancien au plus récent → réservation → compte de la personne.
  - **Départ** : le verrou pris est celui de la personne **visée**, pas de l'administrateur. `app_end_member_workflow_runs` est la dernière étape, avec une attente bornée à 5 secondes (`spending.limit_waits`) ; au-delà, tout est annulé et la personne est toujours membre.
  - **Verrou du workflow** (*020*, `workflow_access.lock`) : `FOR SHARE` pour lancer ou approuver, `FOR UPDATE` pour modifier, partager, retirer, supprimer ou désigner. Les droits se relisent **ensuite**, dans une requête à part : celle qui attend le verrou verrait encore les anciens partages.
  - **Retrait** (*020*) : écris les partages d'abord, puis appelle `app_end_workflow_runs` en dernier, avec les personnes qui gardent un accès. Une suppression efface les partages elle-même : les laisser à `CASCADE` inverserait l'ordre des verrous.
  - **Ligne détachée** (0016) : une exécution au travail d'un workflow supprimé garde `deleted_workflow_id` jusqu'à ce que sa fin soit écrite. Introuvable par les routes, visible par son flux, effacée par le worker.
  - **Statut que le worker peut aussi changer** : l'UPDATE filtre sur le statut attendu, puis contrôle le nombre de lignes. Le verrou de la personne ne suffit pas, car le worker ne le prend pas.
  - **Expiration** : une exécution par transaction, `FOR UPDATE SKIP LOCKED`. Le paramètre `p_skip` (0014) saute celles qui échouent toujours. Avec 0013 seule, le worker écrit une erreur `workflow_expiry_error` par passage et n'expire rien.
  - **Retour arrière** : supprimer 0013 perd les workflows ; supprimer 0017 perd les partages et les exécutions des personnes qui ne sont pas propriétaires. Le journal est gardé. L'ancien code ne marche pas avec 0017, ni le nouveau sans elle : arrête l'API et le worker avant de migrer.

### Migrations
```powershell
uv run alembic upgrade head                 # base forge (DATABASE_OWNER_URL)
uv run alembic revision -m "<slug>"         # nouvelle migration : écrire upgrade ET downgrade
uv run alembic downgrade -1
..\scripts\db-reset.ps1                     # détruit le volume local, recrée et migre la base (taper « forge » pour confirmer ; -Force)
..\scripts\dev.ps1 -DbOnly                  # base + rôles + migrations seulement
```
Les tests migrent eux-mêmes la base `forge_test` (fixture `migrated_db`). Les tables du checkpointer (0005) recopient `AsyncPostgresSaver.MIGRATIONS` : `setup()` n'est jamais appelé, et `tests/db/test_migrations.py::test_checkpoint_schema_matches_library_migrations` échoue si une mise à jour de `langgraph-checkpoint-postgres` ajoute une migration.

## Historique personnel (014)

Migration 0021 : titre, clé et date du dernier message dans conversations ; seuls ces trois
champs sont modifiables par forge_app, qui peut supprimer ses propres conversations. Les réponses
ont discarded, seul champ de conversation_messages modifiable. Les clés des checkpoints génèrent
conversation_id et référencent (organization_id, user_id, id) avec ON DELETE CASCADE.
forge_expiry reçoit SELECT restreint aux identifiants, date et adhésion, DELETE sur conversations ;
les fonctions à droits définis ne rendent que le nombre supprimé. Aucun titre ni mémoire lisible.

## Fichiers joints (0022, 017)

- `documents` et `chunks` : `knowledge_base_id` **ou** `conversation_id` (`CHECK`). Politique de `forge_app` : une ligne de base se voit comme avant, une ligne de conversation seulement par son auteur.
- `fk_chunks_attachments` (organisation, personne, conversation, document) supprime les passages avec le fichier : `test_attachment_deletion.py` échoue sans elle.
- `forge_expiry` ne lit de `documents` que l'organisation, la conversation et la taille.
- `conversations.unasked_until` : posé par le premier fichier, repoussé par les suivants, effacé par la première question.

## Aperçus (0023, 028)

- `document_previews` : une ligne par page et par genre (`page`, `thumbnail`), JPEG dans `content`. Clé composite en cascade vers `documents`. Politique de `forge_app` : la ligne se voit si son document se voit.
- `forge_app` ne fait que lire ; `forge_worker` écrit et supprime. Personne ne modifie : une nouvelle lecture supprime puis insère.
- `documents.preview_bytes` : la somme, tenue par le worker dans la même transaction.
- **Retour arrière** : supprimer 0023 perd les aperçus et les travaux `previews` ; `preview_backfill` les refait.

## Versions d'agents (0024, 015)

- `configured_agents` et `configured_agent_knowledge_bases` : la version publiée. `configured_agent_drafts` : un brouillon par agent. `configured_agent_versions` : des copies jamais modifiées (`forge_app` n'a pas `UPDATE`), bases en `uuid[]` sans clé étrangère.
- `conversations.trial_agent_id` : l'essai, unique par brouillon, en cascade depuis lui. La cascade passe outre le RLS : un administrateur qui supprime le brouillon d'une autre personne supprime aussi son essai.
- `app_expire_conversations` (redéfinie, même signature) : supprime aussi les essais de plus de 24 heures.
- **Retour arrière** : supprimer 0024 perd les brouillons, les essais, les anciennes versions et les questions suggérées ; la version publiée reste.

## Suppression d'une organisation (0026, 030, ADR-0025)

- `organizations.deletion_requested_by`, `deletion_requested_at`, `deletion_due_at` : vides ensemble tant que rien n'est demandé. `deletion_started_at` : posée par le premier lot d'effacement ; plus rien ne s'annule. `forge_app` n'a plus `UPDATE` sur toute la table : **une nouvelle colonne réglable ajoute son propre `GRANT UPDATE (colonne)`** (`APP_COLUMNS` de 0026), sinon le réglage échoue.
- `forge_eraser` ne voit que les lignes d'organisations dont la date est passée (politique `eraser_condemned`), et n'y lit que `organization_id` et la clé. Il supprime ; il ne lit aucun contenu.
- **Une nouvelle table d'organisation** : soit elle part en cascade d'une table déjà effacée, soit elle entre dans la liste des racines de l'effacement, avec sa politique et ses droits, dans sa migration. `tests/ingestion/test_organization_erasure.py::test_nothing_is_left` échoue sinon.
- `app_erase_organization` efface un lot et rend ce qu'il reste ; `app_finish_erasure` supprime la ligne `organizations` et écrit la trace ; `app_purge_erasures` supprime les traces de plus de 365 jours.
- Une réservation de tâche ou de branchement Drive ignore une organisation suspendue (`app_claim_ingestion_job`, `app_claim_drive_mount` redéfinies, mêmes signatures).
- **Retour arrière** : supprimer 0026 perd les demandes en cours et les traces ; une organisation déjà effacée ne revient pas.

## Accès de support (0027, 031, ADR-0028)

- `support_codes` : un code par organisation. `support_requests` : une demande ; `organization_id` est **vide** quand le code n'a mené à rien, et la réponse à l'opérateur est la même.
- `forge_app` lit les demandes de son organisation et change leur état ; il ne crée ni demande, ni motif, ni durée.
- `forge_support` ne voit une organisation que si la personne courante y a une demande `open` non échue, et n'y lit que les colonnes de la fiche. **Une colonne de plus dans la fiche** : un `GRANT SELECT (colonne)`, le schéma fermé `app/schemas/support.py`, et un texte témoin dans `tests/api/test_support_sheet.py`.
- `app_read_support_sheet` écrit `support.viewed` avant de rendre la partie : pas de lecture sans trace.
- **Retour arrière** : supprimer 0027 perd les codes et les demandes ; le journal garde ses lignes `support.*`.
