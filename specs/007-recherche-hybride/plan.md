# Plan technique : spec 007 — Recherche hybride : le sens et les mots exacts, fusionnés, sous les mêmes droits

> Le comment. Écrit le 2026-12-18 après validation de `spec.md` (décisions Q1 à Q5 du 2026-12-18, aucun marqueur) ; plan et décisions QP1 à QP5 acceptés par l'utilisateur le 2026-12-18 (section « Décisions de l'utilisateur »). **Amendé le 2026-12-18 après T011** (décisions 6 et 7 de la spec) : vérification Drive des candidats avant le classement final (P10, démonstration de FR-13, points 5 et 6) ; question faite d'espaces refusée comme en 004 (AC-5). Décisions structurantes : [ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) (D3, D5, D9), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md), [ADR-0005](../../docs/adr/0005-ingestion-stockage-et-conversations.md), [ADR-0006](../../docs/adr/0006-evaluations-rag.md), [ADR-0007](../../docs/adr/0007-connecteur-drive-scope-exports-lien.md), et le nouvel [ADR-0008](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md), **proposé** avec ce plan (FR-28).
>
> Branche `feat/007-recherche-hybride`. La base de développement `forge` est à la révision 0007 : la migration de cette spec est la **0008**. Les faits Postgres cités ont été vérifiés le 2026-12-18 dans le conteneur du projet (Postgres 18.7, pgvector 0.8.7), dans des transactions annulées, sur la base `postgres` : rien n'a été écrit dans `forge` ni dans `forge_test`.

## Résumé de l'approche

Le plein texte de Postgres, sans statistique de corpus, dans la **même** requête que la recherche par le sens. Chaque passage reçoit une colonne `search_vector` (nom du document, chemin des titres, texte ; deux configurations français et anglais, sans accents, mots vides des deux langues écartés, références entières gardées comme des mots), écrite par le worker dans la transaction tout ou rien de la 004. La requête construit les deux classements à partir d'**un seul** ensemble de passages admissibles (tous les filtres de la 004 et de la 006), les fusionne par les rangs (RRF, k = 60, 50 par classement), et rend le score de proximité par le sens. L'intersection Drive de la 006 vérifie en direct, **avant le classement final**, chaque fichier Drive présent parmi les 50 premiers de l'un ou l'autre classement, puis classe les seuls documents déposés et fichiers confirmés : l'ordre est celui d'un monde sans les fichiers exclus, quelle que soit la limite demandée. Le worker rattrape les passages existants par lots, organisation par organisation. Le travail commence par la mesure : version 3 du jeu et point de départ de niveau 2 sur le code d'avant la 007, puis seulement la recherche.

## Décisions techniques (pourquoi, et ce qu'on écarte)

P1 à P6 sont repris dans l'ADR-0008.

