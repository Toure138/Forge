# Revue : spec 018 — Premiers workflows

Date : 2026-12-24 · Commit relu : `ad66647` (`git diff main...HEAD`) · **Verdict : APPROUVÉ**, sous réserve d'un `check.ps1` complet et vert sur ce commit. Aucun problème bloquant, 1 important, 5 mineurs

**check.ps1** : **rouge sur `ad66647`** : un échec sur 5 016 tests du backend, `test_purge_happens_without_drive_configuration` (006). Ce n'était pas un test instable, mais un défaut réel et plus ancien que la 018, corrigé par la migration `0015` (Journal, « Après la revue »). Résultat sur le code corrigé : à reporter. Il tournait sur ce même code pendant la revue, qui ne l'a donc pas lancé. Le dernier résultat complet inscrit au Journal (T028) porte sur `2b0e084`, avant les dernières corrections de l'interface : il ne suffit pas pour fusionner.

**Ce que la revue a fait elle-même** :

- lecture du code, des migrations 0013 et 0014, des tests cités ci-dessous et de la documentation modifiée ;
- aucun test, aucune sonde, aucune garde retirée : les constats viennent **de la lecture seule**.

Aucun fichier du dépôt n'a été modifié, sauf celui-ci. Le statut de `spec.md` (`review`) n'a pas été changé.

**Décision de l'utilisateur (2026-12-24)** : l'écart du problème 1 avec FR-35 est accepté pour cette fusion, et écrit dans la spec. Les problèmes 1 à 4 sont corrigés au tout début de la 020, avant toute mise en service. Les problèmes 5 et 6 sont corrigés dans la documentation avant la fusion.

## Critères d'acceptation

Fichiers de test, abrégés dans le tableau :

- **workflows** : `backend/tests/api/test_workflows.py`
- **launch**, **runs**, **approval**, **rewriting**, **expiry**, **departures**, **rights**, **injection**, **logs**, **cost** : `backend/tests/api/test_workflow_<nom>.py`
- **schémas** : `backend/tests/test_workflow_schemas.py`
- **personne**, **concurrence**, **dépenses** : `backend/tests/services/test_person_runs.py`, `test_workflow_concurrency.py`, `test_spending.py`
- **isolation**, **rôles**, **migrations** : `backend/tests/db/test_isolation.py`, `test_db_roles.py`, `test_migrations.py`
- **interface** : `frontend/src/features/workflows/<nom>.test.ts(x)`, sauf mention contraire

« Couvert » veut dire que le test, tel qu'il est écrit, prouve le critère. Son passage dépend du `check.ps1` à reporter.

