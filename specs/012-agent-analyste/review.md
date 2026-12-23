# Revue : spec 012 — Agent Analyste

Date : 2026-12-23 · Commit relu : `71577cd` (base : `82f7353`) · **Verdict : APPROUVÉ**, avec 1 problème important non bloquant et 4 problèmes mineurs

**check.ps1** : pas relancé pendant cette revue, à la demande de l'agent qui l'a commandée. Résultat transmis pour ce code : tout vert, 4 415 tests backend réussis, 54 sautés (`live`, `models`, `infra`), 710 tests frontend réussis.

**Ce que la revue a fait elle-même** :

- lecture du code, de la migration 0011, des tests cités ci-dessous et de la documentation modifiée ;
- 336 tests backend ciblés et 74 tests d'interface relancés : tous verts ;
- 8 modifications de contrôle, en mémoire seulement : chaque fois, un test prévu échoue ;
- 6 sondes contre la vraie base de test, avec un modèle factice, et un calcul du coût avec les prix du catalogue. Elles sont restées hors du dépôt.

Aucun fichier du dépôt n'a été modifié, sauf celui-ci.

## Critères d'acceptation

Fichiers de test, abrégés dans le tableau :

- **plan**, **runs**, **limits**, **rights**, **logs** : `backend/tests/api/test_analyst_<nom>.py`
- **service** : `backend/tests/services/test_analyses.py`
- **access** : `backend/tests/services/test_document_access.py`
- **blocs** : `backend/tests/agents/test_blocks_<nom>.py`
- **interface** : `frontend/src/features/chat/<nom>.test.tsx`

« Garde retirée » : la protection a été enlevée en mémoire pendant cette revue, et le test a bien échoué.

| Critère | Preuve | Résultat |
|---|---|---|
| AC-1 | plan `test_plan_shows_everything_and_refusal_calls_nothing` ; interface `PlanCard` | ✅ Couvert |
| AC-2 | runs `test_removed_document_never_reaches_the_model` | ✅ Couvert |
| AC-3 | plan `test_approval_is_single_use_and_bound_to_the_plan` ; service `test_concurrent_approvals_start_one_analysis` | ✅ Couvert, garde retirée |
| AC-4 | plan `test_nothing_matching_gives_no_plan` (base vide, aucun choix) | ✅ Couvert |
| AC-5 | runs `test_only_read_and_readable_passages_are_cited` ; interface `AnalystConversation` (ouverture) | ✅ Couvert, garde retirée |
| AC-6 | runs `test_long_and_failing_documents_are_reported`, `test_calls_refused_by_the_provider_are_not_counted` | ✅ Couvert quand le coût de l'échec est connu. Sinon : problème 1 |
| AC-7 | interface `RichText`, et `AnalystConversation` « texte, nom et reformulation piégés » | ✅ Couvert |
| AC-8 | limits `test_each_limit_stops_reading_and_is_named` (6 limites), `test_gemini_reasoning_counts_in_the_announced_maximum` ; blocs `limits::test_cost_never_exceeds_the_maximum` | ✅ Couvert, avec un modèle factice |
| AC-9 | runs `test_stop_and_disconnect_end_the_analysis` (8 cas), `test_progress_is_shown_before_each_document` ; interface `AnalystConversation` | ✅ Couvert, garde retirée |
| AC-10 | plan `test_guest_is_refused_and_logged`, `test_second_analysis_is_refused` ; interface `ChatPanel` | ✅ Couvert |
| AC-11 | rights `test_foreign_documents_never_reach_model_plan_or_result` ; access `test_only_readable_documents_are_listed_counted_or_read` | ✅ Couvert, garde retirée |
| AC-12 | rights `test_hidden_drive_document_is_undetectable` (interdit, puis Google muet) | ✅ Couvert, avec un Drive simulé |
| AC-13 | rights `test_lost_base_is_neither_read_nor_used` (5 cas) | ✅ Couvert, garde retirée |
| AC-14 | rights `test_unusable_model_is_refused_before_any_call` | ✅ Couvert |
| AC-15 | rights `test_base_turned_confidential_stops_the_analysis` (2 cas) | ✅ Couvert, garde retirée |
| AC-16 | rights `test_obedient_model_cannot_follow_a_document` ; blocs `prompts::test_document_texts_stay_in_their_zone` | ✅ Couvert. Prouve l'isolement, pas la conduite d'un vrai modèle |
| AC-17 | rights `test_analysis_of_another_person_looks_missing` ; service `test_plan_of_another_person_is_not_found`, `test_only_its_person_can_stop_it` | ✅ Couvert |
| AC-18 | `backend/tests/db/test_isolation.py::test_new_tables_leak` (les 2 tables), `test_shown_plan_cannot_be_rewritten` | ✅ Couvert |
| AC-19 | logs `test_nothing_of_a_document_is_kept` (toutes les tables) ; plan `test_follow_up_is_understood_and_needs_a_new_plan` ; service `test_history_keeps_requests_without_result` | ✅ Couvert |
| AC-20 | logs `test_every_outcome_is_logged_without_content`, `test_closed_page_leaves_no_content_in_the_logs` | ✅ Couvert. Cas particulier : problème 4 |
| AC-21 | blocs `alone::test_each_block_refuses_by_itself`, `test_approval_refuses_by_itself`, `test_only_the_meter_calls_a_model` | ✅ Couvert |

