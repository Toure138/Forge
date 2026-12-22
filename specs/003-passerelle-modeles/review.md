# Revue : spec 003 — Passerelle modèles

Date : 2026-12-22 (première revue : 2026-11-28) · Commit `b08e28c` (`feat/011-contextualisation`) · `check.ps1` : vert (pytest 3863 réussis, 55 sautés ; vitest 509 réussis ; ruff, mypy, oxlint et tsc verts), résultat transmis par la session principale et non relancé pendant cette revue · Verdict : **CHANGEMENTS REQUIS**

**En bref** : les réserves de la première revue sont levées et la passerelle elle-même (décision, règles, isolation, secrets, journal) est conforme. Ce qui bloque vient du commit `daf00f9`, qui ajoute 14 modèles au catalogue : GPT-6.2 Sol est déclaré capable d'appeler des outils alors qu'OpenAI ne le permet pas avec l'API utilisée par Forge, et Gemini 3.5 Flash reste proposé alors que Google envoie désormais ses requêtes à un autre modèle. Les deux corrections sont petites.

**Aucun des 14 nouveaux modèles n'a été appelé en réel.** Côté Claude, seul Claude Opus 5.5 l'a été.

## Ce qui a été vérifié, et comment

- **Lu** : `app/core/llm/`, `model_gateway.py`, `routes/models.py`, les parties de `routes/agents.py` qui concernent la décision et les erreurs, les schémas et leurs types TypeScript, et les tests cités plus bas.
- **Exécuté** : un script hors dépôt, sans réseau ni base, avec des clés factices. Il construit les 18 entrées par `get_chat_model` et affiche les réglages préparés.
- **Consulté le 2026-12-22** : les pages publiques d'Anthropic, de Google et d'OpenAI (prix, limites, dépréciations, notes de version).
- **Non relancé** : `check.ps1`, pytest, tests `live`, `models` et `infra`. `RUN_INFRA=1` et le contrôle au navigateur datent du 2026-12-10 (004-T079 et T081) ; le Journal ne détaille pas la connexion Google.

## Critères d'acceptation

