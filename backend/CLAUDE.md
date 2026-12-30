# Backend : conventions

Python 3.12 · FastAPI · LangGraph · deepagents · Docling · sentence-transformers (service d'embeddings seulement) · pgvector · uv. Toutes les commandes se lancent depuis `backend/`.

Ce fichier contient les règles à respecter dans toute modification. Les détails sont dans `docs/backend/`.

## À lire avant de toucher à…

| Sujet | Fichier (depuis la racine) |
|---|---|
| Où se trouve quoi dans `app/` et `tests/` | `docs/backend/structure.md` |
| Base de données, RLS, rôles Postgres, migrations, sessions, `SECURITY DEFINER` | `docs/backend/base-de-donnees.md` |
| Écrire ou lancer des tests (mondes, faux objets, marqueurs, Windows) | `docs/backend/tests.md` |
| Catalogue de modèles, `decide()`, confidentialité, tests `live` | `docs/backend/modeles.md` |
| Bases de connaissances, permissions `kb:*`, agent `rag`, citations | `docs/backend/bases-de-connaissances.md` |
| Worker, lecteur, service d'embeddings, modèles locaux | `docs/backend/ingestion.md` |
| Limites de dépense, coût d'un appel (ADR-0015) | `docs/backend/modeles.md`, `docs/backend/base-de-donnees.md` |
| Google Drive, Gmail et Agenda | `docs/backend/drive.md` |
| Serveurs MCP externes | `docs/backend/outils-externes.md` |
| Recherche hybride, contexte des passages, reclassement | `docs/backend/recherche.md` |
| Évaluations du RAG | `docs/backend/evaluations.md` |
| Agents configurés et partagés, accès des Invités | `docs/backend/agents-configures.md` |
| Workflows : exécution, validation, expiration (ADR-0016) | `docs/backend/regles.md`, `docs/backend/base-de-donnees.md` |
| Agents, checkpointer, LangGraph Studio, erreurs d'agent, dépendances | `docs/backend/regles.md` |

Lis le fichier du sujet **avant** la première modification, pas après un échec.

## Sécurité (jamais d'exception)

- **Permissions** : toute route déclare `require("perm")`, `require_authenticated("perm")`, `require_kb("kb:…")`, `require_agent("agent:…")` ou `require_workflow("workflow:…")`. Jamais de test de rôle ; les rôles ne sont nommés que dans `core/authz.py` et ses copies testées. Une route à plusieurs bases appelle `knowledge_bases.require_readable`.
- **Table d'organisation** : dans la **même** migration, `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques USING + WITH CHECK, droits minimaux, et son test de fuite dans `tests/db/test_isolation.py`. Clés étrangères composites `(organization_id, id)`.
- **Filtre explicite en plus du RLS** : chaque requête d'organisation filtre aussi `organization_id`. Une ressource d'une autre organisation, ou une base invisible, répond le même 404 qu'une ressource inexistante.
- **Contexte SQL** : une transaction par requête (`RequestDbDep`), contexte posé par `set_config(…, true)`. Jamais de `SET` de session (seule exception : la connexion dédiée du checkpointer).
- **SQL paramétré uniquement**, vecteurs et identifiants compris.
- **`SECURITY DEFINER`** : liste blanche fermée, `search_path` figé, `EXECUTE` révoqué de `PUBLIC` avant le changement de propriétaire.
- **Refus** : `db.record_denial(...)`, qui annule, journalise, puis lève l'`ApiError`.
- **Journaux** : aucun nom de document, passage, question, réponse, jeton, cookie, clé ni chemin Drive. Jamais `str(exc)` vers le client. Secrets comparés par `hmac.compare_digest`.
- **Filtrage avant le modèle** : l'appartenance aux bases se filtre dans la requête SQL. L'agent `rag` n'a aucun outil (`bind_tools` interdit), et tout texte de document est échappé dans `<passage …>`. `conversation_messages` ne contient jamais de passage ni de nom de document.
- **Agents configurés** : un agent ne donne jamais de droit. Ses bases se relisent à chaque message avec les droits de la personne qui interroge ; une base absente se dit par un nombre, jamais par un nom.
- **Workflows partagés** : un workflow ne donne jamais de droit. L'accès se relit sous le verrou du workflow, au lancement et à l'accord. Qui l'a reçu n'en voit pas les consignes ; son propriétaire n'apprend jamais qui l'a lancé.
- **Serveurs externes** : seul `app/tool_servers/` les joint, par une adresse IP publique vérifiée avec le nom TLS attendu, sans redirection ni réseau pendant une transaction. Les outils externes restent dans l'assistant principal ; chaque action exige la confirmation personnelle à usage unique. Aucun paramètre ni résultat dans un journal.
- **Drive** : seul `app/drive/` parle à Google Drive, à Gmail et à Google Agenda (`app/auth/google.py` pour la connexion). Tout chemin de lecture Drive passe par `services/drive_access.py`, avec les droits de **la personne qui lit** ; refus, erreur ou doute excluent. Sans `DriveReader`, la recherche ne rend aucun passage Drive. Rien n'indique à une personne qu'un document est exclu pour elle.
- **Gmail et Agenda** : autorisation personnelle en lecture seule de la personne qui lance (`gmail.readonly` ou `calendar.events.owned.readonly`, jamais ensemble), réglage de l'organisation et droits sur le modèle relus ; liste validée avant lecture du contenu. Aucun identifiant Google en clair, adresse, objet, titre, lieu, mot recherché, texte de courriel ou d'événement, référence chiffrée ni jeton dans un journal. Aucun lien, image ou pièce jointe chargé.
- **Copilote du navigateur (042)** : son lien (`Authorization`) n'ouvre que les routes `/copilot/…`, par `require_copilot` ou `require_linked`. Le texte, le titre et l'adresse d'une page ne vont ni en base ni dans un journal, et n'atteignent jamais l'étape de recherche. Agir (043) : le serveur propose (`agents/hands/`), ne fait rien et ne garde que des nombres.
- **LangSmith** : ne pas activer le traçage avec des documents réels.

## Architecture (vérifiée par des tests)

- **Modèles de conversation** : construits seulement par `get_chat_model(entry, settings)` ; les paquets des fournisseurs ne s'importent que sous `app/core/llm/` ; `init_chat_model` est interdit. `decide()` passe avant toute exécution, sans repli sur un autre modèle. Une entrée du catalogue n'est jamais supprimée (`retired=True`).
- **Dépenses** : un agent ne reçoit jamais un modèle nu, seulement un `MeteredModel` avec le compte de la personne qui demande. `spending.reserve` est la dernière étape de sa transaction, après tous les droits.
- **Réglages refusés par Opus 5.5** : `temperature`, `budget_tokens`, `thinking: disabled`, `tool_choice` forcé.
- **Modèles locaux** : l'API et le worker n'importent jamais `torch`, `sentence_transformers`, `transformers` ni `docling`. Seul le service d'embeddings charge bge-m3. Aucun téléchargement sans l'accord de l'utilisateur.
- **Prompt du RAG** : changer son texte impose de changer `RAG_PROMPT_VERSION`.
- **Horloge injectée** : jamais `now()` SQL ni `datetime.now()` pour décider. Les services reçoivent `now`.
- **Attentes longues** : aucune connexion ni verrou pendant l'appel à un modèle, à Google ou au service d'embeddings (`db.release()` avant, transactions courtes ensuite).
- **Async de bout en bout** dans les routes (`ainvoke`, `astream`).
- **Évaluations** : `tests/evaluations/` et `tests/missions/` sont des outils de test, sans route, table ni import depuis `app/`. Niveaux 2 et 3 : jamais sous pytest ni sans le code donné par l'utilisateur.

## Tests

- **Jamais deux `pytest` en même temps** : ils partagent `forge_test` (sauf `tests/run_parts.py`, une base par partie). La base Docker doit tourner.
- Aucun réseau, aucun vrai modèle : `FakeModels`, `FakeEmbedder`, `FakeReader`, faux Google. Mondes : `world`, `kb_world`, `drive_world`. Client : `client_for(app)`, jamais `TestClient(app)` nu.
- Marqueurs `live`, `models`, `infra` : à la demande, avec l'accord de l'utilisateur.
- **Garde vue rouge** : un test de garde doit d'abord échouer sur une mutation temporaire du code, restaurée, vérifiée par empreinte et notée au Journal de la tâche.
- Une nouvelle route rejoint les inventaires de `tests/route_requests.py` et de `test_no_route_writes_the_catalog`.

## Commandes et style

```powershell
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory   # --loop obligatoire sous Windows
uv run pytest tests/<dossier> -k <mot>          # tests ciblés pendant le travail
uv run ruff format . ; uv run ruff check --fix . ; uv run mypy
uv run alembic upgrade head                     # migrations : écrire upgrade ET downgrade
uv add <pkg>                                    # jamais pip install ; uv.lock est versionné
```

100 colonnes. Une bibliothèque importée par `app/` est une dépendance directe. Vérifie une signature de deepagents, langgraph, langchain ou Docling dans le paquet installé avant de l'utiliser.

- **Historique (014)** : auteur seul ; mémoire supprimée par cascade ; droits courants de tous
  les documents à la relecture ; titres calculés sans modèle. Aucun titre ni recherche dans les journaux.
- **Fichiers joints (017)** : visibles par leur auteur seul, cherchés seulement par `search.AttachedTo`.
  Une lecture de `documents` ou `chunks` hors d'une base justifie ce qu'elle en voit. Jamais dans l'audit ni l'usage.
- **Aperçus (028)** : toute lecture de `document_previews` passe par `previews.viewable` ou `preview_serving`.
  Droit de l'original relu à chaque image ; jamais vers un modèle.
