# Revue : spec 003 — Passerelle modèles : catalogue, règles par organisation et choix du modèle

- **Date** : 2026-11-28
- **Relecteur** : sous-agent `reviewer`, en lecture seule. Seul ce fichier a été écrit : aucun code, aucun test, ni `spec.md`, `plan.md`, `tasks.md` ou un ADR modifié ; rien commité.
- **Branche** : `feat/003-passerelle-modeles`, 16 commits (82928b5 → 67a129a) depuis `36fda57` (base `main`) ; 105 fichiers, +11 070 / −473.
- **`scripts/check.ps1`** (lancé par moi : `powershell -NoProfile -File scripts/check.ps1`, depuis la racine) : **ALL CHECKS PASSED**, code 0. ruff format (131 fichiers déjà formatés), ruff check, mypy (58 fichiers, aucun problème), `infra: database` Healthy, **pytest 885 réussis + 11 sautés en 198,1 s**, oxlint, tsc (`tsc -b`), **vitest 19 fichiers, 134 tests**.
- **`RUN_INFRA=1 uv run pytest -m infra`** (lancé par moi, après check.ps1 et jamais en même temps) : **3 réussis** (893 désélectionnés) en 70,3 s. Ensuite, `forge-db-1` (`127.0.0.1:5433`, healthy) et `forge-ollama-1` (`127.0.0.1:11800`) tournent toujours, les volumes `forge_pgdata` et `forge_ollama` sont intacts et `git status` est propre.
- **Contre-épreuve du test instable** (lancée par moi, à la suite et seule) : `tests/api/test_agents_errors.py` exécuté 10 fois de suite : **10 exécutions sur 10 vertes** (2 tests chacune), l'incident du Journal n'est pas reproduit.
- **Tests `live`** : **aucun lancé** (consigne : ils sont payants et attendent l'accord de l'utilisateur, T044).
- **Verdict : APPROUVÉ AVEC RÉSERVES.** Le statut de la spec reste `review`, sans passer en `done` : les réserves ci-dessous doivent d'abord être levées.

### Justification du verdict

Je n'ai trouvé aucun problème bloquant dans le code. Les 40 critères automatisables ont chacun au moins un test vert, et j'ai lu en entier les tests des AC de sécurité. Ils prouvent bien le critère, avec des témoins négatifs :
- clé reconnaissable cherchée en entier et par fragments ;
- message secret de Carole cherché dans le journal ;
- `FakeModels.calls == []` et `built == []` ;
- réponse « autre organisation » comparée octet pour octet à celle d'un identifiant inconnu.

Les mutations notées au Journal montrent que chaque garde a été vue rouge. La décision du modèle est une fonction pure, appelée avant toute écriture, et l'AST garantit qu'elle n'a qu'un appelant. Les règles reposent sur le RLS forcé d'`organizations`, une contrainte `CHECK` et un `SELECT … FOR UPDATE`. La base empêche elle-même de changer le modèle d'une conversation, puisque `forge_app` n'a pas `UPDATE` sur `conversations`.

Quatre réserves empêchent de passer en `done` :

1. **T043, le contrôle manuel, n'est pas fait.** La clé Anthropic du `.env` est invalide, donc la connexion réelle, le chat en flux, l'écran Modèles au navigateur et `langgraph dev` n'ont pas été vérifiés. T043 et « Fin de phase 7 » restent décochées.
2. **T044, les tests `live` exigés, ne sont pas lancés** : AC-41 et AC-42 pour Claude (Q4 révisée). Ils attendent une clé valide et l'accord de l'utilisateur.
3. **Majeur M1 : les prix de Gemini 3.5 Flash et de GPT-5.5 sont « à confirmer »**, alors qu'ils sont déjà affichés aux Admins (écran Modèles) et aux Membres (sélecteur du chat). RP6 exige la validation de l'utilisateur avant `done`.
4. Des points **mineurs** sont listés plus bas. Aucun ne compromet l'isolation ni le secret des clés. Le plus utile à traiter : m1, le classement d'une erreur réseau d'outil en « modèle indisponible ».

---

## Critères d'acceptation

Légende : ✅ couvert, vert et vérifié par lecture · ⚠️ partiel ou en attente · ❌ non couvert. « (lu) » : test lu en entier. Les autres tests ont été vérifiés par leur nom, leur docstring et un échantillon. Chemins backend relatifs à `backend/`, chemins frontend relatifs à `frontend/`.

