# Revue de la spec 060 : une mission mène à la création d'un assistant

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-01.** Relecture du 2027-01-01.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `tests/agents/test_mission_plan.py`, `tests/api/test_mission_plan.py` | Prouvé avec un faux modèle |
| AC-2 | `MissionConversation.test.tsx` | Prouvé |
| AC-3 | `MissionConversation.test.tsx` | Prouvé |
| AC-4 | `tests/api/test_agent_guides.py` : base reprise, base perdue absente, mission d'une autre personne | Prouvé |

## Limites connues

- Reconnaître la demande dépend du modèle. Essayé avec Claude Haiku 5.5 le 2027-01-01, avec la phrase de l'utilisateur : la fiche arrive, sa base déjà cochée. Une demande de résumé reste une mission.
- Un fichier joint à la mission n'est pas repris.
