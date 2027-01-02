# Revue de la spec 064 : un panneau à côté de la discussion

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-02.** Relecture du 2027-01-02.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `tests/api/test_activity.py`, `ActivityPanel.test.tsx` | Prouvé |
| AC-2 | `tests/api/test_activity.py` (`SECURITY`) | Prouvé |
| AC-3 | `ActivityPanel.test.tsx`, `App.test.tsx` | Prouvé |
| AC-4 | `ActivityPanel.test.tsx` | Prouvé |
| AC-5 | `ActivityPanel.test.tsx` ; largeurs mesurées dans un vrai navigateur | Prouvé |

## Essai réel

Claude Haiku 5.5, données inventées, de 360 à 1 440 px : plan à valider, en cours, terminé et prévu se suivent sans rechargement ; un clic mène à la discussion ; les sources recouvrent le panneau, qui revient ensuite ; `Échap` rend le focus sur un téléphone. La ligne d'un workflow à valider n'est prouvée que par les tests.

Corrigé au passage : le titre d'une discussion tenait sur huit lignes sur un téléphone ; les trois choix de l'accueil débordaient à côté du panneau.

## Limites connues

- Un plan de l'Analyste qui attend n'y figure pas : il ne se reprend pas en rouvrant la discussion.
- Le panneau se relit toutes les 10 secondes ; un changement fait ailleurs peut donc paraître avec ce retard.
