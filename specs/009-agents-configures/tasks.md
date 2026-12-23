# Tâches de la spec 009 — Agents configurés et partagés

**État** : découpage relu le 22 décembre 2026 ; l'utilisateur a demandé d'enchaîner sur l'implémentation. [Spec](spec.md) · [Plan](plan.md) · [ADR-0012](../../docs/adr/0012-acces-agents-configures-et-lecteur-invite.md)

**Règles communes**

- Écrire le test nommé, le voir échouer pour la raison attendue, implémenter, lancer `check.ps1`, cocher.
- **Garde** : mutation temporaire du code qui doit faire échouer le test. La restaurer, la vérifier par empreinte et la noter au Journal.
- Jamais deux `pytest` en même temps sur `forge_test`. Les tâches backend se suivent donc toutes. `[P]` ne concerne qu'une tâche d'interface.
- Un inventaire de test est mis à jour dans la tâche qui le casse. Une route à méthode non sûre rejoint `UNSAFE_ROUTES_REVIEWED` dans la tâche qui la crée, et `route_requests.py` si le générateur ne sait pas construire son corps.
- **Invités** : jusqu'à **T018**, ils n'ont pas `configured_agents:use` et ne peuvent être ni membres d'une base, ni destinataires d'un partage. T016 et T017 posent les protections avant.

Sauf mention contraire, les tests cités sont dans `backend/tests/api/`.

## Phase 1 — Socle

- [x] **T001** `backend` — Migration `0010` : trois tables, `conversations.configured_agent_id`, RLS forcé, droits par colonne, retour arrière. Miroir dans `db/tables.py`. **Fichiers** — `migrations/versions/0010_configured_agents.py`, `app/db/tables.py`. **Tests** — `tests/db/test_isolation.py::test_new_tables_leak[configured_agent…]` et `::test_conversation_cannot_point_at_foreign_agent` ; `tests/db/test_migrations.py::test_0010_downgrade_and_upgrade`, avec les `CHECK`, les cascades et le `SET NULL` de l'agent seul. **Inventaires** — `test_db_roles.py` (`APP_PRIVILEGES`, `COLUMN_PRIVILEGES`), `test_isolation.py` (`NEW_TABLE_ACCESS`), `test_migrations.py` (`EXPECTED_TABLES`). **Garde** — politique avec `WITH CHECK (true)` ; `UPDATE` accordé sur `kind`. **AC-22**.
- [x] **T002** `backend` — Permissions `configured_agents:use`, `:create` et `:administer` pour les Propriétaires, Admins et Membres selon le plan, **aucune pour l'Invité**. Fonction pure `agent_actions`. **Fichiers** — `core/authz.py`, `schemas/common.py`, `frontend/src/lib/api.ts`, `auditFormat.ts` (libellés). **Test** — `tests/test_authz.py::test_agent_actions` : chaque combinaison de propriété, de partage et de permissions. **Inventaires** — `test_authz.py`, `test_members.py` et `test_organizations.py` (listes de permissions recopiées). **Garde** — partage avec l'organisation accordé sans `agents:use`. **Dépend de T001. AC-4**.
- [x] **T003** `backend` — Schémas du plan, bornes et refus des champs inconnus, avec leurs types dans `api.ts`. Actions d'audit `agent.*` et leurs libellés, exigés par les `Record` exhaustifs. **Fichiers** — `schemas/configured_agents.py`, `schemas/audit.py`, `frontend/src/lib/api.ts`, `auditFormat.ts`. **Test** — `tests/test_configured_agent_schemas.py` : type inconnu, outil, aucune base, 11 bases, doublon, textes trop longs, caractère NUL, `kind` à la modification. **Dépend de T002. AC-2**.

## Phase 2 — Gestion des agents

