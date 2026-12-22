# Tâches de la spec 011 — Contextualisation des passages

**État** — plan et découpage validés le 22 décembre 2026. Spec close le même jour sans campagne réelle, par décision de l'utilisateur. [Spec](spec.md) · [Plan](plan.md) · [ADR-0010](../../docs/adr/0010-contextualisation-locale-des-passages.md)

Pour chaque tâche qui modifie le code, écrire le test, le voir échouer pour la raison attendue, puis consigner sa réussite après l'implémentation. Utiliser des modèles factices dans la suite ordinaire. Les suites qui écrivent dans `forge_test` s'exécutent successivement.

## Phase 1 — Préparation du texte et migration

- [x] **T001** `backend` — Définir les politiques d'entrée `raw-v1` et `context-v1` et le réglage du worker. Garder `raw-v1` par défaut. **Test** — la configuration accepte les deux valeurs et refuse une valeur inconnue. **AC-1, AC-6**.
- [x] **T002** `backend` — Composer l'entrée de l'encodeur à partir du nom canonique, des titres dans l'ordre et du texte source. Normaliser uniquement les métadonnées. **Test** — `test_embedding_input.py` couvre les titres en français et en anglais, l'absence de titres et la différence entre deux sources au texte identique. **Dépend de T001. AC-1, AC-2**.
- [x] **T003** `backend` — Borner l'entrée assemblée avec le compte exact du tokenizer et ses jetons spéciaux. Réduire les métadonnées avant de toucher au texte. Compter le retour au texte brut lorsque son entrée occupe déjà le budget. **Test** — chemin long, limites de tokens et de trame, texte source conservé. **Dépend de T002. AC-2, AC-8**.
- [x] **T004** `backend` — Ajouter les métadonnées de politique et de reprise aux documents, puis le type fermé à la file existante. Les lignes historiques reçoivent `raw-v1` et `content`. **Test** — migration sur des documents et des tâches existants, états fermés, retour de schéma sur base d'essai. **Dépend de T001. AC-6**.
- [x] **T005** `backend` — Accorder au worker la mise à jour des vecteurs sous RLS. Vérifier les droits de référence sur les colonnes, l'API et les autres organisations. **Tests** — `test_db_roles.py` et `test_isolation.py` couvrent l'écriture du vecteur sous la bonne organisation et les refus sur le texte, le rattachement et les vecteurs hors organisation. **Dépend de T004. AC-5, AC-6**.

## Phase 2 — Ingestion, reprise et droits

