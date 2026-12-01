# ADR-0005 : Ingestion des documents, stockage des originaux et persistance des conversations

- **Statut** : proposé (à accepter à la relecture du plan de la spec 004)
- **Date** : 2026-11-30
- **Spec liée** : specs/004-bases-de-connaissances
- **Précise** : ADR-0002 (D5, D6, D7, D8, D14) et ADR-0003 (persistance des conversations, laissée ouverte). Ne remet en cause aucune décision de l'ADR-0002, sauf un point de D6 : la file de tâches n'est **pas** procrastinate (la bibliothèque y était « visée, à confirmer dans la spec »).

## Contexte

La spec 004 introduit les premiers documents de Forge : dépôt, lecture par Docling, découpage, embeddings bge-m3, recherche et agent RAG. Plusieurs choix engagent les specs suivantes (Drive en 006, recherche hybride en 007, agents robustes en 008, déploiement en 010) :

1. comment les documents déposés sont mis en file et traités hors de l'API, avec l'isolation des organisations (constitution X) jusque dans la file ;
2. comment le worker est isolé d'un document piégé (plantage, blocage, bombe zip, accès réseau) ;
3. où et sous quel nom les originaux sont stockés ;
4. quelles variantes des modèles locaux sont installées (le poste de développement est sous Windows, **sans GPU**, 15,9 Go de RAM) ;
5. comment les conversations survivent au redémarrage (ADR-0003, dernier point) sans que la mémoire d'une conversation RAG garde le texte des passages (spec 004, FR-62).

Contraintes : psycopg async exige la boucle selector sous Windows (ADR-0003) ; toute décision temporelle passe par l'horloge injectée (spec 001) ; aucune connexion de requête n'est tenue pendant l'appel au modèle (spec 003).

## Décision

