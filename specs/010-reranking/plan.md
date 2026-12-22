# Plan technique 010 — Reclassement des passages de la recherche hybride

**État** — reclassement facultatif et recherche hybride par défaut. La campagne T019 s'est arrêtée au contrôle de fidélité Drive. Le budget définitif et la validation complète restent ouverts. [Décision de mise à disposition](#mise-à-disposition-facultative) · [Revue de la campagne](review.md)

## Approche

La recherche directe et le RAG passent déjà par `drive_access.passages_in`. Cette fonction collecte les candidats autorisés, termine les vérifications Drive et ferme la transaction SQL avant de les transmettre au reclasseur. Le calcul se fait dans un processus local facultatif, indépendant du service d'embeddings. La réponse conserve le score de proximité et applique la limite après reclassement. Une indisponibilité, un délai dépassé ou une réponse invalide rend l'ordre hybride intégral des mêmes candidats. [ADR-0009 proposé](../../docs/adr/0009-reclassement-local-apres-controle-des-droits.md)

## Chemin commun de recherche

```mermaid
flowchart LR
    A[Recherche directe ou RAG] --> B[Contrôle des bases et vecteur de question]
    B --> C[Candidats Drive et vérification des droits]
    C --> D[Recherche hybride sur les passages autorisés]
    D --> E[Transaction fermée]
    E --> F{Reclassement disponible dans le délai}
    F -->|Oui| G[Ordre reclassé]
    F -->|Non| H[Ordre hybride]
    G --> I[Limite de la recherche directe ou du RAG]
    H --> I
```

| Décision | Mise en œuvre |
|---|---|
| Fenêtre de candidats | Partir des 50 premiers passages autorisés du classement hybride. Demander `max(50, k)` à la recherche SQL quand le reclassement est actif. Pour un `RAG_TOP_K` configuré au-delà de 50, reclasser la tête et conserver la suite dans l'ordre hybride jusqu'à `k`. En mode désactivé, demander directement `k` comme aujourd'hui. |
| Droits | Conserver la présélection Drive, les vérifications bornées de la 007 et leur jeu `allowed_files`. Effectuer la recherche hybride finale sur ce périmètre, avant tout appel au reclasseur. Le reclasseur reçoit uniquement la question et les textes du lot confirmé. Les identifiants, vecteurs, titres, chemins, jetons Drive et informations de compte restent dans l'API. |
| Permutation | Valider une valeur finie par passage, dans l'ordre de la requête, pour la révision de modèle attendue. Trier par score décroissant avec l'ordre hybride comme départage stable. Un résultat incomplet, inattendu ou non fini annule le reclassement du lot entier. Appliquer `k` après le tri. |
| Retours à l'ordre hybride | Utiliser le même lot autorisé. Un événement technique `rerank_fallback` peut porter une raison de liste fermée (`unavailable`, `busy`, `timeout`, `invalid_response`), le nombre de candidats et une durée. Garder les détails d'exception et les contenus hors journal. |
| Contrat existant | `SearchHit.rank` exprime l'ordre final. `score` garde la proximité par le sens. L'écran peut dire « Résultats classés par pertinence. » La recherche vide conserve le chemin actuel. Les compteurs du sens et des mots restent calculés sur les passages rendus ou fournis après la limite. |
| RAG | Le graphe, le prompt, les événements SSE, le choix du modèle de conversation et l'ouverture des citations sont réutilisés. Passer le reclasseur par l'état de l'application et garder le même chemin pour `invoke` et `stream`. Les huit passages par défaut suivent l'ordre final. |

L'autorisation Drive et sa durée de cache restent celles de la 007. Une organisation ou une base exclue n'entre jamais dans le lot du reclasseur. L'API ferme la transaction avant l'inférence locale. La vérification des citations reste indépendante et relit les droits à l'ouverture. [Périmètre SQL](../../backend/app/services/search.py#L253) · [Intersection et recherche](../../backend/app/services/drive_access.py#L361) · [Contexte RAG](../../backend/app/api/routes/agents.py#L678)

