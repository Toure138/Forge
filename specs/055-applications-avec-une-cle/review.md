# Revue de la spec 055 : brancher une application avec une clé

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_applications.py`, `F/features/applications/ApplicationsPanel.test.tsx` | Prouvé |
| AC-2 | `B/api/test_applications.py` (Membre, autre organisation) | Prouvé |
| AC-3 | `F/features/tool-servers/ToolServerForm.test.tsx`, `F/App.test.tsx`, démonstration | Prouvé |
| AC-4 | `F/features/applications/ApplicationsPanel.test.tsx` | Prouvé |
| AC-5 | `F/features/tool-servers/ToolServerForm.test.tsx` | Prouvé |
| AC-6 | `B/api/test_applications.py` | Prouvé |

Parcours joué dans Edge, à 390 px et à 1 440 px, avec un faux serveur à l'adresse de Notion : rien ne déborde, aucune erreur du navigateur.

## Limites connues

- **Aucune de ces applications n'a été branchée avec une vraie clé** : il faut un compte. Chaque adresse fixe a seulement été appelée sans clé, le 2026-12-31 ; toutes ont répondu 401.
- La clé est partagée : chacun agit avec ses droits. La connexion de chaque personne est l'objet de la spec 056.
- Make, n8n, Odoo et Snowflake : l'adresse dépend de l'organisation, donc Forge ne montre pas l'hôte à permettre ; c'est le formulaire qui refuse.