## Exigences fonctionnelles

| Exigences | Constat |
|---|---|
| FR-1 à FR-6 | Conformes. L'accord ne reçoit que des identifiants de documents du plan. |
| FR-7 à FR-10 | Conformes. |
| FR-11, FR-13, FR-14 | Conformes. |
| FR-12 | Conforme dès qu'un document a été lu. Si une limite est atteinte avant la première lecture, il n'y a pas de résultat et la limite n'est pas nommée à l'écran (problèmes 1 et 2). |
| FR-15 à FR-20 | Conformes. |
| FR-21 à FR-23 | Conformes. |
| FR-24 | Conforme, sauf un cas rare (problème 4). |
| FR-25 | Conforme. |

## Correction récente : la limite « volume » après l'accord

`backend/app/services/analyses.py`, fonction `approve`. **La correction est juste.**

- `volume` disparaît si aucun document **gardé** n'est coupé, et reste sinon.
- Les autres limites du plan (`documents`, `searches`) restent, car elles restent vraies.
- Le calcul se fait sous le verrou, avant le passage à `running`, sur des tailles que l'API ne peut pas modifier.
- Le résultat, la base et le journal reçoivent la même liste.
- `test_volume_is_a_limit_only_with_a_document_it_cuts` échoue si l'on remet l'ancienne liste, et aussi si le calcul porte sur tous les documents du plan.

L'écran du plan, lui, ne suit pas ce calcul (problème 3).

## Sécurité, constitution et ADR

- **Constitution** : aucun écart. Pas de vrai modèle en test, modèles construits par `get_chat_model()`, `decide()` appelée par la route seule, pas de secret, pas de nouvelle dépendance.
- **Base de données** : RLS forcé par organisation **et** personne, filtre explicite dans chaque requête, droits par colonne, aucun `DELETE`. Ni la demande, ni le maximum, ni une ligne de document d'un plan montré ne sont modifiables.
- **Concurrence** : toutes les transitions passent par un même verrou. Deux accords, un arrêt pendant l'enregistrement et un bail expiré ont chacun leur test.
- **Non-révélation** : « non lu » sans raison, liste incomplète comptée après les droits, avis Drive lié au seul dossier branché.
- **Interface** : `RichText` ne produit ni HTML, ni image, ni lien. `lib/api.ts` correspond aux schémas Pydantic.
- **ADR-0013 et ADR-0014** : respectés.

Deux points acceptés, à garder en tête :

