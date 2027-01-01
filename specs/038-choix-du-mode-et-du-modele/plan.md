---
spec: "038"
status: planned
created: 2026-12-30
---

# Plan 038 — Choix automatique du mode et du modèle

Décision d'architecture : [ADR-0030](../../docs/adr/0030-des-faits-puis-une-regle-pour-choisir.md).

## Approche

### P1. Paquet `app/agents/choice/` : des faits, puis une règle

- `facts.py` : `RecordFacts`, un outil seulement décrit au modèle. Champs fermés : `needs_documents`, `many_documents`, `comparison`, `several_criteria`, `deliverables` (0 à 10), `dependent_steps`, `calculation`, `file`, `web`, `clear`. Aucun champ de texte, aucun champ de mode ni de modèle.
- `rules.py` : `choose(facts, offered)`, pure. `RULES_VERSION = "choice-v1"`. Rend le mode, la règle (mot fermé), la force et la suite proposée.

  | Ordre | Condition | Mode | Règle |
  |---|---|---|---|
  | 1 | pas de faits, ou faits contradictoires | question | `fallback` |
  | 2 | pas claire | question (ou direct sans document), suite proposée : analyse ou Mission | `unclear` |
  | 3 | plusieurs livrables, étapes dépendantes, fichier ou web (le calcul seul, jusqu'à `choice-v3`) | mission | `several_steps` |
  | 4 | aucun document | direct | `no_document` |
  | 5 | plusieurs documents, synthèse ou comparaison | analysis | `several_documents` |
  | 6 | sinon | question | `one_answer` |

  La ligne 3 passe avant la ligne 4 : « Fais un Excel de ces chiffres » ne demande aucun document mais demande un fichier. Une demande peu claire ne part jamais en Mission.
- Contradiction : plusieurs documents sans besoin de document. Comparer deux ou trois documents n'en est pas une (jusqu'à `choice-v3`, si : « fais un Word qui compare Alpha et Beta » partait en simple question) : c'est une question, ou une Mission s'il faut un fichier.
- Missions coupées (`MISSIONS_ENABLED`) : la ligne 3 donne « analyse » si plusieurs documents, sinon « question », règle `mission_not_offered`, dite à l'écran.
- `reader.py` : un appel, sans second essai. La demande est coupée à 1 500 caractères (le début et la fin), échappée, dans sa zone. Sortie : ce qui reste sous 2 000 millionièmes de dollar après l'entrée comptée au maximum, 1 000 tokens au plus, 100 au moins ; sinon aucun appel. Raisonnement « low », chez Claude aussi. Abandon à 4 secondes. Toute erreur donne « pas de faits ».
- Agent caché `choice` dans `AGENTS` : même passage payant que les autres (ADR-0015).

Avec les prix du catalogue, Haiku 5.5 et Gemini 3.5 Flash-Lite tiennent dans la limite ; Gemini 3.8 Flash et au-dessus n'y tiennent pas.

### P2. Trois rangs

- Colonnes `fast_model_id`, `balanced_model_id`, `strong_model_id` de `organizations` : nulles, ou parmi les modèles permis (`CHECK`). Le même modèle peut servir à deux rangs : une petite organisation n'en a parfois que deux.
- `ModelRules.ranks`. `PUT /organization/models` reçoit `ranks` en entier. Retirer un modèle permis qui a un rang : 422, l'écran vide le rang.
- `rules.model_of(strength)` : le rang, sinon le défaut. L'identifiant passe par `decide(requested_model_id=…)` : retiré, incapable ou non permis pour le confidentiel donne le refus d'aujourd'hui, jamais un autre modèle.

### P3. `POST /api/choices`

Corps : demande, bases (0 à 10), `mode` et `model_id` facultatifs (choix de la personne). Réponse `ChoiceView` : mode, règle, qui a choisi, modèle, coût maximal et ce qu'il couvre, suite proposée, `needs_bases`.

