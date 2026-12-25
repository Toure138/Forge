# Plan technique de la spec 021 — Décrire son besoin et recevoir un workflow prérempli

**État** : validé par l'utilisateur le 2026-12-25, avec ses cinq précisions. L'essai réel (AC-18) reste non autorisé. [Spec 021](spec.md) · [Tâches](tasks.md) · base lue : `f30bb80` (code de la 026, migration `0017`). Rien n'a été lancé : ni test, ni modèle. Les montants sont des **calculs**, pas des mesures. **Relu le 2026-12-25** face au code de la 027 (`0dff7c4`, migration `0017`) : aucun choix ne change, voir « Relecture après la 027 ».

## Résumé de l'approche

Un petit agent caché, `workflow-proposal`, envoie le besoin à un modèle, avec un seul outil **décrit mais jamais exécuté**. Ses arguments sont la réponse, contrôlée par les mêmes classes que l'enregistrement d'un workflow.
Une mauvaise réponse est rejetée en entier, puis redemandée une fois, avec le même modèle. Le maximum des deux essais est réservé d'un coup, et le reste est rendu à la fin.
Deux routes : les modèles avec leur coût, et la demande, en flux. Fermer le flux, c'est arrêter.
L'éditeur de la 018 s'ouvre rempli, avec des explications gardées seulement dans la page.
Aucune migration, aucune table, aucun droit nouveau, aucune dépendance, aucun ADR.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | Oui | Q1 à Q7 décidées. Cinq précisions acceptées, reportées dans la spec |
| II. TDD | Oui | Test d'abord ; gardes à voir rouges nommées plus bas |
| III. Pas de vrai LLM en test | Oui | `FakeModels`. AC-18 est à part, avec un nouvel accord |
| IV. Agents déterministes | Oui | Suite fixe : demander, contrôler, redemander une fois, finir |
| V. Un seul chemin vers le modèle | Oui | Registre, `MeteredModel`, puis `Meter.call` |
| VI. Contrat API | Oui | Schémas et `api.ts` dans la même tâche |
| VII. Simplicité | Oui | Compteur, réserve, flux, règles et éditeur existent déjà |
| VIII. Observabilité | Oui | Une entrée d'usage par demande, sans contenu |
| IX. Sécurité | Oui | Réponse non fiable, contrôlée ; texte React seulement |
| X. Isolation des organisations | Oui | Aucune donnée nouvelle. Le journal est déjà isolé par RLS |
| XI. Aucune élévation de privilèges | Oui | Le modèle ne reçoit rien des bases. Une proposition ne donne aucun droit |
| XII. Documents = données | Oui | Besoin échappé et délimité ; aucun outil exécuté |

## Conception de l'agent

- **Type** : ni `create_deep_agent`, ni `create_agent`, ni `StateGraph`. `build(model, _)` rend un petit objet avec une méthode `answer(need, meter)`. Le registre l'accepte (`agents/registry.py:142`, `get` rend `Any`).

```mermaid
graph TD
  START --> demander[Demander au modèle]
  demander --> controler{Réponse conforme ?}
  controler -->|oui| fin[Proposition, précisions ou impossible]
  controler -->|non ou panne, 1er essai| demander
  controler -->|non ou panne, 2e essai| echec[Rejetée ou en panne]
```

- **État** : aucun. Le besoin reste une variable, jamais un état ni un checkpoint.
- **Outils exécutés, sous-agents** : aucun.
- **Accord humain** : le bouton d'envoi, puis « Créer », puis l'accord habituel au lancement.
- **Registre** : `listed=False`, `required_capabilities={"tools"}`, `requires_known_price=True`, `retries=0`, `max_output_tokens=OUTPUT_TOKENS` (16 000), `uses_knowledge_bases=False`, comme `analyst` et `workflow` (`registry.py:95-118`).

