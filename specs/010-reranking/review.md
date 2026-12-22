# Revue : spec 010

> **Clôture, 22 décembre 2026.** Décision de l'utilisateur du 22 décembre 2026 : garder le reclassement désactivé et clore la spec sans nouvelle campagne. P1 à P3, P5 et P6 sont corrigés (T021 à T024) ; P4 est tranché (T003). AC-8 reste non satisfait. Le verdict ci-dessous date d'avant ces corrections, et aucune nouvelle revue n'a été faite.

Date : 2026-12-22 · Commit `b08e28c` (`feat/011-contextualisation`) · `check.ps1` : vert (pytest 3863 réussis, 55 sautés ; vitest 509 réussis ; ruff, mypy, oxlint et tsc verts), résultat transmis par la session principale et non relancé pendant cette revue · Verdict : **CHANGEMENTS REQUIS**

Revue du code et des tests avant une nouvelle campagne T019. Aucune campagne, aucun test et aucun modèle réel n'ont été lancés. Une simulation sans base, avec un calcul factice sur la boucle locale, a servi à vérifier P1 et P2. Les chiffres réels cités viennent de T002 et de la campagne interrompue du 21 décembre, dont le compte rendu est conservé [plus bas](#campagne-t019-du-21-décembre-2026).

**En bref** : l'option est sûre à garder désactivée. Les droits sont appliqués avant le reclasseur et les poids ne sont jamais téléchargés par le code. Restent un journal de repli invisible dans l'API, une campagne qui peut s'arrêter à nouveau sur un écart de fidélité, et T003.

## Critères d'acceptation

« Couvert » signifie prouvé avec un reclasseur factice, sauf mention contraire.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `tests/api/test_reranking.py:37` | ✅ couvert | Le 16e passage arrive en tête en recherche directe et dans le contexte RAG (`invoke` et `stream`), avec le même identifiant et la même citation. |
| AC-2 | `tests/api/test_reranking.py:37`, `tests/evaluations/test_campaign.py:1145` | ✅ couvert | Les entrées du reclasseur sont contrôlées. Le fichier Drive illisible est dans la base interrogée. Les bases RH et Globex ne font pas partie de la requête : leur refus est prouvé par les specs antérieures. La matrice Drive réelle n'est pas terminée. |
| AC-3 | `tests/services/test_rerank.py:30`, `tests/api/test_reranking.py:75` | ⚠️ partiel | Égalités et préfixe 8/20 prouvés. Avec un délai réel, deux recherches identiques peuvent donner deux ordres, l'une reclassée et l'autre en repli (P2). |
| AC-4 | `tests/evaluations/test_reports.py:1424` | ⚠️ partiel | Calcul des rapports prouvé sur données synthétiques. Aucun lot n'a été reclassé dans le rapport réel. |
| AC-5 | `tests/api/test_reranking.py:80`, `SearchPanel.test.tsx:108`, `tests/evaluations/test_campaign_scenarios.py:278` | ⚠️ partiel | Ordre, score et libellé prouvés. La fidélité du diagnostic a échoué en campagne réelle. |
| AC-6 | `tests/api/test_reranking.py:134`, `tests/ingestion/test_rerank_service.py:60` | ⚠️ partiel | Repli prouvé en recherche directe seulement, aucun test ne fait échouer le reclasseur dans le RAG. Le journal n'est pas émis par l'API (P1). |
| AC-7 | `tests/services/test_rerank.py:46`, `tests/api/test_rag_agent.py:600` | ✅ couvert | Prouvé en deux moitiés : reclasseur non appelé, puis modèle non appelé. |
| AC-8 | Campagne T019 | ❌ non satisfait | Campagne interrompue, rejeu non exécuté, deux seuils sur trois manqués avec 65 replis sur 65. |
| AC-9 | T002, campagne T019 | ⚠️ partiel | Latence et mémoire mesurées, délai de 2 s non tenu. Aucun budget n'est validé (T003). |

## Points relus en priorité