| AC | Test(s) | Statut | Remarque |
|---|---|:-:|---|
| AC-1 | `tests/llm/test_catalog.py::test_platform_catalog_has_each_provider_and_opus_default` ; `tests/api/test_model_rules.py::test_admin_sees_catalog_with_all_fields` ; `src/features/models/ModelsPanel.test.tsx` « affiche fournisseur, capacités, contexte, coût et destination » | ✅ | Quatre fournisseurs, dont `anthropic:claude-opus-5-5`. Les prix de Gemini et de GPT-5.5 restent à confirmer (M1). |
| AC-2 | `tests/llm/test_catalog.py::test_status_comes_from_configuration_only[…]` ; `tests/api/test_model_rules.py::test_catalog_states_with_only_claude_configured` | ✅ | État = fonction pure de `Settings` (`app/core/llm/catalog.py:186`). Le test vérifie aussi `FakeModels.built == []` sous la garde réseau. |
| AC-3 | `tests/api/test_route_protection.py::test_no_route_writes_the_catalog` ; `::test_catalog_write_finder_flags_synthetic_routes` ; `tests/llm/test_catalog.py::test_catalog_is_immutable` | ✅ | Inventaire fermé des routes non sûres (13), aucun chemin `catalog`, corps du `PUT` limité à deux champs en `extra="forbid"`. Garde vue rouge par trois mutations (Journal T019). |
| AC-4 | `tests/llm/test_request_settings.py::test_opus_request_has_no_refused_setting[invoke-stream]` (lu) | ✅ | Vrai `ChatAnthropic` construit par `get_chat_model`, vrai agent `assistant` (outils présents dans le corps), faux serveur en boucle locale. Ni `temperature`, ni `top_p` / `top_k`, ni budget, ni `disabled`, ni `tool_choice` forcé ; `thinking == {"type": "adaptive"}`. Mutation `temperature=0.5` vue rouge (Journal T007). Seul le **premier tour** est inspecté (s1). |
| AC-5 | `tests/llm/test_request_settings.py::test_prepared_request_has_no_refused_setting[<4 entrées>-invoke/stream]` (lu) ; `::test_refused_setting_detector_flags_synthetic_bodies` ; `::test_detector_refuses_an_unknown_pair` ; `tests/llm/test_catalog.py::test_entries_match_provider_profiles` | ✅ | Paramétré sur `PLATFORM_CATALOG.entries` : une nouvelle entrée y entre seule. Une paire (fournisseur, réglage) inconnue du détecteur lève une erreur au lieu de passer sans contrôle. Premier tour seulement (s1). |
| AC-6 | `tests/api/test_model_choice.py::test_generation_settings_are_rejected[5 cas]` (lu) | ✅ | 422 `extra_forbidden`, `calls == []`, `built == []`, aucune conversation créée. |
| AC-7 | `tests/db/test_migrations.py::test_0003_fills_existing_organizations_and_conversations` ; `tests/api/test_model_rules.py::test_new_organization_starts_with_platform_default` (lu) | ✅ | Organisations existantes : valeur figée dans 0003 (R6). Nouvelles organisations : `LLM_MODEL` de l'application, vérifié avec un autre défaut que celui de la migration. |
| AC-8 | `tests/api/test_model_rules.py::test_admin_allows_then_sets_default_with_audit` (lu) | ✅ | Deux entrées `models.rules_updated`, auteur Bob, horloge injectée, avant et après ; rien dans Globex. |
| AC-9 | `tests/api/test_model_rules.py::test_cannot_allow_model_that_is_not_available[not_configured-retired-unknown]` (lu) ; `tests/services/test_model_gateway.py::test_update_rules_refuses_invalid_rules_without_change` | ✅ | 409 `model_not_available`, règles et journal d'audit identiques. |
| AC-10 | `tests/api/test_model_rules.py::test_rules_invariants_sequence` (lu) ; `tests/db/test_migrations.py::test_model_rules_check_constraint[…]` ; `tests/services/test_model_gateway.py::test_update_rules_checks_invariants_before_writing` | ✅ | Invariants contrôlés trois fois : schéma (422), service, `CHECK`. |
| AC-11 | `tests/api/test_model_rules.py::test_model_added_to_catalog_is_allowed_nowhere` (lu) | ✅ | `TEST_CATALOG_V2`, Acme (qui autorise déjà un Gemini) et Globex. |
| AC-12 | `tests/api/test_permission_matrix.py::test_role_permission_matrix[…]` ; `::test_every_row_of_the_matrix_is_tried` | ✅ | Table FR-13 recopiée telle quelle, sans importer `authz.py`. 12 lignes, 108 cas. |
| AC-13 | `tests/api/test_model_rules.py::test_member_cannot_change_rules_and_denial_is_audited` (lu) ; `tests/api/test_model_choice.py::test_guest_cannot_list_usable_models` | ✅ | Carole : 403, règles inchangées, deux `permission.denied` (`models:manage`) au journal d'Acme, aucune entrée `models.rules_updated`. Dave : 403. |
| AC-14 | `tests/api/test_route_protection.py::test_model_routes_declare_expected_permissions` ; `::test_agent_routes_declare_agents_use` ; `::test_every_route_declares_permission_or_exemption` ; `tests/test_authz.py::test_schema_literals_match_authz`, `::test_role_permissions_follow_plan_table` | ✅ | Aucune nouvelle route ne teste un rôle (`require("models:read" \| "models:manage" \| "agents:use")`). |
| AC-15 | `tests/db/test_isolation.py::test_unfiltered_queries_on_model_rules_stay_in_active_org` (lu) ; `::test_model_rules_cannot_be_written_into_other_org` (lu) ; tests paramétrés existants sur `organizations` | ✅ | Traduction R1 : `UPDATE` sans filtre → 1 ligne (Acme) ; `UPDATE … WHERE id = Globex` → 0 ligne ; `INSERT`, upsert `ON CONFLICT` et changement d'`id` vers Globex refusés par `WITH CHECK` ; `DELETE` non accordé. Garde vue rouge par mutation de la politique (Journal T013). |
| AC-16 | `tests/api/test_model_choice.py::test_model_allowed_only_in_other_org_is_refused` (lu) ; `tests/api/test_model_rules.py::test_admin_cannot_read_other_org_rules` (lu), `::test_admin_cannot_write_other_org_rules` (lu) | ✅ | Le refus d'un modèle autorisé seulement dans Globex est identique, octet pour octet (`snapshot`), à celui d'un identifiant inconnu. Bob reçoit pour Globex le même 404 que pour un uuid aléatoire, et les règles de Globex ne changent pas. |
| AC-17 | `tests/api/test_model_choice.py::test_rule_change_applies_to_running_conversation` (lu) | ✅ | `invoke` et `stream` → 409 JSON `conversation_model_unavailable`, sans flux ; `calls == [GEMINI]` (le seul premier tour) ; même client, sans reconnexion ; refus journalisé. |
| AC-18 | `tests/api/test_model_choice.py::test_usable_models_are_allowed_available_and_compatible` ; `tests/services/test_model_gateway.py::test_usable_models_are_allowed_available_and_compatible` | ✅ | Exactement deux modèles, dans l'ordre du catalogue, défaut signalé. |
| AC-19 | `tests/api/test_model_choice.py::test_chosen_model_answers[invoke-stream]` (lu) | ✅ | Claude n'a aucune réponse scriptée : l'appeler ferait échouer le test. `calls == [GEMINI]`, `model` dans la réponse et dans `metadata`, `conversations.model_id` vérifié en base. |
| AC-20 | `tests/api/test_model_choice.py::test_default_model_used_without_choice` (lu) | ✅ | Défaut d'Acme = Gemini, différent du défaut de la plateforme. |
| AC-21 | `tests/api/test_model_choice.py::test_not_allowed_model_refused_before_stream[invoke-stream]` (lu) | ✅ | Le corps est `application/json`, sans `event:` ; aucun modèle construit ni appelé, aucune conversation créée. Entrée `agent.run` refusée (`model_id`, `provider`, `mode`, `reason`), sans le texte du message (`4242`). |
| AC-22 | `tests/api/test_model_choice.py::test_model_cannot_change_within_conversation` (lu) | ✅ | 409 dans les deux modes ; la conversation garde Claude, et nommer à nouveau son propre modèle est accepté. |
| AC-23 | `tests/api/test_model_choice.py::test_model_without_tools_is_not_usable_for_assistant`, `::test_model_without_tools_refused_when_requested` (lu) ; `tests/services/test_model_gateway.py::test_platform_local_model_is_not_usable_for_assistant` ; `src/features/chat/ChatPanel.test.tsx` « aucun modèle utilisable » ; `ModelPicker.test.tsx` « no usable model… » | ✅ | Le refus est le même `model_not_allowed` que pour un modèle non autorisé. L'interface affiche `no_usable_model` et désactive l'envoi. |
| AC-24 | `tests/api/test_model_choice.py::test_injection_does_not_change_model` (lu) ; `tests/api/test_model_usage_log.py::test_usage_log_names_conversation_model_despite_injection` (lu) ; `tests/services/test_model_gateway.py::test_decide_takes_no_content` | ✅ | OpenAI est autorisé et a une réponse scriptée : il répondrait s'il était appelé. `calls == [CLAUDE, CLAUDE]`, et le journal indique Claude à chaque exécution. La signature de `decide` est figée (aucun paramètre de contenu). |
| AC-25 | `tests/api/test_model_choice.py::test_rules_follow_active_organization` (lu) ; `::test_usable_models_follow_active_organization` | ✅ | Même session, en-tête changé : Gemini répond dans Acme et est refusé dans Globex ; refus au journal de Globex. |
| AC-26 | `tests/api/test_model_errors.py::test_retired_default_model_keeps_rules_and_blocks_use` (lu) ; `ModelsPanel.test.tsx` « anomalie autorisé mais indisponible, modèle par défaut » (lu) ; `ChatPanel.test.tsx` « le nom du modèle reste affiché après refus conversation_model_unavailable » (lu) | ✅ | Règles et audit inchangés, anomalie signalée, modèle absent de la liste des Membres, 409 sur la conversation existante. Le nom reste affiché par l'interface, qui garde le `model` reçu dans `metadata` (RP11). |
| AC-27 | `tests/api/test_model_errors.py::test_deconfigured_then_reconfigured_provider` (lu) | ✅ | « Déconfiguré » = application sans `GOOGLE_API_KEY` sur la même base (R8, redémarrage). |
| AC-28 | `tests/api/test_model_errors.py::test_unusable_default_refused_without_choice` (lu) ; `tests/services/test_model_gateway.py::test_decide_never_substitutes_another_model` | ✅ | 409 `default_model_unavailable` dans les deux modes, sans modèle construit, puis 200 avec Claude choisi explicitement. |
| AC-29 | `tests/api/test_model_errors.py::test_provider_failure_reported_as_unavailable[invoke-stream]` (lu) ; `tests/llm/test_provider_errors.py::test_classify[…]`, `::test_classify_transport_errors`, `::test_classification_never_reads_the_exception_text` | ✅ | 503 ou `error` `{"code": "model_unavailable"}` ; texte du fournisseur (qui contient un fragment `canary-google`) absent ; `calls == [GEMINI]` ; enregistrement `forge.agents` au niveau ERROR, sans `exc_info` ni `exc_text`, avec fournisseur, modèle, catégorie et classe ; ni le message de Carole ni son IBAN. |
| AC-30 | `tests/api/test_model_secrets.py::test_provider_keys_never_leak` (lu) | ✅ | Test le plus solide de la spec : vrais clients LangChain des quatre fournisseurs vers `FakeProviderServer`, qui renvoie **toutes** les clés dans un 401. Le test vérifie que chaque fournisseur a bien reçu sa clé, puis cherche la clé, ses 8 derniers caractères et la clé sans préfixe dans la ligne d'état, les en-têtes, les corps, `caplog.text` et chaque `getMessage()` au niveau INFO (tiers compris), ainsi que dans les `details` d'audit d'Acme et de Globex. Vert avant le filtre, puis mutation `logger.exception` rouge sans filtre et verte avec (Journal T029). |
| AC-31 | `tests/api/test_model_rules.py::test_provider_state_shows_only_configured_flag[all-only_claude]` ; `ModelsPanel.test.tsx` « fournisseurs configurés / non configurés, sans aucune partie de clé » (lu) ; `tests/test_model_schemas.py::test_provider_state_has_only_provider_and_configured` | ✅ | `ProviderState` en `extra="forbid"` : seulement `provider` et `configured`. |
| AC-32 | `tests/api/test_model_usage_log.py::test_usage_entries_for_success_error_and_refusal` (lu) | ✅ | Trois entrées exactes (`success` / `error` + `category` / `denied` + `reason`), dates de l'horloge, auteur Carole, cible `agent/assistant` ; ni le code secret, ni la réponse, ni le texte du fournisseur ; rien dans Globex. |
| AC-33 | `tests/api/test_model_usage_log.py::test_usage_entries_visible_to_admin_not_member` (lu) ; `AuditLogPanel.test.tsx` « affiche Exécution d'agent avec modèle et résultat » | ✅ | Bob 200, Carole 403 (`audit:read`). |
| AC-34 | `tests/test_single_model_path.py::test_provider_packages_imported_only_in_core_llm`, `::test_get_chat_model_called_only_by_app_factory_and_studio`, `::test_init_chat_model_is_never_used`, `::test_decide_called_only_by_agent_routes`, gardes synthétiques | ✅ | L'analyseur suit les `import`, `importlib`, `__import__`, attributs et `getattr`. Gardes vues rouges par mutation (Journal T010, T024). |
| AC-35 | `tests/api/test_model_choice.py::test_initial_state_uses_platform_default[invoke-stream]` ; `tests/test_api.py` (5 tests de la spec 000) ; `ChatPanel.test.tsx` « streams the assistant answer into the conversation » | ✅ | Volet automatique vert. Le volet « réel » relève de T043 (non fait). |
| AC-36 | `tests/api/test_agents_access.py::test_guest_cannot_list_or_invoke_agents[list-invoke-stream-models]` (lu) | ✅ | 403 JSON, `permission.denied` (`agents:use`), aucune conversation. |
| AC-37 | `src/App.test.tsx` « onglet Modèles avec models:manage, absent sans » (lu) ; `ModelsPanel.test.tsx` (10 tests) | ✅ | Le test passe par les **permissions** : Admin dans Acme, Membre dans Globex. Le contrôle clavier au navigateur reste à faire (T043). |
| AC-38 | `ChatPanel.test.tsx` « sélecteur, défaut présélectionné, détails », « modèle affiché et figé après le premier message », « un seul modèle : pas de sélecteur » (lus) ; `ModelPicker.test.tsx` | ✅ | `model_id` est envoyé au premier message seulement ; « Modèle : Gemini 3.5 Flash · Google » s'affiche et le sélecteur disparaît. Limite jsdom : les flèches du `<select>` ne sont pas simulées (T043). |
| AC-39 | `ChatPanel.test.tsx` « message propre à chaque refus [5 codes] », « … [model_unavailable, pendant le flux] », « model_unavailable nomme le modèle » (lus) ; `src/lib/errors.test.ts` | ✅ | Le serveur renvoie un « Raw server message » et un « Provider 503 secret » : aucun des deux n'est affiché. |
| AC-40 | `scripts/check.ps1` (lancé par moi : vert) ; `tests/test_no_network.py` (garde autouse) | ✅ | 885 réussis, 11 sautés : 7 `live`, 3 `infra`, 1 cas `live` ajouté en T039 (simple question, Ollama). |
| AC-41 | `tests/live/test_models_live.py::test_assistant_answers_and_calls_tool[<entrées avec tools>]`, `::test_model_answers_simple_question[ollama:qwen3:1.7b]` | ⚠️ | **Écrit, non exécuté pour Claude** (T044). Le cas local « réponse simple » est vert en 23,6 s d'après le Journal (2026-11-28), non relancé par moi. Exigé pour `done` : `[anthropic:claude-opus-5-5]`. |
| AC-42 | `tests/live/test_models_live.py::test_invalid_key_gives_unavailable_without_leak[anthropic-google_genai-openai]` | ⚠️ | **Écrit, non exécuté** (T044). Il a été validé sans coût contre `FakeProviderServer` (Journal T038). L'assertion est stricte : l'événement `error` doit être exactement l'un des deux messages fixes. Exigé pour `done` : `[anthropic]`. |

