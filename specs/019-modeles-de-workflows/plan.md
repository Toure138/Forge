# Plan technique de la spec 019 — Workflows « Exemple » prêts à copier

**État** : validé par l'utilisateur le 2026-12-25, limite de FR-3 comprise. [Spec 019](spec.md) · base : code de la 020 (`e75aa54`)

## Résumé de l'approche

Les cinq exemples sont **un fichier JSON de l'interface**. Un test du backend le contrôle avec les vrais schémas Pydantic : un exemple invalide rend `check.ps1` rouge.
Un écran de choix s'ajoute après « Créer », puis « Workflow ». Choisir un exemple ouvre l'éditeur actuel, prérempli.
L'enregistrement passe par `POST /workflows`, sans changement : la copie est un workflow ordinaire, et le serveur ignore qu'elle vient d'un exemple.
Aucune modification sous `backend/app/` : ni route, ni table, ni permission, ni action d'audit.
Avant la clôture, un essai avec un vrai modèle, lancé seulement après un nouvel accord de l'utilisateur.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q5 décidées. |
| II. TDD | ✅ | Test d'abord ; gardes nommées dans `tasks.md`. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`. L'essai réel est un test `live`, hors de `check.ps1`. |
| IV. Agents déterministes | ✅ | Graphe, blocs et prompts non modifiés. |
| V. Un seul chemin vers le modèle | ✅ | Rien ne change. L'essai passe par l'API et la fabrique de production. |
| VI. Contrat API | ✅ | Contrat inchangé. Le JSON est contrôlé par `WorkflowInput`, source de vérité. |
| VII. Simplicité | ✅ | Un fichier de données et un écran. Aucune dépendance. |
| VIII. Observabilité | ✅ | Journaux de la 018 ; rien ne dit qu'une copie vient d'un exemple (H5). |
| IX. Sécurité | ✅ | Textes publics, sans secret. La création reste validée par le serveur. |
| X. Isolation des organisations | ✅ | Aucune table, aucune donnée d'organisation. |
| XI. Aucune élévation de privilèges | ✅ | Un exemple ne porte ni base ni droit. |
| XII. Documents = données | ✅ | Les consignes copiées restent échappées dans leur zone. |

## Conception de l'agent

N/A : même graphe, mêmes prompts, aucun appel de plus.

## Choix

### P1. Les exemples vivent dans l'interface, contrôlés par le backend

Fichier `frontend/src/features/workflows/examples.json` : une liste d'objets `id`, `name`, `description` (le but), `suited_base` (genre de base), `steps`. Les étapes ont la forme exacte du contrat (`WorkflowStep`).

| Option écartée | Pourquoi non |
|---|---|
| Liste Python et route `GET /workflows/examples` | Une route, un schéma, des inventaires, un état de chargement et un état d'erreur, pour cinq textes fixes et publics. Et les tests de l'interface utiliseraient une **copie** des exemples : rien ne prouverait que les vrais s'enregistrent depuis le vrai éditeur (FR-6) |
| Constante TypeScript | Le backend ne pourrait pas la contrôler avec Pydantic (FR-15) |
| Table en base | Migration, RLS et droits pour des données que personne ne modifie (FR-13) |

Ce que ce choix donne pour chaque exigence :

| Exigence | Comment |
|---|---|
| FR-15 | `tests/test_workflow_examples.py` passe chaque exemple dans `WorkflowInput` et `broken_rule`. Rouge, il bloque `check.ps1`, donc la fusion |
| FR-3 | L'écran n'est atteint qu'avec `workflows:use`. **Limite** : c'est un masquage. Les textes sont dans le code livré au navigateur, donc lisibles par une personne qui l'inspecte, Invité compris. Ils sont publics et sans donnée ; la création, elle, est refusée par le serveur |
| FR-11 | Contrôle strict : un champ en trop (base, modèle) est refusé ; aucun identifiant, adresse ni nom de modèle d'IA dans les textes |
| FR-13 | Aucune route ne les lit ni ne les écrit |

Le JSON importé n'a pas le type exact (`block` y est un `string`). `examples.ts` le convertit une seule fois, par `as WorkflowExample[]`. Le contrôle Pydantic justifie cette conversion.

### P2. L'éditeur part d'une référence déjà remplie

