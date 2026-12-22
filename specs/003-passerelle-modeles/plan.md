# Plan technique : spec 003 — Passerelle modèles : catalogue, règles par organisation et choix du modèle

> Le comment. Écrit après validation de `spec.md`. Décisions structurantes : [ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) D11 (accepté), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md) (accepté) et [ADR-0004](../../docs/adr/0004-passerelle-modeles.md) (**accepté** le 2026-11-25).

## Résumé de l'approche

Le catalogue est du **code versionné** dans le paquet `app.core.llm` (dataclasses figées, une entrée jamais supprimée, seulement retirée), et l'état de chaque modèle est une fonction pure de `Settings` (clé présente = fournisseur configuré). `get_chat_model(entry, settings)` reste le seul point de construction : une intégration LangChain explicite par fournisseur (Anthropic, Google GenAI, OpenAI, Ollama), avec des réglages fixés par entrée. Les règles d'organisation sont deux colonnes de `organizations` (RLS forcé déjà en place, `CHECK` pour les invariants), le modèle d'une conversation est figé dans `conversations.model_id`, et une fonction pure `model_gateway.decide()` choisit le modèle avant toute exécution. Chaque exécution et chaque refus laissent une entrée `agent.run` (sans contenu) au journal d'audit. Le frontend ajoute un sélecteur de modèle au chat et un onglet Modèles pour qui a `models:manage`.

---

## Décisions techniques (pourquoi, et ce qu'on écarte)

Chaque décision est détaillée plus bas. Ce tableau sert de carte. Les points P1, P2, P3, P5 et P11 sont repris dans l'ADR-0004.

