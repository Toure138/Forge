# Revue de la spec 058 : un débutant s'en sort

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2027-01-01.

`B` = `backend/tests/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_mission_plan.py`, `B/api/test_mission_rights.py` | Prouvé |
| AC-2 | `B/agents/test_mission_prompts.py` | Prouvé |
| AC-3 | `B/agents/test_mission_plan.py`, `B/api/test_mission_plan.py` | Prouvé |
| AC-4 | `F/chat/TryAgain.test.tsx`, `ChatPanel.test.tsx`, `ForgeConversation.test.tsx`, `MissionConversation.test.tsx` | Prouvé |
| AC-5 | `F/chat/ExternalCall.test.tsx` | Prouvé |
| AC-6 | `F/chat/NamedApplication.test.tsx`, parcours « cle » de la démonstration | Prouvé |
| AC-7 | Tests des écrans, du journal et des messages d'erreur | Prouvé |
| AC-8 | `B/agents/test_choice_rules.py`, `B/api/test_choices.py` | Prouvé |
| AC-9 | `F/tool-servers/ToolServersPanel.test.tsx`, parcours « cle » | Prouvé |

## Parcours rejoués

Application réelle, services fictifs, téléphone et ordinateur : les 12 parcours réussissent. « cle » va désormais de la clé collée jusqu'à la réponse tirée de Notion, en passant par l'accord demandé. Une première visite de débutant (salutation, mauvais fichier, assistants, fichiers, historique) a révélé FR-8 et FR-9, ajoutées en cours de route.

## Limites connues

- Un parcours joué par l'agent ne remplace pas l'essai d'une vraie personne débutante.
- Un serveur qui n'annonce aucun outil en lecture seule n'a pas de proposition : la liste des outils s'ouvre, comme avant.
- Sans faits ni document, une demande qui visait un document sans le joindre reçoit une réponse directe.
- Le journal montre encore le nom technique d'un outil (`notion-search`).
