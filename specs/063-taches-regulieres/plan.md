# Plan de la spec 063

Décision d'architecture : [ADR-0048](../../docs/adr/0048-refaire-un-plan-approuve-a-heure-fixe.md).

## Données (migration 0052)

`regular_tasks` : `id`, `organization_id`, `user_id`, `conversation_id` (sans clé étrangère : elle peut disparaître), `first_mission_id` (unique : une mission ne donne qu'une tâche), `request`, `plan`, `model_id`, `automatic`, `terms` (empreinte de ce qui a été accepté), `max_cost_micros`, `cadence`, `weekday`, `month_day`, `at_minute`, `timezone`, `status`, `reason`, `next_at`, `last_at`, `claimed_until`, `created_at`.

- Clé étrangère vers `memberships`, `ON DELETE CASCADE`. RLS « organisation ET personne », forcé.
- `missions.regular_task_id` : clé étrangère `ON DELETE SET NULL`.
- `app_claim_regular_task(now)` : `SECURITY DEFINER`, propriétaire `forge_expiry`, exécutable par `forge_app`. Réserve pour dix minutes la tâche active la plus en retard et ne rend que des identifiants. C'est la seule lecture entre organisations.

## Serveur

- `app/regular/schedule.py` (pur) : `next_after(schedule, now)`, `read(text)` : l'horaire écrit dans une phrase, en français ou en anglais.
- `services/regular_tasks.py` : créer, lister, changer, arrêter, mettre en pause.
- `api/regular_runs.py` : `RegularRuns`, une boucle du lifespan (toutes les 30 s ; `REGULAR_TASKS_EVERY_SECONDS=0` la coupe). Réserver, relire les droits, écrire la mission avec le plan gardé, l'approuver par le même chemin que la route, la confier à `RunsAtWork`.
- Choix (038) : un fait de plus, `regular` ; règle `regular` → Mission. Préparation : le modèle dit `regular` et prépare **une** fois ; l'horaire est lu par le code, jamais par le modèle.
- `open_screen` reçoit l'écran `regular_tasks`.

| Méthode | Route | Permission | Réponse |
| --- | --- | --- | --- |
| GET | `/regular-tasks` | `agents:use` | `RegularTaskView[]` |
| POST | `/regular-tasks` | `agents:use` | 201 ; d'une mission au travail ou finie. 409 `mission_not_regular`, `already_regular`, `too_many_regular_tasks` |
| PATCH | `/regular-tasks/{id}` | `agents:use` | horaire, `status` active ou paused |
| DELETE | `/regular-tasks/{id}` | `agents:use` | 204 |
| POST | `/missions/{id}/approve` | inchangée | `regular` : l'horaire, dans la même transaction |

`MissionView` : `regular` (horaire proposé), `can_be_regular`, `regular_task_id`.

## Interface

`ScheduleFields` (rythme, jour, heure) sur le plan et dans la liste ; « Refaire régulièrement » sous un résultat ; `RegularTaskList`, montrée par l'action et par le panneau (064).

## Conformité constitution

IV : rien d'irréversible, rien ne sort ; le plan est accepté par la personne. X, XI : RLS, test de fuite, droits relus à chaque fois. XII : le plan ne contient rien d'un document.

## Risques

| Risque | Réponse |
| --- | --- |
| Le modèle confond « chaque mois » dans une question | Deux accords nécessaires : le fait du modèle **et** l'accord de la personne |
| Un plan écrit avec une date fixe | Règle de la préparation : « la semaine passée », jamais une date |
| Serveur éteint | Rattrapage d'une seule fois ; dit dans la documentation |
