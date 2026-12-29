# Tâches : spec 042 — Copilote dans le navigateur, lecture seule

**État** : en cours. 28 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0027](../../docs/adr/0027-lien-du-copilote-navigateur.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push sur la branche.
- **Garde** : mutation temporaire qui doit faire échouer le test, puis restaurée ; notée au Journal. Six, toutes de sécurité.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits, à une route ou à une table compte aussi les tests d'isolation, de rôles Postgres, de permissions et l'inventaire des routes.
- **Interdits** : le texte, le titre ou l'adresse d'une page dans une table, un journal, une erreur ou le stockage de l'extension ; un jeton ou un code dans un journal ; une permission du manifeste hors de la liste de l'ADR-0027 ; `dangerouslySetInnerHTML` ; une phrase d'aide dans l'interface.
- **Pages et modèles fictifs** partout. Aucun modèle réel, aucune publication de l'extension.
- `[P]` : indépendante des autres `[P]` de la même phase. L'agent fait tout lui-même, dans l'ordre.
- **Branche** : `feat/042-copilote-navigateur`, partie de `main`.

## Phase 1 — Vérifier Chrome, poser les bases

- [x] **T001** `frontend` — Vérifier dans un vrai Chrome ce que la documentation ne dit pas (R1).
  - **Contenu** — extension d'essai minuscule, hors du dépôt, dans un profil de navigateur jetable : l'icône **puis** le raccourci ouvrent le panneau et donnent le droit de lire l'onglet ; le panneau lit par `executeScript` ; après un changement de site, la lecture est refusée ; une page de `localhost:5173` parle à l'extension, une autre origine non.
  - **Preuve** — chaque résultat au Journal, avec la version du navigateur. Si le geste ne peut pas être simulé, l'utilisateur fait cet essai (deux minutes, guidé). **Si un point échoue, arrêt et révision du plan.**
  - **FR-1, FR-2, FR-3, FR-16.**
- [x] **T002** `backend` — Migration `0025_copilot` et tables (plan P3).
  - **Tests** — `tests/db/test_isolation.py` (`copilot_forbidden_sites` : rien de Globex, même sans filtre) ; `tests/db/test_db_roles.py` (`GLOBAL_TABLES`, `APP_PRIVILEGES`, colonnes modifiables de `copilot_links`) ; `tests/db/test_migrations.py::test_0025_downgrade_and_upgrade` (refus s'il existe une réponse `unsourced` ou une citation de page) ; contraintes : citation `{n, page: true}` admise, tout autre champ refusé.
  - **Fichiers** — `migrations/versions/0025_copilot.py`, `app/db/tables.py`.
  - **FR-18, FR-20, FR-21, FR-23. AC-13, AC-15.**
- [x] **T003** `backend` — Permissions et porte du copilote (plan P2).
  - **Contenu** — `copilot:use`, `copilot:manage`, `copilot:manage_own` ; partie commune de `require` extraite sans changement ; `require_copilot` ; `SessionPrincipal` porte seul le jeton CSRF et l'empreinte de session.
  - **Tests** — `tests/test_authz.py` (rôles ; Invité sans `copilot:use` ; cookie ignoré par `require_copilot`, `Authorization` ignoré par `require`) ; tests de droits existants inchangés et verts ; `tests/test_security_log.py` (événements fermés).
  - **Fichiers** — `app/core/authz.py`, `app/auth/dependencies.py`, `app/core/security_log.py`, `app/services/drive_connections.py`, `app/api/routes/auth.py`.
  - **Garde** — `require` qui accepte aussi l'en-tête du lien.
  - **FR-17, FR-19, FR-22. AC-11, AC-13, AC-14.**
- [x] **T004** `backend` — Le contrat, des deux côtés.
  - **Tests** — `tests/test_copilot_schemas.py` (bornes ; champ en trop refusé ; ni page ni base : 422 ; site avec chemin, port ou espace : 422 ; la 422 ne répète pas la page) ; `lib/api.test.ts` et `lib/errors.test.ts` (« copilote »).
  - **Fichiers** — `app/schemas/copilot.py`, `schemas/{agents,search,conversations,organizations,audit}.py`, `lib/{api,errors}.ts`, `features/audit/auditFormat.ts`.
  - **FR-7, FR-10, FR-11, FR-20, FR-23. AC-4, AC-14.**

**Fin de phase 1** — commit et push.

## Phase 2 — Le lien et les réglages

- [x] **T005** `backend` — Le service des liens (plan P1).
  - **Tests** — (S) `tests/services/test_copilot_links.py` : code valable une fois et 2 minutes ; deux échanges au même moment, un seul gagne ; mauvais secret ; sixième lien refusé, même avec deux demandes ensemble ; 31 jours sans usage ; usage écrit au plus toutes les 5 minutes ; aucun code ni jeton en clair dans la base.
  - **Fichiers** — `app/services/copilot_links.py`.
  - **Garde** — l'échange qui ignore le secret.
  - **FR-16, FR-18. AC-11, AC-12.**
- [x] **T006** `backend` — Les routes du lien.
  - **Tests** — (S) `tests/api/test_copilot_links.py::test_no_link_without_a_session`, `::test_claim[replayed|expired|wrong_verifier]`, `::test_cut_one_of_two`, `::test_links_of_someone_else`, `::test_a_guest_can_still_cut` ; journal de sécurité sans nom, code ni jeton.
  - **Fichiers** — `app/api/routes/copilot.py`, `app/main.py`.
  - **FR-16, FR-18, FR-24. AC-11, AC-12, AC-15.**
- [x] **T007** `backend` — Le lien n'ouvre rien d'autre.
  - **Tests** — (S) `tests/api/test_copilot_routes.py::test_a_link_opens_copilot_routes_only` : toutes les routes de l'application, avec un lien valide et sans cookie ; liste `COPILOT_ROUTES` écrite à la main ; `::test_copilot_routes_refuse_the_cookie`.
  - **Fichiers** — le test, `tests/route_requests.py`. Le test s'étend seul aux routes des tâches suivantes.
  - **Garde** — une route de réglage déclarée avec `require_copilot`.
  - **FR-17. AC-11.**
- [x] **T008** `backend` — Le réglage de l'organisation.
  - **Tests** — `tests/api/test_copilot_setting.py` : coupé par défaut ; Alice et Bob changent, audit avant et après ; Carole et Dave refusés ; Globex non touchée.
  - **Fichiers** — `app/services/organizations.py`, `app/api/routes/organizations.py`.
  - **FR-20, FR-22. AC-14.**
- [x] **T009** `backend` — Les sites interdits et les réglages lus par l'extension.
  - **Tests** — `tests/services/test_copilot_sites.py` (sous-domaines ; `mabanque.fr.exemple.com` non confondu ; majuscules, point final, noms accentués ; 200 au plus) ; `tests/api/test_copilot_sites.py::test_only_managers`, `::test_audit_counts_only`, `::test_setup` (réglage, liste de Forge et de l'organisation, bases lisibles seulement).
  - **Fichiers** — `app/services/copilot_sites.py` (liste de départ comprise), `app/api/routes/{organizations,copilot}.py`.
  - **FR-8, FR-19, FR-21, FR-24. AC-5, AC-14.**

**Fin de phase 2** — commit et push.

## Phase 3 — La page dans l'agent

- [x] **T010** `agent` — Découper la page et la délimiter (plan P5).
  - **Tests** — `tests/agents/test_rag_page.py::test_split` (aucun caractère perdu, passages bornés) ; `tests/agents/test_rag_prompt.py::test_page_zone` (balises de la page échappées, titre et site compris ; `PAGE_RULE` et sa version) ; `::test_messages_without_page_are_unchanged` (à l'octet près).
  - **Fichiers** — `app/agents/rag/page.py`, `app/agents/rag/{prompts,context}.py`.
  - **FR-14. AC-9.**
- [x] **T011** `agent` — Répondre avec la page, avec ou sans bases (plan P5, P6).
  - **Tests** — `tests/agents/test_rag_page.py::test_page_and_base_are_cited`, `::test_an_invented_citation_goes`, `::test_page_alone_searches_nothing`, `::test_a_draft_without_source_is_kept_and_said`, `::test_without_page_no_source_still_empties`, `::test_absent_from_the_page`.
  - **Fichiers** — `app/agents/rag/{graph,citations}.py`.
  - **FR-10, FR-11, FR-12. AC-7, AC-8.**
- [x] **T012** `agent` — Une page est une donnée.
  - **Tests** — (S) `tests/agents/test_page_injection.py` : page piégée et modèle qui obéit ; recherches identiques avec et sans piège ; bases, modèle et réglages inchangés ; aucun outil ; fausse balise de fermeture dans le texte, le titre et le site.
  - **Garde** — le texte de la page transmis à l'étape qui écrit la recherche.
  - **FR-14. AC-9.**
- [x] **T013** `backend` — Garder l'échange sans la page (plan P3, P7).
  - **Tests** — `tests/api/test_copilot_history.py` : site gardé, citation de page rendue « non gardée » ; page seule : `page_only` ; avec bases : continue dans Forge ; une page confidentielle rend la conversation confidentielle pour toujours ; visible de son seul auteur.
  - **Fichiers** — `app/services/{conversations,conversation_reading,answer_access}.py`, `app/api/routes/conversations.py`.
  - **FR-13, FR-23. AC-6, AC-15.**
- [x] **T014** `backend` — Préparer la question : refus, niveau et modèle (plan P4).
  - **Tests** — (S) `tests/api/test_copilot_ask.py::test_refusals_before_any_model` (coupé, confidentiel coupé, site interdit) ; `::test_the_strictest_level_decides` ; `::test_only_copilot_conversations_go_on` ; `::test_models_say_their_provider`.
  - **Fichiers** — `app/api/routes/{copilot,agents}.py`.
  - **Garde** — le niveau de la page ignoré dans le choix du modèle.
  - **FR-8, FR-13, FR-17, FR-20. AC-5, AC-6.**
- [x] **T015** `backend` — Répondre en flux, payer, arrêter, journaliser.
  - **Tests** — `tests/api/test_copilot_ask.py::test_the_stream` (extraits de page dans l'événement final seulement), `::test_the_spending_limit_counts_the_page`, `::test_a_stop_keeps_no_page`, `::test_the_setting_is_read_again`, `::test_usage_says_copilot_and_page_only` ; `/copilot/citation` : source de base seulement.
  - **Fichiers** — `app/api/routes/{copilot,agents}.py`, `app/services/model_gateway.py`.
  - **FR-11, FR-15, FR-20, FR-24. AC-7, AC-10, AC-15.**
- [x] **T016** `backend` — Droits relus et aucune fuite.
  - **Tests** — (S) `tests/api/test_copilot_rights.py` (base perdue, Invitée, partie d'Acme ; rien de Globex) ; (S) `tests/api/test_copilot_leaks.py` (textes témoins cherchés dans toutes les tables et tous les journaux après une réponse finie, en échec, arrêtée).
  - **Garde** — le titre de la page écrit dans un journal d'erreur.
  - **FR-19, FR-23, FR-24. AC-13, AC-15.**

**Fin de phase 3** — commit et push.

## Phase 4 — L'extension

- [x] **T017** `frontend` — Construction, manifeste, identifiant.
  - **Tests** — `extension/manifest.test.ts` : manifeste entier comparé ; identifiant calculé depuis la clé publique ; `FORGE_ORIGIN` sans HTTPS refusé, sauf `localhost` ; `pnpm build:extension` réussit.
  - **Fichiers** — `vite.extension.config.ts`, `package.json`, `.gitignore` (`dist-extension`), `src/extension/{manifest.ts,chrome.d.ts}`, `src/lib/copilotExtension.ts`.
  - **FR-1, FR-4, FR-12, FR-14. AC-2, AC-8.**
- [x] **T018** `frontend` — Lire le texte visible.
  - **Tests** — `extension/readPage.test.ts` (sélection seule ; champs, `textarea`, texte modifiable, masqué, script sautés) ; `extension/runReadPage.mjs` lancé dans Chrome sans fenêtre sur les pages témoins, résultat au Journal.
  - **Fichiers** — `src/extension/{readPage.ts,runReadPage.mjs}`, pages témoins.
  - **FR-5. AC-3.**
- [x] **T019** `frontend` — Le geste et les refus, avant de lire.
  - **Tests** — `extension/pageAccess.test.ts` : chaque cas interdit, et `readPage` jamais appelée ; `::changing_tabs_reads_nothing` ; `extension/background.test.ts` (icône et raccourci ; seul le numéro de l'onglet est transmis) ; liste personnelle et niveaux gardés par site.
  - **Fichiers** — `src/extension/{background,pageAccess,siteLevels}.ts`.
  - **FR-1, FR-2, FR-3, FR-4, FR-8, FR-9. AC-1, AC-2, AC-5.**
- [x] **T020** `frontend` — Relier l'extension et appeler Forge.
  - **Tests** — `extension/background.test.ts::another_origin_gets_nothing`, `::the_verifier_never_leaves_before_the_claim` ; `extension/copilotApi.test.ts` (sans cookie ; 401 : jeton effacé et écran « non relié »).
  - **Fichiers** — `src/extension/{background,copilotApi}.ts`.
  - **FR-16, FR-18. AC-11, AC-12.**
- [x] **T021** `frontend` — L'état du panneau : page, aperçu, niveau, question.
  - **Tests** — `extension/useCopilot.test.tsx::sends_exactly_the_preview`, `::sends_nothing_when_removed`, `::cuts_a_long_page`, `::sends_nothing_of_an_empty_page`, `::asks_for_a_level`, `::stores_no_page`.
  - **Fichiers** — `src/extension/useCopilot.ts`.
  - **FR-5, FR-6, FR-7, FR-9, FR-10, FR-13, FR-23. AC-3, AC-4, AC-6, AC-15.**
- [x] **T022** `frontend` — Le panneau.
  - **Tests** — `extension/CopilotPanel.test.tsx::keyboard`, `::copies` (sans marques de source), `::shows_the_excerpt_of_the_page`, `::says_without_source`, `::stops`, `::loads_no_image_and_no_link`, `::names_the_provider`.
  - **Fichiers** — `src/extension/CopilotPanel.tsx` et sa page.
  - **FR-2, FR-6, FR-11, FR-12, FR-13, FR-14, FR-15, FR-25. AC-7, AC-8, AC-9, AC-16.**

**Fin de phase 4** — commit et push.

## Phase 5 — Les écrans de Forge

- [x] **T023** `frontend` [P] — « Mes navigateurs ».
  - **Tests** — `features/copilot/MyBrowsers.test.tsx` : relier avec confirmation, extension absente, liste, couper, limite atteinte, clavier et annonces.
  - **Fichiers** — `features/copilot/MyBrowsers.tsx`, `App.tsx`.
  - **FR-16, FR-18, FR-25. AC-11, AC-12, AC-16.**
- [x] **T024** `frontend` [P] — Les réglages de l'organisation.
  - **Tests** — `features/copilot/CopilotSettings.test.tsx` : trois choix, sites ajoutés et retirés, absent sans permission ; aucun site visité affiché.
  - **Fichiers** — `features/copilot/CopilotSettings.tsx`, `features/organizations/OrganizationSettings.tsx`.
  - **FR-20, FR-21. AC-14.**
- [x] **T025** `frontend` [P] — L'historique.
  - **Tests** — `features/chat/PastExchanges.test.tsx` et `HistoryConversation.test.tsx` : site au-dessus de la question, « Cette page n'a pas été gardée », `page_only`, « Sans source ».
  - **Fichiers** — `features/chat/{PastExchanges,HistoryConversation,Sources}.tsx`.
  - **FR-11, FR-23. AC-15.**

**Fin de phase 5** — commit et push.

## Phase 6 — Finir

- [x] **T026** `docs` — `architecture.md` (flux, tables, feuille de route), `commandes.md` (construire et charger l'extension), `conventions.md` (règles du copilote), les deux `CLAUDE.md`, note dans le plan de la 030 sur `copilot_forbidden_sites`.
- [x] **T027** — Parcours complet dans un vrai Chrome, modèle factice et page fictive, base jetable : relier, demander, lire une source, copier, couper. 320 pixels et clavier seul. Résultats au Journal. **AC-1, AC-16.**
- [ ] **T028** — `check.ps1` complet et vert, une seule fois, avant la fusion dans `main`, avec les specs de la même série. `/spec-verify 042` : fait, `review.md`.

## Après la 042, à l'initiative de l'utilisateur

Charger l'extension dans son propre Chrome et poser une vraie question avec son modèle (quelques centimes).

## Journal

Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).

### T001 — 2026-12-29, Chrome 159.0.8154.113 (profil jetable, sans fenêtre, clic simulé par `Extensions.triggerAction`)

- Avant tout geste : aucun onglet lisible, aucune adresse visible.
- Clic sur l'icône : `sidePanel.open` accepté, le panneau lit l'onglet et voit son adresse et son titre. Un autre onglet reste refusé.
- Vers un **autre** site : lecture refusée, adresse cachée. Vers une autre page du **même** site : l'accès **reste ouvert**. L'extension ne peut donc pas compter sur Chrome pour FR-3 : elle lit une seule fois, au moment du geste (T019 le teste).
- Page de Forge : message reçu avec son origine exacte. Autre port : `chrome.runtime` n'existe pas.
- Le raccourci est bien enregistré (`Alt+Maj+F`), mais aucune frappe ne peut être simulée sans toucher au bureau de l'utilisateur. Il passe par la même action que l'icône ; à voir en vrai lors de son essai.
- L'utilisateur a demandé le même jour de tout implémenter sans validation intermédiaire.

### T002 à T009, T025 — 2026-12-29

- **Contrat simplifié** : `CitedSource` ne change pas. Une source de page voyage à part : `page_excerpts` dans l'événement final du flux, `page_sources` (des numéros) dans l'historique. Les nombreux endroits qui lisent une source de base n'ont donc pas à connaître les pages.
- Le code du lien est dans `app/auth/copilot_links.py`, à côté des sessions, et non dans `services/` ; les personnes sont dans `app/auth/people.py`.
- T003 et T005 ont été faites ensemble : la porte a besoin du lien. T025 est avancée ici, parce que le contrat de T004 oblige déjà à toucher aux mêmes écrans.
- Dans l'historique, le numéro d'une source de page n'est pas un bouton : une ligne sous la réponse dit que la page n'a pas été gardée.
- `test_copilot_sites.py` côté API est réuni avec `test_copilot_setting.py`.
- **Gardes** vues rouges, puis restaurées : la session qui accepte l'en-tête du lien (T003, `test_a_link_opens_copilot_routes_only`) ; l'échange qui ignore le secret (T005, `test_a_code_works_once_for_two_minutes_with_its_secret` et `test_claim[wrong_verifier]`) ; le réglage de l'organisation ouvert par `require_copilot` (T007, `test_the_routes_of_the_copilot_are_these`).

### T010 à T016 — 2026-12-29

- **Anciennes réponses** : l'agent les garde pour répondre, comme dans toute conversation. Seule l'étape qui écrit la recherche en est privée (`questions_only`), aussi quand la conversation continue dans Forge : une réponse peut reprendre un texte de la page (FR-14).
- **Réponse sans source** (`unsourced`) : seulement avec une page, et jamais si le brouillon citait une base que la personne ne peut plus lire. Dans l'historique, elle est cachée dès qu'une base de la conversation devient illisible.
- **Réglage relu** juste avant chaque appel au modèle : copilote, permission, et modèle encore permis pour une page confidentielle. La réponse s'arrête avec le code du refus.
- Les refus sont journalisés avec leur motif, jamais avec le site. Le copilote ne reçoit ni galerie ni image de page.
- `test_single_model_path.py` admet trois noms de sites Google dans la liste des sites interdits : ils sont comparés, jamais appelés.
- **Gardes** vues rouges, puis restaurées : le texte de la page transmis à l'étape de recherche (T012, `test_the_searches_are_the_same_with_a_trap`) ; le niveau de la page ignoré dans le choix du modèle (T014, `test_the_strictest_level_decides`) ; le titre de la page dans un journal d'erreur (T016, `test_nothing_stays`).

### T017 à T022 — 2026-12-29

- **Lecteur vérifié dans Chrome 159** (`node src/extension/runReadPage.mjs`) : huit pages témoins, toutes justes. Il a révélé deux textes masqués que jsdom ne voit pas, corrigés : le contenu d'un `details` fermé et un bloc en `content-visibility: hidden`.
- Le contrôle de la page cherche les champs jusque dans les composants fermés ; un champ de mot de passe masqué suffit à refuser, comme le dit FR-8.
- Le panneau prend le geste **une seule fois** : rouvert sans clic, il ne lit rien, même si Chrome garde l'accès à l'onglet (T001). Si l'onglet a changé d'adresse entre le geste et la lecture, rien n'est lu.
- La politique de contenu interdit tout style, police ou script hors de l'extension ; les polices ne sont donc pas écrites dans les fichiers de style.
- La clé privée de l'extension n'a pas été gardée ; seule la clé publique est dans `manifest.ts`.

### T023 et T024 — 2026-12-29

- L'onglet « Mes navigateurs » n'apparaît que si l'organisation permet le copilote et que la personne a `copilot:use` : pas d'écran vide pour les autres. Une personne devenue invitée coupe encore son lien depuis l'extension ; sinon il meurt après 30 jours.

### T027 — 2026-12-29, Chrome 159 sans fenêtre, extension construite, base jetable, modèle factice

- Alice ouvre le copilote ; Carole relie son navigateur au clavier depuis « Mes navigateurs » ; clic simulé sur l'icône devant une page fictive ; niveau choisi, question, source de la page ouverte et refermée au clavier, copie sans numéros ; seconde question avec une base, passage de la base relu ; page de connexion refusée (« mot de passe ») ; lien coupé depuis le panneau, absent ensuite de Forge et de `chrome.storage`. Aucune erreur dans la console. Les seules adresses jointes sont Forge et la page elle-même.
- La demande de l'extension (origine `chrome-extension://`) est acceptée par le serveur.
- À 320 pixels, il restait trop peu de place pour la réponse : boutons de la page sur une ligne, liste des bases refermée dès que la conversation commence.
- Une page qui bloque l'onglet par une boîte `alert()` n'est pas lisible : « Cette page ne peut pas être lue. » Accepté.
- Non essayés : le raccourci `Alt+Maj+F`, impossible à simuler, et Edge.