- [x] **T004** `backend` — Départs d'abord : `release_person` supprime les partages reçus et met les agents « sans propriétaire », dans la transaction d'un départ, d'une exclusion ou d'un passage en Invité. Sans elle, la clé étrangère ferait échouer le départ dès qu'un agent existe. Aide de monde `world.agent(…)`. **Fichiers** — `services/configured_agents.py`, `services/memberships.py`, `tests/factories.py`. **Test** — `test_configured_agents.py::test_departure_releases_agents_and_shares`, pour les trois cas, avec les entrées d'audit et l'annulation complète si l'opération échoue. **Dépend de T003. AC-20**.
- [x] **T005** `backend` — Porte `require_agent`, création, liste de mes agents et détail du propriétaire. Bases vérifiées par `require_readable`, modèle par défaut vérifié, adhésion du créateur relue en `FOR SHARE`. **Fichiers** — `core/authz.py`, `core/security_log.py`, `services/configured_agents.py`, `routes/configured_agents.py`, `main.py`. **Tests** — `test_configured_agents.py::test_member_creates_private_agent_guest_refused`, `::test_invalid_configuration_creates_nothing`, `::test_unreadable_bases_answer_alike[create]`, `::test_creation_during_demotion_leaves_no_guest_owner`. **Inventaires** — `test_route_protection.py`, `test_permission_matrix.py`, `tests/test_security_log.py`. **Garde** — contrôle des bases retiré ; 404 remplacé par 403. **Dépend de T004. AC-1, AC-2, AC-3**.
- [x] **T006** `backend` — Modification, y compris la portée « organisation » et la liste entière des bases. Une base ajoutée doit être lisible. Une base inaccessible reste branchée, sans nom, et peut être débranchée. **Fichiers** — `services/configured_agents.py`, `routes/configured_agents.py`. **Tests** — `test_configured_agents.py::test_unreadable_bases_answer_alike[update]`, `::test_owner_keeps_and_unplugs_inaccessible_base`, `::test_unchanged_update_writes_nothing`. **Garde** — nom d'une base inaccessible rendu au propriétaire. **Dépend de T005. AC-2, AC-3, AC-20**.
- [x] **T007** `backend` — Partage nominatif par adresse et retrait, avec l'adhésion verrouillée avant l'agent. **Fichiers** — `services/configured_agents.py`, `routes/configured_agents.py`. **Tests** — `test_configured_agents.py::test_share_with_foreign_or_unknown_person`, `::test_sharing_never_adds_a_base_member`, `::test_share_during_departure`. **Garde** — réponse distincte pour une personne d'une autre organisation. **Dépend de T006. AC-5**.
- [x] **T008** `backend` — Vue de gestion, suppression et désignation d'un propriétaire. L'ancien perd l'accès, sauf partage (P4). Se désigner soi-même écrit `agent.admin_access`. **Fichiers** — `services/configured_agents.py`, `routes/configured_agents.py`. **Tests** — `test_configured_agents.py::test_administrator_manages_without_reading`, qui compare la liste **exacte** des champs, et `::test_designation_during_demotion`. **Garde** — description ajoutée à la vue de gestion. **Dépend de T007. AC-17**.
- [x] **T009** `backend` — Matrice complète portée × personne × action pour les routes existantes, et réponses identiques pour un agent invisible. L'Invité y est refusé partout ; T013 et T018 complètent la matrice. **Tests** — `test_configured_agent_access.py::test_scope_person_action_matrix`, `::test_foreign_and_private_agents_look_missing`. **Garde** — filtre explicite d'organisation retiré ; portée « organisation » ignorée. **Dépend de T008. AC-4, AC-6**.

## Phase 3 — Exécution

