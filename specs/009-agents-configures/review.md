# Revue : spec 009 — agents configurés

Date : 2026-12-23 · Commit relu : `0213722` (base : `2b11eb1`) · **Verdict : APPROUVÉ**, avec 6 problèmes mineurs

**check.ps1** : pas relancé pendant cette revue, à la demande de l'agent qui l'a commandée. Résultat transmis, lancé en plusieurs parties sur ce code : ruff, mypy, oxlint et tsc verts ; 4 090 tests backend réussis, 54 sautés (`live`, `models`, `infra`) ; 615 tests frontend réussis.

**Ce que la revue a fait elle-même** :

- lecture du code, des migrations et des tests ;
- 9 sondes contre la vraie base de test ;
- 13 gardes retirées une par une, en mémoire seulement : chaque fois, le test prévu échoue ;
- comparaison des 67 routes de l'application avec `docs/architecture.md` ;
- un test d'interface écrit hors du dépôt.

Aucun fichier du dépôt n'a été modifié, sauf celui-ci.

## Critères d'acceptation

Fichiers de test, abrégés dans le tableau :

- **agents** : `backend/tests/api/test_configured_agents.py`
- **access** : `backend/tests/api/test_configured_agent_access.py`
- **runs** : `backend/tests/api/test_configured_agent_runs.py`
- **guests** : `backend/tests/api/test_configured_agent_guests.py`
- **logs** : `backend/tests/api/test_configured_agent_logs.py`

« Garde retirée » : la protection a été enlevée en mémoire et le test a bien échoué.

