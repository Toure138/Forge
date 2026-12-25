# Plan technique de la spec 020 — Partage des workflows

**État** : validé par l'utilisateur le 2026-12-25, complété le même jour avec son accord (lecture des modèles, R7). [Spec 020](spec.md) · [Revue de la 018](../018-premiers-workflows/review.md) · amendement accepté de l'[ADR-0016](../../docs/adr/0016-pause-longue-et-budget-mis-de-cote.md)

## Résumé de l'approche

D'abord, la fin de la 018 : une exécution coupée par un arrêt du serveur se termine d'elle-même, une seule fois.

Ensuite, le partage reprend celui des agents (009) : une table de partages, une seule fonction qui décide des droits, une vue de gestion sans contenu. Les workflows deviennent visibles **par organisation** dans la base ; les exécutions restent visibles **par personne**.

Quand quelqu'un perd l'accès, une fonction de la base termine ses exécutions, sans que l'appelant en apprenne rien. « Sans propriétaire » n'est pas enregistré : cela se déduit des membres actuels. Le retour d'une personne (C4) et les workflows déjà orphelins ne demandent donc aucun code.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | C1 à C4 décidées. Écarts et points à valider en fin de plan. |
| II. TDD | ✅ | Chaque tâche commence par son test. Gardes de sécurité vues rouges. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`, faux Drive, horloge injectée. |
| IV. Agents déterministes | ✅ | Graphe, blocs et prompts de la 018 non modifiés. |
| V. Un seul chemin vers le modèle | ✅ | Rien ne change. |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` dans la même tâche. |
| VII. Simplicité | ✅ | Aucune dépendance, aucun service, aucun rôle Postgres de plus. Une table, une fonction. |
| VIII. Observabilité | ✅ | Chaque fin d'exécution a son entrée, même après un arrêt du serveur. |
| IX. Sécurité | ✅ | `extra="forbid"`, listes fermées, réponses séparées pour chaque lecteur. |
| X. Isolation des organisations | ✅ | RLS forcé et test de fuite sur la nouvelle table et sur les tables élargies. |
| XI. Aucune élévation de privilèges | ✅ | Droits et budget de la personne qui lance. Les administrateurs ne lisent aucune consigne. |
| XII. Documents = données | ✅ | Les textes du propriétaire restent échappés dans leur zone. |

## Conception de l'agent

N/A : même graphe, mêmes blocs, mêmes prompts, aucun appel de plus.

## Choix

**P1. Les workflows se lisent par organisation, le code filtre.** Même règle que `configured_agents`. C'est ce que demande FR-19, qui ne protège par personne que les exécutions.

| Option écartée | Pourquoi non |
|---|---|
| Politique RLS « propriétaire, partagé ou administrateur » | Les rôles seraient écrits une seconde fois, en SQL, hors d'`authz.py` |
| Une fonction `SECURITY DEFINER` pour la vue de gestion | Une fonction de plus, pour une protection que les agents n'ont pas |

**P2. « Sans propriétaire » est déduit.** `workflows.owner_user_id` ne change pas au départ. Le propriétaire n'est reconnu que s'il est membre avec `workflows:use`. Écarté : le mettre à `NULL` comme la 009. Il faudrait une seconde colonne pour le retour (C4), et corriger les workflows déjà orphelins.

**P3. Les exécutions des autres sont terminées par une fonction de la base** (`app_end_workflow_runs`), au rôle `forge_expiry` existant. Écartés :

| Option | Pourquoi non |
|---|---|
| Politique RLS qui ouvre les exécutions au propriétaire du workflow | Il pourrait les lire (contraire à FR-9) |
| Laisser le worker s'en charger | L'attente ne finirait pas « aussitôt » (FR-12) |
| Prendre l'identité de la personne qui a lancé | L'API devrait d'abord savoir qui a lancé |

**P4. Un workflow supprimé laisse finir ses exécutions au travail.** Aujourd'hui, la suppression efface la ligne et seul le flux en mémoire connaît la fin ; si le serveur s'arrête, elle est perdue. La ligne est désormais **détachée** : arrêtée, invisible, puis effacée une fois sa fin écrite. Écarté : écrire la fin dès la suppression, avec toute la réserve comme coût. Ce serait faux chaque fois que le flux est vivant.

**P5. Un arrêt garde l'heure limite de l'étape** (`lease_expires_at`). C'est la seule façon de tenir « une heure » (FR-21). La règle actuelle, `created_at + 24 h par validation + 36 min`, peut attendre plus d'un jour.

