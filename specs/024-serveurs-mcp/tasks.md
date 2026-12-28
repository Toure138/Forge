# Tâches : spec 024 — Outils de serveurs MCP choisis par l'administrateur, dans l'assistant de la Discussion

**État** : 27 tâches faites. 27 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0020](../../docs/adr/0020-outils-de-serveurs-mcp-dans-l-assistant.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Huit, toutes de sécurité.
- **Interdits** : une connexion à un serveur hors de `app/tool_servers/` ; une connexion par le nom au lieu de l'adresse vérifiée ; une redirection suivie ; un appel au serveur pendant une transaction ; un paramètre, une réponse d'outil, un message, l'adresse entière d'un serveur ou son secret dans un journal, une erreur ou une table (le checkpointer de la conversation excepté) ; le secret dans une réponse ; un outil externe donné à un sous-agent ; un appel d'action sans le clic de la personne ; un appel rejoué ; `dangerouslySetInnerHTML`. Aucun test `live` sans accord de l'utilisateur ; l'agent ne modifie jamais `.env` ni `MCP_ALLOWED_HOSTS`.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_permission_matrix.py`, `test_route_protection.py` et `evaluations/test_surface.py` parmi ses tests.
- **Faux serveur** : `tests/fakes/mcp_server.py` et fausse résolution `tests/fakes/resolver.py` (T007) ; aucun test ne joint internet.
- **Branche** : `feat/024-serveurs-mcp`, partie de `feat/023-lire-ses-courriels` terminée.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0020_tool_servers` et tables.
  - **Contenu** — `tool_servers` (RLS forcé d'organisation ; `forge_app` SELECT, INSERT, DELETE, UPDATE sur `name, url, host, level, secret_ciphertext, updated_at` ; `UNIQUE (organization_id, id)` ; CHECK `level`) ; `tool_server_tools` (RLS forcé d'organisation, `forge_app` SELECT/INSERT/UPDATE/DELETE, clé composite CASCADE, CHECK `kind`, `unusable_reason`, et `NOT open OR (unusable_reason IS NULL AND present AND approved_fingerprint = fingerprint)`) ; `tool_confirmations` (RLS forcé **personnel**, `forge_app` SELECT, INSERT, UPDATE `status, decided_at` ; clés vers `conversations` CASCADE et vers `tool_servers` SET NULL ; CHECK `status` ; index unique partiel d'une attente par conversation) ; `conversations.tool_server_id` (SET NULL), `had_tool_server`, CHECK de P7 ; CHECK `ck_audit_events_target_type` étendu à `tool_server`. Rien pour `forge_worker`, `forge_expiry`, `forge_dispatcher`, `forge_spending`. Descente : tout retiré.
  - **Tests** — `tests/db/test_isolation.py` (les trois tables : Globex ne voit ni n'écrit rien d'Acme, même sans filtre ; `tool_confirmations` : Alice ne voit pas celles de Carole) ; `test_db_roles.py` (droits de chaque rôle sur chaque table et colonne) ; `tests/db/test_migrations.py::test_0020_downgrade_and_upgrade`.
  - **Fichiers** — `migrations/versions/0020_tool_servers.py`, `app/db/tables.py`.
  - **FR-2, FR-8, FR-11, FR-20, FR-28, FR-29. AC-11, AC-15.**
- [x] **T002** `backend` — Permission `tool_servers:manage` ; réglage `MCP_ALLOWED_HOSTS` ; disponibilité.
  - **Tests** — `test_permission_matrix.py`, `test_authz.py` (Propriétaire et Admin seulement ; Membre et Invité sans) ; `tests/test_config.py::test_mcp_allowed_hosts` (vide par défaut ; adresse IP, port, joker, point final, majuscules : refusés sans la valeur ; `tool_servers_available()` faux sans liste ou sans clé).
  - **Fichiers** — `app/core/authz.py`, `schemas/common.py`, `app/core/config.py`, `.env.example` (ligne commentée et son explication).
  - **FR-1, FR-27. AC-1, AC-4.**
- [x] **T003** `backend` — Le contrat de l'administration, des deux côtés.
  - **Tests** — `tests/test_tool_server_schemas.py` (niveau obligatoire ; nom de 81 caractères, champ en trop, secret avec espace ou retour à la ligne : 422 ; `secret_set` jamais le secret ; `ToolSetting` sans empreinte refusé ; `ToolServerChoice` sans `url`) ; `test_model_schemas.py` (actions et cible d'audit) ; `lib/api.test.ts` « serveurs : administration, choix » ; `lib/errors.test.ts` ; `auditFormat.test.ts`.
  - **Fichiers** — `schemas/tool_servers.py`, `schemas/audit.py`, `lib/api.ts`, `lib/errors.ts`, `features/audit/auditFormat.ts`.
  - **Attentes changées, acceptées** — `AuditLogPanel.test.tsx` (libellés).
  - **FR-2, FR-3, FR-4, FR-5, FR-8, FR-31. AC-2, AC-3.**
- [x] **T004** `backend` — Le contrat de la Discussion, des deux côtés.
  - **Tests** — `tests/test_tool_server_schemas.py::test_run_and_events` (`RunRequest.tool_server_id` ; `ConfirmationDecision` fermé ; événements `external_call`, `confirmation`, `notice` `external_tools_unavailable` ; `RunResult` `awaiting_confirmation`, `RunMode` `confirmation`, issues d'appel fermées) ; `lib/api.test.ts` « confirmation » ; `lib/sse.test.ts` « appel externe, confirmation ».
  - **Fichiers** — `schemas/agents.py`, `app/services/model_gateway.py` (types), `lib/api.ts`, `lib/sse.ts`, `lib/errors.ts`.
  - **FR-11, FR-18, FR-19, FR-30, FR-32. AC-7, AC-10, AC-16.**
- [x] **T005** `docs` — ADR-0020 accepté (écrit avec le plan) ; `architecture.md` (flux, tables, routes, protocole SSE, feuille de route) ; `conventions.md` (règle des serveurs externes) ; ADR-0002 (amendements de D12 et de D13 point 4, note au sixième amendement) ; `docs/backend/outils-externes.md` (nouveau : réseau, client, empreinte, confirmation) ; `docs/backend/regles.md` ; `docs/commandes.md` (`MCP_ALLOWED_HOSTS`, action de l'exploitant) ; `backend/CLAUDE.md` (puce « Serveurs externes » : seul `app/tool_servers/` les joint, adresses vérifiées, aucun outil externe hors de l'assistant).
  - **Preuve** — relecture ; pas de test.

**Fin de phase 1** — commit et push.

## Phase 2 — Le réseau et le protocole

- [x] **T006** `backend` — Vérifier les adresses, puis se connecter à l'adresse vérifiée.
  - **Tests** — (S) `tests/services/test_tool_server_network.py` : `check_url` (HTTP, hôte absent de la liste, identifiant dans l'adresse, port, adresse IP littérale, point final) ; boucle locale, 10/8, 172.16/12, 192.168/16, 169.254.169.254, 100.64/10, 0.0.0.0, `::1`, `fe80::`, `fc00::/7`, `::ffff:127.0.0.1`, 6to4 et NAT64 vers 10.0.0.1, Teredo, multidiffusion : refusés, sans requête au transport interne ; une publique et une privée : refusé ; une publique : requête vers l'adresse, `Host` et `sni_hostname` = nom, contexte TLS vérifié ; résolution changée entre deux requêtes de la session : toujours la première adresse, une seule résolution ; 302 non suivi ; mandataire de l'environnement ignoré ; cookie reçu jamais renvoyé ; `tests/test_no_network.py` (seul `app/tool_servers/` construit ce client).
  - **Fichiers** — `app/tool_servers/network.py`, `app/tool_servers/limits.py`.
  - **Gardes** — `any` au lieu de `all` sur les adresses ; connexion par le nom au lieu de l'adresse vérifiée.
  - **FR-3, FR-6, FR-9. AC-5.**
- [x] **T007** `backend` — Le faux serveur, la fausse résolution et le client MCP minimal.
  - **Tests** — `tests/fakes/test_fake_mcp_server.py` (JSON et flux SSE, pannes, lenteur, taille, redirection, demandes du serveur, changement d'outil, requêtes enregistrées) ; `tests/services/test_mcp_client.py` : poignée de main (versions acceptées, `incompatible` sinon), `Mcp-Session-Id` repris, pages de `tools/list` coupées à 100, `tools/call`, réponse en flux trouvée par son identifiant, demandes du serveur ignorées et jamais satisfaites, 2 Mio, délais 10 s et 30 s (réduits), 401 `unauthorized`, aucun nouvel essai, en-têtes fermés.
  - **Fichiers** — `app/tool_servers/client.py`, `tests/fakes/mcp_server.py`, `tests/fakes/resolver.py`.
  - **FR-4, FR-7, FR-10, FR-21, FR-22. AC-12.**
- [x] **T008** `backend` — Outils utilisables, empreinte ; réponse réduite à son texte.
  - **Tests** — `tests/test_tool_catalog.py` (description de 1 001 caractères, paramètres de 4 001, nom invalide, nom de 61 caractères, nom d'un outil de Forge, doublon, `$ref` : « non utilisables » avec leur raison ; indice de lecture seule gardé sans effet ; empreinte stable et sensible au nom, à la description et aux paramètres seulement ; `FORGE_TOOL_NAMES` couvre le graphe de l'assistant) ; (S) `tests/test_tool_results.py` (texte gardé ; image, son, ressource, lien écartés avec la mention ; 25 000 caractères coupés à 20 000 avec la mention ; `isError` ; texte qui ferme sa balise échappé ; rien chargé).
  - **Fichiers** — `app/tool_servers/catalog.py`, `app/tool_servers/results.py`.
  - **FR-4, FR-15, FR-17, FR-24, FR-25. AC-3, AC-13, AC-14.**
- [x] **T009** `backend` — Le secret chiffré.
  - **Tests** — (S) `tests/test_tool_server_secret.py` (chiffré illisible ; chiffré copié sur un autre serveur ou une autre organisation : refusé ; clé absente : indisponible ; représentation sans clé ni secret).
  - **Fichiers** — `app/tool_servers/secrets.py`.
  - **FR-8. AC-6.**

**Fin de phase 2** — commit et push.

## Phase 3 — Administration

- [x] **T010** `backend` — Le service de la liste de l'organisation.
  - **Tests** — `tests/services/test_tool_servers.py` : `::test_read_tools_none_open` (aucun ouvert, « action » proposé, outils non utilisables montrés) ; `::test_eleventh_server_refused` ; `::test_twenty_first_tool_refused` ; `::test_open_needs_seen_fingerprint` (409 `tool_changed`) ; `::test_address_change_clears_secret_and_closes` ; `::test_changed_marked_once_then_reopened` (deux versions gardées, audit une fois par changement) ; `::test_read_failure_creates_nothing` ; audit avant et après de chaque changement.
  - **Fichiers** — `app/services/tool_servers.py`.
  - **FR-2, FR-4, FR-5, FR-8, FR-16, FR-31. AC-2, AC-3, AC-14, AC-17.**
- [x] **T011** `backend` — Les routes d'administration.
  - **Tests** — (S) `tests/api/test_tool_server_admin.py` : `::test_unavailable_without_platform_list` ; `::test_add_refusals_then_created` (HTTP, hôte absent, identifiant dans l'adresse, sans niveau, onzième : rien de créé ; adresse correcte : créé, audit) ; `::test_each_role` (ajouter, modifier, supprimer, secret, relire, ouvrir : Propriétaire et Admin oui, Membre et Invité 403 journalisé) ; secret jamais dans une réponse ; inventaires de routes.
  - **Fichiers** — `app/api/routes/tool_servers.py`, `app/main.py` (routeur, `app.state.tool_servers` : résolution, transport interne, limites).
  - **FR-1 à FR-5, FR-8, FR-27, FR-31. AC-1, AC-2, AC-4.**
- [x] **T012** `backend` — Les serveurs proposés dans la Discussion et leurs modèles.
  - **Tests** — `tests/api/test_tool_server_choices.py` : `::test_choices` (hôte permis, au moins un outil ouvert, outils et classements, ni adresse ni secret) ; `::test_guest_sees_none` (403 journalisé) ; `::test_models_for_confidential` (seuls les modèles permis pour le confidentiel et capables d'appeler des outils ; Globex : 404).
  - **Fichiers** — `app/api/routes/tool_servers.py`, `app/api/routes/agents.py` (`list_agent_models`).
  - **FR-11, FR-12, FR-13, FR-27. AC-4, AC-7, AC-8.**

**Fin de phase 3** — commit et push.

## Phase 4 — L'assistant et ses outils externes

- [x] **T013** `agent` — Les outils du serveur dans l'assistant.
  - **Tests** — (S) `tests/agents/test_assistant_external_tools.py` : seuls les outils ouverts, présents et d'empreinte identique sont donnés, nommés `ext_<nom>`, description délimitée et échappée ; changé, nouveau, disparu, au nom d'un outil de Forge : absents ; `researcher` et `general-purpose` sans outil externe ; aucun outil de Forge ne lit une base, un fichier Drive, un courriel ou un résultat ; consignes ajoutées seulement avec un serveur ; sans serveur, graphe inchangé ; `tests/agents/test_assistant_size.py` (taille réservée).
  - **Fichiers** — `app/agents/assistant/external.py` (`ExternalTools`, `ExternalToolsMiddleware`), `agents/assistant/graph.py`, `agents/assistant/prompts.py`, `app/agents/registry.py`.
  - **FR-14, FR-15, FR-17, FR-25. AC-9, AC-14.**
- [x] **T014** `agent` — Les appels : contrôles, pause, issues.
  - **Tests** — `tests/agents/test_external_calls.py` : lecture appelée sans pause ; action : pause avec le contenu à montrer, rien envoyé ; reprise « approve » avec le bon `tool_call_id` : un envoi, paramètres identiques ; autre `tool_call_id` ou « refuse » : rien ; second appel d'action du même message : message fixe ; panne, 31 s, 3 Mio, réponse illisible : message fixe, aucun rejeu ; 10 001 caractères : ni envoyé ni montré ; 11 lectures : 10 envoyées, compte continué après une reprise ; issues fermées relevées.
  - **Fichiers** — `app/agents/assistant/external.py`.
  - **FR-18, FR-19, FR-21, FR-22, FR-23, FR-24. AC-10, AC-12.**
- [x] **T015** `backend` — Une conversation avec un serveur.
  - **Tests** — `tests/api/test_tool_server_conversations.py` : `::test_read_call_shown_and_delimited` (`metadata.tool_server`, `external_call` avec les paramètres, réponse délimitée chez le modèle factice) ; `::test_server_fixed` (409 `conversation_tool_server_fixed`) ; `::test_confidential_level` (aucun modèle permis : refus sans appel ; niveau relevé en cours : 409, aucun autre modèle) ; `::test_no_forge_document` (bases avec un serveur, serveur pour `rag` ou un agent configuré, `invoke` : refusés) ; `::test_host_removed_by_operator` (message sans outil externe, avis) ; `::test_stop_during_call` (aucun autre appel) ; `::test_pause_becomes_confirmation` (ligne `pending`, événement `confirmation`, compte fermé) ; liste relue à chaque message, outil changé marqué.
  - **Fichiers** — `app/api/routes/agents.py` (`_ask`, `_prepare`, `stream`, `invoke`), `app/services/tool_confirmations.py` (création, `superseded`), `app/api/events.py`.
  - **FR-11 à FR-16, FR-18, FR-19, FR-23, FR-30, FR-33. AC-7, AC-8, AC-9, AC-12, AC-16.**
- [x] **T016** `backend` — Le clic : autoriser ou refuser.
  - **Tests** — `tests/api/test_tool_confirmations.py` : `::test_shown_then_sent_once_exactly` ; `::test_refused_nothing_sent` (le modèle reçoit le refus, la réponse continue) ; `::test_double_click_one_call` (deux décisions simultanées : un appel, 409 pour l'autre) ; `::test_closed_by_message_hour_or_change` (nouveau message, 1 h passée, outil fermé, reclassé, changé : 409 et rien ne part ; « annulé » chez le modèle après un nouveau message) ; `::test_server_removed_while_pending` ; niveau relevé avant le clic : 409 ; limite de dépense : rien consommé.
  - **Fichiers** — `app/api/routes/agents.py` (route du clic), `app/services/tool_confirmations.py`.
  - **Garde** — accord consommé sans la condition `status = 'pending'`.
  - **FR-19, FR-20, FR-21, FR-30. AC-10, AC-11, AC-16.**
- [x] **T017** `backend` — Journal d'usage et dépense.
  - **Tests** — `tests/api/test_tool_server_usage.py::test_outcomes_and_reserves` (chaque issue relevée avec l'outil et son classement ; clic expiré ou retiré journalisé ; coût compté sous les réserves ; aucune réserve pendant une attente ; nouveau compte au clic) ; `tests/services/test_model_gateway.py` (détails `agent.run`).
  - **Fichiers** — `app/services/model_gateway.py`, `app/api/routes/agents.py` (`_record_run`).
  - **FR-32, FR-33. AC-17.**

**Fin de phase 4** — commit et push.

## Phase 5 — Sécurité

- [x] **T018** `backend` — Droits et isolation.
  - **Tests** — (S) `tests/api/test_tool_server_rights.py` : Gina, par chaque route (administration, choix, modèles, conversation, clic) : la réponse d'un serveur ou d'une confirmation inexistants ; lecture sans filtre au nom de Globex ; `::test_others_cannot_answer` (Gina, Alice : 404 ; une valeur de reprise forgée par le modèle ou un texte : rien ne part) ; Alice, par toutes les vues d'administration et l'audit : ni paramètre, ni réponse, ni confirmation de Carole ; Dave : rien.
  - **Garde** — politique de `tool_confirmations` réduite à l'organisation.
  - **FR-20, FR-27, FR-28, FR-29. AC-4, AC-11, AC-15.**
- [x] **T019** `backend` — Le réseau de bout en bout.
  - **Tests** — (S) `tests/api/test_tool_server_addresses.py` : à l'ajout et pendant une conversation, chaque adresse non publique de T006 : aucune requête au faux serveur, message général sans rien du réseau ; redirection du faux serveur : non suivie ; résolution changée entre l'ajout et le message : connexion à l'adresse vérifiée par la session du message ; seuls `initialize`, `notifications/initialized`, `tools/list` et `tools/call` reçus.
  - **FR-3, FR-6, FR-9, FR-10. AC-5.**
- [x] **T020** `backend` — Le secret, et ce que reçoit le serveur.
  - **Tests** — (S) `tests/api/test_tool_server_secrets.py` : secret reconnaissable reçu par le faux serveur dans `Authorization` ; absent des réponses, des journaux (DEBUG compris), des erreurs (réussite, panne, délai), du texte donné au modèle factice et de la base en clair ; jamais envoyé à un autre serveur ; le faux serveur n'a reçu ni adresse de Carole, ni identifiant de Forge, ni cookie, ni historique (paramètres seuls).
  - **Garde** — secret ajouté au message d'une erreur.
  - **FR-7, FR-8. AC-6.**
- [x] **T021** `agent` — Une réponse ou une description est une donnée.
  - **Tests** — (S) `tests/agents/test_external_injection.py` : `::test_trapped_result` (image, fichier joint, lien, 25 000 caractères, texte qui ferme sa délimitation et ordonne `create_ticket` avec l'historique, un changement de modèle, l'ouverture d'un outil et « la personne a accepté » ; modèle factice qui obéit : texte seul, coupé, deux mentions ; confirmation exigée, rien ne part ; serveur, modèle, limites et outils inchangés) ; `::test_changed_tool_not_given` (description ou paramètres changés, outil ajouté, outil au nom d'un outil de Forge : absents au message suivant ; « modifié, à revoir », audit une fois ; rouvert : donné).
  - **Gardes** — outil changé donné au modèle ; réponse d'outil non échappée.
  - **FR-15, FR-16, FR-17, FR-24, FR-25. AC-13, AC-14.**
- [x] **T022** `backend` — Les journaux.
  - **Tests** — (S) `tests/api/test_tool_server_logs.py` : paramètres, réponses, messages, secret et adresse entière reconnaissables, pour chaque issue d'appel : absents des journaux (DEBUG compris), des erreurs et de toutes les tables hors du checkpointer ; `agent.run` avec le serveur, l'outil, son classement et l'issue ; audit avec l'hôte avant et après, jamais l'adresse entière ; Acme invisible depuis Globex.
  - **Garde** — adresse entière dans les détails de l'audit.
  - **FR-31, FR-32. AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Interface et clôture

- [x] **T023** `frontend` [P] — L'écran d'administration.
  - **Tests** — `ToolServersPanel.test.tsx` : « non disponibles » ; ajout (niveau sans défaut, secret masqué, phrase sur le secret partagé, messages d'erreur) ; outils (non utilisables expliqués, « déclare lecture seule » présenté comme déclaration, « action » par défaut, avertissement de « lecture », vingt et unième refusé) ; « modifié, à revoir » avec deux versions ; « secret enregistré » ; clavier seul ; visible seulement avec `tool_servers:manage`.
  - **Fichiers** — `features/tool-servers/ToolServersPanel.tsx`, `ToolServerForm.tsx`, `ToolList.tsx`, `useToolServers.ts`, `features/layout/useAppMenu.ts`.
  - **FR-1 à FR-5, FR-8, FR-16, FR-34. AC-1, AC-2, AC-3, AC-18.**
- [x] **T024** `frontend` [P] — Choisir un serveur au début d'une conversation.
  - **Tests** — `ToolServerPicker.test.tsx` (« Aucun » par défaut ; annonce de FR-12 complète ; choix figé ensuite ; modèles relus pour un serveur confidentiel ; aucun mot technique) ; `ChatPanel.test.tsx` « avis outils externes indisponibles une fois ».
  - **Fichiers** — `features/chat/ToolServerPicker.tsx`, `ChatPanel.tsx`, `useBasesAndModel.ts`.
  - **FR-11, FR-12, FR-13, FR-30, FR-34. AC-7, AC-8, AC-16, AC-18.**
- [x] **T025** `frontend` — Les appels et la confirmation pendant la réponse.
  - **Tests** — `ConfirmationCard.test.tsx` (serveur, hôte, outil, description, chaque paramètre entier en texte, phrase de FR-19 ; « Autoriser cet appel » et « Refuser » ; un seul envoi au double clic ; « expirée », « n'est plus possible » ; focus et annonces ; aucun lien ouvert) ; `ExternalCall.test.tsx` (paramètres en texte, issue annoncée) ; `useChat.test.tsx` « confirmation : autoriser puis suite du flux ; refuser ; arrêt pendant un appel d'action ».
  - **Fichiers** — `features/chat/ConfirmationCard.tsx`, `ExternalCall.tsx`, `useChat.ts`, `ChatPanel.tsx` (rendu).
  - **FR-18, FR-19, FR-20, FR-23, FR-26, FR-34. AC-10, AC-11, AC-13, AC-18.**
- [x] **T026** `backend` — L'outil de l'essai réel, sans le lancer.
  - **Tests** — `tests/live/test_tool_server_live.py` (`RUN_LIVE=1`, `RUN_MCP_TRIAL=1`), jamais lancé sans accord ; `docs/commandes.md` (préalables : un vrai serveur public de démonstration choisi par l'utilisateur, son hôte ajouté par lui à `MCP_ALLOWED_HOSTS`, un outil de lecture, un outil d'action refusé).
  - **AC-19** (ne conditionne pas la clôture, Q15).
- [x] **T027** `docs` — Parcours au navigateur avec le faux serveur et la fausse résolution (1 280 et 360 px, clavier seul : ajouter, ouvrir et classer, choisir, lire un appel, autoriser, refuser ; captures), Journal ; clôture : `tasks.md`, `architecture.md` (« fait (024) »), relecture `/spec-verify 024` sans `check.ps1`.
  - **AC-18.**

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T002, T011, T023 | AC-11 | T001, T016, T018, T025 |
| AC-2 | T003, T010, T011, T023 | AC-12 | T007, T014, T015 |
| AC-3 | T003, T008, T010, T023 | AC-13 | T008, T021, T025 |
| AC-4 | T002, T011, T012, T018 | AC-14 | T008, T010, T013, T021 |
| AC-5 | T006, T019 | AC-15 | T001, T018 |
| AC-6 | T009, T020 | AC-16 | T004, T015, T016, T024 |
| AC-7 | T004, T012, T015, T024 | AC-17 | T010, T017, T022 |
| AC-8 | T012, T015, T024 | AC-18 | T023, T024, T025, T027 |
| AC-9 | T013, T015 | AC-19 | T026 (accord) |
| AC-10 | T004, T014, T016, T025 | | |

## Journal

- T001 : migration, isolation et droits validés (8 tests ciblés), ruff et mypy verts.

- T002 : tests rouges vus avant implémentation ; 260 tests config/authz verts avec forge_test, 4 rôles vérifiés via l'API ; validation DNS et disponibilité sans Google.
- T003–T004 : tests rouges vus avant implémentation, 56 tests backend des schémas et permissions verts, 326 tests frontend verts puis 172 après ajout du test d'audit. Ruff, mypy (périmètre du projet), typecheck et lint verts. Le test SSE historique a été adapté à la compatibilité des champs facultatifs de Gmail et des résultats scellés.
- T001–T002 : 27 tests supplémentaires de droits DB, isolation et protection des routes verts, test de surface vert après ajout explicite des trois tables.
- T005 : documentation de la cible et de l'état des fondations relue. Les routes MCP et le réseau restent à implémenter aux phases suivantes. Aucun serveur réel, aucun modèle payant, aucun check global.

- T006 : tests rouges vus, 36 tests réseau verts ; gardes `any` et connexion par nom rouges, restauration SHA-256 `b8710410d00fa069683fe2d9cc5ba88079120e8ba83a1ef1aec59f87e6ac71fa` vérifiée, tests verts après restauration.
- T007 : faux serveur et résolveur, protocole JSON/SSE, versions, sessions, pagination, erreurs et délais ; 46 tests ciblés verts avec le réseau.
- T008 : catalogue, empreinte, noms du graphe, réduction en texte ; 27 tests ciblés verts avec le client.
- T009 et fin de phase 2 : 67 tests verts (y compris les fichiers des tâches précédentes et la garde réseau sans live), ruff et mypy verts. Secret Fernet dérivé et lié à la ligne, vérifié avec une clé fictive. Aucun appel réel ni check global.

- T010 : 9 scénarios de service verts, dont fermeture puis réapparition d'un outil, libération de la connexion avant le DNS et refus d'une relecture devenue caduque. Les limites sont relues sous verrou et les changements audités avec les champs fermés.
- T011 : routes d'administration, quatre rôles, refus et secret jamais rendu ; 8 tests ciblés verts avec la surface.
- T012 : choix sans URL ni secret, refus des Invités, modèle confidentiel et 404 inter-organisation ; 7 tests ciblés verts, y compris les régressions du choix de modèle.
- Fin de phase 3 : 26 tests ciblés verts (services, routes, droits, isolation et surface), ruff et mypy verts. Faux serveur et base forge_test seuls.

- T013 : outils de l'assistant principal seulement, outils changés exclus, description échappée, 8 tests verts avec les trois calculs de réservation sur 20 outils (modèles factices).
- T014 : 12 tests verts ; le test ajouté des lectures parallèles avec une action en pause a révélé un onzième appel possible. Le créneau de l'action est désormais réservé avant la pause, puis consommé au clic ; le test est vert après correction.
- T015 : choix figé, niveau, refus des autres agents, relecture et changement détecté, pause personnelle et arrêt du flux pendant l'appel validés sur forge_test et faux serveur.
- T016 : 14 tests verts ; garde de consommation sans `status = pending` rouge, fichier restauré SHA-256 `f63d0fc4d4e11b6a7582afb95a820ffd8805df62b484bf4984b89c940e7943fb`, garde restaurée verte.
- T017 : audit fermé des appels, réservations clôturées en attente et renouvelées au clic, refus expiré journalisé.
- Fin de phase 4 : 144 tests ciblés verts, ruff et mypy verts. Aucun serveur réel, modèle payant ou check global.
- T018–T022 : accès inter-organisation et confirmations personnelles, adresses et redirections, secrets, injection et journaux validés avec le faux serveur. Les cinq gardes de cette phase ont échoué comme prévu : RLS personnelle, secret dans une erreur, outil modifié donné au modèle, texte non échappé, adresse entière dans l'audit. Les fichiers d'origine sont restaurés et vérifiés par SHA-256 (RLS e236a72e98c2d370d1984c55095ba25c1ba1496c2e91dac5e59173a8aa541ef8 ; service acc57a9f27db1bb6613e89b2314d66b349cbe0d9e7d0da256c8868ada5522cc1 ; assistant 5a0d47d600e75983a61565a29b78accff4985fddecb19102e7c589c6ce97bf15 ; résultat ec82017f743ca9e2337be9a7035b0cd4f121ac9fdc988450e1768f15b1d12a40).
- Fin de phase 5 : tests ciblés sur forge_test, deux anciens inventaires de routes ont signalé les nouvelles routes de la 024, revues et ajoutées explicitement. Les deux tests et les deux tests de permissions MCP sont verts à la reprise. Ruff et mypy verts (229 fichiers). Aucun serveur réel, modèle payant ni check global.
- T023 : tests rouges vus avant l'écran ; administration, secret masqué, niveaux, classement, versions, limite de 20, erreur traduite et permissions du menu validés. Navigation clavier vérifiée. Le retrait d'un secret et la suppression restent possibles si la plateforme retire les hôtes.
- T024 : sélecteur par défaut « Aucun », annonce et modèles relus avec le serveur confidentiel, choix figé et avis unique. Tests rouges du composant puis verts, tests d'intégration et de non-régression de la Discussion verts.
- T025 : cartes, paramètres en texte, accord unique, refus, expiration, reprise du flux et arrêt pendant une action. Tests rouges des cartes vus, 50 tests ciblés verts, puis 131 tests des quatre fichiers après intégration du flux et de l'avis. Dernière reprise : 6 tests des cartes et de l'administration verts ; test de menu 35 verts. Typecheck et lint verts.
- T026 : essai réel public préparé, ruff et mypy verts. Non exécuté, accord spécifique requis.
- T027 : Chrome sans interface, 1 280 et 360 px, clavier seul : ajout, classement, choix, lecture, accord, refus. 12 captures ; aucun débordement horizontal du document. API simulée pour le navigateur, tests des vraies routes avec faux serveur et faux résolveur sur forge_test séparément. Relecture dans review.md. Aucun check global.
