# Revue : spec 019 — Workflows « Exemple » prêts à copier

Date : 2026-12-25 · Code relu : `origin/main` (`631e0dd`) → `654cbe8` · **Verdict : APPROUVÉ**. Aucun problème bloquant ni important, 4 mineurs, 4 remarques.

**À savoir avant de fusionner** : la qualité des textes avec un vrai modèle **n'est pas mesurée** (voir plus bas). L'utilisateur l'a accepté le 2026-12-25 (Q5 modifiée).

**Dernier `check.ps1` complet** : vert, sur `13e8bb7` (chiffres du Journal, T009, non rejoués ici). Serveur : 5 236 tests, 55 ignorés. Interface : 1 022 tests. ruff, mypy, lint et typecheck verts. Depuis, seuls `spec.md` (le statut) et `tasks.md` ont changé. Un test lit `spec.md`, mais ses tableaux d'exemples sont identiques. `origin/main` est inclus dans la branche.

## Ce qui a été vérifié, et comment

- **Par exécution** : `WorkflowExamples.test.tsx` (2 tests), `WorkflowEditor.test.tsx` (34) et `AgentsPanel.test.tsx` (50), un fichier à la fois, verts.
- **Par lecture** : tout le code et tous les tests de la branche, les aides de la 018 qu'ils utilisent, les tests existants cités par le plan, la documentation, les quatre fichiers de résultats des essais payants.
- **Non rejoué** : les tests du serveur (consigne de cette revue : aucune base ouverte), le parcours dans un navigateur, les gardes « vues rouges ». Pour ces trois points, seul le Journal fait foi.

## Ce qui n'est pas mesuré

| Exemple | Avec un vrai modèle (Gemini 3.8 Flash) |
|---|---|
| Comparer des contrats | Un résultat **incomplet** : un contrat lu sur trois |
| Résumer les nouveautés | Aucun texte : panne du fournisseur |
| Préparer une réponse à un client | Un texte complet, avec l'**ancienne** consigne : un titre et des listes, pas la forme d'une lettre. La nouvelle consigne n'a jamais été essayée |
| Rédiger une fiche pratique | Aucun texte : panne du fournisseur |
| Préparer une réunion | Jamais lancé |

Les tests prouvent donc que les cinq exemples s'enregistrent, se lancent, se terminent et restent sous leur coût maximal avec un **faux** modèle. Ils ne disent rien de l'utilité des textes. Pouvoir choisir un autre modèle ne mesure pas non plus cette qualité. Dépense comptée : 0,077 $. Contraste non mesuré, lecteur d'écran réel non essayé.

## Critères d'acceptation

Fichiers : **contrôle** = `backend/tests/test_workflow_examples.py` ; **api** = `backend/tests/api/test_workflow_examples.py` ; **choix** = `WorkflowExamples.test.tsx` ; **éditeur** = `WorkflowEditor.test.tsx` ; **agents** = `AgentsPanel.test.tsx`.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | choix : « montre cinq exemples… » ; agents : « un Propriétaire, un Admin et un Membre… » ; `App.test.tsx` : « management tabs follow permissions [guest] » ; `test_workflows.py::test_guest_is_refused_and_logged` | couvert | « Payant » est comparé étape par étape. Un Invité n'a pas l'onglet Agents, et le serveur le refuse. Gina (Globex) n'est pas testée : remarque 1 |
| AC-2 | agents : « partir de zéro ouvre l'éditeur vide » | couvert | Champs vides, deux étapes de la 018, statut « Privé », pas de phrase d'exemple |
| AC-3 | éditeur : « chaque exemple s'enregistre après le seul choix d'une base » ; api `::test_each_example_is_created_as_it_is` | couvert | Corps envoyé comparé en entier au vrai JSON, puis relu par l'API. Les deux moitiés utilisent le même fichier |
| AC-4 | agents : « regarder, choisir et quitter… » ; éditeur : « non modifié… » | couvert | La liste exacte des requêtes ne contient que trois lectures : ni création, ni modèle, ni lancement |
| AC-5 | éditeur : « sans base, ou au nombre maximal… » | couvert | Saisie comparée avant et après les deux refus. La limite du serveur est prouvée par la 018 |
| AC-6 | api `::test_copies_are_independent` | couvert | Ligne en base et réponse de Carole comparées après la modification, puis après la suppression |
| AC-7 | api `::test_copy_outlives_its_example` | couvert | Une copie dont les textes ne sont plus ceux d'aucun exemple s'ouvre, se modifie et se lance. `backend/app` ne contient aucun de ces textes |
| AC-8 | contrôle `::test_each_example_is_valid`, `::test_nothing_but_texts_and_settings`, `::test_a_broken_example_is_refused` | couvert | Vrais schémas et vraie règle d'enchaînement. Cinq exemples faux sont refusés, chacun pour la bonne raison |
| AC-9 | api `::test_example_gives_no_right` | couvert | Trois réponses identiques (« RH », Globex, inexistante), seules ou avec une base lisible ; rien n'est créé |
| AC-10 | api `::test_greediest_model_stays_under_the_maximum` | couvert | Coût facturé égal au coût compté, sous le maximum annoncé. Remarque 2 |
| AC-11 | choix : « aucun bouton ne modifie un exemple » ; `test_surface.py::test_evaluation_stays_out_of_the_platform` | couvert | Liste exacte des boutons, aucun champ ; liste des routes figée. La gestion de l'organisation n'est pas touchée |
| AC-12 | api `::test_texts_reach_the_model_in_the_usual_zone` | couvert | Consigne échappée, une seule fois, dans sa zone, jamais dans le message système. Le message de validation ne part pas au modèle |
| AC-13 | agents : « choisir, revenir et rechoisir au clavier… » ; parcours à 360 px (Journal, T009) | couvert | Clavier et focus du titre automatisés. Le téléphone est vérifié à la main, comme le prévoit le plan |

