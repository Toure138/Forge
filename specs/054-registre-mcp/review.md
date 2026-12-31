# Revue de la spec 054 : registre MCP officiel, état des serveurs, démonstration

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/features/tool-servers/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/registry/test_sync.py`, `test_reading.py` ; vraie copie | Prouvé |
| AC-2 | `B/registry/test_sync.py`, `test_reading.py` | Prouvé |
| AC-3 | `B/registry/test_reading.py` | Prouvé |
| AC-4 | `B/registry/test_reading.py` | Prouvé |
| AC-5 | `B/api/test_registry.py`, `B/registry/test_sync.py`, `F/RegistryCatalogue.test.tsx`, `F/ToolServersPanel.test.tsx` | Prouvé |
| AC-6 | `B/api/test_registry.py` | Prouvé |
| AC-7 | `B/api/test_registry.py`, démonstration | Prouvé |
| AC-8 | `B/api/test_tool_server_conversations.py`, `test_mission_services.py`, `test_registry.py` | Prouvé |
| AC-9 | `B/api/test_route_protection.py`, `test_registry.py`, `B/db/test_db_roles.py` | Prouvé |
| AC-10 | `B/api/test_registry.py`, `F/RegistryCatalogue.test.tsx` | Prouvé |
| AC-11 | `F/RegistryCatalogue.test.tsx`, démonstration à 390 px | Prouvé |
| AC-12 | `B/api/test_registry.py`, `B/test_security_log.py`, `B/registry/test_sync.py` | Prouvé |
| AC-13 | `scripts/demo.ps1` : huit parcours réussis | Prouvé |

## Vraie copie du registre, 2026-12-31

Sans compte, dans une base jetable : 113 428 fiches lues en 3 min 34 ; 80 680 gardées, 32 748 écartées (programmes à installer, ou adresses que Forge ne joint pas). La mise à jour suivante : 154 fiches en 0,9 s. La table pèse 33 Mo. Le processus a pris 385 Mo au plus. Une recherche répond en 0,75 s, la première page en 0,25 s. 1 065 adresses sont dans plusieurs fiches.

## Corrigé pendant la relecture

- La limite de 1 000 pages était trop basse pour le vrai registre (1 135 pages) : aucune copie n'aurait abouti. Elle est de 5 000.
- « Désactivé » n'arrêtait que l'appel lui-même. La Discussion et les Missions refusent maintenant le serveur dès le choix.

## Limites connues

- « Vérifié par Forge » veut dire : adresse contrôlée, hôte permis par l'exploitant. Forge ne juge pas le code d'un serveur.
- Le registre est en préversion et contient des fiches répétées ou publicitaires. Forge les montre comme elles sont.
- Aucun vrai serveur MCP d'organisation n'a été branché : il faut un hôte choisi par l'exploitant.
- Aucune connexion par personne (OAuth) à un serveur.
- Aucun essai avec un lecteur d'écran.