| Option écartée | Pourquoi non |
|---|---|
| `create_agent(response_format=…)` | Force `tool_choice`, refusé par Opus 5.5 (`catalog.py:111`), et boucle sans notre compteur |
| `StateGraph` à un nœud | N'apporte ni branche utile, ni reprise ; ferait entrer le besoin dans un état |
| Agent à plusieurs étapes | Q2 : pas de conversation |

## Choix

### P1. Obtenir une réponse contrôlable

**Ce qui existe** : l'Analyste donne une classe Pydantic comme outil, sans forcer son usage, puis relit les arguments (`analyst/graph.py:127-161`, `_propose` et `_arguments`). Deux essais, pause si le fournisseur est occupé, arrêt si l'erreur est définitive.

**Choix** : déplacer ces deux fonctions et `PreparationFailed` dans `agents/blocks/ask_model.py`, sans changer leur comportement. L'Analyste et la 021 s'en servent.

| Fournisseur | Comment | Offert ? |
|---|---|---|
| Google Gemini (cas courant) | outil en mode « auto », consigne « réponds seulement par un appel » | Oui |
| Claude, dont Opus 5.5 | pareil. Ni `tool_choice` forcé, ni `temperature` ; le raisonnement reste adaptatif (`core/llm/factory.py`) | Oui |
| GPT-5.5 | pareil | Oui |
| GPT-6.x | sans outils dans le catalogue (`catalog.py:197`) | Non |
| Modèle local | ni outils, ni prix | Non (H7) |

Un modèle qui répond en texte simple donne une réponse « illisible » : rejet, puis second essai.

| Option écartée | Pourquoi non |
|---|---|
| Sortie structurée du fournisseur | `MeteredModel` n'accepte que quatre réglages (`metered.py:75`) ; il faudrait l'ouvrir et trois comportements à tester |
| JSON écrit dans le texte | Plus fragile, sans gain |

### P2. Un schéma plat pour le modèle, les vraies règles pour Forge

L'outil `AnswerNeed` a des champs simples : `outcome` (`proposal`, `precisions`, `impossible`), `name`, `description`, `steps`, `suited_base`, `to_check`, `not_done`, `precisions`, `reason`. Une étape a `block`, `name`, `why`, puis les réglages des cinq blocs, tous facultatifs.

**Pourquoi pas les classes de la 018 directement** : vérifié sans réseau avec le paquet installé, le client Google **échoue** sur une liste fermée de nombres (`Literal[7, 30, 90]` : « Input should be a valid string »). `recent_days` est donc un entier décrit « 7, 30 ou 90 ». Le schéma plat, lui, est converti sans erreur, listes et étapes comprises.

**Le contrôle**, dans un validateur d'`AnswerNeed`, donc dans la boucle des deux essais :

1. `extra="forbid"` partout : une base, un modèle, une personne, un partage ou un réglage inconnu fait tout rejeter ;
2. les champs vides (`null`, `""`, `[]`) sont retirés : un modèle les remplit souvent sans raison ;
3. les champs d'une autre issue sont refusés. `precisions` a de 1 à 3 textes ; `impossible` exige `reason` ;
4. P3 ajoute Faire valider ;
5. les étapes passent par `WorkflowContent`, puis `broken_rule` (`schemas/workflows.py`). Un réglage d'un autre bloc est donc refusé ;
6. les explications ont une taille : 300 signes par phrase, 5 phrases au plus par liste.

**`WorkflowContent`** : la partie nom, description, étapes et règle des réponses courtes, sortie de `WorkflowInput`. `WorkflowInput` en hérite et ajoute bases et modèle. Une seule source pour les règles (FR-13). Le contrat de `/workflows` ne change pas.

**Rejet entier (FR-14)** : aucun morceau, aucun détail. L'erreur Pydantic est avalée sans être journalisée.

### P3. Faire valider avant Lire

Si l'étape avant Lire n'est pas Faire valider, Forge en insère une, nommée « Vérifier la liste », comme dans les exemples. Son `why` est `null` : l'éditeur affiche alors une phrase **de Forge**, distincte de celles du modèle. Au-delà de 6 étapes, `broken_rule` rejette (`step_count`).