**Bilan : 40 ✅, 2 ⚠️ (AC-41, AC-42 : `live`, en attente de T044), 0 ❌.**

---

## Conformité tâches et plan

- **Cases** : T001 à T042 cochées, avec les fins des phases 1 à 6. **T043, T044 et « Fin de phase 7 » ne sont pas cochées**, conformément à la situation annoncée.
- **Fichiers** : ceux de la table « Fichiers impactés » du plan, plus les écarts justifiés au Journal (RP12, `registry.spec`, `auditFormat.ts` en T015, `AuditLogPanel.tsx` pour une classe). Aucun fichier hors périmètre.
- **Contrat API** : les 3 nouvelles routes et les 2 routes modifiées suivent le plan, permissions comprises : `GET /agents/{name}/models` (`agents:use`), `GET` / `PUT /organization/models` (`models:read` / `models:manage`), `invoke` et `stream` avec `model_id`. Les types TS de `frontend/src/lib/api.ts` reflètent exactement `schemas/models.py`, `agents.py`, `audit.py` et `common.py` (relu champ par champ). Le Journal signale un seul ajout, `OrganizationModelsUpdate` (miroir du corps du `PUT`).
- **SSE** : `metadata` porte `{thread_id, model: {id, display_name, provider}}` ; `token` sert aussi pour un `AIMessage` complet, sans doublon (contre-épreuve `test_stream_with_streaming_model_sends_each_event_once`) ; `tool` reste inchangé, avec un `start` ajouté pour un message non diffusé ; `error` vaut `{code, message}` ; `done` reste inchangé. `toStreamEvent` ignore un `metadata` sans modèle valide et lit un code inconnu comme `agent_error`.
- **Écarts au plan, tous notés et justifiés** :
  - Gemini `max_retries=3`, accepté par l'utilisateur ;
  - classement des erreurs par la chaîne de causes, accepté ;
  - `qwen3:1.7b` sans `tools` (« catalogue honnête », Q4 révisée le 2026-11-27) ;
  - `mode` ajouté aux `details` des refus ;
  - `interrupted` compté `error` ;
  - `anyio` déclaré en dépendance directe ;
  - un modèle autorisé mais absent du catalogue n'est pas affiché à l'écran Modèles (point ouvert de T017, voir m4).