1. **File de tâches maison dans Postgres.** Une table `ingestion_jobs` (une ligne par document à traiter, créée dans la même transaction que le document) porte `organization_id`, avec RLS forcé comme toute table d'organisation. Le seul accès qui traverse les organisations est une fonction `SECURITY DEFINER`, `app_claim_ingestion_job(now, lease, max_attempts)`, possédée par un rôle `forge_dispatcher` (`NOLOGIN NOBYPASSRLS`) dont la politique ne couvre que `ingestion_jobs` : elle réserve la plus ancienne tâche libre (`FOR UPDATE SKIP LOCKED`), pose un bail daté par l'horloge de l'application, et ne renvoie que des identifiants. Le bail est renouvelé pendant le traitement ; une tâche dont le bail a expiré (worker arrêté ou planté) est reprise, dans la limite d'un nombre de tentatives.
2. **Worker séparé, avec son propre rôle et un processus de lecture enfant.** Le worker (`python -m app.ingestion.worker`, boucle selector) se connecte avec un nouveau rôle `forge_worker` (`NOSUPERUSER NOBYPASSRLS`), qui n'a de droits que sur les tables de documents, de passages et de tâches, et traite chaque document dans une transaction posée sur l'organisation du document. La lecture (Docling) se fait dans un **processus enfant** (`multiprocessing`, contexte `spawn`), réutilisé entre documents et tué puis recréé en cas de plantage ou de délai dépassé. Le délai est mesuré sur l'horloge injectée. L'enfant bloque toute connexion réseau sortante et charge ses modèles hors ligne. Le découpage et les embeddings se font dans le worker, sur le texte extrait.
3. **Originaux sur disque local, nommés par identifiant.** `ORIGINALS_DIR/<organization_id>/<document_id>` (par défaut `data/originals/`, ignoré par git). Le nom donné par l'utilisateur n'est qu'une colonne de la base, jamais un chemin. Le dépôt envoie **un fichier par requête**, en flux, vers un dossier de transit du même volume, puis le déplace par renommage atomique une fois tous les contrôles passés. La suppression efface d'abord les lignes (transaction), puis le fichier. Le passage à Cloud Storage (010) ne touchera que le module de stockage.
4. **Modèles locaux en variantes CPU, téléchargés une fois, utilisés hors ligne.** PyTorch depuis l'index CPU officiel (`download.pytorch.org/whl/cpu`, déclaré `explicit` dans `pyproject.toml`), Docling avec ses artefacts pré-téléchargés (mise en page, TableFormer, RapidOCR) et un `artifacts_path` explicite, bge-m3 par `sentence-transformers` à une **révision figée** du dépôt Hugging Face. Les vecteurs sont stockés dans pgvector, `vector(1024)`, index HNSW en distance cosinus, avec le nom et la révision du modèle sur chaque passage.
5. **Conversations persistées, par deux mécanismes adaptés à chaque agent.**
   - `assistant` (deepagents) garde le checkpointer LangGraph, désormais `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`). Ses tables sont créées par **notre** migration Alembic (et non par `setup()`), avec deux colonnes générées depuis la clé `organisation/utilisateur/conversation` (`organization_id`, `user_id`), RLS forcé et politique « organisation **et** propriétaire ». Chaque exécution ouvre une connexion dédiée (hors pool, autocommit) dont le contexte RLS est posé pour toute sa durée, puis fermée.
   - L'agent RAG n'a **pas** de checkpointer. Sa mémoire est une table `conversation_messages` (RLS organisation et propriétaire) qui ne contient que les questions, les réponses affichées et les **références** des citations (passage, document, adresse) : jamais le texte d'un passage ni le nom d'un document.

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| procrastinate 3.12.0 (visé par D6) | file Postgres éprouvée, nouvelles tentatives, tâches périodiques, compatible psycopg 3, sous Windows (boucle selector, signaux ignorés : vérifié dans le code de la 3.12.0) | quatre tables globales (`procrastinate_jobs`, `_events`, `_workers`, `_periodic_defers`) hors de notre RLS, avec les arguments des tâches en clair ; ses fonctions SQL décident avec `now()` de la base (contraire à l'horloge injectée, donc les délais d'AC-32 ne se testent pas sans attendre) ; une tâche bloquée par un worker mort exige une tâche périodique de reprise à écrire ; schéma livré hors Alembic |
| Celery + Redis, RQ | standards | un service de plus (écarté par D6) ; tâche non créée dans la même transaction que le document |
| Statut du document comme seule file (pas de table de tâches) | une table de moins | la fonction transverse verrait les documents de toutes les organisations (noms compris) ; la table de tâches ne contient que des identifiants |
| Lecture dans le processus du worker, sans enfant | plus simple, modèles chargés une fois | un document qui plante Docling, boucle ou épuise la mémoire tue le worker entier (FR-23) ; impossible d'interrompre un appel bloquant à l'heure dite |
| Un processus enfant neuf par document | isolement maximal | 10 à 20 s de chargement de PyTorch et des modèles à chaque document ; l'enfant réutilisé est recréé après tout incident, ce qui donne le même isolement en cas de problème |
| Worker connecté en `forge_app` | un rôle de moins à créer | le worker aurait accès aux sessions et aux utilisateurs ; la fonction de réservation serait appelable par l'API ; AC-78 distingue l'accès de l'API et celui du worker |
| Originaux dans Postgres (`bytea`, large objects) | une seule sauvegarde, transactions | D5 l'écarte (des Go de fichiers dans la base) |
| Nom d'origine dans le chemin de stockage | lisible sur le disque | traversée de répertoire, collisions, et le nom finirait dans les journaux de Docling et du système |
| Dépôt multipart de plusieurs fichiers par requête | une seule requête par dossier | Starlette met tout le corps en fichier temporaire avant nos contrôles (un dépôt de 50 Go remplirait le disque) ; il faudrait réécrire un analyseur multipart en flux |
| PyTorch depuis PyPI | aucun index à déclarer | sous Linux (Docker, 010), la roue PyPI tire les bibliothèques CUDA (plusieurs Go) ; l'index CPU donne une roue Linux de 210 Mo au lieu de 539 Mo plus CUDA |
| bge-m3 servi par Ollama (`OllamaEmbeddings`) | une seule copie en mémoire (1,2 Go) partagée par l'API et le worker, sans PyTorch | Ollama deviendrait obligatoire alors qu'il est optionnel (ADR-0004) ; version identifiée par un condensat d'image et non une révision ; écart de quantification non mesuré. **Gardé comme repli** si la pointe technique mesure une pression mémoire trop forte |
| `FlagEmbedding` pour bge-m3 | vecteurs creux et ColBERT en plus | inutiles en 004 (recherche dense seule, D9 étape 3 en 007) ; plus de dépendances |
| `AsyncPostgresSaver` aussi pour l'agent RAG | un seul mécanisme | les sorties de chaque nœud sont écrites dans `checkpoint_writes` et `checkpoint_blobs` : les passages retrouvés y resteraient (FR-62, AC-44) ; il faudrait des contorsions (`durability="exit"`, effacement de canal) difficiles à prouver |
| Tables de checkpoint « globales », sans RLS, rattachées par `conversations` (D1, conséquence) | rien à ajouter aux tables de la bibliothèque | FR-64 exige l'isolation dans la base et un test de fuite pour les conversations persistées |
| Contexte RLS posé par opération sur un pool partagé | pas de connexion tenue pendant l'exécution | il faudrait surcharger une méthode privée de la bibliothèque (`_cursor`) |
| Mémoire d'`assistant` reconstruite à partir de nos propres tables | un seul mécanisme maison | perd l'état de deepagents entre deux messages (liste de tâches, fichiers virtuels) : régression visible |