**P6. L'empreinte du lancement ne dépend plus des consignes.** Elle est aujourd'hui calculée sur les étapes entières : une personne pourrait vérifier une supposition sur une consigne ou un texte à chercher. Un numéro tiré au hasard (`revision`), renouvelé quand les étapes changent, les remplace.

## Terminer ce que la 018 a laissé (FR-21, FR-22)

### Qui termine quoi

| État de l'exécution | Qui l'écrit | Quand | Réserve |
|---|---|---|---|
| Au travail, flux vivant | son flux | à la fin, ou avant l'appel suivant si elle est arrêtée | coût réel, reste rendu |
| Au travail ou arrêtée, flux mort | la personne, si elle ouvre sa liste, sa fiche ou relance | dès la fin du délai de l'étape (6 minutes) | reste comptée |
| La même, personne absente | le worker | 10 minutes après ce délai, au passage suivant (5 minutes) | reste comptée |
| En attente, heure dépassée | la personne ou le worker, comme en 018 | 24 heures | rendue |
| En attente, accès perdu ou workflow supprimé | `app_end_workflow_runs` | aussitôt | rendue |
| En attente, départ | `app_end_member_workflow_runs`, comme en 018 | aussitôt | rendue |

- **Jamais une exécution vivante** : un flux renouvelle son délai avant chaque appel, et un appel dure 5 minutes au plus. Les 10 minutes de marge du worker couvrent un serveur lent.
- **Jamais deux fins** : chaque écriture filtre sur `finished_at IS NULL` et le statut attendu, puis contrôle le nombre de lignes. `person_runs._workflow_at_work` ne le fait pas aujourd'hui : avec le worker, il écrirait deux entrées. À corriger.
- **Flux qui se réveille trop tard** : sa fin est déjà écrite. Il règle sa réserve au coût réel, sans seconde entrée, comme aujourd'hui. Nouveau : si la ligne n'existe plus, il n'écrit pas d'entrée non plus, puisque seul le worker l'efface, après l'avoir journalisée.
- **Statut** : `interrupted` si l'exécution était au travail ; `stopped`, avec sa raison, si elle avait été arrêtée. Le coût au journal est la dépense connue plus la réserve en cours. Les compteurs inconnus restent vides.

### Validation enregistrée mais illisible (FR-22)

- **Serveur** : une fois l'attente écrite, plus aucune erreur ne peut suivre. Si `shown_run` échoue, l'événement `approval` part sans liste ni texte, et la panne va au journal technique. L'écran sait déjà dire « ne peut pas être montré pour le moment » et « Réessayer ».
- **Interface** : si le flux se coupe et que l'exécution est connue, l'écran la relit (`GET /workflow-runs/{id}`) avant d'annoncer quoi que ce soit. Relecture impossible : « Réessayer », jamais « Relancez ». Encore au travail : « La connexion a été coupée et l'exécution n'est pas encore terminée. Réessayez dans un instant. », sans proposer de relancer (précisé en T005).

## Droits

Permission nouvelle, **`workflows:administer`** (Propriétaire, Admin). `workflows:use` ne change pas. Une seule fonction, `authz.workflow_actions`, sur le modèle d'`agent_actions` :

| Action | Accordée à |
|---|---|
| `workflow:launch` | `workflows:use`, et être propriétaire, désigné, ou dans l'organisation si elle est partagée |
| `workflow:manage` | `workflows:use` et propriétaire |
| `workflow:delete` | propriétaire, ou `workflows:administer` |
| `workflow:assign_owner` | `workflows:administer` |

- **Porte unique** : `require_workflow(action)`, comme `require_agent`. Sans accès : 404 `not_found`, identique à un workflow inexistant. Avec accès mais sans l'action : 403, journalisé.
- **Invité** : `workflows:use` lui manque, donc 403 avant toute lecture, comme en 018.
- **Personnes désignables** : `_lock_eligible` et `person_not_eligible` sortent de `services/configured_agents.py` vers `services/people.py`, partagés par les deux. Un seul refus, 422 `person_not_eligible`, avec le message C1.
- **Limite de 50** : contrôlée à la création seulement, sur ce que l'on possède (C3, H5).

## Contrat API

