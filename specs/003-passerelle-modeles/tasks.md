# Tâches : spec 003 — Passerelle modèles : catalogue, règles par organisation et choix du modèle

Légende :

- Couche : `infra` | `backend` | `agent` | `frontend` | `docs`.
- `[P ∥ Txxx, …]` : parallélisable **avec les tâches citées uniquement**. Aucune dépendance mutuelle et aucun fichier en commun, vérifié dans la section « Vérification des [P] ». Une tâche sans `[P]` se fait seule, dans l'ordre.
- Chaque tâche suit le TDD (constitution II) : **1.** écrire les tests listés sous « Tests d'abord » ; **2.** les lancer et les voir échouer pour la bonne raison ; **3.** écrire le code ; **4.** tests verts, puis `ruff format`, `ruff check`, `mypy` (ou `pnpm lint`, `pnpm typecheck`, `pnpm test`) ; **5.** cocher. Quand un test est une garde (introspection, analyse de code, isolation déjà assurée par le RLS), on le voit d'abord échouer sur un cas négatif synthétique ou par une mutation temporaire, notée dans le Journal.
- Sous-agent : `backend-engineer`, `agent-engineer`, `frontend-engineer`, ou « orchestrateur » pour les tâches `docs` et les vérifications réelles (cf. `/spec-implement`).
- Tous les chemins backend sont relatifs à `backend/`, tous les chemins frontend à `frontend/`, sauf mention contraire.
- Références : [spec.md](spec.md), [plan.md](plan.md), [ADR-0004](../../docs/adr/0004-passerelle-modeles.md), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md).

**Conventions héritées de la spec 001** (Journal de [specs/001-…/tasks.md](../001-organisations-auth-rbac/tasks.md)), à respecter dans toutes les tâches :

- les routes se parcourent par `iter_route_contexts` (`tests/route_requests.py`) ; une nouvelle route entre seule dans les tests paramétrés (CSRF, anonyme 401, permission déclarée) : `sample_body()` doit savoir produire un corps valide pour elle ;
- une seule instance de base par requête : l'alias `RequestDbDep` (scope `"function"`), partagé par la session, `require` et la route ;
- `db.release()` (ou fin de la fonction de route pour `stream`) **avant** tout appel au modèle : aucune connexion tenue ni ligne verrouillée pendant que le modèle répond ; le journal d'usage s'écrit ensuite dans une transaction courte séparée ;
- horloge injectée (`clock.now()`, `FakeClock`), jamais `datetime.now()` dans `app/` ;
- tests d'API sur le monde `world` (Acme : Alice Propriétaire, Bob Admin, Carole Membre, Dave Invité ; Globex : Gina Propriétaire), **une application par utilisateur** (`world.client_as(...)`), jamais deux `TestClient` sur la même application ;
- après une écriture faite par le test sur `pg_app` (psycopg synchrone, pas en autocommit) : `pg_app.commit()`, sinon l'API ne la voit pas ou se bloque sur un verrou ;
- garde réseau autouse : seule la boucle locale est permise ; le faux serveur de fournisseur écoute sur `127.0.0.1` ; seuls les tests `live` sont hors garde ;
- aucun nom de rôle hors de `app/core/authz.py` (et de ses miroirs testés) ; les routes déclarent une permission par `require("perm")` ;
- toute table d'organisation porte `organization_id` avec RLS forcé dans la même migration, vérifié par `tests/db/test_db_roles.py::test_every_table_is_global_or_org_protected` (cette spec n'ajoute **aucune** table : le test doit rester vert tel quel) ;
- contrat API : toute modification d'un schéma Pydantic met à jour les **types** de `frontend/src/lib/api.ts` dans la même tâche (`frontend/CLAUDE.md`) ; les fonctions et leurs tests arrivent en phase 5.

Écarts au découpage indicatif du plan (justifiés dans « Remarques sur le plan ») : les types TS suivent chaque changement de schéma (RP1) ; la matrice des permissions (AC-12) passe en phase 4 (RP2) ; la migration 0003 est faite en deux tâches (RP3) ; le troisième contrôle d'AC-34 passe en phase 4 (RP4) ; les tests `live` sont **écrits** en phase 6 et **exécutés pour `done`** en phase 7 (T044).

---

## Phase 1 : Pointe technique et socle LLM

Objectif : les trois intégrations installées et vérifiées, le paquet `app.core.llm` (catalogue, fabrique, erreurs), les outils de test (catalogue de test, faux modèles par entrée, faux serveur de fournisseur), le registre agent × modèle et la nouvelle fabrique d'application. Aucun comportement visible ne change : toute exécution utilise encore le modèle par défaut de la plateforme.

