# Plan de la spec 064

Aucune table, aucune migration, aucun ADR : tout est déjà en base.

## Serveur

`GET /activity` (`agents:use`) → `Activity` : `to_validate[]`, `running`, `over[]`, `planned[]`. `services/activity.py` réunit `missions.mine`, les missions `asking`/`pending` non expirées, les `workflow_runs` en attente (si `workflows:use`) et `regular_tasks`. Chaque requête nomme la personne et l'organisation ; `visible()` cache les discussions expirées. `GET /missions/mine` est remplacé par cette route : une seule lecture régulière.

## Interface

- `useActivity` remplace `useMyMissions` (mêmes moments de lecture).
- `features/activity/ActivityPanel.tsx` : colonne à droite (`split:` et plus), dialogue par-dessus sinon. Bouton dans l'en-tête de la discussion. `localStorage` : ouvert ou fermé, rien d'autre.
- `RegularTaskList` (063) pour « Prévu ».

## Risques

| Risque | Réponse |
| --- | --- |
| Trois colonnes trop étroites avec les sources | Les sources couvrent le panneau, comme aujourd'hui le reste |
| Lectures trop fréquentes | 10 s si quelque chose travaille, 60 s sinon, rien si l'onglet est caché |
