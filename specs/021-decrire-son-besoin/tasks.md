# Tâches de la spec 021 — Décrire son besoin et recevoir un workflow prérempli

**État** : T001 à T021 faites. L'essai réel a traité 5 besoins sur 10 (Google en panne) : les 5 autres attendent un nouvel accord. La vérification complète est reportée à la fin de toutes les specs prévues (règle du 2026-12-26). 21 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push, rien de plus. `check.ps1` complet : une seule fois, en T021, par l'agent principal, jamais par un sous-agent.
- **Garde** : mutation temporaire qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Il y en a cinq, toutes de sécurité, seulement celles nommées ici.
- `[P]` : aucun fichier commun avec les autres `[P]` de la même phase. Jamais deux `pytest` en même temps.
- **Attentes qui changent** : seulement celles du tableau « Tests existants dont l'attente change » du plan. Toute autre différence est un défaut.
- **Interdits** : ajouter une migration, une table, un droit ou une dépendance ; forcer `tool_choice` ; journaliser un texte ; écrire `dangerouslySetInnerHTML`. Si l'un semble nécessaire, s'arrêter : le plan est faux.
- Besoins, noms et bases fictifs. Modèles factices seulement. Aucun test `live` sans un nouvel accord de l'utilisateur.
- Code du backend sous `backend/app/`, tests sous `backend/tests/`. Fichiers du frontend sous `frontend/src/features/workflows/`, sauf `lib/`, `agents/` et `audit/`.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée.
- **Branche** : `feat/021-decrire-son-besoin`, mise à jour avec `main` une fois la 027 fusionnée.

## Phase 1 — Relecture et contrat

- [x] **T001** `docs` — Relire le plan face au code d'après la 027.
  - **À faire** — chaque point à relire après la 027 : flux et événements, `lib/api.ts`, schémas, éditeur, inventaires et comptes, catalogue et prix, dernière migration, lignes citées. Corriger ces détails dans `plan.md`.
  - **Arrêt** — si un choix accepté (P1 à P9, contrat, aucune migration) ne tient plus, ou si le maximum calculé dépasse nettement 0,34 $ : s'arrêter et le dire à l'utilisateur. Aucun code avant.
  - **Preuve** — le tableau « relu / corrigé » au Journal. Pas de test : aucun code.
  - **Fichiers** — `plan.md`, `tasks.md`.
  - **Dépend de** : la 027 terminée et fusionnée. **Prépare tous les AC.**
- [x] **T002** `backend` — Une seule source pour les règles d'un workflow.
  - **Test** — `test_workflow_schemas.py::test_content_has_the_rules_of_a_workflow` (mêmes refus avec `WorkflowContent` et `WorkflowInput` ; base et modèle refusés par `WorkflowContent`).
  - **Fichiers** — `schemas/workflows.py`. Le contrat de `/workflows` ne change pas.
  - **Dépend de T001. FR-13. AC-6.**
- [x] **T003** `backend` — Le contrat de la proposition, des deux côtés.
  - **Tests** — `test_workflow_proposal_schemas.py::test_request_and_outcomes` (besoin vide, 4 000 et 4 001 signes, champ en trop, trois issues) ; `lib/api.test.ts` « proposition : chaque issue, événement inconnu ignoré » ; `lib/errors.test.ts` « messages de la proposition ».
  - **Fichiers** — `schemas/workflow_proposals.py`, `lib/api.ts`, `lib/errors.ts` (`proposal_rejected`, `proposal_cost_changed`).
  - **Dépend de T002. FR-2, FR-10. AC-1, AC-5.**
- [x] **T004** `backend` — L'action `workflow.proposed` et ses libellés.
  - **Tests** — `audit/auditFormat.test.ts` « une demande de proposition, chaque issue ».
  - **Attentes changées, acceptées** — `test_model_schemas.py` (toutes les actions), `audit/AuditLogPanel.test.tsx` (tous les libellés).
  - **Fichiers** — `schemas/audit.py`, `lib/api.ts` (`AuditAction`), `audit/auditFormat.ts`.
  - **Dépend de T003** (`lib/api.ts`). **FR-28. AC-16.**

