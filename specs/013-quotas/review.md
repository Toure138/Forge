# Revue : spec 013 — Limites de dépense

Date : 2026-12-24 · Commit relu : `8746e0c` (base : `9f71eda`) · **Verdict : APPROUVÉ**, sans problème bloquant ni important, avec 7 problèmes mineurs

**check.ps1** : pas relancé pendant cette revue, à la demande de l'agent qui l'a commandée. Résultat transmis pour ce code : tout vert, 4 690 tests backend réussis, 54 sautés (`live`, `models`, `infra`), 771 tests frontend réussis, `pnpm build` vert.

**Ce que la revue a fait elle-même** :

- lecture du code, de la migration 0012, des tests cités ci-dessous et de la documentation modifiée ;
- 452 tests backend ciblés et 209 tests d'interface (9 fichiers) relancés : tous verts ;
- 5 protections retirées tour à tour, en mémoire seulement : chaque fois, un test prévu échoue ;
- une sixième ligne retirée de la même façon, sans qu'aucun des 97 tests lancés n'échoue (problème 2) ;
- des sondes contre `forge_test`, avec des modèles factices, restées hors du dépôt.

Aucun fichier du dépôt n'a été modifié, sauf celui-ci. Le statut de `spec.md` n'a pas été changé.

## Critères d'acceptation

Fichiers de test, abrégés dans le tableau :

- **limits**, **runs**, **refusals**, **analyses**, **view**, **rights**, **logs** : `backend/tests/api/test_spending_<nom>.py`
- **service** : `backend/tests/services/test_spending.py`
- **metered** : `backend/tests/llm/test_metered.py`
- **isolation**, **rôles**, **migrations** : `backend/tests/db/test_isolation.py`, `test_db_roles.py`, `test_migrations.py`
- **interface** : `frontend/src/features/chat/<nom>.test.tsx` et `frontend/src/features/spending/<nom>.test.tsx`

« Garde retirée » : la protection a été enlevée en mémoire pendant cette revue, et le test a bien échoué.

