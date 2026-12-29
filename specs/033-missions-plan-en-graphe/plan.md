# Plan 033 : Missions, un plan en graphe approuvé puis exécuté

Spec : [spec.md](spec.md). Cadre : [ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md).

## Approche

La Mission est un agent intégré, `mission`, construit comme l'Analyste (012) : `stream` prépare un plan, une route l'approuve, un second flux l'exécute. Ce qui change est le milieu : l'Analyste a un déroulé fixe, la Mission a une liste de tâches proposée par le modèle et contrôlée par du code.

```
demande ─► préparer (modèle, 2 essais) ─► contrôler (code) ─► plan | questions | simple | impossible
plan ─► accord (offre affichée = offre du moment, coût réservé) ─► tâche, tâche… ─► tâche finale ─► vérifier
```

Aucun document n'est lu ni cherché avant l'accord. Le modèle qui prépare ne voit que la demande et le nom des bases choisies.

## P1. Le registre (`app/agents/capabilities/`)

`registry.py` : `Declaration`, une dataclass figée, sans valeur par défaut.

| Champ | Chercher | Lire | Rédiger |
|---|---|---|---|
| `accepts` (sortes d'entrées) | texte | documents, texte | documents, notes, texte |
| `needs` (au moins une) | rien | documents | documents, notes ou texte |
| `gives` | documents | notes | texte |
| `permission` | `knowledge_bases:use` | `knowledge_bases:use` | `agents:use` |
| `cost(entry, documents)` | 0 | lectures estimées + 2 au maximum | 2 appels au maximum |
| `max_documents` | 20 | 20 | aucun |
| `sends_out` | non | non | non |
| `run` | `search.find_documents` | `read.read_documents` | `write.write_from` |

- `check(registry)` refuse une déclaration incomplète ou une valeur du mauvais genre (`IncompleteDeclaration`). `create_app` l'appelle : Forge ne démarre pas.
- Le registre est un `MappingProxyType` : personne n'y ajoute rien pendant l'exécution.
- Les workflows appellent `SEARCH.run` et `READ.run`, et leur coût maximal vient des mêmes fonctions. Leur « Rédiger » garde ses trois formes ; `write_from`, plus générale, est écrite à côté dans `blocks/write.py` et partage leurs fonctions internes. Leurs tests ne changent pas.

`labels.py` : `Label = public | private_standard | private_confidential`, `strictest(labels)`, `label_of(level)`. Toute valeur inconnue devient `private_confidential`.

**Sortie de données** : avant de lancer une capacité `sends_out`, le moteur prend l'étiquette la plus stricte de ses entrées. Confidentielle : elle ne part jamais (ADR-0026, point 4). Privée standard : il exige que le texte exact ait été approuvé (`context.agreed(text)`), sinon la tâche échoue sans partir. En 033, `agreed` répond toujours non. Une tâche de sortie sans entrée n'envoie que ses consignes, affichées dans le plan approuvé.

## P2. Le plan (`app/agents/mission/plan.py`)

Outil décrit au modèle : `PrepareMission` (`outcome`, compréhension, `questions`, `tasks`, `not_possible`). Une tâche : `id`, `name`, `capability`, `instructions`, `expected`, `after`, et pour Chercher `knowledge_bases` (numéros `b1`…), `max_documents`, `recent_days`.

`checked(answer, bases)` rend un `Plan` rangé dans l'ordre d'exécution, ou les défauts, d'une liste fermée (`MissionProblem`) : `too_few_tasks`, `too_many_tasks`, `duplicate_task`, `unknown_capability`, `unknown_dependency`, `cycle`, `wrong_input`, `useless_task`, `several_results`, `no_result`, `unknown_knowledge_base`, `too_many_documents`, `empty_text`, et pour une réponse sans plan `unreadable_answer`, `already_asked`.

Un seul nouvel essai, commun aux réponses inutilisables et aux plans faux : le second message ajoute les codes des défauts, qui sont nos mots, jamais le plan fautif. Après deux échecs : événement `error` `mission_not_planned` avec les défauts.

Questions : 1 à 3, une seule fois. La réponse est le message suivant de la conversation. Le code sait qu'une question a déjà été posée ; une seconde série est une réponse inutilisable.

Correction : un message envoyé pendant qu'un plan attend. L'ancien plan est abandonné ; le modèle reçoit la demande complète et l'ancien plan. La demande complète (`full_request`) garde tout ce que la personne a écrit, 8 000 caractères au plus (422 `mission_request_too_long`).

Les demandes précédentes de la conversation sont données, **jamais leurs résultats** : un plan ne contient ainsi aucun contenu de document.

## P3. L'accord

- Pas de copie de l'offre en base : elle est calculée à l'affichage et à l'accord (`MissionOffer` : bases lisibles et niveaux, modèle, prix, coût et documents au maximum), avec une empreinte. L'accord envoie l'empreinte affichée ; si elle a changé : 409 `mission_changed`, et l'écran relit `GET /missions/{id}`, qui montre le plan à jour.
- `POST /missions/{id}/approve {offer}`, `/refuse`, `/stop`. Durée de vie : 24 heures (`person_runs.APPROVAL_LIFETIME`).
- Le coût maximal est réservé en dernier (`spending.reserve`), puis le reste est rendu à la fin (`PrepaidAccount`), comme pour l'Analyste. Il ne comprend pas la préparation, payée à part.
- `GET /missions/preparation-costs` : le coût maximal de la préparation, par modèle, montré avant l'envoi.

**Coût maximal** = somme des `cost` des tâches, plafonnée à 5 $. Le `Meter` refuse tout appel qui le dépasserait, et garde à chaque lecture de quoi payer les rédactions qui restent.

## P4. L'exécution (`app/agents/mission/graph.py`)

Un graphe LangGraph sans mémoire gardée : `plan`, ou `task` en boucle puis `finish`. À chaque tour, `task` prend la première tâche prête.

1. Permissions relues, modèle toujours permis, exécution toujours au travail (`Meter.check`).
2. Entrées : les résultats des seules tâches dont elle dépend. Une dépendance échouée ou non faite rend la tâche « non faite », sauf la tâche finale, qui part avec ce qui existe s'il reste une source.
3. Étiquette : la plus stricte des entrées et du niveau actuel des bases lues.
4. Travail, puis état écrit en base (`task_states`) et envoyé à l'écran.

Un échec : la recherche est essayée deux fois (`_twice`), chaque appel au modèle aussi (dans les blocs), jamais trois. Droit perdu, modèle interdit, arrêt : la Mission se termine. Une limite atteinte : lire s'arrête là, rédiger continue.

**Un texte intermédiaire** garde ses sources et un passage de chaque document qui a servi (`supports`). Si l'un d'eux n'est plus lisible, le texte entier est écarté : personne ne peut dire ce qu'il lui doit.

**La tâche finale échoue** : le dernier texte fini est montré, vérifié de nouveau, « incomplet ».

## P5. Données (migration 0028)

Une table, `missions` : personne, organisation, conversation, `request`, `full_request`, `plan` (jsonb : compréhension, questions, tâches, non possible), `asked` (une question a déjà été posée), `status`, `task_states`, `readings` (identifiants et façon de lire), `limits`, dates, `message_id`, `label`. Aucun coût : le maximum se recalcule, le dépensé est dans le compte (013) et dans le journal. RLS forcé, politique « organisation ET auteur », comme `analyses`. `forge_app` : `SELECT`, `INSERT`, `UPDATE` des seules colonnes d'état. Pas de `DELETE`. Un index unique : une exécution au travail par personne ; un autre : un plan en attente par conversation. Elle disparaît avec sa conversation, donc avec l'organisation (030).

`person_runs.at_work` regarde une table de plus. Le verrou de la personne reste pris en premier.

Aucune permission nouvelle : `agents:use`, exigée par toutes ces routes, est déjà celle des Propriétaires, Admins et Membres, jamais des Invités. Réglage : `MISSIONS_ENABLED`, faux par défaut. Coupée, « Mission » est un agent inconnu : absente de la liste, 404.

## P6. Flux

Préparation : `metadata`, `notice`, `step` (`prepare`), puis `mission` (la même forme que `GET /missions/{id}` ; son `status` dit s'il s'agit de questions, d'un plan, d'une demande simple ou impossible) ou `error`, puis `done`.
Exécution : `metadata`, `notice`, `step` (`task`, `state`, documents lus), `final` ou `error`, `done`.
`analysis_runs._Stream` devient `plan_runs.PlanStream`, avec le nom de l'agent en attribut ; `analysis_runs.py` et `mission_runs.py` en héritent.

Historique : `Exchange.mission` (compréhension, tâches et états, questions, statut). Un plan encore en attente se retrouve en rouvrant la conversation.

Journal : `agent.run` avec `stage` (`preparation`, `mission`), `capabilities`, `tasks`, `dependencies`, `tasks_failed`, documents, limites, appels, tokens, coût ; `agent.plan_decided` pour l'accord. Jamais un texte.

## P7. Interface

`MissionConversation` (dans `features/chat/`), sur le cadre de l'Analyste : `useMission`, `MissionPlanCard` (compréhension, liste ordonnée des tâches avec « attend : 1, 2 », bases, modèle, coût), `MissionTasks` (état de chaque tâche, annoncé), résultat par les composants de l'Analyste. Aucune phrase d'aide.

## P8. Banc

`tests/missions/modes.py` : mode `graph`, « Missions », plan approuvé tel quel. `campaign.free_reply` apprend les nouvelles consignes.

## Constitution

| Principe | Comment |
|---|---|
| IV (l'humain décide) | L'accord vaut une fois, pour l'empreinte affichée, par son auteur |
| VIII (journaux) | Codes, nombres et identifiants |
| XI (droits) | Lus dans la requête SQL à chaque appel ; une table avec RLS forcé |
| XII (données non fiables) | Zones échappées ; le plan approuvé est dans le contexte, hors de portée du modèle |

## Tests par critère

| AC | Tests |
|---|---|
| 1 | `tests/agents/test_capabilities.py`, tests des workflows inchangés |
| 2 | `tests/api/test_mission_rights.py` |
| 3, 4 | `tests/agents/test_mission_plan.py`, `tests/api/test_mission_plan.py` |
| 5, 6 | `tests/api/test_mission_plan.py`, `tests/api/test_mission_runs.py` |
| 7, 8, 9, 11, 13 | `tests/agents/test_mission_graph.py`, `tests/api/test_mission_runs.py` |
| 10, 12 | `tests/api/test_mission_rights.py`, `tests/db/test_isolation.py` |
| 14 | `tests/api/test_mission_logs.py` |
| 15 | `tests/missions/test_free_campaign.py` |
| 16 | `frontend/src/features/chat/Mission*.test.tsx`, `useMission.test.tsx` |

## Choix

| Choix | Écarté | Raison |
|---|---|---|
| Une table `missions` | Étendre `analyses` | Deux déroulés, deux listes de statuts |
| Offre recalculée | Offre gardée | Rien à garder d'accord avec les prix et les niveaux |
| Résultats précédents jamais donnés au modèle qui prépare | Les donner | Un droit perdu laisserait un contenu dans un plan gardé |
| Questions répondues par le message suivant | Formulaire et route à part | Même geste pour répondre et pour corriger |
| Chercher sur les courriels absent | Le proposer | La 023 le réserve aux workflows |

Aucune nouvelle dépendance. ADR : l'ADR-0026 est accepté ; l'[ADR-0013](../../docs/adr/) reste vrai pour les workflows.

## Risques

- **Régression des workflows** par la mise en commun : leurs tests passent sans changement.
- **Un modèle faible** propose de mauvais plans : le contrôle les rejette et la personne ne paie que la préparation.