| Critère | Preuve | Résultat |
|---|---|---|
| AC-1 | workflows `test_the_three_examples_are_created_and_private`, `test_guest_is_refused_and_logged`, `test_unknown_block_setting_or_size_creates_nothing` ; schémas `test_sizes_and_unknown_fields_are_refused` | ✅ Couvert |
| AC-2 | schémas `test_each_rule_names_its_step` ; workflows `test_refused_change_keeps_the_saved_workflow` ; interface `WorkflowEditor` (six règles, saisie intacte) | ✅ Couvert |
| AC-3 | rights `test_unreadable_bases_and_others_workflows_answer_the_same` | ✅ Couvert |
| AC-4 | departures `test_leaving_ends_runs_and_keeps_workflows` (départ, retrait, Invité) ; rôles `test_end_member_runs_stays_in_the_active_organization` | ✅ Couvert |
| AC-5 | launch `test_preview_tells_everything_and_costs_nothing` ; interface `WorkflowLaunch` | ✅ Couvert |
| AC-6 | cost `test_greediest_model_stays_under_the_maximum` (exemples A, B, C) | ✅ Couvert |
| AC-7 | `test_missing_budget_starts_nothing`, `test_lowered_limit_does_not_stop_a_run` ; interface `WorkflowLaunch` (réponses gardées) | ✅ Couvert |
| AC-8 | `test_changed_launch_is_refused`, `test_model_choice_recomputes_the_maximum`, `test_one_run_at_work_three_waiting`, `test_approval_waits_while_another_run_works` ; personne `test_one_run_at_work_analysis_included` | ✅ Couvert |
| AC-9 | runs `test_stop_and_closed_page_end_the_run` (arrêt, page fermée, flux jamais commencé) ; interface `WorkflowRun` | ✅ Couvert |
| AC-10 | `test_approval_serves_once_for_what_was_shown`, `test_removed_document_reaches_no_call` ; interface `ApprovalStep` | ✅ Couvert |
| AC-11 | `test_waiting_survives_a_restart_then_expires`, `test_nothing_of_a_document_is_kept` | ✅ Couvert. Le redémarrage est simulé par une nouvelle application |
| AC-12 | expiry `test_reserve_is_split_then_given_back` (même mois, mois suivant) ; approval `test_waiting_run_is_shown_with_what_is_set_aside` ; dépenses `test_split_keeps_the_total_and_the_month` ; `frontend/src/features/spending/MySpending.test.tsx` | ✅ Couvert |
| AC-13 | rewriting `test_second_writing_keeps_only_known_sources` | ✅ Couvert |
| AC-14 | interface `copyResult`, `WorkflowResult` | ✅ Couvert |
| AC-15 | `test_each_limit_is_named_and_waits_do_not_count` (4 limites, deux attentes de 20 h) | ✅ Couvert |
| AC-16 | `test_failed_step_is_tried_twice_then_named`, `test_nothing_read_names_the_reading_and_its_limit` | ✅ Couvert |
| AC-17 | `test_recent_documents_only_and_nothing_found` | ✅ Couvert |
| AC-18 | `test_lost_base_is_counted_never_named`, `test_lost_base_is_not_named_and_can_be_unplugged` ; interface `WorkflowEditor` | ✅ Couvert |
| AC-19 | rights `test_excluded_drive_document_changes_nothing` (comparaison entière, deux modes, refus et silence de Google) | ✅ Couvert, Drive factice |
| AC-20 | rights `test_lost_right_acts_at_each_moment` ; approval `test_deleted_workflow_gives_the_rest_back` ; runs `test_saved_change_waits_for_the_next_launch` | ✅ Couvert. « Consigne changée **avant** Lire » n'a pas de cas propre, mais `forge_app` n'a pas le droit de modifier les étapes d'une exécution (rôles, `WORKFLOW_WRITES`) |
| AC-21 | `test_confidential_base_blocks_every_step` | ✅ Couvert |
| AC-22 | injection `test_obedient_model_changes_nothing` (cinq origines) | ✅ Couvert. Prouve l'isolation, pas le comportement d'un vrai modèle |
| AC-23 | isolation `test_new_tables_leak`, `test_workflow_rows_stay_with_their_person` ; `test_a_run_exists_only_for_its_person` ; personne `test_run_of_another_person_is_not_found` | ✅ Couvert |
| AC-24 | logs `test_every_end_is_logged_without_content` (neuf fins, journaux au niveau DEBUG, toutes les tables) | ✅ Couvert pour les fins que le critère cite. Serveur coupé : problème 1 |
| AC-25 | interface `WorkflowEditor`, `WorkflowRun`, `ApprovalStep` : clavier, focus, annonces ; `frontend/src/features/agents/AgentsPanel.test.tsx` | ✅ Couvert pour le clavier et les annonces. Le téléphone repose sur le parcours manuel du Journal (T028, 360 px), non refait ici |

Bilan : 25 critères sur 25 couverts, un seul (AC-25) en partie par un parcours manuel.

## Exigences fonctionnelles

| Exigences | Constat |
|---|---|
| FR-1 à FR-10 | Conformes. Les six messages de FR-5 sont les mêmes au serveur et à l'interface. |
| FR-11 | Conforme, y compris l'exception écrite : réserve comptée si le serveur s'arrête pendant une étape. |
| FR-12 à FR-33 | Conformes. |
| FR-34 | Conforme à la lettre : elle permet de garder les réponses. Le plan et `conventions.md` promettent plus, et cette promesse n'est pas tenue dans un cas (problème 1). |
| FR-35 | Conforme, **sauf trois cas** après un arrêt brutal du serveur (problème 1). |

## Sécurité, constitution et ADR