| Méthode | Chemin | Action | Requête → réponse | Erreurs propres |
|---|---|---|---|---|
| GET | `/workflows` | `workflows:use` | → `WorkflowSummary[]`, les miens et ceux que j'ai reçus | |
| GET | `/workflows/administration` | `workflows:administer` | → `WorkflowAdminItem[]` | |
| GET, PUT | `/workflows/{id}` | `workflow:manage` | inchangé → `WorkflowDetail` | |
| DELETE | `/workflows/{id}` | `workflow:delete` | → 204 | |
| GET | `/workflows/{id}/launch` | `workflow:launch` | inchangé | 409 `no_readable_knowledge_base` |
| GET | `/workflows/{id}/models` | `workflow:launch` | → `UsableModels`, comme `/configured-agents/{id}/models` | 409 `no_readable_knowledge_base` |
| POST | `/workflows/{id}/runs` | `workflow:launch` | inchangé | inchangées |
| PUT | `/workflows/{id}/sharing` | `workflow:manage` | `{shared_with_organization}` → 204 | |
| POST | `/workflows/{id}/shares` | `workflow:manage` | `{email}` → 201, personne | 422 `person_not_eligible`, 409 `workflow_already_shared` |
| DELETE | `/workflows/{id}/shares/{user_id}` | `workflow:manage` | → 204 | 404 `share_not_found` |
| PUT | `/workflows/{id}/owner` | `workflow:assign_owner` | `{user_id}` → `WorkflowAdminItem` | 422 `person_not_eligible` |

`/administration` se déclare avant `/{id}`. Les routes de `/workflow-runs` ne changent pas.

`/models` donne les modèles que **la personne qui demande** peut choisir pour lancer, selon les bases qu'elle lit maintenant et avec un prix connu. `default_model_id` est vide si le modèle du workflow ne lui est pas permis : il ne lui est pas nommé. Le lancement décide de nouveau. Sans cette lecture, une personne qui a reçu un workflow dont le modèle ne lui est pas permis ne pourrait pas en choisir un autre (FR-7) : l'écran lisait les bases dans `GET /workflows/{id}`, réservé au propriétaire.

Aucune réponse de partage, de retrait, de suppression ou de désignation ne parle d'exécutions.

### Trois lecteurs, trois schémas

| Lecteur | Schéma | Contenu |
|---|---|---|
| Qui peut lancer | `WorkflowSummary` | nom, description, `is_owner`, `owner_name` (vide : sans propriétaire), étapes (`RunStep` : bloc et nom), questions, deux nombres de bases, **mes** attentes |
| Propriétaire | `WorkflowDetail` | consignes, bases (nom vide si illisible), modèle, `shared_with_organization`, `shares` |
| Administrateur | `WorkflowAdminItem` | nom, propriétaire, portée, date de création. Le type est écrit par l'interface |

- Chaque schéma a sa requête SQL. Celle de la gestion ne sélectionne ni description, ni étape, ni base.
- `WorkflowDetail` n'hérite plus de `WorkflowSummary`, pour qu'un champ ajouté à l'un ne passe pas dans l'autre.
- Les schémas de partage de la 009 (`ConfiguredAgentShare`, `ConfiguredAgentShareAdd`, `ConfiguredAgentOwnerUpdate`, `ConfiguredAgentScope`) sont réutilisés.

### Rien d'autre ne sort vers la personne qui a reçu

| Sortie | État |
|---|---|
| Écran de lancement | Déjà sans consigne, texte ni nom illisible. Rien à ajouter |
| Empreinte | Corrigée par `revision` (P6) |
| Événements du flux, `GET /workflow-runs/{id}` | Déjà bloc et nom d'étape seulement. Message de validation au moment d'y répondre |
| Erreurs | Codes fermés. `invalid_workflow` ne peut toucher que le propriétaire |

### Une exécution terminée par FR-12

Statut `stopped`, raison `access_lost` : les deux valeurs existent, aucune liste ne change. Pour la personne, `GET`, accord, refus, arrêt et sources répondent alors **404 `not_found`**, comme après une suppression : la cause ne se devine pas. Les exécutions terminées avant le retrait restent lisibles par leur personne, donc leurs sources s'ouvrent encore (FR-13).

## Données et persistance

Deux migrations, car la première peut être appliquée et livrée seule.

### `0016` : fin des exécutions coupées

- `workflow_runs` :
  - `workflow_id` devient facultatif ; colonne `deleted_workflow_id` ; contrainte « exactement un des deux », et `deleted_workflow_id` seulement avec `stopped` ;
  - `ck_workflow_runs_lease` : une heure limite d'étape si l'exécution est au travail, **ou arrêtée et sans fin écrite** ;
  - lignes déjà arrêtées sans fin : heure calculée avec la règle de la 018 ;
  - index partiel sur `lease_expires_at`.
- **Fonctions**, toutes à `forge_expiry` :