« Couvert » : le test a été lu et prouve le critère. Chemins relatifs à `backend/tests/` ou `frontend/src/`.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `llm/test_catalog.py:83`, `api/test_model_rules.py:116`, `ModelsPanel.test.tsx:95` | ✅ couvert | Quatre fournisseurs, tous les champs affichés. La capacité affichée pour GPT-6.2 Sol est fausse (P1). |
| AC-2 | `llm/test_catalog.py:146`, `api/test_model_rules.py:195` | ✅ couvert | Aucun modèle construit pour calculer un état. |
| AC-3 | `api/test_route_protection.py:519` et `:533`, `llm/test_catalog.py:222` | ✅ couvert | Inventaire fermé des routes, détecteur testé sur une application piégée. |
| AC-4 | `llm/test_request_settings.py:152` | ✅ couvert | Corps réellement émis par l'agent. Premier tour seulement (s1). |
| AC-5 | `llm/test_request_settings.py:167` | ✅ couvert | Paramétré sur le catalogue : les 14 nouvelles entrées y passent. |
| AC-6 | `api/test_model_choice.py:204` | ✅ couvert | 422, aucun modèle construit, aucune conversation. |
| AC-7 | `db/test_migrations.py:360`, `api/test_model_rules.py:23` | ✅ couvert | Organisations existantes et nouvelles. |
| AC-8 | `api/test_model_rules.py:323` | ✅ couvert | Deux entrées d'audit, avant et après. |
| AC-9 | `api/test_model_rules.py:387` | ✅ couvert | Non configuré, retiré, inconnu. |
| AC-10 | `api/test_model_rules.py:406`, `db/test_migrations.py:412` | ✅ couvert | API et contrainte `CHECK`. |
| AC-11 | `api/test_model_rules.py:440` | ✅ couvert | L'ajout de 14 modèles n'en autorise donc aucun d'office. |
| AC-12 | `api/test_permission_matrix.py:466` | ✅ couvert | 172 cas, toutes specs confondues. |
| AC-13 | `api/test_model_rules.py:459`, `api/test_model_choice.py:79` | ✅ couvert | Refus audités. |
| AC-14 | `api/test_route_protection.py:168`, `:178`, `:193` | ✅ couvert | Permission exacte par route. |
| AC-15 | `db/test_isolation.py:241` et `:262` | ✅ couvert | Lecture et écriture vers Globex bloquées par la base. |
| AC-16 | `api/test_model_choice.py:415`, `api/test_model_rules.py:289` et `:480` | ✅ couvert | Réponse identique à celle d'un identifiant inconnu. |
| AC-17 | `api/test_model_choice.py:331` | ✅ couvert | Refus dans la même session, dans les deux modes. |
| AC-18 | `api/test_model_choice.py:55` | ✅ couvert | |
| AC-19 | `api/test_model_choice.py:220` | ✅ couvert | |
| AC-20 | `api/test_model_choice.py:235` | ✅ couvert | |
| AC-21 | `api/test_model_choice.py:249` | ✅ couvert | |
| AC-22 | `api/test_model_choice.py:307` | ✅ couvert | |
| AC-23 | `api/test_model_choice.py:93` et `:277`, `ChatPanel.test.tsx:156` | ⚠️ partiel | Le mécanisme est prouvé sur le catalogue de test. Dans le catalogue livré, GPT-6.2 Sol serait proposé à `assistant` sans pouvoir appeler d'outil (P1). |
| AC-24 | `api/test_model_choice.py:373`, `api/test_model_usage_log.py:115` | ✅ couvert | |
| AC-25 | `api/test_model_choice.py:113` et `:396` | ✅ couvert | |
| AC-26 | `api/test_model_errors.py:45`, `ModelsPanel.test.tsx:139`, `ChatPanel.test.tsx:219` | ✅ couvert | |
| AC-27 | `api/test_model_errors.py:76` | ✅ couvert | |
| AC-28 | `api/test_model_errors.py:103` | ✅ couvert | |
| AC-29 | `api/test_model_errors.py:164` | ✅ couvert | |
| AC-30 | `api/test_model_secrets.py:59` | ✅ couvert | Vrais clients des quatre fournisseurs, faux serveur qui renvoie les clés. |
| AC-31 | `api/test_model_rules.py:224`, `ModelsPanel.test.tsx:125` | ✅ couvert | |
| AC-32 | `api/test_model_usage_log.py:34` | ✅ couvert | |
| AC-33 | `api/test_model_usage_log.py:93` | ✅ couvert | |
| AC-34 | `test_single_model_path.py:224`, `:233`, `:240`, `:261` | ✅ couvert | |
| AC-35 | `api/test_model_choice.py:292` | ✅ couvert | Contrôle au navigateur du 2026-12-10. |
| AC-36 | `api/test_agents_access.py:35` | ✅ couvert | |
| AC-37 | `App.test.tsx:193`, `ModelsPanel.test.tsx:95` | ✅ couvert | |
| AC-38 | `ChatPanel.test.tsx:103`, `:121`, `:145` | ✅ couvert | |
| AC-39 | `ChatPanel.test.tsx:167`, `:202`, `:242` | ✅ couvert | |
| AC-40 | `scripts/check.ps1` | ✅ couvert | Résultat transmis, non relancé. |
| AC-41 | `live/test_models_live.py:177` et `:202` | ✅ couvert | Exigence de Q4 remplie : Claude Opus 5.5 vert le 2026-12-22 (sortie consultée), modèle local vert le 2026-11-27. Gemini, OpenAI et les quatre nouveaux Claude n'ont pas été lancés. |
| AC-42 | `live/test_models_live.py:222` | ✅ couvert | Claude vert le 2026-12-22, avec `category=authentication` dans le journal. |

**Bilan : 41 couverts, 1 partiel (AC-23), 0 absent.**

## Commit `daf00f9` : les nouveaux modèles