- Permissions `agents:use`, et `knowledge_bases:use` si des bases sont données.
- `mode` donné : aucun appel, règle `person`.
- Confidentialité des bases : vaut aussi pour le modèle qui relève les faits. Non permis : pas d'appel, repli.
- Force du mode : direct et question, équilibré ; analyse, équilibré, ou fort si plusieurs critères ; Mission, voir P4.
- Coût : pour une question, le plus que ses appels peuvent coûter ; pour l'analyse et la Mission, la préparation, le plan donnant ensuite le sien ; pour une réponse directe, un appel, l'Assistant n'ayant pas de nombre d'appels fixe. L'écran nomme ce qui est couvert.
- Journal `agent.mode_chosen` : mode, règle, version, qui a choisi le mode et le modèle, modèles, coût. Aucun texte.

La conversation est ensuite créée par les routes d'aujourd'hui, avec l'agent du mode et le modèle rendu.

### P4. Un modèle par tâche

- `RunRequest.automatic` : au premier message, la conversation garde `automatic = true`. Les forces de l'organisation servent alors ; sinon un seul modèle, comme avant.
- `mission/crew.py` : `Crew(balanced, strong)`, deux entrées du catalogue : aucune tâche d'une Mission ne demande le rang rapide, une troisième entrée serait offerte et vérifiée sans jamais servir. L'équilibré de l'équipe est le modèle de la conversation ; `Crew.alone(entry)` pour un modèle choisi par la personne. `strength_of(plan, n)`, pure :

  | Travail | Force |
  |---|---|
  | Préparer et réviser le plan | fort |
  | Lire, calculer, rédiger, donner un avis | équilibré |
  | Dernière rédaction, 3 points attendus ou plus, plusieurs documents lus | fort (comparaison à plusieurs critères) |

- Coûts (`mission/cost.py`) : chaque fonction reçoit l'équipe. Avec `Crew.alone`, mêmes nombres qu'avant.
- `Meter.call` prend le prix du modèle reçu (`MeteredModel.entry`) ; un modèle nu garde celui du compteur.
- `still_permitted` vérifie toutes les entrées de l'équipe.
- Offre : nom du modèle par tâche, empreinte sur les deux entrées, et inchangée quand il n'y en a qu'une. À l'accord, `missions.models` garde les identifiants des tâches et celles refaites : l'historique ne dépend pas des rangs du jour.
- Question sur documents : la préparation de la recherche (008) prend le rang rapide s'il est utilisable ici, sinon le modèle affiché de la conversation.
- Analyse : un seul modèle pour toute l'analyse, celui de P3.

### P5. Refaire une fois, un rang au-dessus

Une tâche « Calculer » ou « Rédiger » dont le modèle a donné deux réponses inutilisables est refaite une fois avec le rang au-dessus, s'il est un autre modèle. Ni une panne, ni une limite, ni un droit perdu ne le permettent. Le coût maximal annoncé compte ce second essai ; s'il ne tient plus dans le reste, la tâche échoue comme aujourd'hui. L'étape porte `redone`, et l'écran le dit.

### P6. Journal et totaux

- `agent.run` ajoute `automatic`, `models` (identifiants utilisés) et `redone`.
- `GET /organization/usage` (`spending:manage`) : ce mois-ci, par mode et par ensemble de modèles, nombre et coût. Le choix lui-même est un mode à part, et la préparation d'un plan compte avec son exécution. Calculé en SQL sur le journal de l'organisation. Ni personne, ni demande.

### P7. Banc

- Modes `single-balanced`, `single-strong`, `automatic` : tous passent par le choix du mode ; seuls les modèles changent. Les trois rangs se donnent à `plan` (`--model`, `--fast`, `--strong`), sont annoncés et font partie des conditions comparées.
- « Une mission perdue » compte deux passages, la mesure ayant deux séries.
- `automatic_decision` : FR-12. `keeps` : FR-11.
- `requests.toml` : 40 demandes fictives et leur mode. `accepted` : FR-13. Commandes `plan` et `run` avec code, comme les missions.
- Trois réglages de l'opérateur, éteints :

  | Réglage | Effet | Mesuré par |
  |---|---|---|
  | `CONTEXT_CACHE` | début commun marqué pour Anthropic, compté au prix du cache ; Google le fait seul | mode `automatic-cache` |
  | `CONTEXT_SHARES` | part fixe des notes, passages et textes dans une rédaction | mode `automatic-shares` |
  | `CONTEXT_SUMMARY_TOKENS` | l'Assistant résume plus tôt | 5 longues conversations fictives (`conversations plan`, puis `run` avec code) |

  Le cache de Google et d'OpenAI est automatique : ses lectures restent comptées au prix plein, faute d'un prix confirmé dans le catalogue. Le coût affiché est donc un maximum, et `automatic-cache` est refusé si aucun des trois modèles n'est d'Anthropic. Un résumé garde toujours les 6 derniers messages tels quels.

  Documents, Analyste et Missions ne renvoient déjà que les derniers échanges : seul l'Assistant renvoie toute la conversation, d'où sa mesure à part.

