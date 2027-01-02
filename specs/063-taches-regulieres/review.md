# Revue de la spec 063 : des tâches régulières

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-02.** Relecture du 2027-01-02.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `tests/regular/test_schedule.py`, `tests/agents/test_choice_rules.py` ; phrases lues par Claude Haiku 5.5 | Prouvé |
| AC-2, AC-7 | `tests/api/test_regular_tasks.py` | Prouvé |
| AC-3 à AC-6 | `tests/api/test_regular_runs.py`, `tests/db/test_regular_tasks.py` (`SECURITY`) | Prouvé |
| AC-8 | `tests/api/test_regular_tasks.py`, `tests/db/test_isolation.py`, `tests/db/test_db_roles.py` | Prouvé |
| AC-9 | `RegularTaskList.test.tsx`, tests du plan et du résultat | Prouvé |
| AC-10 | `tests/agents/test_choice_rules.py` et `ActionCard` ; essai en direct | Prouvé |

## Essai réel

Avec Claude Haiku 5.5 et des données inventées :

- 24 demandes régulières sur 24 reconnues, 18 phrases d'arrêt sur 18. Aucune des 24 questions sur une chose régulière n'a créé de tâche ; deux ont donné une question de Forge au lieu d'une réponse.
- À l'écran : plan avec son horaire, « Lancer et répéter », départ seul à la date, avis de fin, pause, reprise, changement d'horaire, arrêt ; « Refaire régulièrement » sous un résultat complet, puis « Voir la tâche régulière » dans l'historique.

## Limites connues

- Forge éteint, rien ne part ; au retour, une seule exécution rattrape.
- Jamais de web, de courriel, d'agenda ni d'outil externe.
- Sous un résultat incomplet, rien ne propose de répéter ; une tâche déjà régulière se règle alors dans le panneau (064).
- Changer le plan, c'est refaire la demande.