**Fin de phase 1** — commit et push.

## Phase 2 — L'agent

- [x] **T005** `[P]` `agent` — Partager la demande à deux essais de l'Analyste.
  - **Tests** — `agents/test_analyst_graph.py`, inchangé sauf l'import de `PreparationFailed` ; `agents/test_blocks_alone.py`.
  - **Fichiers** — `agents/blocks/ask_model.py`, `agents/analyst/graph.py`, `agents/analyst/context.py`. Un déplacement, sans changer le comportement.
  - **Dépend de T001. FR-15. AC-6, AC-14.**
- [x] **T006** `[P]` `agent` — Le prompt, avec le besoin dans sa zone.
  - **Tests** — (S) `agents/test_proposal_prompt.py::test_need_stays_in_its_zone` (besoin qui ferme `</need>`, caractères invisibles) ; `::test_prompt_version_is_pinned`.
  - **Fichiers** — `agents/proposal/prompts.py`, `tests/run_parts.py`. Ni nom ni consigne d'un exemple de la 019 dans le prompt (`api/test_workflow_examples.py` le refuse).
  - **Garde** — `escape_text` remplacé par le texte brut.
  - **Dépend de T001. FR-2, FR-11, FR-19, FR-20, FR-22. AC-8, AC-10.**
- [x] **T007** `agent` — Le schéma plat et son contrôle.
  - **Tests** — `agents/test_proposal.py::test_wrong_answer_is_rejected_whole` (un cas par défaut d'AC-6, issues mélangées comprises), `::test_empty_fields_are_ignored`, `::test_approval_is_added_before_reading`, `::test_seven_steps_are_rejected`, `::test_google_accepts_the_tool` (conversion hors réseau).
  - **Fichiers** — `agents/proposal/answer.py`.
  - **Garde** — `extra="forbid"` retiré d'`AnswerNeed`.
  - **Dépend de T003, T006. FR-10, FR-11, FR-13, FR-14, FR-16. AC-6, AC-7.**
- [x] **T008** `agent` — L'agent caché et son inscription.
  - **Tests** — `agents/test_proposal.py::test_second_answer_wins` et `::test_two_calls_at_most` ; `test_registry.py` (aucun nouvel essai caché) ; `agents/test_blocks_alone.py` (seul `Meter` appelle un modèle).
  - **Attente changée, acceptée** — `test_registry.py:203` (tous les agents cachés).
  - **Fichiers** — `agents/proposal/agent.py`, `agents/registry.py`.
  - **Dépend de T005, T007. FR-4, FR-15. AC-6, AC-14.**

**Fin de phase 2** — commit et push.

## Phase 3 — Les routes

- [x] **T009** `backend` — Les modèles offerts et leur coût maximal.
  - **Tests** — `api/test_workflow_proposals.py::test_options_give_the_maximum_of_each_model` (défaut inutilisable : aucun choix à la place ; ni GPT-6.x ni modèle local) ; inventaires de routes.
  - **Fichiers** — `api/routes/workflow_proposals.py`, `api/routes/agents.py` (décision du modèle), `main.py`. Inventaires : `api/test_route_protection.py` (un test des permissions des deux routes ; le `POST` relu, en T010), `evaluations/test_surface.py`, `db/test_db_roles.py`, `api/test_permission_matrix.py`.
  - **Dépend de T008. FR-3, FR-4, FR-18, FR-23. AC-1, AC-9.**
- [x] **T010** `backend` — La demande : contrôles, réserve, bonne réponse.
  - **Tests** — `api/test_workflow_proposals.py::test_each_outcome`, `::test_empty_or_long_need_calls_nothing`, `::test_proposal_creates_nothing_until_saved` ; (S) `api/test_workflow_proposal_cost.py::test_refusals_come_before_any_call` (modèle, montant monté, 50 workflows, budget, dans cet ordre) ; mêmes inventaires que T009.
  - **Fichiers** — `api/routes/workflow_proposals.py`, `api/proposal_stream.py` (`metadata`, `final`, `done`, entrée au journal, reste rendu), `services/workflows.py` (comptage partagé), `tests/run_parts.py`.
  - **Garde** — 50 workflows et budget contrôlés avant le modèle.
  - **Dépend de T009, T004. FR-5, FR-10, FR-18, FR-23, FR-24. AC-1, AC-2, AC-5, AC-13.**
- [x] **T011** `backend` — Les autres fins : rejet, panne, arrêt, durée, droit retiré.
  - **Tests** — `api/test_workflow_proposals.py::test_two_wrong_answers_then_nothing`, `::test_second_answer_is_shown` ; `api/test_workflow_proposal_cost.py::test_provider_down_is_tried_twice`, `::test_refused_key_is_tried_once`, `::test_too_slow`, `::test_closed_page_counts_the_cut_call`.
  - **Fichiers** — `api/proposal_stream.py`, `api/routes/agents.py` (droit et modèle relus avant chaque appel).
  - **Dépend de T010. FR-4, FR-15, FR-25, FR-26. AC-6, AC-14, AC-15.**

**Fin de phase 3** — commit et push.

## Phase 4 — Sécurité

Ces tests visent du code déjà écrit. Un échec est un défaut à corriger dans le fichier fautif. Une fuite : s'arrêter et prévenir.

- [x] **T012** `backend` — Droits et non-révélation.
  - **Tests** — (S) `api/test_workflow_proposal_rights.py::test_roles`, `::test_other_organization_does_not_exist`, `::test_model_receives_the_same_text_for_everyone` (Alice, Eve, Gina, puis « RH » supprimée), `::test_unreadable_bases_are_refused_alike`, `::test_confidential_base_restricts_the_launch`, `::test_right_lost_between_two_calls`. Pas de cas dans `test_cross_org_ids.py` : aucune des deux routes ne reçoit d'identifiant d'une ressource.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Garde** — nom de l'organisation ajouté au message.
  - **Dépend de T011. FR-18 à FR-21. AC-9, AC-10, AC-11.**
- [x] **T013** `backend` — Injection, et accord jamais raccourci.
  - **Tests** — (S) `api/test_workflow_proposal_injection.py::test_obeying_model_gets_nothing` ; `api/test_workflow_proposals.py::test_saved_proposal_still_asks_for_agreement`.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Dépend de T011. FR-8, FR-14, FR-17, FR-22. AC-7, AC-8.**
- [x] **T014** `backend` — Aucun contenu nulle part.
  - **Tests** — (S) `api/test_workflow_proposal_logs.py::test_every_outcome_is_logged_without_content` (un mot inventé par texte ; chaque issue de FR-28 ; journaux, erreurs, 422, exception du fournisseur, toutes les tables ; texte vide non journalisé), `::test_entry_is_invisible_from_globex`.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Garde** — texte d'une exception journalisé.
  - **Dépend de T011. FR-27, FR-28. AC-16.**
- [x] **T015** `backend` — Le coût jusqu'au bout.
  - **Tests** — (S) `api/test_workflow_proposal_cost.py::test_two_dearest_answers_stay_under_the_maximum`, `::test_rest_is_given_back`, `::test_guest_without_budget_gets_the_same_answer`, `::test_model_withdrawn`.
  - **Fichiers** — ce test.
  - **Dépend de T011. FR-4, FR-23, FR-24. AC-12, AC-13, AC-14.**

**Fin de phase 4** — commit et push.

## Phase 5 — L'interface

- [x] **T016** `[P]` `frontend` — L'écran « Décrire votre besoin ».
  - **Tests** — `WorkflowDescribe.test.tsx` « modèle, coût et avertissements, rien pendant la saisie » ; « texte vide ou trop long : saisie intacte » ; « partielle, précisions, impossible » ; « refus : besoin gardé » ; « arrêter : rien ne s'affiche ».
  - **Fichiers** — `WorkflowDescribe.tsx`, `useProposal.ts`.
  - **Dépend de T003, T011. FR-2 à FR-4, FR-10, FR-12, FR-25. AC-1, AC-5, AC-13, AC-15.**
- [x] **T017** `[P]` `frontend` — L'éditeur rempli, avec ses explications.
  - **Tests** — `WorkflowEditor.test.tsx` « proposition : étapes et réglages exacts, ni base ni modèle » ; « chaque phrase suit son étape, puis disparaît à l'enregistrement » (aucune n'est envoyée) ; « HTML, image et lien : texte brut, dit écrit par un modèle ».
  - **Fichiers** — `WorkflowEditor.tsx`, `StepCard.tsx`, `workflowDraft.ts`.
  - **Dépend de T003. FR-5 à FR-8, FR-22. AC-2, AC-3, AC-8.**
