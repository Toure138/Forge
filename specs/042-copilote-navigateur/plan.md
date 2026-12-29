# Plan technique : spec 042 — Copilote dans le navigateur, lecture seule

> Écrit le 2026-12-29. ADR : [ADR-0027](../../docs/adr/0027-lien-du-copilote-navigateur.md). Part de `main` (`6b75acf`, migration 0024). Branche `feat/042-copilote-navigateur`, migration `0025`. Faits de Chrome relevés dans sa documentation officielle le même jour ; ceux qui restent à confirmer sont dans la tâche T001.

## Résumé de l'approche

L'extension est une deuxième construction du frontend actuel : elle réutilise l'affichage des réponses et n'ajoute aucune dépendance. Un clic sur l'icône ouvre le panneau et lui donne le droit de lire un seul onglet, une seule fois ; le texte lu reste dans la mémoire du panneau. Forge reçoit la question et la page par une route réservée au copilote, ouverte par un lien personnel et étroit. Le graphe `rag` existant répond : la page entre comme des passages à part, à côté de ceux des bases, et n'est jamais enregistrée.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 042, décisions Q1 à Q6 |
| II. TDD | ✅ | Un test par AC ; liens, fuite, injection et journaux complets |
| III. Pas de vrai LLM en test | ✅ | Modèles factices et pages fictives, même dans un vrai navigateur |
| IV. Agents déterministes | ✅ | Même graphe fixe ; règle de page dans `prompts.py`, avec sa version ; aucun outil |
| V. Un seul chemin vers le modèle | ✅ | `model_gateway.decide` puis `get_chat_model`, inchangés |
| VI. Contrat API | ✅ | Schémas Pydantic et client de l'extension dans la même tâche |
| VII. Simplicité | ✅ | Aucune dépendance, aucun service. Nouvelle porte d'entrée justifiée dans l'ADR-0027 |
| VIII. Observabilité | ✅ | Erreurs SSE habituelles ; journal d'usage : `copilot`, `page` (oui ou non) |
| IX. Sécurité | ✅ | Jeton gardé en empreinte ; tailles bornées par Pydantic |
| X. Isolation | ✅ | `copilot_forbidden_sites` avec RLS forcé et test de fuite ; `copilot_links` globale, comme `sessions` |
| XI. Aucune élévation | ✅ | Permissions relues à chaque demande ; le lien ne porte aucun droit |
| XII. Documents = données | ✅ | Page délimitée, balises échappées ; aucune image, aucun lien sans confirmation |

## Choix

### P1. Le lien (ADR-0027)

1. Dans « Mes navigateurs », Forge envoie `forge.copilot.challenge` à l'extension par `chrome.runtime.sendMessage(<identifiant>, …)`. Sans réponse : « Extension absente de ce navigateur ».
2. L'extension vérifie l'origine exacte de l'expéditeur, crée un secret de 32 octets et rend son empreinte (S256). Le secret reste en mémoire de session, 2 minutes.
3. La personne nomme le navigateur et confirme. `POST /copilot/links` rend un code de 32 octets, valable 2 minutes.
4. La page donne le code à l'extension, qui appelle `POST /copilot/claim {code, verifier}`. Un seul `UPDATE … WHERE code_hash = … AND challenge = … AND claimed_at IS NULL AND code_expires_at > now` décide ; le jeton est rendu une seule fois. Code faux, expiré, rejoué ou mauvais secret : même réponse, 404 `copilot_link_invalid`.

- Le jeton est gardé dans `chrome.storage.local`, réduit aux pages de l'extension par `setAccessLevel('TRUSTED_CONTEXTS')`.
- L'identifiant de l'extension est fixe : la clé **publique** est dans le manifeste, l'identifiant est une constante du frontend, et un test vérifie que l'un se calcule de l'autre. La clé privée n'est pas gardée : une extension non publiée n'en a pas besoin.
- Cinq liens au plus, comptés sous un verrou par personne ; la création efface d'abord ses liens coupés ou expirés.
- `last_used_at` est écrit au plus une fois toutes les 5 minutes. Les 30 jours sont calculés à la lecture.