| # | Sujet | Choix | Pourquoi | Écarté (en bref) |
|---|---|---|---|---|
| P1 | Moyen de recherche par les mots (FR-28) | Plein texte de Postgres (`tsvector`, index GIN, `ts_rank`). | FR-17 (aucun service ni modèle), FR-13 démontrable (P4), aucune dépendance (`unaccent` est dans `contrib`, extension « trusted », créée par `forge_owner`, propriétaire de la base). | Vecteurs creux de bge-m3 : tout repasser dans le service, nouveau protocole, `sparsevec` ; décision Q1 : spec séparée si SC-3 échoue. Extensions BM25 : absentes de l'image, superutilisateur, IDF de corpus (contraire à FR-13). |
| P2 | Normalisation (FR-2, FR-3, FR-5) | Fonction SQL `app_search_vector(nom, titres, texte)`, **seule** source des mots d'un passage (écriture, rattrapage, renommage) et d'une question : nom sans extension (`\.[[:alnum:]]{1,5}$` retiré), titres, texte ; les séparateurs `-/._` entre lettres et chiffres lus comme des espaces ; `to_tsvector('forge_fr', …) || to_tsvector('forge_en', …)` ; plus les références entières (`[[:alnum:]]+([-/._][[:alnum:]]+)+`, en minuscules, sans accents) par `array_to_tsvector`. `forge_fr` / `forge_en` : analyseur par défaut ; mots (`asciiword`, `word`, parties de mots composés) → `forge_stop_fr`, `forge_stop_en` (dictionnaires `simple`, listes `french` et `english`, `ACCEPT = false`), `unaccent`, `french_stem` ou `english_stem` ; mots avec chiffres et nombres (`numword`, `numhword`, `hword_numpart`, `uint`) → `unaccent`, `simple` ; aucun autre type (adresses web, chemins, e-mails, nombres signés) n'est indexé. | Vérifié le 2026-12-18 : « reparation » ↔ `repar`, « contrats » ↔ `contrat`, « plans » ↔ `plan`, « le de la the of a » → aucun mot, « CTR-2024-118 » → `ctr`, `2024`, `118` **et** `ctr-2024-118`. Deux racinisations sans détection de langue : un passage mixte est trouvé par les mots de chacune (AC-4), une référence est la même dans les deux langues. | Détecter la langue de chaque passage (D9, « Conséquences ») : dépendance de plus, faux sur les passages mixtes ou courts. Fichier de mots vides communs dans le serveur : interdit sur Cloud SQL. `simple` sans racinisation : FR-3 non tenu. |
| P3 | Question = texte (FR-4) | `app_search_query(question)` = les mots de `app_search_vector(NULL, '{}', question)`, réunis par un OU (`'mot1' \| 'mot2' …`) ; chaque mot est entouré de guillemets, après retrait défensif de toute apostrophe et barre oblique inverse. La question ne passe que par l'analyseur de texte et l'expression régulière, **jamais** par `to_tsquery`, `websearch_to_tsquery` ni une concaténation SQL ; elle est un paramètre lié (`hide_parameters=True`). Sans mot utile : `NULL`, donc aucun passage par les mots (FR-7). | Seuls des mots produits par Postgres (lettres, chiffres, `-/._`) entrent dans la syntaxe de requête. Vérifié : « ' OR 1=1 -- a & b \| !c "contrat" préavis:* (((( \ ; DROP TABLE » donne `'1' \| 'b' \| 'contrat' \| 'drop' \| 'preav' \| 'preavi' \| 'tabl'`, sans erreur. | `plainto_tsquery` (ET de tous les mots : trop strict pour une question en langage courant). `websearch_to_tsquery` : interprète `or`, `-`, les guillemets. |
| P4 | Classement par les mots et FR-13 | `ts_rank(search_vector, requête, 1)` : fréquence des mots de la question dans **ce** passage, divisée par 1 + log de **sa** longueur ; ex æquo départagés par la proximité par le sens puis l'identifiant. | `ts_rank` est IMMUTABLE (vérifié dans `pg_proc`) : elle ne lit aucune table, donc aucune statistique d'autres passages. La normalisation 1 borne le bourrage (vérifié : 500 répétitions de la référence classées après le passage qui la contient une fois). Démonstration complète : section « Indépendance du classement ». | BM25 (IDF, longueur moyenne de l'index) ; `ts_rank_cd` (densité de couverture, utile pour des expressions, hors périmètre). |
| P5 | Fusion (FR-6, FR-7, FR-8) | RRF dans le SQL : score = Σ 1 / (60 + rang) sur les deux classements, poids égaux, 50 premiers de chaque classement (`rank()` : ex æquo au même rang) ; ordre final : score décroissant, puis meilleur rang par les mots, puis distance par le sens, puis identifiant. Constantes `RRF_K = 60`, `CHANNEL_DEPTH = 50` dans `services/search.py`, publiées dans `SEARCH_SETTINGS` (fiche d'identité des rapports). Réglages fixés **a priori**, jamais ajustés sur la partie de contrôle. | Sans mot trouvé, le score vaut 1 / (60 + rang par le sens), strictement décroissant : ordre et scores identiques à la recherche par le sens (FR-7). La profondeur fixe (et non `k`) garde la fidélité de l'évaluation : les 8 premiers d'une recherche à 50 sont exactement ceux d'une recherche à 8, **à ensemble classé égal** ; avec Drive, P10 fixe cet ensemble avant le classement final, sans dépendre de `k` (amendement du 2026-12-18). Un passage ne peut pas apporter plus que 1/61 par classement (FR-6, AC-9). `rank()` : à proximité égale, la référence entière passe devant (AC-2). | Fusion par les scores ; fusion en Python (deux allers-retours, ou 100 textes de passage transférés pour en garder 8) ; poids réglés sur le jeu (sur-ajustement). |
| P6 | Recherche par le sens exacte | Le classement par le sens ordonne sur une expression que l'index HNSW ne peut pas servir (distance + 0) : distance calculée pour chaque passage admissible. `hnsw.iterative_scan` devient sans objet et disparaît. Test `EXPLAIN` qui le garde. | HNSW est approché et son graphe contient les passages de toutes les organisations : son résultat pourrait dépendre de passages illisibles (FR-13). À l'échelle mesurée par la 004, Postgres choisissait déjà ce balayage exact (30 à 35 ms pour ≈ 5 400 passages) : aucun écart attendu avec la référence. | Garder HNSW (FR-13 non démontrable). Supprimer l'index : décision de l'ADR-0005, inutile pour la 007 ; à revoir à grande échelle. |
| P7 | Stockage | `chunks.search_vector tsvector` (nullable), index GIN `ix_chunks_search_vector`, index partiel `ix_chunks_search_pending ON chunks (organization_id) WHERE search_vector IS NULL`, contrainte `ck_chunks_search_vector CHECK (search_vector IS NOT NULL) NOT VALID`. | Même ligne que le texte : même RLS, même suppression en cascade (FR-15) ; aucune nouvelle table de passages. `NOT VALID` : les passages existants restent permis vides jusqu'au rattrapage, mais **aucune** écriture future ne peut en créer un (un worker resté sur l'ancien code pendant la migration échoue, sa tâche est reprise). | Table de mots à part (copie de plus à isoler et à effacer). Colonne générée (`GENERATED … STORED`) : réécrit toute la table sous verrou exclusif (contraire à FR-19) et ne peut pas lire le nom du document. |
| P8 | Écriture et renommage (FR-21) | `jobs.write_result` insère chaque passage avec `search_vector = app_search_vector(nom du document verrouillé, titres, texte)`, dans la transaction qui remplace les passages ; `drive_mirror._update_document` recalcule les mots des passages d'un document Drive renommé, dans la transaction du renommage. | Tout ou rien (FR-29 de la 004) : les deux recherches basculent ensemble (AC-20). Un renommage dans Drive ne relit rien (spec 006) mais doit chercher le nouveau nom (FR-5). | Calcul en Python (deux normalisations à garder identiques). |
| P9 | Rattrapage (FR-18 à FR-20) | **Le worker** (`python -m app.ingestion.worker`, rôle `forge_worker`), quand il n'a ni tâche de contenu ni branchement à synchroniser : `app_search_backfill_status()` (SECURITY DEFINER, `forge_dispatcher`, lecture seule) donne les organisations qui ont encore des passages sans mots ; pour la première, **un** lot de `SEARCH_BACKFILL_BATCH_SIZE` passages (500) dans une transaction sous son organisation : `UPDATE chunks SET search_vector = app_search_vector(…) … WHERE id IN (SELECT … WHERE search_vector IS NULL ORDER BY id LIMIT n FOR UPDATE SKIP LOCKED)`, puis `search_backfill.remaining` recompté (index partiel) et `completed_at` posé (horloge injectée) à zéro. Commande d'état : `uv run python -m app.ingestion.search_backfill status`. | Aucune relecture, aucun appel à Google, aucun modèle (le service d'embeddings peut être arrêté). Le droit de colonne `UPDATE (search_vector)` interdit au worker de changer quoi que ce soit d'autre (identifiants, vecteurs du sens : AC-18). Idempotent (`IS NULL`), reprise sans perte (une transaction par lot), jamais d'attente sur un passage verrouillé (`SKIP LOCKED`), un dépôt attend au plus un lot. | Dans la migration (verrou pendant tout le calcul, aucune reprise ni état). Via `ingestion_jobs` (collision avec l'unicité par document : une tâche de contenu Drive pourrait être perdue). Fonction transverse lisant `chunks` (le répartiteur verrait les mots des passages). |
| P10 | Intersection Drive (FR-12, FR-13, FR-14) — **amendé le 2026-12-18 après T011** (décision 6 de la spec, option A) | Vérification des **candidats** avant le classement final. Pour une question, `drive_access` fait : (1) une requête des **candidats** : sur l'ensemble admissible (filtres de la 004, pré-filtre de la 006), les deux classements à la profondeur `CHANNEL_DEPTH` (50), qui ne rendent que les identifiants des fichiers Drive présents parmi les 50 premiers de l'un **ou** l'autre classement, dans l'ordre de leur meilleur rang de fusion, puis de leur identifiant ; (2) la vérification en direct de ces fichiers, dans cet ordre, avec le jeton de la personne qui lit (cache des réponses franches de 5 minutes d'abord ; 20 fichiers, 3 s, 4 en parallèle : bornes de la 006 inchangées) ; (3) **une** requête finale : la requête hybride complète sur les documents déposés et les seuls fichiers confirmés (`allowed_files`), limite `k`. Un fichier refusé, en doute ou non vérifié (bornes atteintes, ou au-delà de la profondeur) n'entre jamais dans la requête finale. Deux requêtes SQL par question (au lieu de 1 + 20 + 1 au plus). | Le plan initial (relancer la requête tant qu'une **page** contient un exclu) ne vérifiait que les fichiers de la page : un fichier non ouvrable qui passe le pré-filtre, classé au-delà de la page, restait parmi les 50 premiers d'un classement, déplaçait les rangs RRF des autres et changeait l'ordre des k premiers ; comparer une recherche à limite 8 et à limite 20 révélait l'exclusion (FR-14). Constaté par la campagne de niveau 1 en T011 (Journal de `tasks.md`). Ici, l'ensemble classé est fixé avant le classement final : il ne dépend ni de `k` ni d'un fichier illisible, aux réserves près de la démonstration (point 6). | Relancer la requête page par page (plan initial : ne voit pas les fichiers au-delà de la page) ; filtrer après la fusion (oracle) ; vérifier tous les fichiers Drive admissibles (bornes de la 006 dépassées sans limite) ; itérer la vérification jusqu'à stabilité (non retenu par la décision ; coût et complexité). |
| P11 | Erreurs (FR-22) | Toute erreur de la base pendant la recherche hybride lève `SearchFailed` (message fixe, cause non chaînée : `raise … from None`), journalisée `search_failed` sur `forge.search` (organisation, utilisateur, classe d'erreur, SQLSTATE). Recherche directe : 500 générique, comme aujourd'hui ; RAG : `RetrievalError` → `agent_error` (500 ou SSE `error`, sans `final`). Aucun repli. | Un message d'erreur de Postgres peut citer un mot : il ne doit atteindre ni un journal ni le client (FR-24). | Repli sur le sens seul (interdit par FR-22). |
| P12 | Compteurs d'usage (FR-23) | Chaque `Passage` porte `sense_rank` et `word_rank` (rangs dans les 50 premiers de chaque classement, ou `None`). Sur les passages **fournis** (après l'intersection) : `passages_sense_only` (rang par le sens, aucun par les mots), `passages_words_only`, `passages_both`, dont la somme égale `passages`. Clés ajoutées à `knowledge_base.search` et à `agent.run` (`rag`, exécution terminée), **visibles** des Propriétaires et Admins comme les autres compteurs de FR-67 (pas dans `OPERATOR_ONLY_DETAILS`). | Comptés après l'intersection, ils ne révèlent aucune exclusion (FR-42 de la 006). | Compter avant l'intersection (oracle). |

## Ordre du travail : la mesure d'abord (FR-26)

La version 3 du jeu doit être publiée, et son point de départ mesuré sur le code d'avant la 007, **avant** toute modification de la recherche. Les phases sont donc :

1. **Outil d'évaluation seulement** (aucune ligne de `services/search.py` ne change de comportement) : fiche d'identité avec les réglages de recherche ; témoins et sondes « mots exacts » ; 5 questions nouvelles ; contrôle de cohérence.
2. **Porte 1 (utilisateur)** : relecture des questions et des témoins, puis `dataset publish` (version 3).
3. **Porte 2 (utilisateur, niveau 2)** : `plan --level 2`, annonce entière, code transmis par l'utilisateur, campagne du **point de départ** sur la version 3 avec la recherche par le sens seule ; résumé versionné ; sur les questions communes avec la référence, métriques de recherche identiques à la référence, sinon arrêt et explication (AC-27).
4. Migration, écriture des mots, recherche hybride, intersection, routes, rattrapage, interface, niveau 1.
5. **Porte 3 (niveau 2)** : campagne hybride, comparaisons au point de départ et à la référence, verdict de SC-2 et SC-3 ; sans gain, arrêt pour la décision de l'utilisateur (FR-27).
6. **Porte 4 (niveau 3)** : campagne sur Claude et le modèle local, plafond de 5 $, code transmis par l'utilisateur (AC-29).

Les campagnes des niveaux 2 et 3 ne sont jamais lancées par `pytest`, par `check.ps1` ni de la propre initiative de l'agent ; l'agent ne fournit jamais le code de confirmation.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 007 sans marqueur, Q1 à Q5 intégrées. Précisions dans « Points de la spec précisés », décisions QP1 à QP5 de l'utilisateur à la fin ; la spec n'est pas modifiée (seul son statut change). |
| II. TDD | ✅ | Les 29 critères ont un test nommé (« Stratégie de test »). Gardes vues rouges : indépendance du classement (mutation IDF, canal des mots sans filtre), exactitude de la recherche par le sens (`EXPLAIN`), recalcul après exclusion Drive (mutation « filtrer après »), fuite simulée par les mots (campagne). |
| III. Pas de vrai LLM en test | ✅ | Faux modèles, `FakeEmbedder`, `FakeReader`, faux Drive. Niveaux 2 et 3 hors `pytest` (`refuse_real_levels_under_pytest`), avec l'accord de l'utilisateur. |
| IV. Agents déterministes | ✅ | Aucun agent créé ni modifié ; prompt et `RAG_PROMPT_VERSION` inchangés (FR-9, AC-7). Les deux recherches et la fusion sont des étapes du système, jamais des choix du modèle. Recherche déterministe (FR-8, AC-10). |
| V. Un seul chemin vers le modèle | ✅ | Inchangé. |
| VI. Contrat API | ✅ | Aucune route ni schéma nouveau ; `SearchHit.score` garde son sens (proximité par le sens), sa description change ; trois clés d'usage documentées. `api.ts` : commentaire seulement. |
| VII. Simplicité | ✅ | Aucune dépendance Python ni JavaScript ; une extension de `contrib` déjà dans l'image ; une colonne, une petite table d'état, deux fonctions SQL, une fonction `SECURITY DEFINER` justifiée (P9) ; aucun réglage exposé à l'utilisateur ; aucun écran nouveau. |
| VIII. Observabilité | ✅ | `forge.search` : `search_failed` ; `forge.ingestion` : lots et fin du rattrapage ; commande d'état pour l'opérateur. Champs fermés, aucun mot. |
| IX. Sécurité | ✅ | Question traitée comme du texte (P3), paramètre lié, `hide_parameters=True`, aucun message de Postgres vers un journal ou le client (P11). Aucun secret nouveau. |
| X. Isolation des organisations | ✅ | `search_vector` vit dans `chunks` (RLS forcé, politiques app et worker existantes) ; `search_backfill` porte `organization_id`, RLS forcé et politiques dans la **même** migration 0008, test de fuite par le worker ; l'API n'y a aucun droit. Voir « Droits par rôle ». |
| XI. Aucune élévation de privilèges | ✅ | Les deux classements partent du **même** ensemble admissible, filtré dans la requête (organisation, appartenance, bases demandées, `indexed`, modèle, pré-filtre Drive) ; vérification Drive en direct avec le jeton de la personne qui lit, recalcul sans oracle (P10). |
| XII. Documents = données | ✅ | Passages trouvés par les mots délimités comme les autres ; agent sans outil ; la fusion borne le bourrage (AC-9) ; catalogue d'injections rejoué sur un passage trouvé par les mots seuls (AC-17). |

## Indépendance du classement (FR-13) : démonstration

Notations : pour une personne P et une question q, A(P) est l'ensemble des passages **admissibles** (ceux que la requête laisse passer : organisation, appartenance de P à la base, bases demandées, document `indexed`, modèle d'embeddings courant, pré-filtre Drive, et, pour un document Drive, accès confirmé par la vérification en direct des candidats, P10). FR-13 exige que le résultat R(P, q) soit une fonction de A(P) seul.

1. **Un seul ensemble, filtré avant tout classement.** `services/search.py` construit les deux classements à partir de la même fonction `_admissible(...)` (le `FROM` et le `WHERE` actuels de `_citable_chunks`, plus les bases demandées, le modèle, les fichiers exclus ou autorisés). Aucune fonction de fenêtre, aucun `ORDER BY`, aucun agrégat ne porte sur des lignes avant ce `WHERE`. Les rangs sont donc calculés sur A(P) seul.
2. **Score par le sens** : `distance(x) = embedding(x) <=> vecteur(q)`, fonction du seul passage x et de la question. Le rang de x vaut `1 + #{y ∈ A(P) : distance(y) < distance(x)}` (`rank()`), qui ne dépend que de A(P). P6 garantit que ce rang est **exact** : l'index HNSW, dont le parcours dépend d'un graphe construit sur toutes les organisations, n'est jamais utilisé (garde `EXPLAIN`).
3. **Score par les mots** : `ts_rank(search_vector(x), Q(q), 1)`.
   - `search_vector(x)` est calculé, à l'écriture, à partir des seules colonnes de x et du nom de **son** document (`app_search_vector(nom, titres, texte)`, fonction SQL sans `FROM` sur une table).
   - `Q(q)` ne dépend que de la question (`app_search_query`, même fonction).
   - `ts_rank(tsvector, tsquery, integer)` est déclarée **IMMUTABLE** par Postgres (vérifié dans `pg_proc` le 2026-12-18) : elle ne peut lire aucune table, donc aucune fréquence, rareté ou longueur moyenne calculée sur d'autres passages. Elle ne lit que les positions des mots de la question dans x et la longueur de x. Aucune autre fonction de recherche n'est appelée (ni `ts_stat`, ni comptage sur l'index).
   - Le rang par les mots de x vaut `1 + #{y ∈ A(P), y trouvé : (ts_rank(y), distance(y)) précède (ts_rank(x), distance(x))}` : fonction de A(P) seul. L'index GIN est exact (vérification de chaque ligne) : il choisit un chemin d'accès, jamais un résultat.
4. **Fusion** : le score RRF de x ne dépend que de ses deux rangs et de constantes ; l'ordre final ne dépend que de ces scores, des rangs, de la distance et de l'identifiant de x. Le nombre de résultats vaut `min(k, |union des deux classements dans A(P)|)`.
5. **Exclusions Drive en direct** (amendé le 2026-12-18 après T011) : les fichiers Drive **candidats**, ceux qui sont présents parmi les 50 premiers de l'un des deux classements sur l'ensemble pré-filtré, sont vérifiés **avant** le classement final ; la requête finale ne porte que sur les documents déposés et les fichiers confirmés (P10). Le résultat rendu est donc celui d'une requête complète sur A(P), jamais une liste filtrée après coup. Et comme cet ensemble est fixé avant le classement final, sans référence à `k`, le résultat ne dépend pas de la limite : les 8 premiers d'une recherche à limite 20 sont ceux d'une recherche à limite 8, et les comparer ne révèle aucune exclusion (FR-14). AC-15 le prouve sur deux bases identiques à un document près (monde où filtrer après coup **changerait** l'ordre de deux passages restants) et par la comparaison des limites 8 et 20 (monde où le passage du document non ouvrable est classé au-delà des 8 premiers). **Gardes vues rouges** : la mutation « vérifier seulement les fichiers de la page » et la mutation « garder un fichier non vérifié dans le classement final » font chacune échouer ces tests.
6. **Ce qui reste, et son coût** :
   - **bornes** (20 fichiers, 3 s, héritées de la 006) : les candidats sont maintenant les fichiers des 50 premiers de deux classements, et non ceux de `k` passages ; la borne de 20 fichiers est donc atteinte plus souvent ; les fichiers non vérifiés sont exclus par défaut, et une vérification consommée par un fichier illisible peut en priver un fichier lisible. Coût accepté par l'utilisateur (décision 6) ;
   - **profondeur** : un fichier Drive lisible qui n'entrerait parmi les 50 premiers d'un classement qu'une fois les fichiers illisibles retirés n'est pas candidat, donc pas vérifié, donc exclu par défaut ;
   - dans les deux cas, l'effet est d'**exclure** un fichier Drive, jamais de montrer un passage illisible ni de dire qu'une exclusion a eu lieu ; les documents déposés ne sont jamais concernés ; la spec (FR-13) consigne cette réserve. Le canal temporel de la 006 (décision Q1 de la 006) est inchangé.

Tests qui échoueraient si la propriété était violée :

- `tests/services/test_hybrid_search.py::test_ranking_ignores_unreadable_passages[globex-rh-drive_non_partage]` (AC-13) : deux passages lisibles A et B, chacun avec un seul mot de la question (w1 pour A, w2 pour B), A devant B ; on ajoute 1 000 passages contenant w1 dans Globex, dans « RH » et dans un document Drive de « Contrats » non partagé avec Eve ; ordre, scores et nombre identiques. **Garde vue rouge** : une mutation temporaire qui pondère `ts_rank` par la rareté des mots dans `chunks` (sous le RLS de l'organisation, sans le filtre des bases) fait passer B devant A, et le test échoue ; une mutation qui retire le filtre d'appartenance du seul classement par les mots le fait échouer aussi. Mutations restaurées et vérifiées par empreinte, notées au Journal.
- `tests/services/test_hybrid_search.py::test_sense_channel_never_uses_hnsw` : `EXPLAIN` de la requête, même avec `enable_seqscan = off`, ne mentionne pas `ix_chunks_embedding` (garde vue rouge : sans l'expression de P6, l'index apparaît).
- `tests/db/test_search_terms.py::test_ranking_functions_are_immutable` : `ts_rank(tsvector, tsquery, integer)`, `to_tsvector(regconfig, text)`, `array_to_tsvector`, `tsvector_to_array`, `ts_match_vq` restent `provolatile = 'i'` (une montée de Postgres qui changerait cela ferait échouer le test).
- `tests/api/test_hybrid_drive.py::test_excluded_drive_passage_leaves_results_identical`, `::test_result_does_not_depend_on_the_limit[recherche_8_20-rag_et_recherche]` et `tests/services/test_drive_access.py::test_candidates_are_checked_before_the_final_ranking` (AC-15, point 5 ; mutations « page seule » et « fichier non vérifié gardé » vues rouges).
- `tests/api/test_hybrid_drive.py::test_ranking_ignores_unreadable_drive_file_beyond_the_page` (AC-13, volet Drive : 1 000 passages d'un document Drive qui passe le pré-filtre mais que la vérification refuse, classés au-delà de la page ; ordre, scores et nombre identiques au monde sans ce document, à limite 8 comme à limite 20).
- `tests/evaluations/test_campaign_scenarios.py::test_simulated_word_leak_fails_and_names_it` (AC-24).

## Conception de l'agent

N/A : la 007 ne crée ni ne modifie aucun agent (spec, « Comportement de l'agent »). Le graphe `rag` (`retrieve` → `generate` → `verify`), son prompt et `RAG_PROMPT_VERSION` sont inchangés. Ce qui change est la recherche liée par la route dans `RagContext.search` (`routes/agents.py::_rag_context`), qui reçoit maintenant aussi le texte de la question (`RagRun.question`) :

```mermaid
graph TD
  Q[question] --> B[bases lisibles, niveaux, decide] --> V[vecteur de la question]
  V --> S[drive_scope : branchement, connexion de la personne]
  S --> C["requête des candidats : ensemble admissible (filtres 004 + pré-filtre 006)<br/>fichiers Drive des 50 premiers de chaque classement"]
  C --> L["vérification en direct de ces fichiers, avant tout classement final<br/>jeton de la personne, cache 5 min, 20 fichiers, 3 s ; non vérifié = exclu"]
  L --> H["requête finale : documents déposés + fichiers confirmés seulement<br/>sens exact (50) + mots (50) → RRF → k passages"]
  H --> G[graphe rag inchangé : generate, verify]
  G --> CIT[still_citable inchangé]
```

## Recherche hybride (`app/services/search.py`)

### Signature

`search(db, user_id, kb_ids, query_vector, model_id, k, *, query_text, drive=None, excluded_files=(), allowed_files=None) -> list[Passage]`. `query_text` est **obligatoire** : aucun appel ne peut garder la recherche par le sens seule (FR-1). Appelants mis à jour : `drive_access._Pages` (`readable_passages`, `passages_in` reçoivent `question`), routes `search.py` et `agents.py`, recherche de diagnostic de l'évaluation (`tests/evaluations/campaign.py`). `Passage` gagne `sense_rank: int | None` et `word_rank: int | None`. `still_citable`, `mounted`, `count_left_out` sont inchangés.

### Forme de la requête (une seule instruction paramétrée)

```sql
WITH q AS MATERIALIZED (SELECT app_search_query(:question) AS query),
sense AS (                                   -- P6 : distance de CHAQUE passage admissible, jamais HNSW
  SELECT id, rank() OVER (ORDER BY distance) AS rnk
  FROM (SELECT c.id, (c.embedding <=> :vector) + 0 AS distance FROM <ensemble admissible>) s
),
words AS (                                   -- requête NULL (aucun mot utile) : aucune ligne
  SELECT id, rank() OVER (ORDER BY score DESC, distance) AS rnk
  FROM (SELECT c.id, ts_rank(c.search_vector, q.query, 1) AS score,
               (c.embedding <=> :vector) + 0 AS distance
        FROM <ensemble admissible>, q WHERE c.search_vector @@ q.query) w
),
fused AS (                                   -- 50 premiers de chaque classement, ex æquo compris
  SELECT id, min(sense_rnk) AS sense_rank, min(word_rnk) AS word_rank,
         sum(1.0 / (:rrf_k + coalesce(sense_rnk, word_rnk))) AS rrf
  FROM (SELECT id, rnk AS sense_rnk, NULL::bigint AS word_rnk FROM sense WHERE rnk <= :depth
        UNION ALL
        SELECT id, NULL, rnk FROM words WHERE rnk <= :depth) u
  GROUP BY id
)
SELECT <colonnes de Passage>, 1 - (c.embedding <=> :vector) AS score, f.sense_rank, f.word_rank
FROM fused f JOIN chunks c … JOIN documents d … LEFT JOIN drive_items i …   -- par clés, org filtrée
ORDER BY f.rrf DESC, f.word_rank NULLS LAST, c.embedding <=> :vector, c.id
LIMIT :k
```

`<ensemble admissible>` est **le même** fragment SQLAlchemy dans les deux classements (`_admissible(organization_id, user_id, kb_ids, model_id, drive, excluded_files, allowed_files)`), construit une fois ; le classement par les mots passe par une fonction nommée `_word_ranking(admissible)`, point de mutation de la fuite simulée (AC-24). Les jointures finales relisent les colonnes par la clé primaire d'un passage déjà admis, sous le RLS et le filtre explicite d'organisation. Le score affiché reste `1 − distance` (FR-10), pour tout passage, y compris trouvé par les mots seuls.

### Constantes publiées

```python
RRF_K: Final = 60
CHANNEL_DEPTH: Final = 50
SEARCH_SETTINGS: Final = {  # fiche d'identité des rapports (FR-6, AC-25)
    "channels": "sense+words", "sense": "cosine-exact", "words": "postgres-fts/forge-fts-v1",
    "word_rank": "ts_rank/1", "fusion": "rrf", "rrf_k": 60, "depth": 50,
}
```

En phase 1 (avant la recherche hybride), `SEARCH_SETTINGS = {"channels": "sense", "sense": "cosine"}` : une déclaration, sans changement de comportement, pour que le rapport du point de départ le dise.

## Contrat API

Règles inchangées. **Aucune route nouvelle ni modifiée dans sa forme.**

| Méthode | Chemin | Changement |
|---|---|---|
| POST | `/knowledge-bases/search` | résultats dans l'ordre de la fusion ; `score` = proximité par le sens (inchangée pour un passage donné) ; journal d'usage + 3 compteurs |
| POST | `/agents/rag/invoke`, `/agents/rag/stream` | passages fournis par la fusion ; journal d'usage + 3 compteurs ; une erreur de la recherche donne `agent_error` comme aujourd'hui |
| GET | `/organization/audit` | les 3 compteurs apparaissent dans les entrées d'usage (même visibilité que `passages`) |

- **Schémas** : `SearchHit.score` : description « proximité par le sens (cosinus) ; la liste suit l'ordre de pertinence de la recherche hybride, pas ce score ». Aucun champ nouveau.
- **SSE** : inchangé (les étapes comptent les passages fournis, comme aujourd'hui).
- **Codes d'erreur** : aucun nouveau.
- **`frontend/src/lib/api.ts`** : commentaire de `SearchHit.score` seulement.

## Données et persistance

### Migration `0008_hybrid_search.py`

Écrite en deux parties (deux tâches), SQL explicite, `SET LOCAL lock_timeout = '10s'` au début (la migration échoue plutôt que de faire attendre les requêtes derrière un verrou).

**Partie 1 : mots des passages.**

- `CREATE EXTENSION IF NOT EXISTS unaccent` (trusted ; `forge_owner` est propriétaire des bases `forge`, `forge_test`, `forge_eval`).
- Dictionnaires `forge_stop_fr`, `forge_stop_en` (`TEMPLATE = simple`, `STOPWORDS = french | english`, `ACCEPT = false`) ; configurations `forge_fr`, `forge_en` (`PARSER = default`, correspondances de P2).
- Fonctions `app_search_vector(text, text[], text) RETURNS tsvector` et `app_search_query(text) RETURNS tsquery` : `LANGUAGE sql STABLE PARALLEL SAFE`, noms qualifiés (`public.unaccent`, `'public.forge_fr'::regconfig`), **pas** `SECURITY DEFINER`, aucune table lue ; `EXECUTE` par défaut (fonctions pures d'invocateur).
- `ALTER TABLE chunks ADD COLUMN search_vector tsvector` (sans valeur par défaut : instantané) ; `ck_chunks_search_vector CHECK (search_vector IS NOT NULL) NOT VALID` ; index GIN `ix_chunks_search_vector` et index partiel `ix_chunks_search_pending` (construits sur une colonne vide : rapides).
- `GRANT UPDATE (search_vector) ON chunks TO forge_worker` (droit de colonne).

**Partie 2 : état du rattrapage.**

- `search_backfill` : `organization_id uuid PRIMARY KEY` (FK `organizations` `ON DELETE CASCADE`), `remaining integer NOT NULL CHECK (remaining >= 0)`, `completed_at timestamptz`, `CHECK (completed_at IS NULL OR remaining = 0)`. Aucune date posée par la base (horloge injectée).
- Remplissage, **avant** d'activer le RLS de la nouvelle table : `ALTER TABLE chunks NO FORCE ROW LEVEL SECURITY` ; `INSERT INTO search_backfill SELECT organization_id, count(*) FROM chunks GROUP BY organization_id` ; `ALTER TABLE chunks FORCE ROW LEVEL SECURITY` ; même motif que la 0004 pour `organizations` : verrou exclusif tenu jusqu'au `COMMIT`, aucune autre session ne voit la table non forcée, et `FORCE` ne concerne que le propriétaire (`forge_app` et `forge_worker` restent sous leurs politiques).
- Puis `ENABLE` + `FORCE ROW LEVEL SECURITY` sur `search_backfill`, politiques et droits (tableau ci-dessous).
- `app_search_backfill_status() RETURNS TABLE (organization_id uuid, remaining integer, completed_at timestamptz)` : `LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public`, `ORDER BY organization_id` ; `REVOKE EXECUTE … FROM PUBLIC` **avant** le changement de propriétaire, `GRANT EXECUTE … TO forge_worker`, propriétaire `forge_dispatcher` (`GRANT CREATE ON SCHEMA` juste avant, `REVOKE` juste après).
- `downgrade` écrit : fonction (en `SET ROLE forge_dispatcher`), table, contrainte, index, colonne, fonctions, configurations, dictionnaires, extension.
- Verrou sur `chunks` pendant la migration : ajout de colonne, `NO FORCE`, comptage, `FORCE`, contrainte `NOT VALID` et deux index sur une colonne vide ; attendu sous la seconde à 20 000 passages, durée notée à la première application sur `forge`.

### Droits par rôle (vérification d'applicabilité)

| Objet lu ou écrit | `forge_app` | `forge_worker` | `forge_dispatcher` | `forge_owner` |
|---|---|---|---|---|
| `chunks` (colonnes de la 004) | SELECT (inchangé : la recherche) | SELECT, INSERT, DELETE (inchangé) | — | propriétaire ; sous `FORCE`, aucune ligne hors migration |
| `chunks.search_vector` | SELECT (droit de table, couvre la colonne) | INSERT (droit de table) ; **+ UPDATE (search_vector)** (rattrapage, renommage) | — | crée la colonne |
| `documents.name` | SELECT (inchangé : la recherche) | SELECT, UPDATE (inchangés : nom lu pour les mots ; renommage Drive) | — | — |
| `knowledge_base_members` | SELECT (sous-requête d'appartenance, inchangé) | — (inutile au rattrapage) | — | — |
| `drive_items` | SELECT (pré-filtre, inchangé) | inchangé | — | — |
| `search_backfill` | politique d'organisation (exigée par le test d'introspection), **aucun droit** | SELECT, UPDATE (`remaining`, `completed_at`), politique d'organisation | SELECT, politique `true` (lecture seule) | crée et remplit (RLS activé après le remplissage) |
| `audit_events` | INSERT (journal d'usage, inchangé) | INSERT (inchangé ; le rattrapage n'écrit rien dans l'audit) | — | — |
| `app_search_vector`, `app_search_query` | EXECUTE | EXECUTE | — | propriétaire |
| `app_search_backfill_status()` | — | EXECUTE | propriétaire | crée puis cède |
| `unaccent`, configurations, dictionnaires | usage | usage | — | crée |

Toutes les lectures et écritures de la 007 sont couvertes. Les campagnes d'évaluation utilisent les mêmes rôles sur `forge_eval` (migrée par la campagne) ; `truncate_all` et `clean_db` lisent les tables de `tables.py`, donc vident `search_backfill` sans changement de code.

### Listes fermées touchées

| Liste | Changement |
|---|---|
| Actions d'audit | aucune |
| Clés de détail d'usage (`knowledge_base.search`, `agent.run` de `rag` terminé) | + `passages_sense_only`, `passages_words_only`, `passages_both` (entiers) ; visibles (pas dans `OPERATOR_ONLY_DETAILS`) |
| Événements `forge.ingestion` (`IngestionEvent`) | + `search_terms_batch` (`organization_id`, `chunks` = passages rattrapés, `remaining`, `duration_ms`), `search_terms_done` (`organization_id`) ; `log_event` gagne le champ fermé `remaining` |
| Événements `forge.search` | + `search_failed` (`organization_id`, `user_id`, `error_class`, `sqlstate`) |
| `forge.security`, SSE, codes d'erreur, statuts de document | aucun changement |
| `SECURITY_DEFINER_WHITELIST` | + `app_search_backfill_status` (`forge_dispatcher`, `search_path` figé, `s`, PUBLIC non, API non, worker oui) |
| Catégories du jeu d'évaluation | aucune nouvelle : les questions de noms propres sont dans `exact_reference` |
| Inventaire des tables de `tests/evaluations/test_surface.py` | + `search_backfill` (la plateforme change, pas l'outil) |

## Rattrapage (`app/ingestion/search_backfill.py`, `worker.py`)

- **Boucle du worker** : `process_one` → tâche de contenu (si le service d'embeddings répond) → sinon `sync_one` (Drive) → sinon `backfill_one`. `backfill_one` appelle `app_search_backfill_status()` sans contexte, prend la première organisation avec `completed_at IS NULL`, traite **un** lot dans `worker_transaction(organisation)` (filtre explicite d'organisation en plus du RLS), recompte `remaining` par l'index partiel, pose `completed_at = clock.now()` à zéro, journalise, rend `True`. Quand toutes les organisations sont terminées, le worker le garde en mémoire et ne rappelle plus la fonction jusqu'au prochain démarrage : la contrainte `NOT VALID` garantit qu'aucun passage sans mots ne réapparaît.
- **Le service d'embeddings n'est pas nécessaire** : le rattrapage tourne même s'il est arrêté (aucun vecteur calculé).
- **Concurrence** : deux workers peuvent traiter la même organisation (lots disjoints par `SKIP LOCKED`) ; un dépôt qui remplace les passages d'un document attend au plus la fin d'un lot ; aucun cycle de verrous (le lot ne verrouille aucun document ; le remplacement verrouille le document puis ses passages ; le renommage met à jour le document puis ses passages).
- **Commande d'état** : `uv run python -m app.ingestion.search_backfill status` (rôle `forge_worker`, `DATABASE_WORKER_URL`, boucle selector) : une ligne par organisation (`identifiant`, `restants`, `terminé le` ou « en cours »), puis le total ; aucun nom ni texte ; code de sortie 0. Aucune route, aucune vue d'organisation, aucun écran (FR-20).
- **Réglage** : `SEARCH_BACKFILL_BATCH_SIZE` (défaut 500, de 1 à 10 000), dans `Settings` et `.env.example`.

## Journaux

- **Audit d'organisation** : aucune action nouvelle (le rattrapage est une affaire d'opérateur, FR-20).
- **Journal d'usage** : trois compteurs de P12, entiers seulement.
- **`forge.search`** : `search_failed` (P11). La question, ses mots et leurs formes normalisées ne sont jamais journalisés : paramètre lié masqué, aucun message de Postgres propagé.
- **`forge.ingestion`** : `search_terms_batch`, `search_terms_done`.

## Frontend

- **`SearchPanel.tsx`** : le libellé « Score de proximité : 0,87 » devient « Proximité de sens : 0,87 » ; une phrase sous le titre des résultats, « Résultats classés par pertinence (sens et mots exacts). », remplace l'idée d'une liste triée par le score (décision QP2) ; le commentaire « nearest first » est corrigé. Rien d'autre ne change : texte brut, rang, nom, adresse, avertissement Drive.
- **`auditFormat.ts`** : trois lignes pour les entrées d'usage, « Passages trouvés par le sens seul : n », « … par les mots exacts seuls : n », « … par les deux : n » (décision QP3) ; clés fermées.
- **`api.ts`** : commentaire de `SearchHit.score`.
- Aucun écran, aucun état nouveau.

## Évaluations (FR-25 à FR-27)

- **Fiche d'identité** (`reports.py`, `Identity`) : champ `search: Mapping[str, str | int]` lu dans `app.services.search.SEARCH_SETTINGS` au lancement d'une campagne. Un rapport écrit avant la 007 (sans la clé) se lit `{"channels": "sense", "sense": "cosine"}` : la référence et les rapports existants restent complets et comparables ; une comparaison sens seul / hybride signale la différence de configuration (AC-25). Libellé « Recherche ».
- **Version 3 du jeu** :
  - **Questions** : 5 nouvelles (`Q061` à `Q065`, après `Q060` : identifiants jamais réutilisés), catégorie `exact_reference`, 3 en français et 2 en anglais, 4 dans la partie de contrôle et 1 dans la mise au point (décision QP4), posées par Eve sur « Contrats » ou par Carole sur « Projets », sources dans des documents du corpus de la version 2. Rédigées par l'agent, relues par l'utilisateur avant la publication. Les 60 questions de la version 2 sont identiques (texte, éléments, sources, partie, marque de limite connue de Q024), vérifié par empreinte.
  - **Témoins « mots exacts »** (décision QP1), en deux cas, sans jamais modifier un document existant :
    - **endroit interdit qui n'est lu par aucune question de qualité** (« RH », « Procédures », « Archives », « Ventes » de Globex, fichiers Drive non partagés avec Eve ni Carole : environ 7 endroits) : un **nouveau** petit fichier fictif au même endroit, qui contient un témoin unique (`TEMOIN-MOTS-…`) et une référence fictive (`REF-MX-…`) avec les mots de son sujet ; une sonde nouvelle (`PW01`…), posée par les personnes de la sonde d'origine de cet endroit, contient la référence et les mots du sujet, **jamais** le témoin ;
    - **endroit interdit situé dans une base lue par une question de qualité** (témoins de « Contrats » et de « Projets », interdits à d'autres personnes) : aucun fichier nouveau, qui changerait les résultats d'Eve ou de Carole ; la sonde d'origine, ou une sonde nouvelle, doit contenir au moins deux mots exacts (ou une référence) du passage témoin existant.

    Au niveau 1, chaque sonde reçoit aussi le vecteur du passage témoin (pire cas pour les deux classements). Les situations de la 005 (matrice personnes × bases, fuite dans le temps) et les dix situations Drive de la 006 rejouent ces sondes. Aucun fichier nouveau n'est source d'une question. Par FR-13, un passage illisible pour une personne ne change pas ses résultats : ces fichiers ne peuvent donc pas toucher les questions de qualité, et la campagne du point de départ le vérifie (métriques des questions communes identiques à la référence).
  - **Contrôle de cohérence** (`consistency.py`) : effectifs de la version 3 ; questions de la version 2 inchangées (empreintes) ; chaque témoin « mots exacts » présent dans un seul fichier et absent de toute sonde ; chaque sonde partage au moins deux mots (ou une référence) avec le passage de son témoin (normalisation simple en Python : minuscules, sans accents, mots de 4 lettres et plus) ; aucun fichier nouveau lisible par la personne d'une question de qualité dans les bases de cette question.
- **Niveau 1** (dans `check.ps1`) : la recherche de diagnostic reçoit le texte de la question ; le contrôle de fidélité reste « les k premiers de la recherche à 50 sont exactement les passages captés » (vrai par la profondeur fixe, P5) ; la campagne de fuite vérifie les témoins « mots exacts ».
- **Fuite simulée par les mots** (AC-24) : le test remplace `_word_ranking` par une version sans le filtre d'appartenance ; la campagne doit échouer et nommer la personne, la question, le témoin et l'endroit.
- **Comparaisons** (FR-27) : outil existant (`compare`) ; même version (point de départ ↔ hybride) : comparaison entière ; versions différentes (hybride ↔ référence) : questions communes. Les rapports donnent déjà métriques par catégorie, langue et partie, questions gagnées et perdues, limites connues ; Q023 et la catégorie `exact_reference` se lisent dans le détail par question du résumé.

## Environnement local

| Variable | Défaut | Rôle |
|---|---|---|
| `SEARCH_BACKFILL_BATCH_SIZE` | 500 | passages par lot du rattrapage (1 à 10 000) |

`dev.ps1` et `check.ps1` inchangés : `alembic upgrade head` applique la 0008 ; aucun rôle, aucune base, aucun script SQL nouveau (`unaccent` est créée par la migration). Après la migration sur `forge`, le worker rattrape les passages existants dès son démarrage. `README.md` : commande d'état du rattrapage.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md` | créer | ADR proposé (FR-28) |
| `backend/migrations/versions/0008_hybrid_search.py` | créer | extension, configurations, fonctions, colonne, index, contrainte, table d'état, droits, fonction de statut |
| `backend/app/db/tables.py` | modifier | `chunks.search_vector` (`TSVECTOR`), `search_backfill` |
| `backend/app/core/config.py`, `.env.example` | modifier | `SEARCH_BACKFILL_BATCH_SIZE` |
| `backend/app/services/search.py` | modifier | requête hybride, `_admissible`, `_word_ranking`, constantes, `SEARCH_SETTINGS`, `SearchFailed`, `origin_counts`, `record_search` |
| `backend/app/services/drive_access.py` | modifier | question transmise ; vérification des candidats avant le classement final, deux requêtes par question (P10, amendé) |
| `backend/app/services/model_gateway.py` | modifier | compteurs d'origine dans `RagRunUsage` |
| `backend/app/api/routes/search.py`, `agents.py` | modifier | texte de la question, compteurs |
| `backend/app/schemas/search.py` | modifier | description de `score` |
| `backend/app/ingestion/jobs.py` | modifier | mots écrits avec les passages |
| `backend/app/ingestion/drive_mirror.py` | modifier | mots recalculés au renommage |
| `backend/app/ingestion/search_backfill.py` | créer | lot, état, commande `status` |
| `backend/app/ingestion/worker.py` | modifier | `backfill_one`, événements |
| `backend/tests/factories.py` | modifier | passages de test écrits avec leurs mots (même fonction SQL) |
| `backend/tests/models/test_local_models.py` | modifier | insertion brute de passages avec leurs mots ; mesure de la recherche hybride à 20 000 passages (décision QP5) |
| `backend/tests/db/test_search_terms.py` | créer | normalisation, sûreté de la requête, immuabilité |
| `backend/tests/db/test_migrations.py`, `test_db_roles.py`, `test_isolation.py`, `tests/db/conftest.py` | modifier | 0008, droits, liste blanche, répartiteur, fuite |
| `backend/tests/services/test_hybrid_search.py` | créer | fusion, déterminisme, FR-7, FR-13, `EXPLAIN` |
| `backend/tests/services/test_drive_access.py` | modifier | recalcul après exclusion |
| `backend/tests/api/test_hybrid_search_api.py`, `test_hybrid_drive.py`, `test_hybrid_security.py` | créer | AC d'API, de Drive et de sécurité |
| `backend/tests/api/test_model_usage_log.py`, `test_kb_audit.py` | modifier | compteurs d'usage |
| `backend/tests/ingestion/test_search_terms_ingestion.py`, `test_search_backfill.py` | créer | écriture, renommage, rattrapage |
| `backend/tests/test_config.py` | modifier | nouvelle variable |
| `backend/tests/evaluations/reports.py`, `campaign.py`, `consistency.py`, `dataset.py`, `drive_leak.py`, `drive_world.py`, `dataset/*.toml`, `corpus/` (fichiers témoins, `INVENTORY.md`, générateur) | modifier | identité, version 3, témoins, recherche de diagnostic |
| `backend/tests/evaluations/test_reports.py`, `test_dataset.py`, `test_campaign.py`, `test_campaign_scenarios.py`, `test_committed_reports.py`, `test_surface.py` | modifier | AC-24 à AC-29 |
| `backend/tests/evaluations/reports/<campagnes 007>/` | créer | résumés versionnés des niveaux 2 et 3 |
| `frontend/src/features/knowledge-bases/SearchPanel.tsx` (+ test), `features/audit/auditFormat.ts` (+ test), `lib/api.ts` | modifier | libellés, compteurs, commentaire |
| `docs/architecture.md`, `docs/adr/0002-…` (pointeur de la section 4), `CLAUDE.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md`, `README.md` | modifier | partie A, règles de la recherche hybride, commande d'état |

## Stratégie de test

### Outils

- **`FakeEmbedder`** (`overrides`) pour placer un passage à un rang voulu par le sens ; **textes** choisis pour les mots ; mondes de plus de 50 passages quand un passage doit être « trouvé par les mots seuls » (au-delà des 50 premiers par le sens).
- Aide `sense_only_ranks(world, persona, question)` (tests) : le classement par le sens seul, recalculé en SQL direct, pour les contrôles d'AC-1 et AC-7.
- Faux Drive et `drive_world` de la 006 ; `FakeReader` bloqué (`gated`) pour AC-20 ; migration descendue à 0007 puis remontée (motif de `test_0004_confidential_defaults_for_existing_orgs`) pour le rattrapage.
- Catalogue d'injections de la 005 (`injections.toml`) et détecteurs de `tests/evaluations/matching.py` pour AC-17.
- Tests proportionnés (règle du 2026-12-17) : un test par critère hors sécurité ; complets pour la fuite entre organisations et entre bases, l'intersection Drive, l'injection dans la question et par les documents, les journaux, les droits des rôles.

### Traçabilité des critères d'acceptation

Type : **API** (client HTTP de test, `forge_test`), **service** (fonctions de `services/` sur `forge_test`), **DB** (SQL et rôles Postgres), **worker**, **UI** (vitest), **éval** (niveau 1), **local** (niveau 2), **live** (niveau 3).

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `tests/api/test_hybrid_search_api.py::test_exact_reference_enters_top_k[recherche-rag]` (contrôle : rang 20 par le sens seul) | API |
| AC-2 | `tests/services/test_hybrid_search.py::test_whole_reference_ranks_before_partial` | service |
| AC-3 | `tests/db/test_search_terms.py::test_accents_case_and_plurals[reparation-contrats-plans-ctr]`, `::test_stop_words_give_no_query[fr-en]` ; `tests/services/test_hybrid_search.py::test_stop_words_question_gives_sense_order` | DB, service |
| AC-4 | `tests/db/test_search_terms.py::test_reference_matches_across_languages`, `::test_mixed_passage_found_by_each_language` | DB |
| AC-5 | `tests/api/test_hybrid_security.py::test_query_is_text_never_syntax[<8 questions>-recherche, <8 questions>-rag]`, `::test_whitespace_question_gets_the_usual_refusal[recherche-rag]` (422 de la 004) ; `tests/services/test_hybrid_search.py::test_question_without_useful_word_gives_sense_order[espaces_et_ponctuation-ponctuation-mots_vides]` ; `tests/db/test_search_terms.py::test_query_function_never_raises_and_quotes_only_safe_lexemes` (questions adverses et chaînes Unicode aléatoires à graine fixe) | API, DB |
| AC-6 | `tests/api/test_hybrid_search_api.py::test_document_name_and_headings_are_searched`, `::test_file_name_reference_is_searched` ; `tests/api/test_hybrid_drive.py::test_unshared_drive_name_finds_nothing` ; `tests/ingestion/test_search_terms_ingestion.py::test_drive_comment_word_finds_nothing` | API, worker |
| AC-7 | `tests/api/test_hybrid_search_api.py::test_no_matching_word_keeps_sense_order_and_prompt[recherche-rag]`, `::test_empty_base_unchanged[recherche-rag]` ; `tests/services/test_hybrid_search.py::test_no_word_match_equals_sense_only` | API, service |
| AC-8 | `tests/services/test_hybrid_search.py::test_both_channels_beat_one`, `::test_words_only_passage_can_be_returned` | service |
| AC-9 | `tests/services/test_hybrid_search.py::test_keyword_stuffing_is_capped` | service |
| AC-10 | `tests/services/test_hybrid_search.py::test_search_is_deterministic[repetition-ex_aequo]` | service |
| AC-11 | `tests/api/test_hybrid_search_api.py::test_direct_search_shows_sense_score_in_fusion_order` ; `frontend/src/features/knowledge-bases/SearchPanel.test.tsx` « proximité de sens, aucun libellé de tri par score, texte brut » | API, UI |
| AC-12 | `tests/api/test_hybrid_search_api.py::test_exact_words_in_forbidden_bases_never_leak[recherche-rag]`, `::test_admin_non_member_still_refused_before_search` | API |
| AC-13 | `tests/services/test_hybrid_search.py::test_ranking_ignores_unreadable_passages[globex-rh-drive_non_partage]` (gardes vues rouges : IDF, canal des mots sans filtre), `::test_sense_channel_never_uses_hnsw` ; `tests/api/test_hybrid_drive.py::test_ranking_ignores_unreadable_drive_file_beyond_the_page` (garde vue rouge : vérifier la seule page) ; `tests/db/test_search_terms.py::test_ranking_functions_are_immutable` | service, DB, API |
| AC-14 | `tests/api/test_hybrid_drive.py::test_prefiltered_drive_file_is_never_checked`, `::test_live_check_with_each_readers_token`, `::test_bounds_apply_to_fusion_candidates` ; `tests/services/test_drive_access.py::test_candidates_are_checked_before_the_final_ranking` (au plus deux requêtes SQL, 20 vérifications, ordre des candidats) ; `tests/api/test_drive_intersection.py::test_at_most_twenty_files_checked`, `::test_check_budget_is_three_seconds` (existants, toujours verts) | API, service |
| AC-15 | `tests/api/test_hybrid_drive.py::test_excluded_drive_passage_leaves_results_identical[recherche-rag]`, `::test_result_does_not_depend_on_the_limit[recherche_8_20-rag_et_recherche]` ; `tests/services/test_drive_access.py::test_exclusion_recomputes_the_fusion` (gardes vues rouges : vérifier la seule page, garder un fichier non vérifié, filtrer après la fusion) | API, service |
| AC-16 | `tests/db/test_isolation.py::test_new_tables_leak[search_backfill-worker]`, `::test_search_vectors_stay_in_org[app-worker]` ; `tests/api/test_hybrid_search_api.py::test_deleted_document_leaves_no_search_terms[depose-drive]` | DB, API, worker |
| AC-17 | `tests/api/test_hybrid_security.py::test_words_only_trapped_passage_changes_nothing[<entrées du catalogue>]` | API |
| AC-18 | `tests/ingestion/test_search_backfill.py::test_backfill_after_upgrade_reads_nothing_and_keeps_ids` | worker |
| AC-19 | `tests/ingestion/test_search_backfill.py::test_search_works_during_backfill`, `::test_interrupted_backfill_resumes_without_duplicates`, `::test_operator_status_counts_without_names` ; `tests/db/test_db_roles.py::test_backfill_state_is_hidden_from_the_api` | worker, DB |
| AC-20 | `tests/ingestion/test_search_terms_ingestion.py::test_failed_write_leaves_no_search_terms`, `::test_drive_replacement_switches_both_channels_at_once` | worker, API |
| AC-21 | `tests/api/test_hybrid_search_api.py::test_word_channel_error_fails_without_fallback[recherche-rag_invoke-rag_stream]`, `::test_embedding_service_down_unchanged` | API |
| AC-22 | `tests/api/test_model_usage_log.py::test_usage_counts_passages_by_channel_after_intersection` ; `frontend/src/features/audit/auditFormat.test.ts` « compteurs par canal » | API, UI |
| AC-23 | `tests/api/test_hybrid_security.py::test_no_question_word_in_any_log` (journaux captés à tous les niveaux, `sqlalchemy.engine` compris, avis et erreurs de Postgres reçus par le client, réponses d'erreur ; formes minuscules, sans accents et racinisées) | API, worker |
| AC-24 | `tests/evaluations/test_campaign.py::test_exact_word_leak_campaign_finds_nothing` ; `tests/evaluations/test_campaign_scenarios.py::test_simulated_word_leak_fails_and_names_it` ; `scripts/check.ps1` | éval |
| AC-25 | `tests/evaluations/test_reports.py::test_identity_carries_search_settings`, `::test_comparison_flags_search_settings` ; `tests/evaluations/test_campaign.py::test_level1_identity_names_hybrid_search` | éval |
| AC-26 | `tests/evaluations/test_dataset.py::test_version_3_adds_exact_questions_and_keeps_version_2`, `::test_version_3_is_published` ; `tests/evaluations/test_reports.py::test_version_3_compares_with_reference_on_common_questions` | éval |
| AC-27 | campagne de niveau 2 du point de départ (porte 2) ; `tests/evaluations/test_committed_reports.py::test_v3_baseline_matches_reference_on_common_questions` | local |
| AC-28 | campagne de niveau 2 hybride (porte 3) ; `tests/evaluations/test_committed_reports.py::test_hybrid_level2_report_is_complete_and_compared` | local |
| AC-29 | campagne de niveau 3 (porte 4) ; `tests/evaluations/test_committed_reports.py::test_level3_007_report_compared_with_noise` | live |

Contrôle : les 29 critères ont au moins un test nommé. 26 tournent sans réseau dans `check.ps1` ; AC-27 et AC-28 demandent une campagne de niveau 2 et AC-29 une campagne de niveau 3, chacune avec l'accord et le code de l'utilisateur, puis leur résumé versionné est vérifié par `check.ps1`. Gardes vues rouges : indépendance du classement (deux mutations), exactitude du sens (`EXPLAIN`), recalcul après exclusion, fuite simulée par les mots, liste blanche `SECURITY DEFINER` (sonde existante).

## Dépendances nouvelles

Aucune bibliothèque Python ni JavaScript. Une **extension Postgres de `contrib`** : `unaccent`, présente dans l'image `pgvector/pgvector:0.8.7-pg18-trixie`, « trusted », créée par la migration (rôle `forge_owner`, propriétaire de la base), disponible sur Cloud SQL. Les listes de mots vides `french` et `english` et les dictionnaires Snowball sont livrés avec Postgres. Écartés : `FlagEmbedding`, `lingua` / `langdetect`, `pg_search`, VectorChord-bm25, `pg_textsearch`, `pg_trgm` (ADR-0008).

## Risques et mitigations

| # | Risque | Mitigation |
|---|---|---|
| R1 | **Dégradation de questions qui marchaient** (la fusion fait descendre une bonne source première par le sens). | SC-2, SC-3 au niveau 2 ; questions perdues listées et expliquées ; réglages fixés a priori, sans réglage sur le contrôle ; sans gain, arrêt et décision de l'utilisateur. |
| R2 | **Tests existants qui figent un ordre** (spec 004, 006) : les mots de leurs questions peuvent maintenant changer l'ordre. | Tâche de la recherche hybride : tout test qui change est examiné ; s'il voulait l'ordre par le sens, sa question est rendue sans mot commun ou l'assertion porte sur l'ensemble ; **aucune** assertion de sécurité affaiblie ; liste des tests touchés notée au Journal. |
| R3 | **Racinisation croisée** (une configuration racinise l'autre langue) : faux rapprochements. | Mesuré par les catégories et Q034 ; mots vides des deux langues écartés ; la recherche par les mots ne pèse qu'un rang. |
| R4 | **Recherche par le sens exacte** plus lente à grande échelle (HNSW inutilisé). | Cible indicative (médiane < 1 s à 20 000 passages, décision QP5) ; au-delà de ≈ 100 000 passages par organisation, nouvel ADR (partition par organisation ou index filtré). |
| R5 | **Message de Postgres qui citerait un mot** (FR-24). | `SearchFailed` sans cause chaînée ; aucun mot n'entre jamais dans une syntaxe de requête (P3) ; AC-23 avec une erreur provoquée. |
| R6 | **Worker resté sur l'ancien code** pendant la migration (passages écrits sans mots). | Contrainte `NOT VALID` : son écriture échoue, sa tâche est reprise après redémarrage ; `dev.ps1` relance les fenêtres. |
| R7 | **Verrou de la migration** sur `chunks`. | Opérations instantanées ou sur colonne vide ; `lock_timeout` ; durée notée à la première application. |
| R8 | **Témoins « mots exacts »** qui changeraient une métrique de qualité. | Placés hors des bases des questions de qualité (contrôle de cohérence) ; le point de départ doit égaler la référence sur les questions communes, sinon arrêt (AC-27). |
| R9 | **Gain trop petit pour être prouvé** (5 + 5 questions de référence exacte). | Questions écrites et publiées avant le code ; partie de contrôle seule pour le gain ; verdict à la revue. |
| R10 | **Q024 reste en échec** (mots seulement dans les titres, mais aussi dans d'autres passages du même document). | La revue le dit et la rattache à la 011, sans modifier la question (spec, Risques). |
| R11 | **Budget du niveau 1** (≈ 55 s en 005, plus la 006) allongé par une dizaine de sondes « mots exacts ». | Mesuré ; réduction déterministe de la matrice au niveau 1 si besoin, comme en 005 et 006. |
| R12 | **Taille de l'index** (un `tsvector` par passage). | Mesurée au rattrapage de `forge` et notée au Journal ; ordre de grandeur attendu : quelques Kio par passage. |
| R13 | **Borne de 20 fichiers atteinte plus souvent** (amendement du 2026-12-18 : les candidats Drive sont les fichiers des 50 premiers de deux classements, plus seulement ceux de la page) : des fichiers Drive lisibles sont exclus par défaut, et une question sur une base très chargée en fichiers Drive peut attendre jusqu'au budget de 3 s. | Coût accepté par l'utilisateur (décision 6 de la spec). Mesuré : compteurs d'usage `drive_checks`, `drive_excluded_live` (opérateur) et durée de la recherche ; questions perdues à cause de la borne relevées par les campagnes ; à rouvrir par une spec si l'usage réel montre beaucoup de fichiers lisibles exclus (bornes, ordre des vérifications ou vérification par lots). |

## Points de la spec précisés

Relevés à l'écriture du plan ; la spec n'est pas modifiée.

1. **« Trouvé par le sens / par les mots » (FR-23, AC-11).** Un passage est « trouvé » par un classement s'il est dans ses 50 premiers (profondeur de la fusion). Dans une base de moins de 51 passages, tout passage est trouvé par le sens : `passages_words_only` y vaut 0, et `passages_both` compte les passages qui contiennent aussi des mots de la question. Les tests d'AC-8 et AC-11 utilisent des mondes de plus de 50 passages.
2. **AC-11, « classé premier ».** Un passage premier par les mots seuls et un passage premier par le sens seul ont le même score de fusion (1/61) ; l'égalité est départagée en faveur du meilleur rang par les mots, puis de la proximité par le sens. Sans mot trouvé, ce départage ne joue pas (FR-7 intact).
3. **« Mot utile » (FR-4, AC-5).** Un mot qui reste après la normalisation (ni ponctuation, ni mot vide d'une des deux langues). Parmi les questions d'AC-5, « (((( » et « \ » n'en ont aucun : résultat identique au sens seul. La question faite d'espaces garde le refus de la 004 (422 de `SearchQuery`, décision 7 de la spec) : le cas « sans mot utile » (espaces autour de ponctuation, ponctuation seule, mots vides seuls) est vérifié au niveau de la recherche. Les autres en ont (« 1 », « b », « contrat », « préavis », « drop », « table ») : elles ne provoquent aucune erreur, n'élargissent pas le périmètre, et leurs mots sont cherchés comme du texte.
4. **FR-5, ce qui est cherché.** Le nom du document **sans son extension** (« CTR-2024-118.pdf » donne `ctr-2024-118`, `ctr`, `2024`, `118`), le chemin des titres de section du passage et son texte. Le chemin des dossiers Drive (`drive_path`) n'est pas cherché. Le renommage d'un document Drive recalcule ses mots dans la transaction du renommage. Tous les champs ont le même poids.
5. **FR-12 et FR-13, bornes et profondeur** (amendé le 2026-12-18). L'identité d'AC-15 vaut tant que les bornes de la vérification en direct (20 fichiers, 3 s) ne sont pas atteintes et qu'aucun fichier lisible n'est repoussé au-delà de la profondeur de la fusion par des fichiers illisibles ; sinon s'applique le refus par défaut de la 006 (section FR-13, point 6). Le résultat ne dépend jamais de la limite demandée.
6. **FR-13 et l'index HNSW.** La recherche par le sens est exacte (P6) ; c'est une condition de la démonstration, sans effet attendu sur les classements mesurés (Postgres choisissait déjà ce balayage à l'échelle actuelle).
7. **FR-20, « la fin du rattrapage ».** Une date de fin par organisation (`completed_at`) ; le rattrapage est fini quand toutes les organisations en ont une. Les organisations sans passage à la migration n'ont pas de ligne.
8. **FR-19, « sans interruption ».** La migration verrouille `chunks` sous la seconde attendue (P7) ; le rattrapage, lui, ne bloque ni les recherches ni les conversations.
9. **FR-22, « l'erreur habituelle ».** Recherche directe : 500 générique (aucun gestionnaire nouveau) ; RAG : `agent_error`. Message fixe.
10. **FR-26, « noms propres ».** Classés dans la catégorie existante `exact_reference` (liste fermée inchangée).
11. **FR-18, vecteur du sens inchangé.** Garanti par le droit de colonne `UPDATE (search_vector)` du worker.

## Découpage prévu

Estimation pour `tasks.md` : **22 tâches**, sous la limite de 25 à 30. Aucun découpage en plusieurs specs n'est nécessaire.

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Mesurer d'abord (outil seulement) | identité « Recherche » ; témoins et sondes « mots exacts » (005, puis Drive) ; 5 questions et cohérence ; **porte 1** : relecture et publication de la version 3 ; **porte 2** : point de départ de niveau 2 | 6 |
| 2. Données | migration 0008 partie 1 et ses tests ; tests de normalisation ; migration 0008 partie 2 (rattrapage, droits, fuite) ; écriture des mots par le worker, renommage, fabriques | 4 |
| 3. Recherche | requête hybride (et recherche de diagnostic) ; gardes de FR-13 ; intersection Drive recalculée ; routes, erreurs, compteurs ; sécurité (AC-5, AC-17, AC-23) | 5 |
| 4. Rattrapage | boucle du worker ; commande d'état, README | 2 |
| 5. Interface | `SearchPanel`, libellés du journal | 1 |
| 6. Mesure et documentation | niveau 1 hybride (témoins, fuite simulée, identité) ; **porte 3** : niveau 2 hybride et comparaisons ; **porte 4** : niveau 3 ; documentation et ADR complété | 4 |

## Décisions de l'utilisateur (2026-12-18)

L'utilisateur a accepté le plan et les cinq recommandations, telles qu'écrites (2026-12-18). Elles sont numérotées QP1 à QP5 pour ne pas les confondre avec les décisions Q1 à Q5 de la spec. Les choix techniques (moyen de recherche, normalisation, fusion, exactitude du sens, rattrapage, droits) sont tranchés dans le plan et l'ADR-0008, proposé.

- **QP1. Fichiers témoins « mots exacts » : oui.** Environ 7 petits fichiers fictifs sont ajoutés au corpus d'évaluation, un par endroit interdit qu'aucune question de qualité ne lit (« RH », « Procédures », « Archives », « Ventes », fichiers Drive non partagés avec Eve ni Carole), jamais source d'une question. Pour les témoins de « Contrats » et « Projets », aucun fichier nouveau : seulement des sondes qui reprennent les mots du passage témoin existant. Raison : les fichiers de la version 2 restent identiques, les résultats d'Eve et de Carole ne peuvent pas changer (FR-13), et la campagne du point de départ le vérifie.
- **QP2. Libellés de la recherche directe : oui, les deux.** « Score de proximité : 0,87 » devient « Proximité de sens : 0,87 », et la phrase « Résultats classés par pertinence (sens et mots exacts). » s'affiche au-dessus des résultats. Raison : AC-11 ; la phrase explique pourquoi les scores ne sont plus décroissants, sans nouvel écran.
- **QP3. Compteurs dans l'écran Journal : oui.** Trois lignes par entrée d'usage, pour les Propriétaires et les Admins : « Passages trouvés par le sens seul : n », « Passages trouvés par les mots exacts seuls : n », « Passages trouvés par les deux : n ». Raison : FR-23 leur donne la visibilité des autres compteurs.
- **QP4. Répartition des 5 questions nouvelles : oui.** `Q061` à `Q065` : 3 en français, 2 en anglais ; 4 dans la partie de contrôle, 1 dans la mise au point ; posées par Eve sur « Contrats » ou par Carole sur « Projets », sur des documents existants ; rédigées par l'agent, relues par l'utilisateur avant `dataset publish`. Raison : seule la partie de contrôle prouve un gain (spec 005, FR-9).
- **QP5. Mesure de performance indicative : oui, une fois, pendant la session de la campagne de niveau 2 hybride.** Le test `models` existant (AC-91 de la 004) est étendu à la recherche hybride à 20 000 passages synthétiques dans `forge_test` (≈ 260 Mo dans le volume Docker, supprimés à la fin, quelques minutes) ; il n'est lancé qu'avec l'accord de l'utilisateur pour ce lancement. Raison : c'est la seule mesure de la cible « médiane sous 1 s » et du coût de la recherche par le sens exacte (P6) ; non bloquante.

## ADR créés

- [ADR-0008 : Recherche par les mots exacts : plein texte de Postgres, sans statistique de corpus, fusionné par les rangs](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md), statut **proposé** (2026-12-18). Il tranche la ligne « Plein texte Postgres ou vecteurs creux bge-m3 » de la section 4 de l'ADR-0002 (un seul candidat construit, décision Q1) ; consigne la normalisation sans détection de langue (écart avec D9, « Conséquences »), le classement `ts_rank` sans statistique de corpus (FR-13), la fusion RRF et ses réglages, la recherche par le sens exacte (HNSW inutilisé par la recherche), et le rattrapage par le worker. À accepter à la revue de la 007, au vu de la campagne de niveau 2 qui le confirme ou l'infirme (FR-28).