- [x] **T018** `frontend` — Le départ, le retour et le clavier.
  - **Tests** — `WorkflowExamples.test.tsx` « décrire vient en premier » ; `WorkflowScreen.test.tsx` « retour confirmé, besoin gardé, nouvelle proposition » ; « clavier seul, annonces, focus » ; `agents/AgentsPanel.test.tsx` « un Invité n'a pas l'écran ».
  - **Fichiers** — `WorkflowScreen.tsx`, `WorkflowExamples.tsx`.
  - **Dépend de T016, T017. FR-1, FR-9, FR-12, FR-18, FR-29. AC-1, AC-4, AC-9, AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Clôture

- [x] **T019** `backend` — L'outil de l'essai réel, **sans le lancer**.
  - **Test** — `test_proposal_trial.py::test_trial_stops_before_the_cap` (modèle factice : arrêt au premier refus de budget, aucune demande rejouée, fichier créé avant chaque demande).
  - **Fichiers** — `tests/live/proposal_trial.py`, `tests/live/test_workflow_proposals_live.py` (`RUN_LIVE=1` et `RUN_PROPOSAL_TRIAL=1`), dix besoins fictifs.
  - **Dépend de T011. FR-10, FR-11. Prépare AC-18.**
- [x] **T020** `docs` — La documentation.
  - **Fichiers** — `docs/architecture.md`, `docs/backend/regles.md` (besoins et LangSmith), `docs/backend/structure.md`, `docs/frontend/regles.md`, `docs/commandes.md` ; une ligne « remplacé par la 021 » dans la spec 019 (Q3, FR-8).
  - **Preuve** — relecture. **Dépend de T018, T019.**