## Processus local

- **Modèle de référence.** `BAAI/bge-reranker-v2-m3`, révision `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, proposé pour le premier essai conformément à D8. Utiliser Transformers et Torch CPU déjà présents, avec une sortie de classification scalaire par paire, sans calibration de score. Charger `config.json`, `model.safetensors`, `tokenizer.json`, `tokenizer_config.json`, `special_tokens_map.json` et `sentencepiece.bpe.model` depuis le répertoire local à révision épinglée. [Révision et fichiers BAAI](https://huggingface.co/BAAI/bge-reranker-v2-m3/tree/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e) · [Modèles Transformers](https://huggingface.co/docs/transformers/main_classes/model)
- **Entrée bornée.** Première configuration à mesurer avec 512 tokens par paire, micro-lots de 1 à 4 et concurrence de calcul égale à 1. Préserver la question et tronquer seulement le texte fourni au modèle. Une question qui ne tient pas dans la fenêtre déclenche l'ordre hybride. Le texte servi et les citations restent complets. Fixer la fenêtre, la taille du micro-lot et le nombre de threads avant la mesure de contrôle.
- **Cycle de vie.** Le processus `app.ingestion.rerank_service` possède les poids et s'exécute hors ligne. Une entrée `info` vérifie la disponibilité et la révision. Une entrée de reclassement prend au plus 50 textes dans une trame bornée et renvoie des scores dans leur ordre d'entrée. Réutiliser la connexion IPv4 de boucle locale, l'authentification mutuelle et les trames JSON bornées du service d'embeddings. Le service de reclassement a son port et son secret propres. [Transport existant](../../backend/app/ingestion/embedding_service.py)
- **Délai et charge.** Le délai couvre toute l'opération côté API. Le client abandonne la réponse tardive, le service libère la demande au plus tard après le micro-lot en cours quand le budget est dépassé, et une demande concurrente reçoit un refus immédiat si le calcul est occupé. Garder le nombre de connexions et la taille des messages bornés. Une fois la réponse du service rejetée, le pipeline rend l'ordre hybride du lot complet.
- **Configuration.** Activation explicite par l'opérateur. Proposer `RERANK_ENABLED`, `RERANK_SERVICE_PORT`, `RERANK_SERVICE_KEY` et `RERANK_TIMEOUT_SECONDS`, avec 8002 comme port local proposé. Le sens de `RERANK_ENABLED` et la révision effective entrent dans la fiche d'évaluation. Les secrets suivent le mécanisme de masquage existant. Le chargeur du service utilise seulement sa configuration et son dossier de modèle, sans connexion Postgres. Le téléchargement est une commande explicite dédiée au modèle, distincte de `dev.ps1` et de la suite ordinaire.

Le choix du processus séparé évite de placer l'inférence par paires dans la file actuelle des embeddings. L'API et le worker continuent d'importer seulement des clients légers. Le gain et la capacité du modèle de référence sur le poste restent à mesurer avant son activation. [Raisons et alternatives](../../docs/adr/0009-reclassement-local-apres-controle-des-droits.md)

## Budget et protocole de mesure

### Ce qui a été vérifié

| Observation | Valeur | Portée |
|---|---|---|
| RAM physique disponible pendant la préparation | 2,06 Gio, puis 2,14 Gio après l'arrêt d'Ollama inactif (`GlobalMemoryStatusEx`) | Relevés ponctuels sans chargement ajouté. Le conteneur lancé pour la campagne 007 reportée a été remis à l'arrêt |
| Sonde authentifiée du service d'embeddings | Indisponible lors de la préparation, active pendant T001 | Service local déjà installé, lancé temporairement quand la RAM libre est remontée à 3,51 Gio |
| Empreinte du service d'embeddings observée précédemment | Environ 2,1 à 2,2 Gio | Mesure de la 004, sur le même poste de développement |
| Poids du reclasseur de référence | 2,27 Go sur disque, environ 2,11 Gio | Taille du fichier publié. Le pic mémoire du processus reste à mesurer |
| Campagne hybride v3 de la 007 | 170 s, cache complet | Durée de campagne avec contrôles et deux classements. Ce total ne donne ni la médiane ni le p95 d'une recherche directe |

Les mesures historiques de 0,46 s pour la recherche par le sens seul et de 2,1 à 2,2 Gio pour le service d'embeddings donnent le contexte. Le test de volume hybride à 20 000 passages a été reporté avec sa demande d'accord distincte. [Mesures du poste](../../README.md#mémoire) · [Performance de la 007](../007-recherche-hybride/spec.md#exigences-non-fonctionnelles) · [Rapport hybride](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md) · [Fichier de poids BAAI](https://huggingface.co/BAAI/bge-reranker-v2-m3/blob/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e/model.safetensors)

### Point de départ mesuré, T001

Mesure du 21 décembre 2026 sur `POST /api/knowledge-bases/search`, limite 8. Le corpus fictif v3 a été reconstruit dans `forge_test` à partir du cache `d0783c28f440889858dd56dfaa339285fd4b25df2e7f2a21ff40f74e30f77b00`. Le service local `bge-m3` a calculé le vecteur de chaque question. Après cinq requêtes d'échauffement par groupe, les mêmes trente questions de mise au point ont été mesurées sur les deux périmètres, en alternant leur ordre. Le second périmètre ajoute les fichiers du faux Drive accessibles à la lectrice. Les durées incluent l'embedding, les contrôles d'accès, la requête SQL et la réponse de l'API.

| Périmètre | Requêtes mesurées | Médiane | p95 |
|---|---:|---:|---:|
| Recherche sans Drive | 30 | 368,2 ms | 481,4 ms |
| Recherche avec Drive simulé | 30 | 450,6 ms | 737,6 ms |

Le service d'embeddings a mis 42,9 s à terminer son chargement et son échauffement. La mesure a rendu 28 passages Drive. La mémoire disponible minimale échantillonnée est de **0,55 Gio** avec le service actif. Le garde réseau n'a enregistré aucune tentative sortante et `forge_test` a été vidé à la fin. Ces chiffres servent de référence pour T002 sur les mêmes questions et périmètres.

### Mesure préalable et conditions d'activation

1. **Point de départ hybride.** Sur le poste cible, service d'embeddings actif, peupler le corpus fictif v3 sur la base de campagne et rejouer les vecteurs de passages depuis le cache. Mesurer la recherche directe avec des vecteurs de question calculés par le service. Conserver la même machine, la même base et les mêmes questions pour la comparaison. Rapporter séparément les recherches avec et sans Drive simulé.
2. **Pointe du reclasseur.** Une fois l'installation des poids autorisée, relever la durée de chargement, le pic RAM système et la mémoire du processus pendant le chargement et avec un lot à 50 candidats, puis latences à chaud après cinq requêtes d'échauffement. Mesurer au moins 30 requêtes appariées sur la partie de mise au point, des passages courts et longs inclus. Relever la médiane et le p95 de bout en bout, le temps de reclassement, la mémoire au repos et en pointe et le taux de retour à l'hybride. Mesurer la coexistence avec les embeddings actifs en reproduisant la charge normale de recherche.
3. **Budget à valider.** Cible initiale proposée de **2 s maximum par appel au reclasseur**, à retenir ou chiffrer de nouveau après la mesure de la pointe. Le budget mémoire préalable doit couvrir le pic supplémentaire mesuré du reclasseur avec l'embedding actif et garder **1 Gio disponible pour l'application**, marge déjà utilisée pour une campagne entièrement rejouée. Le budget final doit indiquer le délai retenu, le nombre de candidats et la mémoire nécessaire avant activation. Le minimum échantillonné de T001 sur ce poste reste inférieur à la marge proposée, avant même le chargement du reclasseur.
4. **Décision si les mesures sont hors budget.** Garder le parcours hybride actif et documenter la limite du poste. La mesure de qualité peut tourner sur une machine locale disposant de ressources suffisantes, avec le même corpus fictif et la révision épinglée. Toute réduction substantielle de la fenêtre ou tout choix d'un modèle différent de D8 revient à une décision explicite avant d'utiliser la partie de contrôle.

### Préparation de T002

- **Poste de développement.** Le premier contrôle avant chargement indiquait **2,52 Gio de RAM libre sur 15,88 Gio** et **95,07 Gio libres** sur C:. À ce stade, le répertoire `data/models/` contenait `bge-m3` et `docling`. Aucun chargement de T002 n'a été tenté avec cette marge.
- **Services en cours.** La machine virtuelle WSL occupait environ **4,76 Gio** côté Windows, avec deux distributions actives et deux conteneurs Postgres, dont un appartenant à un autre projet. L'empreinte de la machine virtuelle ne permet pas de déduire la quantité récupérable sur l'hôte. Avant de relancer sur ce poste, relever la mémoire Windows de nouveau avec Forge et les autres services dans leur état normal.
- **Échantillon apparié.** Prendre les trente premières entrées `part = "tuning"` et `has_answer = true` dans l'ordre de `questions.toml`, de `Q001` à `Q045` selon ce filtre. Reprendre le cache et les deux périmètres de T001. Si le poste change, rejouer T001 sur ce poste avant de mesurer l'écart de latence.
- **Déroulement.** Après accord pour les poids, relever la mémoire avant chargement puis avec les deux processus actifs. Mesurer d'abord le chargement à froid et un lot de 50 paires, puis exécuter les requêtes appariées à chaud si la marge le permet. Consigner le nombre réel de candidats par recherche, les retours à l'ordre hybride, le minimum de RAM disponible et l'écart à la marge proposée de 1 Gio. Si quelques requêtes renvoient moins de 50 passages admissibles, mesurer séparément le lot de 50 paires fictives pour caractériser la pointe.

Depuis `backend/`, `uv run python -m tests.evaluations.rerank_benchmark` répète le parcours avec le cache v3 et un reclasseur factice sur `forge_test`. Le banc reconstruit l'index depuis le cache, connecte la lectrice au faux Drive et appelle la recherche directe avec une limite de huit. L'ordre des candidats autorisés est inversé dans la variante factice pour vérifier que l'API reflète le reclassement. Les durées de cette répétition couvrent le parcours d'essai avec des vecteurs de question rejoués. T002 demande la mesure des deux modèles actifs. [Banc de répétition](../../backend/tests/evaluations/rerank_benchmark.py)

La répétition a terminé 120 recherches mesurées. Les 60 lots de la variante reclassée contenaient chacun 50 candidats, et l'ordre rendu a changé pour les 60 paires. Les réponses ont inclus 52 passages du faux Drive, toutes variantes confondues. Le banc a confirmé le nettoyage de `forge_test` et l'absence de tentative réseau externe. Le minimum échantillonné était de 5,69 Gio libres pendant l'essai, puis le relevé Windows a indiqué 6,33 Gio avant chargement des modèles.

Après accord, les six artefacts de la révision retenue ont été téléchargés dans `data/models/bge-reranker-v2-m3/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e/`. Le fichier `model.safetensors` fait 2 271 071 852 octets et son SHA-256 correspond à la métadonnée publiée, `d9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286`. [Révision BAAI](https://huggingface.co/BAAI/bge-reranker-v2-m3/tree/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e)

### Première mesure réelle, T002

Le 21 décembre 2026, la RAM libre avant chargement était de **6,80 Gio**. Le service d'embeddings a répondu après 40,65 s. La mesure du reclasseur a été lancée sur le CPU avec quatre threads, des micro-lots de quatre et une limite de 512 tokens par paire. Le lot de pointe a associé la même question fictive à 50 passages de test, alternant des passages courts et longs. Les 50 scores obtenus étaient finis.

| Étape | Durée | Minimum de RAM libre | Maximum résident du processus de reclassement |
|---|---:|---:|---:|
| Chargement avec les embeddings actifs | 13,61 s | 2,26 Gio | 2,80 Gio |
| Calcul du premier lot de 50 paires | 143,11 s | 2,12 Gio | 2,91 Gio |

Les deux modèles ont coexisté sur ce poste pendant l'essai. Le temps de calcul seul du premier lot dépasse la cible proposée de 2 s. Les processus temporaires ont été arrêtés. La mesure appariée ci-dessous vérifie ce délai à chaud sur les requêtes de mise au point.

### Mesures appariées à chaud, T002

Depuis `backend/`, `uv run python -m tests.evaluations.rerank_benchmark --real` compare les deux parcours avec les embeddings réels, la révision retenue et le délai proposé de 2 s. Le banc mesure la réponse de l'API sur les mêmes trente questions dans chaque périmètre, après cinq échauffements par variante. Le reclasseur s'exécute dans un thread du banc, après les contrôles d'accès, avec un service d'embeddings dans un processus distinct. À l'expiration du délai, l'API rend la tête du classement hybride et le banc vérifie l'identité des passages, des scores et de l'ordre avec la requête appariée. Le micro-lot en cours se termine avant la requête suivante. La durée d'attente et la durée de travail, micro-lot final compris, sont mesurées séparément. Cette configuration de mesure exclut le transport du futur service de reclassement.

Les deux variantes ont été alternées sur un Intel Core i5-8350U. Le reclasseur a utilisé quatre threads, des micro-lots de quatre et une limite de 512 tokens par paire. Les vecteurs de passages ont été rejoués depuis le cache v3. Les vecteurs de question ont été calculés par le service d'embeddings et consignés dans un cache temporaire dans les deux variantes. Chaque lot soumis au reclasseur contenait 50 candidats autorisés.

| Périmètre | Paires | Hybride médiane | Hybride p95 | Tentative médiane | Tentative p95 | Lots complets dans le délai |
|---|---:|---:|---:|---:|---:|---:|
| Sans Drive | 30 | 419,9 ms | 617,6 ms | 2 400,3 ms | 2 508,5 ms | 0/30 |
| Avec Drive simulé | 30 | 467,7 ms | 545,9 ms | 2 462,1 ms | 2 542,6 ms | 0/30 |

| Périmètre | Attente médiane | Attente p95 | Calcul jusqu'à l'arrêt, médiane | Calcul jusqu'à l'arrêt, p95 | Scores calculés par lot jusqu'à l'arrêt |
|---|---:|---:|---:|---:|---:|
| Sans Drive | 2 006,7 ms | 2 014,9 ms | 4 312,2 ms | 6 244,5 ms | 4 à 12 |
| Avec Drive simulé | 2 005,9 ms | 2 015,1 ms | 4 097,7 ms | 5 877,8 ms | 4 à 8 |

Les **60 tentatives** sont revenues au classement hybride. Leurs réponses correspondent toutes à la requête hybride appariée. Le minimum échantillonné était de **1,42 Gio libres** avec les deux modèles actifs. Le banc a confirmé le nettoyage de `forge_test` et l'absence de tentative réseau externe. Les durées de calcul s'arrêtent à la fin du dernier micro-lot et servent à caractériser le repli. La durée à chaud d'un lot achevé reste à mesurer pour tout scénario qui relèverait le délai.

### Décision de report, T003

Le 21 décembre 2026, l'utilisateur a choisi de reporter le reclassement et de conserver la recherche hybride. Sur ce poste, la configuration BAAI à 50 candidats et 2 s entraîne un retour systématique à l'hybride. Le choix du poste, du modèle et du budget sera repris en T003 si la spec est relancée. Le corpus de mise au point et les mesures de T002 restent le point de comparaison.

`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, révision `1427fd652930e4ba29e8149678df786c240d8825`, reste une piste pour une comparaison sur ce poste. Ses poids Safetensors publiés font 471 Mo. L'essai de ce modèle a été reporté. [Fichiers de la révision proposée](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825)