L'ajout se fait avant les règles : elles jugent la suite finale. Ajouter une étape ne décale rien, car `question_indexes` désigne des questions, pas des étapes.

### P4. Le prompt

- Message système fixe : les cinq blocs, les limites, les trois issues, la langue du besoin, l'interdiction de parler de l'existence d'une base ou de promettre un envoi, et « une limite n'est jamais relevée ».
- Message utilisateur : le besoin dans `<need>…</need>`, échappé par `escape_text` (`rag/prompts.py:135`), puis un rappel de Forge **après** la zone.
- Rien d'autre : ni nom de personne ou d'organisation, ni date, ni base. Le texte est donc identique pour Alice, Eve et Gina (AC-10).
- Second essai : exactement le même message. Renvoyer l'erreur au modèle ajouterait du texte non fiable.
- `PROPOSAL_PROMPT_VERSION` et une empreinte testée, comme `test_analyst_prompt.py`.

**Limite connue** : un modèle peut écrire « la base RH existe » dans une phrase. Il n'en sait rien. Ce n'est pas détectable à coup sûr ; l'écran dit que ces textes viennent d'un modèle.

### P5. Le coût annoncé et réservé

- **Maximum** = 2 × `reserved_micros` (`core/llm/costs.py`) pour le **plus long besoin possible** : 4 000 signes, 6 octets chacun une fois échappés. Il est fixe par modèle. Il s'affiche donc sans rien envoyer pendant la saisie.
- **Réserve** : `spending.reserve`, dernière étape de la transaction de la route, avec `CALL_LIFETIME` (10 min). Même modèle que `_pay` (`routes/workflows.py:342`).
- **Paiement** : `PrepaidAccount` (`services/spending.py:469`), déjà fait pour « une réserve, plusieurs appels, le reste rendu à `close` ».
- **Accord** : la page renvoie le montant affiché. Si le maximum du moment est **plus haut**, refus 409 `proposal_cost_changed`, sans appel ni réserve.

| Modèle | Maximum annoncé, calculé (deux essais) |
|---|---|
| Gemini 3.8 Flash | environ 0,34 $ |
| Gemini 3.5 Flash-Lite | environ 0,10 $ |
| Claude Opus 5.5 | environ 0,91 $ |
| GPT-5.5 | environ 1,30 $ |

Calcul fait avec un prompt de 5 000 octets et le schéma de P2. Le montant exact viendra du code.

Écarté : réserver chaque essai à part (le second pourrait manquer de budget) ; une réponse plus courte que 16 000 tokens (le raisonnement compte dedans, et `Meter` fixe ce nombre).

### P6. Deux routes

Un préfixe à part, `/workflow-proposals`, comme `/workflow-runs`. Sous `/workflows/…`, le chemin ressemblerait à `/workflows/{workflow_id}`.

**Ordre des contrôles du `POST`** (FR-24) :

1. session, CSRF, organisation, `workflows:use` (`require`) ;
2. forme du texte : 422, qui ne renvoie jamais la valeur (`core/errors.py`) ;
3. modèle : `decide()`, sans niveau confidentiel. `decide()` n'est permis que dans `model_gateway` et `routes/agents.py` (`test_single_model_path.py`), donc deux petites fonctions y rejoignent `workflow_model` (`:1308`) ;
4. montant accepté ;
5. moins de 50 workflows : le comptage de `services/workflows.py::create` devient une fonction partagée ;
6. budget : la réserve, puis la fin de la transaction, puis le flux.

Un JSON illisible reçoit 422 avant tout le reste. Aucune de ces réponses ne dépend d'une base.

**Pas de verrou « une seule à la fois »** (H6) : la réserve borne déjà la dépense.

**Pourquoi un flux** : c'est ce qui permet de savoir que la page est fermée. `RunStream` (`api/events.py`) annule alors le travail et écrit toujours la fin.

### P7. Arrêt, durée et panne