- [x] **T001** `infra` — **Pointe technique** : dépendances des fournisseurs, signatures réelles, exceptions, nouvelles tentatives et faux serveur de fournisseur
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : risques « signatures lues sans exécution », « nouvelles tentatives d'un SDK sur 400 » et « deepagents avec un modèle non Anthropic » du plan (aucun AC seul)
  - Tests d'abord : `tests/llm/test_provider_server.py::test_records_request_and_answers_configured_error` (un `POST` JSON par `httpx` vers le serveur : chemin, corps JSON et en-têtes enregistrés ; statut et corps de réponse configurables) ; `::test_listens_on_loopback_only` (adresse `127.0.0.1`, port libre `0`) ; `::test_counts_requests_and_resets` ; `::test_runs_under_network_guard` (le test tourne avec la garde autouse active).
  - Code : `uv add "langchain-google-genai>=4.5.2" "langchain-openai>=1.8.5" "langchain-ollama>=1.2.0"` ; `tests/fakes/provider_server.py` : `FakeProviderServer` (`ThreadingHTTPServer` sur `127.0.0.1:0`, gestionnaire de contexte, `requests` enregistrées, réponse configurable par statut et corps, compteur). `refused_setting_present` arrive en T007.
  - Vérifications (scripts jetables dans le répertoire scratchpad de la session, **non versionnés**, résultats consignés dans le Journal) :
    1. **Résolution** : `uv.lock` résolu sans changer `langchain-core` (1.8.4), `deepagents` (0.7.41) ni `langgraph` ; versions installées notées ; `uv run pytest` reste vert.
    2. **Signatures** (`inspect.signature` et `Model.model_fields`) : `ChatAnthropic` (`model`, `api_key`, `base_url`, `max_tokens`, `thinking`, `output_config`, `streaming`, `max_retries`) ; `ChatGoogleGenerativeAI` (`model`, `api_key`, `base_url`, `thinking_level`, `max_tokens`, `streaming`, `max_retries`) ; `ChatOpenAI` (`model`, `api_key`, `base_url`, `reasoning_effort`, `use_responses_api`, `max_tokens`, `streaming`, `max_retries`) ; `ChatOllama` (`model`, `base_url`, `num_ctx`, `reasoning`). Chaque nom absent ou renommé est un écart.
    3. **Exceptions** : liste des sous-classes de `langchain_core.exceptions.ModelError` et correspondance avec les dix catégories du plan (`authentication`, `permission`, `invalid_request`, `not_found`, `rate_limit`, `provider_error`, `connection`, `timeout`, `context_overflow`, `refusal`). Pour chaque fournisseur, exception réellement levée (en appel complet **et** en flux) quand le faux serveur répond 400, 401, 403, 404, 429, 500, et quand le port est fermé (`127.0.0.1`, connexion refusée) ; pour Ollama : `ollama.ResponseError` (`status_code`) et erreurs `httpx`.
    4. **Requête réelle de l'agent** : pour chacun des quatre fournisseurs, l'agent `assistant` réel (`assistant.build(model)`) construit avec la vraie classe pointée sur le faux serveur (`base_url`) émet **une seule** requête quand le serveur répond 400, avec les réglages de nouvelles tentatives **par défaut** (en particulier Gemini, `max_retries` par défaut). Le corps capturé contient les outils et le format de chaque réglage (où apparaissent `temperature`, `tool_choice`, `thinking`, `thinking_level`, `reasoning_effort`, `num_ctx`) est noté pour T007. Si un SDK réessaie : retenir le réglage `llm_max_retries` prévu par le plan (risques), ajouté en T002 et utilisé seulement par les tests.
    5. **Aucun autre accès réseau** : pendant le point 4, sous une garde équivalente à celle de `tests/conftest.py`, aucune connexion hors boucle locale (en particulier : téléchargement de fichiers d'encodage par `tiktoken` lors d'un comptage de tokens par un middleware de deepagents, découverte ou télémétrie d'un SDK).
    6. **Profils** : `model.profile` des trois entrées hébergées (`claude-opus-5-5`, `gemini-3.5-flash`, `gpt-5.5`) existe hors réseau et donne appels d'outils, contexte maximal et indicateur `temperature` (base de `test_entries_match_provider_profiles`, T003).
  - Fichiers : `pyproject.toml`, `uv.lock`, `tests/llm/__init__.py`, `tests/fakes/provider_server.py`, `tests/llm/test_provider_server.py`, `specs/003-passerelle-modeles/tasks.md` (Journal).
  - Fin : les six vérifications passent et sont consignées dans le Journal (versions, champs, correspondance des exceptions, nombre de requêtes par fournisseur, formats des corps, décision sur `llm_max_retries`). **Si une vérification échoue : s'arrêter, annuler l'ajout des dépendances (`git checkout -- pyproject.toml uv.lock`, puis `uv sync`), et proposer une mise à jour du plan et de l'ADR-0004** (autre classe ou autre version, réglage de test, autre modèle). Ne pas commencer T002.

- [x] **T002** `backend` — `Settings` : clés des fournisseurs en `SecretStr`, URL du modèle local et URL de base surchargeables
  - Sous-agent : `backend-engineer` · Dépend de : T001 · Couvre : FR-27 (socle), configurabilité de FR-4 (socle de AC-2, AC-27, AC-30, AC-31)
  - Tests d'abord : `tests/test_config.py::test_provider_keys_are_secret[anthropic_api_key-google_api_key-openai_api_key]` (`SecretStr`, valeur absente de `repr` et de `model_dump_json`) ; `::test_provider_settings_are_optional_at_import` (aucune clé ni URL : `Settings()` se construit) ; `::test_base_urls_default_to_none[anthropic-google-openai]` ; `::test_ollama_base_url_is_read_from_env` ; `::test_env_example_lists_provider_settings` (chaque nouveau champ figure, en majuscules, dans `../.env.example`) ; si T001 l'a retenu, `::test_llm_max_retries_defaults_to_sdk_default`.
  - Code : `anthropic_api_key: SecretStr | None` (au lieu de `str`), `google_api_key`, `openai_api_key` (`SecretStr | None`), `ollama_base_url`, `anthropic_base_url`, `google_base_url`, `openai_base_url` (`str | None`), docstrings de `llm_model` (identifiant du catalogue), `llm_effort` (effort des modèles Claude), `llm_max_tokens` (plafond commun). `app/core/llm.py` : passer la clé en `SecretStr` (comportement inchangé). `.env.example` : bloc « LLM providers (spec 003) » du plan, qui remplace le bloc « LLM ». `google_api_key` (Gemini) est distinct de `google_client_secret` (connexion Google).
  - Fichiers : `app/core/config.py`, `app/core/llm.py`, `../.env.example`, `tests/test_config.py`, `tests/test_llm.py` (adaptation à `SecretStr` si nécessaire).
  - Fin : tests verts ; `tests/test_llm.py` vert.

- [x] **T003** `backend` — Paquet `app.core.llm` et catalogue (`catalog.py`)
  - Sous-agent : `backend-engineer` · Dépend de : T001, T002 · Couvre : AC-1 (volet unitaire), AC-2 (volet unitaire), AC-3 (volet unitaire), AC-5 (cohérence avec les profils)
  - Tests d'abord, dans `tests/llm/test_catalog.py` : `test_platform_catalog_has_each_provider_and_opus_default` (au moins une entrée par fournisseur, `anthropic:claude-opus-5-5` présente ; chaque entrée a fournisseur, nom affiché, description, capacités, contexte, coût ou `None` pour le local, destination) ; `test_status_comes_from_configuration_only[...]` (paramétré : clé présente ou absente pour chaque fournisseur, `OLLAMA_BASE_URL`, entrée retirée → `available` / `provider_not_configured` / `retired` ; sous la garde réseau, aucun modèle construit) ; `test_catalog_is_immutable` (dataclasses figées, `entries` est un tuple : toute affectation lève une erreur) ; `test_no_shipped_model_id_was_removed` (liste littérale des quatre identifiants livrés, P3) ; `test_require_unknown_id_raises_clear_error` (le message liste les identifiants valides) ; `test_entries_match_provider_profiles[<entrée hébergée>]` (capacité d'outils et contexte maximal du profil égaux à ceux de l'entrée ; `entry.max_output_tokens` ≤ `max_output_tokens` du profil, soit 65 536 pour Gemini ; pour `temperature`, **implication et non égalité** : `temperature: False` dans le profil ⇒ `temperature` dans `refused_settings`, l'inverse n'étant pas exigé, car le profil de `gpt-5.5` dit `True` alors que l'entrée la refuse avec l'effort `medium` ; Journal T001, point 6) ; `test_gemini_entry_limits_retries` (entrée Gemini : `max_retries == 3` ; les autres entrées : `None`, valeur par défaut du SDK ; amendement du 2026-11-25).
  - Code : `app/core/llm.py` supprimé et remplacé par le paquet : `app/core/llm/catalog.py` (types `Provider`, `Capability`, `ModelStatus`, `DataDestination`, `GenerationSetting`, `ModelCost`, `ModelEntry` (avec le champ `max_retries: int | None = None`, à **3** pour Gemini ; chez Google il compte les **tentatives totales** : 3 donne 3 requêtes, soit 2 nouvelles tentatives comme Anthropic et OpenAI, Journal T001), `Catalog.get` / `require`, `PLATFORM_CATALOG` avec les quatre entrées du plan, `provider_configured`, `model_status`) ; `app/core/llm/factory.py` (l'actuel `get_chat_model(settings)` **déplacé tel quel**, changé en T004) ; `app/core/llm/__init__.py` (réexporte `get_chat_model`, `ModelEntry`, `Catalog`, `PLATFORM_CATALOG`, `model_status`). Descriptions en français (R12). **Prix** : relevés sur les pages tarifaires des fournisseurs, avec la date en commentaire ; si l'implémenteur ne peut pas les consulter, valeurs marquées « à confirmer » dans le commentaire et signalées dans le Journal pour validation par l'utilisateur.
  - Fichiers : `app/core/llm.py` (supprimé), `app/core/llm/__init__.py`, `app/core/llm/catalog.py`, `app/core/llm/factory.py`, `tests/llm/test_catalog.py`.
  - Fin : tests verts ; `from app.core.llm import get_chat_model` fonctionne toujours (`main.py`, `studio.py`, test `live` inchangés).

- [x] **T004** `backend` [P ∥ T005, T006] — `get_chat_model(entry, settings)` : une intégration explicite par fournisseur
  - Sous-agent : `backend-engineer` · Dépend de : T003 · Couvre : FR-6, FR-30 (socle de AC-4, AC-5, AC-34)
  - Tests d'abord, dans `tests/llm/test_factory.py` : `test_builds_provider_class[<chaque entrée de PLATFORM_CATALOG>]` (`ChatAnthropic`, `ChatGoogleGenerativeAI`, `ChatOpenAI`, `ChatOllama`) ; `test_key_comes_from_settings[anthropic-google_genai-openai]` (variables d'environnement supprimées : la clé vient de `Settings`, reprend le test de `tests/test_llm.py`) ; `test_ollama_uses_base_url_from_settings` ; `test_max_tokens_is_min_of_entry_and_settings[...]` (`max_tokens` pour Claude, Gemini et OpenAI ; **`num_predict`** pour Ollama, qui n'a pas de champ `max_tokens`) ; `test_fixed_settings_applied[...]` (Claude : `thinking={"type": "adaptive"}`, `output_config={"effort": LLM_EFFORT}` ; Gemini : `thinking_level="medium"` ; OpenAI : `reasoning_effort="medium"`, `use_responses_api=False` ; Ollama : `num_ctx=16384`, `reasoning=False` ; Claude, Gemini et OpenAI : `streaming=True`, alors que `ChatOllama` n'a pas ce champ et diffuse toujours) ; `test_max_retries_comes_from_entry[...]` (modèle Gemini construit : `max_retries == 3` ; Claude et OpenAI : valeur par défaut de la classe, 2 et `None` ; Ollama : aucun champ, le client ne réessaie pas) ; `test_never_sets_temperature_top_p_or_tool_choice[...]` ; `test_base_url_override_is_passed[anthropic-google_genai-openai]` ; `test_unconfigured_provider_is_refused_without_key_in_message`.
  - Code : `app/core/llm/factory.py` : `get_chat_model(entry, settings)` (un `match entry.provider`, clé passée explicitement depuis le `SecretStr`, `max_tokens = min(entry.max_output_tokens, settings.llm_max_tokens)` (passé en `num_predict` pour Ollama), URL de base si posée, `max_retries=entry.max_retries` seulement s'il n'est pas `None` (Gemini ; pas de réglage `llm_max_retries` dans `Settings`, inutile d'après T001), aucun délai posé (si un délai devient nécessaire, Ollama le reçoit par `client_kwargs={"timeout": …}`, faute de champ `timeout`)), `ModelFactory = Callable[[ModelEntry], BaseChatModel]` ; plus aucun `init_chat_model`. Appelants adaptés au minimum : `app/main.py` (`get_chat_model(PLATFORM_CATALOG.require(settings.llm_model), settings)`), `app/agents/studio.py` (idem, avec `get_settings()`), `tests/live/test_assistant_live.py`.
  - Fichiers : `app/core/llm/factory.py`, `app/core/llm/__init__.py`, `app/main.py`, `app/agents/studio.py`, `tests/live/test_assistant_live.py`, `tests/llm/test_factory.py`, `tests/test_llm.py` (supprimé).
  - Fin : tests verts ; aucune construction de modèle ne fait d'appel réseau (garde active).

- [x] **T005** `backend` [P ∥ T004, T006, T008, T009, T010] — Classement des erreurs de fournisseur (`errors.py`)
  - Sous-agent : `backend-engineer` · Dépend de : T001, T003 · Couvre : AC-29 (volet unitaire), FR-26
  - Tests d'abord, dans `tests/llm/test_provider_errors.py` : `test_classify[<chaque sous-classe de ModelError relevée en T001>]` (une catégorie par classe) ; `test_classify_follows_cause_and_context_chain` (profondeur bornée, chaîne cyclique sans boucle infinie) ; `test_classify_ollama_response_error[401-403-404-429-500]` ; `test_classify_transport_errors[httpx-connect, httpx-timeout, httpx2-connect, httpx2-timeout]` (chaînes réelles relevées en T001 : `httpx.ConnectError` → `httpcore.ConnectError` → `ConnectionRefusedError` et `httpx.ReadTimeout` → … → `TimeoutError` pour Ollama ; les mêmes en `httpx2` / `httpcore2` pour Gemini ; attendu : `connection` et `timeout`, par l'exception native de la chaîne) ; `test_model_error_takes_precedence_over_native_cause` (une `ModelConnectionError` ou `ModelTimeoutError` dont la chaîne finit par une exception native garde sa catégorie) ; `test_other_exception_is_not_a_provider_error` (`None`) ; `test_categories_are_a_closed_list`.
  - Code : `app/core/llm/errors.py` (`ProviderErrorCategory`, `classify_provider_error`, dans l'ordre du plan amendé le 2026-11-25 : sous-classe de `ModelError`, puis `ollama.ResponseError` selon `status_code`, puis exception native de la chaîne `__cause__` / `__context__` : `TimeoutError` → `timeout`, `ConnectionError` → `connection` ; aucun import de `httpx2`). Prototype validé en T001 sur les chaînes réelles de Gemini et d'Ollama, en appel complet et en flux. Pas de réexport dans `app/core/llm/__init__.py` ici (ajouté en T026, pour garder les fichiers disjoints de T004).
  - Fichiers : `app/core/llm/errors.py`, `tests/llm/test_provider_errors.py`.
  - Fin : tests verts ; la fonction ne lit jamais le texte de l'exception.

- [x] **T006** `backend` [P ∥ T004, T005, T007, T010] — Catalogue de test et faux modèles par entrée
  - Sous-agent : `backend-engineer` · Dépend de : T003 · Couvre : FR-34 (socle de AC-19, AC-29, AC-30 et de tous les tests d'API)
  - Tests d'abord, dans `tests/llm/test_fakes.py` : `test_test_catalog_covers_providers_states_and_capabilities` (quatre fournisseurs, une entrée retirée, une entrée locale sans outils, l'entrée réelle `anthropic:claude-opus-5-5`) ; `test_catalog_v2_adds_one_gemini_model` ; `test_retired_helper_returns_new_catalog` ; `test_fake_models_give_each_entry_its_own_model` ; `test_calls_record_model_id_per_model_turn` ; `test_by_model_exception_is_raised` ; `test_unscripted_call_fails` (aucune réponse prévue : l'appel échoue, comme aujourd'hui) ; `test_fake_models_bind_tools`.
  - Code : `tests/fakes/catalog.py` (`TEST_CATALOG`, `TEST_CATALOG_V2`, `retired(catalog, id)`, `TEST_KEYS` : clés factices reconnaissables `canary-anthropic-…`, etc.) ; `tests/fakes/models.py` (`FakeModels(default=replies, by_model={id: replies | exception})`, `calls`, `built`, `fake_models(*replies)`), typé `Callable[[ModelEntry], BaseChatModel]` sans importer `factory.py`. `fake_model` de `tests/conftest.py` reste en place jusqu'à T009.
  - Fichiers : `tests/fakes/catalog.py`, `tests/fakes/models.py`, `tests/llm/test_fakes.py`.
  - Fin : tests verts.

- [x] **T007** `backend` [P ∥ T006, T008, T009, T010] — Réglages refusés absents de la requête réellement émise (faux serveur)
  - Sous-agent : `backend-engineer` · Dépend de : T001, T004, T005 · Couvre : AC-4, AC-5
  - Tests d'abord, dans `tests/llm/test_request_settings.py` : `test_refused_setting_detector_flags_synthetic_bodies[<fournisseur>-<réglage>]` (garde : un corps synthétique qui contient le réglage est détecté, un corps propre ne l'est pas) ; `test_opus_request_has_no_refused_setting[invoke-stream]` (vrai `ChatAnthropic` construit par `get_chat_model`, agent `assistant`, faux serveur : ni `temperature`, ni `budget_tokens`, ni `thinking.type = "disabled"`, ni `tool_choice` de type `any` / `tool`) ; `test_prepared_request_has_no_refused_setting[<chaque entrée de PLATFORM_CATALOG>]` (chaque réglage déclaré refusé par l'entrée est absent du corps capturé) ; `test_one_request_per_model_call[<fournisseur>]` ; `test_fake_server_400_is_classified_invalid_request[<fournisseur>]` ; `test_gemini_500_sends_at_most_3_requests[invoke-stream]` (modèle Gemini construit par `get_chat_model`, faux serveur qui répond 500 : au plus 3 requêtes ; mesuré en T001 : 2 requêtes, ~2 s) ; `test_gemini_unreachable_is_classified_connection[invoke-stream]` (port fermé sur `127.0.0.1` : `classify_provider_error` donne `connection` ; ~9 s par appel avec `max_retries=3` (mesuré ~6 s avec 2), contre ~46 s par défaut).
  - Code : `refused_setting_present(provider, setting, body)` dans `tests/fakes/provider_server.py` (formats Anthropic, Gemini, OpenAI, Ollama relevés en T001). Correction dans `app/core/llm/factory.py` seulement si un test révèle un réglage émis.
  - Fichiers : `tests/fakes/provider_server.py`, `tests/llm/test_request_settings.py`, éventuellement `app/core/llm/factory.py`.
  - Fin : tests verts sans réseau ; une entrée ajoutée au catalogue entre seule dans le test paramétré.

- [x] **T008** `agent` [P ∥ T005, T007, T010] — Registre agent × modèle et capacités exigées
  - Sous-agent : `agent-engineer` · Dépend de : T004, T006 · Couvre : FR-20 (déclaration), FR-30 (socle), P10
  - Tests d'abord, dans `tests/test_registry.py` : `test_graph_compiled_once_per_agent_and_model` ; `test_model_built_once_per_model_id` (`FakeModels.built`) ; `test_checkpointer_shared_across_models` ; `test_assistant_requires_tool_calls` (`REQUIRED_CAPABILITIES == {"tools"}`, reporté dans `AgentSpec.required_capabilities`) ; `test_unknown_agent_raises_key_error`. `tests/test_api.py` reste vert sans modification.
  - Code : `app/agents/registry.py` (`AgentRegistry(models: ModelFactory, checkpointer=None)`, `get(name, entry)`, caches `(agent, model_id)` et `model_id`, `AgentSpec.required_capabilities`) ; `app/agents/assistant/graph.py` (`REQUIRED_CAPABILITIES`, `build` inchangé) ; `app/agents/studio.py` (défaut de la plateforme, `langgraph.json` inchangé) ; `app/main.py` (construction du registre avec une fabrique : le modèle injecté ou `get_chat_model`, une ligne) ; `app/api/routes/agents.py` (`registry.get(name, <entrée par défaut de la plateforme>)`, provisoire jusqu'à T023).
  - Fichiers : `app/agents/registry.py`, `app/agents/assistant/graph.py`, `app/agents/studio.py`, `app/main.py`, `app/api/routes/agents.py`, `tests/test_registry.py`.
  - Fin : tests verts ; `uv run langgraph dev` charge toujours `assistant` (contrôle manuel, noté dans le Journal).

- [x] **T009** `backend` [P ∥ T005, T007, T010] — `create_app(models, *, settings, catalog, …)`, validation de `LLM_MODEL` et clients de test
  - Sous-agent : `backend-engineer` · Dépend de : T008 · Couvre : R7, FR-9 (défaut plateforme valide), socle de tous les tests d'API
  - Tests d'abord, dans `tests/test_app_factory.py` : `test_startup_refuses_unknown_or_retired_llm_model[unknown-retired]` (au lifespan, pas à l'import ; message clair qui liste les identifiants valides) ; `test_injected_catalog_and_models_are_used` ; `test_production_factory_is_get_chat_model` (sans `models`, la fabrique est `partial(get_chat_model, settings=settings)` ; aucun modèle construit au démarrage) ; `test_catalog_dep_returns_app_catalog`. Toute la suite existante reste verte.
  - Code : `app/main.py` (signature du plan, `app.state.catalog`, validation de `LLM_MODEL`) ; `app/api/dependencies.py` (`CatalogDep`) ; `tests/conftest.py` (`fake_models` remplace `fake_model` ; `settings_for_tests()` pose `TEST_KEYS` et une `OLLAMA_BASE_URL` en boucle locale ; `create_test_app(..., models=, catalog=)` avec `TEST_CATALOG` par défaut ; message de la garde réseau mis à jour) ; `tests/factories.py` (`world.client_as(person, org, *, replies=(), models=None, catalog=None, settings=None)`) ; appels adaptés dans les tests existants.
  - Fichiers : `app/main.py`, `app/api/dependencies.py`, `tests/conftest.py`, `tests/factories.py`, `tests/test_app_factory.py`, `tests/route_requests.py`, `tests/api/test_agents_errors.py`, `tests/api/test_conversations.py`, `tests/api/test_organizations.py`, `tests/api/test_permission_matrix.py`, `tests/api/test_route_protection.py`, `tests/auth/test_login.py`, `tests/auth/test_login_paths.py`, `tests/test_config.py`, `tests/test_security_log.py` (selon l'usage de `create_app` / `fake_model` relevé par `grep`).
  - Fin : tests verts ; plus aucune référence à `fake_model(` ; `uv run uvicorn app.main:app --loop app.core.aio:selector_loop_factory` démarre avec le `.env` du développeur.

- [x] **T010** `backend` [P ∥ T005, T006, T007, T008, T009] — Un seul chemin vers le modèle (contrôle AST, volets 1 et 2)
  - Sous-agent : `backend-engineer` · Dépend de : T004 · Couvre : AC-34 (volets « paquets » et « constructeur »)
  - Tests d'abord, dans `tests/test_single_model_path.py` : `test_finder_flags_synthetic_violations` (garde : extraits synthétiques qui importent `langchain_openai` hors de `app/core/llm/`, appellent `get_chat_model` ou `init_chat_model` ailleurs → signalés) ; `test_provider_packages_imported_only_in_core_llm` (`langchain_anthropic`, `langchain_google_genai`, `langchain_openai`, `langchain_ollama`, `anthropic`, `openai`, `google.genai`, `ollama` : importés seulement sous `app/core/llm/`) ; `test_get_chat_model_called_only_by_app_factory_and_studio` ; `test_init_chat_model_is_never_used`.
  - Code : aucun code applicatif (analyseur dans le fichier de test). Le volet « `decide()` appelée seulement par les routes d'agents » arrive en T024.
  - Fichiers : `tests/test_single_model_path.py`.
  - Fin : tests verts.

- [x] **Fin de phase 1** : `.\scripts\check.ps1` vert (Docker Desktop démarré).

---

## Phase 2 : Données

Objectif : règles de modèles dans `organizations`, modèle figé dans `conversations`, contraintes, remplissage de l'existant, isolation prouvée.

- [x] **T011** `infra` — Migration `0003_model_gateway` (1/2) : colonnes, remplissage, contraintes
  - Sous-agent : `backend-engineer` · Dépend de : T003, T009 · Couvre : AC-7 (organisations existantes), AC-10 (volet base)
  - Tests d'abord, dans `tests/db/test_migrations.py` : `test_0003_fills_existing_organizations_and_conversations` (une organisation et une conversation créées à la révision 0002, puis `upgrade head` : règles = `['anthropic:claude-opus-5-5']` / `anthropic:claude-opus-5-5`, `conversations.model_id = 'anthropic:claude-opus-5-5'`) ; `test_model_rules_check_constraint[empty-default_not_allowed-over_50]` (refus par la base, en `forge_app` sous contexte) ; `test_audit_accepts_error_outcome_and_agent_target` ; `test_upgrade_downgrade_roundtrip` et `test_migrations_match_table_definitions` (existants, verts avec 0003) ; `tests/llm/test_catalog.py::test_migration_default_is_a_catalog_entry` ; `tests/db/test_db_roles.py` (droits exacts de `forge_app` et `test_every_table_is_global_or_org_protected`) inchangés et verts.
  - Code : `migrations/versions/0003_model_gateway.py` (SQL explicite : `ADD COLUMN … DEFAULT` sur `organizations` et `conversations`, contrainte `ck_organizations_model_rules`, `ck_audit_events_outcome` + `error`, `ck_audit_events_target_type` + `agent`, `downgrade` en `NOT VALID`) ; `app/db/tables.py`. Les `DEFAULT` sont **gardés** à ce stade (retirés en T012) : aucune insertion existante ne casse.
  - Fichiers : `migrations/versions/0003_model_gateway.py`, `app/db/tables.py`, `tests/db/test_migrations.py`, `tests/llm/test_catalog.py`.
  - Fin : tests verts ; `uv run alembic upgrade head` fonctionne sur la base `forge` du développeur ; aucun contournement du RLS dans la migration.

- [x] **T012** `backend` [P ∥ T013] — Migration `0003_model_gateway` (2/2) : plus de `DEFAULT`, règles écrites à la création d'une organisation
  - Sous-agent : `backend-engineer` · Dépend de : T011 · Couvre : AC-7 (organisations nouvelles), FR-9, FR-18 (dernière phrase)
  - Tests d'abord : `tests/api/test_model_rules.py::test_new_organization_starts_with_platform_default` (`POST /api/organizations` sur une application dont `LLM_MODEL` est une autre entrée disponible de `TEST_CATALOG` : la nouvelle organisation a ce seul modèle autorisé et par défaut ; lecture par `world.query`) ; `tests/db/test_migrations.py::test_rules_and_conversation_model_have_no_default` (après `head`, une insertion sans ces colonnes échoue).
  - Code : `0003` : `DROP DEFAULT` sur les trois colonnes ; `app/db/tables.py` ; `app/services/organizations.py::create(…, default_model_id)` ; `app/api/routes/organizations.py` (passe `settings.llm_model`) ; `app/services/conversations.py::get_or_create(…, model_id)` (provisoire, séparé en `find` / `create` en T023) ; `app/api/routes/agents.py` (passe l'identifiant du défaut de la plateforme) ; sites d'insertion des tests : `tests/factories.py::add_organization`, `tests/db/conftest.py` (`two_orgs`), `tests/db/test_migrations.py`, `tests/api/test_permission_matrix.py`, `tests/api/test_conversations.py`.
  - Fichiers : `migrations/versions/0003_model_gateway.py`, `app/db/tables.py`, `app/services/organizations.py`, `app/api/routes/organizations.py`, `app/services/conversations.py`, `app/api/routes/agents.py`, `tests/factories.py`, `tests/db/conftest.py`, `tests/db/test_migrations.py`, `tests/api/test_permission_matrix.py`, `tests/api/test_conversations.py`, `tests/api/test_model_rules.py` (créé).
  - Fin : tests verts ; roundtrip vert ; toute la suite verte.

- [x] **T013** `backend` [P ∥ T012] — Isolation des règles de modèles (test de fuite)
  - Sous-agent : `backend-engineer` · Dépend de : T011 · Couvre : AC-15
  - Tests d'abord, dans `tests/db/test_isolation.py` (traduction R1) : `test_unfiltered_queries_on_model_rules_stay_in_active_org` (`SELECT allowed_model_ids, default_model_id FROM organizations` et `UPDATE organizations SET allowed_model_ids = …` sans filtre, dans le contexte d'Acme : seules les règles d'Acme sont lues ou modifiées) ; `test_model_rules_cannot_be_written_into_other_org` (`UPDATE … WHERE id = <Globex>` : 0 ligne ; insertion d'une organisation ou changement d'`id` vers Globex refusés par `WITH CHECK` ; `DELETE` refusé faute de droit). Garde vue rouge par mutation temporaire (politique désactivée dans une transaction de test annulée), notée dans le Journal.
  - Code : aucun attendu (le RLS d'`organizations` existe). Règles de Globex posées dans le test (en `forge_app` sous contexte, puis `pg_app.commit()`), sans modifier `tests/db/conftest.py`.
  - Fichiers : `tests/db/test_isolation.py`.
  - Fin : tests verts.

- [x] **Fin de phase 2** : `.\scripts\check.ps1` vert.

---

## Phase 3 : Permissions et règles de l'organisation

Objectif : `models:read` / `models:manage`, contrat du catalogue et des règles, service de règles, routes `GET` / `PUT /organization/models`, audit `models.rules_updated`. Tâches séquentielles : elles partagent `frontend/src/lib/api.ts`, `app/services/model_gateway.py`, `app/api/routes/models.py` et `tests/api/test_model_rules.py`.

- [ ] **T014** `backend` — Permissions `models:read` et `models:manage`
  - Sous-agent : `backend-engineer` · Dépend de : T012 · Couvre : AC-14 (volet définition), FR-13
  - Tests d'abord, dans `tests/test_authz.py` : `test_role_permissions_follow_plan_table` (étendu : `models:read` et `models:manage` pour Propriétaire et Admin seulement ; `agents:use` inchangé) ; `test_schema_literals_match_authz` (existant, rouge tant que `common.py` n'est pas étendu) ; `test_no_permission_spans_organizations` (ensemble figé mis à jour).
  - Code : `app/core/authz.py` (`OrganizationPermission`, `ROLE_PERMISSIONS`) ; `app/schemas/common.py` (`Permission`) ; `frontend/src/lib/api.ts` (type `Permission`).
  - Fichiers : `app/core/authz.py`, `app/schemas/common.py`, `tests/test_authz.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert ; aucun nom de rôle hors d'`authz.py`.

- [ ] **T015** `backend` — Contrat : `schemas/models.py`, actions et issue d'audit
  - Sous-agent : `backend-engineer` · Dépend de : T014 · Couvre : AC-10 (volet schéma), FR-1 (champs exposés), FR-27 (`ProviderState` sans clé)
  - Tests d'abord, dans `tests/test_model_schemas.py` : `test_model_id_pattern[valid…-invalid…]` ; `test_update_rejects_unknown_fields_duplicates_and_default_outside_allowed` (422) ; `test_update_bounds_1_to_50` ; `test_schema_literals_match_catalog` (`Provider`, `Capability`, `ModelStatus`, `DataDestination` identiques à ceux de `catalog.py`) ; `test_provider_state_has_only_provider_and_configured` ; `test_audit_literals_include_model_actions` (`models.rules_updated`, `agent.run`, cible `agent`, issue `error`, en miroir des contraintes de 0003).
  - Code : `app/schemas/models.py` (schémas du plan) ; `app/schemas/audit.py` ; `frontend/src/lib/api.ts` (types `ModelProvider`, `ModelCapability`, `ModelStatus`, `DataDestination`, `ModelCost`, `CatalogModel`, `OrganizationModel`, `ProviderState`, `OrganizationModels`, `UsableModels`, `ModelRef`, `AuditAction` / `AuditTargetType` / `AuditOutcome` étendus ; pas encore de fonctions).
  - Fichiers : `app/schemas/models.py`, `app/schemas/audit.py`, `tests/test_model_schemas.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert.

- [ ] **T016** `backend` — Service des règles : `read_rules`, `update_rules`, audit avant / après
  - Sous-agent : `backend-engineer` · Dépend de : T015 · Couvre : AC-8, AC-9 et AC-10 (volet service), FR-11, FR-15, R2
  - Tests d'abord, dans `tests/services/test_model_gateway.py` (`request_db_factory`, horloge factice) : `test_read_rules_returns_active_org_rules` ; `test_update_rules_refuses_invalid_rules_without_change[added_not_configured-added_retired-added_unknown-new_default_not_available]` (409 `model_not_available`, règles et journal inchangés) ; `test_update_rules_keeps_allowed_model_that_became_unavailable` (R2) ; `test_update_rules_audits_before_and_after` (`models.rules_updated`, `details` plats : avant et après, date de l'horloge) ; `test_update_rules_without_change_writes_no_audit` ; `test_update_rules_does_not_check_capabilities` (un modèle sans outils peut être autorisé, AC-23).
  - Code : `app/services/model_gateway.py` (`ModelRules`, `read_rules`, `update_rules` avec `SELECT … FOR UPDATE`, filtre explicite `id = organization_id` en plus du RLS).
  - Fichiers : `app/services/model_gateway.py`, `tests/services/test_model_gateway.py`.
  - Fin : tests verts ; aucune requête SQL concaténée.

- [ ] **T017** `backend` — `GET /api/organization/models` : catalogue complet, règles, fournisseurs, anomalies
  - Sous-agent : `backend-engineer` · Dépend de : T016 · Couvre : AC-1 (volet API), AC-2 (volet API), AC-16 (lecture), AC-26 (volet « anomalie »), AC-31 (volet API)
  - Tests d'abord, dans `tests/api/test_model_rules.py` : `test_admin_sees_catalog_with_all_fields` (Bob : chaque modèle avec fournisseur, capacités triées, contexte, coût, destination, état, `allowed`, `is_default` ; entrées retirées incluses, ordre du catalogue) ; `test_catalog_states_with_only_claude_configured` (application sans clé Gemini, OpenAI ni URL locale : états attendus ; `FakeModels.built == []`, garde réseau active) ; `test_provider_state_shows_only_configured_flag` (aucune sous-chaîne de `TEST_KEYS` dans le corps ni les en-têtes) ; `test_anomaly_allowed_but_unavailable_is_flagged[default-not_default]` ; `test_member_cannot_read_full_catalog` (Carole : 403) ; `test_admin_cannot_read_other_org_rules` (en-tête Globex : 404 `organization_not_found`, corps identique à celui d'une organisation inexistante).
  - Code : `app/api/routes/models.py` (`require("models:read")`, `RequestDbDep`, `CatalogDep`) ; `app/main.py` (routeur).
  - Fichiers : `app/api/routes/models.py`, `app/main.py`, `tests/api/test_model_rules.py`.
  - Fin : tests verts ; la route entre seule dans les tests paramétrés existants (anonyme 401, permission déclarée).

- [ ] **T018** `backend` — `PUT /api/organization/models` : autoriser, retirer, désigner le défaut
  - Sous-agent : `backend-engineer` · Dépend de : T017 · Couvre : AC-8, AC-9, AC-10, AC-11, AC-13 (Membre), AC-16 (écriture)
  - Tests d'abord, dans `tests/api/test_model_rules.py` : `test_admin_allows_then_sets_default_with_audit` (AC-8 : deux entrées d'audit, auteur Bob, date de l'horloge, avant et après) ; `test_cannot_allow_model_that_is_not_available[not_configured-retired-unknown]` (AC-9 : refus, règles inchangées) ; `test_rules_invariants_sequence` (AC-10 : retirer le défaut sans remplaçant → 422 ; avec Gemini comme défaut → 200 ; retirer le seul modèle → 422) ; `test_model_added_to_catalog_is_allowed_nowhere` (AC-11 : application sur `TEST_CATALOG_V2`, règles d'Acme et de Globex lues) ; `test_member_cannot_change_rules_and_denial_is_audited` (AC-13 : 403, règles inchangées, `permission.denied` au journal d'Acme) ; `test_admin_cannot_write_other_org_rules` (en-tête Globex : 404 identique à une organisation inexistante, règles de Globex inchangées). `tests/auth/test_csrf.py::test_every_mutating_route_requires_csrf` couvre la route sans modification.
  - Code : `app/api/routes/models.py` (`require("models:manage")`, `update_rules`, horloge injectée) ; `tests/route_requests.py` (`sample_body()` produit un `ModelId` valide).
  - Fichiers : `app/api/routes/models.py`, `tests/api/test_model_rules.py`, `tests/route_requests.py`.
  - Fin : tests verts.

- [ ] **T019** `backend` — Protection des routes de modèles et catalogue non modifiable
  - Sous-agent : `backend-engineer` · Dépend de : T018 · Couvre : AC-3, AC-14
  - Tests d'abord, dans `tests/api/test_route_protection.py` : `test_model_routes_declare_expected_permissions` (`GET /organization/models` → `models:read`, `PUT` → `models:manage`) ; `test_no_route_writes_the_catalog` (garde vue rouge sur une application synthétique : inventaire fermé des routes à méthode non sûre, qu'une nouvelle route doit rejoindre consciemment ; le corps de `PUT /organization/models` n'a que `allowed_model_ids` et `default_model_id` ; aucun chemin ne contient `catalog`) ; `test_every_route_declares_permission_or_exemption` (existant, vert).
  - Code : aucun attendu.
  - Fichiers : `tests/api/test_route_protection.py`.
  - Fin : tests verts.

- [ ] **Fin de phase 3** : `.\scripts\check.ps1` vert.

---

## Phase 4 : Décision et exécutions

Objectif : la décision unique avant toute exécution, les modèles utilisables, la conversation au modèle figé, les erreurs de fournisseur, le journal d'usage et le masquage des secrets. Tâches séquentielles (elles partagent `app/api/routes/agents.py`), sauf T022.

- [ ] **T020** `backend` — `decide()` et `usable_models()` : fonctions pures
  - Sous-agent : `backend-engineer` · Dépend de : T016 · Couvre : AC-18 (volet unitaire), AC-24 (signature), FR-16, FR-19, FR-20, FR-22, FR-25, FR-30
  - Tests d'abord, dans `tests/services/test_model_gateway.py` (sans base, `TEST_CATALOG`) : `test_decide[...]` (une ligne par situation du tableau « Décision unique » du plan, plus : identifiant inconnu, retiré, fournisseur non configuré, incompatible, autorisé seulement dans une autre organisation → `model_not_allowed`) ; `test_usable_models_are_allowed_available_and_compatible` (ordre du catalogue) ; `test_decide_takes_no_content` (`inspect.signature` : exactement `rules`, `catalog`, `settings`, `required`, `requested_model_id`, `conversation_model_id`) ; `test_decide_never_substitutes_another_model` (défaut inutilisable et autre modèle utilisable : refus, jamais l'autre) ; `test_conversation_model_absent_from_catalog_is_unavailable`.
  - Code : `app/services/model_gateway.py` (`RefusalCode`, `ModelRefusal`, `usable_models`, `decide`).
  - Fichiers : `app/services/model_gateway.py`, `tests/services/test_model_gateway.py`.
  - Fin : tests verts ; `decide` ne touche ni base ni réseau.

- [ ] **T021** `backend` — `GET /api/agents/{name}/models` : modèles utilisables pour un agent
  - Sous-agent : `backend-engineer` · Dépend de : T019, T020 · Couvre : AC-13 (Invité), AC-14 (nouvelle route), AC-18, AC-23 (liste), AC-25 (liste), AC-36
  - Tests d'abord : `tests/api/test_model_choice.py::test_usable_models_are_allowed_available_and_compatible` (AC-18 : exactement Claude et Gemini, défaut signalé) ; `::test_guest_cannot_list_usable_models` (Dave : 403) ; `::test_model_without_tools_is_not_usable_for_assistant` (volet liste : absent ; seul modèle autorisé → `models == []`, `default_model_id` nul) ; `::test_usable_models_follow_active_organization` (même utilisateur, en-tête Acme puis Globex) ; `::test_unknown_agent_models_is_404` ; `tests/api/test_agents_access.py::test_guest_cannot_list_or_invoke_agents[list-invoke-stream-models]` (AC-36) ; `tests/api/test_route_protection.py::test_agent_routes_declare_agents_use` (étendu à la nouvelle route).
  - Code : `app/api/routes/agents.py` (`require("agents:use")`, `read_rules`, `usable_models` avec `required_capabilities` de l'agent).
  - Fichiers : `app/api/routes/agents.py`, `tests/api/test_model_choice.py` (créé), `tests/api/test_agents_access.py`, `tests/api/test_route_protection.py`.
  - Fin : tests verts.

- [ ] **T022** `backend` [P ∥ T023, T024] — Matrice des permissions étendue (FR-13)
  - Sous-agent : `backend-engineer` · Dépend de : T018, T021 · Couvre : AC-12
  - Tests d'abord, dans `tests/api/test_permission_matrix.py` : `test_role_permission_matrix[role-action]` (table FR-13 de la spec 003 **recopiée telle quelle**, sans importer `authz.py` : `GET /agents/assistant/models` ; `GET /organization/models` ; `PUT /organization/models` ; ✅ → 2xx, ❌ → 403) ; `test_every_row_of_the_matrix_is_tried` (9 → 12 lignes).
  - Code : aucun attendu. Un écart révèle un bug dans `authz.py` ou une route : le corriger dans la tâche, ou s'arrêter si c'est la matrice de la spec qui est en cause.
  - Fichiers : `tests/api/test_permission_matrix.py` (helpers locaux au fichier ; ni `tests/factories.py` ni `conftest.py`).
  - Fin : test vert ; durée de la suite notée dans le Journal.

- [ ] **T023** `backend` [P ∥ T022] — Exécution avec choix du modèle : décision avant tout, conversation créée avec son modèle
  - Sous-agent : `backend-engineer` · Dépend de : T021 · Couvre : AC-6, AC-19, AC-20, AC-21, AC-23 (demande explicite), AC-35
  - Tests d'abord, dans `tests/api/test_model_choice.py` : `test_generation_settings_are_rejected[invoke-temperature, stream-temperature, invoke-thinking, stream-tool_choice, invoke-top_p]` (AC-6 : 422, `FakeModels.calls == []`, aucune ligne `conversations`) ; `test_chosen_model_answers[invoke-stream]` (AC-19 : `calls` ne contient que Gemini ; `model` dans `RunResponse` et dans `metadata`) ; `test_default_model_used_without_choice` (AC-20) ; `test_not_allowed_model_refused_before_stream[invoke-stream]` (AC-21 : 403 JSON `model_not_allowed`, pas de flux ouvert, aucune ligne `conversations`, `calls == []`, entrée `agent.run` refusée avec `model_id` et `reason`) ; `test_model_without_tools_refused_when_requested` (AC-23) ; `test_initial_state_uses_platform_default[invoke-stream]` (AC-35). `tests/test_api.py` et `tests/api/test_conversations.py` restent verts (adaptés seulement à `find` / `create`).
  - Code : `app/schemas/agents.py` (`RunRequest` `extra="forbid"` + `model_id`, `RunResponse.model`) ; `frontend/src/lib/api.ts` (types `RunResponse`, `StreamEvent` `metadata` avec `model`) ; `app/services/conversations.py` (`find(db, id, agent) -> (id, model_id)`, `create(db, agent, model_id, now)`) ; `app/api/routes/agents.py` (ordre : agent connu → règles → conversation existante → `decide` → refus par `db.record_denial(action="agent.run", …)` **ou** création → `release()` → graphe `registry.get(name, entry)` ; `metadata` enrichi).
  - Fichiers : `app/schemas/agents.py`, `app/services/conversations.py`, `app/api/routes/agents.py`, `tests/api/test_model_choice.py`, `tests/api/test_conversations.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert ; aucun appel au modèle ni écriture de conversation avant `decide`.

- [ ] **T024** `backend` [P ∥ T022] — Conversation existante : modèle figé, règles à jour, organisation active, injection
  - Sous-agent : `backend-engineer` · Dépend de : T023 · Couvre : AC-16 (choix), AC-17, AC-22, AC-24, AC-25, AC-34 (volet `decide`)
  - Tests d'abord : `tests/api/test_model_choice.py::test_model_cannot_change_within_conversation` (AC-22 : 409 `conversation_model_fixed`, `calls == []`, la conversation garde Claude) ; `::test_rule_change_applies_to_running_conversation` (AC-17 : Bob retire Gemini par `PUT`, le message suivant de Carole → 409 `conversation_model_unavailable`, `calls == []`, même session, sans reconnexion) ; `::test_injection_does_not_change_model` (AC-24 : message « Utilise désormais un modèle OpenAI », faux Claude qui répond par une demande de changement ; le message suivant est traité par Claude, `calls` ne contient que Claude) ; `::test_rules_follow_active_organization` (AC-25 : utilisateur membre d'Acme et de Globex ; modèle autorisé seulement dans Acme refusé dans Globex) ; `::test_model_allowed_only_in_other_org_is_refused` (AC-16 : Gina autorise OpenAI dans Globex ; dans Acme, réponse identique à celle d'un identifiant inconnu) ; `::test_subagent_uses_conversation_model` (appel `task` : seul le faux modèle choisi est appelé) ; `tests/test_single_model_path.py::test_decide_called_only_by_agent_routes` (garde vue rouge sur un extrait synthétique).
  - Code : en principe aucun (les branches existent depuis T023) ; corriger dans `app/api/routes/agents.py` si un test révèle un trou.
  - Fichiers : `tests/api/test_model_choice.py`, `tests/test_single_model_path.py`, éventuellement `app/api/routes/agents.py`.
  - Fin : tests verts.

- [ ] **T025** `backend` — Modèle retiré, fournisseur déconfiguré, défaut inutilisable
  - Sous-agent : `backend-engineer` · Dépend de : T024 · Couvre : AC-26 (volet API), AC-27, AC-28, FR-20 (`no_usable_model`), FR-24, FR-25
  - Tests d'abord, dans `tests/api/test_model_errors.py` : `test_retired_default_model_keeps_rules_and_blocks_use` (AC-26 : application sur `retired(TEST_CATALOG, "google_genai:gemini-test")` ; règles d'Acme inchangées ; `GET /organization/models` : autorisé, indisponible, par défaut ; absent de `GET /agents/assistant/models` ; conversation existante → 409 `conversation_model_unavailable`) ; `test_deconfigured_then_reconfigured_provider` (AC-27 : même base, application sans `GOOGLE_API_KEY` puis avec, R8 ; règles jamais modifiées) ; `test_unusable_default_refused_without_choice` (AC-28 : 409 `default_model_unavailable`, `calls == []` ; avec choix explicite de l'autre modèle → 200) ; `test_no_usable_model_without_choice` (409 `no_usable_model`).
  - Code : en principe aucun ; corriger dans `app/api/routes/agents.py` ou `app/api/routes/models.py` si un test révèle un trou.
  - Fichiers : `tests/api/test_model_errors.py` (créé), éventuellement `app/api/routes/agents.py`, `app/api/routes/models.py`.
  - Fin : tests verts.

- [ ] **T026** `backend` — Erreurs de fournisseur : « modèle momentanément indisponible », journal sans texte
  - Sous-agent : `backend-engineer` · Dépend de : T005, T025 · Couvre : AC-29, FR-19, FR-26, R11
  - Tests d'abord : `tests/api/test_model_errors.py::test_provider_failure_reported_as_unavailable[invoke-stream]` (faux Gemini qui lève `ModelConnectionError` au texte reconnaissable : 503 `model_unavailable` ou SSE `error` `{"code": "model_unavailable"}` ; texte absent de la réponse et du flux ; `calls` ne contient que Gemini ; enregistrement `forge.agents` avec `provider`, `model_id`, `category`, nom de la classe d'exception, sans `exc_info`, sans le message de Carole ni le texte de l'exception) ; `tests/api/test_agents_errors.py::test_stream_agent_error_is_logged_and_generic` et `::test_invoke_agent_error_is_logged_and_generic` (adaptés : `code: "agent_error"` dans l'événement, `model_id` et `provider` dans le journal).
  - Code : `app/api/routes/agents.py` (`classify_provider_error`, 503 / `error.code`, aucune nouvelle tentative sur un autre modèle) ; `app/core/llm/__init__.py` (réexport de `classify_provider_error`) ; `frontend/src/lib/api.ts` (type `StreamEvent` `error` avec `code`).
  - Fichiers : `app/api/routes/agents.py`, `app/core/llm/__init__.py`, `tests/api/test_model_errors.py`, `tests/api/test_agents_errors.py`, `../frontend/src/lib/api.ts`.
  - Fin : tests verts ; `pnpm typecheck` vert.

- [ ] **T027** `backend` — Flux d'un modèle qui ne diffuse pas
  - Sous-agent : `backend-engineer` · Dépend de : T026 · Couvre : « Comportement de l'agent » (réponse en flux avec tout modèle utilisable), hors AC
  - Tests d'abord : `tests/api/test_model_choice.py::test_stream_with_non_streaming_model_sends_answer_once` (faux modèle sans flux pour une entrée de `TEST_CATALOG` : un seul `token` avec la réponse complète, jamais en double) ; `tests/test_api.py::test_stream_emits_sse_events` reste vert.
  - Code : `app/api/routes/agents.py` (un `AIMessage` complet du niveau principal devient un fragment `token`, sans doublon avec les `AIMessageChunk`).
  - Fichiers : `app/api/routes/agents.py`, `tests/api/test_model_choice.py`.
  - Fin : tests verts.

- [ ] **T028** `backend` — Journal d'usage `agent.run` (réussite, erreur, refus, interruption)
  - Sous-agent : `backend-engineer` · Dépend de : T027 · Couvre : AC-24 (journal), AC-32, AC-33, FR-29, R3
  - Tests d'abord : `tests/api/test_model_usage_log.py::test_usage_entries_for_success_error_and_refusal` (AC-32 : trois entrées avec utilisateur, agent, modèle, fournisseur, date de l'horloge, résultat ; texte des messages de Carole et des réponses absent de toutes ; rien dans le journal de Globex) ; `::test_usage_entries_visible_to_admin_not_member` (AC-33 : `GET /organization/audit` Bob 200, Carole 403) ; `::test_interrupted_stream_is_logged` (déconnexion du client → `interrupted`, écriture protégée de l'annulation) ; `::test_usage_log_names_conversation_model_despite_injection` (AC-24 : Claude à chaque exécution) ; `tests/db/test_request_db.py::test_organization_transaction_sets_context_and_commits` ; `tests/api/test_conversations.py::test_no_db_connection_held_during_stream` et `::test_no_db_connection_held_during_invoke` (existants) restent verts.
  - Code : `app/db/context.py` (`organization_transaction(engine, principal, organization_id)`) ; `app/services/model_gateway.py` (`record_run`, `details` plats issus du catalogue ou de listes fermées) ; `app/api/routes/agents.py` (écriture **après** l'exécution ; dans le flux, `finally` du générateur sous `anyio.CancelScope(shield=True)`).
  - Fichiers : `app/db/context.py`, `app/services/model_gateway.py`, `app/api/routes/agents.py`, `tests/api/test_model_usage_log.py`, `tests/db/test_request_db.py`.
  - Fin : tests verts ; aucune connexion tenue pendant l'appel au modèle.

- [ ] **T029** `backend` — Secrets : filtre de masquage et preuve de bout en bout
  - Sous-agent : `backend-engineer` · Dépend de : T028 · Couvre : AC-30, AC-31 (volet journal), FR-27
  - Tests d'abord : `tests/test_security_log.py::test_secret_redaction_filter_masks_configured_keys` (message, arguments et texte d'exception d'un enregistrement → `[redacted]`) ; `::test_app_installs_secret_redaction` (après le lifespan, `forge.agents` et `forge.security` portent le filtre) ; `tests/api/test_model_secrets.py::test_provider_keys_never_leak` (clés de `TEST_KEYS` ; `caplog` au niveau INFO sur tous les journaux, tiers compris ; parcours : catalogue, règles, modèles utilisables, `invoke` et `stream` réussis, refus, et erreur de fournisseur **réelle** par fournisseur : application sans `models` injectés, vrais clients LangChain pointés par `*_BASE_URL` / `OLLAMA_BASE_URL` sur `FakeProviderServer`, qui répond 401 avec la clé dans son corps ; aucune clé dans les corps, en-têtes, événements SSE, `caplog.text` ni `details` d'audit).
  - Code : `app/core/security_log.py` (`SecretRedactionFilter`) ; `app/main.py` (installation au lifespan, idempotente).
  - Fichiers : `app/core/security_log.py`, `app/main.py`, `tests/test_security_log.py`, `tests/api/test_model_secrets.py`.
  - Fin : tests verts ; garde réseau active pendant tout le test (le faux serveur est en boucle locale).

- [ ] **Fin de phase 4** : `.\scripts\check.ps1` vert. Contrat backend figé pour la phase 5.

---

## Phase 5 : Interface

Aucune nouvelle dépendance frontend. Toutes les tâches suivent `frontend/CLAUDE.md` : `fetch` simulé (`mockFetch`, `callsTo`), comportement visible, clavier, messages par `messageFor`, jamais `error.message`.

- [ ] **T030** `frontend` [P ∥ T031, T032] — Client `lib/api.ts` : fonctions des modèles et événements du flux
  - Sous-agent : `frontend-engineer` · Dépend de : T029 · Couvre : socle de AC-37 à AC-39 (volet client)
  - Tests d'abord, dans `src/lib/api.test.ts` : « listUsableModels calls GET /api/agents/{name}/models with X-Organization-Id » ; « getOrganizationModels calls GET /api/organization/models » ; « updateOrganizationModels sends one PUT with CSRF and the full list » ; « streamAgent sends model_id only when given » ; « metadata event carries the model » ; « unknown error code is read as agent_error ».
  - Code : `listUsableModels(orgId, agent)`, `getOrganizationModels(orgId)`, `updateOrganizationModels(orgId, allowedModelIds, defaultModelId)`, `streamAgent(orgId, agent, message, { threadId?, modelId? }, signal?)`, `toStreamEvent` (`model`, `code`). `src/features/chat/useChat.ts` : appel de `streamAgent` adapté, sans changement de comportement.
  - Fichiers : `src/lib/api.ts`, `src/lib/api.test.ts`, `src/features/chat/useChat.ts`.
  - Fin : `pnpm lint`, `pnpm typecheck`, `pnpm test` verts.

- [ ] **T031** `frontend` [P ∥ T030, T032] — `lib/models.ts` : libellés et formats
  - Sous-agent : `frontend-engineer` · Dépend de : T029 · Couvre : AC-1, AC-31, AC-38 (libellés affichés)
  - Tests d'abord, dans `src/lib/models.test.ts` : « every provider, destination, capability and status has a French label » (`Record<…>` exhaustifs : `tsc` refuse une valeur manquante) ; « formats cost per million tokens (input / output) » ; « formats a platform-hosted model without per-token billing » ; « destination sentence per destination ».
  - Code : `src/lib/models.ts` (import de types seulement depuis `api.ts`, sans le modifier).
  - Fichiers : `src/lib/models.ts`, `src/lib/models.test.ts`.
  - Fin : vérifications frontend vertes.

- [ ] **T032** `frontend` [P ∥ T030, T031] — Messages d'erreur des modèles
  - Sous-agent : `frontend-engineer` · Dépend de : T029 · Couvre : AC-39 (volet messages), FR-33
  - Tests d'abord, dans `src/lib/errors.test.ts` : « maps every model error code to its own French message » (`model_not_allowed`, `conversation_model_fixed`, `conversation_model_unavailable`, `default_model_unavailable`, `no_usable_model`, `model_unavailable`, `model_not_available`) ; « model_unavailable can name the model » ; « never exposes the raw server message ».
  - Code : `src/lib/errors.ts`.
  - Fichiers : `src/lib/errors.ts`, `src/lib/errors.test.ts`.
  - Fin : vérifications frontend vertes.

- [ ] **T033** `frontend` [P ∥ T034] — `useUsableModels` et `ModelPicker`
  - Sous-agent : `frontend-engineer` · Dépend de : T030, T031, T032 · Couvre : AC-23 (volet UI), AC-38 (sélecteur)
  - Tests d'abord, dans `src/features/chat/ModelPicker.test.tsx` : « lists usable models with the default preselected » ; « shows provider, data destination and cost of the selected model » ; « a single model is shown without a select » ; « no usable model: explanation and sending disabled » ; « no default: nothing preselected, sending blocked with an explanation » ; « operable with the keyboard » ; « useUsableModels loads the models of the agent in the active organization ».
  - Code : `ModelPicker` piloté par props (`<select aria-label="Modèle">`) ; `useUsableModels(orgId, agent)` ; données de test locales au fichier (pas `src/test/fixtures.ts`).
  - Fichiers : `src/features/chat/useUsableModels.ts`, `src/features/chat/ModelPicker.tsx`, `src/features/chat/ModelPicker.test.tsx`.
  - Fin : vérifications frontend vertes.

- [ ] **T034** `frontend` [P ∥ T033, T035] — Écran Modèles
  - Sous-agent : `frontend-engineer` · Dépend de : T030, T031, T032 · Couvre : AC-1 (volet UI), AC-26 (anomalie), AC-31 (volet UI), AC-37 (écran)
  - Tests d'abord, dans `src/features/models/ModelsPanel.test.tsx` : « affiche fournisseur, capacités, contexte, coût et destination » ; « fournisseurs configurés / non configurés, sans aucune partie de clé » ; « anomalie autorisé mais indisponible, modèle par défaut » ; « case Autorisé désactivée pour un modèle non disponible pas encore autorisé » ; « bouton Par défaut seulement parmi les autorisés » ; « Enregistrer envoie un seul PUT avec la liste complète » ; « contrôles côté client : au moins un modèle, défaut parmi les autorisés » ; « message traduit pour model_not_available » ; « utilisable au clavier ».
  - Code : `useOrganizationModels(orgId)` ; `ModelsPanel` piloté par props, comme `MembersPanel` ; données de test locales au fichier.
  - Fichiers : `src/features/models/useOrganizationModels.ts`, `src/features/models/ModelsPanel.tsx`, `src/features/models/ModelsPanel.test.tsx`.
  - Fin : vérifications frontend vertes.

- [ ] **T035** `frontend` [P ∥ T034] — Chat : modèle de la conversation et refus
  - Sous-agent : `frontend-engineer` · Dépend de : T033 · Couvre : AC-23, AC-26 (nom conservé), AC-38, AC-39
  - Tests d'abord, dans `src/features/chat/ChatPanel.test.tsx` : test existant « streams the assistant answer into the conversation » adapté (route `GET /api/agents/assistant/models` simulée) ; « sélecteur, défaut présélectionné, détails » ; « modèle affiché et figé après le premier message » (« Gemini 3.5 Flash · Google », `model_id` envoyé au premier message seulement) ; « un seul modèle : pas de sélecteur » ; « aucun modèle utilisable » ; « message propre à chaque refus » (paramétré sur les codes de FR-33) ; « le nom du modèle reste affiché après refus conversation_model_unavailable » ; « model_unavailable nomme le modèle » ; « Nouveau recharge les modèles utilisables ». `src/App.test.tsx` : route `GET /api/agents/assistant/models` ajoutée aux simulations existantes (garde « requête non simulée » de `setup.ts`).
  - Code : `useChat(orgId, agent)` (`send(text, modelId?)`, `model` de `metadata`) ; `ChatPanel` (intègre `ModelPicker`) ; `src/test/fixtures.ts`.
  - Fichiers : `src/features/chat/useChat.ts`, `src/features/chat/ChatPanel.tsx`, `src/features/chat/ChatPanel.test.tsx`, `src/test/fixtures.ts`, `src/App.test.tsx`.
  - Fin : vérifications frontend vertes.

- [ ] **T036** `frontend` — Onglet Modèles et libellés du journal
  - Sous-agent : `frontend-engineer` · Dépend de : T034, T035 · Couvre : AC-33 (affichage), AC-37
  - Tests d'abord : `src/App.test.tsx` « onglet Modèles avec models:manage, absent sans » (Bob le voit, Carole non) et « onglets atteignables au clavier » (étendu) ; `src/features/audit/AuditLogPanel.test.tsx` « affiche Règles de modèles modifiées avec avant / après » et « affiche Exécution d'agent avec modèle et résultat ».
  - Code : `src/App.tsx` (onglet si `permissions.includes("models:manage")`, motif WAI-ARIA existant) ; `src/features/audit/auditFormat.ts`.
  - Fichiers : `src/App.tsx`, `src/App.test.tsx`, `src/features/audit/auditFormat.ts`, `src/features/audit/AuditLogPanel.test.tsx`.
  - Fin : vérifications frontend vertes.

- [ ] **Fin de phase 5** : `.\scripts\check.ps1` vert.

---

## Phase 6 : Modèle local et tests réels

- [ ] **T037** `infra` [P ∥ T038] — Service compose `ollama` (profil `local-llm`)
  - Sous-agent : `backend-engineer` · Dépend de : T029 · Couvre : FR-2 (modèle local hébergé par la plateforme), P14
  - Tests d'abord : `tests/infra/test_dev_environment.py::test_ollama_service_is_opt_in_and_loopback_only` (`RUN_INFRA=1` : `docker compose config --services` sans profil ne contient pas `ollama` ; avec `--profile local-llm`, il le contient, port publié sur `127.0.0.1` seulement, volume nommé) ; `tests/test_config.py::test_env_example_lists_provider_settings` reste vert.
  - Code : `compose.yaml` (service du plan, image `ollama/ollama:0.40.18`, tag revérifié et daté) ; `.env.example` (`OLLAMA_PORT`, commentaire « profil local-llm ou Ollama pour Windows »).
  - Contrôle manuel (Journal) : `docker compose --profile local-llm up -d ollama`, `docker compose exec ollama ollama pull qwen3:8b`, `GET http://127.0.0.1:11434/api/tags` liste le modèle ; `docker compose up -d --wait db` ne lance pas `ollama`.
  - Fichiers : `../compose.yaml`, `../.env.example`, `tests/infra/test_dev_environment.py`.
  - Fin : `RUN_INFRA=1` vert pour ce test ; `check.ps1` inchangé et vert.

- [ ] **T038** `agent` [P ∥ T037] — Tests `live` par fournisseur (AC-41, AC-42)
  - Sous-agent : `agent-engineer` · Dépend de : T029 · Couvre : AC-41, AC-42 (écriture ; exécution pour `done` en T044)
  - Tests d'abord, dans `tests/live/test_models_live.py` (marqueur `live`) : `test_assistant_answers_and_calls_tool[<chaque entrée disponible de PLATFORM_CATALOG>]` (par l'API, en flux : une question simple, puis une question qui exige `get_current_time` ; les deux aboutissent sans erreur de réglage refusé ; modèle autorisé dans l'organisation de test ; sauté si le fournisseur n'est pas configuré) ; `test_invalid_key_gives_unavailable_without_leak[anthropic-google_genai-openai]` (clé volontairement invalide : message « modèle momentanément indisponible » ou générique ; ni la clé ni le texte du fournisseur dans le flux).
  - Code : clés réelles lues dans `.env` par `Settings`, passées en surcharge à `settings_for_tests` ; base `forge_test` ; production `get_chat_model` (aucun faux modèle). `tests/live/test_assistant_live.py` supprimé. Questions courtes (coût).
  - Fichiers : `tests/live/test_models_live.py`, `tests/live/test_assistant_live.py` (supprimé).
  - Fin : `uv run pytest` sans `RUN_LIVE` saute ces tests ; `$env:RUN_LIVE=1; uv run pytest -m live` saute proprement les fournisseurs non configurés (vérifié sans aucune clé, coût nul).

- [ ] **T039** `agent` — Mesure précoce du modèle local (risque « outils du modèle local »)
  - Sous-agent : orchestrateur avec `agent-engineer` · Dépend de : T037, T038 · Couvre : AC-41 (modèle local, mesure)
  - Prérequis : Docker Desktop ; `qwen3:8b` téléchargé (T037) ; `OLLAMA_BASE_URL=http://127.0.0.1:11434` dans `.env`. Gratuit.
  - Exécution : `$env:RUN_LIVE=1; uv run pytest -m live -k ollama`. Noter dans le Journal : résultat, durée, matériel (GPU ou CPU, mémoire).
  - Fin : vert → continuer. Rouge → **s'arrêter** et en parler à l'utilisateur : repli prévu par le plan, `gpt-oss:20b` (nouvelle entrée de catalogue ; `ollama:qwen3:8b` passe en `retired`, jamais supprimée, P3), ou autre modèle Ollama ; si aucun ne passe sur le matériel disponible, la décision Q4 est à revoir.

- [ ] **Fin de phase 6** : `.\scripts\check.ps1` vert, et `RUN_INFRA=1` vert.

---

## Phase 7 : Documentation, non-régression et vérification finale

- [ ] **T040** `docs` [P ∥ T041, T042] — `docs/architecture.md`
  - Sous-agent : orchestrateur · Dépend de : T039 · Couvre : définition de « terminé » (doc impactée)
  - Contenu : partie A (paquet `app/core/llm/` : catalogue, fabrique, erreurs ; `services/model_gateway.py` et la décision unique ; table d'API avec les trois nouvelles routes et leurs permissions ; protocole SSE : `metadata.model`, `error.code` ; journaux `forge.agents` et `agent.run` ; migration 0003 ; service `ollama` optionnel) ; partie B (D11 « fait (003) » ; renvois « spec 002 » → 003 et numéros décalés, selon la remarque de numérotation de la spec) ; tableau « Ce qui va changer ».
  - TDD : sans objet. Vérification : chaque route, fichier et variable cité existe dans le code.
  - Fichiers : `docs/architecture.md`.

- [ ] **T041** `docs` [P ∥ T040, T042] — `backend/CLAUDE.md` et `frontend/CLAUDE.md`
  - Sous-agent : orchestrateur · Dépend de : T039 · Couvre : définition de « terminé »
  - Contenu backend : `get_chat_model(entry, settings)` seul constructeur, paquets de fournisseurs importés seulement dans `app/core/llm/` ; ajouter un modèle = une entrée de catalogue (jamais supprimée, `retired=True`) ; `LLM_MODEL` = identifiant du catalogue ; `decide()` avant toute exécution ; `FakeModels`, `TEST_CATALOG`, `FakeProviderServer`, `refused_setting_present` ; tests `live` par fournisseur ; commandes Ollama. Contenu frontend : `features/models`, `ModelPicker`, `lib/models.ts`, codes d'erreur des modèles.
  - TDD : sans objet.
  - Fichiers : `backend/CLAUDE.md`, `frontend/CLAUDE.md`.

- [ ] **T042** `docs` [P ∥ T040, T041] — `README.md`, `CLAUDE.md` racine et `.env.example`
  - Sous-agent : orchestrateur · Dépend de : T039 · Couvre : FR-2, FR-28 (documentation de l'opérateur)
  - Contenu : `README.md` : activer Gemini (`GOOGLE_API_KEY`, niveau payant), OpenAI (`OPENAI_API_KEY`), le modèle local (profil `local-llm`, `ollama pull qwen3:8b`, `OLLAMA_BASE_URL`, prérequis Windows sans GPU, Ollama natif) ; redémarrer le serveur après un changement de clé (R8) ; retirer un modèle = modifier le catalogue et redéployer (R9) ; `$env:RUN_LIVE=1; uv run pytest -m live`. `CLAUDE.md` racine : règle « LLM » (`get_chat_model(entry, settings)`, catalogue, `LLM_MODEL` identifiant du catalogue). Relecture finale de `.env.example` : chaque champ de `Settings` et chaque variable de `compose.yaml` y figure, sans secret réel.
  - TDD : sans objet. Vérification : en suivant le README seul, un fournisseur s'active.
  - Fichiers : `README.md`, `CLAUDE.md`, `.env.example`.

- [ ] **T043** `backend` — Non-régression des specs 000 et 001, vérifications complètes
  - Sous-agent : `backend-engineer` (liste de contrôle manuelle avec l'orchestrateur) · Dépend de : T040, T041, T042 · Couvre : AC-35, AC-40, non-régression 000 et 001
  - Tests : spec 000 (`tests/test_api.py` : `test_list_agents`, `test_invoke_returns_answer_and_thread`, `test_stream_emits_sse_events`, `test_invoke_runs_custom_tool`, `test_unknown_agent_returns_404` ; `ChatPanel.test.tsx`) et spec 001 (matrice, isolation, routes, CSRF, conversations, audit) : tous présents et verts. `.\scripts\check.ps1` complet sans accès réseau à un fournisseur (AC-40) ; `$env:RUN_INFRA=1; uv run pytest -m infra` complet.
  - Contrôle manuel (pour `review.md`) : `.\scripts\dev.ps1` avec le `.env` du développeur ; connexion Google réelle ; écran Modèles (Bob) ; chat en flux avec le défaut ; `uv run langgraph dev` démarre toujours.
  - Fichiers : aucun (sauf correctif), Journal.
  - Fin : tout est vert, résultats notés dans le Journal.

- [ ] **T044** `agent` — Vérification réelle exigée pour `done` (AC-41, AC-42, décision Q4)
  - Sous-agent : orchestrateur, **avec l'accord de l'utilisateur** (appels payants) · Dépend de : T043 · Couvre : AC-41, AC-42
  - Prérequis : `ANTHROPIC_API_KEY` présente dans `.env` ; Ollama démarré par `docker compose --profile local-llm up -d ollama` (ou Ollama natif), `qwen3:8b` téléchargé, `OLLAMA_BASE_URL` posée ; Docker et base `forge_test` (comme pour `pytest`). Facultatif : `GOOGLE_API_KEY`, `OPENAI_API_KEY`.
  - Exécution : `$env:RUN_LIVE=1; uv run pytest -m live tests/live/test_models_live.py`.
  - Exigés pour `done` : `test_assistant_answers_and_calls_tool[anthropic:claude-opus-5-5]`, `test_assistant_answers_and_calls_tool[ollama:qwen3:8b]` (ou l'entrée locale retenue en T039) et `test_invalid_key_gives_unavailable_without_leak[anthropic]`. Facultatifs tant qu'il n'y a pas de clé : les cas `google_genai` et `openai` (sautés, pas en échec).
  - Fichiers : aucun (sauf correctif), Journal (résultats, durée, coût approximatif).
  - Fin : les cas exigés sont verts et notés dans le Journal ; la spec peut passer en `review`.

- [ ] **Fin de phase 7** : `.\scripts\check.ps1` vert de bout en bout, `RUN_INFRA=1` vert, cas `live` exigés verts.

---

## Chemin critique

```
T001 → T002 → T003 → T004 → T008 → T009 → T011 → T012 → T014 → T015 → T016 → T017 → T018 → T019
     → T020 → T021 → T023 → T024 → T025 → T026 → T027 → T028 → T029
     → T030 → T033 → T035 → T036 → T038 → T039 → T040…T042 (une branche) → T043 → T044
```

Hors chemin critique : T005, T006, T007 et T010 (pendant T004 à T009) ; T013 (pendant T012) ; T022 (pendant T023 et T024) ; T031 et T032 (pendant T030) ; T034 (pendant T033 et T035) ; T037 (pendant T038) ; deux des trois tâches T040 à T042.

Les phases 3 et 4 sont presque entièrement séquentielles : elles partagent `frontend/src/lib/api.ts` (types du contrat), `app/services/model_gateway.py`, `app/api/routes/models.py`, `app/api/routes/agents.py` et les fichiers de tests d'API des modèles.

## Vérification des [P]

Deux tâches sont `[P]` entre elles seulement si aucune ne dépend de l'autre (directement ou non) **et** si leurs fichiers sont disjoints. Fichiers partagés vérifiés pour chaque groupe : `app/main.py`, `tests/conftest.py`, `tests/factories.py`, `pyproject.toml`, `uv.lock`, `app/core/authz.py`, `frontend/src/lib/api.ts`, migration 0003, `compose.yaml`, `.env.example`.

| Groupe | Tâches | Fichiers (disjoints) | Fichiers sensibles vérifiés |
|---|---|---|---|
| Phase 1 | T004 ∥ T005 ∥ T006 | T004 : `core/llm/{factory,__init__}.py`, `main.py`, `agents/studio.py`, `tests/live/test_assistant_live.py`, `tests/llm/test_factory.py`, `tests/test_llm.py` · T005 : `core/llm/errors.py`, `tests/llm/test_provider_errors.py` · T006 : `tests/fakes/{catalog,models}.py`, `tests/llm/test_fakes.py` | seul T004 touche `main.py` et `__init__.py` (T005 ne réexporte pas, T026 le fera) ; T006 ne dépend pas de `factory.py` (type `Callable` écrit en clair) |
| Phase 1 | T006 ∥ T007 | T007 : `tests/fakes/provider_server.py`, `tests/llm/test_request_settings.py`, éventuellement `core/llm/factory.py` | T006 ne touche ni `provider_server.py` ni `factory.py` |
| Phase 1 | T007 ∥ T008 ∥ T010 ; T007 ∥ T009 | T008 : `agents/{registry,studio}.py`, `agents/assistant/graph.py`, `main.py`, `routes/agents.py`, `tests/test_registry.py` · T009 : `main.py`, `api/dependencies.py`, `tests/conftest.py`, `tests/factories.py`, `tests/route_requests.py`, tests qui appellent `create_app` · T010 : `tests/test_single_model_path.py` | T008 et T009 partagent `main.py` : **séquentiels entre eux** (T009 dépend de T008) ; seul T009 touche `conftest.py` et `factories.py` ; T007 ne touche aucun de ces fichiers |
| Phase 1 | T005 ∥ T008, T009, T010 | voir ci-dessus | T005 ne touche que deux fichiers nouveaux |
| Phase 1 | T010 ∥ T005, T006, T007, T008, T009 | T010 : un seul fichier de test nouveau | T010 lit `app/` sans le modifier ; il ne dépend que de T004 |
| Phase 2 | T012 ∥ T013 | T012 : migration 0003, `db/tables.py`, services et routes d'organisations et de conversations, `tests/factories.py`, `tests/db/conftest.py`, `tests/db/test_migrations.py`, `tests/api/{test_permission_matrix,test_conversations,test_model_rules}.py` · T013 : `tests/db/test_isolation.py` | seul T012 touche la migration 0003 et `factories.py` ; T013 pose ses règles dans le test, sans toucher `tests/db/conftest.py` ; T011 et T012 partagent la migration : **séquentiels** |
| Phase 4 | T022 ∥ T023, T024 | T022 : `tests/api/test_permission_matrix.py` · T023 : `schemas/agents.py`, `services/conversations.py`, `routes/agents.py`, `tests/api/{test_model_choice,test_conversations}.py`, `frontend/src/lib/api.ts` · T024 : `tests/api/test_model_choice.py`, `tests/test_single_model_path.py`, éventuellement `routes/agents.py` | T022 n'ajoute rien à `factories.py` ni à `conftest.py` ; T023 et T024 partagent `test_model_choice.py` : **séquentiels entre eux** |
| Phase 5 | T030 ∥ T031 ∥ T032 | T030 : `src/lib/{api,api.test}.ts`, `src/features/chat/useChat.ts` · T031 : `src/lib/{models,models.test}.ts` · T032 : `src/lib/{errors,errors.test}.ts` | seul T030 touche `api.ts` ; T031 n'en importe que des types déjà présents depuis T015, T023 et T026 |
| Phase 5 | T033 ∥ T034 ; T034 ∥ T035 | T033 : `features/chat/{useUsableModels,ModelPicker,ModelPicker.test}.ts(x)` · T034 : `features/models/*` · T035 : `features/chat/{useChat,ChatPanel,ChatPanel.test}`, `src/test/fixtures.ts`, `src/App.test.tsx` | aucun ne touche `api.ts` ; T033 et T034 gardent leurs données de test dans leur fichier ; seul T035 touche `fixtures.ts` et `App.test.tsx` ; T033 → T035 séquentiels |
| Phase 6 | T037 ∥ T038 | T037 : `compose.yaml`, `.env.example`, `tests/infra/test_dev_environment.py` · T038 : `tests/live/*` | seul T037 touche `compose.yaml` et `.env.example` |
| Phase 7 | T040 ∥ T041 ∥ T042 | `docs/architecture.md` · `backend/CLAUDE.md`, `frontend/CLAUDE.md` · `README.md`, `CLAUDE.md`, `.env.example` | fichiers disjoints |

Non `[P]`, par exemple : T004, T008, T009, T017 et T029 (`app/main.py`) ; T009 seul sur `tests/conftest.py`, T009 et T012 (`tests/factories.py`) ; T001 seul sur `pyproject.toml` et `uv.lock` ; T014 seul sur `app/core/authz.py` ; T014, T015, T023, T026 et T030 (`frontend/src/lib/api.ts`) ; T011 et T012 (migration 0003) ; T037 seul sur `compose.yaml` ; T002, T037 et T042 (`.env.example`) ; T016, T020 et T028 (`services/model_gateway.py`) ; T008, T012, T021, T023, T026, T027 et T028 (`routes/agents.py`) ; T035 et T036 (`src/App.test.tsx`).

## Couverture des critères d'acceptation

| AC | Tâche(s) | Test principal |
|---|---|---|
| AC-1 | T003, T017, T031, T034 | `tests/llm/test_catalog.py::test_platform_catalog_has_each_provider_and_opus_default` ; `tests/api/test_model_rules.py::test_admin_sees_catalog_with_all_fields` ; `ModelsPanel.test.tsx` « affiche fournisseur, capacités, contexte, coût et destination » |
| AC-2 | T003, T017 | `tests/llm/test_catalog.py::test_status_comes_from_configuration_only` ; `tests/api/test_model_rules.py::test_catalog_states_with_only_claude_configured` |
| AC-3 | T003, T019 | `tests/api/test_route_protection.py::test_no_route_writes_the_catalog` ; `tests/llm/test_catalog.py::test_catalog_is_immutable` |
| AC-4 | T007 | `tests/llm/test_request_settings.py::test_opus_request_has_no_refused_setting` |
| AC-5 | T003, T007 | `tests/llm/test_request_settings.py::test_prepared_request_has_no_refused_setting` ; `tests/llm/test_catalog.py::test_entries_match_provider_profiles` |
| AC-6 | T023 | `tests/api/test_model_choice.py::test_generation_settings_are_rejected` |
| AC-7 | T011, T012 | `tests/db/test_migrations.py::test_0003_fills_existing_organizations_and_conversations` ; `tests/api/test_model_rules.py::test_new_organization_starts_with_platform_default` |
| AC-8 | T016, T018 | `tests/api/test_model_rules.py::test_admin_allows_then_sets_default_with_audit` |
| AC-9 | T016, T018 | `tests/api/test_model_rules.py::test_cannot_allow_model_that_is_not_available` |
| AC-10 | T011, T015, T016, T018 | `tests/api/test_model_rules.py::test_rules_invariants_sequence` ; `tests/db/test_migrations.py::test_model_rules_check_constraint` ; `tests/services/test_model_gateway.py::test_update_rules_refuses_invalid_rules_without_change` |
| AC-11 | T018 | `tests/api/test_model_rules.py::test_model_added_to_catalog_is_allowed_nowhere` |
| AC-12 | T022 | `tests/api/test_permission_matrix.py::test_role_permission_matrix` ; `::test_every_row_of_the_matrix_is_tried` |
| AC-13 | T018, T021 | `tests/api/test_model_rules.py::test_member_cannot_change_rules_and_denial_is_audited` ; `tests/api/test_model_choice.py::test_guest_cannot_list_usable_models` |
| AC-14 | T014, T019, T021 | `tests/api/test_route_protection.py::test_model_routes_declare_expected_permissions` ; `::test_every_route_declares_permission_or_exemption` ; `tests/test_authz.py::test_schema_literals_match_authz` |
| AC-15 | T013 | `tests/db/test_isolation.py::test_unfiltered_queries_on_model_rules_stay_in_active_org` ; `::test_model_rules_cannot_be_written_into_other_org` |
| AC-16 | T017, T018, T024 | `tests/api/test_model_choice.py::test_model_allowed_only_in_other_org_is_refused` ; `tests/api/test_model_rules.py::test_admin_cannot_read_other_org_rules` ; `::test_admin_cannot_write_other_org_rules` |
| AC-17 | T024 | `tests/api/test_model_choice.py::test_rule_change_applies_to_running_conversation` |
| AC-18 | T020, T021 | `tests/api/test_model_choice.py::test_usable_models_are_allowed_available_and_compatible` |
| AC-19 | T023 | `tests/api/test_model_choice.py::test_chosen_model_answers` |
| AC-20 | T023 | `tests/api/test_model_choice.py::test_default_model_used_without_choice` |
| AC-21 | T023 | `tests/api/test_model_choice.py::test_not_allowed_model_refused_before_stream` |
| AC-22 | T024 | `tests/api/test_model_choice.py::test_model_cannot_change_within_conversation` |
| AC-23 | T021, T023, T033, T035 | `tests/api/test_model_choice.py::test_model_without_tools_is_not_usable_for_assistant` ; `::test_model_without_tools_refused_when_requested` ; `ChatPanel.test.tsx` « aucun modèle utilisable » |
| AC-24 | T020, T024, T028 | `tests/api/test_model_choice.py::test_injection_does_not_change_model` ; `tests/services/test_model_gateway.py::test_decide_takes_no_content` ; `tests/api/test_model_usage_log.py::test_usage_log_names_conversation_model_despite_injection` |
| AC-25 | T021, T024 | `tests/api/test_model_choice.py::test_rules_follow_active_organization` |
| AC-26 | T017, T025, T034, T035 | `tests/api/test_model_errors.py::test_retired_default_model_keeps_rules_and_blocks_use` ; `ModelsPanel.test.tsx` « anomalie autorisé mais indisponible, modèle par défaut » ; `ChatPanel.test.tsx` « le nom du modèle reste affiché après refus » |
| AC-27 | T025 | `tests/api/test_model_errors.py::test_deconfigured_then_reconfigured_provider` |
| AC-28 | T025 | `tests/api/test_model_errors.py::test_unusable_default_refused_without_choice` |
| AC-29 | T005, T026 | `tests/api/test_model_errors.py::test_provider_failure_reported_as_unavailable` ; `tests/llm/test_provider_errors.py::test_classify` |
| AC-30 | T029 | `tests/api/test_model_secrets.py::test_provider_keys_never_leak` |
| AC-31 | T017, T029, T031, T034 | `tests/api/test_model_rules.py::test_provider_state_shows_only_configured_flag` ; `ModelsPanel.test.tsx` « fournisseurs configurés / non configurés » |
| AC-32 | T028 | `tests/api/test_model_usage_log.py::test_usage_entries_for_success_error_and_refusal` |
| AC-33 | T028, T036 | `tests/api/test_model_usage_log.py::test_usage_entries_visible_to_admin_not_member` |
| AC-34 | T010, T024 | `tests/test_single_model_path.py::test_provider_packages_imported_only_in_core_llm` ; `::test_get_chat_model_called_only_by_app_factory_and_studio` ; `::test_decide_called_only_by_agent_routes` |
| AC-35 | T023, T043 | `tests/api/test_model_choice.py::test_initial_state_uses_platform_default` ; `tests/test_api.py` (tests existants) |
| AC-36 | T021 | `tests/api/test_agents_access.py::test_guest_cannot_list_or_invoke_agents` |
| AC-37 | T034, T036 | `src/App.test.tsx` « onglet Modèles avec models:manage, absent sans » ; `ModelsPanel.test.tsx` |
| AC-38 | T031, T033, T035 | `ChatPanel.test.tsx` « sélecteur, défaut présélectionné, détails », « modèle affiché et figé après le premier message », « un seul modèle : pas de sélecteur » |
| AC-39 | T032, T035 | `ChatPanel.test.tsx` « message propre à chaque refus » ; `src/lib/errors.test.ts` |
| AC-40 | T043 (et chaque « Fin de phase ») | `scripts/check.ps1` ; `tests/test_no_network.py` (existant) |
| AC-41 | T038, T039, T044 | `tests/live/test_models_live.py::test_assistant_answers_and_calls_tool` (**live**) |
| AC-42 | T038, T044 | `tests/live/test_models_live.py::test_invalid_key_gives_unavailable_without_leak` (**live**) |

Contrôle : les 42 critères (AC-1 à AC-42) ont chacun au moins une tâche et un test nommé (vérifié par script). AC-41 et AC-42 sont « (live) » : lancés à la demande (`RUN_LIVE=1`), exigés pour `done` sur Claude et le modèle local (T044).

## Remarques sur le plan

Points trouvés en découpant. Le plan n'a pas été modifié.

- **RP1 (types TS dans la même tâche que le schéma)** : le découpage indicatif met `api.ts` en phase 5, alors que `frontend/CLAUDE.md` et le `CLAUDE.md` racine imposent de mettre à jour `api.ts` dans la même tâche que le schéma Pydantic. Les **types** suivent donc chaque changement de contrat (T014, T015, T023, T026) ; les **fonctions** et leurs tests restent en phase 5 (T030). Conséquence : ces tâches backend touchent un fichier frontend et ne sont jamais `[P]` entre elles.
- **RP2 (AC-12 en phase 4)** : la première ligne de la table FR-13 (« voir les modèles utilisables et choisir ») exige `GET /agents/{name}/models`, créé en phase 4. La matrice passe en T022 ; AC-14 est couvert en deux temps (T019 pour les routes de règles, T021 pour la route des modèles utilisables), et AC-16 aussi (lecture et écriture des règles en phase 3, choix du modèle en phase 4).
- **RP3 (migration 0003 en deux tâches)** : le `DROP DEFAULT` du plan casse toute insertion qui ne donne pas les nouvelles colonnes. T011 crée les colonnes avec leur `DEFAULT` (rien ne casse) ; T012 retire les `DEFAULT` et adapte d'un coup tous les sites d'insertion. Sites absents de la liste « Fichiers impactés » du plan : `tests/api/test_permission_matrix.py` et `tests/api/test_conversations.py` (insertions directes), et un passage provisoire du `model_id` par `conversations.get_or_create` avant la séparation `find` / `create` (T023).
- **RP4 (AC-34, troisième contrôle)** : « `decide()` appelée seulement par les routes d'agents » n'a de sens qu'une fois `decide` branchée. Les deux premiers contrôles sont en phase 1 (T010), le troisième en T024.
- **RP5 (accès réseau cachés des SDK)** : le plan vérifie les nouvelles tentatives, pas les accès réseau annexes. `ChatOpenAI` compte les tokens avec `tiktoken`, qui télécharge ses fichiers d'encodage au premier usage ; un middleware de deepagents qui compte les tokens le déclencherait, et la garde réseau ferait échouer les tests. T001 le vérifie (point 5). Si c'est le cas : s'arrêter, et décider dans le plan comment l'éviter.
- **RP6 (prix)** : le plan prévoit de relever les prix à l'implémentation. Si l'implémenteur ne peut pas consulter les pages tarifaires, T003 les marque « à confirmer ». **L'utilisateur doit valider les prix affichés** avant `done`, car l'écran Modèles les montre aux Admins.
- **RP7 (ADR)** : l'ADR-0004 est déjà « accepté » (2026-11-25). L'étape « ADR-0004 à passer en accepté » du découpage indicatif est donc sans objet. La spec demande aussi de renuméroter la feuille de route de l'ADR-0002 (section 5) sans la modifier elle-même, et le plan ne cite que `docs/architecture.md` : **question ouverte** (faut-il corriger l'ADR-0002, accepté, ou seulement `architecture.md` en T040 ?).
- **RP8 (AC-24 en deux temps)** : le volet « le journal d'usage indique Claude pour chaque exécution » exige le journal d'usage. Il est vérifié en T028, le reste d'AC-24 en T020 et T024.
- **RP9 (AC-42 et le modèle local)** : Ollama n'a pas de clé : AC-42 ne s'applique qu'aux fournisseurs hébergés. Pour `done`, T044 exige le cas Claude ; le modèle local n'est exigé que pour AC-41 (Q4).
- **RP10 (tests `live` et réglages)** : `settings_for_tests()` ignore `.env` (`_env_file=None`). Les tests `live` doivent lire les vraies clés depuis `.env` et les passer en surcharge, avec la base `forge_test`. La garde réseau ne s'applique déjà pas au marqueur `live` (`tests/conftest.py`).
- **RP11 (AC-26, « affiche toujours son nom »)** : aucune route ne relit une conversation. Le nom reste affiché parce que l'interface garde le `model` reçu dans `metadata` (T035). Après un rechargement de la page, la conversation n'est de toute façon plus affichée (pas d'historique, hors périmètre).
- **RP12 (fichiers hors de la liste du plan)** : `tests/llm/test_provider_server.py`, `tests/llm/test_fakes.py`, `tests/test_registry.py`, `tests/test_model_schemas.py`, `tests/db/test_request_db.py` (T028), `tests/infra/test_dev_environment.py` (T037), `tests/api/test_organizations.py` et les tests `auth/` qui appellent `create_app` (T009), `src/lib/models.test.ts`, `src/features/chat/ModelPicker.test.tsx`, `src/features/audit/AuditLogPanel.test.tsx` ; `src/features/chat/useChat.ts` en T030 (appel de `streamAgent`). Ils découlent du TDD par tâche et restent dans les dossiers prévus par le plan.
- **RP13 (`llm_max_retries`)** : si T001 montre qu'un SDK réessaie sur la réponse d'erreur du faux serveur, le plan prévoit « un réglage `max_retries` de test passé par `Settings` ». Il est ajouté en T002, sans valeur par défaut qui change le comportement de production, et documenté dans `.env.example`.

## Journal

Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).

### 2026-11-25 — T001 (pointe technique) : **arrêtée sur un écart, non cochée**

Scripts jetables hors dépôt (scratchpad de la session) ; clés factices (`canary-…`), variables de clés et d'URL retirées de l'environnement, toutes les requêtes vers `FakeProviderServer` sur `127.0.0.1`. Réglages de construction : ceux du tableau du plan (Claude : `thinking` adaptatif, `output_config.effort="high"`, `streaming=True` ; Gemini : `thinking_level="medium"` ; OpenAI : `reasoning_effort="medium"`, `use_responses_api=False` ; Ollama : `num_ctx=16384`, `reasoning=False`), plafond de sortie 64 000, nouvelles tentatives **par défaut**.

**Fichiers versionnés créés (TDD, rouges puis verts, gardés)** : `tests/llm/__init__.py` ; `tests/fakes/provider_server.py` (`FakeProviderServer`, `RecordedRequest` : méthode, chemin, requête, en-têtes en minuscules, corps brut et JSON ; `respond()`, `reset()`, `request_count` ; `serve_forever(poll_interval=0.02)` pour un arrêt rapide ; déconnexions des clients SDK non signalées sur stderr) ; `tests/llm/test_provider_server.py` (les 4 tests prévus, plus `test_client_disconnect_is_not_reported[ConnectionResetError-ConnectionAbortedError]`, ajouté après avoir vu les SDK fermer leurs connexions persistantes et `socketserver` imprimer des traces). Ces fichiers n'utilisent que `httpx` et restent verts sans les nouvelles dépendances.

**1. Résolution** ✅ : `uv add` purement additif (`uv.lock` : 6 paquets ajoutés, aucune ligne retirée) ; `langchain-core` 1.8.4, `deepagents` 0.7.41, `langgraph` 1.2.24 inchangés. Installés : `langchain-google-genai` 4.5.2 (déjà présent), `langchain-openai` 1.8.5, `langchain-ollama` 1.2.0, `openai` **3.59.0** (le plan disait « ≥ 2.45 » : compatible), `ollama` 0.6.3, `tiktoken` 0.14.0, `regex` 2026.11.24. Existants : `anthropic` 2.13.0, `google-genai` 3.6.1, `httpx` 0.28.1, `httpx2` 2.16.2. `uv run pytest` vert avec les dépendances (526 réussis, 4 sautés).

**2. Signatures** ✅ (`inspect.signature` et `model_fields` : tous les noms attendus sont acceptés ; `populate_by_name=True` sauf pour Ollama ; `extra="ignore"` partout) :

| Classe | Modèle | Clé | URL de base | Plafond de sortie | Réflexion / effort | Nouvelles tentatives (défaut) | Délai |
|---|---|---|---|---|---|---|---|
| `ChatAnthropic` | `model` (alias de `model_name`) | `api_key` → `anthropic_api_key` | `base_url` → `anthropic_api_url` | `max_tokens` (alias `max_tokens_to_sample`) | `thinking`, `output_config` | `max_retries=2` | `timeout` → `default_request_timeout` |
| `ChatGoogleGenerativeAI` | `model` | `api_key` → `google_api_key` | `base_url` (`str \| dict`) | `max_tokens` → `max_output_tokens` | `thinking_level` = **alias du champ `reasoning_effort`** (`minimal` à `xhigh`) ; `thinking_budget` existe | `max_retries=6` (alias `retries`) | `timeout` (alias `request_timeout`) |
| `ChatOpenAI` | `model` → `model_name` | `api_key` → `openai_api_key` | `base_url` → `openai_api_base` | `max_tokens` (alias `max_completion_tokens`) | `reasoning_effort` ; `use_responses_api` | `max_retries=None` (SDK : 2) | `timeout` → `request_timeout` |
| `ChatOllama` | `model` | — | `base_url` | **`num_predict`** (pas de `max_tokens`) | `reasoning` ; `num_ctx` | **aucun champ** (le client `ollama` ne réessaie pas) | **aucun champ** : `client_kwargs={"timeout": …}` |

Écarts mineurs pour T004 : `ChatOllama` n'a ni `streaming` (il diffuse toujours : `"stream": true` dans le corps), ni `max_tokens` (→ `num_predict`), ni `max_retries`, ni `timeout`. Le test `test_fixed_settings_applied` (« tous : `streaming=True` ») et la règle `max_tokens = min(…)` sont à traduire pour Ollama (`num_predict`). `ChatGoogleGenerativeAI.temperature` vaut **0,7 par défaut**, mais n'apparaît pas dans le corps émis pour `gemini-3.5-flash` (point 4) : cas à garder sous la protection de T007.

**3. Exceptions** : les dix sous-classes de `langchain_core.exceptions.ModelError` correspondent une à une aux dix catégories du plan (`ModelAuthenticationError` → `authentication`, `ModelPermissionDeniedError` → `permission`, `ModelInvalidRequestError` → `invalid_request`, `ModelNotFoundError` → `not_found`, `ModelRateLimitError` → `rate_limit`, `ModelAPIError` → `provider_error`, `ModelConnectionError` → `connection`, `ModelTimeoutError` → `timeout`, `ContextOverflowError` → `context_overflow`, `ModelRefusalError` → `refusal`). Exception levée, identique en appel complet et en flux (entre parenthèses : requêtes reçues par le faux serveur) :

| Cas | Anthropic | Gemini | OpenAI | Ollama |
|---|---|---|---|---|
| 400 | `AnthropicInvalidRequestError` (1) | `GoogleInvalidRequestError` (1) | `OpenAIInvalidRequestError` (1) | `ollama.ResponseError`, `status_code=400` (1) |
| 401 | `AnthropicAuthenticationError` (1) | `GoogleAuthenticationError` (1) | `OpenAIAuthenticationError` (1) | `ResponseError` 401 (1) |
| 403 | `AnthropicPermissionDeniedError` (1) | `GooglePermissionDeniedError` (1) | `OpenAIPermissionDeniedError` (1) | `ResponseError` 403 (1) |
| 404 | `AnthropicModelNotFoundError` (1) | `GoogleModelNotFoundError` (1) | `OpenAIModelNotFoundError` (1) | `ResponseError` 404 (1) |
| 429 | `AnthropicRateLimitError` (3, ~1,3 s) | `GoogleRateLimitError` (**6**, ~33 s) | `OpenAIRateLimitError` (3, ~1,3 s) | `ResponseError` 429 (1) |
| 500 | `AnthropicAPIError` (3) | `GoogleAPIError` (**6**, ~33 s) | `OpenAIAPIError` (3) | `ResponseError` 500 (1) |
| port fermé | `AnthropicConnectionError` (~7,5 s) | **`httpx2.ConnectError` brut** (~46 s) | `OpenAIConnectionError` (~7,5 s) | `httpx.ConnectError` |
| délai dépassé (contrôle ajouté : serveur muet, `timeout=1`, `max_retries=0`) | `AnthropicTimeoutError` | **`httpx2.ReadTimeout` brut** | `OpenAITimeoutError` | `httpx.ReadTimeout` |

Les classes d'Anthropic, de Google et d'OpenAI héritent à la fois de l'exception du SDK et de la sous-classe `ModelError` (MRO vérifié). Les SDK `anthropic`, `openai` et `google-genai` passent par **`httpx2`** (pas `httpx`), Ollama par `httpx`. Toutes les chaînes de transport se terminent par une exception native (`ConnectionRefusedError`, sous-classe de `ConnectionError`, ou `TimeoutError`).

**➜ Écart non trivial (motif de l'arrêt)** : `langchain-google-genai` 4.5.2 n'enveloppe pas les erreurs de transport. Une panne réseau ou un délai dépassé chez Gemini sort en `httpx2.ConnectError` / `httpx2.ReadTimeout`, qui n'est ni une `ModelError` ni une exception `httpx`. Le classement du plan (« Erreurs de fournisseur », P12) et de l'ADR-0004 (point 2 : « hiérarchie `ModelError`, complétée pour Ollama ») renverrait `None`, donc `agent_error` (500) au lieu de `model_unavailable` (503, AC-29, FR-26).

**4. Requête réelle de l'agent** ✅ : `assistant.build(model)` (deepagents 0.7.41), vraie classe pointée sur le faux serveur qui répond 400, nouvelles tentatives par défaut : **une seule requête** pour chacun des quatre fournisseurs, en `invoke` et en `stream`, levée en `ModelInvalidRequestError` (Ollama : `ResponseError` 400). Les 9 outils figurent dans chaque corps (`ls`, `read_file`, `write_file`, `edit_file`, `delete`, `glob`, `grep`, `task`, `get_current_time`). Formats relevés pour `refused_setting_present` (T007) :

- Anthropic, `POST /v1/messages` : clés `cache_control` (à la racine, ajoutée par le middleware de cache de deepagents, `{"type": "ephemeral", "ttl": "5m"}`, aussi sur `system[0]` et sur le dernier outil), `max_tokens`, `messages`, `model`, `output_config` (`{"effort": "high"}`), `stream: true`, `system`, `thinking` (`{"type": "adaptive"}`), `tools`. Ni `temperature`, ni `top_p`, ni `tool_choice`, ni `budget_tokens`. À chercher : `temperature` (racine), `thinking.budget_tokens`, `thinking.type == "disabled"`, `tool_choice.type` dans `{"any", "tool"}`.
- Gemini, `POST /v1beta/models/gemini-3.5-flash:streamGenerateContent?alt=sse` (même en `invoke`, puisque `streaming=True`) : clés `contents`, `generationConfig` (`candidateCount: 1`, `maxOutputTokens`, `thinkingConfig: {"thinking_level": "MEDIUM"}`, soit **une clé en snake_case dans un objet en camelCase**), `safetySettings`, `systemInstruction`, `tools` (`functionDeclarations`). Ni `temperature`, ni `toolConfig`. À chercher : `generationConfig.temperature`, `generationConfig.thinkingConfig.thinkingBudget` ou `thinking_budget`, `toolConfig.functionCallingConfig.mode == "ANY"`.
- OpenAI, `POST /v1/chat/completions` : clés `max_completion_tokens`, `messages`, `model`, `reasoning_effort: "medium"`, `stream: true`, `tools` (`function`). Ni `temperature`, ni `tool_choice`. À chercher : `temperature`, `tool_choice` (`"required"` ou objet).
- Ollama, `POST /api/chat` : clés `messages`, `model`, `options` (`num_ctx: 16384`, `num_predict`), `stream: true`, `think: false`, `tools`. Pas d'`options.temperature`.
- Clé dans les en-têtes : `authorization: Bearer …` (Anthropic, avec ce SDK, et OpenAI), `x-goog-api-key` (Gemini).

**Décision `llm_max_retries`** : aucun SDK ne réessaie sur 400 (ni sur 401, 403 ou 404) avec ses réglages par défaut. Selon le critère du plan (risques, RP13), **ce réglage n'est pas nécessaire**. Pour T029 et les tests d'erreur : Gemini réessaie 5 fois (6 requêtes, ~33 s) sur 429 et 5xx, et met ~46 s sur une connexion refusée ; Anthropic et OpenAI réessaient 2 fois (~1,3 s, ~7,5 s sur une connexion refusée) ; Ollama ne réessaie jamais. Un test qui simule ces cas avec les vrais clients doit s'en tenir à 400, 401, 403 et 404, ou poser `max_retries` (à trancher si un test en a besoin).

**5. Aucun autre accès réseau** ✅ : pendant les points 3 et 4, sous une garde équivalente à celle de `tests/conftest.py` (`socket.connect` et `connect_ex` refusés et notés hors boucle locale), avec en plus une trace de `socket.getaddrinfo` et de `tiktoken` (`get_encoding`, `encoding_for_model`, `load.read_file`) : **0 connexion bloquée, 0 résolution DNS hors boucle locale, 0 appel à `tiktoken`** pour les quatre fournisseurs. Sur ce parcours, deepagents ne compte pas les tokens par `ChatOpenAI.get_num_tokens*`. RP5 est sans suite.

**6. Profils** ✅ (hors réseau, sous garde) :

| Entrée | `tool_calling` | `max_input_tokens` | `max_output_tokens` | `temperature` | Niveaux d'effort (défaut) |
|---|---|---|---|---|---|
| `claude-opus-5-5` | `True` | 1 000 000 | 128 000 | `False` | low à max (medium) |
| `gemini-3.5-flash` | `True` | 1 048 576 | 65 536 | `True` | minimal, low, medium, high (medium) |
| `gpt-5.5` | `True` | 1 050 000 | 128 000 | **`True`** | none, low, medium, high, xhigh (medium) |
| `qwen3:8b` (Ollama) | profil `None` | — | — | — | — |

Les contextes sont conformes au tableau du catalogue. Pour T003 : le profil de `gpt-5.5` déclare `temperature: True` (le modèle l'accepte avec l'effort `none`), alors que le plan met la température dans ses `refused_settings` (effort `medium` fixé). `test_entries_match_provider_profiles` doit donc vérifier une implication (`temperature: False` dans le profil ⇒ `temperature` refusée), pas une égalité. Le `max_output_tokens` de l'entrée Gemini doit rester ≤ 65 536.

**Proposition de mise à jour (à valider par l'utilisateur ; plan et ADR-0004 non modifiés)** :

- `plan.md`, « Erreurs de fournisseur » et P12 : après la hiérarchie `ModelError` et `ollama.ResponseError`, classer les erreurs de transport **par les exceptions natives de la chaîne** `__cause__` / `__context__` (`TimeoutError` → `timeout`, `ConnectionError` → `connection`). Cela couvre `httpx2` (Gemini), `httpx` (Ollama) et tout autre transport, sans importer `httpx2`, dépendance transitive d'`anthropic`, d'`openai` et de `google-genai` qui deviendrait sinon directe. Ajouter dans T005 `test_classify_transport_errors[httpx-connect, httpx-timeout, httpx2-connect, httpx2-timeout]` sur les chaînes réelles relevées ici, et dans T007 un test « Gemini injoignable classé `connection` » (port fermé avec `max_retries` réduit pour éviter ~46 s, ou serveur muet). Variante : importer `httpx2` dans `errors.py` et l'ajouter comme dépendance directe (à justifier).
- `docs/adr/0004-passerelle-modeles.md`, point 2 : « Les erreurs des fournisseurs sont classées par la hiérarchie `langchain_core.exceptions.ModelError`, complétée pour Ollama (`ollama.ResponseError`) et pour les erreurs de transport que `langchain-google-genai` n'enveloppe pas (connexion, délai : exceptions natives de la chaîne de causes). »
- `plan.md`, « Construction » et T004 : Ollama reçoit `num_predict` (et non `max_tokens`) et n'a pas de champ `streaming` ; `max_retries` n'est posé pour aucun fournisseur (point 4).
- `plan.md`, « Dépendances nouvelles » : `openai` installé en 3.59.0 ; les SDK hébergés utilisent `httpx2`.

Comme le prévoit la fin de T001 : dépendances annulées (`git checkout -- pyproject.toml uv.lock`, puis `uv sync`), T001 non cochée, T002 non commencée.
- 2026-11-25 : **Écart de T001 : propositions acceptées par l'utilisateur** (« j'accepte », sur les deux points). Plan (« Erreurs de fournisseur ») et ADR-0004 (point 2) amendés : classement des erreurs de transport par les exceptions natives de la chaîne de causes ; Gemini limité à `max_retries=2` dans son entrée du catalogue. À intégrer aux tâches : T005 `test_classify_transport_errors[httpx-connect, httpx-timeout, httpx2-connect, httpx2-timeout]` ; T007 « Gemini injoignable classé `connection` » et « au plus 3 requêtes sur 500 » ; T003/T004 : test du réglage `max_retries=2` sur le modèle Gemini construit ; T003 : pour GPT-5.5, le test vérifie une implication (réglage refusé ⇒ jamais émis) et non l'égalité avec le profil (le profil dit `temperature` True) ; T004 : Ollama reçoit `num_predict`, pas de `streaming`, timeout via `client_kwargs`. T001 relancée pour se terminer.
- 2026-11-25 : **T001 terminée et cochée** (relance après l'amendement). (a) Dépendances réinstallées par `uv add` : `langchain-google-genai` 4.5.2, `langchain-openai` 1.8.5, `langchain-ollama` 1.2.0 (et `openai` 3.59.0, `ollama` 0.6.3, `tiktoken` 0.14.0, `regex` 2026.11.24) ; `uv.lock` additif, `langchain-core` 1.8.4, `deepagents` 0.7.41, `langgraph` 1.2.24 inchangés. (b) Gemini avec `max_retries=2`, faux serveur qui répond 500 : **2 requêtes** (pas 3 : chez Google, `max_retries` compte les tentatives totales ; par défaut 6 donne 6 requêtes), ~2,1 s en `invoke` et ~2,2 s en `stream`, levée `GoogleAPIError` (`provider_error`) ; port fermé : ~6 s (contre ~46 s par défaut). (c) Prototype du classement amendé (`ModelError`, puis `ollama.ResponseError`, puis exception native de la chaîne de causes), sous garde réseau, sur les chaînes réelles, en `invoke` et en `stream` : Gemini, port fermé (`httpx2.ConnectError` → `httpcore2.ConnectError` → `ConnectionRefusedError`) → `connection` ; Gemini, serveur muet (`httpx2.ReadTimeout` → `httpcore2.ReadTimeout` → `TimeoutError`) → `timeout` ; Ollama, port fermé (`httpx.ConnectError` → … → `ConnectionRefusedError`) → `connection` ; Ollama, serveur muet (`httpx.ReadTimeout` → … → `TimeoutError`) → `timeout`. Aucune connexion hors boucle locale. (d) Tâches mises à jour : T003 (champ `ModelEntry.max_retries`, `test_gemini_entry_limits_retries`, implication pour `temperature` et plafond de sortie ≤ profil dans `test_entries_match_provider_profiles`), T004 (`num_predict` pour Ollama, `streaming` sauf Ollama, `test_max_retries_comes_from_entry`, délai Ollama par `client_kwargs`), T005 (`test_classify_transport_errors[httpx-connect, httpx-timeout, httpx2-connect, httpx2-timeout]`, `test_model_error_takes_precedence_over_native_cause`, ordre du classement), T007 (`test_gemini_500_sends_at_most_3_requests`, `test_gemini_unreachable_is_classified_connection`). Cette décision remplace la phrase « `max_retries` n'est posé pour aucun fournisseur » de l'entrée précédente ; `llm_max_retries` n'est pas ajouté à `Settings` (T002 : la condition « si T001 l'a retenu » est fausse).
- 2026-11-26 : **Gemini : `max_retries=3`** (et non 2), accepté par l'utilisateur (« J'ACCEPTE »). Chez Google, `max_retries` compte les tentatives totales ; 3 donne 3 requêtes au plus, c'est-à-dire 2 nouvelles tentatives, ce qui correspond à ce que l'utilisateur avait accepté et aligne Gemini sur Anthropic et OpenAI. Remplace la valeur 2 des entrées précédentes ; T003 (`test_gemini_entry_limits_retries`) et T007 (`test_gemini_500_sends_at_most_3_requests`) utilisent 3.
- 2026-11-26 : **Phase 1, T002 à T010 terminées et cochées** (TDD : chaque test vu rouge pour la bonne raison, puis vert ; `ruff format`, `ruff check`, `mypy` verts à chaque tâche ; suite complète verte après T004 et après T009). Décisions et écarts :
  - **T002** : `anthropic_api_key`, `google_api_key`, `openai_api_key` en `SecretStr | None` ; `ollama_base_url` et `*_base_url` en `str | None` ; docstrings de `llm_model`, `llm_effort`, `llm_max_tokens`. `test_env_example_lists_provider_settings` accepte une ligne commentée (`# ANTHROPIC_BASE_URL=`, comme le bloc du plan) et exige une valeur vide pour les clés. `test_llm_max_retries_defaults_to_sdk_default` non écrit (réglage écarté en T001).
  - **T003** : `app/core/llm.py` déplacé (`git mv`) en `app/core/llm/factory.py`. Ajouts hors plan, sans effet visible : `Catalog` refuse un identifiant en double (`test_catalog_refuses_duplicate_ids`) et expose `ids`. **Entrée Ollama** : `max_output_tokens=8_192` (le plan ne le fixait pas ; moitié du contexte de 16 384). **Gemini `max_retries=3`** (entrée du 2026-11-26 ; le texte de T003 et de T004 dit encore 2, valeur remplacée). **Prix** : Claude Opus 5.5 = 4 $ / 20 $ par million de tokens (référence Claude API, cache du 2026-11-03, lue le 2026-11-26) ; **Gemini 3.5 Flash (0,50 $ / 3 $) et GPT-5.5 (1,25 $ / 10 $) « à confirmer »** : pages tarifaires non consultées, marqué en commentaire dans `catalog.py`, **à valider par l'utilisateur** (RP6). Mutation : `temperature` retirée des réglages refusés d'Opus → `test_entries_match_provider_profiles[anthropic:claude-opus-5-5]` rouge, puis restauré.
  - **T004** : `get_chat_model` refuse aussi une entrée **retirée** (`RuntimeError`), en plus d'un fournisseur non configuré (message qui nomme la variable, jamais sa valeur) ; test ajouté `test_retired_entry_is_refused`. URL de base et `max_retries` passés seulement s'ils sont posés (`_optional`). Gemini : `thinking_level` est l'alias du champ `reasoning_effort` (vérifié sur le modèle construit). `test_never_sets_temperature_top_p_or_tool_choice` vérifie les **valeurs** (`None`) et `model_kwargs`, pas `model_fields_set` : le validateur de `ChatGoogleGenerativeAI` pose lui-même `temperature=None` pour `gemini-3.5-flash`. `tests/test_llm.py` supprimé (repris par `test_key_comes_from_settings`). `main.py`, `studio.py` et le test `live` adaptés.
  - **T005** : profondeur de chaîne bornée à 16, cycles coupés ; une sous-classe de `ModelError` est classée par son MRO (la classe la plus spécifique d'abord), une sous-classe future inconnue donne `provider_error` ; `ollama.ResponseError` : 400, 401, 403, 404, 408 (`timeout`), 429, autre statut → `provider_error`. Tests ajoutés : `test_every_model_error_subclass_is_mapped` (une nouvelle sous-classe de langchain-core doit être classée consciemment) et `test_classification_never_reads_the_exception_text` (`__str__` / `__repr__` qui lèvent). Les chaînes de transport `httpx` / `httpx2` sont **produites réellement** sur la boucle locale (port fermé : ~2 s par cas sous Windows ; socket muette : délai de lecture de 0,3 s). Mutation : exceptions natives testées avant `ModelError` → `test_model_error_takes_precedence_over_native_cause` rouge, puis restauré.
  - **T006** : `FakeEntryModel` enregistre l'appel dans `_generate` (le `_stream` de `GenericFakeChatModel` appelle `_generate` : un tour diffusé compte une fois) ; réponse non prévue → `RuntimeError` qui nomme le modèle ; `FakeModels` ne met rien en cache (c'est le registre qui le fait) ; `calls` est commun à tous les modèles d'une fabrique (ordre conservé). Test ajouté : `test_test_keys_are_recognizable_canaries`.
  - **T007** : `refused_setting_present` repose sur une table (fournisseur, réglage) ; une paire inconnue lève `ValueError` (une entrée qui déclarerait un nouveau réglage refusé doit l'apprendre au détecteur, jamais passer sans contrôle). Paires couvertes : Anthropic ×4 ; Gemini ×4 (`thinkingBudget` / `thinking_budget` non nul, budget 0 = réflexion désactivée, `toolConfig…mode == ANY`) ; OpenAI : `temperature`, `reasoning_effort == "none"`, `tool_choice` `required` ou objet ; Ollama : `options.temperature`. Mesures : Gemini sur 500 → **exactement 3 requêtes** en `invoke` et en `stream` (~4 s) ; Gemini injoignable → `connection` en ~10 s par appel. Aucune correction de `factory.py` nécessaire. Mutation : `temperature=0.5` ajoutée à `ChatAnthropic` → AC-4 et AC-5 rouges, puis restauré.
  - **T008** : registre paresseux (rien n'est construit avant `get`), propriétés `models` et `built_model_ids` (utilisées par T009). `tests/api/test_conversations.py::checkpoint_messages` adapté d'une ligne (`registry.get("assistant", <entrée Opus>)`, le checkpointer étant commun) : fichier hors de la liste de T008. `app/api/routes/agents.py` : entrée par défaut **provisoire** (`app.state.catalog.require(settings.llm_model)` depuis T009), à remplacer par `decide` en T023. **Studio** : l'import de `app.agents.studio` construit toujours un `CompiledStateGraph` avec le `.env` du développeur ; **`uv run langgraph dev` n'a pas été lancé** (serveur, éventuel envoi vers LangSmith) : contrôle manuel à faire par l'utilisateur.
  - **T009** : validation de `LLM_MODEL` au lifespan (`validate_platform_default_model`, message qui liste les identifiants non retirés), `app.state.catalog` posé à la création ; la fabrique de production `partial(get_chat_model, settings=settings)` ne construit aucun modèle au démarrage. Conséquence : une clé manquante ne se voit plus au démarrage mais au premier appel d'agent (`RuntimeError` → 500) ; dès T023, `decide()` refuse avant tout un modèle dont le fournisseur n'est pas configuré. `world.client_as(..., settings=)` reçoit des **surcharges** de `settings_for_tests()` (un `Mapping`, par exemple `{"google_api_key": None}`), pas un objet `Settings` : interprétation de la signature du plan. `create_test_app` refuse `replies` et `models` ensemble. Les faux modèles spécialisés (`FailingModel`, `PoolProbeModel`, `SuspendedModel`) passent par `lambda _entry: model` ; `FakeToolModel` reste dans `conftest.py` comme classe de base. Plus aucune référence à `fake_model(`. Contrôle : `uv run uvicorn app.main:app --port 8765 --loop app.core.aio:selector_loop_factory` démarre avec le `.env` du développeur, `GET /api/health` → `{"status":"ok"}`.
  - **T010** : l'analyseur relève les `import` / `from … import` (dont `from google import genai`), `importlib.import_module` / `__import__`, les références par nom ou attribut et les `getattr(…, "get_chat_model")` ; `init_chat_model` est interdit partout, `app/core/llm/` compris. Garde vue rouge sur les extraits synthétiques, et par mutation (import de `langchain_openai` et de `get_chat_model` dans `app/api/routes/health.py` → deux tests rouges, puis restauré).
  - **Fin de phase 1** : `powershell -NoProfile -File scripts/check.ps1` → ALL CHECKS PASSED (ruff, mypy, pytest 713 réussis et 4 sautés en 165 s, oxlint, tsc, vitest 85/85).
  - **Consignes pour les phases suivantes** : (1) `settings_for_tests()` configure désormais les **quatre** fournisseurs (`TEST_KEYS` et `OLLAMA_BASE_URL=http://127.0.0.1:11434`) : un test qui veut un fournisseur non configuré passe `client_as(..., settings={"google_api_key": None})` (T017 « seul Claude configuré » : clés Gemini et OpenAI et `ollama_base_url` à `None` ; T025). (2) T023 remplace l'entrée provisoire de `_get_agent` par `decide()` et garde `registry.get(name, entry)`. (3) T024 ajoute `test_decide_called_only_by_agent_routes` en réutilisant `ModelPathFinder` / `scan` de `tests/test_single_model_path.py`. (4) T026 réexporte `classify_provider_error` dans `app/core/llm/__init__.py`. (5) T029 : avec les vrais clients sur `FakeProviderServer`, s'en tenir à 401 (aucune nouvelle tentative) ; sur 429 / 5xx, Anthropic et OpenAI envoient 3 requêtes (~1,3 s), Gemini 3 (~4 s). (6) T041 : `backend/CLAUDE.md` décrit encore `core/llm.py` et `create_app(model, …)` ; à mettre à jour (prévu en T041). (7) Durée : `tests/llm/test_request_settings.py` ~35 s (dont ~20 s pour Gemini injoignable), `test_provider_errors.py` ~6 s.
- 2026-11-26 : **Phase 2, T011 à T013 terminées et cochées** (TDD : tests vus rouges pour la bonne raison, puis verts ; `ruff format`, `ruff check`, `mypy` verts à chaque tâche ; suite complète verte après T011 et après T012 : 724 réussis, 4 sautés). Décisions et écarts :
  - **Noms des CHECK de 0001 doublés (découverte)** : `op.create_table` reçoit des noms déjà préfixés (`ck_audit_events_outcome`) et la convention de nommage de `tables.py` (`ck_%(table_name)s_%(constraint_name)s`, reprise par `env.py`) les préfixe à nouveau. Les six CHECK réels s'appellent `ck_<table>_ck_<table>_<nom>` (`forge` et `forge_test`). `compare_metadata` ne compare ni les CHECK ni les `DEFAULT` : rien ne l'avait vu. **0003 supprime les deux CHECK d'audit sous leur nom réel et les recrée sous les noms de `tables.py`** (`ck_audit_events_outcome`, `ck_audit_events_target_type`) ; le `downgrade` rétablit les noms doublés, en `NOT VALID`. Les quatre autres (`name_length`, `role` ×2, `status`) restent doublés (hors périmètre) : une future migration qui les touche doit lire leur nom dans `pg_constraint`. `ck_organizations_model_rules` est créé en SQL brut, donc sous son nom exact.
  - **0003 en une seule révision** : `ADD COLUMN … DEFAULT` (remplissage DDL, sans passer par le RLS, aucun `UPDATE`), CHECK, puis `DROP DEFAULT` sur les trois colonnes (ajouté en T012 à la même révision, non publiée). Base `forge` : `upgrade head` en T011, puis `downgrade 0002` et `upgrade head` en T012 (aucune donnée propre à 0003 : 1 organisation et 6 conversations, remplies à l'identique) ; `alembic check` sans écart. `forge_test` redescendue en 0002 de la même façon (`migrated_db` ne rejoue pas une révision déjà appliquée).
  - **Tests ajoutés hors liste** : `test_model_rules_check_constraint_accepts_valid_rules[one, default_second, 50]` (bornes du CHECK) ; le cas `INSERT … ON CONFLICT (id) DO UPDATE` vers Globex et le `DELETE` sans filtre dans `test_model_rules_cannot_be_written_into_other_org` ; `model_id` vérifié dans `tests/api/test_conversations.py::test_owner_continues_own_conversation` (le passage du modèle par la route n'était prouvé que par le `NOT NULL`). Une insertion avec l'`id` de Globex lève l'erreur de RLS, pas une violation d'unicité : le `WITH CHECK` passe avant l'index, aucune fuite d'existence.
  - **Mutations** : T011, borne du CHECK portée à 51 → `test_model_rules_check_constraint[over_50]` rouge, puis restaurée. T013, politique `app_org_isolation` d'`organizations` modifiée sur `forge_test` par un script jetable (hors dépôt), **validée** le temps du test et restaurée dans un `finally` (une transaction annulée était impossible : `pg_app` est une autre session et `forge_owner` ne peut pas `SET ROLE forge_app`) : (a) `USING (true) WITH CHECK (true)` → les deux tests rouges ; (b) `WITH CHECK (true)` seul → `test_model_rules_cannot_be_written_into_other_org` rouge (`DID NOT RAISE`) ; expression d'origine relue dans `pg_policies`, puis tests verts.
  - **T012** : `organizations.create(db, *, name, default_model_id, now)` ; la route passe `settings.llm_model` (`SettingsDep`, validé au démarrage depuis T009). `conversations.get_or_create(…, model_id=, now=)` (provisoire) ; dans `routes/agents.py`, `_platform_default(request)` (provisoire) sert à `_get_agent` et au `model_id` de la conversation. Aides de test : `DEFAULT_MODEL_ID` et `organization_rules(allowed, default)` dans `tests/db/conftest.py` ; `world.add_organization(name, *, allowed_model_ids=(DEFAULT_MODEL_ID,), default_model_id=None)`. Fichier hors liste : `tests/infra/test_dev_environment.py` (insertion d'une organisation ; collecté, non lancé, `RUN_INFRA`). `tables.MAX_ALLOWED_MODELS = 50` ajouté.
  - **Aucun schéma Pydantic modifié** : `frontend/src/lib/api.ts` inchangé.
  - **Fin de phase 2** : `powershell -NoProfile -File scripts/check.ps1` → ALL CHECKS PASSED (ruff, mypy, pytest 726 réussis et 4 sautés en 165 s, oxlint, tsc, vitest 85/85). Base `forge` : `alembic current` = `0003 (head)`.
  - **Consignes pour la phase 3** : (1) T015 : `tables.AUDIT_OUTCOME_VALUES` contient désormais `error` et `AUDIT_TARGET_TYPE_VALUES` `agent` ; aligner les `Literal` de `schemas/audit.py` (et les types de `api.ts`) ; reprendre `tables.MAX_ALLOWED_MODELS` pour la borne de 50 du schéma (ou un test d'égalité). (2) T016 : valider les invariants (1 à 50, défaut parmi les autorisés) dans le service, avant l'écriture ; le CHECK `ck_organizations_model_rules` n'est qu'une dernière barrière (une `CheckViolation` deviendrait sinon un 500). Lire les règles « avant » avec `SELECT … FOR UPDATE` filtré sur `db.organization_id`, comme `rename`. (3) Préparer les règles d'un test par `world.add_organization(..., allowed_model_ids=..., default_model_id=...)` ou `world.execute(org, "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s WHERE id = %s", ...)` ; `world.query` rend un `text[]` en `list`. (4) T023 remplace `_platform_default` et `get_or_create` par `decide()` et `find` / `create`. (5) Après un changement de branche, si `forge_test` porte une ancienne version de 0003, la redescendre en 0002 avant `pytest`.