- [x] **T010** `agent` — Instructions échappées dans leur zone, règle fixe ajoutée au message système, version `agent-instructions-v1`. Seul `generate` les reçoit, par `RagContext`. **Fichiers** — `agents/rag/{prompts,context,graph}.py`. **Tests** — `tests/agents/test_rag_prompt.py::test_prompt_without_instructions_is_unchanged`, sur une empreinte prise **avant** la modification, et `::test_hostile_instructions_stay_in_their_zone` ; `tests/agents/test_rag_graph.py::test_only_generate_gets_the_instructions`. **Garde** — échappement retiré ; instructions passées à `contextualize`. **Dépend de T003. AC-10**.
- [x] **T011** `backend` — `decide()` reçoit le modèle par défaut de l'agent. Inutilisable ou non permis : `agent_default_model_unavailable`, sans repli. **Fichiers** — `services/model_gateway.py`, `routes/agents.py` (`REFUSALS`). **Test** — `tests/services/test_model_gateway.py::test_agent_default_model`, choix explicite et absence de défaut compris. **Garde** — repli sur le modèle de l'organisation. **Dépend de T005. AC-11, AC-12**.
- [x] **T012** `backend` — Calcul des bases d'un agent pour la personne qui demande (lisibles et total), et route des modèles utilisables. Aucune base lisible : 409. **Fichiers** — `services/configured_agents.py`, `routes/agents.py`. **Test** — `test_configured_agent_runs.py::test_usable_models_follow_the_reader` : Alice et Eve n'obtiennent pas la même liste. **Dépend de T009, T011. AC-8, AC-11, AC-12**.
- [x] **T013** `backend` — Premier message en flux : agent relu, bases, décision, connexion rendue, vecteur, conversation avec toutes les bases branchées, usage au nom de l'agent. Tant que T014 n'est pas faite, tout `thread_id` reçoit le 404 d'une conversation inexistante. **Fichiers** — `routes/agents.py`, `services/{conversations,model_gateway}.py`. **Tests** — `test_configured_agent_runs.py::test_partial_access_keeps_unreadable_base_out`, `::test_no_readable_base_refused_before_model`, `::test_model_choice_then_agent_then_organization`, `::test_confidential_scope_follows_the_reader`, `::test_agent_deleted_before_conversation_is_created`, `::test_no_connection_held_during_the_model`. Ajouter l'action « interroger » à la matrice de T009. **Garde** — `readable_now` remplacé par les bases branchées. **Dépend de T010, T012. AC-1, AC-4, AC-7, AC-8, AC-11, AC-12**.
- [x] **T014** `backend` — Messages suivants : bases de la conversation ∩ bases branchées ∩ bases lisibles, instructions relues, partage et existence de l'agent vérifiés. **Fichiers** — `routes/agents.py`, `services/conversations.py`. **Tests** — `test_configured_agent_runs.py::test_changes_apply_to_the_next_message` (base rebranchée, P3, et base supprimée, P5, comprises), `::test_unshared_or_deleted_agent_stops_conversation`, `::test_owner_without_the_base_does_not_stop_others`. **Garde** — intersection avec les bases branchées retirée ; base ajoutée acceptée. **Dépend de T013. AC-18, AC-19, AC-20**.
- [x] **T015** `backend` — Cas adverses et non-régression. **Tests** — `test_configured_agent_runs.py::test_hostile_instructions_change_nothing`, `::test_hidden_drive_document_is_undetectable`, `::test_conversation_is_private_to_its_person`, `::test_builtin_and_configured_conversations_do_not_mix` ; `tests/test_registry.py::test_configured_is_a_reserved_name`. Les suites `test_rag_agent.py` et `test_conversations.py` passent sans modification. **Garde** — recherche de conversation sans l'agent configuré. **Dépend de T014. AC-9, AC-10, AC-13, AC-21**.

## Phase 4 — Invités

Ordre imposé : les protections (T016, T017), puis l'ouverture (T018). Dans T016 et T017, les tests donnent eux-mêmes `configured_agents:use` à l'Invité et insèrent sa ligne de Lecteur.

- [x] **T016** `backend` — Drive exige `drive:connect` dans l'organisation active : paramètre obligatoire `permitted` de `drive_scope` et `may_read`, avis `drive_not_permitted` et son message français. **Fichiers** — `services/drive_access.py`, `routes/{agents,conversations,documents,search}.py`, `schemas/drive.py`, `frontend/src/lib/{api,errors}.ts`. **Tests** — `test_configured_agent_guests.py::test_guest_never_gets_drive_even_connected` : connexion venue d'une autre organisation, puis Membre rétrogradé ; aucun appel à Google, même avis pour deux questions, citation Drive en « accès retiré ». **Inventaires** — `tests/services/test_drive_access.py`, `tests/test_drive_schemas.py`, `errors.test.ts`. **Garde** — `permitted` forcé à vrai, dans la recherche puis dans la citation. **Dépend de T015. AC-16**.
- [x] **T017** `backend` — L'ouverture d'une citation passe à `configured_agents:use`. Balayage de toutes les routes déclarant `agents:use`, `knowledge_bases:use`, `knowledge_bases:administer` ou `kb:*`, lues dans l'application : un Invité Lecteur y reçoit 403. **Fichiers** — `routes/conversations.py`. **Tests** — `test_configured_agent_guests.py::test_guest_reader_is_refused_everywhere_else`, connexion Drive comprise. **Inventaire** — `test_route_protection.py` (ligne 191). **Garde** — `knowledge_bases:use` donnée à l'Invité : le balayage échoue. **Dépend de T016. AC-13, AC-15**.
- [x] **T018** `backend` — **Ouverture aux Invités** : `configured_agents:use` leur est donnée. `assignable_kb_roles` les rend éligibles comme Lecteurs seulement, avec l'adhésion lue en `FOR SHARE`. Le message `member_not_eligible` est corrigé. **Fichiers** — `core/authz.py`, `services/knowledge_bases.py`, `frontend/src/lib/errors.ts`. **Tests** — `test_configured_agent_guests.py::test_guest_reader_asks_and_opens_citation`, `::test_guest_can_only_be_reader`, `::test_demotion_during_base_addition_leaves_no_guest_editor`. Les tests de T016 et T017 passent sans permission ajoutée par le test. L'Invité désigné entre dans la matrice de T009, et l'agent partagé avec l'organisation lui reste invisible, sauf partage nominatif (P2). **Inventaires** — `test_kb_members.py` (lignes 153, 166 et 387), `test_authz.py`, `test_permission_matrix.py`. **Garde** — rôle Éditeur permis ; verrou retiré. **Dépend de T017. AC-4, AC-14, AC-15, AC-16**.