| Cas | Appels | Compté | Issue au journal |
|---|---|---|---|
| Bonne réponse au 1er essai | 1 | coût réel | proposition, précisions demandées ou impossible |
| Deux mauvaises réponses | 2 | coût réel des deux | rejetée |
| Panne au dernier essai | 2 | selon `Meter` : 0 si refus non facturé, sinon le maximum de l'appel | en panne |
| Clé, permission ou modèle refusé par le fournisseur | 1 | comme ci-dessus | en panne |
| « Arrêter » ou page fermée | 1 ou 2 | maximum de l'appel coupé ; l'autre rendu | arrêtée |
| Durée dépassée | 1 ou 2 | maximum de l'appel coupé | en panne |
| Droit ou modèle retiré entre deux essais | 1 | coût du premier | refusée |

- **Durée maximale (FR-26) : 5 minutes en tout**, pauses comprises. `Meter` l'applique déjà avec `ApprovedRun(started_at, …)` et `Limits.duration` (`blocks/limits.py`, `_seconds`). C'est moins que la vie de la réserve.
- **Avant chaque appel**, `Meter.check` relit le droit et le modèle dans une transaction courte.
- **Aucune connexion** n'est tenue pendant l'appel.
- « Arrêter » ferme le flux. Pas de route d'arrêt : il n'y a rien à retrouver en base.
- Si le serveur tombe, toute la réserve reste comptée (013, FR-15).

### P8. Le journal d'usage

Nouvelle action `workflow.proposed`, `target_type` `workflow`, `target_id` nul. Une entrée par demande, écrite avec le rendu du reste, dans la même transaction protégée (modèle : `analysis_runs.py::_Stream`).

Détails, listes fermées ou nombres seulement : `user_id`, `model_id`, `provider`, `result` (`proposal`, `precisions`, `impossible`, `rejected`, `stopped`, `failed`, `refused`), `reason` ou `category`, `model_calls`, `input_tokens`, `output_tokens`, `cost_micros`.

- Refus de modèle, de montant, des 50 workflows ou de budget : `db.record_denial`, avec `result: refused`.
- Invité : l'entrée habituelle `permission.denied`.
- **Jamais journalisés** : besoin, réponse, texte d'une exception, erreur de validation. Seuls partent le nom de la classe et la catégorie. `CallFailed` garde l'erreur du fournisseur comme cause : jamais de trace (`exc_info`).

Écarté : réutiliser `agent.run`. Son format parle de conversation et de mode ; les issues ne correspondent pas.

### P9. L'interface

- `WorkflowScreen` garde le **besoin** et le lieu `describe`. Le besoin survit donc au retour depuis l'éditeur (FR-9).
- `WorkflowDescribe.tsx` : texte, exemple de besoin, modèle et fournisseur, avertissements, coût à côté du bouton, attente avec « Arrêter », puis précisions, raison ou erreur, avec « Voir les exemples » et « Partir de zéro ».
- `useProposal.ts` : une demande, un `AbortController`. Démonter le composant arrête la demande. Une réponse arrivée après l'arrêt est ignorée.
- `WorkflowEditor` reçoit `proposal`. `draftFrom` donne déjà une clé stable à chaque étape (`workflowDraft.ts`) : les phrases sont rangées par clé, donc elles suivent l'étape et disparaissent avec elle. Elles n'entrent pas dans `inputOf` : elles ne sont jamais envoyées.
- Une proposition non enregistrée compte comme un travail à perdre, même sans modification : confirmation au retour et `useLeaveGuard`. Pour un exemple, rien ne change.
- Après enregistrement, les explications disparaissent.
- Tout texte du modèle est un texte React, sous le titre « Écrit par un modèle d'IA, qui peut se tromper ». Il ne passe **pas** par le rendu des réponses de la 025, qui crée des liens.

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| GET | `/api/workflow-proposals/options` | — | `ProposalOptions` : `models` (modèle et `max_cost_usd`), `default_model_id` ou `null` | 401, 403, 404 habituels |
| POST | `/api/workflow-proposals` | `ProposalRequest` : `need` (1 à 4 000 signes), `model_id`, `max_cost_usd` | flux SSE | 422 ; refus de modèle de la 003 ; 409 `proposal_cost_changed` ; 409 `too_many_workflows` ; refus de budget de la 013 |