### Mise au point T003

L'essai reprend BAAI à la même révision et les 30 questions de mise au point de T002 dans chaque périmètre, après cinq échauffements. Trois profils permettent de mesurer séparément l'effet du délai à fenêtre constante et celui de la fenêtre à délai constant. Les profils sont réservés au banc de mesure.

| Candidats | Délai par appel | Comparaison |
|---:|---:|---|
| 12 | 2 s | Réduction de la fenêtre par rapport à T002 |
| 12 | 8 s | Allongement du délai à fenêtre constante |
| 20 | 8 s | Élargissement de la fenêtre au même délai |

Depuis `backend/`, `python -m tests.evaluations.rerank_benchmark --real --candidates 12 --timeout 8` mesure un profil et sa recherche hybride appariée sur `forge_test`. Le banc relève le taux de lots terminés, la médiane, le p95 et la RAM libre minimale. Il vérifie la présence des poids locaux et exige au moins **4,20 Gio libres avant de charger le reclasseur**, avec les embeddings actifs. Ce seuil reprend le pic résident de 3,20 Gio relevé en T019 et la marge de 1 Gio. Une première vérification avant chargement évite de démarrer les embeddings si le poste est déjà sous ce seuil. [Revue T019](review.md#budget)

Dans les rangs de la 007, tranche de mise au point uniquement, une fenêtre de 12 conserve au moins un passage attendu pour les **33 questions avec réponse sur 33**, contre 32 dans les huit premiers. Sur les 30 questions retenues par le banc, elle en conserve 30 contre 29 dans les huit premiers. Une fenêtre de 20 ou 50 donne la même couverture de la première source attendue sur cet échantillon. Q034 a son premier passage attendu au rang 9. Cela justifie de mesurer le profil de 12 candidats en premier. [Résumé de référence hybride](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

**Mesures du 22 décembre 2026, 12 candidats et 8 s.** Même poste, 30 paires par périmètre après échauffement, les deux modèles chargés.

| Périmètre | Hybride médiane | Hybride p95 | Tentative médiane | Tentative p95 | Lots complets dans le délai |
|---|---:|---:|---:|---:|---:|
| Sans Drive | 384,6 ms | 477,4 ms | 8 358,5 ms | 8 450,6 ms | 7/30 |
| Avec Drive simulé | 404,7 ms | 489,1 ms | 8 408,0 ms | 8 507,8 ms | 9/30 |

Au total, **16 lots sur 60** finissent à temps (27 %) ; les 44 autres reviennent à l'ordre hybride après environ 8 s d'attente. Le minimum est de **1,83 Gio libres**. Le banc a besoin d'environ 7 Gio libres avant chargement : bge-m3 en prend 2,6 à 2,8, et le seuil de 4,20 Gio est vérifié une seconde fois ensuite. Les profils 12 candidats et 2 s, puis 20 candidats et 8 s, n'ont pas été lancés : ils laissent moins de temps par passage que celui-ci. Le choix du budget revient à l'utilisateur.

### Mise à disposition facultative

Après le report initial, l'utilisateur a demandé d'ajouter le reclassement en différant la campagne de mesure complète. Le mode facultatif réutilise BAAI, déjà installé, avec une fenêtre de 50 candidats, 512 tokens par paire, des micro-lots de quatre et un délai configurable de 2 s par défaut. L'opérateur peut le lancer avec `scripts/dev.ps1 -Rerank` ou démarrer le service séparément avec `RERANK_ENABLED`. L'option de campagne `--rerank` applique les réglages du reclasseur au diagnostic, à l'annonce et au rapport. [Activation dans le guide](../../README.md#reclassement-local-facultatif)

## Campagne de niveau 2 et comparaison

- **Autorisation et périmètre.** Le niveau 2 utilise `forge_eval`, le corpus fictif v3, le faux Drive et les modèles de réponse de test. `plan --level 2 --rerank` vérifie que les poids sont présents et que l'index et les vecteurs de la 007 sont entièrement rejouables. Il annonce le pic résident mesuré de 3,20 Gio (T019 ; 2,91 Gio lors de T002), avec un seuil préalable de 4,20 Gio pour garder 1 Gio de marge. Le code quotidien couvre la révision du modèle, la fenêtre et le délai. La clé de cache d'index dépend toujours du corpus, du lecteur, du découpage et de l'embedding. Le reclasseur est chargé dans un processus enfant hors ligne après confirmation. Les appels externes coûtent 0 $. [Contrat de campagne](../../backend/tests/evaluations/execution.py#L161)
- **Fidélité.** L'outil de diagnostic appelle le même reclassement sur son résultat SQL, après transaction et sous la même identité d'organisation, avec son périmètre Drive vérifié. `check_fidelity` compare le préfixe avec les passages captés indépendamment dans l'appel au modèle. Le diagnostic peut lire jusqu'à `max(diagnostic_depth, RAG_TOP_K)` pour vérifier ce préfixe. Les métriques de classement restent à la profondeur du jeu. Le second passage vérifie l'ordre exact lorsque le reclasseur est actif, même entre passages de même score de proximité. [Diagnostic](../../backend/tests/evaluations/campaign.py#L1132)
- **Verdict.** Comparer le niveau 2 de la 010 au rapport hybride v3 de la 007, puis aux 60 questions communes avec la référence. Vérifier 47/49 au rappel@8 et 0,856 au MRR au niveau passage sur les questions communes. Vérifier 8/10 au rappel@1 sur « références exactes » en v3. Afficher les gains, pertes et effectifs par catégorie, langue et partie, avec une ligne pour les sources pertinentes absentes du lot. Les réglages sont figés avant le contrôle.
- **Rapports.** L'identité du rapport ajoute le modèle et la révision du reclasseur, la profondeur, le délai et le seuil mémoire de la campagne réelle. Les compteurs distinguent les issues de reclassement, les retours à l'hybride et la présence de la source attendue dans le lot ou le préfixe RAG. Les rapports antérieurs restent lisibles. Le résumé est versionné et le détail reste local, comme en 005.

## Contrats, données et permissions

| Surface | Changement prévu |
|---|---|
| `POST /api/knowledge-bases/search` | Même requête, même réponse et mêmes erreurs d'embeddings ou de recherche. Le rang définit l'ordre de pertinence. Le champ `score` conserve sa valeur sémantique. |
| `POST /api/agents/rag/invoke` et `/stream` | Mêmes événements et schémas. Le contexte contient les premiers passages du classement effectif. |
| Frontend | Adapter la phrase explicative des résultats et son test. Conserver le score, les limites, le rendu texte et les avis Drive existants. |
| Postgres | Réutilisation des requêtes et transactions existantes avec `forge_app`. Le worker garde ses droits actuels. Aucune migration, table, nouvelle permission ou fonction SQL. Aucun rôle pour le processus de reclassement. |
| Télémétrie | Le résultat de chaque tentative est disponible à l'opérateur et agrégé dans les rapports. Les journaux d'organisation gardent les compteurs autorisés sur les passages fournis. |

## Conformité à la constitution

| Principes | Application |
|---|---|
| I et II | Quatre décisions validées dans `spec.md`, neuf critères reliés à des tests. La mesure du poste précède la validation du budget. |
| III, IV et V | Reclasseur factice en suite ordinaire. Graphe, outils, prompt et passerelle de conversation réutilisés. Le niveau 2 réel demande un code propre à la campagne. |
| VI | Contrats HTTP et SSE existants. Le changement de sémantique du rang est documenté. |
| VII | Un processus local facultatif réutilise le transport et les bibliothèques existants. Son isolement protège la file d'embeddings et permet le retrait du service en cas de ressources insuffisantes. |
| VIII et IX | Motifs fermés, délais bornés, secret masqué, modèle local figé, aucun texte de requête dans les journaux. |
| X et XI | RLS et filtres actuels avant le reclassement. Contrôle Drive préalable et relecture des droits des citations. |
| XII | Le reclasseur note des paires et ne produit que des nombres. Les protections existantes du contenu restent appliquées dans le prompt et dans le rendu frontend. |

## Fichiers et vérifications prévus

| Fichiers | Travail prévu |
|---|---|
| `backend/app/ingestion/rerank_service.py`, `backend/app/ingestion/local_models.py` | Client et service local, chargement et contrôle des seuls artefacts du modèle. La vérification de disponibilité de l'ingestion ne dépend pas du reclasseur. |
| `backend/app/services/rerank.py`, `backend/app/services/drive_access.py`, `backend/app/main.py` | Fonction commune de réordonnancement et de retour à l'ordre hybride. Injection du client et des fakes dans l'application. |
| `backend/app/api/routes/search.py`, `backend/app/api/routes/agents.py`, `backend/app/schemas/search.py` | Relier la recherche directe et le RAG au même reclasseur et documenter le rang. |
| `backend/app/core/config.py`, `.env.example`, `README.md`, `docs/architecture.md` | Réglages, démarrage optionnel, exploitation et limites du poste. |
| `frontend/src/features/knowledge-bases/SearchPanel.tsx` et son test | Libellé de pertinence et conservation explicite du score par le sens. |
| `backend/tests/evaluations/{campaign,execution,reports}.py`, `backend/tests/evaluations/__main__.py` | Diagnostic commun, empreinte du plan, identité, verdict et mesure de ressources dans les rapports. |
| `backend/tests/services/test_rerank.py`, `backend/tests/api/test_reranking.py`, `backend/tests/ingestion/test_rerank_service.py`, tests d'évaluation | Contrats du reclassement, accès, délai, erreurs, égalités et comparabilité. |

| AC | Preuve prévue |
|---|---|
| AC-1 | Test d'API paramétré sur recherche directe, RAG `invoke` et `stream`. Un passage au rang 16 monte dans les huit et garde son identifiant et sa source. |
| AC-2 | Test d'API avec un reclasseur qui enregistre ses entrées, deux organisations, une base illisible et un Drive simulé. Assertions sur le lot, les résultats, le contexte et les citations. |
| AC-3 | Test du départage stable par l'ordre hybride, comparaison des limites 8 et 20 et cas `k > 50`. |
| AC-4 | Rapport de niveau 2 avec les catégories interlangues et références exactes. Test de rapport sur les dénominateurs et les rangs ciblés. |
| AC-5 | Test d'écran sur l'ordre et le score. Test de fidélité du diagnostic au contexte réellement fourni. |
| AC-6 | Tests paramétrés sur indisponibilité, délai et réponse invalide. Vérification du retour intégral et du journal épuré. Test de concurrence du processus local. |
| AC-7 | Test de base vide avec appels au reclasseur et au modèle comptés à zéro. |
| AC-8 | Campagne locale sur v3, deux classements, comparaison des rangs et test de lecture du rapport versionné. Verdict explicite sur les trois seuils. |
| AC-9 | Banc local apparié avec médiane, p95, mémoire de pointe et reprises à l'ordre hybride. Le rapport compare les valeurs au budget validé. |

**Dépendances** — Torch, Transformers et Safetensors sont présents dans l'environnement verrouillé du projet. Les poids du modèle sont le seul ajout de distribution prévu. Le premier essai mesure le modèle CPU proposé avant toute décision de quantification ou de dépendance supplémentaire.