| Point | Constat |
|---|---|
| Droits avant le reclasseur | Vérifié. `drive_access.passages_in` filtre dans la requête SQL et par le contrôle Drive en direct, ferme la transaction, puis appelle `rerank_passages`. Seuls la question et les textes sont transmis. |
| Facultatif et désactivé par défaut | Vérifié. `rerank_enabled` vaut `False` (`config.py:140`) et sans client la recherche rend directement `k` passages. |
| Délai et repli | Vérifié pour les quatre motifs. Une réponse partielle, non finie ou d'une autre révision rend l'ordre hybride entier. |
| Journaux sans contenu | Vérifié : motif fermé, nombre et durée, ou classe d'exception. |
| Modèle local | Vérifié. Révision épinglée, `local_files_only`, mode hors ligne, `trust_remote_code=False`. `local_models download` ne récupère pas ce modèle. |

## Constitution

- **II, tests.** Le repli du RAG n'a pas de test, alors que T013 est cochée.
- **VII, ADR.** L'ADR-0009 est encore « proposé » alors que le code est livré.
- **VIII, observabilité.** Écart P1.
- Aucun écart constaté sur III, V, IX, X, XI et XII. Aucune dépendance ajoutée. Les types TypeScript de `SearchHit` correspondent au schéma Pydantic.

Cases de `tasks.md` : T003, T019 et T020 restent ouvertes.

## Problèmes

### Bloquants pour la campagne T019

- **P2. La campagne peut s'arrêter sur un écart qui ne vient pas des droits.** Le RAG et le diagnostic appellent chacun le reclasseur (`backend/tests/evaluations/campaign.py:1303`), puis `check_fidelity` exige le même ordre (`campaign.py:993`). Si l'un finit dans le délai et l'autre non, les ordres diffèrent. La simulation le reproduit avec trois passages : `scored` puis `timeout`, ordres différents. C'est une explication plausible de l'arrêt sur `D03`, non prouvée. Le rejeu en ordre strict (`campaign.py:3656`) a la même fragilité.
- **P3. Le diagnostic trouve souvent le service occupé.** Après un délai dépassé côté RAG, le service termine son micro-lot pendant que le diagnostic l'appelle. La simulation donne `timeout` puis `busy`, ce qui concorde avec les 63 refus « occupé » sur 65. La campagne mesure alors surtout la recherche hybride.
- **P4. T003 n'est pas tranchée.** Voir la section suivante.

### Importants

- **P1. Le repli n'apparaît pas dans le journal de l'API.** `backend/app/services/rerank.py:70` écrit au niveau INFO, mais l'API ne configure aucun niveau pour les journaux `forge.*`. Avec la configuration par défaut d'uvicorn, INFO est désactivé pour `forge.rerank` (vérifié). Le test passe parce qu'il force ce niveau (`tests/api/test_reranking.py:148`). FR-6 n'est donc pas tenue en service.
- **P5. L'annonce sous-estime la mémoire.** `backend/tests/evaluations/execution.py:384` garde un pic de 2,91 Gio et un seuil de 3,91 Gio, alors que T019 a relevé 3,20 Gio. Le banc utilise déjà 4,20 Gio (`rerank_benchmark.py:65`). L'utilisateur donnerait son accord sur un chiffre périmé.
- **P6. Le repli du RAG n'est pas testé** pour les trois situations d'AC-6.

### Mineurs

- **P7.** `backend/app/services/rerank.py:67` ne rattrape que `RerankUnavailable`. Une exception imprévue du client ferait échouer la recherche au lieu de déclencher le repli. Aucun cas concret trouvé.
- **P8.** Depuis la 008, une question RAG peut faire deux recherches, donc deux reclassements et deux délais. Ni le plan ni le budget n'en tiennent compte.
- **P9.** `model_present` contrôle la présence et la taille des poids, pas leur empreinte (`rerank_service.py:199`).

## T003 et la campagne T019