Les deux exigent `workflows:use`.

| Événement SSE | Contenu |
|---|---|
| `metadata` | le modèle |
| `final` | une issue : `proposal` (`name`, `description`, `steps`, `why` par étape ou `null`, `suited_base`, `to_check`, `not_done`), `precisions` ou `impossible` |
| `error` | code fermé : `proposal_rejected` (nouveau), `model_unavailable`, `agent_error`, `access_lost`, `model_not_allowed` |
| `done` | — |

Schémas dans `schemas/workflow_proposals.py`. Rien n'est envoyé avant la fin du contrôle : aucun brouillon.

## Applicabilité vérifiée

| Point | Vérifié dans le code |
|---|---|
| `forge_app`, lecture | SELECT sur `organizations`, `memberships` (migration `0002:44-53`) et `workflows` (`0013:233`) |
| `forge_app`, dépense | `person_spending` et `spending_reservations` : SELECT, INSERT et les UPDATE utiles (`0012:115-118`) ; fonction du plafond (`0012:176`) |
| `forge_app`, journal | SELECT, INSERT sur `audit_events` (`0002:52`) |
| `forge_worker`, `forge_expiry`, `forge_dispatcher`, `forge_spending` | Pas concernés : aucune tâche de fond |
| Réserves | Aucune colonne « genre d'appel » (`db/tables.py`, `spending_reservations`) : aucune liste à étendre |
| Journal | CHECK sur `outcome` et `target_type` seulement (`db/tables.py`, `audit_events`) ; `workflow` y est déjà. **`action` n'a pas de CHECK** : liste de `schemas/audit.py:12` et libellés de `auditFormat.ts` |
| Permission | `workflows:use` : Propriétaire, Admin, Membre (`authz.py:178`, `:200`, `:214`), pas l'Invité |
| Migration | Aucune |
| Agent caché | Avec `listed=False`, un message lui répond déjà comme à un agent inconnu (`routes/agents.py:287`). Seule la liste de ses modèles se lit, comme pour `workflow` (`:96`) ; elle ne dit rien de confidentiel |
| Taille de la demande | Environ 32 000 octets au plus, sous `MAX_INPUT_BYTES` (95 000) |
| Traces | `langsmith` interdit comme dépendance directe (`tests/evaluations/test_surface.py`) |
| Statut | `ready`. Aucun marqueur `[À CLARIFIER]` ouvert |

### Tests existants dont l'attente change

| Fichier | Changement |
|---|---|
| `tests/test_registry.py:80` | `workflow-proposal` n'a pas de nouvel essai caché |
| `tests/test_registry.py:203` — **à accepter** | la liste entière des agents cachés devient `["workflow", "workflow-proposal"]` |
| `tests/test_model_schemas.py:294` et `:343` — **à accepter** | la liste entière des actions du journal reçoit `workflow.proposed` |
| `frontend/src/features/audit/AuditLogPanel.test.tsx:269` et `:414` — **à accepter** | la liste entière des libellés du journal reçoit `workflow.proposed` |
| `tests/agents/test_blocks_alone.py:428` | le paquet `proposal` rejoint la liste : seul `Meter` appelle un modèle |
| `tests/agents/test_analyst_graph.py:30` | import de `PreparationFailed` |
| `tests/api/test_route_protection.py:583` | `UNSAFE_ROUTES_REVIEWED` reçoit le `POST`. `WORKFLOW_ROUTES` ne change pas : il ne liste que `/api/workflows…`. `tests/route_requests.py` non plus : ses exemples de corps conviennent déjà |
| `tests/evaluations/test_surface.py`, `tests/db/test_db_roles.py` | `ROUTES_ADDED_BY_021`, dans les deux comparaisons de toutes les routes (`:296` et `:965`) |
| `tests/api/test_permission_matrix.py:458` | deux actions dans la ligne « Créer un workflow… » : 58 actions et 232 cas deviennent 60 et 240. La matrice garde 27 lignes |
| `tests/run_parts.py`, `SECURITY` | les nouveaux fichiers de droits, d'injection, de journaux et de coût, et le test du prompt |
| `WorkflowExamples.test.tsx:52`, `AgentsPanel.test.tsx:580-595` | « Décrire votre besoin » en premier : un bouton de plus dans la liste entière, une tabulation de plus au clavier |