| Fonction | Changement | Exécutable par |
|---|---|---|
| `app_expire_workflow_run(p_now, p_skip)` | Même signature. Traite aussi les flux morts ; rend `status` et `ended_reason` en plus. Quand il n'y a plus rien à terminer, efface les lignes détachées dont la fin est écrite | `forge_worker` |
| `app_end_member_workflow_runs(p_user_id, p_now)` | Garde l'heure limite de l'étape de l'exécution au travail | `forge_app` |
| **`app_end_workflow_runs(p_workflow_id, p_kept, p_deleted, p_now)`** | Nouvelle | `forge_app` |

`app_end_workflow_runs` agit dans l'organisation active seulement, sur les exécutions du workflow dont la personne n'est pas dans `p_kept` :

1. verrouille toutes les lignes, par identifiant ;
2. au travail : `stopped`, `access_lost`, réponses effacées, heure limite gardée. Le flux ou le worker écrira la fin ;
3. en attente : terminée, texte et réponses effacés, réserve rendue au mois où elle a été prise, une seule fois ;
4. si `p_deleted` : détache celles dont la fin n'est pas écrite. Les autres partent avec le workflow (`CASCADE`) ;
5. ne rend **que** les exécutions en attente qu'elle a terminées, avec ce que demande le journal. Aucun texte.

`p_kept` est calculé par le service, avec `workflow_actions` : les droits restent à un seul endroit, et `forge_expiry` ne lit ni `workflows` ni les partages. Sur un partage avec l'organisation encore actif, la fonction n'est pas appelée.

### `0017` : partage

- `workflows` : `shared_with_organization` (faux pour l'existant), `revision` (au hasard pour l'existant), unicité `(organization_id, id)`.
- `workflow_knowledge_bases` : la colonne `owner_user_id` disparaît. Sinon, changer de propriétaire obligerait à réécrire chaque lien. Clé vers `(organization_id, id)`.
- `workflow_runs` : la clé vers le workflow perd la personne, et devient `(organization_id, workflow_id)`, avec un index.
- `workflow_shares` : organisation, workflow, personne, date. `CASCADE` depuis le workflow ; **aucun** depuis `memberships`, comme en 009 : un départ qui oublierait les partages échouerait.

### RLS et droits des rôles

| Table | Politique `forge_app` | `forge_app` peut | `forge_expiry` peut |
|---|---|---|---|
| `workflows` | organisation (était : et personne) | comme avant, plus modifier `owner_user_id`, `shared_with_organization`, `revision` | rien |
| `workflow_knowledge_bases` | organisation (était : et personne) | inchangé | rien |
| `workflow_shares` | organisation | lire, ajouter, supprimer | rien |
| `workflow_runs` | organisation **et** personne, inchangée | inchangé | lire en plus `lease_expires_at`, `finished_at`, `ended_reason`, `deleted_workflow_id` ; modifier en plus les deux colonnes du workflow ; **supprimer** |

- `forge_expiry` ne lit toujours ni étapes, ni réponses, ni texte en attente, ni références de sources.
- Le droit de supprimer sert aux seules lignes détachées. `forge_app` ne l'a pas.
- `forge_worker` n'a toujours aucun droit direct sur ces tables. Aucun rôle nouveau : `20-knowledge-bases.sql` ne change pas.

### Applicabilité vérifiée

Par lecture du code et des migrations. Rien n'a été exécuté.

| Point | Constat |
|---|---|
| Statuts et raisons | `stopped` et `access_lost` sont déjà permis ensemble par `ck_workflow_runs_ended_reason` |
| Actions d'audit | Aucune contrainte en base : la liste est dans `schemas/audit.py`. La cible `workflow` est déjà permise |
| Entrée sans auteur, écrite par `forge_app` | Permise : colonne facultative, politique par organisation seulement. `audit.record` met toujours l'auteur : il faut une variante |
| `SELECT … FOR SHARE` sur `workflows` | Il suffit du droit de modifier une colonne, que `forge_app` a |
| `CASCADE` sur les exécutions d'une autre personne | Les clés étrangères s'appliquent sans le RLS. À prouver par un test |
| Mise à jour de lignes pendant la migration | `forge_owner` est soumis au RLS forcé : le lever le temps de l'`UPDATE`, comme en 0004 et 0006 |
| Type de retour changé | `DROP` puis `CREATE`, comme en 0014. Sinon `CREATE OR REPLACE` sous l'identité du propriétaire, comme en 0015 |
| Ordre dans `0017` | Politiques et clés supprimées avant la colonne `owner_user_id` qu'elles utilisent |

### Retour arrière

