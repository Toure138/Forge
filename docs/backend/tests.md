# Tests du backend

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Windows, base de données et tests (spec 001)
- psycopg async refuse la boucle Proactor de Windows. Lancer l'API avec `uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory` (c'est ce que fait `scripts/dev.ps1`). Sans `--loop`, l'application refuse de démarrer avec un message explicite.
- `pytest` exige la base Docker (`docker compose up -d db` depuis la racine) et les rôles de la 004 (`check.ps1` rejoue le script SQL) : les tests de base échouent, ils ne sont jamais sautés.
- Tests async : le hook `pytest_asyncio_loop_factories` de `tests/conftest.py` (défini sous `win32` seulement) les fait tourner sur une boucle selector. Ne pas surcharger `event_loop_policy` (déprécié).
- Client HTTP de test : `client_for(app)` de `tests/conftest.py` (https, boucle selector) ; jamais `TestClient(app)` nu pour une app qui touche la base. Réglages de test : `settings_for_tests(**overrides)`.
- Une fixture autouse bloque toute connexion réseau hors de la boucle locale (`NetworkBlockedError`), sauf pour les tests `live`. Pour tester un vrai client LangChain, pointer `*_BASE_URL` / `OLLAMA_BASE_URL` sur un `FakeProviderServer` (le faire répondre 400, 401, 403 ou 404 : sur 429 et 5xx, les SDK réessaient et le test ralentit).
- Ne lance jamais deux `pytest` en même temps : ils partagent `forge_test` et se vident mutuellement les tables. Seule exception, `uv run python -m tests.run_parts` (`tests/run_parts.py`, lancé par `check.ps1`) : la suite entière en trois parties simultanées, chacune sur sa base (`forge_test`, puis deux bases `forge_tmp_check_*` créées au début et supprimées à la fin). Un nouveau fichier de test rejoint une partie tout seul. Un test qui mesure une durée proche de sa limite va dans `ALONE` : il tourne seul, une fois les parties finies. Un test qui vérifie le nom de sa base doit être dans `ON_FORGE_TEST`. Si la mémoire manque : `.\scripts\check.ps1 -OneByOne`.
- **Série réduite**, à la demande seulement : `.\scripts\check.ps1 -Phase -Tests <fichiers ou dossiers sous tests/>` lance les fichiers de `SECURITY` (`tests/run_parts.py`), toujours, et ceux nommés. Un nom sans test est refusé. Un nouveau fichier de tests de droits, de fuite, d'injection ou de journaux rejoint `SECURITY`. Quand lancer quoi : `CLAUDE.md`, « Quand tester quoi ».
- Tests d'API multi-utilisateurs : fixture `world` (`tests/factories.py`, Acme : Alice Propriétaire, Bob Admin, Carole Membre, Dave Invité ; Globex : Gina Propriétaire). `world.client_as(world.bob, world.acme)` = navigateur de Bob dans Acme (une application par appel). `world.audit(org)`, `world.role_of(org, person)`, `world.execute(org, sql, ...)` lisent et écrivent en `forge_app` sous contexte. Après un `clock.advance` au-delà des durées de session : `world.renew_sessions()` puis de nouveaux `client_as`. Après une écriture du test sur `pg_app` : `pg_app.commit()`.

## Tester un agent sans LLM
```python
from langchain_core.messages import AIMessage

def test_agent_calls_tool(member_client):
    call = AIMessage(content="", tool_calls=[{"name": "my_tool", "args": {"x": 1}, "id": "c1"}])
    client = member_client(call, "Réponse finale")  # réponses successives du modèle
    res = client.post("/api/agents/<nom>/invoke", json={"message": "..."})
    assert res.json()["output"] == "Réponse finale"
```
Le faux modèle renvoie les messages scriptés dans l'ordre. Prévois une réponse par tour de modèle, sous-agents compris.
Les routes d'agents exigent `agents:use` dans l'organisation active (spec 001) : `member_client(*replies)` est Carole, Membre d'Acme, connectée (fixture `world`) ; pour une autre personne, `world.client_as(person, org, replies=[...])`. `make_client(*replies)` reste anonyme (santé seulement).
Par modèle : `models = FakeModels(by_model={"google_genai:gemini-test": [...], "openai:gpt-test": ModelConnectionError(...)})`, puis `world.client_as(person, org, models=models)` ; `models.calls` liste les identifiants appelés, tour par tour, `models.built` les modèles construits et `models.received` les messages reçus. Une application de test utilise `TEST_CATALOG` (quatre fournisseurs, une entrée retirée, une entrée sans outils) ; `catalog=TEST_CATALOG_V2` ou `retired(TEST_CATALOG, id)` pour un autre catalogue, `settings={"google_api_key": None}` pour un fournisseur non configuré.

