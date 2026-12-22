# Plan technique de la spec 011 — Contextualisation des passages

**État** — plan validé le 22 décembre 2026. [Spec 011](spec.md) · [Tâches d'implémentation](tasks.md)

## Approche

Former l'entrée des embeddings de documents à partir du nom, des titres de section et du texte source, avec une limite vérifiée au tokenizer. Réutiliser le service bge-m3 et la file d'ingestion. Recalculer les vecteurs existants en place, document par document, après validation du bail et de la version des passages. Garder la recherche hybride de la 007 comme témoin. [ADR proposé](../../docs/adr/0010-contextualisation-locale-des-passages.md)

## Texte envoyé aux embeddings

- Ajouter une fonction pure dans `app/ingestion/embedding_input.py`, commune au worker et au calcul d'index de campagne. Elle prend le nom canonique `documents.name`, `heading_path` dans son ordre racine → section et `text`. Le préfixe suit une convention versionnée, avec le nom sur une ligne, le chemin sur la suivante, puis une ligne vide avant le texte original. Les espaces et retours internes sont normalisés dans les métadonnées uniquement. Les titres vides sont omis et les chemins de dossiers Drive restent hors de l'entrée.
- Compter l'entrée assemblée avec le tokenizer de l'encodeur, jetons spéciaux compris. bge-m3 est réglé à 512 tokens dans Forge. Donner la priorité au corps du passage, puis au nom du document et à la section la plus proche. Retirer les ancêtres les plus éloignés avant de raccourcir les métadonnées restantes. Vérifier de nouveau la longueur après assemblage. Si l'entrée historique a déjà épuisé le budget, utiliser le texte brut et compter le cas dans la mesure. Le plafond de caractères des trames et la taille des micro-lots du service existant s'appliquent.
- Passer le nom lu avec le document au worker qui connaît déjà les titres et le texte du passage. `write_result` valide à nouveau le nom au moment de publier une ingestion contextualisée. Un changement de nom pendant le calcul déclenche un nouveau calcul sur le nom courant. Le texte en base, le chemin affiché, les pages, les identifiants de passage lors d'une reprise de contexte et les paramètres de découpage restent ceux de la source. `app_search_vector` continue à recevoir le nom et les titres d'origine, comme en 007.

## Reprise progressive

### État et commandes

Une migration ajoute aux documents la politique d'entrée vectorielle publiée (`raw-v1` historique ou `context-v1`) et un indicateur de contexte à rafraîchir. La politique identifie la recette de préparation, tandis que `chunks.embedding_model` continue à identifier le modèle et sa révision. Enregistrer un type de tâche fermé dans `ingestion_jobs`, avec `content` par défaut pour les lignes existantes et `context` pour la reprise des vecteurs. Garder une seule tâche active par document. La migration renseigne les valeurs par défaut sans appeler les modèles.

Un réglage explicite sélectionne la politique du worker. La valeur de déploiement initiale reste `raw-v1` jusqu'à une décision d'activation. Une commande d'exploitation sous `DATABASE_WORKER_URL`, limitée à un identifiant d'organisation explicite, affiche le nombre de documents dans chaque politique, les reprises à faire ou en cours et les documents à traiter par réingestion complète. Elle met en file une quantité bornée de documents indexés et est rejouable. Le worker exécute la nouvelle politique pour les ingestions ordinaires et la reprise. La même opération peut revenir à `raw-v1` en recalculant les vecteurs sur le texte brut.

### Réservation et publication

1. La réservation existante donne la priorité aux tâches de contenu et conserve l'échéance, le renouvellement et la vérification du bail. La fonction de réservation retourne des identifiants, compteurs et le type de tâche. La mise en file d'une reprise de contexte respecte toute tâche existante. Si une modification de contenu arrive pendant une reprise, la synchronisation promeut la tâche en `content` et invalide son bail de contexte dans la même transaction.
2. Pour une tâche `context`, lire le document et ses passages indexés dans une transaction sous son organisation. Retenir son nom, la version d'index, les identifiants de passage et l'identifiant du modèle. La reprise vise les passages du modèle actif. Un changement de modèle relève de l'ingestion de contenu. Pour Drive, vérifier le branchement et l'accès du titulaire par les mécanismes de la 006 avant de lancer le calcul. Une suspension ou un refus conserve le comportement de la 006. Pour le simple renommage d'un fichier, la synchronisation actualise les mots exacts et marque le contexte à rafraîchir. Un changement de dossier sans changement de nom laisse la recette vectorielle identique.
3. Relâcher la transaction, calculer les nouveaux vecteurs à partir des passages stockés, puis reprendre le verrou du document avant celui de la tâche. Comparer le bail, le nom, l'état du document, sa version d'index et l'ensemble des passages. Si une suppression, un renommage, un changement de contenu ou une promotion a rendu l'instantané périmé, écarter ce calcul et laisser la tâche actuelle décider de la suite. Un refus Drive constaté par la 006 bloque la publication.
4. Publier les vecteurs, la politique du document et la fin de tâche dans une seule transaction. Mettre à jour uniquement `chunks.embedding` en reprise de contexte pour conserver les identifiants, textes et repères des citations. En cas d'échec du calcul ou de perte du bail, la dernière version indexée reste disponible selon les droits actuels. Une reprise épuisée conserve son indicateur de travail à refaire et journalise une raison fermée, sans appliquer le traitement d'erreur destructif d'une ingestion de contenu.

### Droits Postgres

| Rôle | Droits utilisés et vérifications |
|---|---|
| `forge_worker` | Sous `worker_transaction(organization_id)`, réutiliser les droits sur documents et tâches ainsi que la lecture des passages. Ajouter uniquement `UPDATE (embedding)` aux droits de mise à jour des passages de la 007. Tester que les colonnes de texte et de rattachement restent hors de ce droit et que les écritures inter-organisations sont refusées. |
| `forge_dispatcher` | Réutiliser la réservation `SECURITY DEFINER` et ses droits sur `ingestion_jobs`. La fonction reste exécutable par le worker uniquement. Garder le `search_path` fixé, la liste blanche et la révocation de `PUBLIC`. |
| `forge_app` | Conserver les droits actuels de recherche et de dépôt. Le type par défaut couvre l'insertion de tâches de contenu. Aucun droit de traitement ou de reprise supplémentaire. |
| `forge_owner` | Appliquer la migration et tester le retour de schéma sur une base d'essai. Pour un retour opérationnel à l'index historique, employer le recalcul en `raw-v1` avant tout retrait de métadonnées d'indexation. |

## Contrats de recherche et interface

Les routes de recherche, les événements SSE et les schémas de citation existants suffisent. Le vecteur de question garde la même entrée. Les deux canaux appliquent les filtres SQL d'organisation et de base et la sélection Drive de la 006/007. Les passages RAG et les citations utilisent le texte stocké et les métadonnées habituelles. Le préfixe des embeddings ne devient pas un nouveau texte source. Les journaux du worker donnent la politique, les compteurs, les durées et les raisons fermées par identifiant technique.

## Campagne et seuils

- Préparer deux modes dans l'outil d'évaluation. Le témoin rejoue le corpus v3 de la 007 en `raw-v1` et la variante utilise `context-v1`. Les deux mesures conservent le même lecteur, découpage, modèle d'embeddings, périmètre Drive, configuration RRF et reclassement désactivé. Vérifier au niveau 1 que le diagnostic et le préfixe RAG concordent avec les modèles factices.
- Réutiliser le cache des lectures et des vecteurs de question. Adresser les vecteurs de document par l'entrée exacte préparée et le modèle. Inclure la politique et les noms effectifs des documents dans la clé d'index contextualisé, en conservant la clé historique du témoin. Le calcul préalable des vecteurs manquants appelle la même fonction que le worker et suit les noms réellement importés ou synchronisés. Inscrire la politique dans l'identité des nouveaux rapports et garder la lecture des anciens résumés.
- Relever séparément la durée de reprise, les nombres de documents et de passages recalculés, le pic mémoire et la latence appariée de recherche (médiane et p95). Publier les rangs, rappels et MRR par langue, catégorie et partie avec les gains et pertes au niveau question. La mise au point sert à vérifier la préparation d'entrée. Figer sa recette avant d'examiner le contrôle.
- Évaluer sur les 65 questions v3. Les planchers portent sur 51/54 au rappel@8 global, le MRR passage global exact de la 007 et 8/10 au rappel@1 des références exactes. Comparer les valeurs exactes, avec 0,844 comme affichage du MRR de référence. Le gain attendu est un passage supplémentaire au premier rang pour les titres seuls ou au moins un passage supplémentaire parmi les huit premiers sur l'ensemble des questions interlangues (base 8/11). Rapporter aussi les directions français → anglais et anglais → français. La campagne de niveau 2, le recalcul réel et le passage du réglage par défaut font l'objet des validations prévues dans le projet.

## Stratégie de test

| Critère | Test prévu | Type |
|---|---|---|
| AC-1 | `tests/ingestion/test_context_embeddings.py` observe les entrées produites après dépôt et synchronisation Drive. Un test API retrouve la source voulue avec un embedder factice qui distingue les deux contextes. | Intégration et API |
| AC-2 | `tests/ingestion/test_embedding_input.py` couvre les titres absents, le chemin long et le texte qui atteint déjà la limite. Le comptage inclut les jetons spéciaux et vérifie le corps complet. | Unitaire |
| AC-3 | `tests/ingestion/test_search_terms_ingestion.py` compare les termes des deux politiques. Les tests de citation comparent la source, le texte et les repères avant et après reprise. | Intégration et API |
| AC-4 | `tests/ingestion/test_drive_content.py` enchaîne renommage et nouvelle version, avec un changement pendant un calcul déjà commencé. Le dernier nom et les nouveaux titres sont utilisés à l'issue de l'indexation. | Intégration |
| AC-5 | Tests d'isolation RLS et de droits du worker, puis recherche directe et RAG avec Drive simulé et test de révocation à l'ouverture d'une citation. Les titres sentinelles aident à détecter une fuite. | Base et API |
| AC-6 | `tests/ingestion/test_context_backfill.py` interrompt puis reprend deux documents. Vérifier la réutilisation des identifiants, l'absence de mise à jour partielle et la promotion d'une tâche de reprise en ingestion de contenu. | Intégration |
| AC-7 | `tests/evaluations/test_reports.py` et `test_execution.py` lisent les anciens rapports, testent les seuils sur des rangs synthétiques et vérifient la clé d'index et le code de confirmation. | Unitaire |
| AC-8 | Les tests de rapport vérifient les compteurs de reprise et les temps de recherche appariés avec des mesures factices. Le banc réel produit la preuve séparée après accord. | Unitaire et campagne sur accord |

## Fichiers et dépendances

| Fichiers | Travail prévu |
|---|---|
| `backend/app/ingestion/embedding_input.py`, `embedder.py`, `worker.py`, `jobs.py` | Préparer l'entrée, réutiliser le compteur et publier les vecteurs sous bail. |
| `backend/app/ingestion/context_backfill.py`, `drive_mirror.py` | Mettre en file, afficher la progression et rafraîchir après renommage. |
| `backend/app/db/tables.py`, `backend/migrations/versions/0009_contextual_embeddings.py`, `backend/app/core/config.py` | Enregistrer la politique et le type de tâche, étendre les droits de colonne, exposer le réglage de déploiement. |
| `backend/tests/evaluations/chain.py`, `campaign.py`, `execution.py`, `reports.py` et `__main__.py` | Préparer les deux index, annoncer la campagne, comparer les résultats et les ressources. |
| Tests ciblés, `README.md`, `backend/CLAUDE.md` et `docs/architecture.md` | Vérifier les critères et décrire la mise en service. |

Le service d'embeddings, pgvector et la file actuelle couvrent ces besoins avec les dépendances existantes.

## Risques et mesures

| Risque | Mesure |
|---|---|
| Métadonnées longues ou trompeuses | Donner la priorité au texte et borner le préfixe au tokenizer. Vérifier les citations indépendamment des vecteurs. |
| Renommage, nouvelle version ou perte d'accès concurrente | Contrôler de nouveau l'instantané et le bail à la publication. Les règles Drive de la 006 continuent à déterminer la visibilité. |
| Hausse de latence pendant la reprise | Traiter des groupes bornés, réserver les tâches ordinaires en priorité et réutiliser l'arbitrage du service en faveur des questions. |
| Comparaison biaisée par un corpus ou une politique différente | Figer le corpus et les paramètres, conserver le témoin hybride et identifier la politique dans le cache et le rapport. |

## Conformité à la constitution

| Principe | Application |
|---|---|
| I | La spec, le plan et le découpage sont validés. |
| II | Chaque critère est relié à un test à écrire avant son implémentation. |
| III | Les vérifications ordinaires utilisent des embeddings et modèles de conversation factices. |
| IV | La préparation de l'entrée est déterministe et les contrats de l'agent restent ceux du RAG actuel. |
| V | L'encodeur local existant produit les vecteurs. La 011 utilise uniquement des métadonnées établies. |
| VI | Les contrats Pydantic et SSE en place couvrent la recherche et les citations. |
| VII | La reprise réutilise le service, les passages stockés et la file existante. |
| VIII | Les journaux mesurent les états, durées et erreurs avec des identifiants techniques. |
| IX | Les paramètres et entrées suivent les validations existantes et la communication passe par le service local authentifié. |
| X | Les transactions restent sous contexte d'organisation et la migration garde le RLS forcé. |
| XI | Les contrôles de base et Drive sont appliqués à la recherche et à l'ouverture des citations. |
| XII | Les noms et les titres servent de données d'indexation dans le traitement local, et le texte RAG reste délimité. |