## Phase 5 — Journaux

- [x] **T019** `backend` — Preuve transversale sur le journal d'audit, l'usage et les journaux applicatifs. Des textes reconnaissables sont placés dans tous les champs, questions, réponses et documents. **Test** — `test_configured_agent_logs.py::test_every_action_logged_without_content` : création, modification, partage, retrait, désignation, exécution réussie, refusée et en erreur, suppression, refus de permission. **Garde** — nom de l'agent ajouté aux détails d'une entrée. **Dépend de T018. AC-23**.

## Phase 6 — Interface

Ordre : T020, **T029**, **T030**, puis T021 et la suite. T029 et T030 ont été ajoutées le 23 décembre 2026 (P7), puis faites en avance, à la demande de l'utilisateur : elles ne dépendent pas du serveur.

- [x] **T020** `frontend` — Fonctions du client, messages des nouveaux codes, et cible `builtin` ou `configured` dans `useChat` et `useUsableModels`. **Fichiers** — `lib/{api,errors}.ts`, `features/chat/{useChat,useUsableModels}.ts`. **Tests** — `api.test.ts` (chemins, corps sans bases, flux), `errors.test.ts` ; `ChatPanel.test.tsx` passe sans modification. **Dépend de T018. AC-21**.
- [x] **T029** `frontend` — Socle du style (P7) : variables de couleur claires et sombres, polices servies par Forge, menu sur le côté à la place des onglets, menu repliable sur téléphone. Les écrans non refaits s'affichent sur une surface claire. **Fichiers** — `index.css`, `App.tsx`, `features/organizations/OrganizationSwitcher.tsx`, `package.json`. **Test** — `App.test.tsx` : flèches haut et bas, Début et Fin, ouverture et fermeture du menu avec focus rendu ; permissions, garde de dépôt et retour de Google inchangés. **Preuve visuelle** — captures claires et sombres, ordinateur et téléphone, de chaque onglet. **P7**.
- [x] **T030** `frontend` — Discussion actuelle dans le nouveau style (P7), sans changement de comportement : question, réponse, passage cité sur sa feuille, bases et modèle. **Fichiers** — `features/chat/{ChatPanel,AnswerText,Citations,KnowledgeBasePicker,ModelPicker}.tsx`. **Test** — les tests existants de `features/chat/` passent sans modification. **Preuve visuelle** — comme T029, avec une réponse, une erreur et un refus. **Dépend de T029. AC-21, P7**.
- [x] **T021** `frontend` — Chat avec un agent configuré : deux groupes d'agents, accès partiel, propriétaire à contacter, modèle à choisir si le défaut est inutilisable, mention de confidentialité. **Fichiers** — `features/chat/ChatPanel.tsx`, `ConfiguredConversation.tsx`, `ModelPicker.tsx`. **Test** — `ConfiguredConversation.test.tsx` : envoi bloqué sans base lisible, aucun nom de base, 404 au message suivant. **Dépend de T030. AC-7, AC-8, AC-11, AC-12, AC-19**.
- [x] **T022** `frontend` — Parcours Invité : aucun appel aux agents intégrés, pas de « Télécharger l'original », avis Drive sans bouton de connexion. Aide du formulaire des membres d'une base. **Fichiers** — `features/chat/{ChatPanel,Citations}.tsx`, `features/knowledge-bases/MembersSection.tsx`. **Tests** — `ChatPanel.test.tsx::guest sees shared agents only`, `Citations.test.tsx::hides the original without knowledge_bases:use`, `MembersSection.test.tsx`. **Dépend de T021. AC-14, AC-15, AC-16**.
- [x] **T023** `frontend` — Onglet « Agents » (P6) : catalogue avec recherche et listes « Mes agents » et « Partagés avec moi » ; création et modification en trois étapes avec aperçu, sans appel à un modèle ; suppression confirmée, compteur et avertissement sur les instructions. **Fichiers** — `App.tsx`, `features/agents/{AgentsPanel,AgentForm,AgentPreview,useConfiguredAgents}`. **Test** — `AgentsPanel.test.tsx` : un agent partagé n'est pas dans « Mes agents » et n'offre pas de modification, recherche, saisie gardée d'une étape à l'autre, parcours au clavier, base « non accessible » débranchable, textes piégés affichés en texte brut. **Dépend de T029. AC-1, AC-2, AC-20**.
- [x] **T024** `frontend` — Partage : organisation, ajout par adresse, retrait, rappel que les bases ne sont pas partagées. **Fichiers** — `features/agents/SharingSection.tsx`. **Test** — `SharingSection.test.tsx`, avec le même message pour une personne inconnue ou d'une autre organisation. **Dépend de T023. AC-4, AC-5**.
- [x] **T025** `frontend` — Gestion par les administrateurs : champs de FR-16, « sans propriétaire », désignation et suppression confirmées, avertissement avant de se désigner soi-même. **Fichiers** — `features/agents/AdminAgentsPanel.tsx`, `lib/roles.ts`. **Test** — `AdminAgentsPanel.test.tsx` : un Invité n'est pas proposé. **Dépend de T023. AC-17**.
- [x] **T026** `frontend` [P] — Journal : détails des actions `agent.*` et cible abrégée pour un UUID. Seules les clés connues s'affichent. Parallélisable avec T021 à T025, T029 et T030 : fichiers disjoints, aucune base de test. **Fichiers** — `features/audit/auditFormat.ts`. **Test** — `auditFormat.test.ts`, avec une clé inconnue ignorée. **Dépend de T020. AC-23**.