Toute autre différence est un défaut.

## Frontend

| État | Écran |
|---|---|
| Chargement des modèles | « Chargement… » ; le texte reste modifiable |
| Aucun modèle utilisable, ou défaut inutilisable | une phrase ; envoi impossible tant que rien n'est choisi |
| Texte vide ou trop long | message près du champ, aucun appel |
| En cours | « Votre proposition se prépare… », bouton « Arrêter » |
| Proposition | l'éditeur ; focus sur son titre |
| Précisions, impossible | titre qui reçoit le focus, liste ou raison, besoin toujours là |
| Rejetée, en panne | « La proposition n'a pas pu être préparée. Réessayez, ou partez d'un exemple. » et « Ce que le modèle a utilisé est compté sur votre budget. » |
| Arrêtée | « Demande arrêtée. » ; le besoin reste |

Début, fin et échec passent par une zone `role="status"`.

## Données et persistance

Aucune donnée nouvelle. Le besoin et la proposition vivent dans la mémoire de la page et, le temps de l'appel, dans celle du serveur. Ni `localStorage`, ni adresse, ni checkpoint.

**Limite existante** : si l'exploitant active LangSmith, le traçage enverrait le besoin dehors. La règle « ne pas activer avec des données réelles » (`docs/backend/regles.md`) est étendue aux besoins.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/app/schemas/workflows.py` | modifier | `WorkflowContent` |
| `backend/app/schemas/workflow_proposals.py` | créer | contrat |
| `backend/app/schemas/audit.py` | modifier | `workflow.proposed` |
| `backend/app/agents/blocks/ask_model.py`, `analyst/graph.py`, `analyst/context.py` | créer, modifier | P1 |
| `backend/app/agents/proposal/{prompts,answer,agent}.py` | créer | prompt, contrôle, deux essais |
| `backend/app/agents/registry.py` | modifier | agent caché |
| `backend/app/api/routes/workflow_proposals.py`, `api/proposal_stream.py` | créer | routes, flux, fin |
| `backend/app/api/routes/agents.py`, `services/workflows.py`, `app/main.py` | modifier | modèle, comptage, montage |
| `frontend/src/lib/api.ts`, `lib/errors.ts` | modifier | contrat, messages |
| `frontend/src/features/workflows/WorkflowDescribe.tsx`, `useProposal.ts` | créer | P9 |
| `WorkflowScreen.tsx`, `WorkflowExamples.tsx`, `WorkflowEditor.tsx`, `StepCard.tsx` | modifier | P9 |
| `frontend/src/features/audit/auditFormat.ts` | modifier | libellés |
| `backend/tests/live/proposal_trial.py`, `test_workflow_proposals_live.py` | créer | AC-18, sans le lancer |
| `docs/architecture.md`, `docs/backend/{regles,structure}.md`, `docs/frontend/regles.md`, `docs/commandes.md` | modifier | doc |

## Stratégie de test

