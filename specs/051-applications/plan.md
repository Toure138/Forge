# Plan de la spec 051

## Vérifié avant d'écrire (2026-12-31)

`https://mcp.data.gouv.fr/mcp` répond sans compte : version 1.30.0, protocole 2025-06-18, dix outils déclarés en lecture seule. Le client de la 024 le parle déjà. Il rend du **texte**, pas des champs. Les fichiers sont sur `https://static.data.gouv.fr`.

## P1. Client de la source publique

`app/public_data/` :

- `client.py` : `PublicData`, sur `ToolServerSession` avec la liste d'hôtes `("mcp.data.gouv.fr",)`, indépendante de `MCP_ALLOWED_HOSTS`. Quatre outils seulement : `search_datasets`, `get_dataset_info`, `list_dataset_resources`, `query_resource_data` (aperçu, 5 lignes).
- `reading.py` : fonctions pures, du texte vers des champs. Identifiants contrôlés par motif. Dans une fiche, le producteur, les dates et la licence se lisent **après** la description, dernière occurrence : une description ne peut pas les imiter. Texte imprévu : `unreadable`.
- `download.py` : `GET` sur `static.data.gouv.fr` seulement, adresse publique épinglée comme en 024 et 037, sans redirection, avec la limite de taille des fichiers joints.

## P2. API

| Méthode | Chemin | Permission | Rôle |
|---|---|---|---|
| GET | `/applications` | `agents:use` | fiches et états ; `planned` seulement avec `tool_servers:manage` |
| GET | `/public-data/status` | `attachments:add` | le service répond-il ; gardé 60 s en mémoire |
| POST | `/public-data/search` | `attachments:add` | `{query, page}` ; un corps, pour que les mots n'aillent pas dans le journal d'accès |
| GET | `/public-data/datasets/{id}` | `attachments:add` | producteur, dates, licence, lien, fichiers |
| GET | `/public-data/files/{id}/preview` | `attachments:add` | colonnes, 5 lignes, nombre total |
| POST | `/conversations/{id}/attachments/public`, `/agents/rag/attachments/public`, `/configured-agents/{id}/attachments/public` | celles de la 017 | `{dataset_id, file_id}` ; Forge relit la fiche lui-même |
| GET, PUT | `/organization/public-data` | `web:manage` | l'interrupteur |

Refus : 403 `public_data_disabled`, 502 `public_data_unreachable`, 504 `public_data_timeout`, 404 `public_file_not_found`, 422 `public_file_elsewhere`, 413 `file_too_large`, 415 `unsupported_file_type`.

## P3. Données (migration 0045, réversible)

`organizations.public_data boolean NOT NULL DEFAULT true` ; `documents.origin jsonb`, seulement pour un document sans Drive. `forge_app` reçoit `UPDATE (public_data)`. Pas de nouvelle table : le RLS de `documents` et d'`organizations` s'applique.

## P4. Catalogue

`app/applications/catalog.py` : une liste écrite dans le code, avec nom, éditeur, phrase, buts, droits. `services/applications.py` calcule l'état : connexions de la personne (Drive, Gmail, agenda, envoi), réglages de l'organisation, clé de recherche web, serveurs MCP ouverts. Aucun appel réseau. `docs/connecteurs.md` (la matrice) nomme chaque entrée ; un test compare les deux.

## P5. Interface

`features/applications/` : `ApplicationsPanel` (recherche, fiches), `PublicData` (les trois pas, dans une fenêtre par-dessus la discussion : elle marche partout où l'on joint un fichier, et le texte tapé reste). Le geste de l'accueil et « Outils » ouvrent l'écran ; « Outils » ouvre aussi la recherche publique ; « Chercher des données » ouvre une discussion avec cette fenêtre. `useAttachments` ajoute le fichier public comme un autre.

## Conformité constitution

- III : faux serveur `FakePublicData` ; aucun appel réel dans les tests.
- IX, XII : aucune donnée privée ne sort ; textes reçus affichés en React, jamais donnés à un outil.
- X, XI : RLS existant ; permission sur chaque route.
- VII : aucune dépendance nouvelle. [ADR-0040](../../docs/adr/0040-donnees-publiques-choisies-par-la-personne.md).
