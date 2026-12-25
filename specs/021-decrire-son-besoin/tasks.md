# Tâches de la spec 021 — Décrire son besoin et recevoir un workflow prérempli

**État** : prêt à implémenter, **après la 027**. 21 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md)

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

- [ ] **T001** `docs` — Relire le plan face au code d'après la 027.
  - **À faire** — chaque point de « À relire après la 027 » : flux et événements, `lib/api.ts`, schémas, éditeur, inventaires et comptes, catalogue et prix, dernière migration, lignes citées. Corriger ces détails dans `plan.md`.
  - **Arrêt** — si un choix accepté (P1 à P9, contrat, aucune migration) ne tient plus, ou si le maximum calculé dépasse nettement 0,34 $ : s'arrêter et le dire à l'utilisateur. Aucun code avant.
  - **Preuve** — le tableau « relu / corrigé » au Journal. Pas de test : aucun code.
  - **Fichiers** — `plan.md`, `tasks.md`.
  - **Dépend de** : la 027 terminée et fusionnée. **Prépare tous les AC.**
- [ ] **T002** `backend` — Une seule source pour les règles d'un workflow.
  - **Test** — `test_workflow_schemas.py::test_content_has_the_rules_of_a_workflow` (mêmes refus avec `WorkflowContent` et `WorkflowInput` ; base et modèle refusés par `WorkflowContent`).
  - **Fichiers** — `schemas/workflows.py`. Le contrat de `/workflows` ne change pas.
  - **Dépend de T001. FR-13. AC-6.**
- [ ] **T003** `backend` — Le contrat de la proposition, des deux côtés.
  - **Tests** — `test_workflow_proposal_schemas.py::test_request_and_outcomes` (besoin vide, 4 000 et 4 001 signes, champ en trop, trois issues) ; `lib/api.test.ts` « proposition : chaque issue, événement inconnu ignoré » ; `lib/errors.test.ts` « messages de la proposition ».
  - **Fichiers** — `schemas/workflow_proposals.py`, `lib/api.ts`, `lib/errors.ts` (`proposal_rejected`, `proposal_cost_changed`).
  - **Dépend de T002. FR-2, FR-10. AC-1, AC-5.**
- [ ] **T004** `backend` — L'action `workflow.proposed` et ses libellés.
  - **Test** — `audit/auditFormat.test.ts` « une demande de proposition, chaque issue ».
  - **Fichiers** — `schemas/audit.py`, `lib/api.ts` (`AuditAction`), `audit/auditFormat.ts`.
  - **Dépend de T003** (`lib/api.ts`). **FR-28. AC-16.**

**Fin de phase 1** — commit et push.

## Phase 2 — L'agent

- [ ] **T005** `[P]` `agent` — Partager la demande à deux essais de l'Analyste.
  - **Tests** — `agents/test_analyst_graph.py`, inchangé sauf l'import de `PreparationFailed` ; `agents/test_blocks_alone.py`.
  - **Fichiers** — `agents/blocks/ask_model.py`, `agents/analyst/graph.py`, `agents/analyst/context.py`. Un déplacement, sans changer le comportement.
  - **Dépend de T001. FR-15. AC-6, AC-14.**
- [ ] **T006** `[P]` `agent` — Le prompt, avec le besoin dans sa zone.
  - **Tests** — (S) `agents/test_proposal_prompt.py::test_need_stays_in_its_zone` (besoin qui ferme `</need>`, caractères invisibles) ; `::test_prompt_version_is_pinned`.
  - **Fichiers** — `agents/proposal/prompts.py`, `tests/run_parts.py`.
  - **Garde** — `escape_text` remplacé par le texte brut.
  - **Dépend de T001. FR-2, FR-11, FR-19, FR-20, FR-22. AC-8, AC-10.**