| Critère | Preuve | Résultat |
|---|---|---|
| AC-1 | agents `test_member_creates_private_agent_guest_refused` ; access `test_scope_person_action_matrix` ; `AgentsPanel.test.tsx` | Couvert |
| AC-2 | agents `test_invalid_configuration_creates_nothing` ; `backend/tests/test_configured_agent_schemas.py` ; `AgentsPanel.test.tsx` | Couvert |
| AC-3 | agents `test_unreadable_bases_answer_alike` (création, modification) | Couvert |
| AC-4 | access `test_scope_person_action_matrix` (20 cas) ; `backend/tests/test_authz.py::test_agent_actions` ; `SharingSection.test.tsx` | Couvert, garde retirée |
| AC-5 | agents `test_share_with_foreign_or_unknown_person` ; `SharingSection.test.tsx` (messages strictement égaux) | Couvert |
| AC-6 | access `test_foreign_and_private_agents_look_missing`, `test_queries_filter_the_organization_explicitly` | Couvert, garde retirée (404 remplacé par 403, vu par la matrice d'AC-4) |
| AC-7 | runs `test_partial_access_keeps_unreadable_base_out` ; `ConfiguredConversation.test.tsx` | Couvert |
| AC-8 | runs `test_no_readable_base_refused_before_model` ; `ConfiguredConversation.test.tsx` | Couvert |
| AC-9 | runs `test_hidden_drive_document_is_undetectable` (droits copiés, contrôle en direct) | Couvert, avec un Drive simulé |
| AC-10 | runs `test_hostile_instructions_change_nothing` ; `backend/tests/agents/test_rag_prompt.py::test_hostile_instructions_stay_in_their_zone` ; `backend/tests/agents/test_rag_graph.py::test_only_generate_gets_the_instructions` | Couvert, garde retirée. Modèle simulé : prouve l'isolement, pas l'obéissance d'un vrai modèle |
| AC-11 | runs `test_model_choice_then_agent_then_organization` ; `backend/tests/services/test_model_gateway.py::test_agent_default_model` | Couvert |
| AC-12 | runs `test_confidential_scope_follows_the_reader`, `test_usable_models_follow_the_reader` ; `ConfiguredConversation.test.tsx` | Couvert, garde retirée |
| AC-13 | runs `test_conversation_is_private_to_its_person` | Couvert |
| AC-14 | guests `test_guest_reader_asks_and_opens_citation` ; `ChatPanel.test.tsx` « guest sees shared agents only » ; `Citations.test.tsx` | Couvert |
| AC-15 | guests `test_guest_reader_is_refused_everywhere_else` (parcourt toutes les routes), `test_guest_can_only_be_reader`, `test_demotion_during_base_addition_leaves_no_guest_editor` | Couvert, garde retirée |
| AC-16 | guests `test_guest_never_gets_drive_even_connected` (connecté ailleurs, rétrogradé) | Couvert, garde retirée à l'exécution et à la citation |
| AC-17 | agents `test_administrator_manages_without_reading` ; access, matrice ; `AdminAgentsPanel.test.tsx` | Couvert, garde retirée |
| AC-18 | runs `test_changes_apply_to_the_next_message` | Couvert, garde retirée |
| AC-19 | runs `test_unshared_or_deleted_agent_stops_conversation` (partage retiré, agent supprimé) ; `ConfiguredConversation.test.tsx` | Couvert |
| AC-20 | agents `test_owner_keeps_and_unplugs_inaccessible_base`, `test_departure_releases_agents_and_shares` (départ, retrait, rétrogradation) ; runs `test_owner_without_the_base_does_not_stop_others` ; `AgentsPanel.test.tsx` | Couvert, garde retirée. Le nom cité dans le plan n'existe pas (problème 6) |
| AC-21 | runs `test_builtin_and_configured_conversations_do_not_mix` ; `test_conversations.py` inchangé ; `test_rag_agent.py`, un test adapté pour `without_texts` | Couvert, garde retirée |
| AC-22 | `backend/tests/db/test_isolation.py::test_new_tables_leak`, `test_conversation_cannot_point_at_foreign_agent` ; `test_db_roles.py` ; `test_migrations.py::test_0010_downgrade_and_upgrade`, `test_configured_agent_deletions` | Couvert |
| AC-23 | logs `test_every_action_logged_without_content` ; `auditFormat.test.ts` | Couvert, garde retirée. Limite : problème 4 |

## Constitution, plan et ADR-0012

- **Constitution** : aucun écart. Pas de vrai modèle en test, modèles construits par `get_chat_model()`, pas de secret, pas de nouvelle dépendance, permissions sur chaque route, confirmation avant suppression et désignation.
- **Base de données** : RLS forcé et droits de chaque rôle Postgres conformes pour les nouvelles tables de la migration 0010.
- **Interface** : aucun HTML injecté ; `lib/api.ts` correspond aux schémas Pydantic. Le seul test de rôle nouveau, `canOwnAgent` (`frontend/src/lib/roles.ts:47`), était prévu par T025. Il filtre une liste ; le serveur reste seul juge.
- **`docs/architecture.md`** : exact pour les 67 routes et leurs permissions.
- **Écarts non notés au Journal** : problèmes 1 et 6.
- **Hors périmètre, sans objection** : `without_texts` étendu aux agents intégrés (accord de l'utilisateur, rapporté par l'agent qui a commandé la revue) ; attente dans le test de reclassement de la spec 010 (test seulement).

## Problèmes

### Bloquant

Aucun.

### Majeur

Aucun.

### Mineur

**1. La limite `RAG_MAX_KNOWLEDGE_BASES` ne s'applique pas aux agents configurés** (confirmé par une sonde)

- Où : `backend/app/api/routes/agents.py:488` et `:844` ; `backend/app/services/configured_agents.py:427` et `:495`. La limite n'est lue que pour l'agent `rag` (`agents.py:337`).
- Scénario : l'exploitant met la limite à 1. Un agent à 2 bases est créé (201) et répond (200). La même question à l'agent `rag` est refusée (422). Le formulaire ne peut plus afficher les modèles, car il utilise la route de `rag`.
- Effet : une limite de coût contournée, seulement si elle a été abaissée sous 10. Aucune fuite.
- Correction : appliquer `max_knowledge_bases(settings)` à la création, à la modification et à l'exécution, ou écrire que la limite ne vaut que pour `rag`.

**2. La personne désignée propriétaire garde son ancien partage** (confirmé par une sonde)

- Où : `backend/app/services/configured_agents.py:684` (`assign_owner`).
- Scénario : l'agent est partagé avec Eve, puis un administrateur la désigne propriétaire. Eve se voit dans ses « Personnes ajoutées », et l'agent est annoncé partagé avec des personnes alors qu'elle seule y a accès. La route de partage refuse pourtant ce cas (409).
- Effet : affichage trompeur. Si l'agent change encore de propriétaire, Eve garde aussi un accès par ce vieux partage (déduit du code, non exécuté).
- Correction : supprimer ce partage dans la même transaction, avec sa trace d'audit, ou ne pas le compter. Vérifier d'abord avec P4.

**3. Un texte tapé pendant l'enregistrement est perdu, et l'écran dit « Enregistré »** (confirmé par un test hors du dépôt)

- Où : `frontend/src/features/agents/AgentForm.tsx`, `onSave` (`setDraft(draftOf(updated))` et `setDraft(draftOf(created))`).
- Scénario : le nom vaut « Juridique A ». On clique sur « Enregistrer », puis on tape « BC » avant la réponse. Le champ revient à « Juridique A ». Même effet pour les instructions, par lecture.
- Correction : bloquer les champs pendant l'envoi, ou ne remplacer que ceux qui n'ont pas changé depuis.

**4. Le niveau DEBUG de la bibliothèque Anthropic peut écrire des contenus dans les journaux** (par lecture, non exécuté)

- Où : `backend/app/core/security_log.py:160` ne limite que `sse_starlette`. La bibliothèque écrit les options de chaque requête en DEBUG (`anthropic/_base_client.py:604`).
- Scénario : l'exploitant active ce niveau, par exemple avec `ANTHROPIC_LOG=debug`. La question, les passages et les instructions vont alors dans les journaux. Le test d'AC-23 utilise un modèle simulé et ne peut pas le voir.
- Le risque existait avant cette spec, mais FR-22 le concerne. OpenAI et Google : non vérifiés.
- Correction : limiter aussi ces journaux au niveau INFO au démarrage.

**5. Un caractère Unicode invalide donne une erreur 500 au lieu de 422** (confirmé par une sonde)

- Où : réponse 422 par défaut de FastAPI, donc probablement aussi sur les autres routes (non vérifié).
- Scénario : une requête fabriquée à la main envoie `"\ud800"` dans le nom, la description ou les instructions. Rien n'est créé et rien ne fuit.
- Correction : un gestionnaire 422 commun qui ne renvoie pas la valeur reçue.

**6. Le plan cite un test qui n'existe pas**

- Où : `specs/009-agents-configures/plan.md:378`, `test_owner_loses_base_leaves_or_becomes_guest`.
- Le critère AC-20 est bien couvert, par les trois tests backend du tableau.
- Correction : mettre à jour la ligne.

## Recommandations

1. Corriger 2 et 3 avant la fusion si possible : ils sont petits et visibles.
2. Décider du sens voulu pour le problème 1 (appliquer la limite ou la documenter).
3. Traiter 4 et 5 dans un correctif commun : ils dépassent cette spec.
4. Passer la spec en `done`. Cette revue ne l'a pas fait, car sa consigne interdisait de modifier la spec.

## Non vérifié

- La suite complète et `check.ps1` : résultats transmis, non relancés.
- L'affichage dans un vrai navigateur, sur téléphone et au lecteur d'écran. Clavier et focus : seulement lus dans le code et les tests.
- L'obéissance d'un vrai modèle à des instructions hostiles.
- Un vrai Google Drive.
- Les tests `live`, `models` et `infra`, et les évaluations.
- La version construite de l'interface.
- Les courses entre requêtes : vérifiées par les tests existants et la lecture des verrous, sans test de charge.

## Suites données (23 décembre 2026)

L'utilisateur a demandé la correction des problèmes 1 à 5 après la fusion. Chaque test a d'abord échoué sur l'ancien code.

| N° | Correction | Test |
|---|---|---|
| 1 | Limite appliquée à la création, à l'ajout d'une base et au début d'une conversation (409 `too_many_agent_knowledge_bases`). Une conversation commencée continue, comme pour `rag`. Un agent plus ancien reste modifiable. | `test_operator_limit_of_bases_applies`, `test_operator_limit_of_bases_applies_to_a_new_conversation` |
| 2 | Le partage nominatif du nouveau propriétaire est supprimé et journalisé (`became_owner`). | `test_new_owner_loses_the_share_they_had` |
| 3 | Les champs sont bloqués pendant l'enregistrement. | `AgentsPanel.test.tsx`, « pendant l'enregistrement… » |
| 4 | Niveau DEBUG bloqué pour Anthropic, OpenAI et Google. Les journaux HTTP d'Anthropic (`httpx2`, `httpcore2`) sont limités aux avertissements. | `test_provider_libraries_never_log_a_request` |
| 5 | Un 422 commun à toutes les routes, sans la valeur reçue. | `test_invalid_unicode_is_a_validation_error` |
| 6 | Plan corrigé avant la fusion. | — |