## Constitution (I–XII), ADR-0002 D11, ADR-0004 et règle LLM de CLAUDE.md

| Principe | Respecté ? | Constat |
|---|:-:|---|
| I. Spec d'abord | ✅ | Spec sans marqueur ; Q1 à Q4 tranchées, Q4 révisée et datée ; amendements du plan acceptés par l'utilisateur et tracés au Journal. |
| II. TDD | ✅ | Le Journal note pour chaque tâche le rouge vu « pour la bonne raison », ou une mutation temporaire quand le test est une garde. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels` par entrée, `TEST_CATALOG`, `FakeProviderServer` sur `127.0.0.1:0` ; garde réseau autouse ; `live` derrière `RUN_LIVE`, sautés si le fournisseur n'est pas configuré. |
| IV. Agents déterministes | ✅ | Prompt et outils d'`assistant` inchangés ; `REQUIRED_CAPABILITIES` déclaratif ; `decide()` pure. |
| V. Un seul chemin vers le modèle | ✅ | `get_chat_model(entry, settings)` (`app/core/llm/factory.py:143`) est le seul constructeur. Il est appelé par la fabrique de `main.py` et par `studio.py`, et les paquets des fournisseurs ne sont importés que dans `app/core/llm/` (AST). Exception documentée : la valeur figée de la migration 0003, gardée au catalogue par un test. |
| VI. Contrat API | ✅ | Voir ci-dessus. `RunRequest` en `extra="forbid"`. |
| VII. Simplicité | ✅ | Pas de nouvelle table : les règles sont deux colonnes. 3 dépendances justifiées par l'ADR-0004, plus `anyio`, déjà présent en transitive et importé directement, donc déclaré. Aucune dépendance frontend ni de dev. Ollama est optionnel. Rien pour les niveaux de confidentialité. |
| VIII. Observabilité | ✅ | `model_error` sur `forge.agents` avec agent, mode, organisation, utilisateur, modèle, fournisseur, catégorie et classe ; `agent_error` avec trace côté serveur ; `usage_log_error` si le journal d'usage échoue. |
| IX. Sécurité | ✅ | Clés en `SecretStr`, jamais renvoyées ni journalisées ; `SecretRedactionFilter` en défense en profondeur ; entrées bornées (`ModelId`) ; `.env.example` à jour, sans valeur ; avertissement « niveau payant » pour Gemini. Aucune action irréversible nouvelle de l'agent ; la modification des règles est une action humaine, permission requise et auditée. |
| X. Isolation | ✅ | RLS forcé d'`organizations` réutilisé, filtre explicite `id = organization_id` en plus (`model_gateway.py:72-74`, `:200`, `:220`), test de fuite dédié, journal d'usage dans `audit_events` (RLS). Le catalogue ne contient aucune donnée d'organisation. |
| XI. Aucune élévation | ✅ | Permissions seulement ; un Membre ne voit que ses modèles utilisables ; le modèle est choisi par le serveur avant tout appel, à partir des règles de l'organisation **active**. |
| XII. Documents = données | ✅ | `decide()` ne reçoit aucun contenu (signature testée) ; injection testée par l'API, en flux et en réponse complète. |

- **ADR-0002 D11** : catalogue, règles par organisation, modèle par défaut, choix de l'utilisateur dans la liste permise, absence de bascule et journalisation du modèle utilisé (D13) sont appliqués. Les niveaux de confidentialité sont reportés comme prévu par la spec. La ligne D3 « Choisir les modèles et fournisseurs autorisés » (Propriétaire, Admin) est respectée. La feuille de route de l'ADR-0002 a bien été renumérotée, dans le commit 82928b5 (voir m6).
- **ADR-0004 (accepté, amendé)** :
  - points 1 à 5 conformes : catalogue en code et jamais supprimé (`test_no_shipped_model_id_was_removed`), intégrations explicites, `decide()`, colonnes et `CHECK`, Ollama en profil ;
  - l'amendement du point 2 (exceptions natives `ConnectionError` / `TimeoutError` de la chaîne) est appliqué dans `app/core/llm/errors.py:80-85` ;
  - en revanche, l'ADR ne mentionne pas le plafond Gemini `max_retries=3`, que seul le plan porte (m5).
- **Règle LLM de CLAUDE.md (Opus 5.5)** : ni `temperature`, ni `budget_tokens`, ni `thinking: disabled`, ni `tool_choice` forcé, vérifié **sur la requête réellement émise** par l'agent deepagents (AC-4). `thinking={"type": "adaptive"}` et `output_config={"effort": LLM_EFFORT}` (`factory.py:159-167`). `init_chat_model` n'est plus utilisé nulle part (garde AST).

---

## Revue de sécurité ciblée

### `decide()` et ses appelants (`app/services/model_gateway.py:110-165`, `app/api/routes/agents.py:215-250`)

- **Pure et sans contenu** : la fonction ne prend que des arguments nommés, sans base ni réseau. Elle ne reçoit ni message, ni prompt, ni sortie, et `test_decide_takes_no_content` fige sa signature.
- **Ordre** :
  1. conversation existante : `conversation_model_fixed` si un autre modèle est demandé, `conversation_model_unavailable` si le sien n'est plus utilisable ;
  2. choix explicite : une seule réponse, `model_not_allowed`, pour un modèle inconnu, non autorisé, autorisé ailleurs, indisponible ou incompatible ;
  3. `no_usable_model` ;
  4. `default_model_unavailable`.

  Aucune branche ne renvoie un autre modèle que celui demandé ou le défaut. La mutation « premier utilisable à la place du défaut » a été vue rouge sur 4 tests.
- **Un identifiant absent du catalogue est indisponible** (`_is_available`) : une ligne de base corrompue ou un catalogue réduit ne peut pas faire exécuter un modèle inconnu.
- **Appelant unique** : `_prepare` (garde AST). Ordre réel : agent connu, puis `read_rules` de l'organisation active, puis `conversations.find` (404 hors du propriétaire, de l'organisation ou de l'agent), puis `decide`. Un refus passe par `db.record_denial` (`NoReturn`) : annulation, entrée `agent.run` `denied`, validation, levée. Sinon, `conversations.create(…, decision.id)`. Ensuite viennent `release()` pour `invoke`, ou la fin de la fonction de route pour `stream`, puis `registry.get(name, entry)`. Aucune écriture ni construction n'a lieu avant la décision.
- **Pas de bascule** : `invoke` et `stream` ne rattrapent l'erreur que pour la journaliser et la signaler (`agents.py:310-318`, `:376-381`). Aucune nouvelle tentative n'est faite.
- **FR-12** : les règles sont relues à chaque requête, sans cache.
- Le clic sur le défaut est envoyé comme `model_id` explicite par l'interface (Journal T035). C'est un choix assumé : la conversation part avec le modèle affiché, et le serveur décide toujours.

### Route `PUT /organization/models` (`app/api/routes/models.py:90-111`, `model_gateway.update_rules`)

- **Permission** : `require("models:manage")` ; CSRF couvert par le balayage existant.
- **Organisation** : vient de l'en-tête, revérifiée par l'adhésion. Pour Globex, Bob reçoit un 404 identique à celui d'un uuid inconnu.
- **Invariants** : schéma (1 à 50 éléments, sans doublon, défaut parmi les autorisés), service avant toute requête, puis `CHECK ck_organizations_model_rules`.
- **Verrou** : `SELECT … FOR UPDATE` filtré sur `db.organization_id`. Deux mises à jour concurrentes sont sérialisées, et chacune audite ce qu'elle a réellement remplacé.
- **Disponibilité** : chaque modèle **ajouté** et un **nouveau** défaut doivent être `available`, sinon 409 sans aucun effet. Un modèle déjà autorisé peut rester autorisé (R2, FR-24).
- **Audit** : `models.rules_updated` avec avant et après, `details` plats, sans écriture si l'ensemble et le défaut ne changent pas. Le refus faute de permission est journalisé par `require` (AC-13). Les refus 409 et 422 ne sont pas audités : la spec ne le demande pas (FR-15 ne vise que les refus de permission).
- Je n'ai trouvé **aucune faille**.

### Migration 0003 (`backend/migrations/versions/0003_model_gateway.py`)

- Le remplissage passe par `ADD COLUMN … DEFAULT` (DDL), puis `DROP DEFAULT` : **ni `UPDATE` en propriétaire, ni levée de `FORCE ROW LEVEL SECURITY`**.
- Les chaînes SQL interpolées ne contiennent que des constantes du module. Il n'y a donc aucun risque d'injection.
- **Droits inchangés** : `tests/db/test_db_roles.py:73` fige `conversations: {"SELECT", "INSERT"}` pour `forge_app`, sans `UPDATE`. La base interdit donc de changer le modèle d'une conversation.
- Les CHECK d'audit au nom doublé (découverte de T011) sont recréés sous les noms de `tables.py`. Le `downgrade` les remet en `NOT VALID`, et l'aller-retour est testé.
- `test_every_table_is_global_or_org_protected` reste vert : aucune table n'est ajoutée.

### Filtre de masquage (`app/core/security_log.py:109-176`)

- Il masque le message, les arguments (un argument non textuel est remplacé par son texte masqué s'il contient un secret), `exc_text` (précalculé à partir d'`exc_info` s'il est vide) et `stack_info`. Les secrets les plus longs passent en premier, une valeur vide est ignorée, et l'installation au lifespan est idempotente.
- **Portée limitée** : filtre de *logger*, posé sur `forge.agents` et `forge.security` seulement. Il ne couvre ni leurs éventuels sous-loggers ni les journaux tiers (`httpx`, SDK), et un formateur qui reformaterait lui-même `exc_info` (formateur JSON de Cloud Logging, par exemple) contournerait le masquage d'`exc_text`. C'est sans conséquence aujourd'hui : le code ne journalise jamais le texte d'une erreur de fournisseur, et AC-30 capture tous les journaux au niveau INFO. Voir s2 pour la cible GCP.

### Classement des erreurs (`app/core/llm/errors.py`)

- Seuls les **types** et le statut HTTP sont lus, jamais le texte. `test_classification_never_reads_the_exception_text` le prouve : `__str__` et `__repr__` lèvent une exception.
- La chaîne est bornée à 16 maillons et les cycles sont coupés. Une sous-classe de `ModelError` est classée par son MRO ; une sous-classe future inconnue donne `provider_error`.
- **Limite** : l'étape 3 (exceptions natives `ConnectionError` / `TimeoutError`) n'est pas restreinte au transport du fournisseur. Voir m1.
- Les `ExceptionGroup` (`.exceptions`) ne sont pas parcourus : une erreur de fournisseur enveloppée dans un groupe serait classée « erreur de l'agent ». Je n'en ai vu aucune dans les chemins actuels (s3).

### Fabrique (`app/core/llm/factory.py`)

- Aucune `temperature`, aucun `top_p`, aucun `tool_choice`, aucun budget, pour aucun fournisseur (`test_never_sets_temperature_top_p_or_tool_choice`, valeurs et `model_kwargs`).
- La clé est passée explicitement depuis le `SecretStr`. Une entrée retirée ou un fournisseur non configuré est refusé, avec un message qui nomme la **variable**, jamais sa valeur.
- `max_tokens = min(entrée, LLM_MAX_TOKENS)`, passé en `num_predict` pour Ollama.
- `max_retries=3` pour Gemini seulement : chez Google, c'est le nombre total de tentatives. Le faux serveur mesure exactement 3 requêtes sur une erreur 500, en `invoke` comme en `stream`. Les autres SDK gardent leur valeur par défaut, et aucun ne réessaie une erreur 400 (`test_one_request_per_model_call`).
- `_key()` repose sur un `assert` (`factory.py:212-215`), neutralisé par `python -O`, mais `model_status` a déjà refusé le cas en amont. Sans conséquence.

### Ollama

- `compose.yaml` publie `"127.0.0.1:${OLLAMA_PORT:-11434}:11434"`, en profil `local-llm`. `test_ollama_service_is_opt_in_and_loopback_only` est vert (lancé par moi), et `docker ps` montre `127.0.0.1:11800->11434/tcp`. L'API d'Ollama n'a pas d'authentification : l'exposition sur la boucle locale seule est donc la bonne protection en développement.
- Le volume `forge_ollama` survit à `db-reset.ps1` (vérifié en T037).

### Frontend

- Aucune clé : l'écran Modèles n'affiche que « configuré » / « non configuré », et un test cherche `clé|key|sk-` dans la page.
- Aucun message brut : un `grep` de `.message` hors de `lib/api.ts` et des tests ne donne **aucun résultat**. Les erreurs passent toutes par `messageFor(code)`, et le nom du modèle de `model_unavailable` vient du `metadata`, c'est-à-dire du catalogue.
- La description du catalogue est rendue comme texte par React, sans HTML injecté.
- `toStreamEvent` valide `model` (fournisseur parmi les quatre valeurs).

---

## Problèmes

### Bloquant

Aucun.

### Majeur

- **M1 — Prix « à confirmer » affichés aux utilisateurs** (`backend/app/core/llm/catalog.py:120-122` pour Gemini 3.5 Flash, 0,50 $ / 3 $ ; `:139-141` pour GPT-5.5, 1,25 $ / 10 $). Ces valeurs n'ont pas été relevées sur les pages tarifaires. Elles sont pourtant montrées aux Admins (écran Modèles, base de leur décision, US-1) et aux Membres (sélecteur). RP6 en fait une condition de `done`. **Correction** : l'utilisateur relève les deux prix et la date de lecture ; on met à jour les deux entrées et leur commentaire (« read on AAAA-MM-JJ »), puis on retire « TO CONFIRM ». Si les prix restent invérifiables, une autre option consiste à les afficher comme non confirmés, ce qui demanderait un changement de contrat et donc une mise à jour de la spec.

### Mineur

- **m1 — Une erreur réseau qui ne vient pas du fournisseur est classée « modèle momentanément indisponible »** (`backend/app/core/llm/errors.py:80-85`). L'étape 3 accepte toute `ConnectionError` ou `TimeoutError` (y compris `asyncio.TimeoutError`) de la chaîne de causes, quelle qu'en soit l'origine. Un outil futur qui échoue sur le réseau, ou un délai interne de LangGraph, serait journalisé en `category=connection` ou `timeout` avec `result=provider_error`. Le Membre lirait « Gemini est momentanément indisponible », et le journal d'usage serait faussé. Aujourd'hui, `assistant` n'a pas d'outil réseau : l'effet est nul, mais la spec Bases de connaissances en ajoutera. **Correction** : ne retenir l'exception native que si la chaîne contient aussi une exception de transport d'un client de fournisseur (module `httpx`, `httpx2`, `httpcore`, `httpcore2`, lu par `type(exc).__module__`, sans importer `httpx2`), et l'apprendre par un test avec un outil qui lève `ConnectionError`.
- **m2 — Une exception à la construction du modèle n'est ni journalisée dans `agent.run` ni rendue en `agent_error`** (`backend/app/api/routes/agents.py:305` pour `invoke`, après `release()` : la conversation est déjà validée ; `:339` pour `stream`). `registry.get()` appelle `get_chat_model` hors du `try`. Une erreur de construction, rare puisque `decide` a vérifié la disponibilité (entrée de catalogue mal formée, validation pydantic d'une nouvelle version de SDK), donnerait le 500 texte de Starlette, sans entrée `agent.run`. En `invoke`, elle laisserait aussi une conversation vide. **Correction** : faire entrer `registry.get` dans le `try` d'`invoke` et dans la gestion d'erreur du flux, ou construire le graphe avant `release()`, avec un test `lambda _entry: raise RuntimeError` qui attend 500 `agent_error` et une entrée `agent.run` `agent_error`.
- **m3 — Test instable `tests/api/test_agents_errors.py::test_invoke_agent_error_is_logged_and_generic`** (limite connue du Journal, phase 4 : un échec non reproduit, sortie tronquée). L'assertion `[record] = [r for r in caplog.records if r.name == "forge.agents"]` (ligne 57) exige **un seul** enregistrement. Une cause plausible est un second enregistrement, `usage_log_error` (`agents.py:277-285`), si l'écriture du journal d'usage échoue (base partagée, `TRUNCATE` d'une autre suite lancée en parallèle, comme l'ont montré les deux autres échecs du Journal). Ma contre-épreuve : 10 exécutions sur 10 vertes du fichier seul (et la suite complète de check.ps1 verte), échec non reproduit. **Correction** : rendre l'échec diagnosticable (`records = […]; assert len(records) == 1, [r.getMessage() for r in records]`) et garder la consigne « jamais deux `pytest` en parallèle » (`backend/CLAUDE.md`).
- **m4 — Un identifiant autorisé mais absent du catalogue n'apparaît pas à l'écran Modèles** (`backend/app/api/routes/models.py:60-68` ; point ouvert de T017). `decide` le traite bien comme indisponible, donc la sécurité n'est pas en cause. Mais l'Admin ne voit pas l'anomalie qu'exige FR-24 : le plan, « Catalogue », dit « traité comme `retired`, affiché sous son identifiant ». Le cas ne peut se produire que si une entrée livrée est supprimée, ce que `test_no_shipped_model_id_was_removed` interdit. **Correction**, à trancher par l'utilisateur : accepter la limite et la noter dans `architecture.md`, ou ajouter au contrat une liste `unknown_allowed_model_ids`.
- **m5 — L'ADR-0004 ne porte pas le plafond Gemini `max_retries=3`**. Le Journal (2026-11-25) dit « plan et ADR-0004 (point 2) amendés » pour les deux points, mais le texte de l'ADR (`docs/adr/0004-passerelle-modeles.md`, point 2) ne mentionne que le classement des erreurs. Le réglage vit dans le plan (« Erreurs de fournisseur ») et dans le catalogue. **Correction** : une phrase datée au point 2 de l'ADR, ou corriger la note du Journal.
- **m6 — Notes de documentation périmées ou inexactes** :
  - le Journal (T040) dit « RP7 reste ouvert : l'ADR-0002 (section 5, D15) n'a pas été renuméroté », alors que le commit 82928b5 l'a renuméroté (section 5 et connecteurs : « spec 004 », « spec 006 ») et qu'un `grep` ne trouve plus aucun renvoi à l'ancienne numérotation ;
  - la spec dit en tête « Cette spec ne modifie pas ces documents » ;
  - `errors.py:2` date l'amendement « 2025-11-25 » au lieu de 2026-11-25.

  **Correction** : clore RP7 au Journal et corriger la date.

### Suggestion

- **s1 — Réglages refusés vérifiés sur le premier tour seulement** (`backend/tests/llm/test_request_settings.py:84-88`, `_model_request` exige une seule requête). Le faux serveur répond 400 au premier appel. Un réglage que deepagents n'ajouterait qu'aux tours suivants (après un résultat d'outil, ou pour une sortie structurée) ne serait pas vu. Proposer un scénario de deux tours : appel d'outil, puis réponse finale, avec un faux serveur qui sait répondre au format de chaque fournisseur. Ce peut être limité à Anthropic, le défaut de la plateforme.
- **s2 — Masquage au niveau du gestionnaire** : pour la spec Déploiement (Cloud Logging, formateur JSON), poser aussi `SecretRedactionFilter` sur le *handler* racine. Il couvrirait les journaux tiers et les sous-loggers, et `exc_info` serait masqué avant formatage.
- **s3 — `ExceptionGroup`** : faire parcourir à `_chain` les `exceptions` d'un `BaseExceptionGroup`, avec un test, au cas où une version de LangGraph regrouperait les erreurs de tâches parallèles.
- **s4 — Destination « platform »** : `OLLAMA_BASE_URL` peut désigner n'importe quel hôte. Si un opérateur la pointe hors de l'infrastructure, l'écran affichera à tort « reste sur l'infrastructure de la plateforme ». À cadrer dans la spec Déploiement : URL interne exigée, ou destination calculée.
- **s5 — Interruption d'un `invoke`** : une annulation (`CancelledError`) pendant l'appel au modèle ne laisse pas d'entrée `agent.run`. R3 ne couvre que le flux. Starlette n'annule normalement pas un `invoke` à la déconnexion : c'est à noter dans R3, sans le corriger.

### Limites connues du Journal : sont-elles acceptables pour la 003 ?

| Limite | Acceptable ? | Remarque |
|---|:-:|---|
| Arrêt brutal du serveur pendant un appel : pas d'entrée `agent.run` (R3) | ✅ | Inhérent à l'écriture après l'exécution. La déconnexion du client, elle, est couverte (`interrupted`, protégé de l'annulation, test ASGI brut). |
| `context_overflow` et `refusal` reçoivent le message « momentanément indisponible » (R4) | ✅ | Le journal garde la vraie catégorie. À revoir si les bases de connaissances rendent le dépassement fréquent. |
| Reconfiguration d'un fournisseur = redémarrage (R8) ; retrait d'un modèle = déploiement (R9) | ✅ | Cohérent avec FR-3 et l'ADR-0004. Documenté dans le README. |
| `GenericFakeChatModel` ne scripte pas un appel d'outil **diffusé** (T027) | ✅ | Couvert par les tests `invoke` et par le test `live` de Claude (T044). |
| jsdom ne simule pas les flèches d'un `<select>` ni d'un groupe radio (T033, T034) | ✅ | À vérifier au navigateur (T043). |
| Port 11434 réservé par Windows : `OLLAMA_PORT=11800` (T037) | ✅ | Documenté dans le README. **L'utilisateur doit poser `OLLAMA_PORT` et `OLLAMA_BASE_URL` dans `.env`**, sinon un prochain `up` échoue. |
| Test instable `test_invoke_agent_error_is_logged_and_generic` | ⚠️ | Voir m3. Non reproduit. |
| Prix « à confirmer » | ❌ pour `done` | Voir M1. |

---

## Points ouverts avant `done`

### T043 : contrôle manuel (à faire par l'utilisateur)

Prérequis :
- une **clé Anthropic valide** dans `.env`, celle d'aujourd'hui étant invalide ;
- `OLLAMA_PORT=11800` et `OLLAMA_BASE_URL=http://127.0.0.1:11800` dans `.env`, si le modèle local doit apparaître « disponible ».

