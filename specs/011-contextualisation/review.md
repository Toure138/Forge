# Revue : spec 011

> **Clôture, 22 décembre 2026.** Décision de l'utilisateur : clore la spec sans campagne réelle, `raw-v1` restant la valeur par défaut. Les corrections T022 à T025 sont faites. AC-7 et AC-8 : satisfaits en partie, faute de mesure réelle ; les lignes « à mesurer » le restent. Le verdict ci-dessous date d'avant ces corrections, et aucune nouvelle revue n'a été faite.

Date : 2026-12-22 · Commit `b08e28c` (`feat/011-contextualisation`) · `check.ps1` : vert (pytest 3863 réussis, 55 sautés ; vitest 509 réussis ; ruff, mypy, oxlint et tsc verts), résultat transmis par la session principale et non relancé pendant cette revue · Verdict : **CHANGEMENTS REQUIS**

Revue avant campagne : T020 (campagne de niveau 2) et T021 (bilan et activation) restent ouvertes. Aucune mesure réelle n'existe encore, et [une section](#mesures-de-la-campagne-t020) leur est réservée.

**En bref** : le code de production est sûr à garder en `raw-v1`, sa valeur par défaut. Aucun défaut de droits, de RLS, de publication ou de journal n'a été trouvé. Une panne passagère de Google épuise en revanche les reprises Drive (P1). L'outil de comparaison doit être corrigé avant T020 : il peut annoncer un gain qui n'existe pas (P2) et ses mesures de coût sont incomplètes ou biaisées (P4, P5).

**Méthode** : lecture du code et des tests, git en lecture seule, et une simulation en mémoire de l'outil d'évaluation, sans base ni modèle. Aucun test, aucune campagne et aucun service n'ont été lancés.

## Critères d'acceptation

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `tests/ingestion/test_context_embeddings.py:40`, `tests/api/test_context_search.py:58` | ✅ couvert | Entrées exactes vérifiées pour un dépôt et un fichier Drive. Le classement au texte identique est prouvé sur deux dépôts, par le score du sens. |
| AC-2 | `tests/ingestion/test_embedding_input.py:10`, `:31`, `:49` | ✅ couvert | Prouvé sur la fonction que le worker appelle, avec un compteur factice. Le chemin long n'est pas rejoué à travers le worker. |
| AC-3 | `tests/ingestion/test_search_terms_ingestion.py:273`, `tests/ingestion/test_context_backfill.py:212`, `tests/api/test_context_search.py:58` | ✅ couvert | Mots exacts, texte, titres et identifiants identiques ; seul le vecteur change. |
| AC-4 | `tests/ingestion/test_context_backfill.py:320`, `:397` | ⚠️ partiel | Nouveau nom et nouveaux titres prouvés. Aucun test n'ouvre une citation après un renommage ou une reprise (P6). |
| AC-5 | `tests/api/test_context_search.py:91`, `tests/db/test_isolation.py:777` | ✅ couvert | Autre organisation, base illisible, fichier Drive interdit, et citation refusée après retrait du partage. |
| AC-6 | `tests/ingestion/test_context_backfill.py:183`, `:240`, `:278` | ✅ couvert | Panne, vecteur invalide et bail perdu gardent l'ancien index ; la reprise suivante réussit avec les mêmes passages. |
| AC-7 | `tests/evaluations/test_reports.py:1558`, `tests/evaluations/test_execution.py:1524`, `:2626` | ⚠️ partiel | Calculs et seuils exacts prouvés. Manquent le détail par catégorie **et** partie (P3), les gardes sur le témoin (P2) et le rapport réel (T020). |
| AC-8 | `tests/evaluations/test_reports.py:1643`, `tests/evaluations/test_execution.py:3081` | ⚠️ partiel | Lecture et séparation des deux coûts prouvées. Manquent des mesures comparables (P4, P5) et le rapport réel (T020). |

## Points relus en priorité