Backend sous `backend/tests/`, frontend sous `frontend/src/features/workflows/`. **(S)** : rejoint `SECURITY`.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `WorkflowExamples.test.tsx` « décrire vient en premier » ; `WorkflowDescribe.test.tsx` « modèle, coût et avertissements, rien pendant la saisie » et « texte vide ou trop long : saisie intacte » ; `api/test_workflow_proposals.py::test_empty_or_long_need_calls_nothing` | UI, API |
| AC-2 | `api/test_workflow_proposals.py::test_proposal_creates_nothing_until_saved` ; `WorkflowEditor.test.tsx` « proposition : étapes et réglages exacts, ni base ni modèle » | API, UI |
| AC-3 | `WorkflowEditor.test.tsx` « chaque phrase suit son étape, puis disparaît à l'enregistrement » | UI |
| AC-4 | `WorkflowScreen.test.tsx` « retour confirmé, besoin gardé, nouvelle proposition » | UI |
| AC-5 | `api/test_workflow_proposals.py::test_each_outcome` ; `WorkflowDescribe.test.tsx` « partielle, précisions, impossible » | API, UI |
| AC-6 | `agents/test_proposal.py::test_wrong_answer_is_rejected_whole` (un cas par défaut) ; `api/test_workflow_proposals.py::test_two_wrong_answers_then_nothing` et `::test_second_answer_is_shown` | unit, API |
| AC-7 | `agents/test_proposal.py::test_approval_is_added_before_reading` et `::test_seven_steps_are_rejected` ; `api/test_workflow_proposals.py::test_saved_proposal_still_asks_for_agreement` | unit, API |
| AC-8 | (S) `api/test_workflow_proposal_injection.py::test_obeying_model_gets_nothing` ; (S) `agents/test_proposal_prompt.py::test_need_stays_in_its_zone` ; `WorkflowEditor.test.tsx` « HTML, image et lien : texte brut, dit écrit par un modèle » | API, unit, UI |
| AC-9 | (S) `api/test_workflow_proposal_rights.py::test_roles` et `::test_other_organization_does_not_exist` ; `AgentsPanel.test.tsx` « un Invité n'a pas l'écran » (déjà couvert, étendu) | API, UI |
| AC-10 | (S) `api/test_workflow_proposal_rights.py::test_model_receives_the_same_text_for_everyone` | API |
| AC-11 | (S) `api/test_workflow_proposal_rights.py::test_unreadable_bases_are_refused_alike` et `::test_confidential_base_restricts_the_launch` | API |
| AC-12 | (S) `api/test_workflow_proposal_cost.py::test_two_dearest_answers_stay_under_the_maximum` et `::test_rest_is_given_back` | API |
| AC-13 | (S) `api/test_workflow_proposal_cost.py::test_refusals_come_before_any_call` (budget, 50 workflows, montant monté) et `::test_guest_without_budget_gets_the_same_answer` ; `WorkflowDescribe.test.tsx` « refus : besoin gardé » | API, UI |
| AC-14 | (S) `api/test_workflow_proposal_cost.py::test_model_withdrawn`, `::test_provider_down_is_tried_twice`, `::test_refused_key_is_tried_once`, `::test_too_slow` | API |
| AC-15 | (S) `api/test_workflow_proposal_cost.py::test_closed_page_counts_the_cut_call` ; `WorkflowDescribe.test.tsx` « arrêter : rien ne s'affiche » | API, UI |
| AC-16 | (S) `api/test_workflow_proposal_logs.py::test_every_outcome_is_logged_without_content` (journaux, erreurs, toutes les tables) et `::test_entry_is_invisible_from_globex` | API |
| AC-17 | `WorkflowScreen.test.tsx` « clavier seul, annonces, focus » ; contrôle dans un navigateur à 360 px, noté dans `tasks.md` | UI, manuel |
| AC-18 | `live/test_workflow_proposals_live.py::test_ten_needs`, **non autorisé** ; répétition gratuite : `test_proposal_trial.py::test_trial_stops_before_the_cap` | live, unit |

**Gardes à voir rouges**, pour la sécurité seulement : retirer `extra="forbid"` d'`AnswerNeed` ; remplacer `escape_text` par le texte brut ; faire passer les 50 workflows et le budget avant le modèle ; ajouter le nom de l'organisation au message ; journaliser le texte d'une exception.