- [x] **T006** `backend` — Appliquer la politique à l'ingestion de contenu pour les dépôts et Drive. Revalider le nom sous verrou avant publication et recalculer si le nom a changé. **Tests** — `test_context_embeddings.py` enregistre les entrées de l'embedder factice. `test_search_terms_ingestion.py` vérifie les mots exacts identiques entre politiques. **Dépend de T003, T004. AC-1, AC-3, AC-4**.
- [x] **T007** `backend` — Adapter la réservation existante aux deux types de tâche, avec priorité au contenu, bail et échéance conservés. **Test** — `test_claim_function.py` vérifie la priorité, la concurrence entre workers et les seuls droits d'exécution de la fonction. **Dépend de T004, T005. AC-5, AC-6**.
- [x] **T008** `backend` — Ajouter la commande de progression et de mise en file bornée pour une organisation explicite. Compter les documents historiques, contextualisés, à rafraîchir, en cours et à réingérer. Préserver les tâches déjà en file et accepter le retour à `raw-v1`. **Test** — `test_context_backfill.py` couvre deux organisations, plusieurs passages de la commande et un autre modèle d'embeddings. **Dépend de T004, T007. AC-5, AC-6, AC-8**.
- [x] **T009** `backend` — Lire un instantané des passages indexés, calculer les vecteurs hors transaction et les publier sous bail en une transaction. Vérifier l'absence de modification du document et des passages avant l'écriture. **Test** — la reprise conserve le nombre et les identifiants des passages, leur texte, leurs repères et les mots exacts. **Dépend de T003, T005, T007. AC-3, AC-6**.
- [x] **T010** `backend` — Préserver la dernière indexation lors des abandons, échecs et interruptions de reprise. Configurer le retour du document dans la liste des reprises à faire et journaliser le motif sans contenu. **Test** — interruption parmi deux documents, perte de bail, vecteur invalide et reprise réussie en conservant les citations. **Dépend de T008, T009. AC-3, AC-6**.
- [x] **T011** `backend` — Marquer le contexte à rafraîchir au renommage Drive et vérifier le branchement et l'accès du titulaire pendant la reprise. Réutiliser les mécanismes de refus et de suspension de la 006. **Tests** — `test_drive_content.py` vérifie le nouveau nom après reprise et `test_drive_suspension.py` vérifie le traitement d'un refus. **Dépend de T006, T009. AC-4, AC-5**.
- [x] **T012** `backend` — Promouvoir une reprise de contexte en ingestion de contenu si une nouvelle version Drive arrive, et invalider le bail précédent. **Test** — un calcul retardé ne publie rien après promotion. La tâche de contenu indexe finalement le nouveau nom et les nouveaux titres. **Dépend de T007, T010, T011. AC-4, AC-6**.
- [x] **T013** `backend` — Vérifier les deux parcours de recherche et les citations avec des passages contextualisés. **Tests API** — retrouver le bon document au texte identique, reconnaître le texte et les repères source, couvrir deux organisations, une base illisible et un fichier Drive inaccessible. Révoquer le droit Drive entre génération et ouverture d'une citation. **Dépend de T006, T009, T011, T012. AC-1, AC-3, AC-4, AC-5**.

## Phase 3 — Comparaison et validation factice

- [x] **T014** `évaluations` — Réutiliser la préparation commune du texte pour prévoir les vecteurs de documents à calculer. Garder les caches de lecture et de question et la clé historique de la 007. Identifier l'index contextualisé par la politique et les noms effectifs des documents. **Test** — le corpus témoin accepte la clé historique, le changement de politique ou de nom modifie la clé contextualisée et les vecteurs attendus. **Dépend de T003, T006. AC-7**.
- [x] **T015** `évaluations` — Exposer les deux politiques dans les campagnes. Garder le reclassement désactivé pour la comparaison de la 011 et faire figurer la politique dans l'annonce et le code de confirmation du niveau 2. **Tests** — `test_execution.py` couvre un code appartenant à l'autre politique, un mode incompatible et le refus de tout niveau 2 sous pytest. **Dépend de T013, T014. AC-7, AC-8**.
- [x] **T016** `évaluations` — Inscrire la politique dans le rapport, conserver la lecture des anciens résumés, puis comparer les rangs, rappels et MRR. Vérifier les trois planchers et le gain attendu sur les titres seuls ou les recherches interlangues. **Test** — `test_reports.py` compare les deux politiques sur des cas synthétiques aux seuils exacts. Il vérifie les effectifs par catégorie, langue et partie. **Dépend de T014, T015. AC-7**.
- [x] **T017** `évaluations` — Instrumenter séparément la reprise (durée, documents, passages, mémoire de pointe) et la recherche appariée (médiane, p95). **Test** — injecter des relevés factices et vérifier les valeurs et unités du résumé. **Dépend de T008, T015, T016. AC-8**.
- [x] **T018** `évaluations` — Exécuter le niveau 1 contextualisé avec le jeu v3 et la suite `scripts/check.ps1`. **Preuves** — comparaison du diagnostic avec le préfixe RAG, contrôles d'accès et d'injection, aucun accès réseau externe et nettoyage de `forge_test`. **Dépend de T010, T012, T013, T016, T017. AC-1 à AC-8**.

## Phase 4 — Exploitation et mesure sur accord

