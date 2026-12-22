# Revue : spec 003 — Passerelle modèles

Date : 2026-12-22 (troisième revue) · Commit `7a0be9b` (`feat/011-contextualisation`) · Contrôles de `check.ps1` : verts, lancés en parts parallèles et transmis (détail plus bas) · Verdict : **APPROUVÉ**

**En bref** : les deux problèmes qui bloquaient la revue précédente sont corrigés dans le code et tenus par des tests. Les 42 critères d'acceptation sont couverts. Il reste six remarques mineures. La plus utile à retenir : **GPT-5.5 est déclaré avec outils sans preuve** ; lancer son test `live` avant de l'autoriser dans une organisation.

## Ce qui a été vérifié, et comment

- **Lu** : `app/core/llm/`, `model_gateway.py`, `routes/models.py`, `routes/agents.py`, les schémas et leurs types TypeScript, l'écran Modèles, le diff du commit `a24b1fa`, et les tests cités plus bas.
- **Exécuté pendant cette revue** : `tests/llm/test_catalog.py`, `test_factory.py` et `test_request_settings.py`, `tests/test_single_model_path.py`, `tests/test_model_schemas.py`, `tests/api/test_model_choice.py` et `test_gemini_alias_is_the_current_flash_model`. Tous verts.
- **Transmis, non relancé** : le 2026-12-22, sur `2b4fefc`, pytest 3876 réussis et 54 sautés, vitest 509 réussis, ruff, mypy, oxlint et tsc verts. Ce sont les contrôles de `check.ps1`, mais pas le script lui-même. Son dernier passage complet noté au Journal accompagne T050 à T052 (3859 réussis).
- **Depuis `2b4fefc`** : `git diff` ne montre que des fichiers `.md`. Un fichier `.vscode/settings.json` est indexé sans être commité ; il ne touche pas l'application.
- **Non vérifié** : aucun test `live`, `models` ni `infra`, et aucune page de fournisseur consultée. Les prix, les limites et les dépréciations reposent sur la revue précédente. Les accords de l'utilisateur sont ceux que note `tasks.md`.

## Suite donnée à la revue précédente

Verdict d'alors, sur `b08e28c` : changements requis. Texte complet dans l'historique git de ce fichier.

| Problème | Sort | Preuve |
|---|---|---|
| P1 (bloquant), GPT-6.2 Sol et GPT-6.3 Astra déclarés avec outils | **Corrigé** | Les quatre GPT-6 utilisent `_NO_TOOLS` (`catalog.py:176`). `llm/test_catalog.py:122` fige la liste : seul GPT-5.5 garde `tools`. Le paquet `langchain_openai` installé envoie de lui-même tout `gpt-6*` avec outils vers l'API Responses, ce qui appuie aussi le choix fait pour Astra. |
| P2 (important), Gemini 3.5 Flash redirigé par Google | **Corrigé** | `retired=True` (`catalog.py:244`), `llm/test_catalog.py:113`. Un modèle retiré n'est jamais construit (`llm/test_factory.py:76`). L'alias `gemini` désigne Gemini 3.8 Flash (`evaluations/test_execution.py:605`). |
| P3 (important), outils non prouvés par un appel réel | **Tranché** | Règle modifiée dans `docs/backend/modeles.md:7` : documentation du fournisseur, puis test `live` avant d'autoriser le modèle. Aucun test n'impose cette règle (n1). |
| P4 (important), ajout de 14 modèles non tracé | **Corrigé** | Amendement dans `plan.md`, Journal de `tasks.md`, `docs/architecture.md` (18 entrées, compte exact). |
| P5 (mineur), seuils de prix | **Documenté** | `catalog.py:148` et `:217`, `docs/backend/modeles.md:8`. Reste n3. |
| P6 (mineur), description de Claude Opus 5.5 | **Corrigé** | `catalog.py:185`. |
| P7 (mineur), prix de Gemini 3.8 Flash | **Documenté** | `catalog.py:247`, `docs/backend/modeles.md:8`. Reste n3. |
| m4 (mineur), modèle autorisé mais absent du catalogue | **Ouvert** | Repris en n4. |

## Critères d'acceptation