| Point | Constat |
|---|---|
| Prix | Conformes aux pages officielles pour les 14 nouveaux modèles et pour GPT-5.5. Les seuils de prix ne sont pas tous signalés (P5). |
| Contexte et sortie maximale | Conformes, y compris pour les quatre modèles sans profil LangChain, que le test ne contrôle pas (`llm/test_catalog.py:266`). |
| Niveau de réflexion | `medium` est accepté par tous les Gemini et GPT ajoutés. Les quatre Claude acceptent la réflexion adaptative et tous les niveaux d'effort. |
| Réglages refusés | Aucune température préparée pour les 18 entrées. |
| `temperature=None` pour Gemini | Justifié : sans lui, le client installé fixe 0,7 pour Gemini Helium, qu'il ne reconnaît pas. `llm/test_factory.py:174` couvre ce cas. |
| Outils | Terra et Luna sont correctement déclarés sans outils. Sol est faux, Astra n'est pas prouvé (P1). |
| Gemini 3.5 Flash | Prix « non communiqué » conforme à la décision M1, mais le modèle devait être retiré (P2). |
| Décision Q4 | Respectée à la lettre : Gemini et OpenAI sont facultatifs. |
| Documentation | `docs/architecture.md` est à jour. La spec n'a pas à changer, car FR-2 demande « au moins un » modèle par fournisseur. L'ADR-0004 prévoit l'ajout par simple entrée. `plan.md` et le Journal ne disent rien de l'ajout (P4). |

## Constitution

- **I, spec d'abord** : ajout de 14 modèles sans trace dans `plan.md` ni dans `tasks.md` (P4).
- **II, tests** : `docs/backend/modeles.md` demande qu'une capacité ne soit déclarée que si un test `live` la prouve. Ce n'est le cas d'aucun des 12 nouveaux modèles déclarés avec outils (P3).
- Aucun écart constaté sur III, V, VI, VII, IX, X, XI et XII. Aucune dépendance ajoutée. Les types TypeScript correspondent aux schémas Pydantic.

Toutes les cases de `tasks.md` sont cochées.

## Problèmes

### Bloquant

- **P1. GPT-6.2 Sol est déclaré avec outils, mais ne peut pas en appeler dans Forge.** `backend/app/core/llm/catalog.py:302` lui donne la capacité `tools`, et `backend/app/core/llm/factory.py:77` impose Chat Completions. Les notes de version d'OpenAI (17 novembre 2026) disent de GPT-6.2 Astra et Sol : « Tool calling requires the Responses API ». Si une organisation l'autorise, `assistant` le propose, le message part chez OpenAI, puis l'appel devrait échouer. C'est ce que FR-20 veut éviter. **GPT-6.3 Astra** (`catalog.py:296`) est douteux : OpenAI documente la même limite pour GPT-6 et GPT-6.2 Astra, mais je n'ai rien trouvé d'explicite pour la 6.3. Correction : retirer `tools` aux deux, et ne le rendre à Astra qu'après un test `live`.

### Important

- **P2. Gemini 3.5 Flash est proposé, mais un autre modèle répond.** La page de Google indique que le modèle est déprécié et que ses requêtes sont « automatically routed to `gemini-3.6-flash` ». L'entrée `catalog.py:222` n'est pas retirée. La conversation et le journal d'usage nommeraient donc un modèle qui n'a pas répondu, contre l'intention de FR-19, FR-21 et FR-29. Le commentaire `catalog.py:108` dit pourtant écarter les modèles redirigés. Correction : `retired=True` (FR-5). Quatre effets à prévoir :
  - `llm/test_catalog.py:111` refuse toute entrée retirée ;
  - les tests qui prennent la première entrée Google construiraient un modèle retiré ;
  - l'alias `gemini` des évaluations (`evaluations/execution.py:266`) désignerait Gemini 4 Carbon ;
  - les organisations qui l'autorisent verront l'anomalie de FR-24.
