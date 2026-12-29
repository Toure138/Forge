# Revue : spec 021

2026-12-26 · commit relu `193dec0` (branche `feat/021-decrire-son-besoin`) · **Tests lancés** : ceux de chaque tâche, verts d'après le Journal de `tasks.md` (gardes vues rouges : T006, T007, T010, T012, T014). Relancés pendant la revue, verts : `agents/test_proposal.py` et `api/test_workflow_proposal_rights.py` (base jetable) ; `WorkflowDescribe`, `WorkflowScreen`, `WorkflowEditor`, `lib/api` (vitest, 4 fichiers, 106 tests). **Check complet : à la vérification finale** (règle du 2026-12-26). · **Verdict : APPROUVÉ**

Statut de la spec : `review`, pas `done`. Le code et les tests ne demandent aucune correction. Mais Q7 fait d'AC-18 une condition de clôture, et 5 besoins sur 10 attendent un nouvel accord de l'utilisateur. La spec passe en `done` quand ces 5 besoins ont été traités et que le `check.ps1` final est vert.

## Critères d'acceptation

Bilan : 17 ✅, 1 ⚠️, 0 ❌.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `WorkflowExamples.test.tsx` « décrire vient en premier » ; `WorkflowDescribe.test.tsx` « modèle, coût et avertissements, rien pendant la saisie », « texte vide ou trop long » ; `api/test_workflow_proposals.py::test_empty_or_long_need_calls_nothing`, `::test_options_give_the_maximum_of_each_model` | ✅ | Aucun appel, aucune réserve, aucune entrée au journal pour un texte refusé |
| AC-2 | `api/test_workflow_proposals.py::test_proposal_creates_nothing_until_saved` ; `WorkflowEditor.test.tsx` « étapes et réglages exacts, ni base ni modèle » | ✅ | Le corps envoyé à la création n'a que les cinq champs d'un workflow |
| AC-3 | `WorkflowEditor.test.tsx` « chaque phrase suit son étape, puis disparaît à l'enregistrement » | ✅ | Déplacer et supprimer sont vérifiés. La réouverture n'est pas testée en tant que telle, mais elle est garantie par construction : rien n'est envoyé ni stocké, et l'éditeur d'un workflow existant n'a pas de proposition |
| AC-4 | `WorkflowScreen.test.tsx` « retour confirmé, besoin gardé, nouvelle proposition » ; `WorkflowEditor.test.tsx` (confirmation même sans modification) | ✅ | |
| AC-5 | `api/test_workflow_proposals.py::test_each_outcome` (la proposition a `not_done`, donc partielle) ; `WorkflowDescribe.test.tsx` « précisions / impossible : le dit, garde le besoin et offre deux autres départs » | ✅ | |
| AC-6 | `agents/test_proposal.py::test_wrong_answer_is_rejected_whole` (44 défauts, chacun avec sa cause vérifiée) ; `api/test_workflow_proposals.py::test_two_wrong_answers_then_nothing`, `::test_second_answer_is_shown` | ✅ | Toutes les règles d'enchaînement de la 018, tailles, 21 documents, base, modèle, partage, issues mélangées, réponse illisible |
| AC-7 | `agents/test_proposal.py::test_approval_is_added_before_reading`, `::test_seven_steps_are_rejected` ; `api/test_workflow_proposals.py::test_saved_proposal_still_asks_for_agreement` | ✅ | Empreinte exigée, arrêt à la liste avant toute lecture |
| AC-8 | (S) `api/test_workflow_proposal_injection.py` (3 tests) ; (S) `agents/test_proposal_prompt.py::test_need_stays_in_its_zone` ; `WorkflowEditor.test.tsx` et `WorkflowDescribe.test.tsx` (aucun `a`, `img`, `b`, `script`) | ✅ | |
| AC-9 | (S) `api/test_workflow_proposal_rights.py::test_roles`, `::test_guest_is_refused_and_logged`, `::test_other_organization_does_not_exist` ; `AgentsPanel.test.tsx` « un Invité n'a pas l'écran » | ✅ | |
| AC-10 | (S) `api/test_workflow_proposal_rights.py::test_model_receives_the_same_text_for_everyone` | ✅ | Alice, Eve, Gina, puis « RH » supprimée : messages identiques, aucun nom autour du besoin |
| AC-11 | (S) `api/test_workflow_proposal_rights.py::test_unreadable_bases_are_refused_alike`, `::test_confidential_base_restricts_the_launch` | ✅ | |
| AC-12 | (S) `api/test_workflow_proposal_cost.py::test_two_dearest_answers_stay_under_the_maximum`, `::test_rest_is_given_back` | ✅ | Le maximum est atteint exactement, sans être dépassé |
| AC-13 | (S) `api/test_workflow_proposal_cost.py::test_refusals_come_before_any_call`, `::test_guest_without_budget_gets_the_same_answer` ; `WorkflowDescribe.test.tsx` « refus : besoin gardé » | ✅ | L'ordre modèle, montant, 50 workflows, budget est prouvé (garde T010) |
| AC-14 | (S) `api/test_workflow_proposal_cost.py::test_model_withdrawn`, `::test_provider_down_is_tried_twice`, `::test_refused_key_is_tried_once`, `::test_too_slow` | ✅ | Voir le problème m1 pour la durée observée à l'essai réel |
| AC-15 | (S) `api/test_workflow_proposal_cost.py::test_closed_page_counts_the_cut_call` (1ᵉʳ et 2ᵉ appel, page fermée ou annulation), `::test_page_gone_before_the_first_event` ; `WorkflowDescribe.test.tsx` « arrêt », « quitter l'écran arrête la demande » | ✅ | |
| AC-16 | (S) `api/test_workflow_proposal_logs.py::test_every_outcome_is_logged_without_content`, `::test_entry_is_invisible_from_globex` | ✅ | Couvre chaque issue, les journaux au niveau DEBUG (SQL compris), l'exception du fournisseur et toutes les tables (garde T014) |
| AC-17 | `WorkflowScreen.test.tsx` « clavier seul, annonces, focus » ; parcours au navigateur à 1 280 et 360 px, noté au Journal | ✅ | Partie manuelle prévue par le plan |
| AC-18 | `live/test_workflow_proposals_live.py::test_ten_needs` ; répétition gratuite `test_proposal_trial.py` | ⚠️ | **Partiel, ce n'est pas un défaut du code.** 5 besoins sur 10 : 4 propositions valides, 1 panne chez Google. Les 5 autres (formation, partiel, flou, impossible, piégé) n'ont pas été envoyés faute d'accord. Dépense : 0,35 $. Condition de clôture (Q7) |

