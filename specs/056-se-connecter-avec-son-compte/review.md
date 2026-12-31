# Revue de la spec 056 : se connecter à une application avec son compte

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_tool_server_people.py`, `B/services/test_tool_server_oauth.py`, `F/features/tool-servers/ToolServerForm.test.tsx` | Prouvé |
| AC-2 | `B/api/test_tool_server_people.py`, `F/App.test.tsx`, démonstration | Prouvé |
| AC-3 | `B/api/test_tool_server_people.py` (forgée, rejouée, tardive, autre personne, autre session, autre éditeur) | Prouvé |
| AC-4 | `B/api/test_tool_server_people.py`, `B/db/test_tool_server_connections.py` | Prouvé |
| AC-5 | `B/api/test_tool_server_people.py` (réponses, journaux, chiffré copié) | Prouvé |
| AC-6 | `B/api/test_tool_server_people.py` (renouvelé, deux demandes ensemble, refusé) | Prouvé |
| AC-7 | `B/api/test_tool_server_people.py`, `F/features/chat/ToolServerPicker.test.tsx` | Prouvé |
| AC-8 | `B/api/test_tool_server_people.py` | Prouvé |
| AC-9 | `B/services/test_tool_server_oauth.py` | Prouvé |
| AC-10 | `B/api/test_tool_server_people.py` | Prouvé |
| AC-11 | `B/db/test_tool_server_connections.py` | Prouvé |
| AC-12 | `F/features/applications/ApplicationsPanel.test.tsx`, `F/features/tool-servers/*.test.tsx`, démonstration | Prouvé |

Parcours « compte » joué dans Edge, à 390 px et à 1 440 px : brancher, donner son accord sur la page d'un éditeur fictif, revenir, se déconnecter, se reconnecter. Rien ne déborde, aucune erreur du navigateur.

## Trouvé et corrigé pendant la spec

- **Renouvellement en double** : une demande qui avait lu les anciens jetons pouvait prendre le bail juste après un renouvellement, et présenter un jeton déjà consommé. Le bail n'est plus donné que pour les jetons qui ont été lus.
- **Fenêtre coupée de Forge** : beaucoup d'éditeurs coupent le lien entre la fenêtre et la page qui l'a ouverte. Le résultat est maintenant dit dans la fenêtre dans tous les cas.
- **Démonstration** : l'interception du navigateur ne voit pas la cible d'une redirection. Au premier essai, la fenêtre est partie vers le vrai `mcp.linear.app`, avec un identifiant fictif et sans compte. Le navigateur de démonstration ne peut plus joindre que `localhost`.

## Limites connues

- **Aucun vrai compte n'a été connecté.** Les adresses de connexion des éditeurs ont seulement été lues, sans compte, le 2026-12-31. La déclaration automatique n'a été essayée chez aucun : un éditeur peut la réserver à des clients qu'il connaît, et Forge demande alors l'identifiant d'une application.
- Un éditeur peut refuser une adresse de retour en `http://localhost`.
- Outlook, Teams, OneDrive, SharePoint et BigQuery restent « À l'étude » : voir la [matrice](../../docs/connecteurs.md).
- Si la clé de chiffrement change, une connexion s'affiche encore « Connecté » jusqu'à ce qu'on s'en serve ; il faut se déconnecter puis se reconnecter.
- Supprimer un serveur efface les connexions chez Forge. L'éditeur, lui, garde l'accord de chacun jusqu'à son expiration, ou jusqu'à ce que la personne le retire chez lui.
