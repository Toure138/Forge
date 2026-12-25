# Tâches de la spec 019 — Workflows « Exemple » prêts à copier

**État** : validé le 2026-12-25, 9 tâches en 3 phases. [Spec](spec.md) · [Plan](plan.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push, rien de plus. `check.ps1` complet : une seule fois, en T009.
- **Garde** : mutation temporaire qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Seules les gardes nommées ici sont exigées.
- Jamais deux `pytest` en même temps. `[P]` : aucun fichier commun avec les tâches en cours.
- Aucune modification sous `backend/app/` ni dans `api.ts`. Si l'une semble nécessaire, s'arrêter : le plan est faux.
- Aucun appel payant avant l'accord demandé en T007.
- **Branche** : `feat/019-modeles-de-workflows`, créée depuis la branche de la 020, avant sa fusion (demande de l'utilisateur du 2026-12-25) ; mise à jour avec `main` dès cette fusion.

## Phase 1 — Les exemples et leurs preuves

- [x] **T001** `backend` — Les cinq exemples et leur contrôle.
  - **Tests** — `tests/test_workflow_examples.py::test_each_example_is_valid` (textes de la spec, étapes rendues identiques), `::test_nothing_but_texts_and_settings`, `::test_a_broken_example_is_refused` (étape déplacée, sixième bloc, base ajoutée), `::test_trial_stays_under_the_agreed_cap`.
  - **Fichiers** — `frontend/src/features/workflows/examples.json`, `examples.ts` ; `backend/tests/test_workflow_examples.py` (lit le JSON pour tous les tests du backend).
  - **Garde** — « Faire valider » mis en dernier dans un exemple du vrai fichier.
  - **Dépend de** : rien. **FR-11, FR-15. AC-8.**
- [x] **T002** `backend` — Une copie est un workflow ordinaire.
  - **Tests** — `tests/api/test_workflow_examples.py::test_each_example_is_created_as_it_is`, `::test_copies_are_independent`, `::test_copy_outlives_its_example`, `::test_example_gives_no_right`, `::test_greediest_model_stays_under_the_maximum`, `::test_texts_reach_the_model_in_the_usual_zone`.
  - **Fichiers** — ce fichier ; `tests/run_parts.py` (`SECURITY`). Modèle qui consomme le plus : `Greedy`, de `test_workflow_cost.py`.
  - **Garde** — ces tests passent dès l'écriture, car le serveur ne change pas. Voir rouges : base non lisible acceptée à la création ; consigne non échappée.
  - **Dépend de T001. FR-6, FR-9, FR-10, FR-12, FR-14. AC-3, AC-6, AC-7, AC-9, AC-10, AC-12.**

**Fin de phase 1** — commit et push.

## Phase 2 — L'interface

- [x] **T003** `[P]` `frontend` — L'éditeur prérempli.
  - **Tests** — `WorkflowEditor.test.tsx` : « chaque exemple s'enregistre après le seul choix d'une base » (corps envoyé : exactement les étapes du JSON, modèle `null`) ; « sans base, ou au nombre maximal : refus, exemple intact » ; « non modifié : le retour ne demande rien ; modifié, il demande ».
  - **Fichiers** — `workflowDraft.ts`, `WorkflowEditor.tsx`, `WorkflowFrame.tsx` (libellé du retour).
  - **Garde** — référence de comparaison calculée sur un brouillon vide.
  - **Dépend de T001. FR-5, FR-6, FR-7, FR-8. AC-3, AC-4, AC-5.**
- [x] **T004** `[P]` `frontend` — L'écran de choix.
  - **Tests** — `WorkflowExamples.test.tsx` : « montre cinq exemples, leurs questions et leurs étapes payantes » (sans montant) ; « aucun bouton ne modifie un exemple » (liste exacte des boutons).
  - **Fichiers** — `WorkflowExamples.tsx`, `StepList.tsx`, `lib/workflows.ts`.
  - **Garde** — « Payant » retiré de Rédiger.
  - **Dépend de T001. En parallèle de T002 et T003. FR-2, FR-13. AC-1, AC-11.**
- [x] **T005** `frontend` — De « Créer » à l'éditeur, et retour.
  - **Tests** — `AgentsPanel.test.tsx` : « un Propriétaire, un Admin et un Membre voient les mêmes exemples » ; « partir de zéro ouvre l'éditeur vide » ; « regarder, choisir et quitter n'envoie rien et ne demande rien ; modifié, il demande » ; « choisir, revenir et rechoisir au clavier ; le titre prend le focus ».
  - **Fichiers** — `WorkflowScreen.tsx`, `AgentsPanel.tsx`.
  - **Attente changée** — « « Créer » propose un agent simple ou un workflow, au clavier » : « Workflow » ouvre « Créer un workflow ».
  - **Garde** — retour aux exemples sans question après une modification.
  - **Dépend de T003, T004. FR-1, FR-3, FR-4, FR-8. AC-1, AC-2, AC-4, AC-13.**

**Fin de phase 2** — commit et push.

## Phase 3 — Essai réel et clôture

- [x] **T006** `backend` — L'essai, écrit et répété sans rien payer.
  - **Tests** — `tests/test_workflow_trial.py::test_trial_is_capped_and_never_paid_twice` (faux modèle, dossier temporaire : cinq résultats écrits ; fichier présent, exemple non rejoué ; total au-delà de 8,14 $, aucun appel ; limite du compte posée ; exécution qui échoue notée, sans relance).
  - **Fichiers** — `tests/live/workflow_trial.py` (documents fictifs, déroulé), `tests/live/test_workflow_examples_live.py` (`RUN_LIVE=1` et `RUN_EXAMPLES_TRIAL=1`).
  - **Garde** — fichier de résultat écrit après le lancement au lieu d'avant ; limite du compte retirée.
  - **Dépend de T002. Q5.**
- [x] **T007** `backend` — *Close sans essai complet, par décision de l'utilisateur du 2026-12-25 (Journal).* **Arrêt : accord de l'utilisateur.** Montrer l'annonce : cinq lancements, Gemini 3.8 Flash, textes fictifs envoyés à Google, 1 $ environ estimé, maximums 2,07 + 2,74 + 1,06 + 0,53 + 1,73 = 8,14 $. Attendre son message. Ensuite seulement, lancer l'essai, puis lui montrer les cinq textes.
  - **Test** — `tests/live/test_workflow_examples_live.py::test_each_example_with_a_real_model`. Clé absente : le test est ignoré, donc l'essai n'est **pas** fait ; le dire.
  - **Suite** — un texte « à corriger » : changer la spec et le JSON, relancer T001 à T003, puis demander un nouvel accord pour ce seul exemple. Coût, issue et avis de l'utilisateur au Journal.
  - **Dépend de T005, T006. Q5.**
- [x] **T008** `docs` — `architecture.md` (exemples, feuille de route), `docs/frontend/{structure,regles}.md` (écran, préremplissage, fichier contrôlé par le backend), `docs/commandes.md` (essai et ses deux variables). **Test** — relecture : chaque fichier nouveau y figure. **Dépend de T007. FR-13, FR-15.**
- [x] **T009** `docs` — Clôture : `.\scripts\check.ps1` complet et vert, une fois. Parcours dans un navigateur, base jetable et faux modèle, à 1440 et 360 px, à la souris puis au clavier : choisir, revenir, adapter, créer, essayer. Chaque test nommé existe, chaque garde est au Journal. **Dépend de T008. AC-1 à AC-13.**

## Couverture des critères

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T004, T005 | AC-8 | T001 |
| AC-2 | T005 | AC-9 | T002 |
| AC-3 | T002, T003 | AC-10 | T002 |
| AC-4 | T003, T005 | AC-11 | T004 |
| AC-5 | T003 | AC-12 | T002 |
| AC-6 | T002 | AC-13 | T005 |
| AC-7 | T002 | | |

T009 vérifie en plus tous les critères.

## Journal

### T001, partie serveur (2026-12-25)

- **Fait** : `tests/test_workflow_examples.py` lit `examples.json` et compare chaque exemple, entier, aux tableaux de `spec.md`, qu'il lit aussi : nom, but, base conseillée, étapes, questions, réglages. Aucun écart.
- **Précisions** :
  - changer un texte demande donc de changer la spec et le JSON ensemble, comme le prévoit T007 ;
  - maximums avec les prix du catalogue : 2,070 + 2,742 + 1,062 + 0,531 + 1,734 = 8,139 $. Au-delà de 8,14 $, le test est rouge.
- **Garde vue rouge, puis restaurée** (empreinte identique) : « Faire valider » mis en dernier dans « Comparer des contrats » du vrai fichier.

### T003 (2026-12-25)

- **Fait** : `examples.ts` (type et conversion, prévu en T001) ; l'éditeur s'ouvre rempli, avec sa phrase, le statut « Pas encore enregistré » et « Retour aux exemples » tant que rien n'est enregistré.
- **Précision** : « Retour aux exemples » vaut aussi en partant de zéro, puisqu'on vient du même écran.
- **Rouge puis vert** : 7 tests nouveaux rouges avant le code ; `WorkflowEditor.test.tsx`, 34 verts.
- **Garde** : référence calculée sur un brouillon vide → « non modifié : le retour ne demande rien » rouge. Restaurée, empreinte `44c3a7d5550a`.

### T004 (2026-12-25)

- **Fait** : `WorkflowExamples.tsx`, option `showPaid` de `StepList`, `IS_PAID` dans `lib/workflows.ts`.
- **Précisions** : le bouton affiche « Utiliser cet exemple » ; le nom, écrit juste au-dessus, complète son nom pour un lecteur d'écran. En entier, il dépasserait la largeur d'un téléphone. Un exemple sans question dit « Aucune question au lancement. »
- **Rouge puis vert** : 2 tests rouges sur un écran vide, puis verts.
- **Garde** : « Payant » retiré de Rédiger → « montre cinq exemples… » rouge. Restaurée, empreinte `4229ce3f8a93`. Refaite une fois : la garde de T001 modifiait `examples.json` au même moment.

### T005 (2026-12-25)

- **Fait** : vues `choose` et `create` de `WorkflowScreen` ; « Créer », puis « Workflow » ouvre le choix.
- **Rouge puis vert** : 6 tests nouveaux et l'attente changée rouges avant le code ; `AgentsPanel.test.tsx`, 50 verts.
- **Attente changée** : celle prévue par la tâche, aucune autre.
- **Garde** : retour aux exemples sans question après une modification → « regarder, choisir et quitter… » rouge. Restaurée, empreinte `44c3a7d5550a`.
- **Pas encore vérifié** : l'aspect dans un navigateur, à 360 et 1440 px (T009).

### T002 (2026-12-25)

- **Fait** : `tests/api/test_workflow_examples.py`, 22 cas verts, ajouté à `SECURITY`. Le serveur n'a pas changé.
- **Gardes vues rouges, puis restaurées** (empreinte identique) : base non lisible acceptée à la création → `test_example_gives_no_right` ; consigne non échappée → `test_texts_reach_the_model_in_the_usual_zone`.

### T006 (2026-12-25)

- **Fait** : l'essai (`tests/live/workflow_trial.py`) et sa répétition gratuite avec un faux modèle, 2 tests verts. **Aucun vrai modèle n'a été appelé.**
- **Gardes vues rouges, puis restaurées** (empreinte `fe8f01ce1972`) : fichier de résultat écrit après le lancement ; limite du compte retirée.

### T008 (2026-12-25)

- **Fait** avant T007, dont elle ne dépend que pour le résultat de l'essai : `architecture.md`, `structure.md`, `regles.md`, `commandes.md`. À la clôture, passer la feuille de route à « fait ».

### T009, parcours dans un navigateur (2026-12-25)

- Vrai serveur, base jetable, faux modèle. Quatre passes, sans faute : 138 vérifications à 1440 px et 122 à 360 px à la souris ; 121 et 122 au clavier. Les cinq exemples ont été créés, et chacun lancé jusqu'au résultat dans l'une des passes.
- Captures relues en clair et en sombre. Contraste non mesuré ; lecteur d'écran non essayé.
- **Reste** : `check.ps1` complet, après T007.

### T007, premier essai (2026-12-25), interrompu

Accord de l'utilisateur reçu ce jour pour cinq lancements, 8,14 $ au plus. Base jetable, Gemini 3.8 Flash. Dépense comptée : **0,077 $**.

| Exemple | Issue | Durée | Appels | Coût |
|---|---|---|---|---|
| Comparer des contrats | incomplet : un contrat lu sur trois | 314 s | 7 | 0,027 $ |
| Résumer les nouveautés | `model_unavailable`, aucun texte | 252 s | 5 | 0,011 $ |
| Préparer une réponse à un client | complet, avec deux sources | 182 s | 4 | 0,039 $ |
| Rédiger une fiche pratique, Préparer une réunion | retenus, **jamais lancés** | | | 0 $ |

- **Cause** : les appels en échec portent la catégorie `provider_error` (`GoogleAPIError`), donc une erreur du service de Google. Le journal ne garde pas le code HTTP : la cause exacte n'est pas connue.
- **Constat sur le texte** : « Lettre au client » a rendu un titre et des listes, sans salutation ni formule de politesse, et répète au client ce que les documents ne disent pas. La consigne de l'exemple est à corriger, avec l'accord de l'utilisateur.

### T007, correction avant le second essai (2026-12-25)

Accord de l'utilisateur reçu ce jour pour la nouvelle consigne de « Lettre au client » et pour relancer les cinq exemples, 8,14 $ au plus.

- **Consigne** changée dans `spec.md` et `examples.json` ensemble ; tests de T001 et T002 et `WorkflowEditor.test.tsx` rejoués, verts.
- **Essai** : l'exemple le moins cher part le premier, et le premier résultat incomplet arrête tout. Test vu rouge d'abord (`test_trial_is_capped_and_never_paid_twice`), puis vert.
- Les résultats du premier essai sont dans `data/workflow-examples/essai-1/`, non versionné.

### T007, deuxième essai (2026-12-25), arrêté au premier exemple

- « Rédiger une fiche pratique » : `model_unavailable`, 109 s, deux appels refusés, 0 $. L'essai s'est arrêté seul ; les quatre autres n'ont pas été lancés.
- **Cause** : `GoogleAPIError` n'est levée que pour une erreur interne du serveur de Google (HTTP 5xx), et le coût nul confirme un refus complet. Ni la clé, ni le quota, ni la demande ne sont en cause.
- Dépense comptée depuis le début : 0,077 $. Reprise seulement avec un nouvel accord.

### T007, close sans essai complet (2026-12-25)

- **Décision de l'utilisateur** : « je pense qu'il faut valider parce qu'on peut utiliser un autre modèle ». Le troisième essai, prévu à 14 h 07, est annulé. Aucun autre appel payant.
- **Vérifié** : un exemple n'impose aucun modèle (`test_nothing_but_texts_and_settings`) ; chacun choisit celui de son workflow parmi ceux de son organisation.
- **Non mesuré** : la qualité des textes avec un vrai modèle, dont la nouvelle consigne de « Lettre au client ». L'essai reste disponible (`docs/commandes.md`), avec un accord.

### T009, clôture (2026-12-25)

- `check.ps1` complet, une fois, sur `13e8bb7` : **vert**. Serveur : 5 236 tests (2 869 + 976 + 1 391), 55 ignorés (`live`, `models`, `infra`). Interface : 1 022 tests. ruff, mypy, lint et typecheck verts.
- Lancé depuis le worktree, avec l'environnement Python et le `compose.yaml` du dossier principal, dont les fichiers sont identiques.