- [ ] **T007** `agent` — Le schéma plat et son contrôle.
  - **Tests** — `agents/test_proposal.py::test_wrong_answer_is_rejected_whole` (un cas par défaut d'AC-6, issues mélangées comprises), `::test_empty_fields_are_ignored`, `::test_approval_is_added_before_reading`, `::test_seven_steps_are_rejected`, `::test_google_accepts_the_tool` (conversion hors réseau).
  - **Fichiers** — `agents/proposal/answer.py`.
  - **Garde** — `extra="forbid"` retiré d'`AnswerNeed`.
  - **Dépend de T003, T006. FR-10, FR-11, FR-13, FR-14, FR-16. AC-6, AC-7.**
- [ ] **T008** `agent` — L'agent caché et son inscription.
  - **Tests** — `agents/test_proposal.py::test_second_answer_wins` et `::test_two_calls_at_most` ; `test_registry.py` (aucun nouvel essai caché) ; `agents/test_blocks_alone.py` (seul `Meter` appelle un modèle).
  - **Fichiers** — `agents/proposal/agent.py`, `agents/registry.py`.
  - **Dépend de T005, T007. FR-4, FR-15. AC-6, AC-14.**

**Fin de phase 2** — commit et push.

## Phase 3 — Les routes

- [ ] **T009** `backend` — Les modèles offerts et leur coût maximal.
  - **Tests** — `api/test_workflow_proposals.py::test_options_give_the_maximum_of_each_model` (défaut inutilisable : aucun choix à la place ; ni GPT-6.x ni modèle local) ; inventaires de routes.
  - **Fichiers** — `api/routes/workflow_proposals.py`, `api/routes/agents.py` (décision du modèle), `main.py`. Inventaires : `api/test_route_protection.py`, `route_requests.py`, `evaluations/test_surface.py`, `db/test_db_roles.py`, `api/test_permission_matrix.py`.
  - **Dépend de T008. FR-3, FR-4, FR-18, FR-23. AC-1, AC-9.**
- [ ] **T010** `backend` — La demande : contrôles, réserve, bonne réponse.
  - **Tests** — `api/test_workflow_proposals.py::test_each_outcome`, `::test_empty_or_long_need_calls_nothing`, `::test_proposal_creates_nothing_until_saved` ; (S) `api/test_workflow_proposal_cost.py::test_refusals_come_before_any_call` (modèle, montant monté, 50 workflows, budget, dans cet ordre) ; mêmes inventaires que T009.
  - **Fichiers** — `api/routes/workflow_proposals.py`, `api/proposal_stream.py` (`metadata`, `final`, `done`, entrée au journal, reste rendu), `services/workflows.py` (comptage partagé), `tests/run_parts.py`.
  - **Garde** — 50 workflows et budget contrôlés avant le modèle.
  - **Dépend de T009, T004. FR-5, FR-10, FR-18, FR-23, FR-24. AC-1, AC-2, AC-5, AC-13.**
- [ ] **T011** `backend` — Les autres fins : rejet, panne, arrêt, durée, droit retiré.
  - **Tests** — `api/test_workflow_proposals.py::test_two_wrong_answers_then_nothing`, `::test_second_answer_is_shown` ; `api/test_workflow_proposal_cost.py::test_provider_down_is_tried_twice`, `::test_refused_key_is_tried_once`, `::test_too_slow`, `::test_closed_page_counts_the_cut_call`.
  - **Fichiers** — `api/proposal_stream.py`, `api/routes/agents.py` (droit et modèle relus avant chaque appel).
  - **Dépend de T010. FR-4, FR-15, FR-25, FR-26. AC-6, AC-14, AC-15.**

**Fin de phase 3** — commit et push.

## Phase 4 — Sécurité

Ces tests visent du code déjà écrit. Un échec est un défaut à corriger dans le fichier fautif. Une fuite : s'arrêter et prévenir.

- [ ] **T012** `backend` — Droits et non-révélation.
  - **Tests** — (S) `api/test_workflow_proposal_rights.py::test_roles`, `::test_other_organization_does_not_exist`, `::test_model_receives_the_same_text_for_everyone` (Alice, Eve, Gina, puis « RH » supprimée), `::test_unreadable_bases_are_refused_alike`, `::test_confidential_base_restricts_the_launch`, `::test_right_lost_between_two_calls` ; `api/test_cross_org_ids.py`.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Garde** — nom de l'organisation ajouté au message.
  - **Dépend de T011. FR-18 à FR-21. AC-9, AC-10, AC-11.**
- [ ] **T013** `backend` — Injection, et accord jamais raccourci.
  - **Tests** — (S) `api/test_workflow_proposal_injection.py::test_obeying_model_gets_nothing` ; `api/test_workflow_proposals.py::test_saved_proposal_still_asks_for_agreement`.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Dépend de T011. FR-8, FR-14, FR-17, FR-22. AC-7, AC-8.**
- [ ] **T014** `backend` — Aucun contenu nulle part.
  - **Tests** — (S) `api/test_workflow_proposal_logs.py::test_every_outcome_is_logged_without_content` (un mot inventé par texte ; chaque issue de FR-28 ; journaux, erreurs, 422, exception du fournisseur, toutes les tables ; texte vide non journalisé), `::test_entry_is_invisible_from_globex`.
  - **Fichiers** — ces tests, `tests/run_parts.py`.
  - **Garde** — texte d'une exception journalisé.
  - **Dépend de T011. FR-27, FR-28. AC-16.**
- [ ] **T015** `backend` — Le coût jusqu'au bout.
  - **Tests** — (S) `api/test_workflow_proposal_cost.py::test_two_dearest_answers_stay_under_the_maximum`, `::test_rest_is_given_back`, `::test_guest_without_budget_gets_the_same_answer`, `::test_model_withdrawn`.
  - **Fichiers** — ce test.
  - **Dépend de T011. FR-4, FR-23, FR-24. AC-12, AC-13, AC-14.**

**Fin de phase 4** — commit et push.

## Phase 5 — L'interface

- [ ] **T016** `[P]` `frontend` — L'écran « Décrire votre besoin ».
  - **Tests** — `WorkflowDescribe.test.tsx` « modèle, coût et avertissements, rien pendant la saisie » ; « texte vide ou trop long : saisie intacte » ; « partielle, précisions, impossible » ; « refus : besoin gardé » ; « arrêter : rien ne s'affiche ».
  - **Fichiers** — `WorkflowDescribe.tsx`, `useProposal.ts`.
  - **Dépend de T003, T011. FR-2 à FR-4, FR-10, FR-12, FR-25. AC-1, AC-5, AC-13, AC-15.**
- [ ] **T017** `[P]` `frontend` — L'éditeur rempli, avec ses explications.
  - **Tests** — `WorkflowEditor.test.tsx` « proposition : étapes et réglages exacts, ni base ni modèle » ; « chaque phrase suit son étape, puis disparaît à l'enregistrement » (aucune n'est envoyée) ; « HTML, image et lien : texte brut, dit écrit par un modèle ».
  - **Fichiers** — `WorkflowEditor.tsx`, `StepCard.tsx`, `workflowDraft.ts`.
  - **Dépend de T003. FR-5 à FR-8, FR-22. AC-2, AC-3, AC-8.**
