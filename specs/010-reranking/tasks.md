# Tâches de la spec 010 — Reclassement des passages

**État** — close le 22 décembre 2026 par décision de l'utilisateur : ajout facultatif, désactivé par défaut. La campagne T019 est abandonnée, AC-8 n'est pas satisfait. [Spec](spec.md) · [Revue de la campagne](review.md) · [ADR-0009](../../docs/adr/0009-reclassement-local-apres-controle-des-droits.md)

Pour chaque tâche qui modifie le code, écrire le test, le voir échouer pour la raison attendue, puis vérifier sa réussite. Les tests ordinaires utilisent des passages fictifs et un reclasseur factice. Les tâches sont ordonnées ci-dessous. Les suites qui utilisent la même base de test tournent l'une après l'autre.

## Phase 0 — Mesures préalables à la validation du plan

- [x] **T001** `évaluations` — Mesurer la recherche hybride seule sur le poste cible, service d'embeddings actif. Utiliser le corpus fictif v3 et rejouer les vecteurs des passages. Chronométrer la recherche directe avec calcul des vecteurs de question, en séparant les cas avec et sans Drive simulé. **Preuve** — [médiane, p95, mémoire et conditions de mesure](plan.md#point-de-départ-mesuré-t001). **AC-9**.
- [x] **T002** `évaluations` — Mesurer la pointe du reclasseur local à la révision retenue, après accord pour récupérer les poids. Utiliser les mêmes questions de mise au point et des passages fictifs, avec le service d'embeddings actif. **Preuve** — [pic au chargement et durée du lot de 50 candidats](plan.md#première-mesure-réelle-t002), [mesures à chaud et ressources restantes](plan.md#mesures-appariées-à-chaud-t002). **Dépend de T001. AC-9**.
- [x] **T003** `docs` — Fixer le budget et la fenêtre avant une éventuelle activation par défaut. [L'ajout facultatif est autorisé avec un délai provisoire configurable](plan.md#mise-à-disposition-facultative). **Preuve attendue** — budget mesuré et configuration validée. **Dépend de T002. AC-9**.

## Phase 1 — Calcul local et contrat du reclassement

- [x] **T004** `backend` — Déclarer l'activation opérateur, le port, le secret et le délai. L'application démarre avec la configuration par défaut et le journal central masque le secret. **Tests** — configuration et activation via `tests/ingestion/test_rerank_service.py` et `tests/api/test_reranking.py`. **AC-6**.
- [x] **T005** `backend` — Écrire le reclassement commun dans `services/rerank.py`. Réordonner la tête de 50 passages par score fini, départager les égalités par l'ordre hybride et conserver la suite lorsque `k` dépasse 50. Une réponse invalide rend l'ordre hybride entier. **Tests** — `tests/services/test_rerank.py`, égalités, préfixes, limites et réponse incomplète. **Dépend de T004. AC-1, AC-3, AC-6, AC-7**.
- [x] **T006** `backend` — Réutiliser le canal local authentifié et les trames JSON bornées. Définir les opérations de disponibilité et de classement, valider la révision du modèle et la correspondance entre le nombre de candidats et de scores. **Tests** — `tests/ingestion/test_rerank_service.py`, aller-retour sur boucle locale et rejet d'une réponse hors contrat. **Dépend de T005. AC-6**.
- [x] **T007** `backend` — Borner le calcul à une demande active et appliquer le délai jusqu'à la fin de l'appel. Une demande concurrente reçoit rapidement le retour prévu. Une demande expirée cède le calcul après le micro-lot en cours. **Tests** — attente contrôlée avec un calcul factice et vérification de la reprise du service après expiration. **Dépend de T006. AC-6, AC-9**.
- [x] **T008** `backend` — Ajouter le chargeur hors ligne du modèle épinglé, le calcul CPU et la fenêtre provisoire. Confiner les imports lourds au processus local. **Tests** — tokenizer et classificateur factices, validité d'un score par paire, texte long et import de l'API et du worker. **Dépend de T007. AC-4, AC-6**.
- [x] **T009** `backend` — Ajouter le contrôle des artefacts du reclasseur et son démarrage facultatif. Vérifier que la disponibilité des modèles d'ingestion est indépendante. L'installation des poids reste une action séparée. **Tests** — modèle absent ou révision inattendue, ingestion disponible sans reclasseur et démarrage par défaut sans chargement. **Dépend de T008. AC-6, AC-9**.

## Phase 2 — Recherche directe, RAG et droits

- [x] **T010** `backend` — Brancher le reclassement dans `drive_access.passages_in` après la recherche hybride finale et la fermeture de la transaction. Choisir la profondeur indépendamment de la limite rendue. **Tests** — candidats autorisés, même préfixe avec les limites 8 et 20 et appel au reclasseur hors transaction. **Dépend de T009. AC-2, AC-3**.
- [x] **T011** `backend` — Relier la recherche directe au chemin commun. Le rang suit l'ordre final et le score conserve la proximité par le sens. Les compteurs portent sur les résultats rendus. **Tests** — ordre reclassé, score inchangé et préfixe, via `tests/api/test_reranking.py`. **Dépend de T010. AC-3, AC-5**.
- [x] **T012** `backend` — Injecter le même reclasseur dans le contexte RAG pour `invoke` et `stream`. Vérifier le nombre de passages configuré, leurs identifiants et leurs sources. **Tests** — passage du rang 16 au top 8 et base vide traitée sans appel. **Dépend de T011. AC-1, AC-7**.
- [x] **T013** `backend` — Vérifier l'intersection des droits sur les trois parcours et les retours à l'ordre hybride. Contrôler les entrées du reclasseur, le contexte du modèle, l'ouverture des citations et les journaux techniques épurés. **Tests** — deux organisations, base illisible, fichier Drive inaccessible et les trois formes d'indisponibilité prévues. **Dépend de T012. AC-2, AC-6**.
- [x] **T014** `frontend` — Adapter le libellé de classement dans `SearchPanel`. **Test** — l'écran suit l'ordre du serveur, garde le libellé du score de proximité et affiche les passages en texte brut. **Dépend de T011. AC-5**.

## Phase 3 — Évaluation, rapports et autorisation

- [x] **T015** `évaluations` — Appeler le même reclassement dans le diagnostic après la transaction. Garder la vérification indépendante des passages effectivement fournis au modèle. **Tests** — accord du diagnostic avec le préfixe RAG, et refus de la campagne si les ordres divergent. **Dépend de T013. AC-5, AC-8**.
- [x] **T016** `évaluations` — Ajouter à l'identité du rapport les réglages du reclasseur et les compteurs d'issue. Stabiliser les effectifs par catégorie et partie, la distinction entre source hors lot et source mal classée, et la lecture des anciens résumés. **Tests** — chargement des rapports 007 et comparaison synthétique 010 avec rangs, rappels et MRR. **Dépend de T015. AC-4, AC-8, AC-9**.
- [x] **T017** `évaluations` — Étendre l'annonce et la confirmation de niveau 2 à la révision, à la profondeur, au délai et au budget mesuré. Réutiliser le cache d'index de la 007 avec le même corpus et les mêmes embeddings. **Tests** — un changement de réglage modifie le code de confirmation et préserve la clé d'index. **Dépend de T016. AC-8, AC-9**.
- [x] **T018** `évaluations` — Faire tourner la suite complète avec le reclasseur factice. **Preuve** — `check.ps1` vert, contrôle des droits et vérifications structurelles dans la campagne de niveau 1. **Dépend de T014, T017. AC-1 à AC-8**.

## Phase 4 — Mesure réelle et revue

- **T019** `évaluations` — **Abandonnée (décision de l'utilisateur, 22 décembre 2026)**, non réalisée. Prévu : Après présentation de l'annonce et réception du code donné par l'utilisateur, lancer le niveau 2 sur `forge_eval`. Rejouer le classement et comparer les 65 questions à la 007 et les 60 questions communes à la référence. Vérifier le budget sur les requêtes appariées. **Preuve** — rapport versionné avec les trois seuils, le verdict sur la fuite et les contrôles structurels, la latence et la mémoire. **Dépend de T018 et de l'accord de campagne. AC-4, AC-8, AC-9**.
- [x] **T020** `docs` — Consigner les résultats, les régressions et les limites observées dans le suivi et l'ADR. Mettre à jour le guide opérateur et l'architecture sur le comportement mesuré. **Preuve** — revue des neuf critères et contrôles du projet. Si un seuil manque, le verdict le signale et la décision sur l'activation revient à l'utilisateur. **Dépend de T019. AC-1 à AC-9**.

## Phase 5 — Corrections de la revue (review.md, validées par l'utilisateur le 2026-12-22)

À faire avant T019. L'ADR-0009 et le réglage par défaut attendent une nouvelle mesure (décision de l'utilisateur).

- [x] **T021** `backend` — Rendre `rerank_fallback` visible avec la configuration réelle de l'API. **Test** — sans forcer le niveau des journaux (P1, AC-6).
- [x] **T022** `backend` — Tester le repli du RAG, `invoke` et `stream`, pour les trois situations (P6, AC-6).
- [x] **T023** `évaluations` — Comparer les ordres à issue de reclassement égale, compter les autres cas à part et attendre que le service soit libre avant le diagnostic. Les droits restent contrôlés strictement dans tous les cas (P2, P3 ; AC-3, AC-5, AC-8).
- [x] **T024** `évaluations` — Porter le pic à 3,20 Gio et le seuil à 4,20 Gio dans l'annonce, les tests, le README et le plan (P5, AC-9).

## Récapitulatif des preuves

| Critère | Tâches principales |
|---|---|
| AC-1 | T005, T012 |
| AC-2 | T010, T013 |
| AC-3 | T005, T010, T011 |
| AC-4 | T008, T016, T019 |
| AC-5 | T011, T014, T015 |
| AC-6 | T004 à T009, T013 |
| AC-7 | T005, T012 |
| AC-8 | T015 à T019 |
| AC-9 | T001 à T003, T007, T009, T016, T017, T019 |

**Répartition** — 20 tâches. Phases 0 à 4 avec 3, 6, 5, 4 et 2 tâches. Dix tâches backend, une frontend, sept d'évaluation et deux de documentation.

## Journal

- **21 décembre 2026.** Découpage préparé. La sonde du service d'embeddings reste indisponible et le poste disposait de 2,05 Gio libres. T001 attend donc un poste capable de lancer le service et la configuration de mesure. Le budget réel du plan et la première activation du reclasseur restent ouverts.
- **21 décembre 2026, reprise de T001.** La mémoire libre a remonté à 3,51 Gio. Le service d'embeddings a démarré et la mesure s'est terminée sur `forge_test` avec l'index fictif v3 rejoué depuis le cache. Sans Drive, médiane de 368,2 ms et p95 de 481,4 ms. Avec Drive simulé, médiane de 450,6 ms et p95 de 737,6 ms. Trente requêtes par périmètre. Le minimum échantillonné de 0,55 Gio avec les embeddings actifs laisse T002 en attente d'un poste disposant de davantage de mémoire. [Protocole et résultats](plan.md#point-de-départ-mesuré-t001)
- **21 décembre 2026, répétition de T002.** Le banc avec cache et reclasseur factice a exercé 60 lots de 50 candidats sur les deux périmètres et confirmé le nettoyage de `forge_test`. La RAM libre est remontée à 6,33 Gio avant chargement. La coexistence des deux modèles reste à mesurer après autorisation de récupérer les poids. [Préparation de T002](plan.md#préparation-de-t002)
- **21 décembre 2026, première mesure réelle.** Poids récupérés avec accord et empreinte vérifiée. Le reclasseur s'est chargé en 13,61 s avec les embeddings actifs. Le premier lot de 50 paires mixtes a pris 143,11 s sur le CPU. Le minimum échantillonné pendant le lot était de 2,12 Gio libres. La mesure appariée à chaud reste ouverte, de même que le choix du budget. [Résultats de la première mesure réelle](plan.md#première-mesure-réelle-t002)
- **21 décembre 2026, mesure appariée à chaud.** Soixante paires de recherches ont été mesurées avec les embeddings actifs. Aucun lot de 50 candidats n'a fini en 2 s. Les 60 replis correspondent tous à la recherche hybride. Le p95 de bout en bout passe de 618 à 2 509 ms sans Drive et de 546 à 2 543 ms avec Drive simulé. Le minimum échantillonné est de 1,42 Gio libres. Un choix de configuration reste à valider pour T003. [Mesures appariées](plan.md#mesures-appariées-à-chaud-t002)
- **21 décembre 2026, décision utilisateur.** Report de la spec 010 et maintien de la recherche hybride. T003 et les phases d'implémentation attendent la reprise. [Décision de report](plan.md#décision-de-report-t003)
- **21 décembre 2026, vérification de T002.** Le banc factice et les essais de réponse dans le délai puis de réponse tardive passent. `scripts/check.ps1` passe avec 3 630 tests backend et 507 tests frontend réussis, et 41 tests backend ignorés selon la configuration de la suite.
- **21 décembre 2026, ajout facultatif.** L'utilisateur autorise l'option pour la recherche directe et le RAG et reporte la campagne de qualité. Le service local réutilise les poids BAAI installés. `--check` confirme leur présence et les vérifications ciblées passent avec 271 tests backend et 14 tests frontend. Ruff, mypy, le lint et le typecheck frontend passent. [Mise à disposition](plan.md#mise-à-disposition-facultative)
- **21 décembre 2026, lancement de développement.** `scripts/dev.ps1 -Rerank` démarre le reclasseur dans le terminal courant et partage une clé de session avec l'API. Les parcours lancement normal, option de reclassement, base seule et poids manquants ont été vérifiés avec des commandes simulées. Les poids locaux ont été vérifiés sur disque. [Guide d'activation](../../README.md#reclassement-local-facultatif)
- **21 décembre 2026, T015.** Le diagnostic reclasse après la transaction et vérifie l'ordre des passages captés lors de l'appel au modèle. Le scénario avec faux Drive couvre un RAG recevant plus de passages que la profondeur du rapport, le rejeu du classement et l'arrêt sur divergence. Les 97 tests ciblés d'évaluation et de rapports passent avec des modèles factices, ainsi que Ruff et mypy.
- **21 décembre 2026, T016.** Les 50 tests de rapports passent. La comparaison synthétique et la lecture des rapports 007 couvrent les rappels, le MRR, le nombre de retours à l'hybride et la distinction entre source hors lot et source classée après le préfixe RAG.
- **21 décembre 2026, T017.** Quatre tests ciblés passent. Le code quotidien change avec les réglages du reclasseur et la clé d'index de la campagne hybride est conservée. L'annonce requiert 3,91 Gio libres, des poids locaux présents et un cache entièrement rejouable. Le test du processus enfant utilise un score factice et vérifie le garde réseau et l'arrêt du service.
- **21 décembre 2026, T018.** La campagne de niveau 1 avec reclasseur factice couvre les 65 questions, avec zéro fuite détectée et 23 contrôles structurels réussis. `scripts/check.ps1` passe avec 3 651 tests backend réussis, 41 ignorés par la configuration de la suite et 507 tests frontend réussis. La campagne réelle T019 reste reportée.
- **21 décembre 2026, T019.** La campagne autorisée sur `forge_eval` s'arrête sur un écart de fidélité Drive. Les 65 diagnostics de qualité retombent sur les rangs de la 007. Deux seuils sur trois sont manqués et le budget de 2 s échoue à 50 candidats sur ce poste. Le rapport partiel et la revue des neuf critères sont disponibles. La clôture de T019 et de T020 attend une campagne complète. [Revue et mesures](review.md)
- **21 décembre 2026, vérification après T019.** Les tests de rapports écartent les exécutions interrompues de la sélection du dernier niveau 2 complet. `scripts/check.ps1` passe avec 3 651 tests backend réussis, 41 ignorés et 507 tests frontend réussis.
- **T003, reprise de la mise au point.** La fenêtre de 12 conserve un passage attendu pour les 33 questions avec réponse de la tranche de mise au point de la 007. Le banc paramétrable a terminé 120 recherches en mode factice, sur deux périmètres, avec des lots de 12 et a vérifié le nettoyage de `forge_test`. L'essai réel à 12 candidats et 8 s s'est arrêté avant chargement sur un relevé de 1,45 Gio libres pour un minimum préalable de 4,20 Gio. Les durées et le taux de lots terminés restent à mesurer avec BAAI. [Protocole T003](plan.md#mise-au-point-t003)
- **22 décembre 2026, T021 à T024** (corrections de la revue).
  - **T021** : `rerank_fallback` passe au niveau WARNING, car l'API ne règle aucun niveau de journal. Le test ne force plus ce niveau ; vu rouge avant le code.
  - **T022** : repli du RAG testé en `invoke` et en `stream` pour les trois situations. Le modèle reçoit exactement les messages de la recherche hybride.
  - **T023** : la campagne enregistre les scores reçus par le RAG (`RecordingReranker`). Les passages donnés au reclasseur par l'agent doivent toujours être les candidats autorisés du diagnostic. À issue égale, l'ordre final est comparé ; sinon, l'ordre attendu est recalculé avec les scores du RAG, et la question est comptée dans `rerank/outcome_differs`. Le rejeu suit la même règle. Le service est attendu, 60 s au plus, avant chaque recherche. Gardes vues rouges par mutation : ordre du RAG ignoré, candidats non comparés, service occupé non attendu.
  - **T024** : pic de 3,20 Gio et seuil de 4,20 Gio, une seule constante pour l'annonce et le banc. Les codes de confirmation déjà annoncés ne valent plus.
- **22 décembre 2026, T003, mesure réelle.** 12 candidats et 8 s : 16 lots sur 60 dans le délai, réponse en 8,4 s de médiane contre 0,4 s sans reclassement, 1,83 Gio libres au minimum. Deux essais précédents s'étaient arrêtés avant chargement, faute de mémoire. La case reste ouverte : le budget attend la décision de l'utilisateur. [Mesures](plan.md#mise-au-point-t003)
- **22 décembre 2026, clôture** (décision de l'utilisateur).
  - **T003** : aucun budget n'est tenu sur ce poste, à 50 candidats et 2 s comme à 12 candidats et 8 s. Le reclassement reste désactivé par défaut.
  - **T019** : abandonnée. Avec ces mesures, une campagne observerait surtout la recherche hybride.
  - **T020** : spec, revue, ADR-0009, README et architecture mis à jour.
  - **Non prouvé** : AC-8 (gain de qualité) et la partie réelle d'AC-3 à AC-5. **P7 à P9** de la revue sont acceptés tant que l'option reste désactivée ; P8 (deux reclassements possibles par question depuis la 008) est à traiter avant toute activation.
