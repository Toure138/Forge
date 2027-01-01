# Revue de la spec 060 : une mission mène à la création d'un assistant

**Verdict : prête, sous réserve du `check.ps1` complet et d'un essai réel.** Relecture du 2027-01-01.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `tests/agents/test_mission_plan.py`, `tests/api/test_mission_plan.py` | Prouvé avec un faux modèle |
| AC-2 | `MissionConversation.test.tsx` | Prouvé |
| AC-3 | `MissionConversation.test.tsx` | Prouvé |

## Limites connues

- Reconnaître la demande dépend du modèle. Non essayé avec un vrai modèle : un essai payant demande l'accord de l'utilisateur.
- La base se choisit de nouveau sur la fiche de l'assistant.
