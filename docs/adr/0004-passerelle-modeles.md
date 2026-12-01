# ADR-0004 : Passerelle modèles, catalogue en code et intégrations LangChain par fournisseur

- **Statut** : accepté (2026-11-25, avec le plan de la spec 003)
- **Date** : 2026-11-25
- **Spec liée** : specs/003-passerelle-modeles
- **Précise** : ADR-0002, D11 (passerelle modèles). Ne remet en cause aucune décision de D11 : il fixe *comment* elle est mise en œuvre. Il remplace seulement la mention « une interface unique (langchain `init_chat_model`) » du « Pourquoi » de D11 par des intégrations explicites (point 2).

## Contexte

La spec 003 fait passer Forge d'un modèle unique (`LLM_MODEL`, Claude Opus 5.5) à quatre fournisseurs : Claude, Gemini, OpenAI et un modèle local. Chaque organisation autorise des modèles et choisit un défaut ; l'utilisateur choisit le modèle d'une conversation dans la liste permise. Plusieurs choix engagent les specs suivantes (bases de connaissances et niveaux de confidentialité, évaluations sur chaque modèle, agents configurables) :

1. où vit le catalogue et comment son état est calculé (sans appel réseau, FR-4) ;
2. comment les modèles de chaque fournisseur sont construits, avec des réglages fixés par la plateforme (FR-6), en gardant un seul point de construction (constitution V) ;
3. où est prise la décision « quel modèle pour cette exécution » (FR-30), que la spec Bases de connaissances devra enrichir ;
4. comment le modèle local est hébergé en développement (Windows, Docker).

## Décision