| Critère | Preuve | Résultat |
|---|---|---|
| AC-1 | limits `test_only_owner_and_admin_read_and_change_limits` (4 rôles × 4 routes), `test_unknown_and_foreign_members_answer_the_same` | ✅ Couvert |
| AC-2 | migrations `test_existing_organizations_get_default_limits` ; limits `test_invalid_limit_changes_nothing` | ✅ Couvert |
| AC-3 | limits `test_member_limit_applies_to_the_next_message` | ✅ Couvert |
| AC-4 | runs `test_every_call_is_counted_for_the_asker` (4 agents) ; metered `test_every_call_reserves_first` (sous-agent et résumé automatique) | ✅ Couvert |
| AC-5 | runs `test_unknown_cut_refused_and_crashed_calls` (3 agents × 4 cas) ; analyses `test_crashed_analysis_stays_counted` | ✅ Couvert. Un vrai arrêt de serveur est simulé |
| AC-6 | runs `test_free_model_and_search_ignore_the_limit` ; `backend/tests/services/test_model_gateway.py::test_unpriced_model_is_refused` | ✅ Couvert |
| AC-7 | refusals `test_reached_limit_refuses_before_anything` (6 agents ou modes × 3 limites) ; interface `ChatPanel`, et `frontend/src/lib/errors.test.ts` | ✅ Couvert. Conseil peu utile à un Admin : problème 1 |
| AC-8 | service `test_concurrent_reservations_never_exceed` (3 cas, vraies connexions) | ✅ Couvert, garde retirée |
| AC-9 | runs `test_rag_skips_optional_steps`, `test_assistant_stops_between_calls_and_goes_on`, `test_answer_cut_by_its_length_says_so` ; interface `ChatPanel` | ✅ Couvert pour des appels qui se suivent. Sous-agents en parallèle : problème 3 |
| AC-10 | analyses `test_approval_reserves_once_and_gives_back` (3 limites), `test_rest_is_given_back_whatever_the_end` ; interface `PlanCard` | ✅ Couvert |
| AC-11 | analyses `test_lowered_limit_does_not_stop_a_running_analysis` | ✅ Couvert |
| AC-12 | service `test_launch_reservation_alone_counts_once` | ✅ Couvert, garde retirée |
| AC-13 | service `test_call_counts_in_its_paris_month` (hiver, été) | ✅ Couvert, garde retirée |
| AC-14 | limits `test_new_organizations_share_the_platform_cap`, `test_lowered_cap_applies` | ✅ Couvert |
| AC-15 | refusals `test_unavailable_account_calls_no_model` ; runs `test_account_lost_on_the_way_is_an_error` | ✅ Couvert |
| AC-16 | view `test_each_person_sees_only_what_they_may` (réponse JSON entière, 5 personnes) ; interface `SpendingPanel`, `PeopleSpending` | ✅ Couvert, garde retirée |
| AC-17 | isolation `test_new_tables_leak` (`person_spending`, `spending_reservations`) ; rôles `test_platform_spending_is_hidden_from_the_api` ; view `test_two_organizations_two_accounts` ; rights `test_platform_refusal_says_nothing_of_others` | ✅ Couvert, garde retirée (montant tu quand ce n'est pas sa propre limite) |
| AC-18 | rights `test_inaccessible_targets_answer_the_same`, `test_excluded_drive_document_changes_no_amount` | ✅ Couvert, Drive factice |
| AC-19 | logs `test_every_fact_is_logged_without_content` ; `backend/tests/api/test_model_usage_log.py::test_every_agent_logs_its_cost` | ✅ Couvert pour une page fermée **pendant** un appel. Flux jamais commencé : problème 4 |
| AC-20 | rights `test_obedient_model_changes_nothing` (4 agents) | ✅ Couvert. Prouve l'isolation, pas le comportement d'un vrai modèle |

Bilan : 20 critères sur 20 couverts.

## Exigences fonctionnelles

| Exigences | Constat |
|---|---|
| FR-1 à FR-6 | Conformes. |
| FR-7 | Conforme pour le compte de dépense. Le compteur interne de l'Analyste s'en écarte dans un cas (problème 5). |
| FR-8 à FR-10 | Conformes. |
| FR-11 | Conforme à la lettre, à améliorer (problème 1). |
| FR-12 | Conforme pour `rag` et les agents configurés. Écart dans `assistant` quand deux sous-agents travaillent en même temps (problème 3), **sans test**. |
| FR-13, FR-14 | Conformes. |
| FR-15 | Conforme. Une réserve peut être comptée sans appel, jamais oubliée (problème 6). |
| FR-16 à FR-21 | Conformes. FR-19 est un texte d'interface. |
| FR-22 | Conforme, sauf « chaque message » pour un flux jamais commencé (problème 4), **sans test** de l'entrée manquante. |

## Sécurité, constitution et ADR

- **Constitution** : aucun écart. Pas de vrai modèle en test, modèles construits par `get_chat_model()`, routes protégées par permission, pas de secret dans le diff, pas de nouvelle dépendance.
- **Base de données** : RLS forcé et droits par rôle. Le total de la plateforme n'est accessible que par une fonction qui répond oui ou non (ADR-0015, respecté).
- **Concurrence** : la ligne du mois de la plateforme est le verrou unique, pris en dernier. Aucune inversion d'ordre des verrous trouvée à la lecture.
- **Contrat** : `lib/api.ts` correspond aux schémas Pydantic.
- **Tâches** : 28 cases cochées sur 28.

## Problèmes

### Bloquant

Aucun.

### Important

Aucun.

### Mineur

**1. « Contactez un administrateur » s'affiche aussi à un administrateur**

- **Où** : `frontend/src/lib/errors.ts:325-328`
- **Scénario** : Alice, seule Propriétaire d'Acme, atteint sa limite. L'écran lui dit de contacter un administrateur, alors qu'elle peut relever la limite dans « Dépenses ». Pour la limite de la plateforme, aucun administrateur d'organisation ne peut aider : seul l'exploitant le peut.
- **Correction proposée** : choisir le conseil selon la permission `spending:manage` et selon la limite atteinte. FR-11 ne prévoit que « contacter un administrateur » : le nouveau texte est à valider avec la spec.

**2. La fermeture du compte dans `_record_run` n'est prouvée par aucun test**

- **Où** : `backend/app/api/routes/agents.py:1409`
- **Constat** : sans cette ligne, les 97 tests de runs, refusals, logs et `test_model_usage_log.py` passent encore.
- **Scénario** : la page se ferme entre l'ouverture du flux et le premier appel. Sans la ligne, une sonde donne un journal à 67 274 micro-dollars pour une dépense réelle de 0. Le compte reste juste dans les deux cas, car la fin du flux rend l'argent.
- **Correction proposée** : ajouter ce cas dans `test_model_usage_log.py`, en fermant le générateur à son premier événement, et comparer le journal au compte.

**3. `assistant` : un sous-agent en plein appel est coupé quand un autre est refusé**

- **Où** : `MeteredModel` (`backend/app/core/llm/metered.py`) et l'arrêt de l'exécution `assistant` dans `backend/app/api/routes/agents.py`
- **Scénario** : deux sous-agents partent ensemble et le budget ne couvre que le premier. Le refus du second arrête tout. Dans la sonde, le premier est coupé en route, son travail est perdu et toute sa réserve est comptée : 42 790 micro-dollars au lieu de 1 100.
- **Effet** : écart avec FR-12 (« il s'arrête entre deux appels »). Le texte affiché reste, le journal et le compte sont d'accord, rien ne continue après la fin.
- **Correction proposée** : laisser finir les appels en cours avant d'arrêter, avec un test à deux sous-agents. Sinon, écrire cette exception dans la spec.

**4. Un flux jamais commencé n'écrit rien au journal d'usage**

- **Où** : `backend/app/api/events.py`, `RunStream._finish` (branche `self._run is None`)
- **Scénario** : la page se ferme après la création de la conversation, mais avant le début du flux. Le message existe, sans entrée `agent.run`. L'Analyste, lui, écrit la sienne.
- **Effet** : aucun modèle n'est appelé, la dépense est de 0 $ et l'enveloppe est rendue (testé). Mais FR-22 dit « chaque message », et `docs/architecture.md:383` dit « une par exécution ou refus ».
- **Correction proposée** : écrire une entrée `interrupted` à 0 dans la fin du flux, ou noter l'exception dans `architecture.md`.

**5. Analyste : son compteur et le compte réservé peuvent diverger**

- **Où** : `backend/app/agents/blocks/limits.py`, `Meter.call` ; `backend/app/api/analysis_runs.py:166-179`
- **Scénario** : le fournisseur coupe sa réponse au milieu, après un usage partiel ou avec une erreur 503 de Google. Le compte réservé garde le maximum de l'appel ; le compteur de l'analyse retient moins, voire 0 (34 007 contre 0 dans la sonde).
- **Effet** : après plusieurs coupures, le compte s'épuise avant que l'analyse s'en rende compte. Elle finirait alors en `agent_error`, sans résultat, au lieu d'écrire avec ce qu'elle a lu. La divergence est reproduite ; la fin en `agent_error` est déduite du code. La limite n'est jamais dépassée.
- **Correction proposée** : dans `Meter.call`, traiter un compte réservé épuisé comme `LimitReached("cost")`, ou compter toute erreur survenue après le premier fragment comme facturée.

**6. Une réservation peut rester comptée sans appel, si l'annulation tombe à son enregistrement**

- **Où** : `backend/app/services/spending.py:361-371` (et l.359, rendu d'une enveloppe trop petite)
- **Scénario** : la page se ferme juste après l'enregistrement de la réserve, avant que l'exécution ne la note. La somme reste comptée sans appel, et le journal ne la montre pas.
- **Effet** : reproduit en forçant ce moment précis. Sur 240 annulations à des moments aléatoires, aucun cas. L'erreur va toujours dans le sens « on compte trop » (FR-15).
- **Correction proposée** : protéger cette transaction de l'annulation, comme le règlement, puis rendre la réserve si l'exécution a été annulée.

**7. Petits écarts de documentation et d'accessibilité**

- « Quelques millisecondes » : `docs/adr/0015-compteur-de-depense-de-la-plateforme.md:39` et `plan.md:76` et `386` ne correspondent pas aux mesures (18 ms à 190 ms en médiane). Mettre les chiffres du Journal (T028).
- `frontend/src/features/spending/Loaded.tsx:17` : « Chargement… » n'a pas de `role="status"`, donc un lecteur d'écran peut ne pas l'annoncer.

## Les neuf points connus

| Point | Décision | Raison |
|---|---|---|
| 1. Flux jamais commencé, sans entrée au journal | Mineur | Rien n'est dépensé, mais FR-22 n'est pas tenue à la lettre (problème 4). |
| 2. Fermeture du compte dans `_record_run` sans test | Mineur, **confirmé** | La ligne est utile à l'exactitude du journal, pas à celle du compte (problème 2). |
| 3. Règlement final en échec : toute la réserve reste comptée | Accepté | Conforme au plan et à FR-15, testé (`test_result_is_kept_when_the_rest_cannot_be_given_back`). Une seule panne peut toutefois compter tout le maximum d'une analyse. Voir Recommandations. |
| 4. Flux coupé après un usage partiel | Mineur | Confirmé, et plus large qu'annoncé : une erreur 503 en cours de réponse a le même effet (problème 5). |
| 5. Plafond baissé sous une limite enregistrée | Accepté | Le plafond le plus bas s'applique tout de suite. L'écran l'explique dès l'ouverture, et c'est testé (`SpendingLimits.test.tsx:92` et `108`). |
| 6. « Contactez un administrateur » montré à un Admin | Mineur, à corriger en premier | C'est le seul que l'utilisateur verra souvent (problème 1). |
| 7. LangGraph Studio non compté | Accepté | Outil de développement, hors du périmètre, documenté dans `architecture.md`. |
| 8. `OPENAI_BASE_URL` personnalisée | Accepté | Compte trop, jamais trop peu. Documenté dans `docs/backend/modeles.md:13`. |
| 9. Réservation de 18 à 190 ms | Accepté | Invisible à côté d'une réponse, loin de l'attente maximale de 5 s. Corriger le texte (problème 7) et mesurer en production. |

## Recommandations

Aucune n'est nécessaire avant la fusion. Dans l'ordre :

1. Corriger le conseil affiché aux administrateurs (problème 1).
2. Ajouter le test de fermeture du compte (problème 2) et corriger les textes (problème 7).
3. Décider pour les problèmes 3 et 4 : corriger, ou écrire l'exception dans la spec.
4. Traiter les problèmes 5 et 6 avec la prochaine modification de ces fichiers.
5. Point 3 : essayer une seconde fois le règlement final, et expliquer à l'exploitant comment repérer une réserve jamais rendue. En attendant, un Admin peut relever la limite de la personne.

## Non vérifié

- `check.ps1` complet : résultat transmis, pas relancé.
- Vrais fournisseurs : coût réel comparé à la facture, non-facturation des erreurs 4xx chez Anthropic et OpenAI, réflexion comprise dans la longueur maximale chez Google.
- Vrai Google Drive, vrai navigateur, téléphone et lecteur d'écran.
- Vrai arrêt du serveur, plusieurs processus à la fois, durées sur la machine de production. Les durées du point 9 viennent du Journal ; une sonde de la revue a donné 19,7 ms en médiane, une réservation à la fois.
- Tests `live`, `models` et `infra`, et campagnes d'évaluation.
- Problème 5 de bout en bout.
- Protections citées au Journal, autres que les six essayées ici.

## Suite donnée (2026-12-24)

Écrit après la revue par l'agent qui l'a commandée, pas par le relecteur.

- Les 7 problèmes mineurs sont corrigés, chacun avec un test, sauf les textes. Détail et gardes au Journal de [tasks.md](tasks.md), « Corrections de la revue ».
- `check.ps1` complet vert après ces corrections : 4 702 tests backend, 777 frontend ; `pnpm build` vert. Les corrections ont été relues, mais pas par le relecteur.
- Restent trois limites : résultat d'un sous-agent payé puis perdu à l'arrêt ; maximum d'un plan un peu trop bas après une coupure pendant sa préparation ; annulation pendant l'enregistrement de l'enveloppe d'ouverture non couverte.