- **`0017`** : `owner_user_id` est rempli depuis `workflows` ; les partages, et les exécutions de personnes qui ne sont pas propriétaires, sont perdus. Le journal reste.
- **`0016`** : les lignes détachées sont effacées, l'heure limite des exécutions arrêtées est retirée, les fonctions de 0013 et 0014 reviennent à l'identique. Les réserves restent comptées.
- L'ancien code ne fonctionne pas avec `0017`, ni le nouveau sans elle : arrêter l'API et le worker pendant la migration.

### Listes fermées et inventaires

- Audit : `workflow.shared`, `.unshared`, `.owner_changed`, `.admin_access`, `.ownerless`.
- `SECURITY_DEFINER_WHITELIST` (neuf → dix), `EXPIRY_*`, `WORKFLOW_WRITES`, `APP_PRIVILEGES`, `EXPECTED_TABLES`, `ORG_TABLES`, `WRITES`, `NEW_TABLE_ACCESS`.
- `ROUTES_ADDED_BY_020`, `TABLES_ADDED_BY_020`, `UNSAFE_ROUTES_REVIEWED`, matrice des permissions, `test_cross_org_ids.py`, permissions fermées aux Invités.
- `SECURITY` : `api/test_workflows.py` (problème 4 de la revue) et chaque nouveau fichier de tests ci-dessous.

## Verrous et courses

Ordre unique, celui de la 018 avec un cran de plus :

**personne → adhésion → workflow → partages → exécutions, par identifiant → mois, du plus ancien au plus récent → réservation → compte.**

| Opération | Verrous |
|---|---|
| Lancer, approuver | sa personne, puis le workflow en partagé (`FOR SHARE`) : l'accès est relu **sous ce verrou** |
| Modifier, partager, retirer, supprimer, désigner | l'adhésion de la personne désignée s'il y en a une, puis le workflow (`FOR UPDATE`) : les droits de l'appelant sont relus sous ce verrou |
| Départ | la personne visée, son adhésion, ses partages reçus, ses exécutions |
| Worker | une exécution, en sautant celles déjà prises |

| Course | Issue |
|---|---|
| Retrait contre lancement ou accord | Le premier au verrou gagne. Lancement d'abord : le retrait voit l'exécution et l'arrête. Retrait d'abord : 404 |
| Retrait contre passage en attente | Le verrou de l'exécution départage : elle est arrêtée avant, ou terminée juste après |
| Retrait contre expiration ou départ | Une seule des deux écritures trouve la ligne active. Budget rendu une fois |
| Suppression contre départ | La suppression efface les partages **avant** de toucher aux exécutions. Sans cet ordre explicite, le `CASCADE` prendrait les deux verrous à l'envers et créerait un interblocage |
| Désignation contre départ de la personne désignée | L'adhésion verrouillée départage : départ d'abord, 422 |
| Désignation contre retour de l'ancien propriétaire | Aucun conflit : l'état est déduit. Désigné : il ne retrouve pas ce workflow |

L'attente est bornée à 5 secondes avant chaque fonction, comme en 018. Au-delà, tout est annulé et l'erreur existante est rendue.

## Départ et retour (FR-17, FR-18)

- `workflows.release_person`, appelé à côté de celui des agents : supprime les partages reçus (`workflow.unshared`, avec la raison), puis écrit `workflow.ownerless` pour chaque workflow de la personne. Il ne modifie aucun workflow. Les exécutions **des autres** ne sont pas touchées.
- **Retour** : rien à faire. **Déjà partis** : signalés aux administrateurs dès la migration ; aucune entrée d'audit n'est inventée après coup.
- `from_user_id` est vide au journal quand le workflow était sans propriétaire, comme en 009.

## Frontend

- **`SharingSection`** devient commun : l'agent ou le workflow lui donne ses appels et ses textes. Placé dans l'éditeur d'un workflow enregistré. Rappel : « Partager ce workflow ne donne aucun droit sur ses bases. Chacun utilise les siens, et son propre budget. »
- **« Partagés avec moi »** montre agents et workflows. La fiche d'un workflow reçu montre propriétaire, étapes, questions, accès ; « Lancer » seulement si une base est lisible.
- **« Gestion »** : une seule liste. `useAdminAgents` lit les deux vues et ajoute le type. Une panne de l'une ne cache pas l'autre.
- **Confirmations** (retrait, suppression, désignation) : « Des exécutions de ce workflow peuvent s'arrêter. » Toujours affiché, sans condition.
- **Message de validation** : introduit par « Message de l'auteur du workflow ».
- États chargement, erreur, vide, clavier et 360 px : ceux des composants réutilisés.