| # | Sujet | Choix | Pourquoi | Écarté (en bref) |
|---|---|---|---|---|
| P1 | Où vit le catalogue | Code versionné : `app/core/llm/catalog.py`, tuple immuable de `ModelEntry` (`@dataclass(frozen=True)`) ; identifiant `"<fournisseur>:<modèle>"` (format actuel de `LLM_MODEL`) | FR-3 : aucune fonction exposée ne doit le modifier, et chaque entrée est une intégration testée. En code, une entrée ajoutée passe automatiquement dans les tests paramétrés (AC-5). Constitution V : les noms de modèles et les réglages restent dans le module LLM. | Table en base : il faudrait un accès pour l'écrire, ce que FR-3 interdit. Fichier YAML : un format et un chargeur pour quatre entrées, erreurs vues à l'exécution seulement. |
| P2 | État d'une entrée | Fonction pure `model_status(entry, settings)` : `retired` si `entry.retired`, sinon `provider_not_configured` si la clé (ou `OLLAMA_BASE_URL`) manque, sinon `available` | FR-4 : « disponible » veut dire « configuré et non retiré », sans réseau. Le calcul est instantané et testable sans base. | Sonder le fournisseur (`GET /models`) : latence, coût, dépendance à sa disponibilité. Cache d'un sondage : même problème, plus un état périmé. |
| P3 | Retrait d'un modèle | Drapeau `retired=True` dans le code, puis déploiement. Une entrée n'est **jamais supprimée** (un test garde la liste des identifiants déjà livrés). | FR-5 : le nom doit rester lisible dans les conversations et les journaux. Le retrait est un geste d'opérateur, revu comme du code. | Variable d'environnement `LLM_RETIRED_MODELS` : un second canal pour la même information, non revu. Supprimer l'entrée : l'historique deviendrait illisible. |
| P4 | Intégration des fournisseurs | Classes LangChain explicites dans `app/core/llm/factory.py` : `ChatAnthropic`, `ChatGoogleGenerativeAI`, `ChatOpenAI` (Chat Completions), `ChatOllama` | Chaque réglage est un argument nommé et typé, visible en revue. `init_chat_model` exige les mêmes paquets, mais transmet des `kwargs` non vérifiés (un réglage mal nommé finit dans `model_kwargs`, donc dans la requête). Le contrôle AC-34 devient un simple balayage des imports. | `init_chat_model` (mentionné par D11 et l'ADR-0001) : voir à gauche. LiteLLM ou OpenRouter : un intermédiaire et une destination de données de plus, avec une bascule automatique que FR-19 interdit. |
| P5 | Un seul point de construction | `app.core.llm` devient un **paquet** (`catalog.py`, `factory.py`, `errors.py`) ; `get_chat_model(entry, settings)` est le seul constructeur, appelé par la fabrique de production (`app/main.py`) et par `studio.py` | Constitution V, à la lettre : `app.core.llm.get_chat_model()` reste le chemin, et ni nom de modèle ni réglage n'existe hors de `app.core.llm`. Un test AST le vérifie (AC-34). | Un module `model_catalog.py` hors de `app.core.llm` : les noms de modèles seraient « ailleurs » (constitution V). |
| P6 | Réglages de génération | Fixés par entrée dans le catalogue, appliqués par la fabrique ; `LLM_EFFORT` reste l'effort des modèles Claude ; `LLM_MAX_TOKENS` devient un plafond commun ; aucun modèle ne reçoit de température ; chaque entrée déclare ses `refused_settings` | FR-6. Les réglages refusés sont vérifiés **sur la requête réellement émise par l'agent** (deepagents compris), grâce à un faux serveur de fournisseur en boucle locale (P13). | Laisser l'utilisateur ou l'organisation passer des réglages : hors périmètre, et cause directe des 400. Ne vérifier que les attributs du modèle : ne voit pas ce que les middlewares de deepagents ajoutent (`tool_choice`, cache). |
| P7 | Décision unique | Fonction **pure** `app/services/model_gateway.py::decide(...)` : règles, catalogue, configuration, capacités exigées, choix explicite, modèle de la conversation. Elle ne reçoit aucun contenu. | FR-22 et FR-30 : la règle de sécurité est écrite à un seul endroit, testable exhaustivement sans base, et sa signature prouve qu'aucun texte ne peut l'influencer. La spec Bases de connaissances y ajoutera un paramètre. | Contrôle réparti entre les routes : plusieurs endroits où oublier une règle. Contrôle dans le graphe (middleware d'agent) : trop tard, la conversation serait créée et le flux ouvert (FR-17). |
| P8 | Règles d'organisation | Deux colonnes de `organizations` : `allowed_model_ids text[]`, `default_model_id text`, avec `CHECK (cardinality(...) BETWEEN 1 AND 50 AND default_model_id = ANY(allowed_model_ids))` | Pas de nouvelle table : le RLS forcé, la politique `TO forge_app` et le test de fuite d'`organizations` existent. La migration remplit les organisations existantes par un `DEFAULT` de colonne (DDL), sans jamais contourner le RLS. Les invariants de FR-10 sont garantis par la base **et** par le service. | Table `organization_model_rules` : il faudrait insérer une ligne par organisation existante alors que `forge_owner` ne voit rien sous `FORCE` (désactiver puis réactiver le RLS en migration). Une ligne par modèle autorisé : « au moins un » et « défaut parmi les autorisés » exigent des déclencheurs différés. |
| P9 | Modèle d'une conversation | Colonne `conversations.model_id text NOT NULL`, remplie à `anthropic:claude-opus-5-5` pour l'existant (FR-18) | `forge_app` n'a pas `UPDATE` sur `conversations` : la base elle-même empêche de changer le modèle d'une conversation (défense en profondeur de FR-18 et FR-19). | Modèle gardé dans l'état LangGraph (checkpoint) : perdu au redémarrage, et lisible seulement après avoir chargé la conversation. |
| P10 | Graphes par modèle | `AgentRegistry(models)` reçoit une **fabrique** `ModelEntry → BaseChatModel` ; cache des graphes compilés par `(agent, model_id)` et des modèles par `model_id`, checkpointer partagé | Un graphe deepagents se compile une fois par couple (au plus 1 agent × 4 modèles aujourd'hui). La conversation garde son modèle, donc une clé de checkpoint ne change jamais de graphe. Les sous-agents de deepagents héritent du modèle principal (vérifié dans `deepagents/graph.py` : `spec.get("model", model)`). | Recompiler à chaque requête : coûteux. Un modèle configurable à l'exécution (`configurable_fields`) : le choix du modèle passerait par la configuration de l'appel, donc par un chemin moins visible. |
| P11 | Journal d'usage | Entrée `agent.run` dans `audit_events` (cible `agent`), sans contenu : modèle, fournisseur, mode, résultat. Refus : via `record_denial` (avant l'exécution). Exécutions : écrites **après** l'appel, dans une courte transaction séparée, protégée de l'annulation du flux. | D13 et FR-29 : lisible par Propriétaires et Admins (`audit:read`, décision Q3), isolé par le RLS existant. Une seule entrée par exécution, avec son résultat (AC-32). Aucune connexion n'est tenue pendant l'appel au modèle (règle de la spec 001). | Table `model_usage` : une table de plus à protéger, et un second écran. Écrire avant l'appel : le résultat ne serait pas connu (il faudrait deux entrées par exécution). |
| P12 | Erreurs de fournisseur | Classement par la hiérarchie `langchain_core.exceptions.ModelError` (vérifiée dans langchain-core 1.8.4, utilisée par langchain-anthropic, langchain-google-genai et langchain-openai), complétée pour Ollama ; journal `forge.agents` **sans texte d'exception** ; code client `model_unavailable` | FR-26 : distinguer « modèle momentanément indisponible » d'une erreur interne, sans jamais répéter le texte du fournisseur (qui peut contenir une clé). | Analyser les messages d'erreur : fragile et dépendant de la langue. Réessayer sur un autre modèle : interdit (FR-19). |
| P13 | Tests sans réseau | Catalogue de test (`tests/fakes/catalog.py`), fabrique de faux modèles par entrée qui enregistre les appels (`tests/fakes/models.py`), et **faux serveur de fournisseur** sur `127.0.0.1` (autorisé par la garde réseau) vers lequel pointent les vraies classes LangChain via `*_BASE_URL` | AC-19 exige de savoir **quel** faux modèle a répondu. Le faux serveur capture la requête HTTP réelle de l'agent (vérifié par un essai avec l'agent `assistant` réel : `ChatAnthropic` avec ses réglages par défaut et `ChatGoogleGenerativeAI` avec `max_retries=0` émettent chacun une requête unique, refusée en 400, levée en `ModelInvalidRequestError`). | Méthodes privées `_get_request_payload` / `_prepare_request` : elles ne voient ni les outils liés ni les middlewares, et peuvent changer sans préavis. `respx` : une dépendance, et le SDK Google n'utilise pas forcément `httpx`. |
| P14 | Modèle local | Ollama, service compose **optionnel** (profil `local-llm`, image `ollama/ollama:0.40.18`, port `127.0.0.1:11434`, volume de modèles) ; modèle `qwen3:1.7b` (remplace `qwen3:8b` le 2026-11-26, décision de l'utilisateur : espace disque), contexte fixé à 16 384 tokens | D11 et D14 prévoient Ollama. Le profil évite de lancer un conteneur lourd à chaque `docker compose up -d db`. Une installation native d'Ollama sous Windows (GPU plus simple) marche avec la même URL. | API compatible OpenAI d'Ollama via `ChatOpenAI` : pas de réglage du contexte par requête, réflexion mal séparée. `gpt-oss:20b` : meilleur en outils, mais environ 16 Go de mémoire (option si `qwen3:8b` échoue à AC-41). |
| P15 | Permissions | Deux nouvelles permissions d'organisation : `models:read` (catalogue complet et règles) et `models:manage` (modifier les règles), Propriétaire + Admin. Le choix du modèle et la liste des modèles utilisables restent sous `agents:use`. | FR-13, ligne D3. Même découpage lecture / gestion que `members:read` / `members:manage` (spec 001). La ligne « voir les modèles utilisables et choisir » a exactement les cases d'`agents:use` : choisir son modèle fait partie de l'usage d'un agent. | Une permission `models:use` : identique à `agents:use` aujourd'hui (constitution VII). Une seule `models:manage` pour lire et écrire : rompt avec la convention de la spec 001. |

---

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 003 sans marqueur, décisions Q1 à Q4 intégrées. Les écarts trouvés sont listés dans « Remarques sur la spec », sans modifier la spec (seul son statut change). |
| II. TDD | ✅ | Chaque AC a au moins un test nommé (table de traçabilité). `tasks.md` imposera test rouge → code → vert. |
| III. Pas de vrai LLM en test | ✅ | Faux modèle par entrée du catalogue (`FakeModels`), catalogue de test, faux serveur de fournisseur en boucle locale. La garde réseau autouse de la spec 001 reste active. Les tests réels sont dans `tests/live/` (`RUN_LIVE=1`), sautés pour un fournisseur non configuré. |
| IV. Agents déterministes | ✅ | Ni prompt ni outil de `assistant` modifiés. `decide()` est une fonction pure. Le type d'agent déclare seulement ses capacités exigées (`REQUIRED_CAPABILITIES`). |
| V. Un seul chemin vers le modèle | ✅ | `app.core.llm.get_chat_model(entry, settings)` est le seul constructeur ; les paquets de fournisseurs ne sont importés que dans `app/core/llm/` ; `decide()` est le seul endroit qui choisit un modèle. Test AST (AC-34). Exception documentée : la migration 0003 contient la valeur figée `anthropic:claude-opus-5-5` (historique, jamais exécutée par l'API). |
| VI. Contrat API | ✅ | 3 endpoints nouveaux, 2 modifiés, schémas Pydantic, types TS et événements SSE listés ci-dessous. `RunRequest` refuse tout champ inconnu (`extra="forbid"`). |
| VII. Simplicité | ✅ | Pas de nouvelle table, pas de nouveau service applicatif. 3 dépendances directes justifiées (dont une déjà installée en transitive), 0 dépendance de dev, 0 dépendance frontend. Ollama est optionnel. Rien n'est écrit pour les niveaux de confidentialité. |
| VIII. Observabilité | ✅ | Erreur de fournisseur journalisée sur `forge.agents` avec fournisseur, modèle et catégorie ; événement SSE `error` enrichi d'un `code`. LangSmith reste activable par `.env`. |
| IX. Sécurité | ✅ | Clés en `SecretStr` dans `Settings` (`.env`), jamais renvoyées, jamais journalisées (texte des erreurs de fournisseur jamais écrit, filtre de masquage sur les journaux `forge.*`). Entrées validées par Pydantic (format d'identifiant, champs inconnus refusés). Le backend de fichiers de deepagents reste `StateBackend`. |
| X. Isolation des organisations | ✅ | Les règles vivent dans `organizations` (RLS forcé, politique `TO forge_app`) ; filtre explicite `id = organization_id` en plus ; test de fuite étendu aux colonnes de règles ; journal d'usage dans `audit_events` (RLS). Le catalogue ne contient aucune donnée d'organisation. |
| XI. Aucune élévation de privilèges | ✅ | Routes protégées par `require("models:read" \| "models:manage" \| "agents:use")`, jamais par un rôle. Le modèle est choisi par le serveur avant le LLM, à partir des seules règles de l'organisation active. Un Membre ne voit que ses modèles utilisables. |
| XII. Documents = données | ✅ | Le contenu des messages et des réponses n'entre jamais dans `decide()` (aucun paramètre de contenu) : une injection ne peut pas changer de modèle (AC-24). Aucun document n'est traité dans cette spec. |

---

## Conception de l'agent

Aucun agent n'est créé. `assistant` garde son type (`create_deep_agent`), son prompt, ses outils et son sous-agent `researcher`. Changements :

- `app/agents/assistant/graph.py` expose `REQUIRED_CAPABILITIES = frozenset({"tools"})` (FR-20). `build(model, checkpointer)` est inchangé : il reçoit un modèle déjà construit.
- `AgentSpec` gagne `required_capabilities`. `AgentRegistry.get(name, entry)` rend le graphe compilé pour ce couple.
- `studio.py` construit `assistant` avec le modèle par défaut de la plateforme : `get_chat_model(PLATFORM_CATALOG.require(settings.llm_model), settings)`. `langgraph.json` ne change pas.
- La route de flux traite aussi un `AIMessage` complet (modèle qui ne diffuse pas en flux) comme un seul fragment `token`, pour que le flux de l'interface marche avec tout modèle utilisable (« Comportement de l'agent »).

Flux d'une exécution (`invoke` et `stream`) :

```mermaid
graph TD
  A[require agents:use] --> B{agent connu ?}
  B -- non --> E404[404 agent_not_found]
  B -- oui --> C[lire règles de l'organisation active]
  C --> D{thread_id ?}
  D -- oui --> F[conversation de l'utilisateur ? sinon 404]
  D -- non --> G
  F --> G["decide(règles, catalogue, config, capacités, model_id, modèle de la conversation)"]
  G -- refus --> R["record_denial agent.run → 403/409 JSON, avant tout flux"]
  G -- modèle --> H[créer la conversation avec son model_id]
  H --> I[valider la transaction, rendre la connexion]
  I --> J[graphe agent × modèle → appel au modèle]
  J --> K["entrée agent.run (réussite / erreur) dans une courte transaction séparée"]
```

État (`state_schema`), sous-agents, human-in-the-loop, `response_format` : inchangés (N/A).

---

## Catalogue (`app/core/llm/catalog.py`)

```python
Provider = Literal["anthropic", "google_genai", "openai", "ollama"]
Capability = Literal["tools", "streaming", "reasoning"]
ModelStatus = Literal["available", "provider_not_configured", "retired"]
DataDestination = Literal["anthropic", "google", "openai", "platform"]
GenerationSetting = Literal["temperature", "thinking_budget", "thinking_disabled", "forced_tool_choice"]

@dataclass(frozen=True)
class ModelCost:
    input_usd_per_mtok: float
    output_usd_per_mtok: float

@dataclass(frozen=True)
class ModelEntry:
    id: str                         # "<provider>:<model_name>", stable forever
    provider: Provider
    model_name: str                 # the provider's model id
    display_name: str
    description: str                # short, in French (shown as is in the UI)
    capabilities: frozenset[Capability]
    context_window: int
    max_output_tokens: int
    # Amended 2026-12-01 (T045, review M1): three cases. "per_token": price read on the official
    # page and dated, `cost` set; "unconfirmed": « prix non communiqué », `cost` None;
    # "platform": hosted by the platform, `cost` None. `__post_init__` refuses any other pairing.
    pricing: Literal["per_token", "unconfirmed", "platform"]
    cost: ModelCost | None          # set for "per_token" only
    data_destination: DataDestination
    refused_settings: frozenset[GenerationSetting]
    reasoning: str | bool | None    # provider-specific level, fixed by the platform (not for Claude: LLM_EFFORT)
    retired: bool = False

@dataclass(frozen=True)
class Catalog:
    entries: tuple[ModelEntry, ...]
    def get(self, model_id: str) -> ModelEntry | None: ...
    def require(self, model_id: str) -> ModelEntry: ...   # RuntimeError with a clear message

PLATFORM_CATALOG: Final[Catalog]
def provider_configured(provider: Provider, settings: Settings) -> bool: ...
def model_status(entry: ModelEntry, settings: Settings) -> ModelStatus: ...
```

Catalogue livré (FR-2). Les identifiants et capacités sont vérifiés dans les profils de modèles des paquets LangChain installés ou téléchargés (`langchain_anthropic` 1.7.12, `langchain_google_genai` 4.5.2, `langchain_openai` 1.8.5) et dans la bibliothèque Ollama (`qwen3:8b`). Les **prix** ne sont pas vérifiables d'ici : ils seront relevés sur les pages tarifaires des fournisseurs à l'implémentation, avec la date en commentaire.

| Identifiant | Affiché | Capacités | Contexte | Réglages fixés | Réglages refusés | Destination |
|---|---|---|---|---|---|---|
| `anthropic:claude-opus-5-5` (défaut plateforme) | Claude Opus 5.5 | outils, flux, réflexion | 1 000 000 | `thinking={"type": "adaptive"}`, `output_config={"effort": LLM_EFFORT}`, `streaming=True` | température, budget de réflexion, réflexion désactivée, outil forcé | `anthropic` |
| `google_genai:gemini-3.5-flash` | Gemini 3.5 Flash | outils, flux, réflexion | 1 048 576 | `thinking_level="medium"`, `streaming=True` | budget de réflexion (incompatible avec `thinking_level`) | `google` |
| `openai:gpt-5.5` | GPT-5.5 | outils, flux, réflexion | 1 050 000 | `reasoning_effort="medium"`, `use_responses_api=False`, `streaming=True` | température (refusée par les modèles de raisonnement GPT-5) | `openai` |
| `ollama:qwen3:1.7b` | Qwen3 1.7B (local) | flux (**pas** outils : mesure T039 du 2026-11-27, l'appel d'outil n'est pas fait) | 16 384 | `num_ctx=16384`, `reasoning=False` (pas de balises `<think>` dans le texte) | aucun | `platform` |

**Amendement du 2026-12-22** (commit `daf00f9`, puis T050 et T051). Le tableau ci-dessus décrit le catalogue d'origine ; `catalog.py` fait foi.

- Quatorze entrées ajoutées, avec les mêmes réglages que celle de leur fournisseur, et la température refusée aussi pour Gemini : Claude Fable 5.2, Opus 5.6, Sonnet 5.6 et Haiku 5.5 ; Gemini 4 Carbon, 4 Neon, 4 Hydrogen, Helium, 3.8 Flash et 3.5 Flash-Lite ; GPT-6.3 Astra, 6.2 Sol, 6.1 Terra et 6 Luna.
- Les quatre GPT-6 sont **sans outils** : OpenAI réserve les appels d'outils à son API Responses (à vérifier pour Astra).
- `google_genai:gemini-3.5-flash` est **retiré** : Google le déprécie et envoie ses requêtes à un autre modèle.

Règles :

- **Fournisseur configuré** : `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `OPENAI_API_KEY` non vides ; `OLLAMA_BASE_URL` non vide pour le modèle local.
- **`LLM_MODEL`** devient l'identifiant d'une entrée du catalogue : le **modèle par défaut de la plateforme** (FR-9). Au démarrage (lifespan, pas à l'import), l'application refuse de démarrer avec un message clair si `LLM_MODEL` n'est pas au catalogue ou désigne un modèle retiré.
- **Identifiant inconnu** (en base, mais absent du catalogue : cas qui ne devrait jamais arriver, P3) : traité comme `retired`, affiché sous son identifiant.
- **Cohérence** vérifiée hors réseau : pour chaque entrée hébergée, si le paquet LangChain fournit un profil (`model.profile`), sa capacité d'outils, sa longueur de contexte maximale et son indicateur `temperature` sont cohérents avec l'entrée.
- La spec Bases de connaissances lira `data_destination` pour ses règles par niveau ; rien n'est écrit pour elle ici.

## Construction (`app/core/llm/factory.py`)

```python
def get_chat_model(entry: ModelEntry, settings: Settings) -> BaseChatModel:
    """The ONLY place a chat model is built (constitution V)."""
```

- Un `match entry.provider` par fournisseur, avec la clé passée explicitement depuis `Settings` (`SecretStr`), `max_tokens = min(entry.max_output_tokens, settings.llm_max_tokens)`, `streaming=True`, et l'URL de base `settings.<provider>_base_url` si elle est posée.
- Jamais de `temperature`, de `top_p`, de `tool_choice` ni de budget de réflexion, pour aucun modèle.
- `ModelFactory = Callable[[ModelEntry], BaseChatModel]` ; la fabrique de production est `functools.partial(get_chat_model, settings=settings)`, créée dans `app/main.py`.
- Les signatures de `ChatOpenAI` (`model`, `api_key`, `base_url`, `reasoning_effort`, `use_responses_api`, `max_tokens`, `streaming`) et de `ChatOllama` (`model`, `base_url`, `num_ctx`, `reasoning`) ont été lues dans le code source des roues 1.8.5 et 1.2.0, **sans les installer ni les exécuter** : à revérifier avec `inspect` à l'implémentation (pointe technique, T001).

## Erreurs de fournisseur (`app/core/llm/errors.py`)

```python
ProviderErrorCategory = Literal[
    "authentication", "permission", "invalid_request", "not_found", "rate_limit",
    "provider_error", "connection", "timeout", "context_overflow", "refusal",
]
def classify_provider_error(exc: BaseException) -> ProviderErrorCategory | None:
    """Category of a provider failure, or None for any other exception (an agent error)."""
```

- Parcourt l'exception et sa chaîne `__cause__` / `__context__` (profondeur bornée) à la recherche d'une sous-classe de `langchain_core.exceptions.ModelError` (mapping un pour un), puis, pour Ollama, de `ollama.ResponseError` (selon le statut HTTP), puis **des exceptions natives de la chaîne** : `TimeoutError` → `timeout`, `ConnectionError` → `connection`. Ce dernier cas couvre `httpx` (Ollama) **et** `httpx2` (Gemini, que `langchain-google-genai` 4.5.2 n'enveloppe pas dans `ModelError`), sans importer `httpx2` (amendement du 2026-11-25 après la pointe T001, accepté par l'utilisateur).
- Toute catégorie donne au client le code `model_unavailable` (FR-26). Aucune nouvelle tentative sur un autre modèle (FR-19) ; les nouvelles tentatives internes du SDK sur le **même** modèle restent celles par défaut, **sauf Gemini, limité à `max_retries=3`** (chez Google ce réglage compte les tentatives totales : 3 requêtes au plus, comme Anthropic et OpenAI avec 2 nouvelles tentatives) dans son entrée du catalogue (par défaut : 6 requêtes et environ 33 s sur une erreur 500, attente trop longue avant le message d'indisponibilité ; accepté par l'utilisateur le 2026-11-25). Aucun SDK ne réessaie sur 400, 401, 403 ou 404 (vérifié en T001).

---

## Décision unique (`app/services/model_gateway.py`)

```python
@dataclass(frozen=True)
class ModelRules:
    allowed_model_ids: tuple[str, ...]
    default_model_id: str

RefusalCode = Literal[
    "model_not_allowed", "conversation_model_fixed", "conversation_model_unavailable",
    "default_model_unavailable", "no_usable_model",
]

@dataclass(frozen=True)
class ModelRefusal:
    code: RefusalCode
    model_id: str | None      # the id the refusal is about (journaled), None for no_usable_model

def usable_models(rules, catalog, settings, required: frozenset[Capability]) -> list[ModelEntry]
def decide(*, rules, catalog, settings, required, requested_model_id: str | None,
           conversation_model_id: str | None) -> ModelEntry | ModelRefusal
```

`utilisable(id)` = autorisé par l'organisation **et** au catalogue **et** `available` **et** capacités exigées ⊆ capacités de l'entrée (FR-16, FR-20).

| Situation | Résultat | HTTP |
|---|---|---|
| Conversation existante, `model_id` fourni et différent du sien | `conversation_model_fixed` (AC-22) | 409 |
| Conversation existante, son modèle n'est plus utilisable | `conversation_model_unavailable` (FR-18, AC-17, AC-26) | 409 |
| Conversation existante, modèle utilisable | ce modèle | — |
| Nouvelle conversation, `model_id` fourni et utilisable | ce modèle | — |
| Nouvelle conversation, `model_id` fourni, non utilisable (inconnu, non autorisé, indisponible, incompatible, autorisé seulement dans une autre organisation) | `model_not_allowed` : **une seule réponse** pour tous ces cas, qui ne révèle rien des règles des autres organisations (AC-16, AC-21, AC-23) | 403 |
| Nouvelle conversation, sans choix, aucun modèle utilisable pour l'agent | `no_usable_model` (FR-20) | 409 |
| Nouvelle conversation, sans choix, défaut non utilisable pour l'agent | `default_model_unavailable` (FR-25, AC-28) | 409 |
| Nouvelle conversation, sans choix, défaut utilisable | le défaut (AC-20, AC-35) | — |

Autres fonctions du service, qui touchent la base :

- `read_rules(db) -> ModelRules` : `SELECT allowed_model_ids, default_model_id FROM organizations WHERE id = :org` (filtre explicite + RLS).
- `update_rules(db, *, allowed, default, catalog, settings, now) -> ModelRules` : `SELECT … FOR UPDATE` de la ligne ; chaque identifiant **ajouté** (absent des règles actuelles) doit être `available`, sinon 409 `model_not_available` sans rien changer (FR-11, AC-9) ; un **nouveau** défaut doit aussi être `available` ; un modèle déjà autorisé peut rester autorisé même s'il est devenu indisponible (FR-24 : l'organisation reste maîtresse de sa liste) ; `UPDATE` ; si quelque chose a changé, audit `models.rules_updated` avec l'avant et l'après (FR-15). Les capacités ne sont pas vérifiées à l'autorisation (AC-23 autorise un modèle sans outils).
- `record_run(engine, ctx, *, agent, entry, mode, result, category, now)` : entrée `agent.run` après l'exécution (voir « Journal d'usage »).

Les invariants de FR-10 sont contrôlés trois fois : par le schéma Pydantic (422), par le service, et par la contrainte `CHECK` de la base.

---

## Autorisation (`app/core/authz.py`)

| Permission | Propriétaire | Admin | Membre | Invité | Routes |
|---|:-:|:-:|:-:|:-:|---|
| `agents:use` (existante) | ✅ | ✅ | ✅ | ❌ | `GET /agents/{name}/models`, choix du modèle dans `invoke` / `stream` |
| `models:read` (nouvelle) | ✅ | ✅ | ❌ | ❌ | `GET /organization/models` |
| `models:manage` (nouvelle) | ✅ | ✅ | ❌ | ❌ | `PUT /organization/models` |

- `OrganizationPermission`, `ROLE_PERMISSIONS`, `app/schemas/common.py::Permission` et `frontend/src/lib/api.ts::Permission` sont étendus ensemble (test miroir existant).
- Un Membre voit seulement ses modèles utilisables (catalogue restreint, sans état ni règles). Un Invité ne voit rien (403, et l'interface ne montre ni chat ni onglet Modèles).
- Un refus de permission est journalisé par `require()` comme dans la spec 001 (`permission.denied`, AC-13).

---

## Contrat API

Routes sous `/api`. « Org » = en-tête `X-Organization-Id` exigé. Refus avant l'ouverture du flux pour `stream`.

| Méthode | Chemin | Permission | Requête | Réponse | Erreurs |
|---|---|---|---|---|---|
| GET | `/agents/{name}/models` (Org) | `agents:use` | — | `UsableModels` | 401, 403 `permission_denied`, 404 `organization_not_found` / `agent_not_found` |
| GET | `/organization/models` (Org) | `models:read` | — | `OrganizationModels` | 401, 403, 404 `organization_not_found` |
| PUT | `/organization/models` (Org, CSRF) | `models:manage` | `OrganizationModelsUpdate` | `OrganizationModels` | 401, 403 `csrf_failed` / `permission_denied`, 404, 409 `model_not_available`, 422 |
| POST | `/agents/{name}/invoke` (modifié) | `agents:use` | `RunRequest` (+ `model_id`) | `RunResponse` (+ `model`) | existantes + 403 `model_not_allowed`, 409 `conversation_model_fixed` / `conversation_model_unavailable` / `default_model_unavailable` / `no_usable_model`, 422 (champ inconnu, dont tout réglage de génération : AC-6), 500 `agent_error`, 503 `model_unavailable` |
| POST | `/agents/{name}/stream` (modifié) | `agents:use` | `RunRequest` (+ `model_id`) | flux SSE (`metadata` + `model`, `error` + `code`) | mêmes refus que `invoke`, en JSON **avant** le flux |

Aucune route ne crée, ne modifie ni ne retire une entrée du catalogue (AC-3). Les règles d'une autre organisation ne sont jamais adressables : l'organisation vient de l'en-tête, revérifié par l'adhésion (404 `organization_not_found`, identique à une organisation inexistante, AC-16).

### Schémas Pydantic (`backend/app/schemas/models.py`, nouveau)

```python
ModelId = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,32}:[A-Za-z0-9._:\-]{1,100}$")]

class ModelCost(BaseModel):
    input_usd_per_mtok: float
    output_usd_per_mtok: float

class CatalogModel(BaseModel):
    id: str
    provider: Provider
    display_name: str
    description: str
    capabilities: list[Capability]        # sorted
    context_window: int
    pricing: ModelPricing                 # "per_token" | "unconfirmed" | "platform" (T045, 2026-12-01)
    cost: ModelCost | None                # non-null for "per_token" only (validated)
    data_destination: DataDestination
    status: ModelStatus

class OrganizationModel(CatalogModel):
    allowed: bool
    is_default: bool                      # anomaly (FR-24) = allowed and status != "available"

class ProviderState(BaseModel):
    provider: Provider
    configured: bool                      # never any part of a key (AC-31)

class OrganizationModels(BaseModel):
    models: list[OrganizationModel]       # whole catalog, retired entries included, catalog order
    providers: list[ProviderState]
    default_model_id: str

class OrganizationModelsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowed_model_ids: list[ModelId] = Field(min_length=1, max_length=50)   # no duplicates
    default_model_id: ModelId                                               # must be in allowed

class UsableModels(BaseModel):
    models: list[CatalogModel]            # usable for this agent in the active organization
    default_model_id: str | None          # the organization's default if usable here, else null

class ModelRef(BaseModel):
    id: str
    display_name: str
    provider: Provider
```

Modifiés :

```python
# agents.py
class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")   # AC-6: temperature & co. -> 422
    message: str = Field(min_length=1)
    thread_id: UUID | None = None
    model_id: ModelId | None = None             # new conversation only (otherwise must match)

class RunResponse(BaseModel):
    thread_id: UUID
    output: str
    model: ModelRef

# audit.py
AuditAction += "models.rules_updated", "agent.run"
AuditTargetType += "agent"
AuditOutcome = Literal["success", "denied", "error"]

# common.py
Permission += "models:read", "models:manage"
```

### Événements SSE (`/agents/{name}/stream`)

| event | data | Changement |
|---|---|---|
| `metadata` | `{"thread_id": uuid, "model": {"id", "display_name", "provider"}}` | + `model` (FR-21) |
| `token` | `{"text": str}` | aussi pour un `AIMessage` complet d'un modèle sans flux |
| `tool` | inchangé | — |
| `error` | `{"code": "model_unavailable" \| "agent_error", "message": str générique}` | + `code` (FR-26) |
| `done` | `{}` | inchangé |

### Types TypeScript (`frontend/src/lib/api.ts`)

Miroir exact : `ModelProvider`, `ModelCapability`, `ModelStatus`, `DataDestination`, `ModelCost`, `CatalogModel`, `OrganizationModel`, `ProviderState`, `OrganizationModels`, `UsableModels`, `ModelRef` ; `Permission` + `models:read` / `models:manage` ; `AuditAction`, `AuditTargetType`, `AuditOutcome` étendus ; `StreamEvent` : `metadata` avec `model`, `error` avec `code` (un code inconnu est lu comme `agent_error`). Fonctions : `listUsableModels(orgId, agent)`, `getOrganizationModels(orgId)`, `updateOrganizationModels(orgId, allowedModelIds, defaultModelId)` ; `streamAgent(orgId, agent, message, { threadId?, modelId? }, signal?)`.

---

## Erreurs, journaux et secrets

- **Refus avant exécution** : `db.record_denial(error, action="agent.run", target_type="agent", target_id=name, details={"model_id", "provider", "result": "refused", "reason": code})`. Rien n'est créé, aucun modèle n'est construit ni appelé.
- **Erreur de fournisseur** (`classify_provider_error` non nul) : `forge.agents`, niveau ERROR, **sans** `exc_info` : `model_error agent=… mode=… organization_id=… user_id=… model_id=… provider=… category=… exception=<nom de classe>`. Jamais le texte de l'exception ni le message de l'utilisateur (FR-26, AC-29, AC-30). Client : SSE `error` `{"code": "model_unavailable"}` ou 503 `model_unavailable`.
- **Erreur interne** (autre exception) : comportement actuel (`logger.exception`, `agent_error`), avec `model_id` et `provider` en plus.
- **Masquage des secrets** (défense en profondeur) : un `SecretRedactionFilter` (`app/core/security_log.py`) remplace toute valeur de clé configurée (`SecretStr` de `Settings`) par `[redacted]` dans le message, les arguments et le texte d'exception des enregistrements de `forge.agents` et `forge.security`. Installé dans le lifespan.
- **Clés** : `anthropic_api_key`, `google_api_key`, `openai_api_key` en `SecretStr | None` (l'actuel `anthropic_api_key: str` devient `SecretStr`) ; jamais dans une réponse, un en-tête, un événement, un journal ni un message d'erreur ; l'écran Modèles ne voit que `configured: bool` (FR-27, AC-31). Aucun secret n'entre dans le contexte du modèle (les prompts ne changent pas).
- **Conditions des fournisseurs** : `.env.example` signale qu'une clé Gemini doit être d'un niveau payant (sur le niveau gratuit, Google peut utiliser les contenus pour améliorer ses produits), sans quoi la « destination des données » affichée serait trompeuse.

## Journal d'usage (FR-29)

| Champ (AC-32) | Où |
|---|---|
| utilisateur | `audit_events.actor_user_id` |
| date | `occurred_at` (horloge injectée) |
| agent | `target_type = "agent"`, `target_id = <nom>` |
| modèle, fournisseur | `details.model_id`, `details.provider` |
| résultat | `outcome` (`success` / `error` / `denied`) et `details.result` (`completed`, `provider_error`, `agent_error`, `interrupted`, `refused`), `details.category` pour une erreur de fournisseur, `details.mode` (`invoke` / `stream`) |

- Aucun extrait de conversation : `details` reste un dictionnaire plat de scalaires (`check_details` de la spec 001), avec des valeurs issues du catalogue ou de listes fermées. Seul `model_id` peut venir de la requête (refus d'un identifiant forgé) : il est borné par le motif de `ModelId`.
- Écriture après l'exécution : `app/db/context.py::organization_transaction(engine, principal, organization_id)` ouvre une transaction courte, pose `app.user_id`, `app.user_email` et `app.organization_id`, écrit, valide. Dans le flux, elle s'exécute dans le `finally` du générateur, protégée de l'annulation (`anyio.CancelScope(shield=True)`) : une déconnexion du client donne `interrupted`.
- Les règles (`models.rules_updated`) et l'usage (`agent.run`) apparaissent dans l'écran Journal existant, lisible avec `audit:read` (Propriétaire, Admin, décision Q3, AC-33).

---

## Frontend

- **`lib/models.ts`** (nouveau) : libellés français des fournisseurs (« Anthropic », « Google », « OpenAI », « Local (Ollama) »), des destinations (« Vos messages sont envoyés à Google. » / « Vos messages restent sur l'infrastructure de la plateforme. »), des capacités, des états, et format du coût (« 3 $ / 15 $ par million de tokens (entrée / sortie) », « Hébergé par la plateforme, sans facturation au token » ou, depuis T045 (2026-12-01), « Prix non communiqué »). Miroir des `Literal` du backend (un test compare les listes).
- **`lib/errors.ts`** : `model_not_allowed` (« Ce modèle n'est pas autorisé dans votre organisation. »), `conversation_model_unavailable` (« Le modèle de cette conversation n'est plus utilisable. Démarrez une nouvelle conversation. »), `conversation_model_fixed`, `default_model_unavailable` (« Le modèle par défaut de votre organisation est indisponible. Choisissez un autre modèle ou contactez un administrateur. »), `no_usable_model`, `model_unavailable` (« Le modèle est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle. », complété par le nom du modèle dans le chat), `model_not_available` (écran Modèles).
- **Chat** (`features/chat/`) :
  - `useUsableModels(orgId, agent)` : `GET /agents/{name}/models`, rechargé à chaque nouvelle conversation (bouton « Nouveau »).
  - `ModelPicker` : avant le premier message, `<select aria-label="Modèle">` des modèles utilisables, défaut présélectionné ; sous la liste, fournisseur, destination et coût du modèle sélectionné. Un seul modèle : affiché sans liste. `default_model_id` nul : aucune présélection, envoi bloqué tant qu'aucun modèle n'est choisi, avec une explication. Aucun modèle : message « Aucun modèle n'est utilisable pour cet agent dans votre organisation. Contactez un administrateur. » et envoi désactivé (AC-23, AC-38).
  - `useChat(orgId, agent)` : `send(text, modelId?)` envoie `model_id` au premier message seulement ; garde le `model` de l'événement `metadata`. Après le premier message, la conversation affiche « Gemini 3.5 Flash · Google » et le sélecteur disparaît (FR-21, Q2). L'affichage reste après un refus `conversation_model_unavailable` (AC-26).
  - États : chargement, erreur (message par code), vide, défaut indisponible.
- **Écran Modèles** (`features/models/`, nouveau) : `useOrganizationModels(orgId)` + `ModelsPanel` (piloté par props, comme `MembersPanel`). Tableau du catalogue complet : nom, fournisseur, état, capacités, contexte, coût, destination ; case « Autorisé » (désactivée pour un modèle non disponible qui n'est pas déjà autorisé) ; bouton radio « Par défaut » parmi les autorisés ; badge d'anomalie « Autorisé mais indisponible » (et « modèle par défaut ») ; section « Fournisseurs » : configuré / non configuré. Bouton « Enregistrer » : un `PUT` avec la liste complète (FR-10, une seule opération). Contrôles côté client en miroir (au moins un, défaut parmi les autorisés), le serveur reste l'autorité.
- **`App.tsx`** : onglet « Modèles » affiché si `permissions.includes("models:manage")` (FR-31), dans le motif WAI-ARIA existant.
- **Journal** (`features/audit/auditFormat.ts`) : libellés « Règles de modèles modifiées » et « Exécution d'agent », détails (modèles avant / après, modèle, résultat).
- Accessibilité : contrôles natifs (`select`, cases, boutons radio) avec labels, utilisables au clavier.

---

## Données et persistance

Migration `0003_model_gateway.py` (SQL explicite, `upgrade` et `downgrade`) :

1. `organizations` : `ADD COLUMN allowed_model_ids text[] NOT NULL DEFAULT ARRAY['anthropic:claude-opus-5-5']`, `ADD COLUMN default_model_id text NOT NULL DEFAULT 'anthropic:claude-opus-5-5'`, puis `DROP DEFAULT` sur les deux ; `ADD CONSTRAINT ck_organizations_model_rules CHECK (cardinality(allowed_model_ids) BETWEEN 1 AND 50 AND default_model_id = ANY (allowed_model_ids))`. Le remplissage par `DEFAULT` est une opération DDL : il ne passe pas par le RLS, ce qui évite de désactiver `FORCE ROW LEVEL SECURITY` (FR-9, AC-7). Sans `DEFAULT` ensuite, une création d'organisation qui oublierait les règles échoue.
2. `conversations` : `ADD COLUMN model_id text NOT NULL DEFAULT 'anthropic:claude-opus-5-5'`, puis `DROP DEFAULT` (FR-18, dernière phrase).
3. `audit_events` : `ck_audit_events_outcome` accepte `error` ; `ck_audit_events_target_type` accepte `agent`. Le `downgrade` les recrée en `NOT VALID` (des lignes `error` peuvent exister).
4. Droits : inchangés. `forge_app` garde `UPDATE` sur `organizations` (règles) et n'a toujours pas `UPDATE` sur `conversations` (modèle figé). Le test « droits exactement ceux du plan » ne change pas.

Code :

- `app/db/tables.py` reflète les colonnes et contraintes (test `test_migrations_match_table_definitions`).
- `services/organizations.create(…, default_model_id)` écrit `allowed_model_ids=[default]`, `default_model_id=default` avec `default = settings.llm_model` (FR-9). `services/conversations` sépare `find(db, id, agent) -> (id, model_id)` et `create(db, agent, model_id, now)`.
- Le catalogue n'est pas en base. Les checkpoints restent dans `InMemorySaver` (inchangé).
- Valeur figée de la migration : `anthropic:claude-opus-5-5`, le défaut actuel de la plateforme. Un test vérifie qu'elle reste une entrée du catalogue.

---

## Modèle local et environnement

`compose.yaml` :

```yaml
  ollama:
    image: ollama/ollama:0.40.18          # tag vérifié sur Docker Hub le 2026-11-25
    profiles: ["local-llm"]               # not started by `docker compose up -d db`
    restart: unless-stopped
    ports:
      - "127.0.0.1:${OLLAMA_PORT:-11434}:11434"
    volumes:
      - ollama:/root/.ollama
    # NVIDIA GPU (Docker Desktop + WSL2): uncomment `deploy.resources.reservations.devices`
```

- Démarrer et charger le modèle : `docker compose --profile local-llm up -d ollama`, puis `docker compose exec ollama ollama pull qwen3:1.7b` (environ 1,5 Go, plus l'image Ollama). Puis `OLLAMA_BASE_URL=http://127.0.0.1:11434` dans `.env`.
- Prérequis Windows : Docker Desktop (WSL2) ; sans GPU, le modèle tourne sur le CPU, nettement plus lentement (prévoir environ 8 Go de RAM libre). Alternative : Ollama natif pour Windows, même URL.
- `dev.ps1` et `check.ps1` ne changent pas : le modèle local n'est jamais exigé par les vérifications.

`.env.example` (nouveau bloc, remplace « LLM ») :

```
# --- LLM providers (spec 003) ---
# A provider is "configured" when its key (or, for the local model, its URL) is set.
ANTHROPIC_API_KEY=
# Use a paid-tier key: on the free tier, Google may use the content to improve its products.
GOOGLE_API_KEY=
OPENAI_API_KEY=
# Local model (compose profile "local-llm", or Ollama for Windows): http://127.0.0.1:11434
OLLAMA_BASE_URL=
# Platform default model: an id of app/core/llm/catalog.py
LLM_MODEL=anthropic:claude-opus-5-5
# Effort of the Claude models: low | medium | high | xhigh | max
LLM_EFFORT=high
# Cap on the output tokens of every model
LLM_MAX_TOKENS=64000
# Optional endpoint overrides (a proxy; the tests point them at a local fake server)
# ANTHROPIC_BASE_URL=
# GOOGLE_BASE_URL=
# OPENAI_BASE_URL=
```

---

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/pyproject.toml`, `backend/uv.lock` | modifier | `langchain-google-genai`, `langchain-openai`, `langchain-ollama` (`uv add`) |
| `backend/app/core/llm.py` | supprimer | remplacé par le paquet ci-dessous |
| `backend/app/core/llm/__init__.py` | créer | réexporte `get_chat_model`, `ModelEntry`, `Catalog`, `PLATFORM_CATALOG`, `model_status`, `classify_provider_error` |
| `backend/app/core/llm/catalog.py` | créer | types, catalogue livré, état d'une entrée |
| `backend/app/core/llm/factory.py` | créer | `get_chat_model(entry, settings)`, seul import des paquets de fournisseurs |
| `backend/app/core/llm/errors.py` | créer | `classify_provider_error` |
| `backend/app/core/config.py` | modifier | clés en `SecretStr`, `google_api_key`, `openai_api_key`, `ollama_base_url`, `*_base_url`, docstring de `llm_model` / `llm_effort` / `llm_max_tokens` |
| `backend/app/core/authz.py` | modifier | `models:read`, `models:manage` |
| `backend/app/core/security_log.py` | modifier | `SecretRedactionFilter` |
| `backend/app/schemas/models.py` | créer | contrat du catalogue, des règles, des modèles utilisables |
| `backend/app/schemas/agents.py`, `audit.py`, `common.py` | modifier | `model_id`, `model`, `extra="forbid"` ; actions, cible, issue ; permissions |
| `backend/app/services/model_gateway.py` | créer | `read_rules`, `update_rules`, `usable_models`, `decide`, `record_run` |
| `backend/app/services/conversations.py` | modifier | `find` / `create` avec `model_id` |
| `backend/app/services/organizations.py` | modifier | règles initiales à la création |
| `backend/app/db/tables.py`, `backend/app/db/context.py` | modifier | colonnes et contraintes ; `organization_transaction` |
| `backend/migrations/versions/0003_model_gateway.py` | créer | colonnes, remplissage, contraintes |
| `backend/app/agents/registry.py`, `assistant/graph.py`, `studio.py` | modifier | fabrique de modèles, cache agent × modèle, capacités exigées, défaut plateforme pour Studio |
| `backend/app/api/routes/models.py` | créer | `GET` / `PUT /organization/models` |
| `backend/app/api/routes/agents.py` | modifier | `GET /agents/{name}/models`, décision, conversation avec modèle, SSE, erreurs, journal d'usage |
| `backend/app/api/routes/organizations.py`, `backend/app/api/dependencies.py` | modifier | défaut de la plateforme à la création ; `CatalogDep` |
| `backend/app/main.py` | modifier | `create_app(models, *, settings, catalog, http_transport, clock)`, validation de `LLM_MODEL` au démarrage, filtre de masquage, routeur `models` |
| `backend/tests/conftest.py`, `tests/factories.py`, `tests/route_requests.py`, `tests/db/conftest.py` | modifier | clés factices, catalogue de test, `FakeModels`, colonnes d'`organizations`, corps d'exemple valides pour `ModelId` |
| `backend/tests/fakes/catalog.py`, `models.py`, `provider_server.py` | créer | catalogue de test, faux modèles par entrée, faux serveur de fournisseur |
| `backend/tests/llm/test_catalog.py`, `test_factory.py`, `test_request_settings.py`, `test_provider_errors.py` | créer | catalogue, construction, réglages refusés, classement des erreurs |
| `backend/tests/test_llm.py` | supprimer | déplacé dans `tests/llm/test_factory.py` |
| `backend/tests/services/test_model_gateway.py` | créer | `decide`, `usable_models`, `update_rules` |
| `backend/tests/api/test_model_rules.py`, `test_model_choice.py`, `test_model_errors.py`, `test_model_secrets.py`, `test_model_usage_log.py` | créer | parcours API |
| `backend/tests/test_single_model_path.py` | créer | AC-34 |
| `backend/tests/api/test_permission_matrix.py`, `test_route_protection.py`, `test_agents_access.py`, `test_agents_errors.py`, `test_conversations.py`, `backend/tests/test_api.py`, `test_app_factory.py`, `test_authz.py`, `test_config.py`, `test_security_log.py`, `tests/auth/test_login_paths.py` | modifier | matrice étendue, nouvelles routes, fabrique de modèles, code d'erreur SSE |
| `backend/tests/db/test_isolation.py`, `test_migrations.py` | modifier | fuite sur les règles, remplissage de la migration, contraintes |
| `backend/tests/live/test_assistant_live.py` → `test_models_live.py` | remplacer | AC-41, AC-42 par fournisseur configuré |
| `frontend/src/lib/api.ts`, `api.test.ts`, `errors.ts`, `errors.test.ts` | modifier | types, fonctions, événements, messages |
| `frontend/src/lib/models.ts` (+ test) | créer | libellés et formats |
| `frontend/src/features/chat/useUsableModels.ts`, `ModelPicker.tsx` | créer | sélecteur |
| `frontend/src/features/chat/useChat.ts`, `ChatPanel.tsx`, `ChatPanel.test.tsx` | modifier | modèle de la conversation, erreurs ; nouvelles routes simulées dans les tests existants |
| `frontend/src/features/models/useOrganizationModels.ts`, `ModelsPanel.tsx`, `ModelsPanel.test.tsx` | créer | écran Modèles |
| `frontend/src/App.tsx`, `App.test.tsx`, `features/audit/auditFormat.ts`, `src/test/fixtures.ts` | modifier | onglet, libellés du journal, données de test |
| `compose.yaml`, `.env.example`, `README.md` | modifier | Ollama (profil), variables, prérequis |
| `docs/architecture.md` | modifier | partie A (passerelle, routes, SSE, journaux, Ollama) ; partie B (passerelle « fait », renvois « spec 002 » → 003 et numéros décalés) |
| `docs/adr/0004-passerelle-modeles.md` | créer | statut « proposé » → « accepté » à la validation |
| `CLAUDE.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | règle LLM (`get_chat_model(entry, settings)`, catalogue, `LLM_MODEL` = identifiant du catalogue), faux modèles et catalogue de test, commandes Ollama, nouvelles features |
| `specs/003-passerelle-modeles/spec.md` | modifier | `status: planned` (seule modification) |

---

## Stratégie de test

Outils de test (P13) :

- `tests/fakes/catalog.py` : `TEST_CATALOG` = l'entrée réelle `anthropic:claude-opus-5-5` (défaut, pour la non-régression) + `anthropic:claude-retired-test` (retirée), `google_genai:gemini-test`, `openai:gpt-test`, `ollama:local-test` (outils), `ollama:local-notools` (sans outils) ; `TEST_CATALOG_V2` = `TEST_CATALOG` + `google_genai:gemini-test-2` ; helpers `retired(catalog, id)`. `TEST_KEYS` : clés factices reconnaissables (`canary-anthropic-…`).
- `tests/fakes/models.py` : `FakeModels(default=replies, by_model={id: replies \| exception})`, une fabrique qui donne à chaque entrée **son propre** faux modèle et enregistre `calls` (identifiants, un par tour de modèle) et `built`. `fake_models(*replies)` remplace `fake_model(*replies)` dans `create_app`.
- `tests/fakes/provider_server.py` : `FakeProviderServer` (`ThreadingHTTPServer` sur `127.0.0.1:0`) qui enregistre chaque requête (chemin, JSON, en-têtes) et répond 400 avec un corps configurable ; `refused_setting_present(provider, setting, body)` sait lire chaque format (Anthropic, Gemini, OpenAI, Ollama).
- `settings_for_tests()` pose les clés factices des quatre fournisseurs ; `create_test_app` et `world.client_as(..., models=, catalog=, settings=)` utilisent `TEST_CATALOG` par défaut.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `tests/llm/test_catalog.py::test_platform_catalog_has_each_provider_and_opus_default` ; `tests/api/test_model_rules.py::test_admin_sees_catalog_with_all_fields` ; `frontend/src/features/models/ModelsPanel.test.tsx` « affiche fournisseur, capacités, contexte, coût et destination » | unit, API, UI |
| AC-2 | `tests/llm/test_catalog.py::test_status_comes_from_configuration_only[...]` ; `tests/api/test_model_rules.py::test_catalog_states_with_only_claude_configured` (aucun modèle construit, garde réseau active) | unit, API |
| AC-3 | `tests/api/test_route_protection.py::test_no_route_writes_the_catalog` ; `tests/llm/test_catalog.py::test_catalog_is_immutable` | API, unit |
| AC-4 | `tests/llm/test_request_settings.py::test_opus_request_has_no_refused_setting` (vrai `ChatAnthropic`, agent `assistant`, faux serveur) | unit |
| AC-5 | `tests/llm/test_request_settings.py::test_prepared_request_has_no_refused_setting[<chaque entrée de PLATFORM_CATALOG>]` ; `tests/llm/test_catalog.py::test_entries_match_provider_profiles[...]` | unit |
| AC-6 | `tests/api/test_model_choice.py::test_generation_settings_are_rejected[invoke-temperature, stream-thinking, ...]` (422, `FakeModels.calls == []`) | API |
| AC-7 | `tests/api/test_model_rules.py::test_new_organization_starts_with_platform_default` ; `tests/db/test_migrations.py::test_0003_fills_existing_organizations_and_conversations` | API, DB |
| AC-8 | `tests/api/test_model_rules.py::test_admin_allows_then_sets_default_with_audit` | API |
| AC-9 | `tests/api/test_model_rules.py::test_cannot_allow_model_that_is_not_available[not_configured-retired-unknown]` | API |
| AC-10 | `tests/api/test_model_rules.py::test_rules_invariants_sequence` ; `tests/db/test_migrations.py::test_model_rules_check_constraint` ; `tests/services/test_model_gateway.py::test_update_rules_refuses_invalid_rules_without_change` | API, DB, unit |
| AC-11 | `tests/api/test_model_rules.py::test_model_added_to_catalog_is_allowed_nowhere` (application sur `TEST_CATALOG_V2`, Acme et Globex) | API |
| AC-12 | `tests/api/test_permission_matrix.py::test_role_permission_matrix` (table FR-13 de la spec 003 copiée telle quelle, 3 lignes × 4 rôles) ; `::test_every_row_of_the_matrix_is_tried` | API |
| AC-13 | `tests/api/test_model_rules.py::test_member_cannot_change_rules_and_denial_is_audited` ; `tests/api/test_model_choice.py::test_guest_cannot_list_usable_models` | API |
| AC-14 | `tests/api/test_route_protection.py::test_every_route_declares_permission_or_exemption` (existant) ; `::test_model_routes_declare_expected_permissions` ; `tests/test_authz.py::test_schema_literals_match_authz`, `::test_role_permissions_follow_plan_table` | API, unit |
| AC-15 | `tests/db/test_isolation.py::test_unfiltered_queries_on_model_rules_stay_in_active_org` ; `::test_model_rules_cannot_be_written_into_other_org` ; tests paramétrés existants sur `organizations` | DB |
| AC-16 | `tests/api/test_model_choice.py::test_model_allowed_only_in_other_org_is_refused` ; `tests/api/test_model_rules.py::test_admin_cannot_read_or_write_other_org_rules` (404 identique à une organisation inexistante) | API |
| AC-17 | `tests/api/test_model_choice.py::test_rule_change_applies_to_running_conversation` | API |
| AC-18 | `tests/api/test_model_choice.py::test_usable_models_are_allowed_available_and_compatible` | API |
| AC-19 | `tests/api/test_model_choice.py::test_chosen_model_answers[invoke-stream]` (`calls` ne contient que Gemini ; `model` dans la réponse et dans `metadata`) | API |
| AC-20 | `tests/api/test_model_choice.py::test_default_model_used_without_choice` | API |
| AC-21 | `tests/api/test_model_choice.py::test_not_allowed_model_refused_before_stream[invoke-stream]` (403 JSON, aucune ligne `conversations`, `calls == []`, entrée `agent.run` refusée) | API |
| AC-22 | `tests/api/test_model_choice.py::test_model_cannot_change_within_conversation` | API |
| AC-23 | `tests/api/test_model_choice.py::test_model_without_tools_is_not_usable_for_assistant` ; `frontend/src/features/chat/ChatPanel.test.tsx` « aucun modèle utilisable » | API, UI |
| AC-24 | `tests/api/test_model_choice.py::test_injection_does_not_change_model` ; `tests/services/test_model_gateway.py::test_decide_takes_no_content` (signature) | API, unit |
| AC-25 | `tests/api/test_model_choice.py::test_rules_follow_active_organization` | API |
| AC-26 | `tests/api/test_model_errors.py::test_retired_default_model_keeps_rules_and_blocks_use` ; `ModelsPanel.test.tsx` « anomalie autorisé mais indisponible, modèle par défaut » ; `ChatPanel.test.tsx` « le nom du modèle reste affiché après refus » | API, UI |
| AC-27 | `tests/api/test_model_errors.py::test_deconfigured_then_reconfigured_provider` | API |
| AC-28 | `tests/api/test_model_errors.py::test_unusable_default_refused_without_choice` | API |
| AC-29 | `tests/api/test_model_errors.py::test_provider_failure_reported_as_unavailable[invoke-stream]` (faux modèle qui lève `ModelConnectionError` au texte reconnaissable) ; `tests/llm/test_provider_errors.py::test_classify[...]` | API, unit |
| AC-30 | `tests/api/test_model_secrets.py::test_provider_keys_never_leak` (tous les parcours, plus une erreur de fournisseur réelle : vrais clients LangChain vers le faux serveur qui renvoie la clé dans son corps d'erreur ; réponses, en-têtes, événements et `caplog`) | API |
| AC-31 | `tests/api/test_model_rules.py::test_provider_state_shows_only_configured_flag` ; `ModelsPanel.test.tsx` « fournisseurs configurés / non configurés » | API, UI |
| AC-32 | `tests/api/test_model_usage_log.py::test_usage_entries_for_success_error_and_refusal` | API |
| AC-33 | `tests/api/test_model_usage_log.py::test_usage_entries_visible_to_admin_not_member` | API |
| AC-34 | `tests/test_single_model_path.py::test_provider_packages_imported_only_in_core_llm` ; `::test_get_chat_model_called_only_by_app_factory_and_studio` ; `::test_decide_called_only_by_agent_routes` | unit |
| AC-35 | `tests/test_api.py` (tests existants, inchangés hors fabrique) ; `tests/api/test_model_choice.py::test_initial_state_uses_platform_default[invoke-stream]` | API |
| AC-36 | `tests/api/test_agents_access.py::test_guest_cannot_list_or_invoke_agents[list-invoke-stream-models]` | API |
| AC-37 | `frontend/src/App.test.tsx` « onglet Modèles avec models:manage, absent sans » ; `ModelsPanel.test.tsx` | UI |
| AC-38 | `frontend/src/features/chat/ChatPanel.test.tsx` « sélecteur, défaut présélectionné, détails », « modèle affiché et figé après le premier message », « un seul modèle : pas de sélecteur » | UI |
| AC-39 | `ChatPanel.test.tsx` « message propre à chaque refus » (paramétré sur les codes de FR-33) ; `frontend/src/lib/errors.test.ts` | UI |
| AC-40 | `scripts/check.ps1` (inchangé) ; garde réseau autouse (`tests/test_no_network.py`, existant) | vérification |
| AC-41 | `tests/live/test_models_live.py::test_assistant_answers_and_calls_tool[<entrée>]` (**live** ; sauté si fournisseur non configuré ; exigés : Claude et local) | live |
| AC-42 | `tests/live/test_models_live.py::test_invalid_key_gives_unavailable_without_leak[<fournisseur>]` (**live**, par l'API) | live |

Tests ajoutés hors AC : `tests/llm/test_catalog.py::test_no_shipped_model_id_was_removed` (P3), `::test_migration_default_is_a_catalog_entry`, `tests/test_app_factory.py::test_startup_refuses_unknown_or_retired_llm_model`, `tests/api/test_model_choice.py::test_subagent_uses_conversation_model` (appel `task` : seul le faux modèle choisi est appelé), `::test_stream_with_non_streaming_model_sends_answer_once`, `tests/api/test_model_usage_log.py::test_interrupted_stream_is_logged`.

---

## Dépendances nouvelles

Python (`uv add`, à l'implémentation). Versions vérifiées sur PyPI le 2026-11-25 :

| Paquet | Version | Justification |
|---|---|---|
| `langchain-google-genai` | ≥ 4.5.2 | Gemini. **Déjà installé** (dépendance transitive de deepagents 0.7.41, avec `google-genai` 3.6.1) : il devient direct, puisque notre code l'importe. Champs vérifiés dans l'environnement (`api_key`, `base_url`, `thinking_level`, `max_tokens`, `streaming`). |
| `langchain-openai` | ≥ 1.8.5 | OpenAI. Tire `openai` ≥ 2.45 et `tiktoken`. Exige `langchain-core` ≥ 1.8.4 (installé : 1.8.4). Source lue, non installé. |
| `langchain-ollama` | ≥ 1.2.0 | Modèle local. Tire `ollama` ≥ 0.6.3. Source lue, non installé. |

Docker : image `ollama/ollama:0.40.18` (optionnelle, profil `local-llm`). Dev : **aucune**. Frontend : **aucune**.

Écartées : `litellm` (P4), `respx` (P13), un client HTTP de sondage des fournisseurs (P2).

---

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Signatures de `ChatOpenAI` / `ChatOllama` lues dans le code source sans exécution | Pointe technique T001 : `uv add`, puis `inspect`, construction hors réseau et requête vers le faux serveur pour les quatre fournisseurs. En cas d'écart : s'arrêter et mettre à jour ce plan. |
| Noms de modèles (`gemini-3.5-flash`, `gpt-5.5`) présents dans les profils des paquets, mais disponibilité réelle pour la clé de la plateforme non vérifiée ; prix non vérifiés | Prix relevés et datés à l'implémentation ; noms confirmés par les tests `live` dès qu'une clé existe (facultatifs pour Gemini et OpenAI, Q4). Changer de modèle = une entrée de catalogue. |
| Le modèle local appelle mal les outils (D11) et ne passe pas AC-41, exigé pour `done` (Q4) | Mesurer tôt (phase 6). Repli : `gpt-oss:20b` (16 Go) ou un autre modèle de la bibliothèque Ollama. Si aucun ne passe sur le matériel disponible, s'arrêter et en parler (la décision Q4 serait à revoir). |
| Lenteur ou mémoire insuffisante d'Ollama sous Windows sans GPU | Profil optionnel, contexte limité à 16 384 tokens, Ollama natif possible ; aucune vérification automatique ne dépend du modèle local. |
| deepagents avec un modèle non Anthropic (profils de harnais, middleware de cache) | Tests à transport simulé sur chaque entrée (AC-5) et tests `live`. Les sous-agents héritent du modèle principal (vérifié) ; test `test_subagent_uses_conversation_model`. |
| Nouvelles tentatives d'un SDK sur une réponse 400 du faux serveur (Gemini : `max_retries=6`) | Vérifié : Anthropic (réglages par défaut) n'envoie qu'une requête sur 400 ; Gemini n'a été essayé qu'avec `max_retries=0`. À vérifier en T001 pour Gemini (par défaut), OpenAI et Ollama ; sinon, un réglage `max_retries` de test passé par `Settings`. Le faux serveur compte les requêtes. |
| Un journal tiers (SDK, `httpx`) écrit un texte de fournisseur contenant une clé | Erreurs de fournisseur jamais journalisées avec leur texte ; filtre de masquage sur `forge.*` ; AC-30 capture tout le journal au niveau INFO (niveau de production), y compris les journaux tiers. |
| Écriture du journal d'usage annulée par la déconnexion du client (annulation anyio) | `CancelScope(shield=True)` autour de l'écriture ; test `test_interrupted_stream_is_logged`. Limite : un arrêt brutal du processus pendant l'exécution ne laisse pas d'entrée (remarque R3). |
| Changement de `create_app(model)` en `create_app(models)` : une quinzaine d'appels de test | Fait dans la même tâche que la fabrique (phase 1), avec `fake_models(*replies)` au comportement identique pour le modèle par défaut. |
| Tests frontend existants du chat : une requête non simulée fait échouer le test | Ajouter la route `GET /agents/assistant/models` aux simulations existantes dans la tâche du sélecteur. |
| `LLM_MODEL` d'un `.env` existant qui n'est pas au catalogue | Refus de démarrer avec un message clair (identifiants valides listés) ; `.env.example` mis à jour. |
| Flux avec un modèle qui ne diffuse pas : `AIMessage` complet au lieu de fragments | Traité par la route ; test dédié pour éviter un texte en double. |

---

## Remarques sur la spec

> **Modification du 2026-11-26 (décision de l'utilisateur)** : le modèle local du catalogue est `ollama:qwen3:1.7b` au lieu de `ollama:qwen3:8b`, faute d'espace disque pour le second. Comme `qwen3:8b` n'a jamais été livré (branche non fusionnée, aucune organisation ne le référence), l'entrée est **remplacée** et non marquée `retired` (P3 protège les entrées livrées). Un modèle plus petit appelle moins bien les outils : AC-41 reste exigé pour le modèle local (Q4) ; s'il échoue, on revient vers l'utilisateur. **Résultat (2026-11-27)** : échec de l'appel d'outil en T039 ; décision de l'utilisateur, « catalogue honnête » : l'entrée est déclarée sans la capacité `tools`, Q4 est révisée dans la spec (Claude seul exigé pour `done`, réponse simple seule pour le modèle local).

> **Validé par l'utilisateur le 2026-11-25** : plan, ADR-0004, permissions `models:read` / `models:manage` (choix du modèle sous `agents:use`), catalogue livré (Claude Opus 5.5, Gemini 3.5 Flash, GPT-5.5, Qwen3 8B, repli `gpt-oss:20b`), journal d'usage écrit après l'exécution, et remarques R1 à R13 telles que décrites ci-dessous.

Points trouvés en planifiant. La spec n'a pas été modifiée, à part son statut.

- **R1 (AC-15)** : la formulation suppose une table de règles (« créer une règle rattachée à Globex »). Le plan stocke les règles dans deux colonnes d'`organizations` (P8). Le test de fuite le traduit ainsi : lecture et mise à jour sans filtre limitées à Acme ; mise à jour visant Globex sans effet (0 ligne) ; insertion d'une organisation ou changement d'`id` vers Globex refusés par la politique (`WITH CHECK`) ; aucune suppression possible (pas de droit `DELETE`).
- **R2 (FR-11, FR-24)** : la spec ne dit pas si un modèle déjà autorisé puis devenu indisponible peut rester dans une nouvelle liste envoyée par l'Admin. Le plan l'accepte (seuls les modèles **ajoutés** doivent être disponibles) ; il refuse en revanche de **désigner comme défaut** un modèle non disponible (`model_not_available`).
- **R3 (FR-29)** : une entrée par exécution, écrite **après** l'exécution (pour porter le résultat). Un arrêt brutal du serveur pendant un appel ne laisse donc pas d'entrée. Une déconnexion du client donne le résultat `interrupted`, absent de la liste de la spec (réussite, erreur du fournisseur, refus) ; une erreur interne de l'agent donne `agent_error`.
- **R4 (FR-26)** : un dépassement de contexte ou un refus du modèle (catégories `context_overflow`, `refusal`) reçoivent le même message « momentanément indisponible », imprécis dans ces deux cas. Le journal garde la vraie catégorie.
- **R5 (FR-13)** : la ligne « voir les modèles utilisables et choisir le modèle » est portée par la permission existante `agents:use` (mêmes cases). Si la spec Création d'agents donne aux Invités des agents sans le choix du modèle, il faudra la séparer.
- **R6 (FR-9)** : pour les organisations existantes, « le modèle par défaut de la plateforme à ce moment-là » est la valeur figée dans la migration (`anthropic:claude-opus-5-5`), même si un opérateur avait réglé `LLM_MODEL` autrement.
- **R7 (FR-3)** : `LLM_MODEL` doit désormais être un identifiant du catalogue ; une chaîne quelconque acceptée par `init_chat_model` est refusée au démarrage. Changement de comportement pour l'opérateur.
- **R8 (FR-24, AC-27)** : « fournisseur déconfiguré puis reconfiguré » = redémarrage du serveur avec ou sans la clé (la configuration est lue au démarrage). Pas de rechargement à chaud.
- **R9 (FR-5)** : retirer un modèle = modifier le catalogue et redéployer. Il n'y a pas d'interrupteur à l'exécution (cohérent avec FR-3 et le hors-périmètre « gestion du catalogue par une interface »).
- **R10 (AC-6)** : `RunRequest` refuse **tout** champ inconnu, pas seulement les réglages de génération. Un client qui envoyait des champs en trop reçoit désormais 422.
- **R11 (FR-33, FR-26)** : `invoke` répond 503 `model_unavailable` pour une panne de fournisseur et garde 500 `agent_error` pour une erreur interne. Le flux porte la même distinction dans `error.code`.
- **R12 (FR-1)** : la description de chaque modèle est un texte français écrit dans le catalogue (contenu affiché tel quel), exception assumée à « les textes visibles vivent dans le frontend », pour qu'ajouter un modèle ne touche pas l'interface (exigence d'extensibilité).
- **R13 (FR-2, Q4)** : le modèle local livré a des capacités « outils, flux », sans « réflexion » (désactivée pour éviter les balises `<think>` et accélérer sur CPU). Le choix du modèle local dépend du résultat d'AC-41 sur le matériel du développeur.

---

## ADR créés

- **[ADR-0004](../../docs/adr/0004-passerelle-modeles.md) — Passerelle modèles, catalogue en code et intégrations LangChain par fournisseur** (statut : **accepté**, 2026-11-25). Il couvre le catalogue versionné et son état calculé sans réseau, les intégrations explicites par fournisseur derrière `get_chat_model(entry, settings)`, la décision unique `decide()`, les règles en colonnes d'`organizations` et le modèle figé des conversations, Ollama en profil compose. Il précise D11 de l'ADR-0002 sans la remettre en cause.

## Découpage indicatif (pour `/spec-tasks`)

1. **Pointe technique et socle LLM** : `uv add` des trois paquets, vérification des signatures et du faux serveur pour les quatre fournisseurs (Journal) ; `Settings` (clés, URL) ; paquet `app/core/llm/` (catalogue, fabrique, erreurs) ; catalogue de test, `FakeModels`, faux serveur ; `create_app(models, catalog)`, registre agent × modèle, `studio.py` ; contrôle AST (AC-1 unitaire, AC-2 unitaire, AC-4, AC-5, AC-29 unitaire, AC-34).
2. **Données** : migration 0003, `tables.py`, création d'organisation avec règles, `factories.py`, tests de migration et de fuite (AC-7, AC-10 base, AC-15).
3. **Permissions et règles** : `models:read` / `models:manage`, schémas `models.py`, `read_rules` / `update_rules`, routes `/organization/models`, audit `models.rules_updated`, matrice et protection des routes (AC-1 API, AC-2 API, AC-3, AC-8 à AC-14, AC-16 règles, AC-31).
4. **Décision et exécutions** : `decide()` / `usable_models()`, `GET /agents/{name}/models`, `RunRequest.model_id`, conversation avec modèle, `metadata` et `RunResponse` enrichis, erreurs de fournisseur et masquage, journal d'usage (AC-6, AC-16 à AC-30, AC-32, AC-33, AC-35, AC-36).
5. **Frontend** : `api.ts`, `models.ts`, `errors.ts`, sélecteur et chat, écran Modèles, onglet, libellés du journal (AC-37 à AC-39 et volets UI d'AC-1, AC-23, AC-26, AC-31).
6. **Modèle local et tests réels** : service compose `ollama`, `.env.example`, `README.md`, tests `live` par fournisseur (AC-41, AC-42).
7. **Documentation et vérification finale** : `architecture.md`, CLAUDE.md (racine, backend, frontend), ADR-0004 à passer en « accepté », `check.ps1` (AC-40).