`WorkflowEditor` reçoit un `example` facultatif, utilisé seulement sans `workflowId`. Le brouillon est construit depuis l'exemple, et la référence de comparaison est calculée **sur ce brouillon**, comme aujourd'hui. « Modifié » est donc faux à l'ouverture, sans règle nouvelle (FR-8). « Créer » est déjà actif pour un workflow jamais enregistré.

- Bases : liste vide. Modèle : `null`, « Celui de l'organisation » (FR-5).
- Sous l'en-tête, tant que rien n'est enregistré : « Choisissez vos bases, puis adaptez les étapes si vous le souhaitez. »
- Statut : « Pas encore enregistré ». L'actuel « Privé » ferait croire que la copie existe déjà. Depuis zéro, rien ne change.

**Retour.** Tant que rien n'est enregistré, le bouton de retour ramène aux exemples (« Retour aux exemples »). Sans modification, tout de suite. Après une modification, la question habituelle s'affiche ; si la personne quitte, sa saisie est perdue. Une fois enregistré, il ramène aux agents, comme aujourd'hui.

| Option écartée | Pourquoi non |
|---|---|
| Garder la saisie de chaque exemple | Un état de plus, et une personne retrouverait un exemple modifié sans le savoir |
| Toujours revenir à la liste des agents | Trois clics pour comparer deux exemples |
| Enregistrer un brouillon dès le choix | Contraire à FR-4 et FR-8 |

### P3. Un écran de choix, tout visible

`WorkflowExamples`, dans le cadre actuel (`WorkflowFrame`), une seule colonne :

1. Titre « Créer un workflow », qui reçoit le focus.
2. « Partir de zéro », en premier.
3. « Exemples », avec : « Choisir un exemple est gratuit et n'enregistre rien. Une étape payante utilise un modèle d'IA : le coût maximal s'affichera avant le lancement. »
4. Cinq blocs. Chacun montre le nom, le but, la base qui convient, les étapes (`StepList`), les questions (« facultative » si besoin), puis « Utiliser cet exemple : Comparer des contrats ».

`StepList` reçoit une option qui écrit « Payant » à côté de Lire et de Rédiger : un mot, pas seulement une couleur, et aucun montant (Q4). Le lancement et la fiche ne changent pas.

Au clavier, sept boutons en tout, retour compris. Les titres permettent de passer d'un exemple à l'autre avec un lecteur d'écran.

| Option écartée | Pourquoi non |
|---|---|
| Détails repliés | Les étapes payantes seraient cachées avant le choix, contre FR-2 |
| Liste et fiche à droite | Deux panneaux à gérer au clavier et au téléphone, pour cinq éléments |

Au téléphone, l'écran est long. C'est accepté pour cinq exemples, et vérifié à 360 px.

### P4. L'essai réel est un test `live`, sous double accord

Voir « Essai réel ». Écarté : l'outil de campagnes de la 005. Il est lié à son jeu de questions, à ses niveaux et à sa notation ; l'étendre coûterait plus que l'essai.

## Contrat API

Aucune route, aucun schéma, aucun événement SSE nouveau ou modifié. `api.ts` ne change pas.

## Applicabilité vérifiée

| Point | Résultat |
|---|---|
| Tables, migrations, droits des rôles Postgres | Rien à ajouter. `forge_app` crée déjà des workflows ; `forge_worker` et `forge_expiry` ne sont pas concernés |
| Inventaires de routes (`test_route_protection`, matrice, `test_cross_org_ids`, `test_surface`) | Inchangés : c'est aussi la preuve de FR-13 |
| Permissions | `workflows:use` suffit |
| Codes d'erreur | `too_many_workflows`, `knowledge_base_not_found` et `invalid_workflow` existent, avec leurs messages |
| Actions d'audit | `workflow.created` existe ; aucun ajout |
| Listes fermées | Cinq blocs, durées 7, 30 et 90 jours : respectées |

**Les cinq exemples passent les validations actuelles.** Contrôle fait le 2026-12-25 avec `WorkflowInput`, `broken_rule` et `maximum_micros`, sans base ni réseau. Les étapes ressortent identiques.

| Borne | Limite | Plus grande valeur |
|---|---|---|
| Nom du workflow | 80 | 32 |
| Description | 300 | 62 |
| Nom d'étape | 80 | 28 |
| Consigne | 4 000 | 267 |
| Questions | 5 | 2 |
| Documents | 20 | 20 |

