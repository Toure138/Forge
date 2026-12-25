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

- [ ] **T001** `backend` — Les cinq exemples et leur contrôle.
  - **Tests** — `tests/test_workflow_examples.py::test_each_example_is_valid` (textes de la spec, étapes rendues identiques), `::test_nothing_but_texts_and_settings`, `::test_a_broken_example_is_refused` (étape déplacée, sixième bloc, base ajoutée), `::test_trial_stays_under_the_agreed_cap`.
  - **Fichiers** — `frontend/src/features/workflows/examples.json`, `examples.ts` ; `backend/tests/test_workflow_examples.py` (lit le JSON pour tous les tests du backend).
  - **Garde** — « Faire valider » mis en dernier dans un exemple du vrai fichier.
  - **Dépend de** : rien. **FR-11, FR-15. AC-8.**
- [ ] **T002** `backend` — Une copie est un workflow ordinaire.
  - **Tests** — `tests/api/test_workflow_examples.py::test_each_example_is_created_as_it_is`, `::test_copies_are_independent`, `::test_copy_outlives_its_example`, `::test_example_gives_no_right`, `::test_greediest_model_stays_under_the_maximum`, `::test_texts_reach_the_model_in_the_usual_zone`.
  - **Fichiers** — ce fichier ; `tests/run_parts.py` (`SECURITY`). Modèle qui consomme le plus : `Greedy`, de `test_workflow_cost.py`.
  - **Garde** — ces tests passent dès l'écriture, car le serveur ne change pas. Voir rouges : base non lisible acceptée à la création ; consigne non échappée.
  - **Dépend de T001. FR-6, FR-9, FR-10, FR-12, FR-14. AC-3, AC-6, AC-7, AC-9, AC-10, AC-12.**

**Fin de phase 1** — commit et push.

## Phase 2 — L'interface

- [ ] **T003** `[P]` `frontend` — L'éditeur prérempli.
  - **Tests** — `WorkflowEditor.test.tsx` : « chaque exemple s'enregistre après le seul choix d'une base » (corps envoyé : exactement les étapes du JSON, modèle `null`) ; « sans base, ou au nombre maximal : refus, exemple intact » ; « non modifié : le retour ne demande rien ; modifié, il demande ».
  - **Fichiers** — `workflowDraft.ts`, `WorkflowEditor.tsx`, `WorkflowFrame.tsx` (libellé du retour).
  - **Garde** — référence de comparaison calculée sur un brouillon vide.
  - **Dépend de T001. FR-5, FR-6, FR-7, FR-8. AC-3, AC-4, AC-5.**
- [ ] **T004** `[P]` `frontend` — L'écran de choix.
  - **Tests** — `WorkflowExamples.test.tsx` : « montre cinq exemples, leurs questions et leurs étapes payantes » (sans montant) ; « aucun bouton ne modifie un exemple » (liste exacte des boutons).
  - **Fichiers** — `WorkflowExamples.tsx`, `StepList.tsx`, `lib/workflows.ts`.
  - **Garde** — « Payant » retiré de Rédiger.
  - **Dépend de T001. En parallèle de T002 et T003. FR-2, FR-13. AC-1, AC-11.**
- [ ] **T005** `frontend` — De « Créer » à l'éditeur, et retour.
  - **Tests** — `AgentsPanel.test.tsx` : « un Propriétaire, un Admin et un Membre voient les mêmes exemples » ; « partir de zéro ouvre l'éditeur vide » ; « regarder, choisir et quitter n'envoie rien et ne demande rien ; modifié, il demande » ; « choisir, revenir et rechoisir au clavier ; le titre prend le focus ».
  - **Fichiers** — `WorkflowScreen.tsx`, `AgentsPanel.tsx`.
  - **Attente changée** — « « Créer » propose un agent simple ou un workflow, au clavier » : « Workflow » ouvre « Créer un workflow ».
  - **Garde** — retour aux exemples sans question après une modification.
  - **Dépend de T003, T004. FR-1, FR-3, FR-4, FR-8. AC-1, AC-2, AC-4, AC-13.**

**Fin de phase 2** — commit et push.

## Phase 3 — Essai réel et clôture

- [ ] **T006** `backend` — L'essai, écrit et répété sans rien payer.
  - **Tests** — `tests/test_workflow_trial.py::test_trial_is_capped_and_never_paid_twice` (faux modèle, dossier temporaire : cinq résultats écrits ; fichier présent, exemple non rejoué ; total au-delà de 8,14 $, aucun appel ; limite du compte posée ; exécution qui échoue notée, sans relance).
  - **Fichiers** — `tests/live/workflow_trial.py` (documents fictifs, déroulé), `tests/live/test_workflow_examples_live.py` (`RUN_LIVE=1` et `RUN_EXAMPLES_TRIAL=1`).
  - **Garde** — fichier de résultat écrit après le lancement au lieu d'avant ; limite du compte retirée.
  - **Dépend de T002. Q5.**
- [ ] **T007** `backend` — **Arrêt : accord de l'utilisateur.** Montrer l'annonce : cinq lancements, Gemini 3.8 Flash, textes fictifs envoyés à Google, 1 $ environ estimé, maximums 2,07 + 2,74 + 1,06 + 0,53 + 1,73 = 8,14 $. Attendre son message. Ensuite seulement, lancer l'essai, puis lui montrer les cinq textes.
  - **Test** — `tests/live/test_workflow_examples_live.py::test_each_example_with_a_real_model`. Clé absente : le test est ignoré, donc l'essai n'est **pas** fait ; le dire.
  - **Suite** — un texte « à corriger » : changer la spec et le JSON, relancer T001 à T003, puis demander un nouvel accord pour ce seul exemple. Coût, issue et avis de l'utilisateur au Journal.
  - **Dépend de T005, T006. Q5.**
- [ ] **T008** `docs` — `architecture.md` (exemples, feuille de route), `docs/frontend/{structure,regles}.md` (écran, préremplissage, fichier contrôlé par le backend), `docs/commandes.md` (essai et ses deux variables). **Test** — relecture : chaque fichier nouveau y figure. **Dépend de T007. FR-13, FR-15.**
- [ ] **T009** `docs` — Clôture : `.\scripts\check.ps1` complet et vert, une fois. Parcours dans un navigateur, base jetable et faux modèle, à 1440 et 360 px, à la souris puis au clavier : choisir, revenir, adapter, créer, essayer. Chaque test nommé existe, chaque garde est au Journal. **Dépend de T008. AC-1 à AC-13.**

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