### P2. Qui entre par où

- `core/authz.py` : la partie commune de `require` (organisation, appartenance, permission) devient une fonction, appelée par `require` et par `require_copilot`. La suspension prévue par la 030 vaudra donc pour les deux.
- `require_copilot(permission)` lit le seul en-tête `Authorization`. Elle ne lit jamais le cookie, n'a donc pas besoin de CSRF, et marque sa route pour l'inventaire.
- `Principal` perd `csrf_token` et `session_token_hash`, qui passent dans `SessionPrincipal`. mypy interdit alors à une route du copilote de s'en servir.
- Permissions nouvelles : `copilot:use` (Propriétaire, Admin, Membre) et `copilot:manage` (Propriétaire, Admin) dans l'organisation ; `copilot:manage_own` pour toute personne connectée, qui peut ainsi couper ses liens même devenue Invitée.
- `copilot_claim` rejoint `PUBLIC_ROUTES`, seule liste des routes sans session.
- AC-11 : le test lit **toutes** les routes de l'application, les appelle avec un lien valide et sans cookie, et n'admet que celles de `COPILOT_ROUTES`, écrite à la main. Une route nouvelle est donc refusée ou fait échouer le test.

### P3. Les données (migration 0025)

| Table | Changement | Droits de `forge_app` |
|---|---|---|
| `copilot_links` (**nouvelle**, globale) | `id`, `user_id`, `name` (1 à 60), `challenge`, `code_hash`, `code_expires_at`, `token_hash` (unique, nul avant l'échange), `created_at`, `claimed_at`, `last_used_at`, `revoked_at` | `SELECT`, `INSERT`, `DELETE`, `UPDATE (token_hash, claimed_at, last_used_at, revoked_at)` |
| `copilot_forbidden_sites` (**nouvelle**) | `organization_id`, `site` ; clé primaire double ; RLS forcé | `SELECT`, `INSERT`, `DELETE` |
| `organizations` | `copilot_access` : `off` (défaut), `standard`, `confidential` | déjà `UPDATE` |
| `conversations` | `from_copilot boolean`, défaut faux, fixé à la création | `INSERT` déjà donné |
| `conversation_messages` | `page_site`, `page_level` (`standard`, `confidential`), sur le message de la personne seulement ; issue `unsourced` ; une citation peut être `{n, page: true}` | `INSERT` déjà donné |

- Aucun autre rôle Postgres ne reçoit de droit. Aucune colonne pour le titre, l'adresse ou le texte : on ne peut pas les enregistrer par erreur.
- `copilot_links` est sans RLS, comme `sessions` : on cherche le jeton avant de connaître la personne. Chaque lecture d'une liste filtre `user_id`, et un test le prouve.
- Le niveau d'une conversation se lit dans ses messages : une page confidentielle partagée une fois la rend confidentielle pour toujours, sans colonne à modifier.
- La 030 passe à la migration `0026`. Elle devra effacer `copilot_forbidden_sites` ; son test, qui exige une ligne dans chaque table, le rappellera.

### P4. Poser une question

`POST /copilot/ask` prend la question, la page ou rien, 0 à 10 bases, le modèle choisi et la conversation à poursuivre. Il faut une page ou une base. Ordre des refus, avant tout appel payant :

1. lien, organisation, permission ;
2. réglage de l'organisation, relu : `copilot_off`, `copilot_confidential_off` ;
3. site interdit par Forge ou par l'organisation : `copilot_site_forbidden` ;
4. bases lisibles maintenant ; niveau : le plus strict de la page, des bases et de la conversation ;
5. `_decided` choisit le modèle, sans jamais en changer en silence ;
6. `_start_rag` réserve la dépense, page comprise.

- L'agent reste `rag`. La conversation apparaît dans l'historique et peut continuer dans Forge **sur ses bases**. Sans base, elle se relit mais ne continue pas : raison `page_only`.
- Le lien ne poursuit que les conversations `from_copilot` de la personne. Volé, il n'ouvre donc pas le reste de l'historique.
- La page repart avec chaque question tant qu'elle est affichée dans le panneau : Forge ne la garde pas entre deux questions. Le modèle et le réglage sont relus juste avant la génération.
- Arrêter : le panneau coupe le flux, comme l'interface actuelle.

### P5. La page dans le graphe `rag`

- `RagContext.page` : le site, le titre et des passages d'environ 1 500 caractères, coupés aux paragraphes, avec des identifiants propres à cet appel. Ils n'entrent ni dans l'état du graphe, ni dans le checkpointer.
- **Tous** les passages de la page vont au modèle, dans leur propre zone délimitée, à côté des passages des bases (`top_k` au plus). La règle `PAGE_RULE`, fixe et versionnée, dit que la zone est une donnée, comment la citer, et de citer aussi dans un texte rédigé.
- Sans page, les messages envoyés au modèle restent identiques à l'octet près. Un test le vérifie, comme pour les tableaux.
- Page seule : aucun vecteur, aucune recherche, aucune étape de reformulation. Avec des bases, la recherche part de la **question** seule : le texte de la page ne sert jamais à écrire une recherche. Une page piégée ne peut donc pas choisir ce qu'on cherche.
- Une citation de page est acceptée si son numéro existe dans cet appel. Celles des bases gardent leur contrôle de droits.

### P6. Réponse sans source

Aujourd'hui, une réponse sans citation valide est effacée (`no_source`). Une relance bien rédigée disparaîtrait. Quand une page est partagée, et seulement là, cette réponse est gardée avec l'issue `unsourced`, et le panneau écrit « Sans source » au-dessus. C'est ce que demande FR-11 : montrée, mais pas présentée comme sourcée. L'agent `rag` de Forge ne change pas.

Écarté : exiger une citation (perd les rédactions) ; ajouter un choix « Rédiger » (un réglage de plus à comprendre).

### P7. Ce qui reste après

- Pendant la réponse, l'extrait d'une source « Cette page » part dans l'événement final du flux, puis il est oublié par Forge.
- Dans l'historique : la question, la réponse, le site, et la citation `{n, page: true}`. Relue, elle affiche « Cette page n'a pas été gardée ».
- `record_run` reçoit `copilot` et `page` (oui ou non). Journal d'audit : le changement de réglage, et pour les sites seulement le nombre ajouté et retiré. Journal de sécurité : lien créé, relié, coupé, refusé, par identifiant.
- Une erreur 422 ne renvoie déjà jamais la valeur reçue ; un test le prouve avec une page.

### P8. L'extension

- Code dans `frontend/src/extension/`, construit par `vite.extension.config.ts` vers `frontend/dist-extension/`. L'adresse de Forge est fixée à la construction (`FORGE_ORIGIN`, défaut `http://localhost:5173`).
- Manifeste écrit par le code : `activeTab`, `scripting`, `sidePanel`, `storage` ; accès au seul site de Forge ; `incognito: not_allowed` ; Chrome 116 au moins ; raccourci `_execute_action`. Un test compare le manifeste entier à une copie attendue.
- Politique de contenu : scripts et connexions limités à l'extension et à Forge, images `self` et `data:` seulement. Une réponse ne peut donc charger aucune adresse distante, même avec une faute dans l'affichage.
- Le service de fond ouvre le panneau pendant le geste et lui passe seulement le numéro de l'onglet. Il ne lit rien.
- Le panneau, dans cet ordre : adresse de l'onglet, réglages relus, site interdit, contrôle de la page qui ne rend que des oui ou non (mot de passe, carte), puis seulement le texte.
- `readPage` est une fonction sans dépendance, injectée dans le cadre principal. Elle parcourt le texte visible et saute `script`, `style`, les champs, `textarea`, `select`, tout texte modifiable et tout élément masqué. Si du texte est sélectionné, elle ne rend que lui.
- L'aperçu montre la variable même qui part, déjà coupée à 60 000 caractères : aucun second calcul.
- Le niveau de chaque site et la liste de la personne vivent dans `chrome.storage.local`. Le texte, lui, n'y va jamais.
- La liste de départ vit dans le backend seulement, et arrive avec les réglages : une seule copie, et Forge refuse les mêmes sites. Un site interdit vaut aussi pour ses sous-domaines.

## Contrat API

Préfixe `/api`. « Lien » : `Authorization: Bearer` ; « session » : cookie, avec CSRF pour écrire.

| Méthode | Chemin | Accès | Requête | Réponse | Erreurs |
|---|---|---|---|---|---|
| POST | `/copilot/links` | session, `copilot:use` dans une organisation | `{name, challenge}` | `{id, code, expires_at}` | 403 ; 409 `copilot_links_limit` |
| GET | `/copilot/links` | session, `copilot:manage_own` | — | `[{id, name, created_at, last_used_at}]` | — |
| DELETE | `/copilot/links/{id}` | session, `copilot:manage_own` | — | 204 | 404 |
| POST | `/copilot/claim` | public | `{code, verifier}` | `{token}` | 404 `copilot_link_invalid` |
| DELETE | `/copilot/link` | lien | — | 204 | 401 |
| GET | `/copilot/organizations` | lien | — | `[{id, name}]` où `copilot:use` est donnée | 401 |
| GET | `/copilot/setup` | lien, `copilot:use` | — | `{access, forbidden_sites, knowledge_bases: [{id, name, confidential}]}` | 401, 403 |
| POST | `/copilot/models` | lien, `copilot:use` | `{knowledge_base_ids, confidential}` | modèles permis, avec fournisseur | 403 |
| POST | `/copilot/ask` | lien, `copilot:use` | `CopilotAsk` | flux SSE | 403, 404, 409, 422, 429 |
| POST | `/copilot/citation` | lien, `copilot:use` | clé d'une source de base | passage | 404 |
| PUT | `/organization/copilot` | session, `copilot:manage` | `{access}` | organisation | 403 |
| GET, PUT | `/organization/copilot/sites` | session, `copilot:manage` | `{sites}` (200 au plus) | `{sites}` | 403, 422 |

- `CopilotAsk {question, page: {site, title, text, level} | null, knowledge_base_ids, model_id, thread_id}`, champs inconnus refusés. Bornes : site 253, titre 300, texte 60 000 ; question comme aujourd'hui.
- SSE : événements actuels de `rag`. L'événement final gagne `page_excerpts: [{n, text}]`.
- 401 du copilote : un code unique, `copilot_link_invalid`, que le lien soit coupé, expiré ou inconnu.
- `Continuation.reason` gagne `page_only` ; `RagOutcome` gagne `unsourced` ; `CitedSource` gagne la forme « page » ; `Exchange` gagne `page_site`.

## Frontend

- **Panneau** (extension) : en-tête (site, titre, « Voir ce qui part », « Retirer »), niveau à choisir au premier partage, bases, modèle et fournisseur, discussion, « Copier », « Arrêter ». État dans un seul hook `useCopilot`. Réutilise `Answer`, `LinkDialog`, `withoutSources` et `lib/sse.ts`. Les appels passent par `copilotApi.ts`, avec `credentials: 'omit'`.
- **Mes navigateurs** : dans les réglages personnels, près de « Mon Drive ». Relier, liste, dernière utilisation, couper.
- **Réglages de l'organisation** : trois choix et la liste des sites, à côté de la lecture de Gmail.
- **Historique** : le site au-dessus de la question ; source « Cette page » non ouvrable.
- États : non relié, copilote coupé, page refusée avec sa raison, page sans texte, attente, réponse, erreur, lien coupé. Annonces `role="status"`, focus rendu après chaque dialogue, 320 pixels. Aucune phrase d'aide.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0025_copilot.py`, `backend/app/db/tables.py` | créer, modifier | P3 |
| `backend/app/auth/dependencies.py`, `backend/app/core/{authz,errors}.py` | modifier | P2 |
| `backend/app/services/{copilot_links,copilot_sites}.py` | créer | P1, sites et liste de départ |
| `backend/app/services/{organizations,conversations,conversation_reading,answer_access,model_gateway}.py` | modifier | réglage, P4, P7 |
| `backend/app/schemas/copilot.py` | créer | contrat |
| `backend/app/schemas/{agents,search,conversations,organizations,audit}.py` | modifier | contrat |
| `backend/app/api/routes/copilot.py` | créer | routes |
| `backend/app/api/routes/{agents,conversations,organizations}.py`, `backend/app/main.py` | modifier | `_start_rag` et son flux acceptent une page ; réglage |
| `backend/app/agents/rag/{context,graph,prompts,citations}.py` | modifier | P5, P6 |
| `backend/app/agents/rag/page.py` | créer | découpe de la page |
| `frontend/vite.extension.config.ts`, `frontend/package.json` | créer, modifier | construction |
| `frontend/src/extension/` : `manifest.ts`, `background.ts`, `readPage.ts`, `pageAccess.ts`, `siteLevels.ts`, `copilotApi.ts`, `useCopilot.ts`, `CopilotPanel.tsx`, `chrome.d.ts` | créer | P8 |
| `frontend/src/lib/{api,errors,copilotExtension}.ts` | modifier, créer | contrat, identifiant |
| `frontend/src/features/copilot/{MyBrowsers,CopilotSettings}.tsx` | créer | écrans |
| `frontend/src/features/organizations/OrganizationSettings.tsx`, `frontend/src/features/history/`, `frontend/src/features/chat/PastExchanges.tsx`, `frontend/src/features/audit/auditFormat.ts`, `frontend/src/App.tsx` | modifier | écrans |
| `docs/{architecture,commandes,conventions}.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | documentation |

`chrome.d.ts` décrit à la main les seules fonctions utilisées : cela évite `@types/chrome` et empêche d'en appeler une autre sans le voir.

## Stratégie de test

| Critère | Test | Type |
|---|---|---|
| AC-1 | `extension/background.test.ts` ; vrai Chrome (T001 et fin) | UI, navigateur |
| AC-2 | `extension/pageAccess.test.ts::changing_tabs_reads_nothing` ; `extension/manifest.test.ts` | UI, sécurité |
| AC-3 | `readPage` dans Chrome sans fenêtre sur des pages témoins (`extension/runReadPage.mjs`) ; `useCopilot.test.tsx::sends_exactly_the_preview` | navigateur, UI |
| AC-4 | `useCopilot.test.tsx::cuts_a_long_page`, `::sends_nothing_of_an_empty_page` | UI |
| AC-5 | `extension/pageAccess.test.ts` (chaque cas) ; `api/test_copilot_sites.py::test_a_forbidden_site_is_refused` | UI, API |
| AC-6 | `useCopilot.test.tsx::asks_for_a_level` ; `api/test_copilot_ask.py::test_the_strictest_level_decides` | UI, API |
| AC-7 | `agents/test_rag_page.py::test_page_and_base_are_cited`, `::test_an_invented_citation_goes` | agent |
| AC-8 | `agents/test_rag_page.py::test_a_draft_without_source_is_kept_and_said` ; `CopilotPanel.test.tsx::copies` ; `manifest.test.ts` | agent, UI |
| AC-9 | `agents/test_page_injection.py` (modèle qui obéit ; recherches comparées) ; `CopilotPanel.test.tsx::loads_no_image_and_no_link` | sécurité |
| AC-10 | `api/test_copilot_ask.py::test_the_spending_limit_counts_the_page`, `::test_a_stop_keeps_no_page` | API |
| AC-11 | `api/test_copilot_routes.py::test_a_link_opens_copilot_routes_only` ; `api/test_copilot_links.py::test_claim[replayed\|expired\|wrong_verifier]`, `::test_no_link_without_a_session` ; `background.test.ts::another_origin_gets_nothing` | sécurité |
| AC-12 | `api/test_copilot_links.py::test_cut_one_of_two`, `::test_idle_31_days`, `::test_the_sixth`, `::test_links_of_someone_else` | sécurité |
| AC-13 | `api/test_copilot_rights.py` (base perdue, Invitée, partie) ; `db/test_isolation.py` | sécurité |
| AC-14 | `api/test_copilot_setting.py` ; `CopilotSettings.test.tsx` | API, UI |
| AC-15 | `api/test_copilot_leaks.py` : réponse finie, en échec, arrêtée ; recherche des témoins dans **toutes** les tables et tous les journaux ; `useCopilot.test.tsx::stores_no_page` | sécurité |
| AC-16 | `CopilotPanel.test.tsx::keyboard`, `MyBrowsers.test.tsx`, puis parcours au navigateur | UI |

- Rejoignent `SECURITY` : les fichiers `api/test_copilot_*.py`, `agents/test_page_injection.py`.
- À mettre à jour consciemment : `GLOBAL_TABLES`, `APP_PRIVILEGES`, `PUBLIC_ROUTES`, inventaires de routes et de permissions, tests de migration.
- `runReadPage.mjs` reprend la méthode de `src/demo/runMeasure.mjs` (Chrome ou Edge déjà installé). Il se lance à la main, hors de `check.ps1`.
- **Essai de l'utilisateur**, à la fin : charger `dist-extension` dans Chrome (« Extension non empaquetée »), relier, poser une question sur une page. Avec un vrai modèle, cet essai coûte quelques centimes et reste à son initiative.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| N° | Risque | Mitigation |
|---|---|---|
| R1 | Le raccourci n'ouvre pas `activeTab`, ou le panneau ne peut pas lire l'onglet : la documentation ne le dit pas noir sur blanc | T001 le vérifie dans un vrai Chrome avant tout autre code. S'il échoue, le plan est revu avant de continuer |
| R2 | Champ de carte ou de mot de passe dans un cadre d'un autre site, invisible pour l'extension | Liste des cadres de paiement connus ; le reste n'est pas lu, puisque seul le cadre principal l'est |
| R3 | Jeton lu sur un ordinateur ouvert à d'autres | Droit étroit, coupure à distance, 30 jours (ADR-0027) |
| R4 | Le niveau « standard » est choisi à tort | C'est la décision de la personne ; elle est montrée à chaque question, avec le fournisseur, et se change |
| R5 | Texte masqué par une astuce (taille nulle, hors écran, même couleur) envoyé quand même | L'aperçu le montre ; la zone délimitée le garde comme donnée. Les cas courants sont dans les pages témoins |
| R6 | L'extraction de la partie commune de `require` casse un droit existant | Aucun changement de comportement ; tests de droits complets relancés dans la même tâche |
| R7 | L'ancien code avec la base 0025, ou l'inverse | Même règle que 0017 : arrêter l'API et le worker avant de migrer |
| R8 | Retour arrière de 0025 | Refusé s'il existe une réponse `unsourced` ou une citation de page : l'ancienne contrainte les refuserait |

## Volume

28 tâches en six phases ([tasks.md](tasks.md)) : vérification dans Chrome ; base, lien et droits ; réglages et sites ; page dans l'agent ; extension ; écrans de Forge et documentation. Au-delà de 30 au découpage, FR-21 passe dans une autre spec, comme prévu.

## ADR créés

- [ADR-0027](../../docs/adr/0027-lien-du-copilote-navigateur.md) — Le copilote du navigateur : un lien à part, limité à ses propres routes.