| Texte actuel | Devient |
|---|---|
| « Workflow créé. Vous seul pouvez le voir et le lancer. » | « Workflow créé. Vous seul pouvez le lancer. » |
| « Privé : vous seul pouvez le voir » (éditeur) | « Privé » ou la portée. Sous le partage : « Les administrateurs voient son nom, son type, son propriétaire, sa portée et sa date de création, jamais son contenu. » |
| « Ce workflow est privé : vous seul pouvez le voir, le modifier et le lancer. » (fiche) | La portée, et la même phrase sur les administrateurs |
| « Vous n'avez accès à aucune des bases… choisissez d'autres bases » | Le conseil de changer les bases, pour le propriétaire seulement. Sinon : « Contactez X, propriétaire du workflow », ou un administrateur s'il n'y en a pas |
| Exécution arrêtée par FR-12, au travail ou en attente | « Cette exécution s'est arrêtée avant la fin. Aucun texte n'est gardé, et ce qui n'a pas été dépensé vous est rendu. » |

## Journal

- `workflow.shared` et `.unshared` : portée, personne, raison (`left_organization`, `role_changed`, `became_owner`). `.owner_changed` : ancien et nouveau. `.admin_access`, `.ownerless` : personne. `.deleted` : `by_administrator` en plus.
- **Fin d'une exécution par FR-12** : `workflow.run`, avec `user_id` = la personne qui avait lancé, **sans auteur**, comme une expiration. L'auteur du retrait figure sur l'entrée du retrait. Si elle était au travail, son flux ou le worker écrit l'entrée.
- `workflow.deleted` ne porte plus `run_id` : chaque exécution a maintenant sa propre entrée. L'interface garde son libellé pour les anciennes.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0016_*.py`, `0017_*.py` | créer | « Données » |
| `backend/app/db/tables.py` | modifier | tables et contraintes |
| `backend/app/core/authz.py` | modifier | permission, `workflow_actions`, `require_workflow` |
| `backend/app/services/people.py` | créer | personnes désignables, partagé avec les agents |
| `backend/app/services/workflows.py` | modifier | partage, gestion, départ, listes |
| `backend/app/services/workflow_runs.py`, `person_runs.py` | modifier | fins, accès sous verrou, empreinte |
| `backend/app/services/{memberships,document_access,configured_agents,audit}.py` | modifier | départ ; bases sans propriétaire ; module commun ; entrée sans auteur |
| `backend/app/ingestion/workflow_expiry.py` | modifier | flux morts |
| `backend/app/api/routes/workflows.py`, `api/workflow_streams.py` | modifier | routes, FR-22, lignes détachées |
| `backend/app/schemas/{workflows,audit}.py` | modifier | « Contrat API » |
| `frontend/src/lib/{api,errors,workflows}.ts` | modifier | miroir du contrat, messages |
| `frontend/src/features/agents/{SharingSection,AgentsPanel,AdminAgentsPanel}.tsx`, `useAdminAgents.ts` | modifier | « Frontend » |
| `frontend/src/features/workflows/{WorkflowEditor,WorkflowRow,WorkflowLaunch,WorkflowRun,ApprovalStep}.tsx`, `useWorkflowRun.ts` | modifier | « Frontend », FR-22 |
| `frontend/src/features/audit/auditFormat.ts` | modifier | cinq libellés |
| `docs/architecture.md`, `docs/conventions.md`, `docs/backend/*.md`, `docs/frontend/regles.md`, ADR-0016, FR-35 de la spec 018 | modifier | fin de l'exception, partage |

## Stratégie de test

Un test par critère, plus les cas de sécurité. Fichiers sous `backend/tests/` : **partage** `api/test_workflow_sharing.py`, **gestion** `api/test_workflow_administration.py`, **retrait** `api/test_workflow_withdrawal.py`, **coupures** `api/test_workflow_crashes.py` (nouveaux) ; **concurrence** `services/test_workflow_concurrency.py`, **départs** `api/test_workflow_departures.py`, **journaux** `api/test_workflow_logs.py`, **injection** `api/test_workflow_injection.py`, **isolation** `db/test_isolation.py`, **rôles** `db/test_db_roles.py`, **migrations** `db/test_migrations.py` (existants).

