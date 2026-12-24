# Tâches de la spec 013 — Quotas par personne et par organisation

**État** : 28 tâches en 6 phases, écrites le 23 décembre 2026. [Spec](spec.md) · [Plan](plan.md) · [ADR-0015](../../docs/adr/0015-compteur-de-depense-de-la-plateforme.md)

**Règles communes**

- Écrire le test nommé, le voir échouer pour la raison attendue, implémenter, lancer les tests de la partie modifiée, ruff et mypy (ou lint et typecheck). Chaque tâche laisse le dépôt vert à elle seule.
- **Fin de phase** : la commande est écrite sous chaque phase. `check.ps1` complet pour les phases 1, 2 et 6, qui touchent au socle ou closent la spec. Si une tâche des phases 3 à 5 modifie `app/core/`, `app/db/`, `tests/fakes/`, `tests/factories.py` ou `tests/conftest.py`, sa phase finit aussi par un `check.ps1` complet.
- **Garde** : mutation temporaire du code qui doit faire échouer le test. La restaurer, la vérifier par empreinte et la noter au Journal.
- Jamais deux `pytest` en même temps sur la même base. Les tâches backend et agent se suivent donc toutes. `[P]` ne concerne que des tâches d'interface.
- Un inventaire de test est mis à jour dans la tâche qui le casse. Un nouveau fichier de droits, de fuite, d'injection ou de journaux rejoint `SECURITY` (`backend/tests/run_parts.py`) dans la tâche qui le crée.
- Aucun réseau, aucun vrai modèle, aucune campagne d'évaluation. Modèle factice par défaut : `google_genai:gemini-test`. `anthropic:claude-opus-5-5` sert de second cas quand le fournisseur change le comportement.
- **Branche** : de T009 à T023, les limites jouent sans que l'écran les montre toutes. Pas de fusion avant la clôture.

Sauf mention contraire, les tests cités sont dans `backend/tests/api/`.

## Précisions au plan

Trouvées en lisant le code le 23 décembre 2026. Aucune ne change ce que la spec promet.

| N° | Constat | Ce que font les tâches |
|---|---|---|
| R1 | Le plan lit l'usage du **dernier morceau** d'un flux. Le client de Google n'y met que la différence avec les morceaux précédents. | Additionner les morceaux, et seulement si le flux est allé à son terme (T007). |
| R2 | Le résumé automatique réessaie toute exception, sauf une `ModelError` marquée non réessayable. Or `classify_provider_error` prend toute `ModelError` pour une panne du fournisseur. | Le refus et le compte indisponible sont des `ModelError` non réessayables, reconnues **avant** ce classement (T007). |
| R3 | Avec toutes les erreurs 4xx non facturées (P2), « réessayer si ce n'est pas facturé » rejouerait trois fois une clé expirée. | Nouvel essai seulement pour un 429, ou un 5xx de Google. Deux nouveaux essais au plus (T007). |
| R4 | `rag` appelle d'abord la reformulation. L'enveloppe ne peut donc pas être « prise par le premier appel ». | Le nœud `generate` demande une copie du modèle marquée « réponse ». La marque ne part jamais au fournisseur (T007, T011). |
| R5 | `_with_drive` s'exécute après la création de la conversation (`routes/agents.py`, lignes 1399 et 1517). Un échec à cet endroit laisserait l'enveloppe comptée pour rien. | L'appeler avant la transaction qui réserve (T010). |
| R6 | deepagents n'écrit les messages que par différences (`DeltaChannel`). Un checkpoint lu seul est incomplet. | Mesurer la conversation par l'état du graphe, `aget_state` (T012). |
| R7 | `output_problem` rend « vide » avant « coupé ». Une réponse dont la réflexion a pris les 16 000 tokens ne se dirait pas coupée. | Une fonction à part dit si le maximum a arrêté la sortie, texte vide compris (T002, T011, T013). |
| R8 | `Meter` et l'enveloppe mesureraient la taille d'un appel différemment. La somme d'une analyse pourrait dépasser sa réserve. | Une seule fonction de taille pour les deux (T002). |
| R9 | Le registre passerait avant les prix de test : `openai:gpt-test`, sans prix, ferait échouer les tests existants. | Prix et catalogue de test (T006) avant l'enveloppe et le registre. |
| R10 | Les colonnes de limites n'ont plus de valeur par défaut après la migration. La création d'une organisation échouerait jusqu'à la tâche des valeurs de départ. | Valeurs de départ écrites dès T001. |
| R11 | Sans usage déclaré, chaque réponse factice garde toute sa réserve. Les longs scénarios et l'évaluation de niveau 1 atteindraient les limites de Q3 et Q8. | Limites et plafonds de test très hauts par défaut (T001, T003). Les tests de cette spec posent les leurs. |
| R12 | L'évaluation observe les appels par les `callbacks` posés sur le modèle du fournisseur. Appelé directement, il ne les déclenche plus. | L'enveloppe reprend `callbacks`, `profile`, `model_name` et `_get_ls_params` du modèle contenu (T007). |

**Deux compléments retenus** (2026-12-23) :

- L'événement `error` de l'Analyste porte aussi `spending`, comme `notice` : sans lui, l'écran ne peut pas nommer la limite atteinte.
- **Limite connue** : avec une adresse `OPENAI_BASE_URL` personnalisée, LangChain ne demande pas l'usage en flux. Chaque appel compte alors toute sa réserve : trop, jamais trop peu. Rien n'est changé ; T027 l'écrit dans `docs/backend/modeles.md`.

## Phase 1 — Socle

