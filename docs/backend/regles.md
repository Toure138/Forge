# Règles générales, agents et Studio

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Règles
- `uv add` / `uv add --dev` uniquement. Le fichier `uv.lock` est versionné. Une bibliothèque importée par `app/` est une dépendance directe, même si elle est déjà installée en transitive (c'est le cas d'`anyio`, pour `CancelScope`, et de `docling-core`). `torch` et `torchvision` viennent de l'index CPU de PyTorch (`pytorch-cpu`, `explicit = true` dans `pyproject.toml`).
- Style : `ruff format` (100 colonnes) et `ruff check`, tous deux verts. `mypy` vert sur `app/`.
- Async de bout en bout dans les routes (`ainvoke` et `astream`, jamais `invoke` dans un handler).
- Aucune connexion ni verrou pendant l'appel au modèle ni pendant le calcul d'un vecteur : `stream` finit son travail en base avant de renvoyer la réponse, `invoke` appelle `db.release()` avant `ainvoke`, la recherche et `rag` appellent `db.release()` avant le service d'embeddings puis travaillent dans des transactions courtes (`organization_transaction`). Le journal d'usage (`model_gateway.record_run`) s'écrit **après**, une fois le compte fermé (`account.spent_micros` ne se lit qu'après `account.close()`) ; dans le flux, par la fin de `RunStream`, une seule fois, même s'il n'a jamais commencé.
- Erreurs d'agent, sur `forge.agents` (agent, mode, organisation, utilisateur, modèle, fournisseur ; jamais le message de l'utilisateur) : une erreur de fournisseur (`classify_provider_error` non nul) en `logger.error` **sans** `exc_info` (catégorie et nom de classe seulement), puis 503 / SSE `error` `model_unavailable` ; toute autre exception avec sa trace, sans le texte des exceptions (`exc_info=without_texts(exc)`, jamais `logger.exception`), puis 500 / SSE `error` `agent_error`. Jamais `str(exc)` vers le client. Pour `rag`, un `error` du flux n'est jamais suivi de `final`.
- **Analyste** (spec 012, ADR-0014) :
  - `AgentSpec.requires_approval` : `stream` prépare seulement un plan et `invoke` répond 422 `agent_requires_approval`. L'accord, le refus et l'arrêt sont dans `routes/analyses.py`, les flux dans `api/analysis_runs.py`.
  - Tout appel à un modèle passe par `Meter.call` (`test_only_the_meter_calls_a_model`), et toute lecture par `DocumentAccess`. Ne jamais appeler `ainvoke` dans `agents/blocks/` ni `agents/analyst/`.
  - Le graphe se lance avec `stream_mode=["custom", "values"]`, jamais `messages`, qui diffuserait les notes et le brouillon.
  - Deux essais par document ; `RETRY_PAUSE` (15 s) avant le second si le fournisseur est saturé ou injoignable. Une clé refusée n'est pas réessayée.
  - La fin d'une exécution s'écrit une seule fois, avec son entrée au journal d'usage (`_record` ou `_close`). `CallFailed` garde l'erreur du fournisseur comme cause : aucune trace n'est journalisée.
  - Limites de dépense (spec 013) : `Meter.call` laisse passer `SpendingError`, sans le compter ni le rejouer. La préparation a un `RunAccount` (une réserve par appel) ; l'analyse, un `PrepaidAccount`, réservé à l'accord sous l'identifiant de l'analyse et réglé avec la fin. Pendant l'analyse, `Meter` lit sa dépense dans ce compte : il s'arrête donc avant lui, et garde de quoi rédiger.
  - Un agent qui lance plusieurs appels à la fois déclare `AgentSpec.parallel_calls` : après un refus, son compte n'accepte plus aucun appel et laisse finir ceux qui sont partis.
  - Changer un texte de `agents/blocks/prompts.py` ou `agents/analyst/prompts.py` impose de changer sa version (`READ_`, `WRITE_`, `UNDERSTAND_`, `SELECT_PROMPT_VERSION`).