- [x] **T019** `docs` — Documenter la configuration initiale, les commandes de progression et de reprise, le retour à `raw-v1` et l'incidence sur les citations. Mettre à jour le guide, l'architecture et les consignes backend. **Preuve** — parcours opérateur reproduit avec le worker et les embeddings factices. **Dépend de T008, T010, T012, T018. AC-6, AC-8**.
- **T020** `évaluations` — **Abandonnée (décision de l'utilisateur, 22 décembre 2026)**, non réalisée. Prévu : Après accord distinct et réception du code de confirmation, mesurer la mise au point puis le contrôle en niveau 2 sur `forge_eval` avec le témoin hybride de la 007. Figer la recette avant le contrôle. **Preuves** — rapport des deux états d'indexation, des rangs, des autorisations, des seuils et des ressources. **Dépend de T018 et de l'accord de campagne. AC-5, AC-7, AC-8**.
- **T021** `docs` — **Close par décision de l'utilisateur (22 décembre 2026)**, sans mesures ni nouvelle revue : `raw-v1` reste par défaut. Prévu : Rédiger la revue finale, comparer les résultats aux seuils et soumettre l'activation à décision. **Preuves** — `review.md`, suivi et ADR mis à jour avec les mesures et la décision utilisateur. **Dépend de T019, T020. AC-7, AC-8**.

## Phase 5 — Corrections de la revue (review.md, validées par l'utilisateur le 2026-12-22)

T023 et T024 précèdent T020, avec un niveau 1 complet rejoué en `context-v1`. Après un renommage Drive, la reprise reste lancée par l'opérateur (décision de l'utilisateur).

- [x] **T022** `backend` — Traiter `DriveError` pendant une reprise comme pendant une ingestion de contenu : branchement retardé, tentative non comptée. **Test** — Google en panne puis rétabli (P1).
- [x] **T023** `évaluations` — Refuser un témoin ou une variante interrompus, un modèle, un lecteur ou un découpage différents, et un témoin dont les rangs s'écartent de la 007. Ajouter les groupes catégorie et partie (P2, P3).
- [x] **T024** `évaluations` — Mesurer les latences dans les mêmes conditions, index alternés et recherches répétées. Préciser ce que couvre le pic mémoire, compter les contextes omis et corriger l'annonce (P4, P5, P7).
- [x] **T025** `backend` — Tester l'ouverture d'une citation après une reprise, puis après un renommage Drive suivi d'une reprise (P6).

## Récapitulatif des preuves

| Critère | Tâches principales |
|---|---|
| AC-1 | T002, T006, T013, T018 |
| AC-2 | T002, T003, T018 |
| AC-3 | T006, T009, T010, T013, T018 |
| AC-4 | T006, T011, T012, T013, T018 |
| AC-5 | T005, T007, T008, T011, T013, T018, T020 |
| AC-6 | T004, T007, T008, T009, T010, T012, T018, T019 |
| AC-7 | T014, T015, T016, T018, T020, T021 |
| AC-8 | T015, T017, T018, T019, T020, T021 |

## Journal

- **22 décembre 2026.** Découpage sur le plan validé. La mise au point et la validation avec les modèles factices sont planifiées avant la campagne réelle, qui garde son accord distinct.
- **22 décembre 2026 — Phase 1.** T001 à T005 relus et terminés sur le travail repris de la session précédente :
  - `test_config.py::test_embedding_input_policy_defaults_to_historical_input` couvre les deux politiques et le refus d'une valeur inconnue ;
  - `test_embedding_input.py` couvre les titres français et anglais, l'absence de titres, deux sources au texte identique, la limite de tokens et la limite de trame UTF-8 ;
  - `test_migrations.py::test_0009_context_defaults_for_existing_documents_and_jobs` couvre les valeurs historiques et les états fermés ;
  - `test_isolation.py::test_context_embedding_updates_respect_columns_and_organization` couvre l'écriture du vecteur par le worker dans sa seule organisation.
  - Ajouts de cette reprise : `test_claim_function.py::test_returns_identifiers_only` attend la colonne fermée `kind`, et `test_isolation.py::test_api_enqueues_content_jobs_only` vérifie que le rôle de l'API ne peut mettre en file qu'une tâche `content`. Garde vue rouge : avec la politique de 0009 privée de `kind = 'content'` dans `forge_test`, le test échoue (`DID NOT RAISE`) ; la politique a été remise et relue (`pg_policies`), puis le test passe.
  - `tests/db/`, configuration, préparation du texte et compteur de tokens : verts.
