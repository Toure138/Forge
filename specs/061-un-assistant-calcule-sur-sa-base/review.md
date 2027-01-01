# Revue de la spec 061 : un assistant calcule sur les tableaux de sa base, et se présente

**Verdict : prête, sous réserve du `check.ps1` complet et d'un essai réel.** Relecture du 2027-01-01.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_base_calculations.py` : 41 lignes, 40 comptées, lignes ouvertes | Prouvé avec un faux modèle |
| AC-2 | `test_a_total_that_cannot_be_made_is_said` | Prouvé : avertissement affiché, consigne de ne donner aucun total |
| AC-3 | `test_texts_alone_cost_nothing_more` | Prouvé |
| AC-4 | `test_base_calculation_rights.py` : base perdue, fichier changé, collègue, autre organisation, autre base, fichier Drive caché | Prouvé |
| AC-5, AC-6 | `test_about_agent.py` | Prouvé avec un faux modèle |

## Limites connues

- Reconnaître un calcul ou une question sur l'assistant dépend du modèle. Non essayé avec un vrai modèle : un essai payant demande l'accord de l'utilisateur.
- Un Google Sheets d'une base n'a pas de test propre ici : son ouverture est celle des Missions (`DocumentAccess`), déjà testée.
- Une question sans calcul, posée à une base qui contient un tableau trouvé, coûte un petit appel de plus.
- La présentation vaut pour les assistants configurés, pas pour « Documents » ni « Forge ». Relue dans l'historique, elle porte la mention « Sans source ».