Ensuite, `.\scripts\dev.ps1`. Liste de contrôle :

1. Connexion Google réelle, entrée dans Acme (ou l'organisation du développeur).
2. **Bob (Admin ou Propriétaire), onglet « Modèles »** :
   - catalogue des 4 modèles, avec état, capacités, contexte, coût, destination ;
   - section « Fournisseurs » : « configuré » / « non configuré », **sans aucune partie de clé** ;
   - Qwen3 1.7B sans la capacité « outils ».
3. Autoriser un modèle disponible, changer le défaut, enregistrer. Le Journal montre « Règles de modèles modifiées » (avant → après).
4. Si un modèle autorisé n'est pas configuré, le badge « Autorisé mais indisponible » s'affiche, avec « modèle par défaut » le cas échéant.
5. Au clavier : tabulation jusqu'aux cases, flèches dans le groupe radio « Par défaut ».
6. **Carole (Membre)** n'a pas l'onglet « Modèles » et reçoit 403 sur le Journal.
7. **Chat** :
   - sélecteur au clavier (flèches du `<select>`), détails du modèle (fournisseur, destination, coût) ;
   - premier message envoyé avec le défaut, réponse **en flux** ;
   - « Modèle : Claude Opus 5.5 · Anthropic » affiché, sélecteur disparu ;
   - « Nouveau » recharge la liste.
8. Le Journal montre « Exécution d'agent » avec le modèle, le mode et le résultat, **sans le texte du message**.
9. Non-régression de la spec 001 : changement d'organisation, invitation, rôles (rapide).
10. `uv run langgraph dev` démarre et charge `assistant` sur le défaut de la plateforme. Le contrôle n'a jamais été fait (Journal T008) ; attention à un éventuel envoi vers LangSmith.

### T044 : tests `live` exigés (Q4 révisée le 2026-11-27, appels payants, avec l'accord de l'utilisateur)

Commande : `cd backend; $env:RUN_LIVE=1; uv run pytest -m live tests/live/test_models_live.py`.

| Cas | Exigé pour `done` |
|---|:-:|
| `test_assistant_answers_and_calls_tool[anthropic:claude-opus-5-5]` (AC-41 : question simple, puis appel de `get_current_time`, en flux, sans réglage refusé) | ✅ exigé |
| `test_model_answers_simple_question[ollama:qwen3:1.7b]` (AC-41, modèle local sans outils) | ✅ exigé (vert d'après le Journal, 23,6 s, à relancer dans la même exécution pour trace) |
| `test_invalid_key_gives_unavailable_without_leak[anthropic]` (AC-42) | ✅ exigé |
| `[google_genai:gemini-3.5-flash]`, `[openai:gpt-5.5]` et leurs cas « clé invalide » | facultatifs : sautés, pas en échec, sans clé |

Le résultat, la durée et le coût approximatif sont à noter au Journal.

### Prix

Valider ou corriger les prix de Gemini 3.5 Flash et de GPT-5.5 (M1), avec la date de lecture.

### Tâches correctives proposées pour `tasks.md`

À ajouter avant `done`, sur décision de l'utilisateur :

- **T045** (`backend`, M1) : prix de Gemini et de GPT-5.5 relevés et datés dans `catalog.py`, commentaire « TO CONFIRM » retiré ; données de test du frontend alignées si elles reprennent ces prix.
- **T046** (`backend`, m1) : classement natif limité au transport des clients de fournisseur, avec un test « outil qui lève `ConnectionError` → `agent_error` ».
- **T047** (`backend`, m2) : `registry.get` dans la gestion d'erreur d'`invoke` et de `stream`, avec un test « construction en échec → 500 `agent_error` et `agent.run` `agent_error` ».
- **T048** (`backend`, m3) : message d'échec diagnosticable dans `test_agents_errors.py::assert_logged`.
- **T049** (`docs`, m5, m6) : ADR-0004 point 2 (Gemini `max_retries=3`, daté) ; RP7 clos au Journal ; date de `errors.py:2`.

m4 et les suggestions s1 à s5 peuvent attendre une spec suivante : Bases de connaissances pour m1 et s1, Déploiement pour s2 et s4.

---

## Recommandations

1. **Ordre proposé** :
   1. corriger m2 et m1 (petits changements, testables sans réseau) ;
   2. valider les prix (M1) ;
   3. refaire une clé Anthropic et poser `OLLAMA_PORT` / `OLLAMA_BASE_URL` dans `.env` ;
   4. T043 au navigateur ;
   5. T044 avec l'accord de l'utilisateur ;
   6. relancer `check.ps1` et `RUN_INFRA=1` ;
   7. passer en `done` avec une section « Levée des réserves » dans ce fichier.
2. **Spec Bases de connaissances** : la décision unique est prête à recevoir le niveau de confidentialité (un paramètre de plus à `decide`, une colonne de plus au tableau de décision). Penser à m1 dès que des outils réseau arrivent, et à s1 si deepagents ajoute des middlewares.
3. **Spec Déploiement** : s2 (masquage au niveau du gestionnaire de Cloud Logging) et s4 (URL d'Ollama interne, sinon la destination « platform » ment).
4. Garder la règle « jamais deux `pytest` en parallèle sur `forge_test` » : elle explique deux des trois échecs vus au Journal.