- [ ] **T018** `frontend` — Le départ, le retour et le clavier.
  - **Tests** — `WorkflowExamples.test.tsx` « décrire vient en premier » ; `WorkflowScreen.test.tsx` « retour confirmé, besoin gardé, nouvelle proposition » ; « clavier seul, annonces, focus » ; `agents/AgentsPanel.test.tsx` « un Invité n'a pas l'écran ».
  - **Fichiers** — `WorkflowScreen.tsx`, `WorkflowExamples.tsx`.
  - **Dépend de T016, T017. FR-1, FR-9, FR-12, FR-18, FR-29. AC-1, AC-4, AC-9, AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Clôture

- [ ] **T019** `backend` — L'outil de l'essai réel, **sans le lancer**.
  - **Test** — `test_proposal_trial.py::test_trial_stops_before_the_cap` (modèle factice : arrêt au premier refus de budget, aucune demande rejouée, fichier créé avant chaque demande).
  - **Fichiers** — `tests/live/proposal_trial.py`, `tests/live/test_workflow_proposals_live.py` (`RUN_LIVE=1` et `RUN_PROPOSAL_TRIAL=1`), dix besoins fictifs.
  - **Dépend de T011. FR-10, FR-11. Prépare AC-18.**
- [ ] **T020** `docs` — La documentation.
  - **Fichiers** — `docs/architecture.md`, `docs/backend/regles.md` (besoins et LangSmith), `docs/backend/structure.md`, `docs/frontend/regles.md`, `docs/commandes.md` ; une ligne « remplacé par la 021 » dans la spec 019 (Q3, FR-8).
  - **Preuve** — relecture. **Dépend de T018, T019.**
- [ ] **T021** `docs` — Clôture, par l'agent principal, dans cet ordre.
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

Rien encore.
