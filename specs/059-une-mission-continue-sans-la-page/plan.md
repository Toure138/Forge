# Plan de la spec 059

Décision d'architecture : [ADR-0046](../../docs/adr/0046-une-mission-vit-dans-le-serveur-pas-dans-la-page.md).

## Serveur

- `app/api/following.py` : `FollowedRun` fait avancer les événements d'une exécution dans sa propre tâche et les garde en mémoire jusqu'à la fin ; `follow()` les rejoue puis donne la suite ; partir ne change rien. À `sending_over`, la demande close est effacée de la mémoire. `RunsAtWork` (`app.state.runs_at_work`) les tient par identifiant ; fermé par le lifespan avant la base.
- `api/mission_runs.execution` : rend une réponse qui lance puis suit. La tâche ne part qu'à l'envoi de la réponse, donc après la validation de la transaction de l'approbation.
- `POST /missions/{id}/stop` : écrit `interrupted`, puis, transaction validée, coupe la tâche.
- Routes nouvelles, sous `agents:use` :

| Méthode | Route | Réponse |
| --- | --- | --- |
| GET | `/missions/mine` | `MyMissions` : celle qui travaille (`asks` : attend un accord) et celles finies sans la personne |
| GET | `/missions/{id}/follow` | les mêmes événements que l'approbation ; 409 `mission_not_running` si elle ne travaille plus ici |
| POST | `/missions/{id}/seen` | 204 |

- Migration 0050 : `missions.unseen boolean NOT NULL DEFAULT false`, `GRANT UPDATE (unseen)` à `forge_app`. Écrit dans la transaction de la fin, selon qu'une page suit ou non.

## Interface

- `useMission` : une seule boucle pour approuver et pour reprendre ; quitter l'écran cesse de suivre, sans arrêter.
- `useMyMissions` : lu à l'arrivée, à chaque changement d'écran, au retour sur l'onglet, et toutes les 10 secondes tant qu'une mission travaille.
- `MissionNotice` : bandeau au-dessus de l'écran ; icône dans « Récentes ».

## Risques

| Risque | Réponse |
| --- | --- |
| Plusieurs processus d'API | Une page servie par un autre processus reçoit 409 et relit la conversation ; rien n'est perdu. Aujourd'hui, un seul |
| Événements gardés en mémoire | Une mission par personne, jusqu'à sa fin seulement |
| Annulations répétées d'anyio | La tâche n'appartient à aucune requête : annulée une fois |
