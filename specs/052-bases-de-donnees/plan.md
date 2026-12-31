# Plan de la spec 052

## Vérifié avant d'écrire (2026-12-31)

`psycopg` 3 (déjà là, libpq 18) sait vérifier un certificat (`sslmode=verify-full`) et appeler une adresse imposée (`hostaddr`). `openpyxl` et `certifi` sont déjà installés. Les rôles de Forge ne peuvent pas créer de rôle : les tests se connectent avec `-c role=forge_self_reader`, sans droit d'écriture, et prouvent le refus avec `forge_app`, `forge_worker` et `forge_owner`.

## P1. `app/data_sources/`

- `network.py` : adresse dans `DATA_SOURCE_HOSTS` (publique) ou `DATA_SOURCE_PRIVATE_HOSTS` ; résolution unique ; `is_public` de la 024. `verify-full` avec `certifi` ou le certificat donné ; sans TLS seulement si l'adresse est la boucle locale.
- `client.py` : `DataSource.open()` : connexion en 5 s, transaction `REPEATABLE READ READ ONLY`, `search_path = pg_catalog`, délais, fuseau, identité, puis contrôle du rôle. Au plus quatre lectures en même temps. Erreurs fermées : `unreachable`, `refused`, `certificate`, `timeout`, `can_write`, `privileged`, `changed`.
- `catalog.py` : tables, vues et colonnes lisibles, leur genre (`number`, `date`, `text`, `boolean`) ; les autres genres ne s'ouvrent pas. `row_security_active` ou `security_invoker` pour FR-6.
- `query.py` : fonction pure, d'une demande vérifiée vers une requête `psycopg.sql` et ses paramètres. « Contient » passe par `position`, jamais par `LIKE`.
- `sheet.py` : lignes vers un `.xlsx` d'une feuille : nombres et dates vrais, tout texte forcé en texte.

## P2. API

| Méthode | Chemin | Permission |
|---|---|---|
| GET | `/data-sources` | `attachments:add` |
| POST | `/data-sources/{id}/preview` | `attachments:add` |
| POST | `/conversations/{id}/attachments/data`, `/agents/rag/attachments/data`, `/configured-agents/{id}/attachments/data` | celles de la 017 |
| GET | `/data-sources/manage` | `data_sources:manage` |
| POST, PATCH, DELETE | `/data-sources`, `/data-sources/{id}` | `data_sources:manage` |
| PUT | `/data-sources/{id}/connection` (adresse et mot de passe ensemble) | `data_sources:manage` |
| GET, PUT | `/data-sources/{id}/tables` | `data_sources:manage` |

`data_sources:manage` : propriétaire et administrateurs. Une demande : table, au plus 5 filtres de 5 valeurs, résumé facultatif (2 regroupements, 5 mesures), fuseau.

Refus : 404 `data_source_not_found` (aussi pour une table ou une colonne) ; 409 `data_sources_unavailable`, `data_table_changed`, `data_source_limit_reached` ; 413 `data_too_many_rows` ; 422 `data_host_not_allowed`, `data_role_can_write`, `data_role_privileged`, `data_request_invalid` ; 502 `data_source_unreachable`, `data_source_refused`, `data_certificate_refused` ; 504 `data_source_timeout`.

Aucune connexion à la base de Forge n'est tenue pendant qu'une base extérieure répond. Les droits sont relus dans la transaction qui ajoute le fichier.

## P3. Données (migration 0046, réversible)

- `data_sources` : organisation, nom, genre, adresse, port, base, utilisateur, `password_ciphertext`, certificat, niveau, `audience` (`admins`, `members`, `chosen`), dates.
- `data_source_people` : personnes choisies ; part avec l'appartenance à l'organisation.
- `data_source_tables` : schéma, nom, nom affiché, colonnes (`jsonb`).
- RLS forcé « organisation » sur les trois ; suppression en cascade depuis `organizations`. `audit_events.target_type` accepte `data_source`.
- Mot de passe chiffré comme les secrets de la 024, avec une clé dérivée à part, lié à l'organisation et à la ligne.
- `documents.origin` accueille `DataOrigin` (`source: "database"`), à côté de `PublicOrigin` ; elle garde la demande, que la 053 relancera.

## P4. Interface

- `features/data-sources/` : écran « Bases de données » dans « Réglages » ; `CompanyData`, fenêtre par-dessus la discussion : base et table, période et filtres, résumé, aperçu, « Utiliser ces données ».
- `Applications` : fiches `postgresql` et `supabase`, une par base ouverte à la personne ; sans base, une fiche « À activer » pour l'administrateur. « Outils » : « Données de l'entreprise », si une base est ouverte à la personne.

## Conformité constitution

- III : la base des tests est fictive, dans un schéma de `forge_test`.
- IX, XII : contenu reçu = donnée ; aucun outil donné à un modèle ; rien dans les journaux.
- X, XI : RLS forcé dans la même migration, une permission par route.
- VII : aucune dépendance nouvelle. [ADR-0041](../../docs/adr/0041-lire-une-base-sans-sql-libre.md).