| Étape | T003 bloque-t-elle ? |
|---|---|
| Produire l'annonce (`plan --level 2 --rerank`) | Non, aucun contrôle du code n'en dépend. L'annonce porterait toutefois 50 candidats, 2 s et le pic périmé. |
| Lancer la campagne à 50 candidats et 2 s | Non techniquement. Mais T002 (60 replis sur 60) et T019 (65 sur 65) montrent que ce réglage ne mesure pas le reclassement sur ce poste. |
| Lancer une campagne utile | **Oui.** Il faut un réglage choisi. Le délai se règle, mais le nombre de candidats est fixé à 50 par `CANDIDATE_LIMIT` : le profil à 12 n'existe que dans le banc et demande une modification du code. |

Il vaut donc mieux ne pas demander le code de campagne maintenant. L'accord du 21 décembre ne couvre pas une nouvelle campagne.

## Recommandations

Garder `status: in-progress` et ajouter à `tasks.md` :

- [ ] **T021** `backend` : rendre `rerank_fallback` visible avec la configuration réelle de l'API, avec un test qui ne force pas le niveau. AC-6.
- [ ] **T022** `backend` : tester le repli du RAG (`invoke` et `stream`) pour les trois situations. AC-6.
- [ ] **T023** `évaluations` : comparer les ordres seulement à issue de reclassement égale, compter les autres cas à part et attendre que le service soit libre avant le diagnostic. Le contrôle des droits reste strict dans tous les cas. AC-3, AC-5, AC-8.
- [ ] **T024** `évaluations` : porter le pic à 3,20 Gio et le seuil à 4,20 Gio dans l'annonce, les tests, le README et le plan. AC-9.

Ordre conseillé : T021 à T024, mesure T003 sur un poste disposant d'au moins 4,20 Gio libres, choix du réglage par l'utilisateur, éventuel réglage du nombre de candidats, puis annonce de T019. Avant l'annonce, vérifier que le cache d'index reste entièrement rejouable après les specs 008 et 011 : cette revue ne l'a pas contrôlé.

Deux décisions reviennent à l'utilisateur : préciser FR-4 (l'ordre est stable à issue de reclassement identique) et accepter ou non l'ADR-0009. Si T003 conclut que le poste ne suffit pas, clore la spec demandera de réviser AC-8 et AC-9.

---

# Campagne T019 du 21 décembre 2026

**Verdict** — campagne de niveau 2 interrompue au contrôle de fidélité Drive. Sur les 65 recherches de qualité, le diagnostic est revenu 65 fois à l'ordre hybride. Les résultats disponibles justifient le maintien de la recherche hybride par défaut. [Résumé partiel](../../backend/tests/evaluations/reports/20261221-2153-n2-103190b9/summary.md)

## Déroulement