« Couvert » : le test a été lu et prouve le critère. Chemins relatifs à `backend/tests/` ou `frontend/src/`.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `llm/test_catalog.py:83`, `api/test_model_rules.py:116`, `features/models/ModelsPanel.test.tsx:95` | ✅ couvert | Un modèle non retiré par fournisseur : `llm/test_catalog.py:113` |
| AC-2 | `llm/test_catalog.py:166`, `api/test_model_rules.py:195` | ✅ couvert | Aucun modèle construit |
| AC-3 | `api/test_route_protection.py:519` et `:533`, `llm/test_catalog.py:242` | ✅ couvert | Détecteur vu rouge sur une application piégée |
| AC-4 | `llm/test_request_settings.py:154` | ✅ couvert | Corps réellement émis ; premier tour seulement (s1) |
| AC-5 | `llm/test_request_settings.py:169` | ✅ couvert | 17 entrées ; la 18e, retirée, ne peut pas être construite |
| AC-6 | `api/test_model_choice.py:204` | ✅ couvert | |
| AC-7 | `db/test_migrations.py:360`, `api/test_model_rules.py:23` | ✅ couvert | |
| AC-8 | `api/test_model_rules.py:323` | ✅ couvert | |
| AC-9 | `api/test_model_rules.py:387` | ✅ couvert | Non configuré, retiré, inconnu |
| AC-10 | `api/test_model_rules.py:406`, `db/test_migrations.py:412` | ✅ couvert | API et contrainte `CHECK` |
| AC-11 | `api/test_model_rules.py:440` | ✅ couvert | |
| AC-12 | `api/test_permission_matrix.py:466` | ✅ couvert | Tableau de FR-13 recopié dans le test |
| AC-13 | `api/test_model_rules.py:459`, `api/test_model_choice.py:79` | ✅ couvert | |
| AC-14 | `api/test_route_protection.py:168`, `:178`, `:193` | ✅ couvert | |
| AC-15 | `db/test_isolation.py:241` et `:262` | ✅ couvert | |
| AC-16 | `api/test_model_choice.py:415`, `api/test_model_rules.py:289` et `:480` | ✅ couvert | |
| AC-17 | `api/test_model_choice.py:331` | ✅ couvert | |
| AC-18 | `api/test_model_choice.py:55` | ✅ couvert | |
| AC-19 | `api/test_model_choice.py:220` | ✅ couvert | |
| AC-20 | `api/test_model_choice.py:235` | ✅ couvert | |
| AC-21 | `api/test_model_choice.py:249` | ✅ couvert | |
| AC-22 | `api/test_model_choice.py:307` | ✅ couvert | |
| AC-23 | `api/test_model_choice.py:93` et `:277`, `api/test_model_errors.py:127`, `llm/test_catalog.py:122`, `features/chat/ChatPanel.test.tsx:156` | ✅ couvert | Était partiel : le catalogue livré ne propose plus aucun GPT-6 à `assistant` |
| AC-24 | `api/test_model_choice.py:373`, `api/test_model_usage_log.py:115` | ✅ couvert | |
| AC-25 | `api/test_model_choice.py:113` et `:396` | ✅ couvert | |
| AC-26 | `api/test_model_errors.py:45`, `features/models/ModelsPanel.test.tsx:139`, `features/chat/ChatPanel.test.tsx:219` | ✅ couvert | S'applique désormais à Gemini 3.5 Flash |
| AC-27 | `api/test_model_errors.py:76` | ✅ couvert | |
| AC-28 | `api/test_model_errors.py:103` | ✅ couvert | |
| AC-29 | `api/test_model_errors.py:164` | ✅ couvert | |
| AC-30 | `api/test_model_secrets.py:59` | ✅ couvert | Vrais clients, faux serveur qui renvoie les clés |
| AC-31 | `api/test_model_rules.py:224`, `features/models/ModelsPanel.test.tsx:125` | ✅ couvert | |
| AC-32 | `api/test_model_usage_log.py:34` | ✅ couvert | |
| AC-33 | `api/test_model_usage_log.py:93` | ✅ couvert | |
| AC-34 | `test_single_model_path.py:224`, `:233`, `:240`, `:261` | ✅ couvert | |
| AC-35 | `api/test_model_choice.py:292` | ✅ couvert | |
| AC-36 | `api/test_agents_access.py:35` | ✅ couvert | |
| AC-37 | `App.test.tsx:193`, `features/models/ModelsPanel.test.tsx:95` | ✅ couvert | |
| AC-38 | `features/chat/ChatPanel.test.tsx:103`, `:121`, `:145` | ✅ couvert | |
| AC-39 | `features/chat/ChatPanel.test.tsx:167`, `:202`, `:242` | ✅ couvert | |
| AC-40 | `scripts/check.ps1` | ✅ couvert | Résultat transmis ; script complet non relancé sur le code final |
| AC-41 (live) | `live/test_models_live.py:177` et `:202` | ✅ couvert | Selon le Journal : Claude Opus 5.5 vert le 2026-12-22, modèle local le 2026-11-27. Gemini et OpenAI facultatifs (Q4), non lancés |
| AC-42 (live) | `live/test_models_live.py:222` | ✅ couvert | Selon le Journal : Claude vert le 2026-12-22 |