| Critère | Test | Type |
|---|---|---|
| AC-1 | partage `test_each_person_does_only_what_the_scope_allows` ; `test_authz.py::test_workflow_actions` ; migrations `test_0017_downgrade_and_upgrade` (existants privés) | API, unit, base |
| AC-2 | partage `test_ineligible_people_get_one_answer` | API |
| AC-3 | partage `test_receiver_never_gets_the_owners_texts` (liste, lancement, flux, refus, panne, empreinte) | API |
| AC-4 | `SharingSection.test.tsx`, `WorkflowEditor.test.tsx` : « partage et retire au clavier » | UI |
| AC-5 | partage `test_unreadable_base_reaches_nothing`, `test_no_readable_base_refuses_the_launch` | API |
| AC-6 | partage `test_drive_document_of_the_owner_changes_nothing` (refus, silence de Google) | API |
| AC-7 | partage `test_launcher_pays` | API |
| AC-8 | partage `test_run_of_another_person_does_not_exist` (trois états, quatre personnes) ; `test_owner_sees_the_same_with_and_without_runs` | API |
| AC-9 | injection `test_owner_texts_change_nothing_for_the_launcher` ; `ApprovalStep.test.tsx` | API, UI |
| AC-10 | partage `test_owner_change_waits_for_the_next_launch` | API |
| AC-11 | retrait `test_lost_access_ends_the_runs` (cinq causes, deux états), `test_access_by_another_way_keeps_the_run` ; `WorkflowRun.test.tsx` (un seul message) | API, UI |
| AC-12 | concurrence `test_withdrawal_against_launch_and_approval`, `test_withdrawal_against_expiry_and_departure` | base |
| AC-13 | retrait `test_sources_after_a_withdrawal_and_a_deletion` | API |
| AC-14 | gestion `test_administrators_see_five_facts_and_manage`, `test_member_cannot_administer` | API |
| AC-15 | gestion `test_new_owner_takes_over`, `test_owner_of_fifty_can_be_designated` | API |
| AC-16 | départs `test_received_workflow_survives_its_owner` (trois cas) ; gestion `test_former_orphans_have_no_owner` | API |
| AC-17 | départs `test_return_gives_back_what_nobody_took` | API |
| AC-18 | isolation `test_new_tables_leak` (trois tables), `test_workflow_rows_stay_in_their_organization`, `test_runs_stay_with_their_person` ; rôles `test_expiry_role_reads_no_text`, `test_end_workflow_runs_tells_no_text` | base |
| AC-19 | journaux `test_sharing_is_logged_without_content` | API |
| AC-20 | coupures `test_cut_run_ends_once` (quatre suites, au travail et déjà arrêtée), `test_live_run_is_never_touched` ; concurrence `test_worker_and_return_end_a_cut_run_once` ; migrations `test_0016_downgrade_and_upgrade` | API, base |
| AC-21 | coupures `test_unreadable_approval_is_still_an_approval` ; `WorkflowRun.test.tsx` (flux coupé, relecture) | API, UI |

**Tests existants dont l'attente change**, parce que la règle change. À citer au Journal, jamais assouplis en silence :

- `test_isolation.py::test_workflow_rows_stay_with_their_person`, et `owner_only` sur `workflows` et `workflow_knowledge_bases` : remplacés par les deux tests d'AC-18 ;
- `test_db_roles.py::test_expiry_role_reads_no_text` : la suppression d'exécutions devient permise à `forge_expiry` ;
- `test_workflow_rights.py::test_every_query_names_the_person` : garde l'organisation, et la décision passe par `workflow_actions` ;
- `test_workflow_approval.py::test_deleted_workflow_gives_the_rest_back` : plus de `run_id`, raison `access_lost` ;
- `AdminAgentsPanel.test.tsx` : liste des requêtes.

**Gardes à voir rouges** : accès relu hors du verrou ; `p_kept` oublié ; exécution encore lisible après un retrait ; consigne dans la liste ; ancien nom d'un propriétaire parti ; seconde entrée écrite ; marge du worker retirée.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Élargir la lecture de `workflows` expose les consignes à une requête mal écrite | Décision dans une seule fonction, une requête et un schéma par lecteur, mots repères cherchés dans toutes les réponses |
| Fonction qui touche les exécutions des autres | Organisation active seulement ; ne rend aucun texte ; les routes ne transmettent rien ; testée sous l'identité de chaque rôle |
| Interblocage entre retrait, départ, worker et accord | Un seul ordre ; test avec tout en même temps, observé dans PostgreSQL |
| Le refus `answers_too_long` dépend aussi de la taille des consignes : en essayant des réponses très longues, une personne qui a reçu le workflow peut en estimer la **longueur**, jamais le texte | Limite acceptée (revue du 2026-12-25). Le refus ne donne aucun nombre |
| Compte de dépenses abîmé d'une personne : le retrait qui doit lui rendre son budget échoue et s'annule | Même limite qu'un départ en 018. Rien n'est à moitié fait ; l'erreur est journalisée. L'attente finit dans les 24 heures |
| Worker arrêté : fins retardées, lignes détachées gardées | Comme en 018 ; la personne qui revient termine ses propres exécutions. Écrit dans `architecture.md` |
| Changement de `SharingSection` et de la gestion : régression sur les agents | Leurs tests restent, sans changer d'attente, sauf la liste des requêtes |