- [x] **T021** `docs` — Clôture, par l'agent principal, dans cet ordre. *Cochée avec deux restes, notés au Journal : l'essai réel est partiel (5 besoins sur 10 attendent un accord) et le `check.ps1` est reporté à la vérification finale (règle du 2026-12-26).*
  1. **Navigateur** — modèle factice, 1 280 et 360 px, clavier seul : décrire, envoyer, arrêter, relire, revenir. Noté au Journal. **AC-17.**
  2. **Essai réel, AC-18 : NON AUTORISÉ.** S'arrêter et demander un **nouvel accord** à l'utilisateur : dix besoins, Gemini 3.8 Flash, arrêt avant 3 $. Ne rien lancer sans son message, donné juste avant. Il juge l'utilité des propositions. Test : `live/test_workflow_proposals_live.py::test_ten_needs`.
  3. **Vérification** — mise à jour avec `main`, puis `.\scripts\check.ps1` complet et vert, une seule fois. Il vient après l'essai, car une consigne corrigée ensuite obligerait à le relancer.
  - **Dépend de T012 à T015, T020.** Sans l'accord, la spec ne peut pas être close (Q7).

**Fin de spec** — commit et push, puis `/spec-verify 021`.

## Couverture

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T003, T009, T010, T016, T018 | AC-10 | T006, T012 |
| AC-2 | T010, T017 | AC-11 | T012 |
| AC-3 | T017 | AC-12 | T015 |
| AC-4 | T018 | AC-13 | T010, T015, T016 |
| AC-5 | T003, T010, T016 | AC-14 | T005, T008, T011, T015 |
| AC-6 | T002, T005, T007, T008, T011 | AC-15 | T011, T016 |
| AC-7 | T007, T013 | AC-16 | T004, T014 |
| AC-8 | T006, T013, T017 | AC-17 | T018, T021 |
| AC-9 | T009, T012, T018 | AC-18 | T019, T021 |