Agent `rag` : une conversation démarre avec `knowledge_base_ids` (1 à 10 bases lisibles), sur un monde `kb_world` dont les documents sont indexés par `world.indexed_document(...)`. Le faux modèle reçoit les passages dans `<documents>` et doit citer leur identifiant court (`[a1b2c3d4]`, `citations.short_id`) pour qu'une citation soit gardée.

## Tests de la spec 004
- **`kb_world`** : le `world` plus Eve (Membre d'Acme) et les bases de référence « Contrats » (Acme : Carole Propriétaire de base, Eve Lectrice), « RH » (Acme, confidentielle : Alice) et « Ventes » (Globex : Gina). `populate()` n'est pas modifié : les tests des specs 001 et 003 gardent leur monde.
- **Aides du monde** : `world.kb(name, org, level, members={personne: rôle})` ; `world.document(kb, name, status, reason, …)` (ligne seule) ; `world.indexed_document(kb, ["texte" | Block(text, heading_path, page, …)], …)` (document `indexed` et ses passages, vecteurs de `world.embedder`) ; `world.original(document)` (original posé dans `world.store`, un `OriginalStore` dans `tmp_path`, jamais `data/`) ; `world.worker_query(org, sql, …)` / `world.worker_execute(…)` (en `forge_worker` sous contexte) ; `world.client_as(…, embedder=…)` (par défaut `world.embedder`). Fixture `pg_worker` pour une connexion `forge_worker` brute.
- **`FakeEmbedder`** (`tests/fakes/embedder.py`) : 1 024 dimensions, sac de mots haché (`blake2b`) et normé, identique d'un processus à l'autre ; `overrides` impose le vecteur d'un texte (cas « le passage le plus proche est dans une base interdite ») ; indisponible sur demande. Tous les tests, sauf `models`, l'injectent : jamais le vrai service.
- **`FakeReader`** (`tests/fakes/reader.py`) : reconnaît un fichier par le SHA-256 de son contenu et rend ce que le test a scripté (`ParsedDocument`, `ReadError`, `blocked`, `pages(n)`, `crash`, `never_ends`, `gated`, `connects`, `raises`, `probe`) ; un contenu non scripté lève `UnscriptedContent`. Pour l'enfant réel (`runner="process"`) : `"tests.fakes.reader:create_scripted"`. Fichiers d'entrée : `tests/fakes/files.py` (petits PDF, PNG, JPEG, TIFF, DOCX, PPTX, XLSX, TXT, Markdown, CSV, HTML valides, distincts par `seed`), `tests/fakes/zips.py` (archives forgées : bombes, tailles qui mentent), `tests/fakes/encrypted_pdf.py` (`pypdf`, dépendance de développement).
- **Worker de test** (`tests/ingestion/conftest.py`, fonctions importables) : `run_worker_until_idle(world, reader=…)`, `worker_session(world, reader=…)`, `worker_in_background(world, reader=…)`, `wait_until(predicate)`. Le vrai `Worker`, sur `forge_test` en `forge_worker`, horloge et magasin du monde ; aucun processus ne survit au test.
- **Marqueurs à la demande**, jamais lancés par `check.ps1` : `live` (`RUN_LIVE=1`), `infra` (`RUN_INFRA=1`), `models` (`RUN_MODELS=1` : vrais Docling, OCR et bge-m3 de `data/models/`). Seule la valeur « 1 » vaut accord ; un test qui en porte deux exige les deux variables. Le crochet de collecte lit `item.get_closest_marker(marker)`, jamais les mots-clés (un identifiant `[live]` ou un dossier `models/` en est un). `tests/test_markers.py` le vérifie.
- **Tests `models`** : `$env:RUN_MODELS=1; uv run pytest -m models`, sur le poste de l'utilisateur, avec son accord (plusieurs minutes, Docker et `forge_test`, modèles installés). **Aucun modèle Ollama chargé pendant qu'ils indexent** (`ollama ps` vide). Mémoire disponible au départ : au moins ≈ 2,5 Gio pour les tests du lecteur et de bge-m3 (T037-T038), ≈ 4 Gio pour `test_local_models.py` de T073 (bge-m3 dans le service et l'enfant Docling chargés ensemble).
- **Marqueur `infra`** : posé **test par test** (`@pytest.mark.infra`), jamais au module, dans `tests/infra/test_dev_environment.py` : les lectures statiques de `scripts/dev.ps1` (fenêtres du service et du worker, `-DbOnly`) n'ont pas de marqueur et tournent dans `check.ps1`. `test_only_static_readings_are_unmarked` échoue si un nouveau test n'est ni statique ni marqué.
- **Corpus** (`tests/corpus/`) : fichiers entièrement fictifs (Acme, Globex, `example.com`), chacun recensé dans `INVENTORY.md` avec son origine (`tests/test_corpus_inventory.py` : fichier non recensé, taille bornée à 2 Mio). Les fichiers sont générés de façon déterministe : `uv run python -m tests.corpus.generate_corpus` (depuis `backend/`) les reproduit octet pour octet dans l'environnement de `uv.lock` ; une montée de version de Pillow, python-docx, python-pptx, openpyxl ou pypdf peut demander de les régénérer (`test_generator_reproduces_the_corpus` donne la commande). `.gitattributes` du corpus garde PDF, PNG et paquets OOXML en `binary`. Les constantes (`TEXT_PDF`, `SCANNED_PDF`, `SCAN_REFERENCE`, `INJECTION_TXT`…) servent aux tests `models` et `live`.
- **Garde vue rouge** : un test de garde (introspection, analyse de code, isolation déjà assurée par le RLS) se voit d'abord échouer sur un cas synthétique ou par une mutation temporaire du code, restaurée et vérifiée ensuite (empreinte), notée au Journal de la tâche.

## Tests de l'Analyste (spec 012)
- **Aides** : `tests/api/analyst.py` (`Worker`, modèle qui cherche, choisit, lit et rédige ; `ask`, `approve`, `events_of`, `data_of`, `rows`, `runs`, `allow`) pour les tests d'API ; `tests/agents/bench.py` pour les parties et le graphe, sans API.
- **Pause** : mettre `limits.RETRY_PAUSE` à zéro quand un faux modèle lève une erreur de fournisseur, sinon le test attend 15 s.
- **Parties** : `test_blocks_alone.py` prouve que chaque partie refuse par elle-même. Une nouvelle partie y ajoute sa ligne.
- **Contenu** : `test_analyst_logs.py` cherche un mot inventé par sorte de texte dans toutes les tables et tous les journaux. Complète-le pour tout nouveau texte ou toute nouvelle trace.
- **Routes** : une nouvelle route rejoint aussi la liste de `tests/db/test_db_roles.py` (`ROUTES_ADDED_BY_012`).

## Tests des Missions (specs 033 à 035)
- **Aides** : `tests/api/missions.py` (`MissionWorker`, modèle qui prépare, lit et rédige ; `ask`, `plan_of`, `approve`) ; `tests/agents/missions.py` pour le graphe, sans API.
- **Contenu et droits** : `test_mission_logs.py` et `test_mission_rights.py`, dans `SECURITY`. Un nouveau texte d'une Mission rejoint le premier.
- **Deux Missions au même instant** n'ont pas d'ordre : avance l'horloge entre deux messages.
- **Tâches ensemble** (034) : l'ordre d'arrivée n'est pas fixé. Un test qui en dépend prend `parallel=1` (graphe) ou `missions_parallel=1` (API).
- **Éléments attendus** (034) : `writer` dit que son texte les contient tous, donc un texte intermédiaire arrête la Mission en avance. Pour l'éviter, retire ses lignes `@n`.
- **Calculs** (035) : `tests/api/calculations.py` (`Sales`, un fichier et une Mission qui le calcule) ; `create_test_app` calcule dans le même processus (`InPlace`), et seul `tests/calculation/test_process.py` lance le vrai enfant. Un tableau de test a son original : `world.original(document)`. Une colonne n'est de nombres que si presque toutes ses cellules en sont.
- **Banc** : quatre variantes des Missions, avec et sans parallèle, avec et sans vérification (`tests/missions/modes.py`).

## Tests des fichiers d'un résultat (spec 036)
- **Aides** : `tests/api/result_files.py` (`mission_result`, `analyst_result`, `word_of`, `deck_of`). Les fichiers s'ouvrent avec `python-docx` et `python-pptx` ; Word et PowerPoint ne sont essayés qu'à la main.
- **Droits et journaux** : `test_result_file_rights.py` et `test_result_file_logs.py`, dans `SECURITY`. Une route de fichier rejoint `RESULT_FILE_ROUTES` (`test_route_protection.py`).

## Tests du web (spec 037)
- **Rien ne sort** : `tests/web/sites.py` donne un moteur (`FakeEngine`) et des sites (`Sites`) qui n'existent pas, avec leur DNS. `asked` et `opened` disent ce qui est vraiment parti : c'est eux qu'un test compare, pas l'écran.
- **Par l'API** : `open_the_web` (`tests/api/missions.py`). L'accord se joue avec `Stage` (`test_mission_sending.py`).
- **Sécurité**, dans `SECURITY` : adresses et pages (`tests/web/`), accord, réglage, journaux (`test_web_logs.py`). Une nouvelle sortie rejoint ces tests.

## Tests des données publiques (spec 051)
- **Rien ne sort** : `tests/fakes/public_data.py` (`FakePublicData`), que `create_test_app` donne toujours à l'application. `sent` et `requests` disent ce qui est vraiment parti. Ses textes ont la forme de ceux du vrai service (version 1.30.0) : si elle change, `reading.py` répond « illisible », jamais un champ faux.

## Tests des bases de données (spec 052)

- **Une vraie base, fictive** : `tests/fakes/shop.py` crée le schéma `shop_of_tests` dans `forge_test` et le lit avec `forge_self_reader`, emprunté par une option de libpq. Les rôles refusés sont prouvés avec `forge_app`, `forge_worker` et `forge_owner`.
- TLS, `BYPASSRLS` et les règles de Supabase demandent un serveur à part : prouvés à la main, voir `specs/052-bases-de-donnees/review.md`.

## Tests d'un fichier de Drive dans une discussion (spec 053)

- **Rien ne sort** : `FakeDrive` (`tests/fakes/drive.py`). `requests_by(email)` dit qui a demandé quoi ; `unshare`, `revoke_access` et `set_content` jouent un partage retiré et une nouvelle version. `name contains` y cherche des débuts de mots, comme le vrai.

## Tests du registre MCP et de la démonstration (spec 054)

- **Rien ne sort** : `FakeRegistry` (`tests/fakes/registry.py`) sert des pages de la forme du vrai registre ; `asked()` dit ce qui a été demandé. Sans `registry=`, un worker de test ne l'appelle jamais.
- **Démonstration** : `tests/demo/serve.py` sert la vraie application sur `forge_tmp_demo_<port>`, une base créée puis détruite. Ce n'est pas un test de `pytest` ; `scripts/demo.ps1` la lance.

## Tests des services d'une Mission (spec 044)
- **Rien ne sort** : sans l'API, `tests/agents/services.py` donne une boîte et un serveur qui n'existent pas ; par l'API, `ServiceDesk` (`tests/api/services.py`), avec le faux Google et un faux serveur MCP. `sent`, `calls` et `emails_read` disent ce qui est vraiment parti ou a été lu.
- **Toutes les paires** entrée privée et sortie : `tests/agents/test_mission_exits.py`. `test_what_leaves_forge_is_known` échoue si une capacité qui envoie n'y est pas.
- **Sécurité**, dans `SECURITY` : sorties, conditions perdues, sources, dépôt, injection et journaux.

## Tests des courriels (spec 041)
- **Aide** : `EmailDesk` (`tests/api/emails.py`), une Mission faite et son lot, avec le faux Gmail. `delivered` dit ce qui est vraiment arrivé, `row` ce qui reste en base, `journal` ce qui est journalisé.
- **Sécurité**, dans `SECURITY` : lot, envoi, expiration, journaux. Une nouvelle condition d'envoi rejoint `REFUSED` (confirmation) et `test_what_is_lost_on_the_way_stops_the_rest` (en route).
- **Règles** (spec 045) : `RuleDesk` (`tests/api/email_rules.py`), une méthode, deux lots envoyés à la main et un troisième qui attend ; `activated` donne une règle active. Une nouvelle cause de suspension rejoint `UNUSUAL`, une nouvelle façon d'arrêter `STOPS`.

## Tests du choix automatique (spec 038)
- **Aides** : `tests/fakes/catalog.py` (`FREE_CATALOG`, trois modèles gratuits rangés). Les faits d'une demande se donnent au faux modèle, jamais au vrai.
- **Banc** : modes `automatic*` et `single-*` (`tests/missions/modes.py`), 40 demandes (`requests`) et 5 longues conversations (`conversations`).

## Tests des méthodes (spec 039)
- **Aides** : `tests/api/methods.py` (une Mission réussie, son brouillon, `launched`).
- **Sécurité**, dans `SECURITY` : `test_method_rights.py` (méthode reçue, droits perdus), `test_method_logs.py`.
- **Banc** : mode `replayed`, une Mission `multi` rejouée sans nouvelle préparation, à partir des textes du brouillon tels quels.

## Tests des workflows (specs 018, 019 et 020)
- **Aides** : `tests/api/workflow.py` pour les tests d'API ; `tests/agents/bench.py` pour les étapes, sans API.
- **Partage** (sous `tests/api/`) : `test_workflow_sharing.py` (partager, lancer, ce que voit chacun), `test_workflow_withdrawal.py` (perte de l'accès), `test_workflow_administration.py` (gestion), `test_workflow_departures.py` (départ et retour), `test_workflow_crashes.py` (arrêt du serveur).
- **Exemples** (019) : `test_workflow_examples.py` compare `examples.json` aux tableaux de la spec ; `api/test_workflow_examples.py` les lance et prouve qu'ils n'accordent rien. L'essai avec un vrai modèle, `live/test_workflow_examples_live.py`, a sa répétition gratuite : `test_workflow_trial.py`.
- **Actions simultanées** : `tests/services/test_workflow_concurrency.py` utilise de vraies connexions. L'ordre se prouve en observant qui bloque qui, jamais par une attente fixe, et chaque test a un délai maximal.
- **Contenu et droits** : une nouvelle sorte de texte rejoint `test_workflow_logs.py` (un mot inventé par sorte), `test_workflow_injection.py` (une origine de plus) et `test_workflow_rights.py`.
- **Repères secrets** : un mot impossible dans un identifiant, par exemple « zanzibar ». Jamais seulement des chiffres ou des lettres de a à f : un UUID tiré au hasard peut les contenir et rendre le test instable.
- **Routes** : une nouvelle route rejoint aussi l'inventaire `ROUTES_ADDED_BY_…` de sa spec (`tests/evaluations/test_surface.py`).

## Tests des dépenses (spec 013)

- **Compte factice** : `FakeAccount` (`tests/fakes/spending.py`) pour tester un graphe ou `MeteredModel` sans base. Un modèle payant sans compte n'est pas construit.
- **Sans `usage`**, un `FakeModels` ne dit pas ce qu'il a consommé : toute la réserve reste comptée.
- **Pauses** : un refus 429 (ou 5xx de Google) est rejoué deux fois. Donne `sleep=` à `MeteredModel`, ou remplace `metered.RETRY_PAUSES`, sinon le test attend 4 s.
- **`bind_tools`** d'un faux modèle doit rendre une liaison (`self.bind(tools=…)`), jamais lui-même : `MeteredModel` refuse le reste.
- **Par l'API** : `Desk` (`tests/api/spending.py`) pose une personne, ses limites et lit ses réservations. L'horloge est figée : les réservations n'ont pas d'ordre, elles se trient par montant.
- **Limites de test** : très hautes par défaut (`settings_for_tests`, `organization_rules`). Un test de limite pose les siennes avec `world.set_spending_limits` et `world.set_spending_limit`.
- **Non-révélation et journaux** : `test_spending_rights.py` (même réponse, limite atteinte ou non) et `test_spending_logs.py` (un mot inventé par sorte de texte, cherché dans tous les journaux et dans les trois tables). Un nouvel agent ou bloc payant les rejoint.

### Tests d'infrastructure
`$env:RUN_INFRA=1; uv run pytest -m infra` : lance un projet compose séparé (`forge-smoke`, port 5434, volume neuf), vérifie le démarrage, les migrations, la persistance et la réinitialisation, puis le supprime. La base `forge` du développeur n'est pas touchée. `check.ps1` ne les lance pas (lents).