| Point | Constat |
|---|---|
| Migration 0009 | Conforme. Valeurs historiques `raw-v1` et `content`, états fermés, aucun modèle appelé. Le retour de schéma est testé (`test_migrations.py:80`). |
| Droits Postgres et RLS | Conforme. `forge_worker` ne gagne que `UPDATE (embedding)` ; `text`, `id`, `organization_id` et `document_id` lui restent refusés (`test_isolation.py:771`). `forge_app` ne peut mettre en file que `content`. La fonction de réservation garde son `search_path`, la révocation de `PUBLIC` et son propriétaire. |
| Publication sous bail | Conforme. Document verrouillé avant la tâche ; bail, nom, état, `indexed_at` et liste des passages comparés ; une seule transaction (`jobs.py:305`). |
| Texte source et citations | Conforme. La reprise n'écrit que `chunks.embedding`. Le préfixe n'atteint ni l'interface ni le modèle de conversation. |
| Retour à `raw-v1` | Conforme. Même commande ; les premiers vecteurs reviennent à l'identique (`test_context_backfill.py:183`). |
| Journaux | Conforme. Identifiants, compteurs et nom de classe d'exception seulement. |
| Planchers | Conforme : 51/54, MRR comparé en fractions exactes, 8/10, lus dans le rapport de la 007. |
| Clé du témoin | Conforme. Recalculée avec les réglages par défaut, elle est identique à celle du rapport 007 (`d0783c28…`). |
| Fusion de la 008 | Pas de conflit trouvé à la lecture. Les étapes de la 008 n'entrent que dans le plan de niveau 3 et les questions de suite restent hors de l'empreinte du jeu. |

## Constitution

- **II, tests.** L'échec de Google pendant une reprise (P1) et l'ouverture d'une citation après reprise (P6) n'ont pas de test.
- **VII, ADR.** L'ADR-0010 est encore « proposé », ce que T021 prévoit de régler.
- Aucun écart constaté sur III, V, IX, X, XI et XII. Aucune dépendance ajoutée, aucun changement de contrat API.

## Problèmes

### Bloquant

Aucun, tant que `raw-v1` reste la valeur par défaut.

### Important

- **P1. Une panne de Google épuise les reprises Drive.** `backend/app/ingestion/worker.py:706` et `:773`. `content_access` lève `DriveError` quand Google ne répond pas. L'ingestion de contenu la traite (`worker.py:528`) : branchement retardé, tentative non comptée. La reprise la laisse au cas général : tentative comptée et tâche rendue aussitôt. Après trois essais immédiats, la reprise est abandonnée, et chaque document en file refait le même parcours. L'index reste intact, mais l'opérateur doit tout remettre en file. Le plan demandait les mécanismes de la 006.
- **P2. Le gain attendu peut être faux.** `backend/tests/evaluations/reports.py:3046` et `:3117`. Le gain se mesure contre le témoin rejoué, sans vérifier qu'il est complet ni qu'il retrouve les rangs de la 007. En simulation, avec une variante identique au rapport 007, l'outil annonce « planchers atteints, gain attendu » dans deux cas : témoin interrompu auquel il manque une question interlangue, ou témoin dont une question interlangue a reculé (7/11 au lieu de 8/11). Un modèle d'embeddings ou un découpage différent n'est pas refusé non plus ; `compare` l'affiche seulement comme différence.
- **P3. Il manque le détail par catégorie et partie.** `backend/tests/evaluations/reports.py:3072`. FR-8 demande les titres seuls, les références exactes et l'interlangue **par partie** de mise au point et de contrôle. L'outil donne les catégories d'un côté et les parties de l'autre, jamais leur croisement.
- **P4. Les latences ne sont pas comparables.** `backend/tests/evaluations/campaign.py:4016`. Si les vecteurs du témoin sont tous en cache, il cherche sans service d'embeddings, alors que la variante cherche pendant que bge-m3 est chargé. Les deux campagnes sont en outre séparées, alors que le journal de T018 demande d'alterner les deux index : aucune commande ne le permet.
- **P5. Le coût de reprise est incomplet.** `backend/tests/evaluations/reports.py:730`, `campaign.py:1757`. Le « pic mémoire » part de la mémoire libre une fois bge-m3 chargé : il exclut donc le modèle, sans le dire. Les passages revenus au texte brut faute de place sont journalisés par le worker, mais absents du rapport, alors que le plan demande de les compter.
- **P6. Citation après reprise non testée.** AC-4 demande que l'ouverture de la citation mène au passage attendu après réindexation. `tests/api/test_context_search.py` n'ouvre que des citations créées juste après l'indexation.

