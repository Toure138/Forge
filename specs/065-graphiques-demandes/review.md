# Revue de la spec 065 : un graphique quand on le demande

**Verdict : @@VERDICT@@** Relecture du 2027-01-02.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `asksForChart.test.ts`, `TableBlock.test.tsx` | Prouvé |
| AC-2 | `test_assistant_prompt.py`, `test_rag_prompt.py`, `test_blocks_prompts.py`, `test_mission_prompts.py` : versions et empreintes fixées | Prouvé |
| AC-3 | `test_answer_blocks.py`, `test_forge_discussion.py`, `test_assistant_turns.py` | Prouvé |
| AC-4 | `test_answer_blocks.py` | Prouvé |
| AC-5 | `test_answer_blocks.py`, `chartOf.test.ts` | Prouvé |

## Essai réel

Claude Haiku 5.5, données inventées, dans une vraie fenêtre : chiffres écrits dans le message, « Montre-le en courbe » au message suivant, population de quatre villes, ventes et dépenses d'une base, mode « Documents », un assistant, l'Analyste, une Mission, et relecture dans l'historique. Le choix du mode, sur 33 phrases posées 4 fois : 132 sur 132.

Trouvé et corrigé pendant l'essai : monnaie inventée, chiffres d'un message précédent dits « non vérifiés », question générale qui réclamait un fichier, « Et un graphique de… » non reconnu, mois perdu quand l'année avait sa colonne, refus de dessiner de l'Analyste et de la Mission, total général introuvable, total répété sur chaque barre.

## Limites connues

- Avec un assistant sans document, un graphique fait des chiffres d'un message précédent dit « non vérifiés » à l'instant, et « de votre message » une fois relu : seul le dernier message est connu pendant la réponse.
- Le mois peut s'écrire « 2027-01 » quand la réponse recopie le calcul.