- **22 décembre 2026 — T006 et T007.**
  - T006 : `test_context_embeddings.py` vérifie les entrées de l'embedder pour un dépôt et un fichier Drive, ainsi que le recalcul après un renommage pendant le calcul. J'ai ajouté `test_search_terms_ingestion.py::test_exact_words_do_not_depend_on_the_embedding_input_policy` : le même document indexé en `raw-v1` et en `context-v1` garde le même texte, les mêmes titres et les mêmes mots exacts, et seul son vecteur change.
  - T007 : `test_claim_function.py::test_content_precedes_an_older_context_job` vérifie la priorité au contenu. Les tests existants vérifient la concurrence entre workers (`SKIP LOCKED`) et le droit d'exécution réservé au worker.
- **22 décembre 2026 — T008 à T010.**
  - Code :
    - `app/ingestion/context_refresh.py` : commande `status|enqueue --organization <id> [--limit N]`, avec les compteurs seuls et la politique du worker comme cible, `raw-v1` compris. La mise en file est bornée et rejouable (`ON CONFLICT DO NOTHING`, `RETURNING`).
    - `jobs.start_context` et `jobs.publish_context` : instantané sous bail, puis publication en une transaction qui ne met à jour que `chunks.embedding`. Le document est verrouillé avant la tâche. Le nom, l'état, `indexed_at` et la liste des passages sont comparés à l'instantané.
    - `Worker._refresh_context` : le calcul des vecteurs est commun avec l'ingestion (`_vectors`), et un vecteur non fini est refusé. Six événements fermés `context_*` sont ajoutés.
  - Tests : `tests/ingestion/test_context_backfill.py`, quatre tests :
    - compteurs d'une organisation sans aucun nom, mise en file bornée et rejouable, tâche existante conservée, autre modèle laissé à la réingestion, aucune tâche dans l'autre organisation, retour à `raw-v1` ;
    - reprise avec identifiants, textes, titres et mots exacts conservés ;
    - échecs : panne sur un document parmi trois, vecteur invalide, tentatives épuisées qui laissent le document marqué à refaire, jamais en erreur, puis reprise réussie ;
    - renommage pendant le calcul, qui force un recalcul, et bail perdu, qui ne publie rien.
  - Garde vue rouge : sans la comparaison du nom dans `publish_context`, le test du renommage échoue. Le fichier a été restauré, avec la même empreinte SHA-1.
  - `tests/ingestion/` et `tests/db/` : verts.
- **22 décembre 2026 — T011 et T012.**
  - T011 :
    - Code : un renommage Drive (`drive_mirror._update_document`) marque `embedding_context_stale` quand les vecteurs publiés portent le contexte (`context-v1`), sans jamais retirer la marque. Avant tout calcul, la reprise d'un document Drive vérifie le branchement et le titulaire par `DriveSync.content_access`, comme avant la lecture d'un contenu dans la 006. Un retard ou une suspension diffère la tâche, et un branchement disparu l'abandonne.
    - Tests : ils sont dans `test_context_backfill.py`, et non dans `test_drive_content.py` et `test_drive_suspension.py` dont ils réutilisent les aides. Le premier vérifie le renommage, la marque, puis la reprise avec le nouveau nom sans relecture du fichier. Le second vérifie que le titulaire rétrogradé suspend le branchement, que la tâche attend la date de purge et que rien n'est calculé.
    - Garde vue rouge : sans `_check_drive_holder`, le second test échoue. Le fichier a été restauré, avec la même empreinte.
  - T012 :
    - Code : à une nouvelle version Drive, la tâche de reprise devient une tâche de contenu dans la transaction de la synchronisation (`ON CONFLICT … DO UPDATE … WHERE kind = 'context'`). Son bail et ses compteurs sont remis à zéro, et une tâche de contenu déjà en attente reste inchangée.
    - Test : une nouvelle version arrive pendant le calcul. La reprise ne publie rien, puis la tâche de contenu indexe le nouveau nom et le nouveau titre.
    - Garde vue rouge : sans la promotion, le test échoue. Le fichier a été restauré, avec la même empreinte.
  - Question ouverte, à trancher à la revue : un renommage Drive marque le document, mais ne met pas sa reprise en file. Le plan confie la mise en file à la commande de l'opérateur. Une mise en file automatique serait un changement de plan.
  - `tests/ingestion/` et `tests/db/` : verts.