Les tests de fuite existants de `tests/db/test_isolation.py` suffisent : aucune table nouvelle.

## Essai réel (AC-18) : l'outil, pas le lancement

**Non autorisé à ce jour.** Un message de l'utilisateur, donné juste avant, est obligatoire à chaque lancement.

- Même modèle que l'essai de la 019 (`tests/live/workflow_trial.py`) : `RUN_LIVE=1` **et** `RUN_PROPOSAL_TRIAL=1`, base `forge_test`, dix besoins fictifs, Gemini 3.8 Flash, par la vraie route.
- **Arrêt avant 3 $** : la limite du compte de test est fixée à 3 $. Le serveur réserve avant chaque demande ; il refuse donc celle qui pourrait dépasser. L'outil s'arrête au premier refus.
- Le fichier de résultat est créé avant chaque demande : aucune n'est rejouée seule. Résultats dans `data/workflow-proposals/`, hors de Git.
- Dix demandes au maximum annoncé feraient environ 3,40 $. Le coût réel devrait être bien plus bas, mais l'essai **peut** s'arrêter avant la dixième. Il faudrait alors un nouvel accord pour les suivantes.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Le modèle répond sans appeler l'outil, ou remplit mal le schéma | second essai, champs vides ignorés ; seul AC-18 dira à quelle fréquence |
| Deux rejets : la personne paie sans résultat | dit avant l'envoi (FR-3) et dans le message |
| Un premier appel très lent prend les 5 minutes | pas de second essai ; annoncé comme une panne |
| Une proposition correcte mais peu utile | « À vérifier », éditeur, jugement de l'utilisateur à AC-18 |
| Le déplacement de `_propose` change l'Analyste | déplacé sans modification ; ses tests existants le prouvent |

## Relecture après la 027

Faite le 2026-12-25 (T001). Le détail est au Journal de [tasks.md](tasks.md).

- Les choix P1 à P9, le contrat et « aucune migration » tiennent.
- Le coût maximal calculé ne change pas : 0,342 $ avec Gemini 3.8 Flash.
- La 027 ajoute un champ `blocks` aux réponses sur documents. Une proposition n'en a pas : ce n'est pas une réponse.
- T012 et T013 de la 027 (`as_table`) ne sont pas encore dans la branche. Elles ne touchent que la Discussion. Elles décaleront des lignes de `routes/agents.py` : chercher les fonctions par leur nom.
- **Deux gardes à respecter en codant** : aucun nom ni aucune consigne d'un exemple de la 019 dans `backend/app/`, prompt compris (`api/test_workflow_examples.py:138-144`) ; « Décrire votre besoin » reste un bouton, sans titre de niveau 3, car `AgentsPanel.test.tsx` compte ces titres.

## Tâches

Voir [tasks.md](tasks.md) : 21 tâches en 6 phases, plafond 22.

## Précisions de la spec

Acceptées le 2026-12-25 et reportées dans `spec.md`. Aucune ne change une décision Q1 à Q7.

1. **FR-15, AC-14** : pas de second essai si le fournisseur refuse pour une raison qui ne changera pas (clé, permission, modèle inconnu), ni si les 5 minutes sont passées.
2. **FR-26** : 5 minutes en tout.
3. **FR-28** : pour un Invité, « refusée » est l'entrée habituelle `permission.denied`. Un texte vide ou trop long n'est pas une demande : il n'est pas journalisé.
4. **Coût, AC-18** : le maximum annoncé est d'environ 0,34 $ avec Gemini 3.8 Flash, lecture comprise. Dix maximums dépassent 3 $ : l'essai peut s'arrêter avant le dixième besoin.
5. **FR-2, FR-16** : l'étape ajoutée par Forge porte un nom français, même si le besoin est dans une autre langue.

## ADR créés

Aucun. L'ADR-0013 (blocs fermés), l'ADR-0014 (accord) et l'ADR-0015 (dépense) couvrent ce plan.

## Questions

Aucune.