- **Missions** (specs 033 à 035, ADR-0026) :
  - Une nouvelle capacité se déclare dans `agents/capabilities/registry.py`, avec tout ce que `Declaration` exige ; `sends_out` n'a pas de valeur par défaut. Elle rejoint aussi `MissionCapability`, la contrainte de `missions`, `lib/api.ts` et `lib/missions.ts` (`test_mission_schemas.py` compare les trois premiers).
  - Un plan ne se répare jamais : `checked` rend un plan entier ou la liste de ses défauts (`MissionProblem`, liste fermée, sans texte du modèle).
  - Le contexte porte ce qu'un modèle ne choisit pas : bases, modèle, limites, étiquettes. Rien de tout cela ne vient du plan sans être contrôlé.
  - Les flux de l'Analyste et des Missions partagent `api/plan_runs.py` (paiement, fin unique, journal). Un défaut corrigé là l'est pour les deux.
  - Un nouvel agent de ce genre rejoint `services/person_runs.py` : une seule exécution au travail par personne.
  - Changer un texte de `agents/mission/prompts.py` impose de changer sa version.
  - Plusieurs tâches travaillent ensemble (`running.py`) : tout appel au modèle passe par `Meter`, qui compte ceux qui sont partis. Un état partagé change dans `_move` seulement ; ce qui dépend de l'ordre se range par position, jamais par heure d'arrivée.
  - Une nouvelle cause (`MissionCause`) rejoint `lib/api.ts`, `CAUSE_LABELS` et, si de nouvelles tâches peuvent la corriger, `MAY_BE_REVISED`. Une cause ne dit jamais qu'un droit a été perdu.
  - Rien de ce qu'écrit le modèle dans une révision ne sort du graphe : ni flux, ni base, ni journal. Seules les positions, les causes et les capacités en sortent.
  - **Calculs** (035) : `app/calculation/` ne parle ni à la base, ni à un modèle, ni au réseau, et ne tourne dans l'API que par `CalculatorProcess`. Une opération de plus se déclare dans `recipe.py` (contrôle), `engine.py` (calcul) et `words.py` (phrase), avec un libellé dans `auditFormat.ts`.
  - Un calcul ne se garde pas : on garde `KeptCalculation`, et `services/calculations.py` le refait. Tout échec y devient `OutOfReach`, sans raison. Une valeur, un nom de colonne ou une recette ne va dans aucun journal.
  - Un avis du modèle n'est lu que par `_doubted`, après les règles : il ne rend jamais complet ce qu'une règle refuse.
- **Fichiers d'un résultat** (spec 036) :
  - `app/result_files/` ne parle ni à la base, ni à un modèle, ni au réseau. Word et PowerPoint partent des mêmes blocs (`content.py`) : un nouveau genre de bloc se lit là, s'écrit dans `word.py` et `slides.py`, et se compare dans `check.py`.
  - Aucun fichier n'est gardé. `services/result_files.py` relit le résultat et ses sources avec les droits du moment ; un accès perdu refuse tout le fichier, sans dire lequel.
  - Un fichier est rouvert et comparé avant d'être rendu. Un défaut donne `result_file_failed`, jamais un fichier incomplet.
  - Toute route qui rend un tel fichier déclare `results:download`, suit `result_files_enabled` et écrit `result.file_made`. Un résultat d'un niveau inconnu est confidentiel : la mention est sur chaque page.
- **Web** (spec 037, ADR-0029) :
  - Seul `app/web/session.py` appelle le moteur et ouvre une page. Avant chaque appel, il relit le réglage, la permission et les sites, vérifie que l'adresse est connue, compte et paie.
  - Une capacité qui fait sortir quelque chose passe par `cleared` (`agents/mission/web.py`), avec les textes exacts. Ne jamais envoyer un texte qui n'est pas celui montré, ni l'écrire en base avant la fin : `missions.sending` ne tient que l'identifiant et la réponse.
  - Une page porte `WEB_BASE` et l'étiquette `public`. Toute liste de documents (lectures, journal, citations) l'écarte par `is_web`.
  - Une erreur du web porte un mot d'une liste fermée. Ni un mot cherché, ni une adresse, ni un site ne vont dans un journal ou une erreur.
