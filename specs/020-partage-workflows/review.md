# Revue : spec 020 — Partage des workflows

Date : 2026-12-25 · Code relu : `main` (`57e837e`) → `b8525ed` · **Verdict : APPROUVÉ**, avec une condition avant la fusion. Aucun problème bloquant ni important, 3 mineurs, 3 remarques

**Condition** : un `check.ps1` complet et vert sur le code final. Le dernier, vert, porte sur `ca4f565`. Depuis, le partage des tests en trois parties (`736508c`) et l'interface (`4ea5458`, `b8525ed`) ont changé.

**Dernier `check.ps1` complet** (`ca4f565`, chiffres donnés par l'agent principal, non rejoués ici) : backend 2 653 + 825 + 1 720 = 5 198 passés, 54 sautés ; interface 1 003 passés ; ruff, mypy, lint, types et `pnpm build` verts.

## Ce qui a été vérifié, et comment

**Par exécution, pendant la revue** :

- backend, sur `forge_test` : 359 tests passés. Fichiers : `test_workflow_withdrawal`, `_sharing`, `_administration`, `_crashes`, `_departures`, `_logs`, `test_workflow_concurrency`, `test_person_runs`, `test_cross_org_ids`, `test_authz`, `test_run_parts`, et la partie « workflow » de `test_isolation` ;
- interface, sur `b8525ed` : 264 tests passés (`App`, `agents`, `workflows`, `members`, `organizations`), et les types ;
- trois sondes temporaires, écrites hors du dépôt puis supprimées : elles confirment les problèmes 1 et 2, et comblent un manque de test (AC-12).

**Par lecture seule** : le code, les migrations 0016 et 0017, le contrat entre Pydantic et `lib/api.ts`, la documentation modifiée, les autres tests cités.

**Résultats du parcours dans un navigateur** : les quatre fichiers ont été relus, le parcours n'a pas été rejoué. Aucune vérification ratée (68, 68, 68 et 69). La passe « ordinateur » note une réponse inattendue : un 404 sur `/models` quand Eve relance un workflow qui lui a été retiré. C'est la réponse voulue. Le script a été complété ensuite, sans nouvelle passe.

**Non vérifié** :

- les gardes « vues rouges » : seul le Journal le dit ;
- la migration 0015, un correctif de la 006 : lue en partie seulement ;
- un vrai modèle, un vrai Google Drive, un lecteur d'écran réel ;
- les corrections d'affichage dans un vrai navigateur.

## Critères d'acceptation

Fichiers : **partage**, **retrait**, **gestion**, **coupures**, **départs**, **journaux**, **injection**, **droits** sont `backend/tests/api/test_workflow_{sharing,withdrawal,administration,crashes,departures,logs,injection,rights}.py` ; **concurrence** est `backend/tests/services/test_workflow_concurrency.py`.

| AC | Test | Statut | Note |
|---|---|---|---|
| 1 | partage `test_each_person_does_only_what_the_scope_allows` ; `test_authz.py::test_workflow_actions` ; `test_cross_org_ids.py::test_workflows_of_another_org_look_nonexistent` ; `test_0017_downgrade_and_upgrade` | couvert | Le premier test couvre Acme ; Globex est dans le troisième |
| 2 | partage `test_ineligible_people_get_one_answer` ; `WorkflowEditor.test.tsx` | couvert | |
| 3 | partage `test_receiver_never_gets_the_owners_texts`, `test_fingerprint_says_nothing_of_the_steps` | couvert | Liste, écran de lancement, flux, refus, échecs, sources et en-têtes |
| 4 | `WorkflowEditor.test.tsx` « partage et retire au clavier » ; parcours au clavier | couvert | |
| 5 | partage `test_unreadable_base_reaches_nothing`, `test_no_readable_base_refuses_the_launch` | couvert | |
| 6 | `test_drive_document_of_the_owner_changes_nothing` | couvert | Refus et silence de Google |
| 7 | partage `test_launcher_pays` | couvert | |
| 8 | `test_run_of_another_person_does_not_exist`, `test_owner_sees_the_same_with_and_without_runs` | couvert | |
| 9 | injection `test_owner_texts_change_nothing_for_the_launcher` ; `ApprovalStep.test.tsx` | couvert | |
| 10 | `test_owner_change_waits_for_the_next_launch` | couvert | |
| 11 | retrait `test_lost_access_ends_the_runs` (5 causes × 2 états), `test_access_by_another_way_keeps_the_run` ; `WorkflowRun.test.tsx` « arrêtée sans la personne » | couvert | Voir le problème 2 pour une course très courte |
| 12 | concurrence `test_withdrawal_against_launch_and_approval`, `test_only_one_wins`, `test_everything_at_once_ends_each_run_once` | partiel | Pas de test à ordre fixé pour « suppression contre lancement ». Une sonde l'a vérifié dans les deux ordres : lancement refusé (404), ou exécution arrêtée ; comptes justes (problème 3) |
| 13 | retrait `test_sources_after_a_withdrawal_and_a_deletion` | couvert | Serveur prouvé. « Le texte reste affiché » n'a pas de test dédié ; vu à la lecture : rien n'efface un résultat affiché |
| 14 | gestion `test_administrators_see_five_facts_and_manage`, `test_member_cannot_administer` | couvert | La requête SQL aussi est contrôlée |
| 15 | gestion `test_new_owner_takes_over`, `test_owner_of_fifty_can_be_designated` | couvert | |
| 16 | départs `test_received_workflow_survives_its_owner` (3 cas), `test_former_orphans_have_no_owner` | couvert | |
| 17 | départs `test_return_gives_back_what_nobody_took` | couvert | |
| 18 | `test_isolation.py` : `test_new_tables_leak`, `test_workflow_rows_stay_in_their_organization`, `test_runs_stay_with_their_person` ; `test_db_roles.py` | couvert | |
| 19 | journaux `test_sharing_is_logged_without_content` | couvert | Au niveau DEBUG, requêtes SQL comprises |
| 20 | coupures `test_cut_run_ends_once` (4 suites × 2 états), `test_live_run_is_never_touched` ; concurrence `test_worker_and_return_end_a_cut_run_once` | couvert | |
| 21 | coupures `test_unreadable_approval_is_still_an_approval` ; `WorkflowRun.test.tsx` « flux coupé » | couvert | |

Exigences sans critère direct : FR-16 (base que le propriétaire ne lit plus) est prouvée avec l'AC-15, FR-6 avec les AC 1 et 8. L'avertissement de FR-14 a remplacé partout « vous seul pouvez le voir ».

## Constitution

Aucun écart.

- **Modèles** : aucun vrai modèle dans les tests, toujours `get_chat_model()`. Aucune dépendance ajoutée, aucun secret.
- **Accord humain** : chaque validation reste demandée à la personne qui lance.
- **Isolation** : `workflow_shares` a son RLS forcé dans sa propre migration. La politique de `workflow_runs` n'a pas changé : organisation **et** personne. `app_end_workflow_runs` se limite à l'organisation active, ne rend aucun texte, et n'est exécutable que par `forge_app`.
- **Réponses identiques** : inexistant, interdit et autre organisation donnent le même 404. Un refus ne donne un 403 qu'à une personne qui peut déjà lancer le workflow.
- **Propriétaire et administrateurs** : aucune réponse ne parle d'exécutions. Limite connue et acceptée : un propriétaire qui est aussi administrateur lit le journal d'audit.
- **Modèles proposés** (`GET /workflows/{id}/models`) : calculés avec les bases de la personne qui demande ; aucune fuite trouvée.
- **Inventaire `SECURITY`** : il contient les quatre nouveaux fichiers de tests.
- **Contrat et documentation** : `lib/api.ts` suit les schémas lus ; la documentation et l'ADR-0016 décrivent le code.

## Problèmes

Aucun bloquant. Aucun important.

### Mineurs

1. **« Arrêter » peut réécrire une exécution déjà terminée par le worker** — `backend/app/services/workflow_runs.py:777-797`
   - **Scénario** : le serveur s'est arrêté pendant une étape. Plus de 16 minutes après, la personne clique « Arrêter » au moment où le worker termine l'exécution.
   - **Effet, confirmé par une sonde** : la ligne dit `stopped`, le journal dit `interrupted`. Pas de seconde entrée, budget juste.
   - **Cause** : la mise à jour ne vérifie pas le statut, contrairement à la règle du plan « Jamais deux fins ».
   - **Correction** : ajouter `status = 'running'` au filtre ; si aucune ligne ne change, répondre `approval_closed`.

2. **« Refuser » ou « Arrêter » pendant un retrait répond 409 au lieu de 404** — `workflow_runs.py:674` et `:785`
   - **Scénario** : Eve refuse une validation à l'instant où le partage lui est retiré.
   - **Effet, confirmé par une sonde** : elle reçoit `approval_closed`, et non la réponse unique de FR-12. La demande suivante répond bien 404. Aucune cause n'est révélée, et rien ne reste en attente.
   - **Correction** : quand `end_waits` rend `False`, relire d'abord avec `find`, comme le fait déjà `approve`.

3. **Test manquant pour l'AC-12** — `backend/tests/services/test_workflow_concurrency.py:476`
   - « Suppression contre lancement » n'a pas de cas à ordre fixé. Le code est juste (sonde).
   - **Correction** : ajouter `("delete", "launch")` et `("launch", "delete")`.

### Remarques, sans correction demandée

4. **Longueur d'une consigne** (`backend/app/agents/workflow/cost.py:81`) : le refus `answers_too_long` dépend aussi de la taille des consignes. En essayant des réponses très longues, une personne pourrait en estimer la **longueur**, jamais le texte. À écrire dans les limites connues.
5. **Passage du worker** : l'effacement des exécutions détachées n'a pas d'index dédié. Sans effet à la taille actuelle.
6. **`.vscode/settings.json`** est ajouté à l'index git et n'appartient pas à cette spec. À ne pas committer avec elle par erreur.

### Défauts d'affichage trouvés à la clôture

Six défauts, trouvés par le parcours et corrigés dans `4ea5458` et `b8525ed` : noms coupés à 360 px, fond du message de l'auteur, place de la réponse à un changement de portée, guillemets des confirmations, débordement du formulaire de création d'organisation, focus perdu après un départ, une invitation ou une acceptation. Les corrections ont été relues et leurs tests passent ; aucun nouveau défaut trouvé.

## Suites données (2026-12-25)

- **Problèmes 1 et 2** : corrigés dans `e75aa54`. Un arrêt n'écrit que sur une exécution encore au travail, et un refus ou un arrêt arrivé après un retrait répond 404. Trois tests vus rouges avant la correction.
- **Problème 3** : `test_deletion_against_launch`, dans les deux ordres.
- **Remarque 4** : ajoutée aux risques du plan.
- **Écrans corrigés** : le parcours a été rejoué à 1440 et 360 px à la souris, 74 vérifications sur 74 à chaque passe. Les passes au clavier n'ont pas été rejouées ; le focus est couvert par des tests.
- **Condition de l'approbation** : remplie. `check.ps1` complet et vert sur le code corrigé, chiffres au Journal de T024.

## Recommandations

1. Corriger les problèmes 1 à 3 **avant** le dernier `check.ps1`, pour ne le lancer qu'une fois. Ils ne bloquent pas la fusion : l'utilisateur peut aussi les reporter.
2. Revoir les six écrans corrigés dans un navigateur, à 360 px et au clavier.
3. Lancer `check.ps1` complet, puis cocher T024 et noter ses chiffres au Journal.
4. À la clôture, mettre à jour `docs/architecture.md` (« revue à faire ») et le statut de `spec.md`. La revue ne les a pas modifiés.