## Points demandés

- **Droits** : un exemple n'accorde rien. Aucun fichier sous `backend/app/` n'a changé, donc aucune route, table ni permission nouvelle. Le champ `example` inventé est refusé (422).
- **Journaux** : aucun contenu. `workflow.created` ne porte que deux nombres, comparés exactement, et ne dit pas qu'une copie vient d'un exemple (H5). Un échec de l'essai est noté par son nom, jamais par le message du fournisseur, et c'est testé.
- **Clavier** : boutons ordinaires, focus au titre à chaque écran, nom complet de chaque bouton pour un lecteur d'écran, « Payant » écrit en toutes lettres.
- **Spec et `examples.json`** : identiques. Le test lit les tableaux de `spec.md` et compare tout : noms, buts, bases conseillées, étapes, questions, réglages. La nouvelle consigne de la lettre est la même des deux côtés.
- **`tasks.md`** : 9 cases sur 9. T007 est cochée comme « close sans essai complet », ce qui est dit clairement. Chaque test nommé existe, et chaque garde nommée est au Journal.

## Constitution

Aucun écart. Aucun vrai modèle hors de `tests/live/`, qui exige deux variables et l'accord de l'utilisateur. Aucun secret, aucune dépendance nouvelle, `api.ts` inchangé.

## Problèmes

**Bloquants** : aucun. **Importants** : aucun.

**Mineurs** (documentation seulement)

1. `specs/019-modeles-de-workflows/plan.md:119` : la plus longue consigne est notée 163 caractères. Depuis la nouvelle consigne de la lettre, c'est 267 (limite : 4 000).
2. `plan.md:157-160` : « Essai réel » ne dit pas que l'exemple le moins cher part en premier, ni que le premier résultat incomplet arrête tout. Le code (`backend/tests/live/workflow_trial.py:197-208`) et le Journal le disent.
3. `docs/backend/tests.md:50` et `docs/backend/structure.md:122` : aucun des nouveaux fichiers de tests du serveur n'y figure, alors que T008 demande que « chaque fichier nouveau y figure ».
4. `docs/frontend/regles.md:30` : « rien n'est envoyé avant « Créer » ». « Essayer » enregistre aussi (FR-8).

## Remarques

1. AC-1 cite Gina, de Globex. Les tests ne montrent les exemples que dans Acme. Le risque est très faible : l'écran ne reçoit aucune organisation.
2. AC-10 ne vérifie pas combien de documents ont été lus, contrairement au test équivalent de la 018. Si la recherche en trouvait moins que prévu, le test resterait vert en étant moins exigeant.
3. `backend/tests/test_workflow_examples.py:173` : un nom de modèle en plusieurs mots n'est jamais reconnu, car le texte est comparé mot à mot. Les marques courantes (« gemini », « claude »…) le sont, et la comparaison avec la spec protège déjà les textes.
4. Les résultats des deux essais sont rangés dans `essai-1/` et `essai-2/`. Un nouvel essai rejouerait donc les cinq exemples, 8,14 $ au plus, en plus des 0,077 $ déjà comptés. Il faut un nouvel accord.

## Recommandations

1. À la clôture : passer `spec.md` en `status: done`, et la ligne 505 de `docs/architecture.md` de « revue à faire » à « fait », **en gardant** « qualité des textes avec un vrai modèle non mesurée ». La revue n'a modifié que ce fichier.
2. Corriger les quatre points mineurs dans le même commit. Ce sont des documents : `check.ps1` n'est pas à relancer, sauf si les tableaux d'exemples de `spec.md` changent.
3. Au premier usage réel, regarder d'abord « Préparer une réponse à un client » (consigne jamais essayée) et « Comparer des contrats » (essai incomplet).