### P8. Écran

- « Automatique » dans la liste des agents, premier des agents intégrés. Il n'est pas l'agent par défaut tant que FR-12 et FR-13 ne sont pas mesurés.
- Composeur : bases facultatives, modèle « Automatique » par défaut.
- Après l'envoi, une ligne : « Question sur documents · Gemini 4 Hydrogen · 0,03 $ au plus », la raison dans « Détails », et « Changer ». « Changer » ouvre deux listes, mode et modèle, avec « Automatique ».
- Changer refait la demande dans une nouvelle discussion, bases gardées. Rien n'est effacé dans l'historique.
- Bases manquantes : la ligne le dit, le choix des bases s'ouvre, le texte reste.
- Plan de Mission : le modèle de chaque tâche, seulement quand ils diffèrent. Tâche refaite : dit sur sa ligne.
- Écran « Modèles » : trois listes sous le tableau. Écran « Dépenses » : totaux par mode.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| V, modèles par le serveur | `decide()` reste la seule décision ; un rang n'est qu'une demande |
| X, organisations | Colonnes sur la ligne de l'organisation ; totaux filtrés par RLS et par requête |
| XI, droits | Aucun droit nouveau ; bases vérifiées avant l'appel qui relève les faits |
| XII, textes non fiables | Aucun fait ne nomme un modèle ; la règle ne lit aucun texte |
| Journaux | Mots fermés, identifiants, nombres |

## Écarts proposés à la spec

1. **Changer de mode ouvre une nouvelle discussion** : aujourd'hui une conversation garde son agent et son modèle (003, 009). La 040 les réunira.
2. **Coût d'une réponse directe** : un appel, pas un total, l'Assistant n'en ayant pas. L'écran le dit.
3. **Le même modèle peut avoir deux rangs.**
4. **Résumé des vieux échanges** : mesuré sur 5 longues conversations, pas sur les missions, qui n'ont pas d'historique.

## Tests par critère

| AC | Test |
|---|---|
| AC-1, AC-9 | `tests/agents/test_choice_rules.py`, `test_choice_reader.py` |
| AC-2 | `tests/api/test_choices.py`, `Automatic.test.tsx` |
| AC-3 | `test_choice_reader.py` |
| AC-4 | `tests/api/test_model_rules.py`, `tests/agents/test_mission_crew.py`, `tests/api/test_mission_crew.py` |
| AC-5 | `tests/agents/test_mission_crew.py` |
| AC-6 | `tests/api/test_choices.py`, `test_mission_crew.py` (dans `SECURITY`) |
| AC-7 | `tests/missions/test_automatic.py` |
| AC-8 | `tests/missions/test_requests.py` |
| AC-10 | `tests/api/test_choice_logs.py` (dans `SECURITY`), `test_usage.py` |
| AC-11 | `Automatic.test.tsx`, parcours au navigateur |

## Risques

| Risque | Réponse |
|---|---|
| Aucun modèle « rapide » assez peu cher | Repli dit à l'écran ; l'Admin range un modèle |
| Les faits mal relevés | 40 demandes, seuil de 34 ; « Changer » en un geste |
| Mission chez plusieurs fournisseurs | Montrés avant l'accord ; chacun permis pour les bases |
| L'automatique coûte plus que l'équilibré | FR-12 décide ; éteint par défaut |

Aucune dépendance nouvelle.
