# Revue de la spec 049 : créer son assistant en discutant

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/features/chat/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_agent_guides.py` (dialogue de référence) ; `F/AssistantGuide.test.tsx` ; parcours au navigateur | Prouvé |
| AC-2 | `test_a_full_request_with_a_table_needs_no_question`, `B/agents/test_guide.py` (pas de cinquième question) | Prouvé |
| AC-3 | `test_back_replace_cancel_and_failure`, `B/db/test_agent_guides.py` (échu : caché puis effacé) | Prouvé |
| AC-4 | `B/agents/test_guide.py` (cinq réponses illisibles), refus sans perte dans `F/AssistantGuide.test.tsx` | Prouvé |
| AC-5 | `test_a_trial_uses_the_card_and_makes_nothing` | Prouvé |
| AC-6 | Deux créations en parallèle, un seul agent, privé | Prouvé |
| AC-7 | `B/api/test_agents_on_files.py`, `F/ConfiguredConversation.test.tsx` | Prouvé |
| AC-8 | `test_make_one_of_an_answer_from_the_request_alone` | Prouvé |
| AC-9 | `B/db/test_isolation.py`, `test_db_roles.py`, `test_nobody_else_finds_it`, `test_a_card_gives_no_right`, `test_a_confidential_discussion_keeps_its_level`, `test_nothing_of_it_in_a_log` | Prouvé |
| AC-10 | Parcours au navigateur à 1 440 px (clair) et 360 px (sombre), sans débordement ; parcours refait avec Tab et Entrée seulement, de l'accueil à l'assistant créé ; `F/AssistantGuide.test.tsx` (focus sur chaque question, et sur « Continuer » après l'exemple) | Prouvé |

## Corrigé pendant la relecture

- Après « Prendre un exemple », le focus se perdait : il va maintenant sur « Continuer ».
- Sous la fiche, les réponses déjà données la poussaient hors de l'écran d'un téléphone : elles reviennent avec « Revenir ».

## Limites connues

- Toutes les questions et fiches viennent d'un faux modèle. La qualité des vraies questions n'est pas mesurée : cela demande l'accord de l'utilisateur.
- Dans la démonstration, le faux modèle additionne toutes les ventes payées, sans filtrer la semaine : elle prouve le parcours, pas la compréhension de la période.
- Le brouillon d'un agent sans base ne s'essaie pas dans l'éditeur, qui ne prend pas de fichier.
- « Fais-en un assistant » n'apparaît que sous une réponse du mode Question.
- Les mots « agent » et « Votre agent » restent dans le menu et les titres : spec 050.