- **Courriels, agenda et outil externe dans une Mission** (spec 044, ADR-0033) :
  - `services/outside.py` garde tout en mémoire, le temps de l'exécution, et le sert comme des documents (`OutsideAccess`). Leurs bases sont réservées : toute liste de documents les écarte par `is_outside`.
  - Une condition d'un service se lit dans `mission_services`, jamais ailleurs : `offered` pour le plan, `now` pour ce qui attend, et de nouveau à chaque usage.
  - Un appel passe par `may_call` (`capabilities/labels.py`), avant l'accord **et** après, avec `Work.label_now` : un niveau a pu monter entre les deux. Ce qui est montré est le texte exact qui part (`checked_calls`).
  - Rien n'est lu avant l'accord sur la liste. En base ne vont que l'extrait cité d'un outil et la référence scellée d'un courriel ou d'un événement (`KeptOutside`).
  - Une nouvelle sortie, ou une nouvelle source privée, rejoint `tests/agents/test_mission_exits.py`, qui essaie toutes les paires.
  - Les consignes « web » sont des variantes à part (`mission-*-web-v1`) : sans web, le modèle reçoit exactement les anciennes.
- **Courriels** (spec 041, ADR-0034) :
  - Seul `email_batches.confirm` fait passer un lot à « sending », et seul `email_sending` appelle `GmailSend.send`. Ne jamais répéter un appel, ni envoyer avant d'avoir validé la réservation en base.
  - Le modèle n'écrit qu'un texte à compléter. Une adresse, un nom ou un montant vient de `outgoing/batch.py`, jamais d'une réponse du modèle.
  - Toute condition d'envoi se relit dans `_why_not`, avant chaque message ; une nouvelle condition va là **et** dans `_confirm`.
  - Toute réponse passe par `view` : elle cache les textes à qui ne lit plus une base du plan.
- **Envois selon une règle** (spec 045, ADR-0035) :
  - Seul `email_rules.settle` crée un lot qui part sans clic. `judged` réécrit chaque message à partir des lignes et ne laisse partir que l'identique : ne jamais faire confiance à ce qui a rempli le lot.
  - Un genre (`is_of_kind`) refuse dans le doute : un nom tout en minuscules, un nom de fichier ou une adresse IP attendent un clic. En ajouter un, ou en élargir un, est une décision de sécurité.
  - Une nouvelle condition va dans `_held` ou `_settle` (au lancement) **et** dans `why_not` (avant chaque message).
  - Ce qu'une règle suspendue n'a pas envoyé revient au lot ordinaire (`give_back`) ; ce qu'une personne arrête ne revient pas.
  - Le texte d'une règle ne sort que par `mine`, pour sa personne. Un administrateur n'a que `OrganizationRule`.
- **Choix automatique** (spec 038, ADR-0030) :
  - Le modèle relève des faits, le code choisit. Ne jamais ajouter à `RecordFacts` un champ de texte, de mode ou de modèle.
  - Changer `choose()` impose de changer `RULES_VERSION` : le journal dit quelle règle a servi.
  - Un rang n'est qu'une demande à `decide()`. Ne jamais remplacer en silence un modèle refusé.
  - Dans une Mission, le modèle d'une tâche vient de `Crew` et `strength_of` ; un coût se calcule avec l'équipe, second essai compris.
- **Méthodes** (spec 039) :
  - Une ligne de `workflows` a des étapes **ou** une méthode, jamais les deux. Toute requête sur un workflow ordinaire écarte les méthodes, et l'inverse.
  - Le corps d'une création ou d'un changement ne porte que des textes, des variables et des bases. Capacités, dépendances et limites viennent du plan gardé.
  - Un nouveau texte de tâche rejoint `method_texts` (nettoyage) et `services/missions.view` (caché à qui a reçu la méthode).
  - Une réponse se met à sa place par `method_plans`, jamais par un modèle.