**Bilan : 42 couverts, 0 partiel, 0 absent.**

## Plan et tâches

Toutes les cases de `tasks.md` sont cochées. Les fichiers, les routes, les codes d'erreur et les événements SSE correspondent au plan. Les types de `frontend/src/lib/api.ts` correspondent aux schémas Pydantic.

## Constitution

Aucun écart bloquant.

- **III** : la garde réseau des tests est active et les modèles sont factices.
- **V** : un seul constructeur, contrôlé par analyse du code.
- **VII** : aucune dépendance ajoutée depuis la revue précédente.
- **IX** : aucune clé trouvée par recherche de motifs dans le code, les tests, les specs et la doc ; `.env` est ignoré par git.
- **X et XI** : règles sous RLS, permissions déclarées sur chaque route.
- **Actions irréversibles** : la spec n'en ajoute aucune à l'agent.

## Problèmes

### Bloquant

Aucun.

### Important

Aucun.

### Mineur

- **n1. GPT-5.5 garde `tools` sans preuve** (`backend/app/core/llm/catalog.py:285`). La règle adoptée demande que la documentation d'OpenAI confirme les outils avec Chat Completions. Le dépôt n'en garde aucune trace pour ce modèle, et son test `live` n'a jamais été lancé. Le profil LangChain annonce des appels d'outils, mais il l'annonce aussi pour GPT-6.2 Sol : il ne prouve donc rien. Si la limite existait aussi ici, `assistant` échouerait après l'envoi du message, comme dans P1.
- **n2. Doc en retard sur `decide()`** (`docs/architecture.md:202`, docstring de `backend/app/services/model_gateway.py`). Elles disent que la décision précède tout appel au modèle. Depuis la spec 008, `backend/app/api/routes/agents.py:685` la rappelle pendant une question RAG, pour écarter les bases devenues confidentielles. Le modèle ne change pas et un test couvre ce cas (`api/test_rag_robust.py:401`) : seule la doc est à corriger.
- **n3. Seuils de prix invisibles pour l'Admin.** Le surcoût des GPT au-delà de 272 000 tokens et le prix provisoire de Gemini 3.8 Flash ne figurent que dans le code et la doc. L'écran Modèles affiche le prix simple. L'estimation des campagnes ignore aussi ces seuils.
- **n4. Modèle autorisé mais absent du catalogue** (`backend/app/api/routes/models.py:72`, ancien m4). Il n'apparaîtrait pas à l'écran Modèles. `test_no_shipped_model_id_was_removed` empêche ce cas.
- **n5. Test de cohérence muet pour quatre modèles** (`backend/tests/llm/test_catalog.py:286`). Claude Opus 5.6, Claude Sonnet 5.6, Gemini Helium et GPT-6.3 Astra n'ont pas de profil LangChain : leurs limites et leurs capacités ne reposent que sur la lecture des pages des fournisseurs.
- **n6. Exemples d'interface périmés.** Les tests du frontend montrent encore Gemini 3.5 Flash comme disponible. Sans effet sur ce qu'ils prouvent.

## Recommandations

1. Passer `spec.md` en `status: done`. Cette revue ne l'a pas modifié, sur consigne.
2. Avant d'autoriser GPT-5.5, un Gemini ou un nouveau Claude dans une organisation, lancer son cas `live`, avec l'accord de l'utilisateur.
3. Corriger n2 à la prochaine modification de la doc.
4. Prévenir les organisations qui autorisent Gemini 3.5 Flash : le modèle est signalé « autorisé mais indisponible » et ses conversations ne peuvent plus continuer.

Suggestions des revues passées, toujours valables et non bloquantes :

- **s1** : vérifier les réglages refusés sur un second tour, après un résultat d'outil.
- **s2** : poser le masquage des secrets aussi sur le gestionnaire de journaux.
- **s3** : parcourir les `ExceptionGroup` dans le classement des erreurs.
- **s4** : garantir qu'`OLLAMA_BASE_URL` reste interne.
- **s5** : noter qu'un `invoke` annulé ne laisse pas d'entrée d'usage.