Les 20 montants du tableau de la spec sont confirmés. Total pour Gemini 3.8 Flash : 2,070 + 2,742 + 1,062 + 0,531 + 1,734 = **8,139 $**.

## Frontend

`WorkflowScreen` gagne une vue `choose`. « Créer », puis « Workflow » ouvre cette vue au lieu de l'éditeur vide.

| Situation | Ce qui se passe |
|---|---|
| Choix d'un exemple | Éditeur prérempli ; son titre, le nom de l'exemple, prend le focus et est donc lu |
| « Partir de zéro » | Éditeur de la 018 |
| Aucune base lisible | Message actuel du choix des bases |
| Refus du serveur | Message à sa place, saisie intacte (018) |
| Chargement, erreur, liste vide | N/A : les exemples sont dans l'application |

## Données et persistance

N/A.

## Essai réel (Q5)

| Question | Réponse |
|---|---|
| Qui le lance | L'agent, **après un message de l'utilisateur donné juste avant**. Il montre d'abord : cinq lancements, Gemini 3.8 Flash, textes envoyés à Google, 1 $ environ estimé, 8,14 $ au maximum |
| Avec quoi | `tests/live/test_workflow_examples_live.py`, par la vraie API |
| Double accord technique | `RUN_LIVE=1` **et** `RUN_EXAMPLES_TRIAL=1`. Un `pytest -m live` ordinaire ne le lance donc jamais |
| Base de données | `forge_test`, vidée par les tests. Jamais `forge` |
| Documents | 14 textes fictifs courts, écrits pour l'essai : 2 à 4 par exemple. L'un des contrats ne dit rien d'un point demandé, pour voir « non trouvé » |
| Recherche | `FakeEmbedder` : il y a si peu de documents qu'ils sont tous trouvés. L'essai juge les **consignes**, pas la recherche. Aucun modèle local, donc peu de mémoire |
| Validations | Approuvées telles quelles |
| Résultats | `data/workflow-examples/<id>.md`, non versionné. Issue, durée, nombre d'appels et coût vont au Journal de `tasks.md` |
| Contrôles automatiques | Exécution terminée, réponse avec au moins une source, coût compté sous le maximum annoncé |
| Jugement | L'utilisateur lit les cinq textes : utile, bonne forme, faits exacts ? « Bon » ou « à corriger » |

**Plafond.** Trois protections :

1. `test_trial_stays_under_the_agreed_cap` recalcule le total avec le vrai catalogue, sans rien payer. Au-delà de 8,14 $, il est rouge et l'essai est refusé.
2. Les cinq lancements ont lieu dans un seul test, avec le même compte. Sa limite de dépense vaut la somme des maximums à jouer : le serveur refuse lui-même tout appel au-delà.
3. Le fichier d'un exemple est créé **avant** son lancement. S'il existe, l'exemple n'est pas rejoué, même après une panne. Aucune relance automatique.

Depuis le premier essai, le moins cher part le premier, et le premier résultat incomplet arrête tout.

Si un texte est à corriger, la spec et le JSON changent, puis **un nouvel accord** est demandé pour rejouer ce seul exemple, dans la limite de son maximum.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `frontend/src/features/workflows/examples.json` | créer | Les cinq exemples (P1) |
| `frontend/src/features/workflows/examples.ts` | créer | Type `WorkflowExample` et conversion |
| `frontend/src/features/workflows/WorkflowExamples.tsx`, `.test.tsx` | créer | Écran de choix (P3) |
| `frontend/src/features/workflows/StepList.tsx` | modifier | Mention « Payant », en option |
| `frontend/src/lib/workflows.ts` | modifier | Blocs payants |
| `frontend/src/features/workflows/workflowDraft.ts` | modifier | Brouillon depuis un exemple ; partie commune avec `draftOf` |
| `frontend/src/features/workflows/WorkflowEditor.tsx`, `WorkflowFrame.tsx` | modifier | Préremplissage, phrase, statut, libellé du retour |
| `frontend/src/features/workflows/WorkflowScreen.tsx`, `features/agents/AgentsPanel.tsx` | modifier | Vue `choose` |
| `WorkflowEditor.test.tsx`, `AgentsPanel.test.tsx` | modifier | Nouveaux cas, et une attente changée |
| `backend/tests/test_workflow_examples.py` | créer | Contrôle Pydantic, plafond de l'essai |
| `backend/tests/api/test_workflow_examples.py` | créer | Copie, droits, coût, zone |
| `backend/tests/run_parts.py` | modifier | `SECURITY` |
| `backend/tests/live/workflow_trial.py`, `test_workflow_examples_live.py`, `tests/test_workflow_trial.py` | créer | Essai, et sa répétition gratuite |
| `docs/architecture.md`, `docs/commandes.md`, `docs/frontend/{structure,regles}.md` | modifier | Documentation |

