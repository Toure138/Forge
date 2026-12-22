# Recherche

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Recherche hybride (spec 007, ADR-0008)

- **Classement** : `services/search.py` fusionne les deux classements avec RRF (k = 60, profondeur de 50 par canal). La question est une valeur SQL paramétrée passée à `app_search_query`. Les passages portent un score de proximité par le sens et deux rangs internes utilisés par les compteurs d'usage.
- **Migration 0008 et worker** : `app_search_vector` calcule les mots d'un passage à partir du nom du document, de ses titres et de son texte. `search_backfill` complète les passages existants par organisation avec le droit de colonne `UPDATE (search_vector)`. La commande `uv run python -m app.ingestion.search_backfill status` utilise `DATABASE_WORKER_URL` et affiche les identifiants, les compteurs et les dates de fin.
- **Fonction de statut** : `app_search_backfill_status()` figure dans `SECURITY_DEFINER_WHITELIST`. Elle appartient à `forge_dispatcher` et seul `forge_worker` peut l'appeler. La table d'état est protégée par RLS et le rôle de l'API n'a pas de droit de lecture.

## Reclassement local (spec 010, ADR-0009)

- `drive_access.passages_in` appelle `services/rerank.py` après sa dernière transaction de lecture. Le même préfixe reclassé sert à la recherche directe et au RAG. Les scores sémantiques et les identifiants sont ceux de la recherche hybride.
- Depuis la racine, `scripts/dev.ps1 -Rerank` démarre l'API et le reclasseur avec une clé de session. `uv run python -m app.ingestion.rerank_service` lance le service séparément depuis `backend/`. `--check` vérifie les artefacts sans charger de modèle. L'API lit `RERANK_ENABLED` et les paramètres du service au démarrage.

## Contexte des passages (spec 011, ADR-0010)

- **Une seule fonction** prépare l'entrée des vecteurs : `embedding_input.prepare_embedding_input`, appelée par le worker et par l'outil d'évaluation. Ne jamais recomposer cette entrée ailleurs. Elle n'est ni stockée, ni affichée, ni journalisée, ni donnée au modèle de conversation. Changer sa recette impose un nouveau nom de politique, pas une modification de `context-v1`.
- **Reprise** : `jobs.start_context` (instantané sous bail), calcul hors transaction, `jobs.publish_context` (verrous dans l'ordre document puis tâche, comparaison à l'instantané). Elle n'écrit que `chunks.embedding`, l'état de politique du document, et supprime sa tâche. Elle ne met jamais un document en erreur.
- **Drive** : la reprise vérifie d'abord le branchement et le titulaire (`DriveSync.content_access`). Une panne de Google retarde tout le branchement sans compter de tentative, comme pour un contenu. Un renommage marque le document (`embedding_context_stale`) sans mettre de tâche en file ; une nouvelle version transforme la tâche `context` en tâche `content`.
- **Droits** : la politique RLS de `forge_app` sur `ingestion_jobs` n'accepte que `kind = 'content'` ; `forge_worker` a `UPDATE (embedding)` sur `chunks`.
- **Tests** : `tests/ingestion/test_context_backfill.py`, `tests/api/test_context_search.py`, `tests/db/test_isolation.py`.