- **Constitution** : aucun écart trouvé. Pas de vrai modèle en test, aucun agent hors du registre, routes protégées par `workflows:use` et non par un rôle, aucune nouvelle dépendance, pas de secret vu dans le diff. Aucun appel payant sans accord sur le coût affiché.
- **Droits et non-révélation** : chaque requête nomme l'organisation et la personne, en plus du RLS, et un test le prouve sans l'aide du RLS. Les 404 sont comparés entre eux. Les bases d'un appel sont celles du lancement, encore branchées et encore lisibles.
- **Migrations 0013 et 0014** : aucun défaut trouvé. `search_path` figé, relations nommées avec leur schéma, `EXECUTE` révoqué de `PUBLIC` avant le changement de propriétaire, `CREATE` accordé pour ce seul changement. `forge_expiry` ne peut lire ni étapes, ni réponses, ni texte en attente : prouvé sous son identité. Le départ est limité à l'organisation active. Les deux retours arrière sont testés.
- **Argent** : aucun chemin trouvé qui rende ou compte deux fois. Une réservation ne se règle que si elle est encore ouverte, et le maximum couvre toutes les parties de l'exécution.
- **Concurrence** : un seul ordre de verrous, suivi partout où il a été relu. Chaque écriture qui peut croiser le worker contrôle l'état attendu. Aucun interblocage trouvé à la lecture.
- **Injection et journaux** : consigne, nom d'étape, réponse, document et texte précédent sont échappés chacun dans sa zone, jamais dans le message système. Les journaux ne reçoivent que des identifiants, des valeurs fermées et des nombres.
- **Contrat** : `frontend/src/lib/api.ts` correspond aux schémas Pydantic, événements et codes d'erreur compris.
- **Tâches** : 28 cases cochées sur 28.

## Problèmes

### Bloquant

Aucun.

### Important

**1. Après un arrêt brutal du serveur, une exécution peut rester sans fin : ni entrée au journal, ni effacement des réponses**

Confirmé dans le code, non reproduit. Le Journal (T025) connaît la première moitié ; la seconde n'est écrite nulle part.

- **Où** : `backend/app/services/person_runs.py:222` est le seul endroit qui termine une exécution morte. Il ne sert qu'au lancement, à l'accord et à la suppression. Le worker ne traite que les attentes. Le départ saute l'exécution au travail (`backend/app/services/workflow_runs.py:691`). La contrainte `ck_workflow_runs_answers` (`backend/migrations/versions/0013_workflows.py:194`) oblige à garder les réponses tant que l'état est `running`.
- **Scénario A, journal** : le serveur est tué pendant Lire. Ensuite Eve supprime le workflow dans les 6 minutes, ou quitte l'organisation, ou ne revient jamais. Aucune entrée `workflow.run` n'est écrite. Dans le cas de la suppression, `workflow.deleted` nomme l'exécution, sans sa consommation.
- **Scénario B, contenu** : Eve a collé le message d'un client dans une réponse. Le serveur est tué pendant une étape et elle ne relance plus rien. Ses réponses (jusqu'à cinq, de 4 000 caractères) restent en base sans limite de durée. Un départ les efface.
- **Effet** : écart avec FR-35 (« chaque exécution »). Et `docs/conventions.md:37` est faux dans ce cas : « effacés à la fin, et après 24 heures au plus ». Personne d'autre qu'elle ne peut lire ces réponses.
- **Faut-il corriger avant la fusion ? Non**, selon cette revue :
  - il faut un arrêt brutal pendant une étape, puis un de ces trois cas ;
  - la réserve reste comptée, ce que FR-11 prévoit : on compte trop, jamais trop peu ;
  - rien n'est révélé à une autre personne ;
  - une correction pressée toucherait une fonction `SECURITY DEFINER` et ses droits, juste avant la fusion.
- **Mais il faut le faire avant une mise en production** : un redémarrage de service y est courant.
- **Correction proposée** :
  1. une migration `0016` : la tâche du worker termine aussi les exécutions dont le bail est dépassé, et celles arrêtées dont le flux est mort. Elle efface les réponses, écrit l'entrée et laisse la réserve comptée ;
  2. d'ici là, avec l'accord de l'utilisateur, écrire l'exception dans FR-35 et corriger `conventions.md:37`, `architecture.md:361` et la ligne 86 de `plan.md`.

### Mineur

**2. Revenir sur la liste ne termine pas une exécution morte**

- **Où** : `backend/app/services/workflow_runs.py:495`, `expire`, qui ne regarde que les attentes dépassées
- **Scénario** : après un arrêt du serveur, Eve rouvre « Agents » et consulte ses workflows sans rien lancer. L'exécution reste `running`, ses réponses restent en base et le journal reste muet.
- **Correction proposée** : y appeler aussi `person_runs.at_work`, sous le verrou, quand un bail est dépassé. Aucune migration, et le problème 1 se réduit aux personnes qui ne reviennent pas.