- [x] **T001** `backend` — Rôle `forge_spending` et migration `0012`. Rôle : `NOLOGIN`, `NOBYPASSRLS`, `GRANT … TO forge_owner WITH INHERIT FALSE, SET TRUE`. Migration : trois colonnes de `organizations`, une de `memberships`, les trois tables, RLS forcé, droits, fonction `app_count_platform_spending`, retour arrière. `EXECUTE` retiré à `PUBLIC` et `CREATE` sur le schéma donné puis repris autour du changement de propriétaire, comme dans `0004`. `organizations.create` écrit les valeurs de Q3 (R10). Rejouer le script des rôles avant de lancer les tests. **Fichiers** — `infra/postgres/initdb/20-knowledge-bases.sql`, `migrations/versions/0012_spending.py`, `app/db/tables.py`, `app/services/organizations.py`. **Tests** — `tests/db/test_migrations.py::test_existing_organizations_get_default_limits`, `::test_0012_downgrade_and_upgrade`, `::test_spending_constraints` ; `tests/db/test_isolation.py::test_new_tables_leak[person_spending-app]` et `[spending_reservations-app]` ; `tests/db/test_db_roles.py::test_platform_spending_is_hidden_from_the_api` : ni lecture ni écriture par `forge_app`, la fonction ne rend qu'un booléen, aucun autre rôle ne l'exécute. **Inventaires** — `tests/db/conftest.py` (`ORG_TABLES`, lignes d'exemple, limites très hautes dans `organization_rules` : R11), `test_isolation.py` (`WRITES`, `NEW_TABLE_ACCESS`), `test_db_roles.py` (`FORGE_ROLES`, `GLOBAL_TABLES`, `APP_PRIVILEGES`, `COLUMN_PRIVILEGES`, `SECURITY_DEFINER_WHITELIST`), `test_migrations.py` (`EXPECTED_TABLES`, `TABLES_ADDED_BY_0012`, retours arrière précédents, lignes écrites à une révision plus ancienne), `tests/evaluations/test_surface.py` (`TABLES_ADDED_BY_013`). **Garde** — écriture de `person_spending` sans la personne ; `WITH CHECK (true)` ; `SELECT` sur `platform_spending` accordé à `forge_app` ; `EXECUTE` laissé à `PUBLIC`. **FR-1, FR-3, FR-20. AC-2, AC-17**.
- [x] **T002** `backend` — Taille et prix d'un appel. Une seule fonction de taille : messages entiers (texte, appels d'outils, champs ajoutés) et outils ; `Meter` s'en sert (R8). `ModelCost` gagne un palier facultatif : Claude Haiku 5.5 au-delà de 100 000 tokens, GPT concernés au-delà de 272 000. Erreurs 4xx non facturées, chez tous les fournisseurs (P2). Fonction « arrêtée par le maximum » (R7). **Fichiers** — `app/core/llm/{costs,catalog,__init__}.py`, `app/agents/blocks/limits.py`. **Tests** — `tests/llm/test_costs.py::test_reservation_covers_tools_and_long_prompts` : multi-octets, appels d'outils, juste sous et juste au-dessus du palier, au format de chaque fournisseur ; `::test_refused_call_is_not_billed` : 400, 401, 403, 404 et 429 partout, 5xx de Google seul, réponse commencée puis coupée facturée ; `::test_output_cut_by_the_maximum_is_told_even_when_empty`. `tests/llm/test_catalog.py` (paliers) ; `tests/agents/test_blocks_limits.py` reste vert. **Garde** — appels d'outils oubliés dans la taille ; palier ignoré par la réserve ; 5xx d'Anthropic non facturé. **Dépend de T001. FR-7, FR-13. AC-4, AC-5**.
- [x] **T003** `backend` — Plafonds et limite appliquée. `ORGANIZATION_MONTHLY_CAP_USD` (100) et `PLATFORM_MONTHLY_CAP_USD` (200), supérieurs à 0. Fonction pure : la limite d'une personne est sa limite particulière, sinon celle de son rôle (« Invité » ou « Membre ») ; seul `core/authz.py` dit quelle limite suit quel rôle ; celle de l'organisation est la plus basse entre la sienne et le plafond. `settings_for_tests` prend des plafonds très hauts (R11), et `world` une aide pour poser des limites. **Fichiers** — `app/core/{config,authz}.py`, `app/services/spending.py`, `.env.example`, `tests/{conftest,factories}.py`. **Tests** — `tests/services/test_spending.py::test_applied_limit` (Membre, Invité, Propriétaire, limite particulière plus haute, plus basse, à 0 ; plafond plus bas) ; `tests/test_config.py::test_spending_caps_are_positive` et `.env.example` complet. **Inventaire** — `SECURITY` (`services/test_spending.py`). **Garde** — plafond ignoré ; limite particulière à 0 prise pour « aucune ». **Dépend de T002. FR-1, FR-4, FR-5. AC-3, AC-14**.
- [x] **T004** `backend` — `reserve` et `settle`, sans aucun agent. Ordre fixe du plan : plateforme, personne, organisation, réservation ; les trois contrôles sont faits, la limite nommée est la première dans l'ordre personne, organisation, plateforme. Mois à l'heure de Paris, horloge injectée. Attente du verrou bornée à 5 s. Plus d'adhésion, verrou trop long ou base muette : compte indisponible, distinct d'un refus. **Fichiers** — `app/services/spending.py`. **Tests** — `tests/services/test_spending.py::test_concurrent_reservations_never_exceed` (deux messages d'une personne, deux personnes, deux organisations ; vraies connexions) ; `::test_launch_reservation_alone_counts_once` (maximum trop haut, réservé deux fois, rendu deux fois, réservé après règlement) ; `::test_call_counts_in_its_paris_month` (hiver, été) ; `::test_crossed_transactions_do_not_deadlock` (accord d'analyse, changement de limites) ; `::test_locked_account_is_unavailable` ; `::test_cost_above_the_reservation_is_counted_and_reported`. **Garde** — plateforme prise en dernier ; `settled_at IS NULL` retiré ; mois calculé en UTC ; somme de l'organisation lue avant le verrou. **Dépend de T003. FR-9, FR-10, FR-14, FR-15, FR-16. AC-8, AC-12, AC-13**.
- [x] **T005** `backend` — Contrat complet, sans route. `schemas/spending.py`, `ErrorBody.spending`, `ApiError(spending=…)`, `truncated` dans `RagFinal` et `RagResult`, `incomplete` dans `RunResponse` (valeurs par défaut : non coupé, complet), code `spending_limit_reached` de l'Analyste avec son message, deux actions d'audit, permissions `spending:read_own` (quatre rôles) et `spending:manage` (Propriétaire, Admin). Dans la même tâche, `api.ts` : types et lecture validée des nouveaux `notice`, `error` et `final`, avec `spending` ; libellés du journal. **Fichiers** — `app/schemas/{spending,errors,agents,analyses,audit}.py`, `app/core/{errors,authz}.py`, `app/api/analysis_runs.py` (table des messages), `frontend/src/lib/api.ts`, `frontend/src/features/audit/auditFormat.ts`. **Tests** — `tests/test_spending_schemas.py::test_amount_bounds` (négatif, vide, trois décimales, infini, champ inconnu) ; `tests/test_errors.py::test_spending_is_present_only_when_set` ; `tests/test_authz.py` (matrice) ; `sse.test.ts` et `api.test.ts` (événement mal formé ignoré, ancien `final` toujours lu) ; `auditFormat.test.ts` (montants, clé inconnue ignorée). **Inventaires** — `test_permission_matrix.py`, `tests/test_model_schemas.py` (actions d'audit). **Garde** — `spending:manage` donné au Membre ; `extra="forbid"` retiré. **Dépend de T004. FR-2, FR-11, FR-17, FR-22. AC-1, AC-2, AC-7, AC-19**.

**Fin de phase 1** — migration, `app/db/`, `app/core/` et `tests/conftest.py` changent : `.\scripts\check.ps1` complet.

## Phase 2 — Passage unique

- [x] **T006** `backend` — Prix exigé pour tous les agents, et objets factices. `_usable` refuse un modèle payant sans prix, à l'exécution comme dans les listes. Un modèle de la plateforme reste permis, sauf pour l'Analyste. `openai:gpt-test` reçoit un prix ; `openai:gpt-unpriced-test` est ajouté. `FakeModels` : usage déclaré aussi en flux, appels d'outils conservés en flux, `bind_tools` rend une liaison qui garde les outils. Sans `usage`, rien n'est déclaré, comme aujourd'hui. **Fichiers** — `app/services/model_gateway.py`, `tests/fakes/{catalog,models}.py`. **Tests** — `tests/services/test_model_gateway.py::test_unpriced_model_is_refused` (demandé, défaut de l'organisation, défaut d'un agent, conversation existante, liste ; modèle local permis) ; `tests/llm/test_fakes.py::test_streamed_reply_keeps_tools_and_usage`. **Inventaires** — `tests/llm/{test_fakes,test_costs}.py`, `test_model_rules.py`, `test_analyst_rights.py` (`UNPRICED`), `tests/evaluations/capture.py` (modèle dérivé du modèle factice). **Garde** — exigence de prix retirée de la liste, puis de `decide`. **Dépend de T005. FR-8. AC-6**.
- [x] **T007** `agent` — `MeteredModel`, qui contient le modèle du fournisseur, et le contrat du compte (`Protocol`). Appel direct de `_agenerate` et `_astream` du modèle contenu, pour ne pas envoyer deux fois chaque morceau au flux. Usage additionné sur tout le flux (R1). Rendu dans un `finally` protégé de l'annulation ; coupure ou usage absent : réserve entière. Nouveaux essais selon R3, après une courte pause injectée, sauf pour l'Analyste. Copie marquée « réponse » (R4). Refus et compte indisponible non réessayables, jamais pris pour une panne du fournisseur (R2). Attributs repris du modèle contenu (R12). **Fichiers** — `app/core/llm/{metered,errors,__init__}.py`, `tests/fakes/spending.py` (compte factice). **Tests** — `tests/llm/test_metered.py::test_every_call_reserves_first` : `assistant` réel de deepagents, avec sous-agent **et** résumé automatique ; `::test_streamed_usage_is_the_sum_of_the_chunks` (vrai client de Google, faux serveur local) ; `::test_cut_or_silent_call_keeps_the_whole_reservation` ; `::test_only_a_busy_provider_is_tried_again` ; `::test_paid_model_without_account_is_refused` ; `::test_platform_model_opens_no_account` ; `::test_synchronous_call_is_refused` ; `::test_refusal_is_neither_retried_nor_a_provider_error`. **Inventaire** — `SECURITY` (`llm/test_metered.py`). **Garde** — appel avant la réserve ; usage du dernier morceau seul ; compte absent toléré ; `finally` sans protection ; marque « réponse » envoyée au fournisseur. **Dépend de T006. FR-6, FR-7, FR-8, FR-9, FR-10. AC-4, AC-5, AC-6, AC-15**.
- [x] **T008** `backend` — Comptes d'une exécution. Compte ordinaire : une réservation par appel, chacune dans sa transaction courte, avec le total pour le journal. Enveloppe d'ouverture : une réserve prise d'avance, utilisée une fois par l'appel désigné, rendue si elle n'a pas servi. Un appel plus grand que son enveloppe réserve à part, et l'enveloppe est rendue. Compte prépayé : additionne les coûts réels sans toucher à la base, ne dépasse jamais sa réserve, rend le reste une fois. **Fichiers** — `app/services/spending.py`. **Tests** — `tests/services/test_spending.py::test_run_account_counts_each_call`, `::test_opening_is_used_once_or_given_back`, `::test_prepaid_account_writes_once_at_the_end`, `::test_no_connection_is_held_during_a_call`. **Garde** — enveloppe utilisée deux fois ; appel prépayé aussi réservé ; reste rendu deux fois. **Dépend de T007. FR-9, FR-14, FR-15. AC-5, AC-10, AC-12**.
- [x] **T009** `agent` — Registre et routes. `get(name, entry, account)` rend un graphe compilé pour cette exécution ; seul le client du fournisseur reste en cache. `models` est supprimé. `max_output_tokens` vaut 16 000 pour `rag` et `assistant` (Q6). Dans la même tâche, tous les appelants : `_graph_for_run`, `_invoke_rag`, `_rag_events` et `analysis_runs.py`, avec un compte ordinaire. À ce stade, un refus en route se dit encore `agent_error`. **Fichiers** — `app/agents/registry.py`, `app/api/routes/agents.py`, `app/api/analysis_runs.py`. **Tests** — `tests/test_registry.py::test_each_run_gets_its_own_account` (même client, deux comptes, aucun mélange) ; `tests/test_single_model_path.py::test_no_agent_gets_a_bare_model` : `get_chat_model` et la fabrique ne servent que dans `main.py`, `studio.py` et le registre, avec des extraits fautifs. **Inventaires** — `tests/test_registry.py`, `tests/test_app_factory.py` (`registry.models`), `tests/agents/test_rag_graph.py` (`_graph`), `test_conversations.py` (`checkpoint_messages`), `test_model_errors.py`, `tests/evaluations/` (captures de niveau 1). **Garde** — graphe gardé en cache avec le compte d'une autre personne ; modèle nu donné à l'Analyste. **Dépend de T008. FR-6, FR-9, FR-13. AC-4**.

**Fin de phase 2** — `app/core/llm/` et `tests/fakes/` changent : `.\scripts\check.ps1` complet.

## Phase 3 — Agents

- [x] **T010** `backend` — Refus et ouverture, branchés sur `rag` et les agents configurés. Le budget passe en dernier, après tous les droits. Ordre de `_start_rag` : vecteur, Drive (R5), puis une transaction qui crée la conversation si besoin et réserve. Taille réservée : question, historique, instructions, consignes et 32 Ko de passages, donc jamais liée à la recherche. Refus `409 spending_limit_reached` avec `spending`, journalisé à part. Compte indisponible : 500 `agent_error`. `free_model_available` vient de `usable_models`, avec les bases de la personne. La fin de réponse protégée (`_Response`) passe dans `api/events.py` et rend l'enveloppe, même si le flux n'a jamais commencé ; `invoke` la rend aussi. **Fichiers** — `app/services/spending.py`, `app/api/events.py`, `app/api/routes/agents.py`, `app/api/analysis_runs.py`. **Tests** — `test_spending_refusals.py::test_reached_limit_refuses_before_anything` (`rag` et configuré × personne, organisation, plateforme ; `stream` et `invoke` ; ni conversation, ni appel, ni montant de l'organisation ou de la plateforme) ; `::test_unavailable_account_calls_no_model` ; `::test_unused_opening_is_given_back` (aucun passage, flux jamais ouvert) ; `test_spending_runs.py::test_free_model_and_search_ignore_the_limit`. **Inventaire** — `SECURITY` (`api/test_spending_refusals.py`). **Garde** — réserve faite avant la création, dans une autre transaction ; budget contrôlé avant la conversation ; montant de l'organisation ajouté au refus ; compte indisponible toléré. **Dépend de T009. FR-8, FR-10, FR-11, FR-20, FR-21. AC-6, AC-7, AC-15**.
- [x] **T011** `agent` — `rag` et agents configurés en route. `generate` utilise l'enveloppe au premier passage ; reformulation, seconde recherche et seconde réponse réservent la leur, et sont sautées si elle est refusée. Passages bornés à 32 Ko au total, mesurés **une fois échappés**, les moins bons retirés, au moins un gardé. `truncated` selon R7. **Fichiers** — `app/agents/rag/{graph,context,prompts}.py`, `app/api/routes/agents.py`. **Tests** — `test_spending_runs.py::test_rag_skips_optional_steps` ; `::test_every_call_is_counted_for_the_asker` (`rag` à quatre appels, agent partagé : rien pour son propriétaire) ; `tests/agents/test_rag_graph.py::test_passages_fit_in_the_opening` (texte qui double à l'échappement) et `::test_cut_answer_is_told` (texte coupé, texte vide). Les empreintes de `test_rag_prompt.py` ne changent pas. **Garde** — reformulation payée par l'enveloppe ; taille mesurée avant l'échappement ; appel compté au propriétaire de l'agent. **Dépend de T010. FR-6, FR-12, FR-13, FR-21. AC-4, AC-9**.
- [x] **T012** `agent` — `assistant`, ouverture. Taille des messages conservés lue par l'état du graphe (R6), message envoyé, et 16 Ko de consignes et d'outils. Réserve en dernière étape de la transaction de la requête : un refus annule la conversation. **Fichiers** — `app/agents/checkpoints.py`, `app/api/routes/agents.py`. **Tests** — `test_spending_refusals.py::test_reached_limit_refuses_before_anything` (cas `assistant`) ; `::test_long_conversation_reserves_its_whole_history` (plus de 50 pas, donc au-delà d'une copie complète) ; `tests/agents/test_assistant_size.py::test_instructions_and_tools_fit_in_the_opening`, au format de chaque fournisseur ; `test_spending_runs.py::test_every_call_is_counted_for_the_asker` (cas `assistant` avec sous-agent). **Garde** — historique oublié dans la taille ; conversation gardée après un refus. **Dépend de T011. FR-6, FR-9, FR-11. AC-4, AC-7**.
- [x] **T013** `agent` — `assistant`, arrêt et mentions. Un refus en route, aussi dans un sous-agent, arrête le graphe entre deux appels : `notice` `spending_limit_reached` avec `spending`, puis `done`. `invoke` relit le texte déjà écrit dans l'état et rend `incomplete`. Longueur maximale atteinte : `notice` `answer_truncated`, ou `incomplete: max_output`. Le message suivant fonctionne. **Fichiers** — `app/api/routes/agents.py`. **Tests** — `test_spending_runs.py::test_assistant_stops_between_calls_and_goes_on` (`stream` et `invoke`, refus dans le sous-agent et après lui, limite relevée puis message suivant) ; `::test_unknown_cut_refused_and_crashed_calls` (usage absent et page fermée : maximum ; 401 : rien ; arrêt brutal : toute la réserve). **Garde** — refus rendu comme `agent_error` ; usage partiel d'une page fermée pris pour le coût. **Dépend de T012. FR-7, FR-12, FR-13, FR-15. AC-5, AC-9**.
- [x] **T014** `agent` — Analyste, préparation. Le premier appel est réservé à sa taille exacte, en dernière étape de `_stream_plan`, après `_analyst_run`. Les suivants réservent un par un. `Meter.call` laisse passer le refus et le compte indisponible, sans les compter ni les rejouer. Refus en route : `error` `spending_limit_reached` avec `spending`, sans plan. **Fichiers** — `app/agents/blocks/limits.py`, `app/agents/analyst/graph.py`, `app/api/{routes/agents,analysis_runs}.py`. **Tests** — `test_spending_refusals.py::test_reached_limit_refuses_before_anything` (cas Analyste : un plan déjà en attente le reste) ; `test_spending_analyses.py::test_preparation_stops_without_plan` ; `tests/agents/test_blocks_limits.py::test_spending_refusal_goes_through_the_meter`. **Garde** — refus transformé en échec du modèle, donc rejoué ; plan précédent abandonné malgré le refus. **Dépend de T013. FR-6, FR-9, FR-11. AC-4, AC-7**.
- [x] **T015** `backend` — Analyste, accord et rendu. La réserve est la dernière étape de la transaction d'accord, sous l'identifiant de l'analyse : maximum du plan moins la préparation, borné comme `Meter`. Refus : tout est annulé, le plan attend ; `needed_usd`, et `available_usd` seulement si la limite est celle de la personne. Compte prépayé pendant l'analyse. Le reste est rendu dans la transaction de fin, avant `done`, quelle que soit la fin. **Fichiers** — `app/api/routes/analyses.py`, `app/api/analysis_runs.py`, `app/services/spending.py`. **Tests** — `test_spending_analyses.py::test_approval_reserves_once_and_gives_back` (refus par chaque limite, limite relevée, autre message bloqué pendant l'analyse, reste rendu à la fin et à l'arrêt) ; `::test_lowered_limit_does_not_stop_a_running_analysis` ; `::test_crashed_analysis_stays_counted` ; `test_spending_runs.py::test_every_call_is_counted_for_the_asker` (cas Analyste, préparation comprise). **Garde** — `available_usd` donné pour l'organisation ; réserve faite avant le changement de statut, dans une autre transaction ; reste non rendu à l'arrêt ; appels de l'analyse comptés deux fois. **Dépend de T014. FR-2, FR-6, FR-14, FR-15, FR-17, FR-20. AC-4, AC-10, AC-11**.
- [x] **T016** `backend` — Journal d'usage. `cost_micros` pour tous les agents, tiré du compte de l'exécution, jamais recalculé ; `model_calls` pour `assistant` ; `spending_limit` sur un refus ; `stopped` et sa raison pour un arrêt en route. **Fichiers** — `app/services/model_gateway.py`, `app/api/routes/agents.py`, `app/api/analysis_runs.py`. **Tests** — `test_model_usage_log.py::test_every_agent_logs_its_cost` (terminé, refusé, arrêté, page fermée ; le coût journalisé égale la hausse du compte). **Inventaires** — détails exacts attendus dans `test_rag_agent.py`, `test_rag_robust.py`, `test_kb_audit.py`, `test_configured_agent_logs.py` et `test_analyst_logs.py`. **Garde** — coût recalculé à partir des tokens, donc faux après une coupure ; limite atteinte absente du refus. **Dépend de T015. FR-6, FR-22. AC-4, AC-19**.

**Fin de phase 3** — ni migration ni socle, mais tous les agents changent :

```powershell
.\scripts\check.ps1 -Phase -Tests agents,llm,services,evaluations,test_registry.py,test_app_factory.py,test_api.py,api/test_spending_refusals.py,api/test_spending_runs.py,api/test_spending_analyses.py,api/test_agents_errors.py,api/test_analyst_limits.py,api/test_analyst_plan.py,api/test_analyst_runs.py,api/test_configured_agent_runs.py,api/test_configured_agents.py,api/test_conversation_persistence.py,api/test_conversations.py,api/test_kb_audit.py,api/test_model_choice.py,api/test_model_errors.py,api/test_rag_agent.py,api/test_rag_robust.py,api/test_reranking.py
```

## Phase 4 — Limites et vues

- [x] **T017** `backend` — `GET /organization/spending/me` et `GET /organization/spending`. Ma dépense : dépensé, réservé, limite, reste, date de renouvellement. Vue d'ensemble : mois en cours et précédent, total, personnes, ligne « personnes parties ». Une réserve expirée et non réglée se montre comme dépensée. Le filtre par personne est dans le code, puisque la base laisse lire toute l'organisation. **Fichiers** — `app/api/routes/spending.py`, `app/services/spending.py`, `app/main.py`. **Tests** — `test_spending_view.py::test_each_person_sees_only_what_they_may` (quatre rôles ; la somme égale le total ; aucun nom d'agent, de base ou de document) ; `::test_two_organizations_two_accounts` (Eve dans Acme et Globex) ; `::test_expired_reservation_is_shown_as_spent`. **Inventaires** — `ROUTES_ADDED_BY_013` dans `tests/evaluations/test_surface.py` **et** dans `tests/db/test_db_roles.py::test_backfill_state_is_hidden_from_the_api`, `test_permission_matrix.py`, `SECURITY` (`api/test_spending_view.py`). **Garde** — filtre de la personne retiré de `/me` ; total de l'organisation ajouté à `MySpending` ; vue d'ensemble ouverte avec `spending:read_own`. **Dépend de T016. FR-16, FR-17, FR-18, FR-20. AC-16, AC-17**.
- [x] **T018** `backend` — `PUT /organization/spending/limits`. Trois montants de 0 au plafond, sinon 422 `limit_above_platform_cap`, et rien ne change. Ligne verrouillée le temps du changement, entrée `spending.limits_updated` avec l'ancienne et la nouvelle valeur ; aucun changement, aucune entrée. **Fichiers** — `app/api/routes/spending.py`, `app/services/spending.py`. **Tests** — `test_spending_limits.py::test_only_owner_and_admin_read_and_change_limits` (rôle × route, refus journalisé) ; `::test_invalid_limit_changes_nothing`, avec les valeurs de Q3 d'une organisation créée par l'API ; `::test_new_organizations_share_the_platform_cap` ; `::test_lowered_cap_applies`. **Inventaires** — `UNSAFE_ROUTES_REVIEWED`, `ROUTES_ADDED_BY_013`, `test_permission_matrix.py`, `SECURITY` (`api/test_spending_limits.py`). **Garde** — `spending:read_own` sur l'écriture ; plafond non contrôlé ; filtre explicite d'organisation retiré. **Dépend de T017. FR-2, FR-3, FR-5, FR-22. AC-1, AC-2, AC-14, AC-19**.
- [x] **T019** `backend` — Limite particulière. `PUT /organization/members/{user_id}/spending-limit`, `null` pour la retirer. Gina ou une personne inconnue : même 404. Un changement de rôle la retire et l'écrit au journal (P4) ; le même rôle redonné ne change rien ; un départ la supprime avec l'adhésion, la dépense reste. **Fichiers** — `app/api/routes/spending.py`, `app/services/{spending,memberships}.py`. **Tests** — `test_spending_limits.py::test_member_limit_applies_to_the_next_message` (relevée, retirée, à 0 $, Eve devenue Invitée, dépense conservée, les autres inchangés) ; `::test_only_owner_and_admin_read_and_change_limits` (cette route) ; `::test_unknown_and_foreign_members_answer_the_same` ; `tests/services/test_memberships.py::test_return_keeps_the_spending_of_the_month`. **Inventaires** — ceux de T018, pour cette route. **Garde** — limite gardée au changement de rôle ; 403 au lieu de 404 pour Gina ; dépense remise à zéro au retour. **Dépend de T018. FR-2, FR-4, FR-22. AC-1, AC-3, AC-19**.

**Fin de phase 4** :

```powershell
.\scripts\check.ps1 -Phase -Tests services,evaluations/test_surface.py,test_spending_schemas.py,test_errors.py,api/test_spending_view.py,api/test_spending_limits.py,api/test_spending_refusals.py,api/test_spending_runs.py,api/test_spending_analyses.py,api/test_members.py,api/test_organizations.py,api/test_invitations.py,api/test_audit.py
```

## Phase 5 — Interface

T020 vient d'abord. T021 et T023 n'ont ensuite aucun fichier commun et peuvent avancer ensemble. T022 suit T021.

- [x] **T020** `frontend` — Client et messages : quatre fonctions d'appel, `formatSpending` (centime supérieur, jamais « 0 $ » pour une dépense non nulle), date de renouvellement, message par limite et conduite à tenir, messages de `limit_above_platform_cap`. **Fichiers** — `src/lib/{api,errors,models}.ts`, `src/test/fixtures.ts`. **Tests** — `api.test.ts` (chemins, `null` envoyé pour retirer) ; `errors.test.ts` (trois limites, modèle gratuit permis ou non, montants de l'accord) ; `models.test.ts` (0, un millionième, centime exact). **Garde** — arrondi au plus proche ; modèle gratuit proposé quand il n'y en a pas. **Dépend de T019. FR-11, FR-17. AC-7, AC-16**.
- [x] **T021** `frontend` [P] — Onglet « Dépenses », dans « Travailler », visible de tous les rôles, au style de la 009. « Ma dépense » : dépensé, réservé, limite, reste, renouvellement, mention de FR-19 ; chargement, erreur, aucune dépense. **Fichiers** — `src/features/spending/{SpendingPanel,MySpending}.tsx`, `src/features/spending/useSpending.ts`, `src/App.tsx`, `src/features/layout/Icon.tsx`. **Tests** — `SpendingPanel.test.tsx` (Membre et Invité : aucun appel à la vue d'ensemble ; mention affichée) ; `App.test.tsx` (onglet pour chaque rôle). **Garde** — vue d'ensemble demandée sans `spending:manage`. **Dépend de T020. FR-17, FR-19. AC-16**.
- [x] **T022** `frontend` — Administration : limites de l'organisation avec le plafond rappelé, tableau par personne et par mois, total, « Personnes parties », limite particulière par personne. Le tableau dit que les arrondis peuvent différer du total. Champ et erreur liés, enregistrement en `role="status"`, tout au clavier. **Fichiers** — `src/features/spending/{SpendingLimits,PeopleSpending,SpendingPanel}.tsx`. **Tests** — `SpendingLimits.test.tsx` (montant refusé par le serveur, rien n'est perdu à l'écran) ; `PeopleSpending.test.tsx` (mois précédent sans limite, limite retirée, ligne des personnes parties) ; `SpendingPanel.test.tsx` (Propriétaire et Admin). **Garde** — limite « 0 » envoyée comme `null`. **Dépend de T021. FR-1, FR-2, FR-4, FR-18, FR-19. AC-3, AC-16**.
- [x] **T023** `frontend` [P] — Refus et mentions dans le chat. Refus en `role="alert"`, la question reste dans le champ. Mentions « Incomplet : limite de dépense atteinte. » et « Réponse coupée : longueur maximale atteinte. », en `role="status"`, sous la réponse. Accord refusé : montants dans `PlanCard`, le plan et ses boutons restent. **Fichiers** — `src/features/chat/{useChat,useAnalysis}.ts`, `src/features/chat/{ChatPanel,ConfiguredConversation,AnalystConversation,PlanCard}.tsx`. **Tests** — `ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx`, `AnalystConversation.test.tsx`, `PlanCard.test.tsx` (accord possible après un refus ; montant disponible absent si la limite n'est pas la sienne), `useAnalysis.test.tsx`. **Garde** — plan retiré par le refus ; texte déjà affiché effacé par la mention. **Dépend de T020. FR-11, FR-12, FR-13, FR-14. AC-7, AC-9, AC-10**.

**Fin de phase 5** — tout le frontend, la sécurité et les tests du contrat :

```powershell
.\scripts\check.ps1 -Phase -Tests test_spending_schemas.py,test_errors.py,api/test_spending_view.py,api/test_spending_limits.py
```

## Phase 6 — Clôture

- [x] **T024** `backend` — Droits et non-révélation, tests complets. **Tests** — `test_spending_rights.py::test_inaccessible_targets_answer_the_same` : agent, base et conversation, d'une autre personne, d'une autre organisation ou inexistants ; même statut, même corps, limite atteinte ou non ; `::test_excluded_drive_document_changes_no_amount` : montants, réserves, refus et envois au modèle comparés avec et sans le document, interdit puis Google muet ; `::test_platform_refusal_says_nothing_of_others` : même réponse quelle que soit l'organisation qui a dépensé. **Fichiers** — corrections éventuelles. **Inventaire** — `SECURITY` (`api/test_spending_rights.py`). **Garde** — budget contrôlé avant l'agent, puis avant la conversation ; taille réservée tirée des passages trouvés ; document exclu compté. **Dépend de T023. FR-20, FR-21. AC-17, AC-18**.
- [x] **T025** `backend` — Journaux et injection, tests complets. Un mot inventé par sorte de texte. **Tests** — `test_spending_logs.py::test_every_fact_is_logged_without_content` : limite changée, limite particulière, dépense, refus, arrêt, page fermée ; tous les journaux au niveau DEBUG et les trois nouvelles tables ; champs exacts de FR-22 ; `test_spending_rights.py::test_obedient_model_changes_nothing` : instructions d'un agent et document hostiles, modèle factice qui obéit, limite, modèle et compte inchangés. **Fichiers** — corrections éventuelles. **Inventaire** — `SECURITY` (`api/test_spending_logs.py`). **Garde** — question ajoutée aux détails d'un refus ; texte d'une exception dans une trace ; nom de l'agent partagé au journal. **Dépend de T024. FR-6, FR-22. AC-19, AC-20**.
- [x] **T026** `backend` — Évaluations. Le monde d'une campagne relève les plafonds et les limites de ses organisations, à tous les niveaux : seul son plafond de 5 $ joue. Le rapport note la longueur réellement appliquée, le minimum entre 16 000 et `LLM_MAX_TOKENS`. Aucune campagne n'est lancée. **Fichiers** — `tests/evaluations/campaign.py`. **Tests** — `tests/evaluations/test_campaign.py::test_quotas_never_stop_a_campaign` ; `tests/evaluations/test_execution.py::test_report_keeps_the_applied_output_limit`. Les rapports déjà versionnés ne changent pas. **Garde** — plafonds de production laissés à une campagne. **Dépend de T025. FR-13**.
- [x] **T027** `docs` — `docs/architecture.md` (routes, flux d'un appel payant, tables, événements, réglages), `docs/conventions.md` (règle « jamais de modèle nu », longueur de 16 000), `docs/backend/{base-de-donnees,modeles,regles,structure,tests,evaluations}.md` (rôle `forge_spending` à créer avant la migration en production, septième fonction `SECURITY DEFINER`), `docs/frontend/{structure,regles}.md`, `backend/CLAUDE.md`. Reporter R1 à R12 dans `plan.md`. **Test** — relecture : chaque route, table, réglage et code d'erreur nouveau est présent dans `architecture.md`. **Dépend de T026. FR-5, FR-19**.
- [x] **T028** `docs` — Clôture : `.\scripts\check.ps1` complet et vert, `pnpm build`. Chaque test nommé ici existe, chaque garde est notée au Journal, chaque critère du tableau ci-dessous a son test. Noter la durée mesurée d'une réservation sous concurrence. **Dépend de T027. AC-1 à AC-20**.

**Fin de phase 6** — `.\scripts\check.ps1` complet (T028), avant `/spec-verify 013`.

## Couverture des critères

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T005, T018, T019 | AC-11 | T015 |
| AC-2 | T001, T005, T018 | AC-12 | T004, T008 |
| AC-3 | T003, T019, T022 | AC-13 | T004 |
| AC-4 | T002, T007, T009, T011, T012, T014, T015, T016 | AC-14 | T003, T018 |
| AC-5 | T002, T007, T008, T013 | AC-15 | T007, T010 |
| AC-6 | T006, T007, T010 | AC-16 | T017, T020, T021, T022 |
| AC-7 | T005, T010, T012, T014, T020, T023 | AC-17 | T001, T017, T024 |
| AC-8 | T004 | AC-18 | T024 |
| AC-9 | T011, T013, T023 | AC-19 | T005, T016, T018, T019, T025 |
| AC-10 | T008, T015, T023 | AC-20 | T025 |

## Journal

Notes d'implémentation, écarts au plan, gardes vues rouges, avec la date.

**T001 (2026-12-23)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : écriture de `person_spending` sans la personne ; `WITH CHECK (true)` sur les réservations ; `SELECT` sur `platform_spending` donné à `forge_app` ; `EXECUTE` laissé à `PUBLIC`.
- La fonction pose d'abord la ligne du mois, la verrouille, puis ajoute : la ligne reste verrouillée même quand elle refuse. T004 s'en sert comme verrou unique.
- `test_isolation.py` : `Access.org_read`, car `person_spending` se lit par organisation et s'écrit par personne.
- `tests/infra/test_dev_environment.py` : listes de rôles mises à jour, non lancé (marque `infra`).

**T002 (2026-12-23)**

- Gardes vues rouges, puis restaurées : appels d'outils oubliés dans la taille ; palier ignoré par la réserve ; 5xx d'Anthropic non facturé.
- `Meter.announce` calcule son estimation partie par partie : sinon le palier de Claude Haiku 5.5 s'appliquait à la somme des parties, et le plan annonçait un prix trop haut.
- `routes/models.py` nomme les deux prix affichés : il recopiait tous les champs de `ModelCost`, donc le palier. Le contrat API ne change pas.

**T003 (2026-12-23)**

- Gardes vues rouges, puis restaurées : plafond ignoré ; limite particulière à 0 prise pour « aucune ».
- La limite d'une personne n'est pas rabaissée au plafond de l'exploitant : le total de l'organisation l'est déjà, donc l'effet est le même.

**T004 (2026-12-23)**

- Gardes vues rouges, puis restaurées : plateforme prise en dernier (interblocage **et** dépassement) ; `settled_at IS NULL` retiré ; mois en UTC ; somme de l'organisation lue avant le verrou.
- Ordre réel de `reserve` : prendre le verrou de la plateforme sans rien compter, lire, contrôler personne puis organisation, ajouter à la plateforme sous son plafond, écrire. Ainsi, rien n'est écrit avant un refus, et la limite nommée est la bonne.
- Même identifiant, montant plus grand que la première fois : compte indisponible, car la réserve ne le couvre pas.
- Les tests de concurrence ne dépendent pas de la vitesse : une troisième transaction tient le verrou jusqu'à ce que toutes attendent.
- `test_first_limit_reached_is_named` ajouté, pour l'ordre des trois limites.

**T005 (2026-12-23)**

- Gardes vues rouges, puis restaurées : `spending:manage` donné au Membre ; `extra="forbid"` retiré, pour les limites puis pour la limite d'une personne.
- `SpendingRefusal` refuse `available_usd` quand la limite n'est pas celle de la personne : la règle est dans le schéma, donc une route ne peut pas l'oublier. L'interface l'écarte aussi.
- Un montant reçu n'a pas de maximum dans le schéma : au-dessus du plafond, la route répondra 422 `limit_above_platform_cap`, avec son explication (T018).
- Un `notice` mal formé est ignoré. Un `error` ne l'est jamais : `spending` vaut alors `null`.
- Clés du journal à écrire en T018 et T019 : `from_organization_limit_micros` / `to_organization_limit_micros` (idem `member`, `guest`), puis `user_id`, `from_limit_micros`, `to_limit_micros`. Libellé de `spending_limit` (T016) déjà prêt.
- `test_permission_matrix.py` ne change pas : ses lignes exigent une route. Elles viennent avec T017 à T019. Inventaires changés à la place : `test_organizations.py`, `test_members.py`, `test_conversations.py`, `test_rag_agent.py`, `AuditLogPanel.test.tsx`, `fixtures.ts`.
- `docs/architecture.md` décrit déjà les nouveaux événements et `spending`. T027 garde le reste.
- Inventaire oublié en T001, trouvé ici : `test_analyst_logs.py` lit toutes les tables, et aucun rôle de connexion ne lit `platform_spending`. `read_every_context` (`tests/conftest.py`) la lit par son propriétaire, `forge_owner`. La lecture reste donc complète quand la table aura des lignes.

**T006 (2026-12-23)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : prix non exigé par la liste ; prix non exigé par `decide`.
- `openai:gpt-test` a un prix ; le cas « sans prix » passe à `openai:gpt-unpriced-test`, dans tous les inventaires cités.
- L'écran d'administration des modèles montre toujours un modèle sans prix ; il ne peut servir ni par défaut, ni dans une conversation, ni à un agent.
- `ComputedModel` (`tests/evaluations/capture.py`) ne redéfinit plus `_stream` : le flux de `FakeModels` garde désormais les outils et l'usage.

**T007 (2026-12-23)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : appel avant la réserve ; usage du dernier morceau seul ; compte absent toléré ; `finally` sans protection ; marque « réponse » envoyée au fournisseur, avec et sans flux.
- **Défaut trouvé par le test d'annulation** : `ainvoke` lance chaque appel dans une tâche à part, et l'annulation d'une requête la frappe à répétition. Le bouclier d'anyio seul ne la couvre pas, et le compte n'était jamais réglé. Le règlement a maintenant sa propre tâche. Cette variante (« anyio seul ») est aussi vue rouge.
- Un usage ne compte que si le fournisseur a dit pourquoi sa réponse s'arrête (`told_its_end`). Sinon toute la réserve reste comptée.
- Un nouvel essai garde la même réserve : un essai refusé et non facturé ne coûte rien. À l'abandon, l'erreur est marquée non réessayable, pour que LangChain ne recommence pas.
- Réglages d'un appel : liste fermée (`tools`, `tool_choice`, `parallel_tool_calls`, `strict`). Un autre pourrait changer le prix : autre modèle, sortie plus longue, entrée non mesurée.
- Le constructeur refuse un modèle payant sans prix, sans compte, ou dont le client cacherait plusieurs requêtes dans un appel.
- **Limite connue** : une panne de transport qui n'est pas une `ModelError` peut encore être rejouée trois fois par le résumé automatique. Chaque essai réserve et compte : trop, jamais trop peu.
- Écart à la méthode : le code a été écrit avant ses tests. Seuls les tests visés par les gardes, et celui de l'annulation, ont été vus rouges.

**T008 (2026-12-23)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : enveloppe utilisée deux fois ; appel payé par l'enveloppe aussi réservé ; reste rendu deux fois ; connexion gardée pendant l'appel.
- Le compte prépayé ne reçoit ni moteur ni connexion : il ne peut pas réserver en base. Seul `close` écrit, dans la transaction qu'on lui donne.
- `Opening.answer` dit quel appel l'enveloppe paie : la réponse (`rag`), ou le premier appel (`assistant`, préparation de l'Analyste). Elle est retirée avant toute attente, donc deux appels simultanés ne la partagent jamais.
- Un règlement qui échoue ne lève rien : la réponse est là. Tout reste compté, et `spending_not_settled` est journalisé avec des identifiants seulement. `spent_micros` suit la même règle, pour que le journal dise la même chose que le compte (T016).

**T009 (2026-12-23)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : graphe gardé avec le compte d'une autre personne ; modèle nu donné à l'Analyste, par le registre puis par `analysis_runs.py`.
- `test_every_agent_receives_a_metered_model` ajouté : tout agent de `AGENTS`, présent ou futur, reçoit un `MeteredModel`, et un modèle payant sans compte ne lui parvient pas.
- `AgentSpec.max_output_tokens` devient obligatoire : un nouvel agent ne peut pas l'oublier. `AgentSpec.retries` vaut 0 pour l'Analyste.
- `run_account` (`app/api/events.py`) ouvre le compte de la personne qui demande, pour les quatre appelants.
- L'Analyste paie appel par appel jusqu'à T015, analyse comprise.
- `FakeToolModel.bind_tools` rend une liaison ; `test_rag_graph.py` écarte le modèle payant sans prix.
- `tests/test_drive_live_scenario.py` passe : `truncate_all` vide aussi `platform_spending`.
- Documentation corrigée là où elle devenait fausse : `architecture.md`, `docs/backend/{modeles,structure,tests}.md`. T027 garde le reste.

**Fin de phase 2 (2026-12-23)**

- `check.ps1` complet vert : 4 507 tests backend (54 sautés), 722 frontend.
- `test_configured_agent_guests.py::test_guest_reader_is_refused_everywhere_else` avait échoué une fois, puis réussi trois fois. Il comparait des lignes lues sans `ORDER BY` ; elles sont maintenant triées avant la comparaison. Cause probable, non prouvée.

**T010 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : réserve faite avant la création, dans une autre transaction ; budget contrôlé avant la conversation ; montant ajouté au refus ; compte indisponible toléré.
- `whatever_happens` passe de `metered.py` à `app/core/aio.py`, pour servir aussi aux fins de réponse. **`app/core/` change : la phase 3 finit par un `check.ps1` complet.**
- `_Response` devient `RunStream` (`api/events.py`). `paying(account)` rend l'enveloppe à la fin d'un `invoke` ou d'un flux.
- Compte indisponible avant le flux : 500 `agent_error`, écrit sur `forge.agents`, sans entrée au journal d'usage.
- `free_model_available` se calcule quand le modèle est décidé, et sert aussi à un arrêt en route.
- Tests ajoutés : `test_free_model_is_offered_only_if_permitted`, `test_free_model_must_suit_the_agent`, `test_rights_come_before_the_budget`, `test_stream_that_never_starts_gives_its_opening_back`, `test_conversation_that_cannot_be_created_counts_nothing`.

**T011 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : reformulation payée par l'enveloppe ; taille mesurée avant l'échappement ; appel compté au propriétaire de l'agent.
- 32 Ko valent 32 000 octets, et 16 Ko (T012) 16 000. `within_room` et `answer_bytes` sont dans `rag/prompts.py`, à côté de ce qu'ils mesurent. `context.py` ne change pas ; les empreintes du prompt non plus.

**T012 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : historique oublié dans la taille ; conversation gardée après un refus.
- Consignes et outils d'`assistant` mesurés à 11 065 octets chez les trois fournisseurs, pour 16 000 réservés.

**T013 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : refus rendu comme `agent_error`, en flux puis par `invoke` ; usage partiel d'une page fermée pris pour le coût. Deux gardes ajoutées : exécution menée dans la tâche de la réponse ; connexion du checkpointer fermée pendant une écriture.
- **Défaut ancien trouvé et corrigé** : quand la page se fermait, anyio répétait l'annulation, LangGraph renonçait avant d'arrêter l'appel au modèle, et cet appel continuait seul, payé. `RunStream` mène l'exécution dans sa propre tâche, annulée une seule fois. L'Analyste en profite aussi.
- **Défaut révélé par cette correction** : LangGraph n'attend pas la dernière écriture d'une exécution coupée. Fermer la connexion à ce moment arrêtait la boucle d'événements sous Windows (WinError 10038), donc le serveur. `conversation_checkpointer` ferme maintenant sous le verrou du checkpointer (`test_connection_closes_after_the_write_going_on`).
- `invoke` retrouve le texte de ce message seulement, par l'identifiant donné au message envoyé : jamais celui d'un message précédent.
- Tests ajoutés : `test_account_lost_on_the_way_is_an_error`, `test_answer_cut_by_its_length_says_so`.
- Laissé à T016 : raison de l'arrêt, limite et coût au journal d'usage. `account.spent_micros` se lit après `account.close()`.

**T014 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : refus transformé en échec du modèle, donc rejoué ; plan précédent abandonné malgré le refus.
- `first_call_bytes` (`analyst/prompts.py`) mesure le premier appel, outil compris ; un test compare cette taille à l'appel réel chez trois fournisseurs. `analyst/graph.py` ne change pas.
- Le refus en route porte le vrai `free_model_available`.

**T015 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : `available_usd` donné pour l'organisation ; réserve faite dans une autre transaction ; reste non rendu à l'arrêt ; appels comptés deux fois. Une garde ajoutée : résultat perdu quand le reste ne peut pas être rendu.
- `needed_usd` est ce qu'il reste à réserver (maximum du plan moins la préparation), pas le maximum affiché dans le plan : le refus arrive donc exactement quand `available_usd` est plus petit.
- Si le règlement échoue à la fin, le résultat est gardé, toute la réserve reste comptée, et le journal le dit.
- Tests ajoutés : `test_rest_is_given_back_whatever_the_end`, `test_account_lost_at_the_approval_starts_nothing`, `test_result_is_kept_when_the_rest_cannot_be_given_back`.
- Limite connue : si un fournisseur coupe son flux après avoir donné un usage partiel, le compte garde tout l'appel et `Meter` seulement cet usage. Le compte prépayé peut alors s'épuiser avant `Meter`, et l'analyse finit en `agent_error`.

**T016 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : coût recalculé à partir des tokens ; limite atteinte absente du refus.
- `model_calls` d'`assistant` compte les appels terminés, sous-agents compris, comme pour `rag`. Une page fermée pendant le premier appel donne donc 0 appel et un coût.
- L'entrée écrite à la place d'un serveur arrêté porte le coût de la réserve laissée (`services/analyses.py`).
- Un refus ne porte pas `cost_micros`. Un flux jamais commencé n'écrit aucune entrée pour `rag`, `assistant` et les agents configurés : il ne coûte rien. À confirmer face à FR-22 (« chaque message ») et AC-19 (« interrompu »).
- Deux inventaires exacts non prévus par la tâche complétés aussi : `test_agents_errors.py` et `test_model_errors.py`.
- `SECURITY` : `api/test_spending_analyses.py`, qui vérifie qu'aucun montant de l'organisation ni de la plateforme ne sort.

**Fin de phase 3 (2026-12-24)**

- `check.ps1` complet : 4 618 tests backend verts (54 sautés), 722 frontend ; un échec, `test_rerank_service.py::test_service_rejects_another_model_revision`, hors de cette spec. Ce test laissait 1 s au service, sur un PC saturé (0,4 Gio libre). Délai porté à 10 s là où la durée n'est pas le sujet, garde revue rouge, fichier relancé trois fois vert. Le code de l'application n'a pas changé depuis : la série entière n'a pas été relancée, elle le sera en phase 6.
- Flux jamais commencé, sans entrée au journal d'usage : gardé ainsi, aucun modèle n'est appelé et rien n'est dépensé. À relire en revue face à FR-22.

**T017 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : filtre de la personne retiré de `/me` ; total de l'organisation donné par `/me` ; vue d'ensemble ouverte avec `spending:read_own`. Deux gardes ajoutées : réserve expirée montrée comme réservée ; plafond ignoré dans la limite montrée.
- « Ma dépense » montre la plus basse des deux valeurs : la limite de la personne ou le plafond par organisation de l'exploitant. FR-17 n'interdit que la dépense des autres et de l'organisation, et FR-20 que le plafond de la plateforme : aucun des deux n'est contredit. Le plafond de la plateforme et la limite de l'organisation ne sont jamais montrés à la personne, même s'ils sont plus bas (`test_lowest_of_my_limit_and_the_cap_is_shown`).
- Dépensé et réservé se lisent dans une seule requête, pour qu'un appel qui se termine entre deux lectures ne compte ni deux fois ni pas du tout.
- La vue d'ensemble liste tous les membres actuels pour les deux mois, même sans dépense. `limits` rend les valeurs enregistrées ; la limite de chaque personne, celle qui s'applique.
- Inventaire oublié par la tâche : `OPEN_TO_GUESTS` (`test_configured_agent_guests.py`), qui reçoit `get_my_spending`.

**T018 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : `spending:read_own` sur l'écriture ; plafond non contrôlé ; filtre explicite d'organisation retiré.
- Le RLS cache l'absence du filtre explicite : `test_limits_filter_the_organization_explicitly` demande Globex dans le contexte d'Acme. Il voit la première requête de chaque fonction, pas les suivantes.
- La ligne est verrouillée sans sa clé (`FOR NO KEY UPDATE`) : aucune réservation n'attend un changement de limites.
- Plafond baissé sous une limite enregistrée : les trois montants partent ensemble, donc il faut aussi baisser celle-là pour changer une autre limite. À expliquer à l'écran (T020, T022).

**T019 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : limite gardée au changement de rôle ; 403 au lieu de 404 ; dépense remise à zéro au retour. Deux gardes ajoutées : filtre explicite d'organisation retiré ; entrée écrite sans changement.
- `set_spending_limit` est dans `services/memberships.py`, avec le verrou et le 404 des membres ; `spending.py` garde le contrôle du plafond.
- Une personne inconnue répond 404 même au-dessus du plafond. Un corps mal formé répond 422 pour tous, avant de chercher la personne.
- `test_cross_org_ids.py` reçoit aussi cette route.

**Fin de phase 4 (2026-12-24)**

- `check.ps1 -Phase` vert, avec `api/test_configured_agents.py` et `api/test_kb_members.py` en plus de la liste : 2 096 tests backend, 722 frontend, 6 minutes de tests backend. Socle non touché.

**T020 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : arrondi au plus proche ; modèle gratuit proposé quand il n'y en a pas.
- `formatMaxCost` devient `formatSpending`. `formatRemaining` s'ajoute : ce qui reste s'arrondit au centime inférieur, sinon l'écran promettrait plus que le serveur n'accepte.
- Accord refusé : le message dit « peut encore coûter », car `needed_usd` ne compte plus la préparation. Il peut donc être un peu plus bas que le maximum du plan.

**T021 (2026-12-24)**

- Garde vue rouge, puis restaurée (empreinte vérifiée) : vue d'ensemble demandée sans `spending:manage`.
- « Mis de côté » plutôt que « réservé », avec une phrase qui l'explique.

**T022 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : limite « 0 » envoyée comme `null`. Deux gardes ajoutées : montants saisis perdus après un refus ; plafond non relu après un refus.
- Plafond baissé sous une limite enregistrée : le champ le dit dès l'ouverture. Après un refus, le plafond est relu et chaque champ trop haut est désigné.
- La ligne « Personnes parties » n'apparaît que si son montant dépasse 0. La limite du total est la plus basse des deux : limite de l'organisation ou plafond.
- Fichiers ajoutés : `AmountField.tsx`, `amount.ts`, `Loaded.tsx`.

**T023 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : plan retiré par le refus ; texte déjà affiché effacé par la mention. Deux gardes ajoutées : plan précédent abandonné par une demande refusée ; question perdue après un refus.
- Refus avant le flux : rien n'est créé sur le serveur, donc l'échange quitte le fil et la question revient dans le champ. Ce qui a été tapé entre-temps est gardé à la suite. Les autres refus se comportent comme avant.
- Analyste : le plan qui attend n'est « remplacé » qu'au premier événement de la demande suivante. Si une limite la refuse, il sert encore, avec les documents déjà décochés.
- Réponse des documents coupée et sans texte : la mention seule, jamais « Je ne trouve pas cette information ».
- Fichiers touchés en plus : `ConversationLayout.tsx`, `ConversationFrame.tsx`, `useFollowEnd.ts`, `refusal.ts` (nouveau).

**Fin de phase 5 (2026-12-24)**

- `pnpm lint`, `pnpm typecheck` et `pnpm build` verts ; `pnpm test` : 771 tests, 46 fichiers.
- Écrans regardés avec des données fictives, au bureau et au téléphone, en clair et en sombre. Défaut corrigé : la colonne « Limite » n'était pas alignée avec le total.
- `check.ps1 -Phase` vert : 1 563 tests backend (sécurité et contrat), 771 frontend, 6 minutes de tests backend. Socle non touché.

**T024 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : budget contrôlé avant l'agent ; avant la conversation ; taille réservée tirée des passages trouvés ; document exclu compté. Trois gardes ajoutées : budget contrôlé avant le plan à approuver ; document exclu compté sans être donné au modèle ; refus de la plateforme qui dépend de qui a dépensé.
- Aucun défaut trouvé dans l'application.

**T025 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : question ajoutée aux détails d'un refus, dans un champ de plus puis dans un champ existant ; texte d'une exception dans une trace ; nom de l'agent partagé au journal. Garde ajoutée : modèle obéissant dont les appels ne comptent plus.
- Les aides de `test_analyst_logs.py` prennent la liste des mots en paramètre, pour servir aux deux fichiers.
- Le journal couvre aussi un compte illisible (rien n'est appelé, aucune entrée au journal d'usage), un règlement impossible et un appel plus cher que sa réserve.
- Aucun défaut trouvé dans l'application.

**T026 (2026-12-24)**

- Gardes vues rouges, puis restaurées (empreinte vérifiée) : plafonds de production laissés à une campagne. Trois gardes ajoutées : limites des organisations non relevées ; réglage noté à la place de la longueur appliquée ; longueur de `rag` notée seule.
- Écart : `tests/evaluations/chain.py` change aussi. Les deux plafonds rejoignent `ISOLATION_OVERRIDES`, la liste fermée de ce qu'une campagne change aux réglages de `.env`. Les limites sont relevées dans `level1_personas`, commun à tous les niveaux.
- Le libellé du rapport reste `LLM_MAX_TOKENS` : les rapports versionnés ne changent pas. Une nouvelle campagne y note 16 000 et les anciennes 64 000 : leur comparaison signale cette différence.
- Aucune campagne lancée aux niveaux 2 et 3. Le test monte l'assemblage de ces niveaux sur `forge_test`, avec des modèles factices.

**T027 (2026-12-24)**

- Routes, tables, réglages, actions d'audit, événements et codes d'erreur cherchés un par un dans `architecture.md` : tous présents. R1 à R12 reportés dans `plan.md`.
- Deux passages devenus faux corrigés dans `modeles.md` : erreurs non facturées (toute erreur 4xx, plus seulement 429) et modèle sans prix (refusé pour tous les agents, plus seulement l'Analyste). `README.md` cite le nouveau rôle.

**T028 (2026-12-24)**

- `check.ps1` complet vert : 4 690 tests backend (2 457 + 786 + 1 447 ; 54 sautés), 771 frontend, 23 minutes de tests backend. `pnpm build` vert. `test_rerank_service.py`, corrigé en phase 3, est passé dans cette série.
- Les 87 tests et fichiers de tests nommés ici existent.
- Durée d'une réservation, 100 à chaque fois, trois personnes de deux organisations, poste chargé (0,5 Gio libre) : une à la fois, 18 ms en médiane et 31 ms au plus ; cinq à la fois, 51 ms et 144 ms ; dix à la fois, 190 ms et 379 ms. L'attente maximale permise est de 5 s. Mesure par un test temporaire, non gardé.
- C'est plus que les « quelques millisecondes » supposées au plan, attente du verrou et connexion comprises. Sans effet visible à côté de la durée d'une réponse ; à mesurer de nouveau sur la machine de production.

**Corrections de la revue, interface et documentation (2026-12-24)**

- **Problème 1** : le conseil d'un refus dépend de `spending:manage`, jamais d'un rôle. Avec elle : « Vous pouvez changer cette limite dans l'onglet « Dépenses ». », ou « Contactez l'exploitant de la plateforme. » pour la limite de la plateforme. Sans elle, ou si elle est inconnue : textes inchangés. Garde vue rouge, puis restaurée : permission ignorée.
- **Problème 7** : « Chargement… » en `role="status"` ; durées mesurées dans l'ADR-0015 et `plan.md`.
- Limite restante : si la limite de l'organisation est déjà au plafond de l'exploitant, l'écran propose de la changer, mais une hausse est refusée ; l'onglet « Dépenses » l'explique.

**Corrections de la revue, backend (2026-12-24)**

- **Problèmes 2 et 4** : l'entrée `agent.run` d'un flux s'écrit à un seul endroit, la fin de `RunStream`, et plus dans le `finally` du générateur. Un flux jamais commencé laisse donc une entrée `interrupted` à 0, avec les mêmes champs, et jamais deux. L'Analyste le faisait déjà. Le même test prouve la fermeture du compte dans `_record_run`.
- **Problème 3** : `AgentSpec.parallel_calls`, vrai pour `assistant` seulement. Après un premier refus, le compte n'accepte plus aucun appel et ne dit le refus que lorsque plus aucun appel n'est en route. Un appel refusé n'est pas « en route », donc deux refus ne s'attendent jamais. Une page fermée annule l'attente.
- **Défaut trouvé par ce test** : LangGraph peut couper l'écriture d'un second sous-agent, ce qui ferme la connexion du checkpointer ; `invoke` répondait alors 500 au lieu du texte déjà écrit. Il le relit maintenant sur une autre connexion.
- **Problème 5** : pendant l'analyse, `Meter` lit la dépense dans le compte prépayé au lieu de la recalculer. Il s'arrête donc toujours le premier, en gardant de quoi rédiger. `agent_error` vu de bout en bout avant la correction.
- **Problème 6** : l'écriture d'une réserve va à son terme même si la page se ferme, puis la réserve est rendue. Même protection pour une enveloppe trop petite.
- Gardes vues rouges, puis restaurées (empreinte vérifiée) : compte non fermé dans `_record_run` ; fin du flux qui ne ferme que le compte ; `assistant` sans `parallel_calls` ; appel accepté après un refus ; refus dit sans attendre ; `Meter` sans le compte ; réserve non protégée ; réserve non rendue ; enveloppe rendue sans protection.
- Limites restantes : le travail du second sous-agent est payé à son coût réel, mais son résultat peut être perdu à l'arrêt. Pendant la préparation d'un plan, `Meter` peut encore compter moins que le compte après une coupure : le plan annonce alors un maximum un peu trop bas. Une annulation pendant l'enregistrement de l'enveloppe d'ouverture, dans la transaction de la requête, n'est pas couverte.

**Clôture (2026-12-24)**

- Revue APPROUVÉE, ses 7 problèmes mineurs corrigés. `check.ps1` complet vert sur le code fusionné : 4 702 tests backend (2 460 + 786 + 1 456 ; 54 sautés), 777 frontend, 22 minutes de tests backend. `pnpm build` vert.