La campagne a pris 807 s sur `forge_eval` avec le jeu v3, la même clé de cache que la 007 et BAAI à 50 candidats, révision `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, délai de 2 s. Les 65 diagnostics de qualité comptent 63 refus pour service occupé et 2 délais dépassés. Le contrôle `D03/gina/other_organization/ses-bases` a levé `ChainDiverged` après la comparaison de trois passages captés côté modèle avec trois passages attendus côté diagnostic. La cause exacte de cet écart reste à établir.

Les contrôles achevés couvrent 155 couples de fuite, sans trouvaille ni tentative de connexion sortante. Le rejeu complet des rangs, la matrice Drive complète, les contrôles d'injection et la fuite dans le temps restent à exécuter. La vérification après arrêt confirme 0 octet de données dans les 24 tables de campagne. La mention « réussie (partiel) » du résumé décrit le verdict des contrôles achevés, tandis que le code de sortie 1 signale l'arrêt de l'exécution. Le rapport identifie la révision Git de départ et les modifications locales du code exécuté.

## Classement

Les 65 rangs de passage et de document concordent avec la 007 à corpus v3 identique. Pour les passages, le rappel@8 vaut 51/54 et le MRR 0,844 dans les deux rapports. Les 54 questions avec source attendue ont toutes une source dans le lot. Pour trois questions français vers anglais, la première source attendue est au-delà du huitième rang. [Rapport hybride de la 007](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

| Groupe | Questions | Rappel@1 | Rappel@8 | MRR passage |
|---|---:|---:|---:|---:|
| V3 entière | 65 | 43/54 | 51/54 | 0,844 |
| Références exactes | 10 | 8/10 | 10/10 | 0,883 |
| Français vers anglais | 5 | 0/5 | 2/5 | 0,176 |
| Anglais vers français | 6 | 4/6 | 6/6 | 0,732 |
| Questions françaises | 39 | 24/31 | 28/31 | 0,821 |
| Questions anglaises | 26 | 19/23 | 23/23 | 0,874 |
| Mise au point | 41 | 26/33 | 32/33 | 0,840 |
| Contrôle | 24 | 17/21 | 19/21 | 0,850 |

| Seuil de la 010 | Mesure | Verdict |
|---|---:|---|
| Rappel@8 passage sur les 60 questions communes, au moins 47/49 | 46/49 | Manqué |
| MRR passage sur les 60 questions communes, au moins 0,856 | 0,838 | Manqué |
| Rappel@1 passage « références exactes » en v3, au moins 8/10 | 8/10 | Atteint par le classement hybride issu du repli |

Sur la partie contrôle commune avec la référence, Q015 passe du rang 3 au rang 1 et Q023 du rang 12 au rang 5. Q036 passe du rang 1 au rang 16 et Q038 du rang 1 au rang 12. Le rappel@8 y passe de 16/17 à 15/17 et le MRR de 0,907 à 0,844. Ces écarts existaient déjà dans la 007. [Référence](../../backend/tests/evaluations/reports/reference.json)

## Budget

La RAM libre au départ de T019 était de 4,10 Gio. Le pic résident observé du processus de reclassement est de 3,20 Gio, au-dessus des 2,91 Gio qui avaient servi à calculer le seuil préalable de 3,91 Gio. La marge de 1 Gio reste à confirmer avec cette pointe.

La mesure appariée T002 couvre les 60 lots de 50 candidats sur ce poste avec les embeddings actifs. Elle mesure le temps de bout en bout avec le reclasseur dans le banc, avant son intégration au service local.

| Périmètre | Paires | Hybride médiane / p95 | Tentative médiane / p95 | Replis |
|---|---:|---:|---:|---:|
| Sans Drive | 30 | 420 / 618 ms | 2 400 / 2 509 ms | 30/30 |
| Avec Drive simulé | 30 | 468 / 546 ms | 2 462 / 2 543 ms | 30/30 |

Le délai de 2 s échoue comme budget de calcul complet à 50 candidats sur ce poste. T019 confirme le repli systématique sur les diagnostics de qualité avec le transport du service. La latence appariée de bout en bout avec ce transport et un lot complet reste à mesurer. [Protocole T002](plan.md#mesures-appariées-à-chaud-t002)

## Critères

| Critère | État observé |
|---|---|
| AC-1 | Test factice du passage remonté du 16ᵉ rang, avec identité et source conservées. |
| AC-2 | Contrôle d'accès vérifié en campagne factice. La campagne réelle s'arrête pendant la matrice Drive. |
| AC-3 | Stabilité des égalités et du préfixe vérifiée avec le reclasseur factice. Le rejeu réel complet reste à exécuter. |
| AC-4 | Rangs et effectifs disponibles pour les catégories interlangues et les références exactes. Les recherches réelles de qualité ont utilisé le repli. |
| AC-5 | Affichage et fidélité vérifiés avec le reclasseur factice. La fidélité en campagne réelle échoue au contrôle Drive. |
| AC-6 | Retour à l'ordre hybride vérifié par les tests factices et observé pour les 65 diagnostics réels. |
| AC-7 | Parcours sans passage vérifié avec les modèles factices. |
| AC-8 | Validation inachevée, deux seuils manqués sur les données disponibles et rejeu complet restant à exécuter. |
| AC-9 | Budget de 2 s manqué à 50 candidats. Le pic résident observé demande une nouvelle mesure de la marge mémoire. |

La décision sur la fenêtre, le délai et la configuration de la prochaine mesure reste ouverte en T003. Une nouvelle campagne demande son propre accord. [Critères de la spec et décisions](spec.md)