- Si un droit est perdu **pendant** la rédaction, les citations du document sont retirées, mais le texte déjà écrit reste affiché. C'est le comportement de `rag`, noté au Journal (T013).
- Postgres laisse l'API **ajouter** une ligne à `analysis_documents`. Seul le service l'empêche, en n'écrivant les documents qu'avec leur plan (Journal, T001).

## Problèmes

### Bloquant

Aucun.

### Important, non bloquant

**1. Sur un petit plan, un seul échec au coût inconnu fait échouer toute l'analyse** (confirmé par une sonde)

- Où : `backend/app/agents/blocks/limits.py:198` (`call`) et `:282` (`announce`) ; message choisi dans `backend/app/api/analysis_runs.py:127`.
- Scénario : trois petits documents. La première lecture échoue une fois sans que son coût soit connu : délai dépassé, connexion coupée, ou erreur 5xx d'Anthropic ou d'OpenAI. Sa réserve reste comptée. Le second essai ne tient plus sous le maximum annoncé, la lecture s'arrête, et la personne voit seulement « l'agent a rencontré une erreur ».
- Mesuré avec le modèle de test : échec avec 1 et 3 documents, résultat complet avec 8.
- Effet : la préparation est payée pour rien, les autres documents ne sont pas lus, et l'écran ne dit pas que le coût est en cause. Le coût maximal, lui, est bien tenu.
- Ce point est connu (Journal, T022 et fin de phase 4), et garder la réserve est une décision de l'utilisateur. Avec Gemini, les erreurs 429 et 5xx ne sont pas concernées ; un délai dépassé ou une coupure le sont.
- Correction proposée : compter une seconde réserve de lecture dans le maximum annoncé. Il augmente, donc c'est à l'utilisateur de décider. Au minimum, un message qui dit que le coût maximal a été atteint avant la première lecture.

### Mineur

**2. Un document au texte très dense peut être approuvé, puis jamais lu** (confirmé par une sonde)

- Où : `backend/app/agents/blocks/limits.py:281` (`announce`) et `:64` (1,2 octet compté par caractère).
- Scénario : un seul document en chinois de 24 000 caractères. Le plan s'affiche sans avertissement. Après l'accord, la première lecture dépasse déjà le maximum annoncé : zéro lecture, « erreur de l'agent ». Recommencer donne le même résultat. Le même document en français est lu normalement.
- Calculé avec les prix du catalogue : presque tous les modèles sont touchés, pour un document seul d'environ 21 000 à 36 000 caractères en chinois. Le français et l'arabe passent. Un texte français découpé en passages d'environ 100 caractères sous de longs titres est touché aussi ; à partir de 150 caractères par passage, non.
- Le Journal (T015) dit que l'analyse « peut s'arrêter plus tôt ». Il ne dit pas qu'elle peut ne jamais commencer.
- Correction proposée : calculer la réserve d'une lecture sur la taille réelle en octets, ou sur la plus grande partie possible (`PART_BYTES`).

**3. Le plan garde l'avertissement « trop de texte » après le retrait du document coupé** (vu dans le code)

- Où : `frontend/src/features/chat/PlanCard.tsx:31` et `:186` ; `warningsOf(plan)` ne regarde pas les documents gardés.
- Scénario : on décoche le seul document « en partie ». L'écran dit encore que les documents les plus longs seront lus en partie, alors que le résultat sera complet.
- Correction proposée : n'afficher l'avertissement `volume` que si un document gardé est `partial`, comme le serveur.

**4. Une analyse arrêtée peut perdre ses chiffres dans le journal** (confirmé par une sonde)