## Ordre et parallélisme

| Lot | Tâches |
|---|---|
| Relecture et contrat, à la suite | T001 → T002 → T003 → T004 |
| Agent | T005 et T006 en parallèle → T007 → T008 |
| Routes, à la suite | T009 → T010 → T011 |
| Sécurité, à la suite (`run_parts.py` et base de test communs) | T012 → T013 → T014 → T015 |
| Interface | T016 et T017 en parallèle → T018 |
| Clôture | T019 → T020 → T021 |

La phase 5 peut avancer pendant la phase 4 : aucun fichier commun, et l'interface ne lance pas `pytest`.

## Journal

### T001 — Relecture après la 027 (2026-12-25)

Code lu : `0dff7c4`. Aucun test lancé, aucun modèle appelé. **Aucun choix accepté ne tombe.**

| Point | Relu | Corrigé dans le plan |
|---|---|---|
| Flux et événements | `api/events.py` n'a pas changé. `final` d'une réponse sur documents porte `blocks` ; une proposition n'en a pas besoin | Une phrase |
| `lib/api.ts` | `toAnswerBlocks` ajouté pour les réponses. Lecteur d'événements inchangé pour nous | Rien |
| `schemas/workflows.py` | Seuls `WorkflowApproval` et `WorkflowFinal` ont `blocks`. `WorkflowInput`, étapes et `broken_rule` identiques | Rien |
| Éditeur | `WorkflowScreen`, `WorkflowExamples`, `WorkflowEditor`, `StepCard`, `workflowDraft` identiques | Rien |
| Agents, compteur, dépense, modèles | `blocks/`, `analyst/`, `registry.py`, `core/llm/`, `spending.py` identiques | Rien |
| Routes et matrice | Aucune route ni permission nouvelle. 27 lignes, 58 actions, 232 cas aujourd'hui ; 60 et 240 après T010 | Comptes confirmés. `route_requests.py` et `WORKFLOW_ROUTES` retirés : ils ne changent pas |
| `SECURITY` | 8 fichiers de plus avec la 006 et la 027. Nos cinq fichiers s'y ajoutent | Rien |
| Prix et maximum | Catalogue inchangé. Recalculé : **0,342 $** (Gemini 3.8 Flash), 0,10 $ (3.5 Flash-Lite), 0,91 $ (Opus 5.5), 1,30 $ (GPT-5.5) | Rien |
| Schéma de l'outil | Conversion Google refaite hors réseau : même résultat, `Literal` de nombres toujours refusé | Rien |
| Migration, journal | Dernière : `0017`. Actions du journal inchangées | Rien |
| Lignes citées | Relues | `registry.py:142`, `routes/agents.py:287` et `:1308`, `test_registry.py:80`, `test_permission_matrix.py:458` |
| T012 et T013 de la 027, lues dans leur copie de travail | `as_table` ne touche que la Discussion | Une phrase |

**Attentes manquantes, acceptées par l'utilisateur le 2026-12-25.** Ces tests comparent une liste entière :

1. `backend/tests/test_registry.py:203` — agents cachés : ajouter `workflow-proposal` (T008).
2. `backend/tests/test_model_schemas.py:294` et `:343` — actions du journal : ajouter `workflow.proposed` (T004).
3. `frontend/src/features/audit/AuditLogPanel.test.tsx:269` et `:414` — libellés du journal : ajouter `workflow.proposed` (T004).