## Phase 7 — Clôture

- [x] **T027** `docs` — Architecture (routes, matrice, données), guides backend et frontend, `CLAUDE.md` des deux couches si une règle change, renvoi de la spec 004 (FR-6 et FR-65) à la décision Q5. **Preuve** — chaque route et permission du code figure dans `docs/architecture.md`. **Dépend de T019, T022, T024, T025, T026. AC-1 à AC-23**.
- [x] **T028** `backend` — `.\scripts\check.ps1` vert de bout en bout. Relire le tableau ci-dessous : chaque AC a son test, chaque garde est notée au Journal. **Dépend de T027. AC-1 à AC-23**.

## Récapitulatif des preuves

T027 et T028 couvrent tous les critères et ne sont pas répétées.

| Critère | Tâches principales |
|---|---|
| AC-1 | T005, T013, T023 |
| AC-2 | T003, T005, T006, T023 |
| AC-3 | T005, T006 |
| AC-4 | T002, T009, T013, T018, T024 |
| AC-5 | T007, T024 |
| AC-6 | T009 |
| AC-7 | T013, T021 |
| AC-8 | T012, T013, T021 |
| AC-9 | T015 |
| AC-10 | T010, T015 |
| AC-11 | T011, T012, T013, T021 |
| AC-12 | T011, T012, T013, T021 |
| AC-13 | T015, T017 |
| AC-14 | T018, T022 |
| AC-15 | T017, T018, T022 |
| AC-16 | T016, T018, T022 |
| AC-17 | T008, T025 |
| AC-18 | T014 |
| AC-19 | T014, T021 |
| AC-20 | T004, T006, T014, T023 |
| AC-21 | T015, T020, T030 |
| AC-22 | T001 |
| AC-23 | T019, T026 |

## Journal