## Découpage prévu : 23 tâches

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Terminer la 018 | migration `0016` ; services et retour de la personne ; worker ; FR-22 | 4 |
| 2. Contrat et droits | schémas et `api.ts` ; `authz` et module commun ; migration `0017` ; services adaptés, empreinte | 4 |
| 3. Partager et lancer | routes de partage ; lancement d'un workflow reçu ; fin des exécutions ; concurrence | 4 |
| 4. Gérer | vue et suppression ; désignation ; départ et retour | 3 |
| 5. Preuves | portées et confidentialité ; injection et journaux | 2 |
| 6. Interface | partage dans l'éditeur ; workflows reçus et messages ; gestion ; journal d'audit | 4 |
| 7. Clôture | documentation ; `check.ps1` complet et parcours dans un navigateur | 2 |

La spec 018 prévoyait 6 à 8 tâches pour le partage. L'écart vient des corrections de la 018, de la fin des exécutions des autres personnes et du retour (C4). La phase 1 peut être fusionnée seule.

## Écarts avec la spec et le code

| N° | Constat | Traitement |
|---|---|---|
| E1 | L'empreinte de lancement contient une trace des consignes et du texte à chercher | P6 |
| E2 | La revue proposait de lire `created_at` pour les exécutions arrêtées. Cette règle peut dépasser un jour, donc l'heure promise | P5 : l'heure limite est gardée, `created_at` n'est pas lu |
| E3 | `docs/backend/base-de-donnees.md` exige de contrôler le nombre de lignes modifiées ; `_workflow_at_work` ne le fait pas | Corrigé en phase 1 |
| E4 | FR-9 : « rien n'indique au propriétaire qui a lancé ». S'il est aussi administrateur, le journal d'audit le montre déjà, depuis la 009 et la 018 | Point 1 à valider |
| E5 | AC-14 : « refusées et journalisées ». Un Membre sans accès au workflow visé doit recevoir 404 (FR-6) | Ce refus va au journal de la plateforme, comme pour un agent. Les 403 vont au journal de l'organisation |
| E6 | FR-13 ne parle pas d'une base débranchée après le résultat | Comme en 018 : ses sources ne s'ouvrent plus |
| E7 | Supprimer son propre workflow donne aussi la raison `access_lost` à ses exécutions, classées « refusé » au journal | Une seule règle pour toutes les causes |

## ADR créés

Aucun nouveau. Amendement accepté de l'ADR-0016 : fin des exécutions coupées, fonction de fin des exécutions d'autres personnes, droits de `forge_expiry`.

## Points validés par l'utilisateur (2026-12-25)

Les quatre recommandations sont acceptées.

| N° | Point | Recommandation |
|---|---|---|
| 1 | Un propriétaire de workflow qui est aussi administrateur voit dans le journal d'audit qui a lancé, comme pour les agents (E4) | **Accepter.** Ce journal est réservé aux administrateurs et ne contient aucun texte. Le cacher les priverait du suivi des usages demandé par la 018 (FR-35) |
| 2 | Après une suppression, une exécution encore au travail garde une ligne invisible jusqu'à sa fin : quelques minutes, une heure au plus si le serveur s'est arrêté et que le worker tourne (P4) | **Accepter.** Sans elle, sa fin peut manquer au journal. Elle n'est lisible par aucun écran, puis elle est effacée |
| 3 | Amendement de l'ADR-0016 : une dixième fonction protégée et le droit, pour `forge_expiry`, de supprimer des exécutions | **Accepter.** Ce rôle ne peut pas se connecter et ne lit toujours aucun texte |
| 4 | Le message unique de FR-12 : « Cette exécution s'est arrêtée avant la fin. Aucun texte n'est gardé, et ce qui n'a pas été dépensé vous est rendu. » | **Accepter.** Il convient à toutes les causes et ne dit pas laquelle. Seule limite : si le serveur s'est aussi arrêté pendant l'étape, la réserve reste comptée (FR-21) |
