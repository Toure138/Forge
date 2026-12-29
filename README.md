# Forge

Plateforme de développement d'agents IA multi-organisations : **FastAPI + LangGraph + deepagents** et **PostgreSQL (RLS) + pgvector** côté backend, **React + Vite + TypeScript** côté frontend. Les organisations y créent des **bases de connaissances**, y déposent des documents, lus et indexés **sur la machine** (Docling, bge-m3), puis les interrogent avec un agent qui cite ses sources. Le projet est piloté en **Spec-Driven Development** avec Claude Code.

## Prérequis

- **Docker Desktop**, lancé. La base Postgres tourne dans un conteneur, et `check.ps1` comme `pytest` en ont besoin.
- **uv** (Python 3.12) et **pnpm** (Node 22+).
- **Un client OAuth Google**, pour se connecter. Dans la [console Google Cloud](https://console.cloud.google.com/apis/credentials) :
  1. créer un identifiant **« ID client OAuth » de type « Application Web »** ;
  2. déclarer l'**URI de redirection autorisée** `http://localhost:5173/api/auth/callback` ;
  3. sur l'**écran de consentement OAuth**, en mode « Test », ajouter les adresses Google qui pourront se connecter, 100 au maximum ;
  4. reporter l'ID et le secret dans `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`).

  Pour se connecter à Forge, seule l'identité de base est demandée (`openid email profile`), sans aucun accès à Drive. Brancher des dossiers Drive est facultatif et demande une autorisation séparée : voir « Connecter Google Drive ». Sans client OAuth, l'application démarre, mais la page de connexion indique que la connexion est indisponible.
- **De la place disque** pour les bases de connaissances : environ 4 Gio (paquets Python de lecture et d'embeddings, modèles locaux), voir « Bases de connaissances ».

## Démarrage

```powershell
Copy-Item .env.example .env        # puis remplir .env (voir ci-dessous)
cd backend;  uv sync;      cd ..
cd frontend; pnpm install; cd ..
.\scripts\dev.ps1                  # base Docker + rôles + migrations + quatre fenêtres (voir ci-dessous)
```

Dans `.env`, à poser toi-même (aucun outil ne l'écrit à ta place) :
- remplace les quatre mots de passe `change-me-…` (`POSTGRES_PASSWORD`, `FORGE_OWNER_PASSWORD`, `FORGE_APP_PASSWORD`, `FORGE_WORKER_PASSWORD`) par des valeurs générées, par exemple `python -c "import secrets; print(secrets.token_urlsafe(24))"`, et reporte-les dans les six URL de base (`DATABASE_URL`, `DATABASE_OWNER_URL`, `TEST_DATABASE_URL`, `TEST_DATABASE_OWNER_URL`, et pour le worker d'ingestion `DATABASE_WORKER_URL`, `TEST_DATABASE_WORKER_URL`) ;
- remplace `EMBEDDING_SERVICE_KEY` par une clé d'au moins 32 caractères, par exemple `python -c "import secrets; print(secrets.token_urlsafe(32))"` : le service d'embeddings, l'API et le worker s'authentifient avec elle ;
- `GOOGLE_CLIENT_ID` et `GOOGLE_CLIENT_SECRET` (voir les prérequis) ;
- `ANTHROPIC_API_KEY`, pour discuter avec les agents (Claude Opus 5.5 est le modèle par défaut ; les autres fournisseurs sont facultatifs, voir « Modèles »).

`dev.ps1` démarre la base, rejoue le script des rôles (`infra/postgres/initdb/20-knowledge-bases.sql` : rôles `forge_worker`, `forge_dispatcher`, `forge_spending`, `forge_expiry`, `forge_eraser`, `forge_support` et extension `vector`), applique les migrations, vérifie les modèles locaux, puis ouvre **quatre fenêtres** : l'API (:8000), l'interface (:5173), le **service d'embeddings** et le **worker d'ingestion**. Sans les modèles locaux ou sans `EMBEDDING_SERVICE_KEY`, l'API et l'interface démarrent quand même : ce sont les fenêtres du service et du worker qui disent ce qu'il manque, et aucun document n'est indexé.

Ouvre ensuite **http://localhost:5173**, pas `127.0.0.1` : l'URI de redirection Google et le cookie de session dépendent de cette origine. Connecte-toi, crée une organisation, puis invite d'autres comptes Google. Forge n'envoie aucun email : préviens les personnes toi-même. L'invitation leur apparaît quand elles se connectent avec l'adresse invitée.

## Bases de connaissances

Un Propriétaire, un Admin ou un Membre d'une organisation crée une base dans l'onglet **Bases de connaissances**, choisit son niveau (**Standard** ou **Confidentiel**), y ajoute des membres (Propriétaire de base, Éditeur, Lecteur) et y dépose des fichiers ou des dossiers (PDF, images, DOCX, PPTX, XLSX, TXT, Markdown, CSV, HTML). Chaque document passe de « en attente » à « indexé » (ou « en erreur », avec sa raison) sans recharger la page. On l'interroge ensuite par la recherche directe de la base, ou dans le **Chat** avec l'agent `rag`, qui répond avec des citations vérifiées.

### Modèles locaux (lecture et embeddings)

La lecture des documents (Docling, OCR RapidOCR) et les embeddings (bge-m3) tournent sur la machine, sur le processeur, sans GPU et **sans réseau**. Les modèles se téléchargent **une fois**, depuis `backend/` (réseau nécessaire : Hugging Face et ModelScope) :

```powershell
uv run python -m app.ingestion.local_models download   # télécharge seulement ce qui manque (≈ 2,9 Go)
uv run python -m app.ingestion.local_models check      # ce qui est présent et la place occupée (lecture du disque seulement)
```

Ils sont rangés dans `data/models/` (`bge-m3/<révision>/` et `docling/`), à révision figée. Place mesurée sur le poste de développement : `data/models/` 2 855 565 483 octets (≈ 2,66 Gio : bge-m3 2,29 Go sans sa copie ONNX, Docling 0,56 Go) ; les paquets Python ajoutés (PyTorch CPU, Docling, sentence-transformers…) ont pris ≈ 1,3 Gio de plus à l'installation (`uv sync`, `.venv` et cache `uv` liés physiquement sur le même disque). Comptez donc environ 4 Gio.

Le dossier **`data/`** (modèles, originaux déposés dans `data/originals/`, transit des dépôts dans `data/staging/`) est **ignoré par git**. Supprimer `data/models/` libère la place des modèles ; `download` les remet.

### Worker et service d'embeddings

- **Service d'embeddings** (`uv run python -m app.ingestion.embedding_service`, depuis `backend/`) : le seul processus qui garde bge-m3 en mémoire. Il calcule les vecteurs des passages pour le worker et ceux des questions pour l'API. Il n'a aucun accès à la base, écoute sur `127.0.0.1:8001` (`EMBEDDING_SERVICE_HOST`, `EMBEDDING_SERVICE_PORT`) et exige `EMBEDDING_SERVICE_KEY`. Le chargement de bge-m3 prend de quelques secondes à une vingtaine de secondes selon la mémoire libre. Service arrêté : la recherche et l'agent `rag` répondent « recherche momentanément indisponible », le reste de l'application fonctionne, et les dépôts sont acceptés.
- **Worker d'ingestion** (`uv run python -m app.ingestion.worker`), **à garder allumé** : il termine aussi, toutes les 5 minutes, les workflows qui attendent un accord depuis plus de 24 heures, et rend leur budget. Pour les documents : lit la file des documents déposés, les lit dans un processus enfant isolé (sans réseau), les découpe et fait calculer leurs vecteurs par le service. Il refuse de démarrer sans les modèles locaux et ne prend aucun document tant que le service ne répond pas. Worker arrêté : les dépôts restent « en attente » et seront traités à son redémarrage ; la recherche répond toujours.

`dev.ps1` les ouvre tous les deux ; on peut aussi les lancer à la main dans deux terminaux, depuis `backend/`.

Après la migration 0008, le worker ajoute automatiquement les mots recherchables aux passages déjà indexés, par lots, quand il n'a ni document à traiter ni dossier Drive à synchroniser. La recherche reste disponible pendant le rattrapage. Le worker reprend au dernier lot validé après un redémarrage, même si le service d'embeddings est arrêté.

L'opérateur peut suivre l'avancement depuis `backend/` avec `DATABASE_WORKER_URL` configurée. La commande affiche le nombre de passages restants par identifiant d'organisation, la date de fin et le total.

```powershell
uv run python -m app.ingestion.search_backfill status
```

### Contexte des passages dans la recherche par le sens (facultatif)

Par défaut (`EMBEDDING_INPUT_POLICY=raw-v1`), le vecteur d'un passage est calculé sur son seul texte. Avec `context-v1`, le worker place devant ce texte le nom du document et ses titres, pour mieux retrouver un passage qui n'a de sens que dans sa section. **Le gain n'a pas été mesuré avec les vrais modèles** (spec 011, close sans campagne) : garde `raw-v1` tant qu'aucune mesure ne le prouve.

Pour changer de politique :

1. Mets `EMBEDDING_INPUT_POLICY=context-v1` dans `.env`, puis redémarre le worker. Les nouveaux documents utilisent aussitôt cette politique ; les anciens gardent leurs vecteurs et restent trouvables.
2. Depuis `backend/`, regarde ce qui reste à reprendre, une organisation à la fois. Les identifiants d'organisation sont ceux que donne `uv run python -m app.ingestion.search_backfill status`.
3. Mets les reprises en file. Le worker les traite après les dépôts et les nouvelles versions.

```powershell
uv run python -m app.ingestion.context_refresh status --organization <id>
uv run python -m app.ingestion.context_refresh enqueue --organization <id> --limit 100   # 100 par défaut, 10 000 au plus
```

Relance `enqueue` jusqu'à ce que « Reprises à faire », « Reprises en file » et « Reprises en cours » soient à 0. La relancer ne crée jamais de doublon. Si une reprise échoue, le document garde son index précédent ; après la dernière tentative, il revient dans « Reprises à faire ». « Documents à réingérer » compte ceux qui viennent d'un autre modèle d'embeddings : la reprise ne les traite pas.

- **Renommage dans Drive** : en `context-v1`, le document est marqué « à reprendre », mais sa reprise n'est pas lancée toute seule. Relance `enqueue` de temps en temps.
- **Citations** : une reprise ne change que les vecteurs. Les passages, leurs textes et leurs adresses ne bougent pas, donc les citations des anciennes conversations s'ouvrent toujours. Le contexte ajouté n'est jamais affiché ni donné au modèle de conversation.
- **Retour en arrière** : remets `raw-v1` dans `.env`, redémarre le worker, puis relance `enqueue` : c'est la même opération, dans l'autre sens.

### Reclassement local facultatif

Le reclasseur s'applique à la recherche directe et à l'agent `rag`, après les contrôles d'accès. Pour démarrer Forge avec cette option, lance depuis la racine du dépôt

```powershell
.\scripts\dev.ps1 -Rerank
```

Si PowerShell bloque l'exécution du script, lance-le dans un processus dont la règle autorise les scripts locaux.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\dev.ps1 -Rerank
```

Le script vérifie les poids déjà installés et crée une clé temporaire commune à l'API et au reclasseur. Le reclasseur s'exécute dans le terminal courant. `Ctrl+C` l'arrête et les recherches suivantes reviennent au classement hybride. Le lancement ordinaire de Forge utilise le réglage de `.env`, désactivé par défaut. L'option `-RerankTimeoutSeconds` permet de changer le délai pour ce lancement.

Pour un lancement séparé, configure `RERANK_ENABLED=true` et une clé aléatoire `RERANK_SERVICE_KEY` d'au moins 32 caractères dans le `.env` de la racine. Depuis `backend/`, vérifie les fichiers locaux puis lance le service dans un terminal dédié. Redémarre l'API pour qu'elle lise les nouveaux réglages.

```powershell
uv run python -m app.ingestion.rerank_service --check
uv run python -m app.ingestion.rerank_service
```

Le service lit les poids BAAI déjà installés et écoute sur `127.0.0.1:8002` (`RERANK_SERVICE_PORT`). `RERANK_TIMEOUT_SECONDS` fixe le délai par tentative. Sa valeur par défaut est 2 s. Sur le poste mesuré, les 60 lots de 50 candidats ont dépassé ce délai et sont revenus au classement hybride. À 12 candidats et 8 s, 16 lots sur 60 seulement ont fini à temps : l'option reste désactivée par défaut (décision du 22 décembre 2026). Le même repli s'applique si le service est arrêté, occupé ou retourne des scores invalides. [Mesures de la spec 010](specs/010-reranking/plan.md#mesures-appariées-à-chaud-t002)

La campagne de niveau 2 a également observé 65 replis sur 65 recherches de qualité et s'est arrêtée au contrôle de fidélité Drive. Le reclassement reste une option avec ce modèle et ce délai. [Revue de la campagne](specs/010-reranking/review.md)

### Mémoire

Mesures faites sur le poste de développement (Windows, i5-8350U à 4 cœurs, sans GPU, 15,9 Go de RAM, Docker Desktop limité à 7,7 Go), pendant la pointe technique de la spec 004 :

| Processus | Pic de mémoire mesuré |
|---|---|
| Service d'embeddings (bge-m3, float32) | ≈ 2,1 à 2,2 Gio, en permanence |
| Enfant de lecture Docling (seulement pendant une indexation ; arrêté après 5 minutes sans document) | ≈ 1,4 à 1,7 Gio ; son arrêt rend ≈ 1,0 Gio |
| Worker (sans modèle) | ≈ 0,3 Gio |
| VM de Docker Desktop (`vmmem`, Postgres), sans modèle Ollama | ≈ 0,9 à 1,5 Gio |
| VM de Docker Desktop avec `qwen3:1.7b` chargé | ≈ 4 Gio ; ≈ 3 Gio encore gardés après déchargement du modèle |

Pendant l'indexation d'un scan, Forge consomme ≈ 3,2 Gio. Avec 5,46 Gio disponibles au départ (navigateur, éditeur et Docker Desktop ouverts), la mémoire disponible est descendue à **2,24 Gio** au minimum ; une question a répondu en 3,4 s au plus pendant l'indexation ; un PDF de 10 pages s'est indexé en ≈ 66 s. Avec `qwen3:1.7b` chargé, l'indexation du même scan aurait dépassé la mémoire physique d'≈ 1,9 Gio (pagination).

**Règle d'usage : sur un poste de 16 Go chargé par d'autres applications, aucun modèle Ollama chargé pendant une indexation.** Vérifie que `docker compose exec ollama ollama ps` (ou `ollama ps` pour Ollama pour Windows) ne liste aucun modèle, ou arrête le service `ollama`, avant de déposer des documents. La VM de Docker ne rend pas tout de suite la mémoire d'un modèle déchargé : si la mémoire disponible reste basse, ferme des applications ou attends qu'elle la rende.

### Tests avec les vrais modèles

La suite normale (`uv run pytest`, `check.ps1`) n'utilise que des faux modèles et ne charge rien. Les tests avec les vrais modèles se lancent **à la main**, depuis `backend/`, Docker démarré et modèles installés :

```powershell
$env:RUN_MODELS=1; uv run pytest -m models                                    # Docling, OCR, bge-m3 réels (plusieurs minutes)
$env:RUN_LIVE=1;   uv run pytest -m live tests/live/test_models_live.py       # un appel par fournisseur configuré (payant)
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live tests/live/test_rag_live.py   # agent rag avec Claude et le modèle local (payant)
Remove-Item Env:RUN_MODELS, Env:RUN_LIVE -ErrorAction SilentlyContinue        # les variables restent posées dans le terminal
```

Mémoire disponible à prévoir au départ, **sans modèle Ollama chargé** : ≈ 2,5 Gio pour le service d'embeddings seul (ou les tests du lecteur et de bge-m3), ≈ 4 Gio pour les tests `models` d'indexation du corpus, qui chargent bge-m3 et l'enfant Docling ensemble. Le test du modèle local de `test_rag_live.py` indexe d'abord, puis interroge `qwen3:1.7b` : démarre Ollama seulement pour lui.

## Connecter Google Drive (pilote, mode test)

Facultatif. Chaque personne connecte **son propre** Drive, en lecture seule ; un Éditeur branche ensuite un dossier sur une base. Un document venu de Drive n'apparaît qu'aux membres de la base qui peuvent **aussi** ouvrir ce fichier dans Drive. Forge ne modifie rien dans Drive et ne garde aucune copie des fichiers : seulement le texte extrait, découpé en passages.

> Le connecteur n'a pas encore été essayé avec le vrai Google. N'utilise que des **comptes de test et des fichiers fictifs** tant que cet essai (spec 006, AC-74) n'est pas fait.

### Dans la console Google Cloud (à faire toi-même)

Dans le projet qui sert déjà à la connexion :

1. **Activer l'API Google Drive.**
2. Google Auth Platform, accès aux données : ajouter le scope `https://www.googleapis.com/auth/drive.readonly`. Laisser le statut **« Testing »** et ne pas demander de vérification.
3. Public : déclarer comme **utilisateurs de test** les comptes qui connecteront leur Drive.
4. Identifiants, client OAuth existant : ajouter l'URI de redirection `http://localhost:5173/api/drive/callback`.
5. Vérifier, dans la page des quotas de l'API Drive, qu'aucune facturation n'est attachée.

### Dans `.env` (à faire toi-même)

```powershell
# depuis backend/ : génère la clé qui chiffre les autorisations Drive
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Reporte-la dans `DRIVE_TOKEN_ENCRYPTION_KEY`, garde `DRIVE_OAUTH_REDIRECT_URI=http://localhost:5173/api/drive/callback`, puis redémarre l'API et le worker. Ne partage jamais cette clé. Si elle change, chacun devra reconnecter son Drive.

### Utilisation

1. Onglet **Mon Drive** : « Connecter ». Google affiche « application non vérifiée » : c'est normal en mode test.
2. Dans une base, section **Dossiers Drive** : « Brancher un dossier ». Le nom du dossier sera visible par tous les membres de la base.
3. Le worker lit le dossier, puis le relit chaque nuit. « Resynchroniser » le fait tout de suite, au plus une fois toutes les 15 minutes.

### Limites du mode test

- **Chaque connexion est à renouveler tous les 7 jours** : Google y met fin. Les dossiers branchés par cette personne sont alors suspendus, et reprennent après le renouvellement.
- **100 utilisateurs** au plus au total.
- Un dossier suspendu depuis 30 jours est débranché, et ses documents sont supprimés de la base.
- Un partage retiré dans Drive s'applique dans Forge en 5 minutes au plus.

### Test avec le vrai Google

À lancer à la main, devant un navigateur. Le test te guide : il dit quoi faire, surveille Google et n'affiche jamais de jeton ni d'adresse. À la fin, et même après un échec, il révoque les autorisations et vide `forge_test`. Il ne modifie rien dans Drive.

**Préparer**

1. Console Google : les étapes ci-dessus, plus l'URI de redirection `http://localhost:8765/callback`.
2. Créer **deux comptes Gmail réservés à ce test** (A et B), déclarés comme utilisateurs de test. Ne les connecte jamais à ton Forge de développement : la révocation finale couperait aussi cette connexion.
3. Dans le Drive de A, créer un dossier avec **exactement quatre fichiers fictifs** : un document Google, une feuille de calcul Google avec **deux feuilles remplies**, une présentation Google et un PDF (par exemple `backend/tests/corpus/drive/contrat-cadre.pdf`).
4. Partager **un seul** de ces fichiers avec B, par son adresse exacte. Ne partage ni le dossier, ni un lien.
5. Facultatif : dans le document, un commentaire `COMMENTAIRE-DRIVE-FICTIF` et une suggestion `SUGGESTION-DRIVE-FICTIVE`. Le test vérifiera qu'ils ne sont jamais indexés.
6. Dans `.env` : `LIVE_DRIVE_ACCOUNT_A`, `LIVE_DRIVE_ACCOUNT_B` et `LIVE_DRIVE_FOLDER_ID` (la fin de l'adresse du dossier dans Drive, sans le reste).
7. Docker démarré, modèles locaux installés, 4 Gio de mémoire libre, aucun modèle Ollama chargé, aucun autre `pytest` en cours, et deux fenêtres de navigation privée, une par compte.

**Lancer**, depuis `backend/` :

```powershell
$env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py
Remove-Item Env:RUN_MODELS, Env:RUN_LIVE -ErrorAction SilentlyContinue
```

Le test te demandera d'ouvrir `http://localhost:8765/` quatre fois (connexion à Forge puis à Drive, pour A et pour B), d'ajouter une phrase au document, de renommer la présentation, puis de retirer l'accès de B. Après ce retrait, une attente de 5 minutes est normale.

## Évaluations du RAG

Un outil de test (spec 005, [ADR-0006](docs/adr/0006-evaluations-rag.md)) mesure le RAG sur un jeu de questions de référence et un corpus fictif : la recherche (sources attendues dans les premiers résultats), l'exactitude des réponses, la validité des citations, le taux de « pas de source », les fuites entre bases et organisations et la résistance aux injections. Ce n'est pas une fonction de la plateforme : aucune route, table ni écran. Les commandes se lancent depuis `backend/`.

| Niveau | Ce qui tourne | Base | Coût | Quand |
|---|---|---|---|---|
| 1 | faux lecteur, faux embeddings, faux modèles, sans réseau | `forge_test` | gratuit, ≈ 1 min | à chaque `check.ps1` |
| 2 | vrais Docling, OCR et bge-m3 ; réponses par faux modèles | `forge_eval` | gratuit, ≈ 6 min d'indexation (moins si le cache est utilisé) | à la main, avec accord |
| 3 | niveau 2 + vrais modèles de conversation (Claude et le modèle local par défaut ; `--models` en ajoute) | `forge_eval` | payant : ≈ 0,7 $ mesurés par campagne Claude, plafond 5 $ | à la main, avec accord |

Les niveaux 2 et 3 ne tournent jamais sous `pytest` ni dans `check.ps1`, et jamais sur la base `forge`.

**Procédure d'une campagne réelle**

```powershell
uv run python -m tests.evaluations check                      # le jeu est cohérent (et publié : `dataset publish` après relecture)
uv run python -m tests.evaluations plan --level 3 [--cap 5] [--reference 1|2]
#   → annonce : questions, modèles, durée, mémoire, coût estimé, plafond, et un code de confirmation
uv run python -m tests.evaluations run --level 3 [mêmes options] --confirm <code>
```

Lis l'annonce en entier avant de donner le code : c'est ton accord, propre à cette campagne et à ces paramètres, valable le jour même. Une clé de fournisseur dans `.env` ne vaut jamais accord, et Claude Code ne fournit jamais ce code à ta place. Le plafond arrête la campagne avant l'appel qui le dépasserait (à l'erreur d'estimation d'un appel près). Après la campagne, relève le coût réel sur la console du fournisseur : `cost <campagne> <montant>`.

Pour la spec 010, `run --level 1 --rerank` exerce le reclassement avec un modèle factice. `plan --level 2 --rerank` annonce une campagne avec le reclasseur local épinglé, le délai configuré et le plafond de 50 candidats. Le niveau 2 exige les poids déjà installés, le cache complet de la recherche hybride et au moins 4,20 Gio de RAM libre, dont 1 Gio de marge. Seule la commande `run --level 2 --rerank --confirm <code>` avec le code de ce plan démarre le modèle local. Le résumé relève les issues du reclassement et distingue les sources absentes du lot des sources classées après le dernier passage fourni au RAG. [Protocole de la spec 010](specs/010-reranking/plan.md#campagne-de-niveau-2-et-comparaison)

Pour la spec 011, `--policy raw-v1|context-v1` choisit l'entrée des vecteurs à tous les niveaux et entre dans le code de confirmation. En `context-v1`, la campagne indexe d'abord en `raw-v1`, puis mesure la reprise. `--rerank` est alors refusé. `compare` ajoute à deux résumés de politiques différentes les rangs par groupe, les planchers de la 007, le gain attendu et les deux coûts (reprise et recherche).

Pour la spec 008, le niveau 3 pose aussi des questions de suite, avec et sans les étapes ajoutées à l'agent, puis fait juger la fidélité des réponses de chaque modèle par Claude Opus 5.5. Le résumé donne les deux séries de chiffres côte à côte. Ensuite, `claims <campagne>` te montre jusqu'à 20 affirmations avec leurs extraits, et `review-claim <campagne> <affirmation> juste|faux` enregistre ton avis : l'accord avec le juge dit si son chiffre est fiable. L'annonce compte les appels au plus haut ; si l'estimation dépasse le plafond, la campagne est refusée.

**Mémoire et durée.** La campagne vérifie la mémoire libre au début de chaque étape, et note chaque relevé dans la section « Mémoire » du résumé : ≈ 4,0 Gio pour une indexation réelle (Docling et bge-m3 ensemble), ≈ 2,5 Gio si seules les lectures sont rejouées depuis le cache, ≈ 1,0 Gio si tout est rejoué ou pour un modèle distant, ≈ 3,5 Gio pour le modèle local (seuil confirmé par la mesure : `qwen3:1.7b` se charge à 3,4 Gio). Ollama peut être démarré, mais **aucun modèle ne doit être chargé** pendant l'indexation : le modèle local n'est appelé qu'après. Mesuré sur ce poste : ≈ 7 min pour une campagne de niveau 2 (indexation réelle de 48 documents), ≈ 35 min pour une campagne de niveau 3 avec Claude et le modèle local, index rejoué depuis le cache. L'annonce reprend les tokens par appel mesurés par la dernière campagne complète de niveau 3 de chaque modèle ; les durées par modèle n'étant pas gardées dans les résumés, elle reste prudente sur la durée (≈ 15 s par question pour Claude, 60 s pour le modèle local).

**Résultats.** Le résumé (métriques, verdicts, fiche de la campagne, sans aucun texte de passage, de question ni de réponse) est versionné dans `backend/tests/evaluations/reports/<campagne>/`. Le détail (réponses, passages, citations) reste sur le poste, dans `data/evaluations/`, jamais versionné : `show <campagne> [--question Q]` le lit. Les réponses « à revoir » se tranchent par `review`, deux exécutions forment la référence par `reference`, et `compare` compare deux résumés. `clean` vide `forge_eval` ; `clean --cache` supprime aussi le cache des lectures et des vecteurs (`data/evaluations/cache/`), ce qui force la prochaine indexation réelle.

## Modèles

Le catalogue des modèles est dans le code (`backend/app/core/llm/catalog.py`). Un fournisseur est **configuré** quand sa clé (pour le modèle local, son URL) est posée dans `.env`. Ses modèles deviennent alors « disponibles » dans l'onglet **Modèles** (Propriétaire et Admin), où chaque organisation choisit ceux qu'elle autorise, son modèle par défaut, et ceux qui sont **permis pour les bases confidentielles**. Un modèle nouvellement disponible n'est autorisé nulle part tant qu'un Admin ne l'a pas coché.

Pour une question posée sur une base **confidentielle**, seuls les modèles permis pour le confidentiel sont proposés. Par défaut, seuls les modèles locaux autorisés par l'organisation le sont, puisque leurs données ne quittent pas la machine : une nouvelle organisation, qui n'autorise que Claude, n'a donc aucun modèle permis pour ses bases confidentielles tant qu'un Admin n'en a pas choisi un. Permettre Claude, Gemini ou OpenAI demande une confirmation, parce que les passages des documents partiraient chez le fournisseur.

- **Claude** : `ANTHROPIC_API_KEY`. `LLM_MODEL` (un identifiant du catalogue, `anthropic:claude-opus-5-5` par défaut) est le modèle par défaut des nouvelles organisations.
- **Gemini** : `GOOGLE_API_KEY`, une clé de l'API Gemini d'un **niveau payant** (au niveau gratuit, Google peut utiliser les contenus pour améliorer ses produits). Elle n'a rien à voir avec `GOOGLE_CLIENT_SECRET`, qui sert à la connexion.
- **OpenAI** : `OPENAI_API_KEY`.
- **Modèle local** (`ollama:qwen3:1.7b`, les messages ne quittent pas la machine) :
  ```powershell
  docker compose --profile local-llm up -d ollama            # jamais lancé par dev.ps1 ni check.ps1
  docker compose exec ollama ollama pull qwen3:1.7b          # environ 1,4 Go (plus 3,4 Go pour l'image)
  Invoke-RestMethod http://127.0.0.1:11434/api/tags          # doit lister qwen3:1.7b
  ```
  puis `OLLAMA_BASE_URL=http://127.0.0.1:11434` dans `.env`. **Sous Windows**, le port 11434 tombe parfois dans une plage réservée par Hyper-V (`bind: … interdite par ses autorisations d'accès` ; vérifier avec `netsh interface ipv4 show excludedportrange protocol=tcp`). Dans ce cas, choisis un port libre et pose les deux variables dans `.env` : `OLLAMA_PORT=11800` et `OLLAMA_BASE_URL=http://127.0.0.1:11800`. Sans GPU NVIDIA, le modèle tourne sur le CPU : compte environ 25 s pour une réponse courte et 8 Go de RAM libre. Ollama pour Windows (installation native) convient aussi : `ollama pull qwen3:1.7b`, puis la même `OLLAMA_BASE_URL`. Ce petit modèle n'appelle pas d'outils : il n'est donc pas proposé à l'agent `assistant`, qui en a besoin, mais il l'est à l'agent `rag`. Ne le garde pas chargé pendant une indexation (voir « Mémoire »). `docker volume rm forge_ollama` libère la place des modèles téléchargés.

**Après un changement de clé ou d'URL, redémarre l'API** : la configuration n'est lue qu'au démarrage. Les règles des organisations ne changent pas. Un modèle autorisé dont le fournisseur n'est plus configuré est signalé « autorisé mais indisponible » et refusé, sans jamais être remplacé par un autre.

**Retirer un modèle** : passer son entrée à `retired=True` dans `catalog.py`, puis redéployer. Une entrée n'est jamais supprimée : son identifiant reste lisible dans le journal. Les conversations qui l'utilisaient sont refusées, et il faut en démarrer une nouvelle.

Les tests contre les vrais fournisseurs sont **payants** : `$env:RUN_LIVE=1; uv run pytest -m live` (dans `backend/`) lance un cas par modèle disponible et saute les fournisseurs non configurés. Les cas de l'agent `rag` demandent aussi `RUN_MODELS=1` (voir « Tests avec les vrais modèles »).

## Commandes utiles

```powershell
.\scripts\check.ps1                # TOUTES les vérifications (démarre la base, rejoue le script des rôles, puis ruff, mypy, pytest, oxlint, tsc, vitest)
.\scripts\check.ps1 -OneByOne      # les mêmes, tests backend l'un après l'autre : plus lent, moins de mémoire
.\scripts\check.ps1 -Phase -Tests api/test_x.py,services   # à la demande : sécurité + partie modifiée ; ne suffit pas avant une fusion
.\scripts\dev.ps1 -DbOnly          # base + rôles + migrations seulement, sans ouvrir l'API, l'interface, le service ni le worker
.\scripts\db-reset.ps1             # DÉTRUIT et recrée la base locale : affiche projet, volume et port,
                                   # puis demande de taper le nom du projet (forge) ; -Force pour sauter la question

# Backend (dans backend/)
docker compose up -d db            # base seule (depuis la racine du projet)
uv run alembic upgrade head        # appliquer les migrations
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory
uv run python -m app.ingestion.embedding_service   # service d'embeddings (bge-m3)
uv run python -m app.ingestion.worker              # worker d'ingestion
uv run python -m app.ingestion.local_models check  # modèles locaux présents ? (download pour les installer)
uv run pytest                      # tests unitaires et d'API (faux modèles, faux Google, base Docker)
$env:RUN_INFRA=1;  uv run pytest -m infra    # tests d'infrastructure (~1 min, projet compose forge-smoke sur le port 5434, hors check.ps1)
$env:RUN_MODELS=1; uv run pytest -m models   # vrais modèles locaux (plusieurs minutes, sans modèle Ollama chargé)
$env:RUN_LIVE=1;   uv run pytest -m live     # tests contre les vrais fournisseurs configurés (payants)
$env:LANGGRAPH_CLI_NO_ANALYTICS="1"; $env:LANGGRAPH_NO_VERSION_CHECK="true"; uv run langgraph dev   # LangGraph Studio
```

Sous Windows, l'option `--loop app.core.aio:selector_loop_factory` est **obligatoire** : le mode async de psycopg ne fonctionne pas avec la boucle par défaut de Windows. Sans elle, l'API refuse de démarrer avec un message explicite. `dev.ps1` la passe déjà.

LangGraph Studio visualise les agents `assistant` et `rag` ; les deux variables l'empêchent d'envoyer une statistique d'usage et d'interroger pypi.org au démarrage. L'agent `rag` s'y affiche mais ne s'y exécute pas (il lui faut une organisation, un utilisateur et des bases).

## Travailler avec Claude (SDD)

```
/spec-new  Un agent qui résume une page web donnée par URL
   ↳ tu réponds aux [À CLARIFIER] et tu valides la spec
/spec-plan 002
   ↳ tu valides le plan (architecture, contrat API, tests)
/spec-tasks 002
   ↳ tu valides le découpage
/spec-implement 002            # phase par phase ; ou T003, phase-2, all
/spec-verify 002               # revue des critères d'acceptation → review.md
/spec-status                   # avancement de toutes les specs
```

Sous-agents (`.claude/agents/`) : `spec-writer`, `architect`, `agent-engineer`, `backend-engineer`, `frontend-engineer`, `reviewer`.

Documents : [CLAUDE.md](CLAUDE.md) · [constitution](docs/constitution.md) · [architecture](docs/architecture.md) · [ADR](docs/adr/) · [specs](specs/).