- **22 décembre 2026 — T013.** `tests/api/test_context_search.py`, deux tests sur des documents indexés par le vrai worker en `context-v1` :
  - AC-1 et AC-3 : deux documents au texte identique. Celui dont le contexte correspond à la question a le vecteur le plus proche (score supérieur). Les résultats, les passages transmis au modèle et la citation gardent le texte stocké, ses titres et sa page, jamais le préfixe des vecteurs.
  - AC-5 : des titres distinctifs dans une autre organisation, dans une base dont Eve n'est pas membre et dans un fichier Drive qu'elle ne peut pas ouvrir. Rien n'apparaît dans ses résultats ni dans ce que reçoit le modèle, et les deux bases répondent 404. Une citation Drive rouverte après le retrait du partage est refusée (`access_removed`).
  - Garde vue rouge : avec `raw-v1`, le premier test échoue (scores égaux). Le fichier a été restauré.
- **22 décembre 2026 — Fin de phase 2 et T014.**
  - `check.ps1` vert après la phase 2 : 3 671 tests backend passés et 41 sautés, 507 tests frontend ; ruff, mypy, oxlint et tsc passent.
  - T014 : `chain.index_key` garde la clé historique en `raw-v1` et ajoute, en `context-v1`, la politique et les noms effectifs (`document_names(dataset)` : nom de dépôt ou nom dans le faux Drive). `chain.index_state` cherche les vecteurs sous l'entrée exacte préparée par `prepare_embedding_input`. Test : `test_execution.py::test_contextual_index_keeps_the_historical_key_and_its_own_vectors`.