**Attente changée** : `AgentsPanel.test.tsx`, « « Créer » propose un agent simple ou un workflow, au clavier ». « Workflow » ouvre maintenant « Créer un workflow », et non plus l'éditeur.

## Stratégie de test

Abréviations : **contrôle** = `tests/test_workflow_examples.py` ; **api** = `tests/api/test_workflow_examples.py` ; **choix** = `WorkflowExamples.test.tsx`. Les tests de l'interface utilisent le vrai `examples.json`.

| Critère | Test | Type |
|---|---|---|
| AC-1 | choix : « montre cinq exemples, leurs questions et leurs étapes payantes » ; `AgentsPanel.test.tsx` : « un Propriétaire, un Admin et un Membre voient les mêmes exemples » ; existants : `App.test.tsx` (onglets d'un Invité), `test_workflows.py::test_guest_is_refused_and_logged` | UI, API |
| AC-2 | `AgentsPanel.test.tsx` : « partir de zéro ouvre l'éditeur vide » | UI |
| AC-3 | `WorkflowEditor.test.tsx` : « chaque exemple s'enregistre après le seul choix d'une base » ; api`::test_each_example_is_created_as_it_is` | UI, API |
| AC-4 | `AgentsPanel.test.tsx` : « regarder, choisir et quitter n'envoie rien et ne demande rien ; modifié, il demande » | UI |
| AC-5 | `WorkflowEditor.test.tsx` : « sans base, ou au nombre maximal : refus, exemple intact » | UI |
| AC-6 | api`::test_copies_are_independent` | API |
| AC-7 | api`::test_copy_outlives_its_example` : un texte qui n'est plus celui d'aucun exemple s'ouvre, se modifie et se lance ; `backend/app` ne lit jamais le fichier | API |
| AC-8 | contrôle`::test_each_example_is_valid`, `::test_nothing_but_texts_and_settings`, `::test_a_broken_example_is_refused` | unit |
| AC-9 | api`::test_example_gives_no_right` : « RH », Globex et base inexistante ; champ `example` et sixième bloc inventés | API |
| AC-10 | api`::test_greediest_model_stays_under_the_maximum` (cinq exemples) | API |
| AC-11 | choix : « aucun bouton ne modifie un exemple » ; existant : `test_surface.py::test_evaluation_stays_out_of_the_platform` (routes figées) | UI, unit |
| AC-12 | api`::test_texts_reach_the_model_in_the_usual_zone` | API |
| AC-13 | `AgentsPanel.test.tsx` : « choisir, revenir et rechoisir au clavier ; le titre prend le focus » ; parcours à 360 px dans un navigateur (T009) | UI, manuel |
| Q5 | contrôle`::test_trial_stays_under_the_agreed_cap` ; `test_workflow_trial.py::test_trial_is_capped_and_never_paid_twice` | unit, API |

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Les textes marchent avec un faux modèle mais donnent un mauvais résultat | Essai réel, jugé par l'utilisateur. Il est petit : cinq lancements ne prouvent pas une qualité générale |
| Le JSON change sans que les tests du backend soient lancés | `check.ps1` complet avant toute fusion |
| `POST /workflows` évolue et rend un exemple invalide | Même contrôle, rouge aussitôt |
| Une personne prend la description pour une promesse (« depuis 30 jours ») après avoir changé la durée | Accepté : la description fait partie de sa copie, elle peut la modifier |
| La 021 (décrire son besoin) voudra aussi un éditeur prérempli | Elle pourra réutiliser le préremplissage de P2. Rien n'est écrit d'avance pour elle |

## ADR créés

Aucun : ni dépendance, ni persistance, ni protocole nouveau.