- Où : `backend/app/services/analyses.py:412` à `:432` (`_require_none_running`).
- Scénario : l'analyse est arrêtée par la route, mais son flux reste ouvert, par exemple derrière un proxy qui ne transmet pas la fermeture. Une autre est approuvée avant la fin de l'appel en cours. L'accord écrit alors la fin de la première, sans appels, tokens ni documents lus, et le flux n'écrit plus rien.
- Effet : FR-24 incomplet pour cette analyse, et deux appels au modèle en même temps pendant un moment. L'interface actuelle ferme le flux juste après l'arrêt : le cas est rare.
- Correction proposée : enregistrer la dépense connue au moment de l'arrêt, ou écrire cette limite dans la documentation.

**5. Deux imprécisions dans la documentation**

- `docs/architecture.md:288` : « Une limite atteinte donne un résultat dit incomplet, qui la nomme ». C'est faux si rien n'a été lu : l'analyse échoue avec `agent_error`.
- Le retrait de `volume` à l'accord n'est écrit que dans le Journal. L'ajouter à `plan.md` (« Accord », étape 6) et à `docs/architecture.md`.
- Le reste de la documentation relue dit la même chose que le code : routes, codes d'erreur, événements, tables, droits, réglages `ANALYST_*`, bornes Drive.

## Recommandations

1. Faire décider l'utilisateur pour le problème 1 : maximum annoncé plus haut, ou message plus clair.
2. Corriger 2 en même temps : c'est la même fonction.
3. Corriger 3 et 5 : ils sont petits.
4. À la clôture, mettre à jour les deux lignes de `docs/architecture.md` qui disent « revue à faire » et « en cours de vérification ».
5. Passer la spec en `done`. Cette revue ne l'a pas fait, car sa consigne l'interdisait.

## Non vérifié

- La suite complète et `check.ps1` : résultats transmis, non relancés. Les tests de `ChatPanel` (AC-10) ont été lus, pas relancés à part.
- **Un vrai modèle** : la vérification avec Gemini, facultative, n'a pas été faite. La qualité des résultats et le coût réel ne sont pas mesurés. Il reste une hypothèse : avec `generateContent`, la sortie maximale comprend bien la réflexion. Si elle est fausse, le maximum annoncé n'est plus garanti avec Gemini.
- La non-facturation d'un refus 429 chez Anthropic et OpenAI, elle aussi supposée.
- Un vrai Google Drive, et ce que le temps de réponse pourrait laisser deviner.
- L'affichage dans un vrai navigateur, sur téléphone et au lecteur d'écran. Les captures du Journal (T026) n'ont pas été revues.
- Le passage du flux à travers un vrai proxy ou Cloud Run pendant 30 minutes.
- Les gardes notées au Journal, sauf les 8 contrôles refaits ici.

## Suite donnée (2026-12-23)

Décision de l'utilisateur : corriger les cinq points et accepter un maximum annoncé plus haut. Corrections faites après cette revue, par l'agent qui l'avait commandée, et non relues par le relecteur. Les tests des points 1 à 4 ont d'abord échoué.

| Problème | Correction | Test |
|---|---|---|
| 1 | Deux réserves de lecture dans le maximum annoncé (`Meter.announce`) | `test_analyst_limits.py::test_one_failure_of_unknown_cost_leaves_the_second_attempt` (1 et 3 documents) |
| 2 | Quatre octets par caractère pour ces réserves | `test_analyst_limits.py::test_dense_text_fits_in_the_announced_maximum` |
| 3 | `volume` affiché seulement si un document gardé est lu en partie | `PlanCard.test.tsx`, « trop de texte » |
| 4 | L'accord suivant laisse la fin au flux tant qu'il peut être ouvert (`LAST_STREAM`) | `test_analyses.py::test_each_end_is_logged_once` (« stopped late ») |
| 5 | `docs/architecture.md` et `plan.md` précisés | — |

Effet du point 1, calculé avec les prix du catalogue : pour quatre documents de 12 pages avec Gemini 3.8 Flash, le maximum annoncé passe de 0,71 $ à 1,05 $. La dépense probable ne change pas. Il reste possible, dans le cas du point 4, que l'appel en cours d'une analyse arrêtée finisse pendant la suivante.