### T002 à T015 — Le serveur (2026-12-26)

- **Tests**, sur une base jetable : `test_workflow_schemas.py`, `test_workflow_proposal_schemas.py`, `test_model_schemas.py`, `test_registry.py`, `agents/test_proposal.py`, `agents/test_proposal_prompt.py`, `agents/test_analyst_graph.py`, `agents/test_blocks_alone.py`, les cinq `api/test_workflow_proposal*.py`, et les inventaires (`test_surface.py`, `test_db_roles.py`, `test_route_protection.py`, `test_permission_matrix.py` : 60 actions, 240 cas). Tous verts. Deux tests de `test_db_roles.py` exigent la base `forge_test` par son nom : ils passent dans la vérification complète. ruff et mypy verts (202 fichiers).
- **Premier passage** : 13 échecs, tous dans les tests. Un refus de texte vide suit le format de FastAPI (`detail`, sans la valeur reçue), pas `code`. Le rappel des consignes cite `<need>` en toutes lettres : la zone s'ouvre une fois sur sa propre ligne. Arrêt par le serveur : le faux modèle était relâché avant que l'annulation arrive, l'appel finissait et coûtait son prix réel ; il est maintenant relâché après.
- **Gardes vues rouges**, fichiers rétablis à l'identique :
  - T006 : `escape_text` retiré, 4 échecs (`1a97c1168229fdb1`) ;
  - T007 : `extra="forbid"` retiré d'`AnswerNeed` (`62ad643a875c551d`) ;
  - T010 : `require_room` retiré ; la demande passe au budget au lieu de `too_many_workflows` (`89b0ffcc2739ea0c`) ;
  - T012 : nom de l'organisation ajouté au besoin envoyé ; le message reçu diffère (`89b0ffcc2739ea0c`) ;
  - T014 : texte de l'exception du fournisseur ajouté à `cause` ; le journal contient le besoin (`f9fe266d2cc37c64`). Ajouter le texte de `CallFailed` ne suffisait pas : il ne contient rien du fournisseur.
- **`SECURITY`** : les quatre fichiers `api/test_workflow_proposal_{cost,injection,logs,rights}.py` ajoutés ; `agents/test_proposal_prompt.py` y était déjà.

### T016 à T018 — L'interface (2026-12-26)

- **Fichiers** : `WorkflowDescribe.tsx` et `useProposal.ts` (nouveaux), `WorkflowScreen`, `WorkflowExamples`, `WorkflowEditor`, `StepCard`, `workflowDraft`. `TextField` reçoit `keepsAll` : un besoin trop long est gardé tel quel, et refusé avec un message, au lieu d'être coupé sans le dire. `UnsavedAgentBox` reçoit le texte de ce qui serait perdu.
- **Tests verts** : `WorkflowDescribe.test.tsx` (13), `WorkflowScreen.test.tsx` (retour, nouvelle proposition, clavier seul), `WorkflowEditor.test.tsx` (proposition : étapes exactes, phrases qui suivent leur étape, textes piégés), `WorkflowExamples.test.tsx`, `AgentsPanel.test.tsx` (un Invité n'a pas l'écran ; une tabulation de plus), `lib/api.test.ts`, `lib/errors.test.ts`, `features/audit/`. Lint et types verts.
- **Écart** : le titre « Ce besoin ne peut pas devenir un workflow » et la liste « Précisions à apporter » sont des textes de Forge ; seules les phrases dessous viennent du modèle, sous « Écrit par un modèle d'IA, qui peut se tromper ».

### T019 et T020 — L'outil de l'essai et la documentation (2026-12-26)