## Conséquences

- **Plus facile** : chaque donnée introduite (tâches comprises) est sous RLS forcé, avec un test de fuite par l'API et par le worker ; les délais et les reprises se testent sur l'horloge de test ; un document piégé ne coûte qu'un processus enfant ; la mémoire RAG se prouve sans texte de passage par une simple lecture de table.
- **Plus difficile** : deux nouveaux rôles Postgres (`forge_worker`, `forge_dispatcher`) et l'extension `vector` doivent exister sur les volumes Docker déjà créés : un script SQL idempotent, rejoué par `dev.ps1` et `check.ps1`, s'en charge. Une variable de plus dans `.env` (`FORGE_WORKER_PASSWORD`, `DATABASE_WORKER_URL`, `TEST_DATABASE_WORKER_URL`).
- **Exception assumée à la règle de la spec 003** (« aucune connexion tenue pendant l'appel au modèle ») : une exécution d'`assistant` tient une connexion **dédiée**, hors du pool de l'API, en autocommit, sans verrou. Le pool des requêtes n'est pas touché. Au déploiement (010), surveiller le nombre de connexions simultanées (une par exécution d'`assistant` en cours).
- **Mise à jour de `langgraph-checkpoint-postgres`** : le schéma de ses tables est recopié dans notre migration ; un test compare le nombre de migrations de la bibliothèque (`AsyncPostgresSaver.MIGRATIONS`) à celui que nous avons reproduit et échoue si la bibliothèque en ajoute une.
- **Mémoire** : bge-m3 est chargé deux fois, par l'API (vectoriser la question) et par le worker (environ 2,3 Go chacun en float32). La pointe technique mesure la mémoire réelle ; au-delà du seuil fixé dans le plan, on bascule sur le repli Ollama, par un nouvel ADR.
- **À surveiller** : l'appariement `torch` / `torchvision` (le 2026-11-30, `torchvision` 0.29.2 est la dernière version publiée, prévue pour `torch` 2.14, alors que `torch` 2.15.0 existe) ; la qualité de l'OCR RapidOCR en français (mesurée en 005) ; l'usage de l'index HNSW quand la recherche filtre par organisation et par base (balayage itératif de pgvector 0.8, à vérifier par `EXPLAIN`).