- **Workflows** (specs 018 et 020, ADR-0013 et ADR-0016) :
  - L'agent `workflow` a `listed=False` : absent de `/agents`, et `invoke` ou `stream` y répondent comme pour un agent inconnu. Il ne se lance que par `routes/workflows.py` et `routes/workflow_runs.py` ; ses flux sont dans `api/workflow_streams.py`.
  - Une nouvelle étape réutilise `agents/blocks/` : tout appel passe par `Meter.call`, toute lecture par `DocumentAccess`. Jamais de copie d'un bloc.
  - Le résultat du graphe contient des textes : seul `outcome` en sort (`OUTPUT_KEYS`). Aucune trace n'est journalisée, seulement des noms de classe.
  - Consigne, nom d'étape, réponse, document et texte précédent sont des données : chacun reste échappé dans sa zone (`agents/workflow/prompts.py`). Changer ces textes impose de changer leur version.
  - Gmail (spec 023, ADR-0019) : Chercher choisit les bases ou les courriels ; en mode `mail`, zéro base et une période explicite. Faire valider puis Lire sont obligatoires après Chercher. Aucun LLM n'intervient dans la recherche ; le texte des seuls courriels approuvés passe ensuite par le même découpage et les blocs existants. L'autorisation et le niveau de confidentialité sont relus avant chaque appel au modèle et à l'accord, avec les droits de la personne qui lance. Les propositions de la 021 ne peuvent produire ce mode.
  - Agenda (spec 029, ADR-0032) : `mode: "calendar"`, zéro base, une période de la liste fermée, mêmes étapes obligatoires que pour Gmail. Toute règle ajoutée à l'un s'ajoute à l'autre.
  - Une fin s'écrit une seule fois, même si la ligne a disparu avec son workflow : le flux garde en mémoire ce qu'il faut pour rendre le budget et journaliser.
  - L'accord ne reprend que ce qui était affiché, pour l'étape affichée. Il relit la permission, l'accès au workflow, les bases et le modèle.
  - Toute route d'**un** workflow déclare `require_workflow("workflow:launch" | "workflow:manage" | "workflow:delete" | "workflow:assign_owner")`. Trois lecteurs, trois schémas, trois requêtes : `WorkflowSummary` (qui peut lancer), `WorkflowDetail` (propriétaire), `WorkflowAdminItem` (administrateur). Un champ ajouté à l'un ne passe jamais dans l'autre.
  - Aucune réponse de partage, de retrait, de suppression ou de désignation ne parle d'exécutions, même par un nombre.
- **Propositions de workflow** (spec 021) :
  - L'agent `workflow-proposal` a `listed=False` et ne se lance que par `routes/workflow_proposals.py`. Son outil est seulement décrit au modèle : il est lu et contrôlé, jamais exécuté, et `tool_choice` n'est pas forcé.
  - `AnswerNeed` refuse tout champ inconnu, puis `WorkflowContent` et `broken_rule` s'appliquent. Un défaut rejette toute la réponse : ne jamais en garder une partie, ni la réparer. Seule exception : « Faire valider » ajouté avant Lire.
  - Rien d'autre que le besoin n'entre dans le message : ni l'organisation, ni la personne, ni une base. Le besoin reste échappé dans sa zone ; changer les consignes impose de changer leur version.
  - Le maximum annoncé vaut pour le plus long besoin possible et deux appels. La page renvoie ce montant ; s'il a augmenté, la demande est refusée avant tout appel.