- **P3. Les outils des nouveaux modèles ne sont prouvés par aucun appel réel.** Outre Sol et Astra, dix modèles sont concernés : quatre Claude et six Gemini. Leurs fournisseurs documentent les appels d'outils, donc le risque est faible, mais la règle du projet n'est pas suivie. À trancher par l'utilisateur : lancer les cas `live` (payants), ou assouplir la règle pour une capacité documentée par le fournisseur.
- **P4. L'ajout n'est pas tracé.** Aucune tâche ni entrée du Journal ne décrit `daf00f9`, et le tableau du catalogue de `plan.md:132` liste encore quatre modèles.

### Mineur

- **P5. Seuils de prix.** Le prix double en entrée et augmente de moitié en sortie au-delà de 272 000 tokens pour les cinq GPT ; seul un commentaire le dit pour GPT-5.5. Pour Haiku 5.5, la description le signale, mais le prix est multiplié par cinq au-delà de 100 000 tokens. L'estimation des campagnes (`evaluations/metrics.py:499`) ignore ces seuils et serait trop basse sur de très longs prompts.
- **P6. Description périmée.** `catalog.py:183` présente encore Claude Opus 5.5 comme le « modèle le plus capable d'Anthropic », alors que Fable 5.2 et Opus 5.6 sont au catalogue.
- **P7. Prix de Gemini 3.8 Flash.** Le prix affiché (1,50 $ / 7,50 $) ne vaut qu'à partir du 2027-01-01 ; il est de 0,75 $ / 3,75 $ jusque-là. Choix prudent, mais expliqué seulement dans le code.
- **m4 (2026-11-28), toujours ouvert.** Un modèle autorisé mais absent du catalogue n'apparaît pas à l'écran Modèles (`backend/app/api/routes/models.py:72`). Cas empêché par `test_no_shipped_model_id_was_removed`.

## Suivi de la revue du 2026-11-28

Verdict d'alors : approuvé avec réserves, 40 AC couverts et 2 en attente. Texte complet dans le commit `6cf11f7`.

| Réserve | État | Preuve |
|---|---|---|
| T043, contrôle manuel | Levée | Preuves du 2026-12-10 reprises de la spec 004 |
| T044, tests `live` de Claude | Levée | 2 réussis en 8,31 s le 2026-12-22 |
| M1, prix à confirmer | Levée | Trois cas de prix (T045), prix relus sur les pages officielles |
| m1, erreur réseau d'un outil | Levée | `errors.py:96`, `api/test_model_errors.py:223` ; limite connue pour un outil qui utiliserait `httpx` |
| m2, échec de construction de l'agent | Levée | `routes/agents.py:949` et `:991`, `api/test_agents_errors.py:178` et `:197` |
| m3, échec de test peu lisible | Levée | `api/test_agents_errors.py:98` |
| m5 et m6, documentation | Levées | ADR-0004 point 2, Journal du 2026-12-01 |

Suggestions encore valables :

- **s1** : vérifier les réglages refusés sur un second tour, après un résultat d'outil.
- **s2** : poser aussi le masquage des secrets sur le gestionnaire de journaux, pour le déploiement.
- **s3** : parcourir les `ExceptionGroup` dans le classement des erreurs.
- **s4** : garantir qu'`OLLAMA_BASE_URL` reste interne, sinon la destination « plateforme » est fausse.
- **s5** : noter qu'un `invoke` annulé ne laisse pas d'entrée d'usage.

## Recommandations

Tâches à ajouter à `tasks.md` :

1. **T050** (P1) : retirer `tools` à GPT-6.2 Sol et GPT-6.3 Astra, ajuster leurs descriptions, `TOOLS_NOT_REACHABLE` et `docs/architecture.md`.
2. **T051** (P2) : retirer Gemini 3.5 Flash par `retired=True` et adapter les tests et l'alias des évaluations.
3. **T052** (P4, P5, P6, P7) : tracer l'ajout dans le Journal et `plan.md`, corriger la description d'Opus 5.5, signaler les seuils de prix.
4. **Décision de l'utilisateur** (P3) : tests `live` des nouveaux modèles, ou règle assouplie.

Statut recommandé pour `spec.md` : `in-progress`. La spec pourra passer en `done` après T050 à T052, la décision sur P3 et un `check.ps1` vert.