- **22 décembre 2026 — T015 à T017.**
  - T015 :
    - Code : `CampaignRequest` et `CampaignPlan` portent `embedding_input_policy`. La forme canonique n'inclut la politique que hors de `raw-v1`, donc les codes de la 007 restent valables. L'annonce affiche « Entrée des embeddings ». `--rerank` avec `context-v1` est refusé (le reclassement reste désactivé pour la comparaison). Option `--policy raw-v1|context-v1` de `plan` et `run`, avec par défaut la politique de `.env`. Les réglages de la campagne, l'index (`real_index` : clé, noms effectifs, vecteurs manquants des entrées préparées, jetons spéciaux comptés) et l'identité du rapport utilisent cette politique. La campagne réelle refuse des réglages dont la politique n'est pas celle du plan confirmé.
    - Test : `test_execution.py::test_input_policy_enters_the_code_and_keeps_reranking_off`. Il couvre le code de l'autre politique (aucun démarrage), le mode incompatible refusé avant tout calcul d'index, le refus du niveau 2 sous pytest avec les deux politiques, la politique transmise à l'index et à la campagne, et la clé propre de l'index contextualisé.
    - Garde vue rouge : sans la politique dans la forme canonique, les deux codes sont égaux et le test échoue. Le fichier a été restauré, avec la même empreinte.
  - T016 :
    - Code : l'identité du rapport porte `embedding_input_policy`, et un résumé antérieur se lit en `raw-v1`. `reports.compare_policies(témoin, variante, jeu, planchers)` compte les rangs par groupe (global, catégorie, langue, partie, les deux directions interlangues), les questions gagnées et perdues au rappel@1, au rappel@8 et au MRR, les trois planchers et le gain attendu. Le MRR est comparé exactement, en fractions. Les planchers sont lus dans le rapport de niveau 2 de la 007 (`FLOORS_REPORT`) : 51/54, MRR exact affiché 0,844, 8/10. Les comparaisons avec reclassement, d'un autre jeu ou d'une autre politique sont refusées. La commande `compare` ajoute cette section quand les deux politiques diffèrent.
    - Test : `test_reports.py::test_policies_compare_ranks_floors_and_expected_gain`, sur le vrai rapport 007 et des variantes réglées exactement aux seuils. Il vérifie les effectifs (54 ; 10 références exactes ; fr→en 2/5 ; en→fr 6/6 ; interlangue 8/11), une référence exacte qui perd le premier rang (deux planchers tombent), un titre seul qui gagne le premier rang et une question interlangue qui entre parmi les huit premiers (52/54).
    - Garde vue rouge : sans le « +1 » du gain attendu, le test échoue. Le fichier a été restauré, avec la même empreinte.
  - T017 :
    - Code : `RefreshCost` (durée en s, documents, passages, pic mémoire en Gio, soit la plus forte baisse de la mémoire libre depuis l'avant-reprise), `SearchLatency` (médiane et p95 en ms, appariés par question), `Resources` dans le résumé (clé `resources`, absente des anciens résumés), section « Coûts de l'index et de la recherche » du Markdown, et deux lignes séparées dans la comparaison. Instruments : `execution.MemorySampler`, `campaign.ingestion_events` (événements `forge.ingestion` capturés, champs fermés) et `campaign.measure_refresh`. Chaque recherche de diagnostic garde sa durée (`SearchResult.seconds`).
    - Test : `test_reports.py::test_refresh_and_paired_search_costs_are_measured_apart`, avec des relevés factices (événements, horloge, mémoire, durées). Il vérifie les valeurs et unités, la lecture du résumé et la séparation des deux coûts.
    - Garde vue rouge : un appariement sur l'union au lieu de l'intersection fait échouer le test. Le fichier a été restauré, avec la même empreinte.
- **22 décembre 2026 — T018.**
  - Code : `run --level 1 --policy context-v1`. Le niveau 1 indexe en `raw-v1`, puis la commande de l'opérateur (`context_refresh.enqueue`) et le vrai worker rafraîchissent tout l'index, fichiers Drive compris (`campaign.refresh_index`). Un document resté sans vecteurs contextualisés arrête la campagne. Les sondes de fuite visent le vecteur contextualisé du témoin, pour garder le pire cas. `--rerank` avec `context-v1` est refusé aussi au niveau 1.
  - Niveau 2 : `ForgeEvalBackend` suit le même chemin (index de la 007, puis reprise). Sans cela, le rapport de T020 n'aurait aucun coût de reprise (AC-8). L'annonce compte donc les vecteurs manquants des deux entrées. Quand tous les vecteurs sont rejoués depuis le cache, le coût reste « non mesuré », car rien n'est calculé.
  - Tests : `test_campaign_scenarios.py::test_contextual_level1_refreshes_the_index_and_keeps_the_chain`, et `test_execution.py::test_real_assembly_plays_the_drive_world` avec les deux politiques.
  - Gardes vues rouges : des sondes calculées en `raw-v1` et une reprise incomplète font chacune échouer le premier test. Le fichier a été restauré, avec la même empreinte.
  - Campagne de niveau 1 en `context-v1` (jeu v3) : réussie, 65 questions sur 65 sans divergence entre le diagnostic et le préfixe RAG, 200 couples de fuite sans trouvaille, 23 contrôles d'injection sans échec, aucune connexion sortante, `forge_test` vidée. Reprise : 70 documents, 350 passages, 11,9 s. Avec le faux modèle d'embeddings, les rangs (@1 31/54, @8 43/54, contre 29/54 et 41/54 en `raw-v1`) ne prouvent rien sur la qualité réelle.
  - À régler dans la recette de T020 : la latence médiane varie beaucoup d'une campagne à l'autre pour une même politique (18,5 à 75,7 ms en `raw-v1`, trois exécutions ; cause non établie). Une seule campagne par politique ne suffit pas pour conclure sur la latence : il faut répéter les recherches en alternant les deux index.
  - Vérifications de `check.ps1`, lancées séparément : ruff, mypy, oxlint, tsc, vitest (507 tests) et la suite backend complète sont verts. Une première passe avait échoué sur cinq tests de `test_execution.py` : la fausse chaîne n'avait pas l'attribut `refresh`.
- **22 décembre 2026 — T019.**
  - Documentation : README, `docs/architecture.md`, `docs/commandes.md`, `docs/backend/recherche.md`, `docs/backend/evaluations.md` et `backend/CLAUDE.md` décrivent la configuration initiale, la progression, la reprise, le retour à `raw-v1` et l'incidence sur les citations.
  - Test : `tests/ingestion/test_context_backfill.py::test_operator_path_to_the_context_and_back` reproduit le parcours de l'opérateur avec le vrai worker et des embeddings factices.
- **22 décembre 2026 — T022 et T025** (corrections de la revue).
  - **T022** : défaut reproduit avant le code (reprise abandonnée après une panne de Google). La panne retarde maintenant tout le branchement et ne compte aucune tentative ; testé sur quatre pannes de suite, puis au retour de Google.
  - **T025** : une citation donnée avant la reprise s'ouvre sur le même passage après elle, puis après un renommage Drive et une seconde reprise, sous le nouveau nom. Aucun défaut trouvé.
- **22 décembre 2026 — T023 et T024** (corrections de la revue).
  - **T023** : `compare_policies` refuse un rapport partiel ou sans une question, une configuration différente et un témoin dont un rang s'écarte de la 007, avec la raison. Groupes ajoutés : catégorie et partie, interlangue et partie. Gardes vues rouges par mutation : rapport partiel, rangs, configuration.
  - **T024** : `paired_latency` compare les deux index dans la même campagne, en les alternant (témoin, variante, variante, témoin), avec 3 recherches comptées par bloc après un passage à blanc. La table est réécrite avant chaque bloc, et l'index finit toujours sur la variante (garde vue rouge). Le rapport compte les contextes omis et précise que la mémoire mesurée exclut le modèle déjà chargé. L'annonce donne le nombre de vecteurs que le service recalculera, cache compris.
  - Niveau 1 complet rejoué en `context-v1` après la fusion de la 008 (P10) : réussi, 65 questions sur 65, 228 couples de fuite sans trouvaille, 23 contrôles d'injection sans échec.
  - Restent acceptés : P8 (garder le résumé de la première campagne complète, ou vider le cache), P9 (le niveau 2 affiche les deux parties) et P11 (un contexte raccourci n'est pas compté).
  - **Vérification du lot 008-T027, 011-T023 et T024** : mêmes contrôles que `check.ps1`, en parts parallèles (`check.ps1` lui-même non relancé). Backend : 3 876 réussis, 54 sautés ; interface : 509 réussis ; ruff, mypy, oxlint et tsc verts.
- **Clôture, 22 décembre 2026** (décision de l'utilisateur) : T020 est abandonnée ; aucune campagne réelle n'a été lancée. Non prouvés : le gain de `context-v1` avec le vrai modèle (décision 3), et la partie réelle d'AC-7 et d'AC-8 (rangs, durée de reprise, ressources, latences). L'ADR-0010 reste proposé. Aucune nouvelle revue n'a été faite après les corrections T022 à T025. L'outil est prêt : une campagne reste possible plus tard, avec de nouvelles annonces et de nouveaux codes.