**3. Une attente bien enregistrée peut s'afficher comme une panne**

- **Où** : `backend/app/api/workflow_streams.py:387-388`, puis `343` et `458`
- **Scénario** : l'attente est écrite et validée en base. La lecture qui suit, pour l'afficher (`shown_run`), échoue, par exemple sur une coupure de la base. La page reçoit `agent_error` : « L'étape a échoué… Relancez le workflow. »
- **Effet** : l'exécution attend pourtant un accord, avec son budget mis de côté. La personne peut relancer et payer deux fois. Elle retrouve l'attente dans la liste. Déduit du code, non reproduit.
- **Correction proposée** : si l'attente est écrite, envoyer l'événement `approval` sans son contenu. L'interface sait déjà dire « ne peut pas être montré pour le moment » et proposer « Réessayer ».

**4. `test_workflows.py` n'est pas dans `SECURITY`**

- **Où** : `backend/tests/run_parts.py:86-92`
- **Constat** : ce fichier contient le refus des Invités et la preuve qu'aucun texte n'entre au journal d'audit. `CLAUDE.md` demande que tout nouveau fichier de tests de droits ou de journaux rejoigne `SECURITY`.
- **Effet** : `check.ps1 -Phase` d'une autre spec ne le lance pas. Le `check.ps1` complet le lance.
- **Correction proposée** : l'ajouter à la liste.

**5. `architecture.md` est imprécis sur les fins tardives**

- **Où** : `docs/architecture.md:360` et `361`
- **Constat** : la ligne 360 dit que le texte et la réserve restent « jusqu'au prochain lancement » si le worker est arrêté. Dans le code, ouvrir la liste ou la fiche suffit (`backend/app/api/routes/workflows.py:63` et `85`). La ligne 361 oublie le cas du workflow supprimé et les réponses gardées (problème 1).
- **Correction proposée** : corriger ces deux lignes.

**6. Le texte affiché après une perte d'accès pendant le dernier appel**

- **Où** : dernière étape Rédiger, `backend/app/agents/blocks/write.py`
- **Scénario** : Eve perd l'accès à un document pendant que le modèle rédige le résultat final. Les sources de ce document sont retirées, mais le texte est montré.
- **Effet** : même comportement que l'Analyste (012). Le contenu avait été envoyé pendant qu'elle y avait droit. AC-20 vise l'appel suivant et n'est pas contredit.
- **Correction proposée** : aucune dans le code. L'écrire dans les limites connues d'`architecture.md`.

## Points acceptés

| Point | Raison |
|---|---|
| Une exécution hors délai, mais pas encore passée au worker, peut être refusée ou arrêtée avec succès | L'effet est le même : texte effacé, budget rendu. Un accord, lui, est refusé. |
| Une base inaccessible ajoutée ou retirée ne change pas l'empreinte du lancement | Voulu : rien ne doit être dit des bases hors de portée. Elle ne change ni les appels, ni le coût. |
| Si deux exécutions sont sans fin à la suppression, `workflow.deleted` n'en nomme qu'une | Très rare, écrit au Journal. À traiter avec la migration `0016`. |
| La promesse d'une heure (expiration) dépend du worker | Écrit dans l'ADR-0016 et `commandes.md`. Un accord tardif est refusé même s'il est arrêté. |
| Le retour arrière de 0013 laisse comptées les réserves en attente | Documenté, dans le sens « on compte trop ». |

## Recommandations

1. Reporter ici le résultat du `check.ps1` complet sur `ad66647`. Sans lui, pas de fusion.
2. Montrer le problème 1 à l'utilisateur et noter sa décision dans la spec.
3. Corriger ensuite les problèmes 2 à 5 : petits, sans migration. Tout changement de code avant la fusion impose un nouveau `check.ps1` complet.
4. Prévoir la migration `0016` avant la mise en production, par exemple au début de la 020, qui touchera aux départs.

## Non vérifié

- Aucun test n'a été exécuté par cette revue, ni aucune garde du Journal rejouée.
- Le parcours dans Chrome (T028), le téléphone et un lecteur d'écran réel.
- Un vrai modèle, un vrai Google Drive, un vrai processus serveur tué : tous simulés dans les tests.
- La tenue sous charge, et le délai du flux au-delà de 30 minutes sur Cloud Run.