1. **Catalogue versionné dans le code**, dans le paquet `app.core.llm` (`catalog.py`) : un tuple immuable d'entrées `ModelEntry` (dataclasses figées) qui portent l'identifiant (`"<fournisseur>:<modèle>"`, même format que `LLM_MODEL`), le fournisseur, les capacités, la longueur de contexte, le coût indicatif, la destination des données, les réglages refusés et un drapeau `retired`. Une entrée n'est **jamais supprimée** : on la retire (`retired=True`). L'état d'une entrée (`available`, `provider_not_configured`, `retired`) est une **fonction pure** de l'entrée et de `Settings` : un fournisseur est « configuré » quand sa clé (ou, pour le modèle local, son URL) est présente. Aucun appel réseau.
2. **Une intégration LangChain dédiée par fournisseur**, instanciée explicitement dans `app.core.llm.get_chat_model(entry, settings)` : `ChatAnthropic` (`langchain-anthropic`), `ChatGoogleGenerativeAI` (`langchain-google-genai`), `ChatOpenAI` (`langchain-openai`, API Chat Completions) et `ChatOllama` (`langchain-ollama`). Ce module est le seul à importer ces paquets et à connaître les réglages de génération ; `init_chat_model` n'est plus utilisé. Les erreurs des fournisseurs sont classées par la hiérarchie `langchain_core.exceptions.ModelError`, complétée pour Ollama (`ollama.ResponseError`) et pour les erreurs de transport que `langchain-google-genai` n'enveloppe pas (connexion, délai : exceptions natives `ConnectionError` / `TimeoutError` de la chaîne de causes ; amendement du 2026-11-25 après la pointe T001, accepté par l'utilisateur) Ces exceptions natives ne sont classées que si la chaîne contient aussi une exception du transport d'un client de fournisseur (`httpx`, `httpcore`, `httpx2`, `httpcore2`, SDK `anthropic`, `openai`, `google.genai`, `ollama`, reconnue au module de sa classe) : un outil de l'agent qui échoue sur le réseau reste une erreur de l'agent (amendement du 2026-12-01, revue m1, T046 ; limite connue : un outil qui utiliserait lui-même `httpx` serait encore classé erreur de fournisseur). `ChatGoogleGenerativeAI` est construit avec `max_retries=3` (au plus 3 requêtes sur 429 / 5xx) : avec le défaut de 6, l'utilisateur attendrait environ 33 s avant le message « momentanément indisponible » (précision du 2026-12-01, revue m5).
3. **Une décision unique et pure**, `app.services.model_gateway.decide(...)`, qui combine les règles de l'organisation, le catalogue, la configuration, les capacités exigées par l'agent, le choix explicite de l'utilisateur et le modèle déjà fixé sur la conversation. Elle ne reçoit aucun contenu (message, prompt, sortie d'outil) : FR-22 est garanti par sa signature. Les routes d'agents l'appellent **avant** toute création de conversation et tout appel au modèle.
4. **Données** : les règles de l'organisation sont deux colonnes de `organizations` (`allowed_model_ids text[]`, `default_model_id text`), sous le RLS forcé existant, avec une contrainte `CHECK` pour les deux invariants de FR-10 ; le modèle d'une conversation est une colonne `conversations.model_id`, que `forge_app` ne peut pas modifier (pas de droit `UPDATE`) ; l'usage de chaque exécution est une entrée `agent.run` du journal d'audit existant.
5. **Modèle local** : Ollama, en service `docker compose` **optionnel** (profil `local-llm`), joint par `OLLAMA_BASE_URL`. Une installation native d'Ollama sous Windows convient tout autant (même URL).

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| Catalogue en base (table globale) | modifiable sans déploiement | une fonction exposée ou un accès SQL pour le modifier (FR-3 l'interdit) ; chaque entrée est une intégration testée, donc du code ; les tests paramétrés sur le catalogue (AC-5) ne verraient pas les entrées ajoutées en base |
| Catalogue en fichier de configuration (YAML, variable d'environnement) | séparé du code | même code de construction derrière ; une entrée mal saisie n'est vue qu'à l'exécution ; on ajoute un format et un chargeur pour quatre entrées |
| `init_chat_model("provider:model", **kwargs)` | une seule ligne pour tous les fournisseurs | exige les mêmes paquets d'intégration ; les `kwargs` ne sont pas typés et un réglage mal nommé peut finir dans `model_kwargs`, donc dans la requête (erreur 400) ; le choix du fournisseur est caché dans une chaîne, plus difficile à contrôler (AC-34) |
| Un routeur multi-fournisseurs externe (LiteLLM, OpenRouter) | une seule API, bascule et quotas intégrés | un service ou un intermédiaire de plus, une destination de données supplémentaire (OpenRouter), et une bascule automatique que FR-19 interdit |
| Ollama par son API compatible OpenAI (`ChatOpenAI` + `base_url`) | pas de paquet `langchain-ollama` | longueur de contexte non réglable par requête, séparation de la réflexion moins nette (balises `<think>` dans le texte selon les modèles), erreurs non distinguées |
| Règles dans une table dédiée (`organization_model_rules`) | une ligne par organisation, extensible | il faut insérer une ligne pour chaque organisation existante alors que `forge_owner` ne voit rien sous `FORCE ROW LEVEL SECURITY` (désactiver puis réactiver le RLS dans la migration) ; invariants inchangés ; une table de plus à protéger |
| Une ligne par modèle autorisé (`organization_models`) | relationnel « pur » | « au moins un » et « un seul défaut, parmi les autorisés » exigent des déclencheurs différés |
| Sonder les fournisseurs pour l'état « disponible » | détecte une panne | latence et coût à chaque affichage, dépendance à la disponibilité des fournisseurs (FR-4 l'écarte) |

## Conséquences

- **Plus facile** : ajouter un modèle d'un fournisseur déjà intégré = une entrée de catalogue (aucun agent touché) ; les tests paramétrés (réglages refusés, cohérence avec les profils de modèles des paquets LangChain) la couvrent automatiquement. La spec Bases de connaissances ajoutera une entrée (le niveau de confidentialité) à `decide()`, sans toucher aux agents.
- **Plus difficile** : retirer un modèle ou changer un prix exige un déploiement (assumé, FR-3). Reconfigurer un fournisseur (ajouter une clé) exige un redémarrage du serveur.
- **Trois dépendances directes de plus** (`langchain-google-genai`, déjà présente en transitive par deepagents, `langchain-openai`, `langchain-ollama`) dont les API évoluent vite : versions minimales fixées, signatures revérifiées à l'implémentation.
- **À surveiller** : la fiabilité des appels d'outils du modèle local (à mesurer, D11) ; le comportement de deepagents avec des modèles non Anthropic (couvert par des tests à transport simulé et par les tests `live`) ; les conditions de conservation des données de chaque fournisseur (une clé Gemini doit être d'un niveau payant pour que les données ne servent pas à l'entraînement) ; les prix indicatifs, à dater et à relire périodiquement.
- **Route d'accès** : Vertex AI (Claude et Gemini dans le périmètre GCP) reste à évaluer au déploiement (D11, D14). Ce sera un nouveau fournisseur du catalogue, donc de nouvelles entrées, pas un changement de cette décision.