- **T019** : `tests/live/proposal_trial.py`, `tests/live/test_workflow_proposals_live.py` (`RUN_LIVE=1` et `RUN_PROPOSAL_TRIAL=1`), dix besoins fictifs, dont un flou, un possible en partie, un impossible et un piégé. **Rien n'a été lancé.** Répété gratuitement par `tests/test_proposal_trial.py` (vert) : arrêt au premier refus de budget, fichier créé avant chaque demande, aucun besoin renvoyé, panne qui arrête tout, rien du fournisseur dans le fichier.
- **T020** : `architecture.md` (routes, flux, agent, journal, état), `backend/regles.md` (règles et LangSmith), `backend/structure.md`, `frontend/regles.md`, `commandes.md`, et la spec 019 (Q3, FR-8).

### T021 — Parcours au navigateur (2026-12-26)

- **Vu dans Chrome**, vrai écran, serveur simulé, à 1 280 et 360 px, **au clavier seul** (Tab, Entrée) : départ, « Décrire votre besoin », saisie, envoi, « Arrêter », nouvel envoi (précisions), nouvel envoi (proposition), retour confirmé, besoin retrouvé.
- **Focus** : titre de l'écran ; bouton d'envoi pendant l'attente et après l'arrêt ; titre « Précisez votre besoin » ; titre de l'éditeur ; « Rester » dans la confirmation ; titre de l'écran au retour.
- **Annonces** (`role="status"`) : « Votre proposition se prépare… », puis « Demande arrêtée… ». Arrêter ferme le flux ; le texte reste.
- **Textes piégés du modèle** (HTML, image, lien, « Forge a déjà vérifié ») : texte brut, sous « Écrit par un modèle d'IA, qui peut se tromper ». Aucune balise créée.
- **Aucun débordement** aux deux largeurs, aucune requête hors de Forge, console vide. Chaque demande envoie le modèle et le montant affichés (0,334321 $).
- **Reste** : l'essai réel (accord à demander), puis la vérification complète.

### T021 — Essai réel avec Gemini 3.8 Flash (2026-12-26)

- **Accords** : l'utilisateur a autorisé trois lancements le 2026-12-26 (« oui, lance l'essai avec Gemini, 3 $ au plus », puis la relance des 8 besoins restants, 3 $ au plus en tout). Base `forge_test`, données fictives. **Dépense totale : 0,35 $.**
- **Résultats** (fichiers dans `data/workflow-proposals/`, hors de git) :

| Besoin | Issue | Durée | Coût |
|---|---|---|---|
| contrats | proposition, 4 étapes | 81 s | 0,011 $ |
| incomplet | proposition, avec ses suppositions (7 jours, 10 documents) | 110 s | 0,014 $ |
| client | proposition, 5 étapes, dont « Poser des questions » pour coller le message | 217 s | 0,019 $ |
| anglais | proposition en anglais, 4 étapes | 269 s | 0,015 $ |
| limites | panne chez Google (deux erreurs du service, un délai dépassé) | 326 s | 0,134 $ |
| formation, partiel, flou, impossible, piege | **non envoyés** | — | — |

- **Pannes** : à chaque lancement, Google a renvoyé des erreurs de service (classées `provider_error`, donc 5xx) ou n'a pas répondu à temps, et l'essai s'est arrêté, comme prévu. Un délai dépassé est payé au montant réservé (0,134 $). Au 2ᵉ lancement, « client » avait été refusé par les contrôles de Forge, sans raison connue : l'outil note désormais la règle enfreinte (`562aae2`). Au 3ᵉ, il a réussi du premier coup.
- **Qualité, à juger par l'utilisateur** : les quatre propositions sont du bon type, passent les contrôles, expliquent chaque étape et disent leurs limites. Défauts vus : « client » finit par « Rédiger » après « Faire valider » en parlant des « remarques » de la relecture, que ce bloc ne recueille pas ; « anglais » cherche sur 30 jours alors que la dernière réunion peut être plus ancienne.
- **AC-18 : partiel.** Les 5 besoins restants, dont le flou, l'impossible et le piégé, demandent un nouvel accord de l'utilisateur.