- **Codes et formules d'une réponse** (spec 025) : `rag/zones.py` dit où ils sont, et l'interface a le même lecteur (`answer/zones.ts`). Changer la règle impose de changer les deux et `frontend/src/features/answer/zones.cases.json`, lu par les deux suites de tests (`tests/agents/test_zones.py` dit comment refaire les cas). `verify_citations` n'écrit jamais dans une zone : un vrai identifiant y est retiré et son `[n]` placé juste après. Invariant : tout `[n]` hors zone a été écrit par le serveur ; il relit son propre résultat pour le garantir.
- **Réponses arrêtées** (spec 025) : `conversations.history(…)` écarte `stopped_answer_ids` dans la requête SQL. Ne jamais dire au client si un identifiant existe, ni l'écrire dans un journal.
- **Graphiques d'une réponse** (spec 027) : `services/answer_blocks.blocks_of` est leur seul auteur. Il reçoit le texte vérifié et les `Citation` complètes, **avant** `shown_sources`, qui en retire le texte.
  - Dans le doute, rien n'est dessiné : nombre à deux lectures, unité contradictoire ou case illisible refusent toute la colonne. Assouplir `rag/numbers.py` ou `rag/tables.py` peut faire dessiner un chiffre faux.
  - `rag/tables.py` et le lecteur de l'interface passent les mêmes cas (`frontend/src/features/answer/tables.cases.json`). Changer l'un impose de changer les cas et l'autre.
  - Le contrat (`schemas/answer_blocks.py`) a deux miroirs : `frontend/src/lib/api.ts` et `answer/chartOf.ts`. Une nouvelle vue ou une nouvelle limite change les trois.
  - `TABLE_RULE` et `TABLE_REMINDER` (« Répondre avec un tableau ») sont fixes : aucun texte d'une personne ou d'un document n'y entre. Un tableau est la règle, même pour des faits sans chiffres ; un fait unique est l'exception. Changer ces textes impose de changer `TABLE_RULE_VERSION`. Sans le bouton, les messages restent les mêmes, octet pour octet.
  - Limites : une échelle écrite loin du nombre dans le passage (« montants en milliers d'euros », une page plus haut) n'est pas vue ; un mot inconnu du passage compte comme une unité absente (« 12 litres » justifie « 12 kg »).
- Les API de deepagents, langgraph, langchain et Docling évoluent vite. Vérifie une signature avec `uv run python -c "import inspect, deepagents; print(inspect.signature(deepagents.create_deep_agent))"`.
- Le checkpointer de `assistant` est un `AsyncPostgresSaver` créé **par exécution** (`app/agents/checkpoints.py`) : une connexion dédiée `forge_app`, hors du pool, avec le contexte RLS de l'utilisateur et de l'organisation, fermée à la fin de l'exécution (même en cas d'annulation), sous le verrou du checkpointer : fermer pendant sa dernière écriture arrête la boucle d'événements sous Windows. Un flux d'agent se rend par `RunStream` (`app/api/events.py`), jamais par `EventSourceResponse` nu : anyio répéterait l'annulation et LangGraph laisserait courir l'appel au modèle. Le registre compile les graphes sans checkpointer ; la route fait `graph.copy(update={"checkpointer": saver})`, et exécute avec `durability="sync"`. Le RAG n'en a pas (`persistence="messages"`) : son état contient le texte des passages. La clé de checkpoint est `f"{organization_id}/{user_id}/{conversation_id}"`, et la table `conversations` (RLS organisation + propriétaire) décide qui peut reprendre une conversation. Les graphes de `studio.py` n'en ont pas : le serveur LangGraph gère la persistance.
- **LangGraph Studio** : lancer `$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev`. Sans la première variable, la CLI envoie une statistique d'usage ; sans la seconde, le serveur interroge pypi.org pour vérifier sa version. Elles sont lues par la CLI et le serveur au lancement : les poser dans le shell, pas dans `.env`. `rag_graph` et `analyst_graph` se visualisent mais ne s'exécutent pas dans Studio : à `rag_graph`, il faut un `RagContext` (recherche liée à une organisation, à un utilisateur, à des bases et au vecteur de la question) que Studio ne fournit pas ; sans lui, `RetrievalError` (ou `TypeError` de LangGraph pour un contexte donné en dictionnaire) avant tout appel au modèle.
- Le traçage LangSmith s'active par `.env` (`LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`), sans modification de code. Il ferait sortir les passages des documents et les besoins décrits (spec 021) : ne pas l'activer avec des données réelles.

- **Serveurs MCP externes** (spec 024) : appliquer [outils-externes.md](outils-externes.md) ; réseau dans `app/tool_servers/` seulement, aucun appel dans une transaction, confirmation personnelle consommée avant un outil d’action, aucune donnée d’appel dans les journaux. Les outils restent dans l’assistant principal.

## Historique personnel (014)

Les schémas de l'historique ferment les champs ; une réponse hidden, stopped ou none ne porte
aucun contenu. Les fondations n'ajoutent aucune route. La phase de lecture ajoutera ClosedModel,
qui refusera tout appel au fournisseur ; la phase d'exécution transformera ConversationGone en
erreur fermée conversation_deleted. Ne jamais journaliser de contenu en cas de suppression.
