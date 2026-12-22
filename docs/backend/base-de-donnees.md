# Base de données et sécurité

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Base de données et sécurité (spec 001, ADR-0003, ADR-0005)
- **Cinq rôles Postgres.** `forge_owner` fait les migrations ; `forge_app` (l'API) ne possède rien et n'a pas `BYPASSRLS` ; `forge_self_reader` (NOLOGIN) possède les fonctions `app_my_*` ; `forge_worker` (le worker) et `forge_dispatcher` (NOLOGIN, la réservation des tâches) depuis la 004. Ils sont créés par `infra/postgres/initdb/`, pas par Alembic.
- **Une transaction par requête** (`RequestDbDep`, toujours le même alias). Le contexte se pose avec `set_config(…, true)` (`set_user`, `set_organization`), donc il meurt avec la transaction. Jamais de `SET` de session : le pool réutiliserait la connexion avec le contexte d'un autre utilisateur. Seule exception : la connexion dédiée du checkpointer (`set_config(…, false)`), jamais rendue à un pool.
- **Toute table d'organisation**, dans la **même** migration : colonne `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques `TO forge_app` (et `TO forge_worker` pour les tables du worker) (USING + WITH CHECK), droits minimaux, et son test de fuite (`tests/db/test_isolation.py::test_new_tables_leak[<table>-<app|worker>]`). Le test `test_every_table_is_global_or_org_protected` échoue sinon. Les tables globales sont en liste blanche (`users`, `sessions`, `login_requests`, `alembic_version`).
- **Filtre explicite en plus du RLS** : chaque requête d'organisation filtre aussi `organization_id` dans le code (constitution X). Une ressource d'une autre organisation répond comme une ressource inexistante (404 identique). Les clés étrangères sont composites (`(organization_id, id)`).
- **`SECURITY DEFINER`** : liste blanche fermée (`app_my_memberships`, `app_my_pending_invitations`, `app_my_invitation` possédées par `forge_self_reader` ; `app_claim_ingestion_job` possédée par `forge_dispatcher`, exécutable par `forge_worker` seul), `search_path` figé, `EXECUTE` révoqué de `PUBLIC` **avant** le changement de propriétaire (sinon le `REVOKE` est ignoré en silence). Le nouveau propriétaire doit avoir `CREATE` sur le schéma pendant le `ALTER FUNCTION … OWNER TO` : `GRANT` juste avant, `REVOKE` juste après. `tests/db/test_db_roles.py` (`SECURITY_DEFINER_WHITELIST`) le vérifie.
- **Requêtes paramétrées uniquement.** Le RLS ne protège pas d'un SQL injecté (qui pourrait appeler `set_config`). `hide_parameters=True` sur le moteur : les paramètres SQL (state, CSRF…) n'apparaissent jamais dans les journaux. Un vecteur ou un identifiant n'est jamais dans le texte SQL.
- **Permissions, jamais des rôles** : une route déclare `require("perm")` (organisation active), `require_authenticated("perm")` ou `require_kb("kb:…")`. Aucun nom de rôle hors de `core/authz.py` (copies vérifiées par test dans `schemas/common.py`, `schemas/knowledge_bases.py` et `db/tables.py`, invariants « dernier Propriétaire » dans `services/memberships.py` et `services/knowledge_bases.py`). Une route sans permission ni exemption fait échouer `tests/api/test_route_protection.py` ; toute route à méthode non sûre rejoint consciemment l'inventaire fermé de `test_no_route_writes_the_catalog`.
- **Refus journalisés** : `db.record_denial(...)` annule la transaction métier, écrit l'audit dans une nouvelle transaction, puis lève l'`ApiError`. Une tentative sur une organisation dont on n'est pas membre va au journal plateforme (`organization_access_denied`), pas à celui de l'organisation ; de même pour un Membre qui vise une base dont il n'est pas membre (`knowledge_base_access_denied`).
- **Horloge injectée** : aucune décision ne lit `now()` SQL ni `datetime.now()`, worker compris (baux, délais de lecture, inactivité de l'enfant). Les services reçoivent `now`. PyJWT vérifie `exp` avec l'heure système : `google.py` désactive ce contrôle et le refait avec l'horloge, avec une marge `OIDC_CLOCK_SKEW_SECONDS` (60 s par défaut, 0 à 300).
- **Secrets** : comparaisons en `hmac.compare_digest` ; aucun jeton, cookie, code, state, `code_verifier`, CSRF ni clé du service d'embeddings dans les journaux (`security_event` a une liste de champs fermée).

### Migrations
```powershell
uv run alembic upgrade head                 # base forge (DATABASE_OWNER_URL)
uv run alembic revision -m "<slug>"         # nouvelle migration : écrire upgrade ET downgrade
uv run alembic downgrade -1
..\scripts\db-reset.ps1                     # détruit le volume local, recrée et migre la base (taper « forge » pour confirmer ; -Force)
..\scripts\dev.ps1 -DbOnly                  # base + rôles + migrations seulement
```
Les tests migrent eux-mêmes la base `forge_test` (fixture `migrated_db`). Les tables du checkpointer (0005) recopient `AsyncPostgresSaver.MIGRATIONS` : `setup()` n'est jamais appelé, et `tests/db/test_migrations.py::test_checkpoint_schema_matches_library_migrations` échoue si une mise à jour de `langgraph-checkpoint-postgres` ajoute une migration.
