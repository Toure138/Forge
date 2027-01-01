# Revue de la spec 057 : les outils des vrais serveurs

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2027-01-01.

`B` = `backend/tests/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/test_tool_portable_schemas.py`, `B/test_tool_catalog.py`, liste réelle de Notion (0 refus sur 66) | Prouvé |
| AC-2 | `B/test_tool_portable_schemas.py` | Prouvé |
| AC-3 | `B/services/test_tool_servers.py` | Prouvé |
| AC-4 | `B/llm/test_request_settings.py` | Prouvé, hors ligne |
| AC-5 | `F/features/tool-servers/ToolServersPanel.test.tsx` | Prouvé |
| AC-6 | `F/features/chat/initialServer.test.tsx`, `F/features/applications/ApplicationsPanel.test.tsx` | Prouvé |

## Essai réel

Avec l'accord de l'utilisateur, une question posée à son Notion par Claude Haiku 5.5 : le modèle a appelé `notion-search` avec des filtres imbriqués valides, Notion a répondu, et le modèle a dit fidèlement la limite reçue. Notion réserve le tri par date et le filtre par auteur à ses offres Business et Enterprise.

## Limites connues

- **Aucune page Notion n'a encore été rendue par un vrai appel.** La première question demandait ce que l'offre de l'utilisateur ne permet pas ; la seconde, un mot-clé, a reçu de Notion une liste vide (réponse relue telle que le modèle l'a reçue).
- **Gemini n'a pas été prouvé en réel** : le seul essai s'est arrêté sur un dépassement de quota chez Google. Que Google accepte `parameters_json_schema` pour ces outils n'est prouvé que par la requête construite.
- OpenAI et Ollama n'ont pas été essayés avec un vrai serveur.