### Mineur

- **P7.** `campaign.py:3178` : l'annonce ne compte que les vecteurs absents du cache. Dès que le service tourne, tous les passages sont recalculés, dans les deux politiques. La durée annoncée est donc sous-estimée.
- **P8.** Une campagne relancée après un premier calcul complet trouve tous ses vecteurs en cache : sa reprise est « non mesurée ». Il faut garder le résumé de la première, ou vider le cache avec `clean --cache`.
- **P9.** T020 veut figer la recette avant d'examiner le contrôle, mais le niveau 2 joue toujours les 65 questions et affiche les deux parties.
- **P10.** La campagne complète de niveau 1 en `context-v1` (T018) est antérieure à la fusion de la 008. Depuis, seuls les scénarios réduits de la suite l'ont rejouée.
- **P11.** `embedding_input.py:51` : seul l'abandon total du contexte est compté, pas un contexte raccourci.
- **P12.** Le plan cite `context_backfill.py` ; le fichier livré est `context_refresh.py`.

## Mesures de la campagne T020

*À compléter après l'accord de l'utilisateur et la réception de son code. Aucun chiffre n'est disponible à ce jour.*

| Mesure | Exigé | Témoin `raw-v1` | Variante `context-v1` |
|---|---|---|---|
| Campagne et clé d'index | — | à mesurer | à mesurer |
| Rappel@8 global | au moins 51/54 | à mesurer | à mesurer |
| MRR passage global | au moins la valeur exacte de la 007 (0,844 affiché) | à mesurer | à mesurer |
| Rappel@1, références exactes | au moins 8/10 | à mesurer | à mesurer |
| Rappel@1, titres seuls | gain ici ou à la ligne suivante (007 : 4/5) | à mesurer | à mesurer |
| Rappel@8, interlangue | gain ici ou à la ligne précédente (007 : 8/11) | à mesurer | à mesurer |
| Détail par catégorie et partie | rapporté | à mesurer | à mesurer |
| Fuites et contrôles d'accès | aucune trouvaille | à mesurer | à mesurer |
| Reprise : durée, documents, passages, mémoire | rapporté | sans objet | à mesurer |
| Recherche : médiane et p95 | rapporté | à mesurer | à mesurer |

Décision d'activation : à prendre par l'utilisateur (T021).

## Recommandations

Statut recommandé : garder `in-progress`. `spec.md` et `tasks.md` n'ont pas été modifiés par cette revue. Tâches correctives à ajouter à `tasks.md` :

- [ ] **T022** `backend` — Traiter `DriveError` pendant une reprise comme pendant une ingestion de contenu : branchement retardé, tentative non comptée. Test avec un Google en panne puis rétabli. (P1)
- [ ] **T023** `évaluations` — Refuser un témoin ou une variante interrompus, un modèle, un lecteur ou un découpage différents, et un témoin dont les rangs s'écartent de la 007. Ajouter les groupes catégorie et partie. (P2, P3)
- [ ] **T024** `évaluations` — Mesurer les latences dans les mêmes conditions, en alternant les index et en répétant les recherches. Préciser ce que couvre le pic mémoire, compter les contextes omis et corriger l'annonce. (P4, P5, P7)
- [ ] **T025** `backend` — Tester l'ouverture d'une citation après une reprise, puis après un renommage Drive suivi d'une reprise. (P6)

T022 et T025 ne conditionnent pas la campagne. T023 doit la précéder. T024 aussi, sauf si l'utilisateur accepte une campagne sans conclusion sur la latence. Rejouer ensuite le niveau 1 complet en `context-v1` avant T020 (P10).

À trancher par l'utilisateur : un renommage Drive marque le document, mais sa reprise attend la commande de l'opérateur. D'ici là, son vecteur porte l'ancien nom, tandis que les mots exacts et l'affichage portent le nouveau. Le comportement est conforme au plan et documenté dans le README. Une mise en file automatique demanderait de modifier le plan.