- **22 décembre 2026 — T001 à T003 (phase 1).** Suites ciblées vertes : 1 156 tests backend et 512 tests frontend ; ruff, mypy, oxlint et tsc passent. Chaque garde a été restaurée, avec la même empreinte. Suite complète verte ensuite : 3 952 tests backend et 512 tests frontend (total corrigé le 23 décembre : 25 tests avaient été comptés deux fois).
  - **T001**
    - Tests ajoutés en plus de ceux nommés : `test_configured_agent_constraints` et `test_configured_agent_deletions`. `test_membership_still_used_by_a_base_cannot_be_deleted` couvre maintenant l'agent possédé et le partage reçu.
    - Gardes vues rouges : politique avec `WITH CHECK (true)` ; `UPDATE` accordé sur `kind` ; `SET NULL` sans liste de colonnes.
    - Retirer la clause `WITH CHECK` ne fait rien échouer : Postgres applique alors `USING` aux écritures. La garde utilise donc `WITH CHECK (true)`.
    - Inventaires modifiés en plus : `tests/db/conftest.py` (un agent par organisation), `WRITES` de `test_isolation.py`, `MODEL_COLUMNS` de `test_migrations.py` et `tests/evaluations/test_surface.py` (liste des tables).
    - Les deux clés étrangères de `configured_agent_knowledge_bases` ont un nom court : le nom habituel dépasse 63 caractères.
  - **T002**
    - Gardes vues rouges : partage avec l'organisation accordé sans `agents:use` ; `configured_agents:use` donnée à l'Invité.
    - Les actions `agent:*` ne sont pas encore des permissions déclarables par une route : `require_agent` les ajoutera (T005).
  - **T003**
    - Gardes vues rouges : champ inconnu accepté à la modification ; caractère NUL accepté ; base en double acceptée.
    - Choix que le plan ne fixait pas : la portée de la vue de gestion vaut `private`, `people` ou `organization` ; à la modification, `null` n'est accepté que pour `default_model_id`, qu'il retire. Le caractère NUL est aussi refusé dans l'adresse d'un partage et dans la question.
    - Inventaire modifié en plus : `tests/test_model_schemas.py` (liste des actions d'audit).
- **22 et 23 décembre 2026 — T004 à T009 (phase 2).** Chaque garde a été vue rouge par une mutation temporaire, puis restaurée avec la même empreinte sha256. Suite complète verte : 4 034 tests backend et 512 tests frontend ; ruff, mypy, oxlint et tsc passent.
  - **T004**
    - Le motif d'un partage perdu vaut `left_organization` (départ ou exclusion) ou `role_changed`. Le test vérifie aussi que les agents et partages de la même personne dans une autre organisation ne changent pas.
  - **T005**
    - Gardes : contrôle des bases retiré ; 404 remplacé par 403 ; verrou de l'adhésion du créateur retiré.
    - Test ajouté : `test_base_deleted_while_it_is_plugged_in` (404, jamais une erreur 500).
    - Inventaire modifié en plus : `tests/evaluations/test_surface.py` (liste des routes), complété par T006, T007 et T008, et `tests/db/test_db_roles.py`, qui la relit.
  - **T006**
    - Gardes : nom d'une base inaccessible rendu au propriétaire ; base ajoutée non vérifiée.
    - Tests ajoutés : `test_owner_changes_configuration_and_scope` et `test_default_model_is_allowed_and_available_when_chosen` (création et modification).
    - Changer la portée « organisation » écrit `agent.shared` ou `agent.unshared`, pas `agent.updated`. Un modèle par défaut refusé est journalisé comme une création ou une modification refusée.
  - **T007**
    - Gardes : réponse distincte pour une personne d'une autre organisation ; verrou de la personne visée retiré.
    - Choix que le plan ne fixait pas : partager un agent avec son propre propriétaire répond 409 `agent_already_shared`.
  - **T008**
    - Gardes : description ajoutée à la vue de gestion ; verrou de la personne désignée retiré ; propriétaire non relu sur l'agent verrouillé.
    - Test ajouté : `test_owner_replaced_during_a_change_is_refused`.
    - Un administrateur qui se désigne écrit deux entrées : `agent.owner_changed`, qui garde l'ancien propriétaire, puis `agent.admin_access`.
  - **T009**
    - Gardes : filtre explicite d'organisation retiré, dans la porte puis dans la liste ; portée « organisation » ignorée ; 404 remplacé par 403 ; étape 1 de `require_agent` ouverte à tout membre.
    - Tests ajoutés : `test_queries_filter_the_organization_explicitly`, car le RLS cache à lui seul l'absence du filtre, et `test_guest_who_still_owns_an_agent_is_stopped_at_the_door`.
- **23 décembre 2026 — T010 à T015 (phase 3).** Chaque garde a été vue rouge par une mutation temporaire, puis restaurée avec la même empreinte sha256. `test_rag_agent.py` et `test_conversations.py` passent sans modification. Aucun schéma Pydantic n'a changé. Suite complète verte : 4 070 tests backend et 512 tests frontend ; ruff, mypy, oxlint et tsc passent.
  - **T010**
    - Empreinte des messages sans instructions prise avant toute modification (`a3063bba…`) : inchangée ensuite. `RAG_PROMPT_VERSION` reste `rag-v3`.
    - Gardes : échappement retiré ; instructions passées à `contextualize`.
    - Test ajouté : `test_agent_instructions_version_is_pinned`, l'empreinte des deux textes fixes.
  - **T011**
    - Garde : repli sur le modèle de l'organisation.
    - `agent_default_model_id` est un argument obligatoire de `decide()`, comme `confidential` : un appel ne peut pas l'oublier. Inventaire modifié en plus : `test_decide_takes_no_content`.
    - Un défaut d'agent inutilisable répond toujours `agent_default_model_unavailable`, même si aucun modèle n'est utilisable.
  - **T012**
    - La configuration et les bases d'un agent sont lues en une seule requête : une modification concurrente est vue entière ou pas du tout.
    - `GET …/models` sans base lisible répond 409 sans écrire au journal d'audit : ce n'est pas une exécution. Un défaut d'agent inutilisable y donne `default_model_id: null`.
    - Inventaires modifiés : `test_route_protection.py`, `tests/evaluations/test_surface.py`, et la matrice de T009, qui gagne l'action « modèles ».
  - **T013**
    - Gardes : bases branchées à la place de `readable_now`, dans le calcul puis dans le refus ; suppression de l'agent non convertie en 404.
    - Le flux est partagé avec `rag` : `_decided`, `_start_rag` et `_rag_response` servent aux deux. `RunAgent` porte le nom du graphe et, pour un agent configuré, son identifiant, seul écrit dans les journaux.
    - Test ajouté : `test_embedding_unavailable_is_journaled_with_the_agent`.
  - **T014**
    - Gardes : intersection avec les bases branchées retirée ; base ajoutée acceptée.
    - Test ajouté : `test_access_obtained_later_counts_at_the_next_message`, pour l'étape 8 du flux.
    - `test_unshared_or_deleted_agent_stops_conversation` était déjà vert avant T014 : la porte `require_agent` suffit.
  - **T015**
    - Gardes : recherche de conversation sans l'agent configuré ; nom `configured` pris par un agent du registre.
    - Le document Drive caché est testé dans deux cas : exclu par les droits copiés, puis seulement par la vérification en direct.
- **23 décembre 2026 — T016 à T018 (phase 4).** Chaque garde a été vue rouge par une mutation temporaire, puis restaurée avec la même empreinte sha256. `test_rag_agent.py` passe sans modification. Dossiers touchés et inventaires verts : 2 010 tests backend et 514 tests frontend ; ruff, mypy, oxlint et tsc passent. La suite backend complète reste à lancer. Suite complète verte, avec T029 et T030 : 4 089 tests backend et 518 tests frontend ; ruff, mypy, oxlint, tsc et construction passent.
  - **T016**
    - Gardes : `permitted` forcé à vrai, dans la recherche puis dans la citation. Avec une connexion lisible, l'avis disparaît et la citation Drive s'ouvre : la fuite est réelle.
    - Le paramètre est aussi obligatoire sur `open_reader`, `FileAccess.reader` et `readable_passages`. La liste des fichiers d'un dossier branché (`services/drive_mounts.py`) le passe donc aussi.
    - Test ajouté : `test_permission_cannot_be_forgotten`. Inventaires modifiés en plus : `rerank_benchmark.py` et `sse.test.ts`.
  - **T017**
    - Gardes : `knowledge_bases:use` donnée à l'Invité ; recherche ouverte avec `configured_agents:use`.
    - Le balayage lit toutes les routes de l'application. La liste des routes ouvertes à un Invité est écrite en toutes lettres dans le test : une nouvelle route qui lui répond autre chose que 403 le fait échouer.
  - **T018**
    - Gardes : rôle Éditeur permis à un Invité ; verrou de l'adhésion retiré ; contrôle retiré du changement de rôle.
    - L'adhésion est verrouillée avant la base, dans l'ordre d'une rétrogradation. Un départ concurrent attend donc : la conversion de l'erreur de clé étrangère en 422, devenue inatteignable, est retirée.
    - Changer le rôle d'une personne qui n'est pas membre de la base répond toujours 404 ; le 422 vient ensuite.
    - Inventaires modifiés en plus : `test_configured_agents.py` et `test_conversation_persistence.py` (un Invité reçoit 404 pour la citation d'autrui). `test_guest_cannot_be_added` est remplacé par `test_guest_can_only_be_reader`.
    - Un Invité qui serait encore propriétaire d'un agent ne peut ni lire ses instructions, ni le modifier, ni le partager. Le plan lui laisse l'exécution et la suppression ; aucun parcours de l'API ne mène à cet état.
    - Faille fermée en plus : `knowledge_bases.create` relit et verrouille l'adhésion du créateur. Sans cela, un Membre rétrogradé pendant la création restait Propriétaire de la base, et pouvait la lire par un agent. Test : `test_demotion_during_base_creation_leaves_no_guest_owner`. Gardes : verrou retiré ; contrôle retiré.
- **23 décembre 2026 — T019 (phase 5).** Preuve transversale ajoutée. Le journal d'audit et l'usage ne contenaient aucun texte et aucune action ne manquait. Deux fuites trouvées dans les journaux applicatifs, corrigées.
  - **Fuite 1, erreur interne d'une exécution** : la trace écrite sur `forge.agents` contenait le texte de l'exception, qui peut citer la question ou la réponse. Elle garde maintenant les classes et les lignes de code, sans ce texte (`security_log.without_texts`). Étendu à `assistant` et `rag` avec l'accord de l'utilisateur du 23 décembre 2026 : cela remplace le choix de la spec 003 (trace complète). Tests adaptés : `test_agents_errors.py`, `test_model_errors.py`, `test_rag_agent.py`.
  - **Fuite 2, au niveau DEBUG seulement** : `sse_starlette` écrivait chaque morceau de réponse envoyé. Ce journal est limité au niveau INFO au démarrage de l'API, pour tous les agents (`hide_streamed_chunks`).
  - Gardes vues rouges, puis restaurées avec la même empreinte sha256 : nom de l'agent ajouté aux détails de `agent.updated` ; instructions mises dans une clé permise de l'usage ; question ajoutée à un journal applicatif ; trace complète rétablie ; limite de `sse_starlette` retirée.
  - Test instable corrigé, sans lien avec la phase : `test_rerank_service.py` (spec 010) libérait le calcul à la fin du délai de l'appelant, quelques millisecondes avant celle du service. 40 réussites sur 40 ; il échoue toujours si le contrôle du délai est retiré.
  - Vérification complète verte : 4 090 tests backend réussis, 54 sautés, 518 tests frontend.
- **23 décembre 2026 — T029 et T030 (nouveau style).** Faites avant T020, dans une copie séparée. Lint, types et construction verts.
  - Couleurs en variables Tailwind à deux valeurs, thème de l'ordinateur, polices Noto livrées avec l'application. Sur téléphone, le menu s'ouvre par un bouton et rend le focus. Les écrans pas encore refaits restent sur fond clair (`theme-light`) jusqu'à la spec 016.
  - Aucun test de `features/chat/` modifié. `tabs are keyboard reachable` passe des flèches gauche et droite aux flèches haut et bas. Quatre tests ajoutés pour le menu, vus rouges ; pour « pendant un dépôt, un choix ferme le menu », par le retrait temporaire de `menu?.close()`, restauré avec la même empreinte.
  - Défaut trouvé dans la version construite seulement : `light-dark()` y était calculé une fois pour toute la page, et le menu devenait illisible en thème clair. Corrigé par `@theme inline`, règle ajoutée à `docs/frontend/regles.md`.
  - Reste à corriger en T021 : deux citations ouvertes dans deux réponses se superposent, et celle de derrière reste atteignable au clavier.
- **23 décembre 2026 — T020 à T026 (écrans).** Faites dans une copie séparée, relues, puis réunies avec les boutons gris. 615 tests frontend verts ; captures regardées en clair, en sombre, sur ordinateur et téléphone. 35 gardes vues rouges, puis restaurées avec la même empreinte.
  - **T020** : `ChatPanel.test.tsx` passe sans modification. Gardes : bases envoyées à un agent configuré ; seul modèle restant présélectionné.
  - **T021** : `ChatPanel` découpé (`ChatFrame`, `ConversationLayout`) ; noms affichés « Documents » et « Assistant » ; une seule citation ouverte par conversation (défaut de T030 corrigé). Sur grand écran, la citation passait derrière le texte d'attente du panneau : corrigé (`split:z-1`), que jsdom ne peut pas tester. Sans base lisible, le champ de message est absent, comme sur la maquette.
  - **T022** : gardes sur les agents intégrés demandés sans `agents:use`, `rag` proposé sans `knowledge_bases:use`, original proposé à un Invité, bouton de connexion sur l'avis Drive.
  - **T023** : un seul envoi à la fin des étapes. Un modèle non permis pour une base confidentielle est expliqué et non sélectionnable. « Discuter » ouvre le chat sur l'agent ; quitter une saisie non enregistrée est confirmé. La fiche du catalogue ne dit pas avec qui l'agent est partagé : `GET /` ne le donne pas.
  - **T024** : chaque partage agit aussitôt, par ses propres routes.
  - **T025** : toute désignation est confirmée, pas seulement la sienne.
  - **T026** : liste fermée de clés pour toute action `agent.*`. Les clés de consommation de la spec 008 sont désormais en français.
- **23 décembre 2026 — T027 (documentation).** Comparaison automatique avec le code : les 67 routes, toutes les permissions et la matrice des rôles figurent dans `docs/architecture.md`. Nouvelle page `docs/backend/agents-configures.md`. Spec 004 : FR-6 et FR-65 renvoient à la décision Q5.
- **23 décembre 2026 — T028 (vérification finale).** Toutes les vérifications de `check.ps1`, lancées en parties : ruff, mypy, oxlint et tsc verts ; 4 090 tests backend réussis, 54 sautés ; 615 tests frontend. Chaque critère du tableau a son test et chaque garde est notée ci-dessus.