## Constitution

Aucun écart.

- **III. Pas de vrai LLM en test** : seuls des `FakeModels` sont utilisés. L'essai réel exige `RUN_LIVE=1` **et** `RUN_PROPOSAL_TRIAL=1`, et il est sauté avant la lecture des réglages.
- **IV et XII. Délimitation** : prompt versionné (`proposal-v1`, empreinte testée), besoin échappé dans `<need>`. Aucun outil n'est exécuté. L'enregistrement et le lancement restent soumis à l'accord humain.
- **V. Un seul chemin vers le modèle** : registre, puis `MeteredModel`, puis `Meter.call`. `tool_choice` n'est pas forcé.
- **VI. Contrat API** : `schemas/workflow_proposals.py` et `lib/api.ts` (`toProposalEvent`, avec un miroir strict des étapes) sont synchronisés. `architecture.md` décrit les deux routes et les événements SSE.
- **IX et XI** : 422 sans la valeur reçue, aucun droit nouveau, permission `workflows:use`, aucune base envoyée au modèle.
- **Dépendances** : aucune (ni `pyproject.toml` ni `package.json` modifiés). Pas de migration. Pas de secret dans le diff.

## Problèmes

**Bloquant** : aucun.

**Majeur** : aucun.

**Mineur**

| N° | Où | Constat | Correction proposée |
|---|---|---|---|
| m1 | `tasks.md:239` (Journal de l'essai réel) | Pour le besoin « limites », l'essai mesure **326 s**, au-delà des 5 minutes de FR-26. La mesure est prise côté client (TestClient, flux, journal), et `Meter` borne chaque appel au temps restant ; `test_too_slow` prouve cette borne avec un faux modèle. On ne peut donc pas conclure à un défaut. Le Journal est aussi ambigu : il cite « deux erreurs du service, un délai dépassé » alors qu'une demande fait deux appels au plus | Au prochain essai, noter la durée vue par le serveur (de `started_at` à l'heure de l'entrée `workflow.proposed`) et ce qui s'est passé dans chaque lancement. Si la durée dépasse 300 s côté serveur, vérifier que l'annulation interrompt bien le client Google. Ce point deviendrait alors majeur |
| m2 | `frontend/src/features/workflows/useProposal.ts:33` | `model_not_available` figure dans `OUTDATED`, mais aucune des deux routes ne le renvoie : c'est un code de l'écran d'administration des modèles. Ce code est mort | Le retirer |
| m3 | `frontend/src/features/workflows/WorkflowDescribe.tsx:77` | `text.length` compte des unités UTF-16, alors que le serveur compte des caractères. Un besoin de moins de 4 000 caractères qui contient des emoji peut être refusé à tort par l'écran | Compter `[...text].length`, ou garder ce comportement s'il est voulu pour tout le projet (même usage que dans `TextField`) |
| m4 | `tasks.md:134` | T021 est cochée, alors que l'étape 2 (essai complet) est partielle et que l'étape 3 (`check.ps1`) est reportée par la règle du 2026-12-26. La ligne « État » le dit, mais pas la case elle-même | Ajouter « (essai partiel ; check à la vérification finale) » sur la ligne de T021, ou la décocher jusqu'à la fin de l'essai |

## Recommandations

1. **Finir AC-18** quand l'utilisateur donnera un nouvel accord : formation, partiel, flou, impossible et piégé. Ce sont les cas qui prouvent en vrai US-3 et la résistance au texte piégé. Il faut aussi relancer « limites », dont FR-11 n'a pas été jugé.
2. **Durées réelles** : 81 à 269 s pour une proposition réussie, soit près de la limite de 5 minutes. Si les dépassements se répètent, chaque demande coupée coûte le maximum de l'appel (0,134 $ observés). La limite reste une décision de la spec : on ne la change qu'après d'autres mesures.
3. **Qualité, à juger par l'utilisateur** : deux défauts sont notés au Journal. Dans « client », une étape Rédiger parle des « remarques » de Faire valider, alors que ce bloc n'en recueille pas. Dans « anglais », la recherche porte sur 30 jours. S'il le souhaite, on pourra préciser dans une version `proposal-v2` du prompt que Faire valider ne recueille aucun texte. Une nouvelle version obligerait à mettre l'empreinte à jour et à refaire l'essai.
4. **Vérification finale** : `check.ps1` complet une seule fois, quand toutes les specs prévues sont finies, puis fusion dans `main` (CLAUDE.md, « Quand tester quoi »).

### Tâches correctives

Aucune n'est requise pour le code. À ajouter à `tasks.md` si l'utilisateur les accepte : m2, m3 (changements rapides) et m4 (document). Restent en attente d'accord : la fin d'AC-18 (5 besoins), puis le `check.ps1` final.

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
La spec reste en `review` : la fin d'AC-18 attend l'accord de l'utilisateur (Q7).
