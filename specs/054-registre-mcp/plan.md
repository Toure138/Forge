# Plan de la spec 054

## Vérifié avant d'écrire (2026-12-31)

`GET https://registry.modelcontextprotocol.io/v0.1/servers` répond sans compte, 100 fiches par page, avec `nextCursor`, `version=latest` et `updated_since` ([documentation](https://modelcontextprotocol.io/registry/registry-aggregators)). Une fiche porte `server` (nom, titre, version, `remotes`) et `_meta` (état, dates). Une page pèse 15 Ko compressée. Le registre demande une copie locale, au plus une lecture par heure et une reprise après une pause.

## P1. Lire le registre (`app/registry/`)

- `client.py` : une adresse dans le code, IP publique épinglée, aucune redirection, 4 Mio par page, 1 000 pages, deux reprises. Toutes les pages, ou rien.
- `reading.py` : ce qui est gardé. Une fiche que Forge ne peut pas joindre est comptée ; une page d'une autre forme est un échec.
- `sync.py` : le worker, un passage toutes les 15 s qui lit une ligne. Une demande, ou un jour écoulé. Relecture complète tous les 30 jours.

## P2. Base (migration 0048)

- `registry_servers`, `registry_state` : données publiques, sans organisation, donc sans RLS. `forge_worker` écrit ; `forge_app` lit, et n'écrit que `requested_at`.
- `tool_servers` : `disabled`, `tested_at`, `test_outcome`, `resource_count`, `prompt_count`, `registry_name`, `registry_version`.

## P3. États (`app/tool_servers/state.py`)

Une fonction pure, appelée à chaque lecture. L'essai s'écrit à l'ajout, à « Tester », et à chaque usage (au plus une fois par heure). `ToolServerAdmin.is_on` remplace `host_allowed` partout où un serveur va servir.

## P4. API

| Méthode | Chemin | Permission |
|---|---|---|
| GET | `/tool-servers/registry?q=&page=` | `tool_servers:manage` |
| POST | `/tool-servers/registry/update` | `tool_servers:manage` |
| PATCH | `/tool-servers/{id}` : `disabled` | `tool_servers:manage` |
| POST | `/tool-servers` : `registry_name` | `tool_servers:manage` |

409 `registry_changed` : la fiche n'existe plus ou donne une autre adresse. Les mots cherchés ne vont pas dans le journal d'accès.

## P5. Interface

`RegistryCatalogue` (fenêtre commune `PickDialog`), puis le formulaire existant, prérempli. La carte d'un serveur dit son état, son dernier essai et sa provenance ; secret et outils se déplient.

## P6. Démonstration

`backend/tests/demo/` sert la vraie application sur une base jetable, avec les faux services des tests. `frontend/demo/` joue les parcours avec `playwright-core` et le navigateur déjà installé : aucun téléchargement. `scripts/demo.ps1` lance le tout.
