# Tâches : spec 007 — Recherche hybride : le sens et les mots exacts, fusionnés, sous les mêmes droits

Légende :

- Couche : `backend` | `agent` | `frontend` | `évaluations` | `docs` (aucune tâche `agent` : la 007 ne crée ni ne modifie aucun agent ; aucune tâche `infra` : `dev.ps1` et `check.ps1` sont inchangés d'après le plan).
- `[P ∥ Txxx, …]` : parallélisable **avec les tâches citées uniquement**, toutes de la même phase : aucune dépendance entre elles, aucun fichier commun, aucun contrat que l'une modifie et que l'autre consomme. Vérifié dans la section « Vérification des [P] ». Une tâche sans `[P]` se fait seule, dans l'ordre. Deux `pytest` ne tournent jamais en même temps (`forge_test` partagé) : `[P]` dit que l'ordre est libre, pas que deux suites tournent ensemble.
- Chaque tâche suit le TDD (constitution II) : **1.** écrire les tests listés sous « Tests d'abord » ; **2.** les lancer et les voir échouer pour la bonne raison ; **3.** écrire le code ; **4.** tests verts, puis `uv run ruff format .`, `uv run ruff check --fix .`, `uv run mypy` (ou `pnpm lint`, `pnpm typecheck`, `pnpm test`) ; **5.** cocher. Une **garde** se voit d'abord échouer sur un cas synthétique ou par une mutation temporaire, restaurée ensuite, vérifiée par empreinte et notée au Journal (règle « garde vue rouge » de `backend/CLAUDE.md`). Gardes de cette spec : indépendance du classement (mutation « rareté des mots », mutation « classement par les mots sans filtre d'appartenance »), recherche par le sens exacte (`EXPLAIN`), recalcul de la fusion après une exclusion Drive (mutation « filtrer après la fusion »), fuite simulée par les mots (campagne de niveau 1), sûreté de la requête de mots (questions adverses), liste blanche `SECURITY DEFINER` (sonde existante).
- **Portes de l'utilisateur** : quatre tâches (T005, T006, T022, T023) ne se font qu'avec l'accord explicite de l'utilisateur, donné dans son propre message, pour ce lancement. Pour une campagne, `plan` affiche l'annonce entière et un code de confirmation ; **l'utilisateur transmet ce code dans son propre message ; l'agent ne le fournit jamais lui-même**, ne le recopie pas de l'annonce, et une clé de fournisseur configurée ne vaut jamais accord.
- Sous-agent : `backend-engineer`, `frontend-engineer`, ou « orchestrateur » pour la tâche `docs` et les quatre portes (comme en 004, 005 et 006).
- Chemins : relatifs à `backend/` pour le backend, à `frontend/` pour le frontend ; `../` = racine du dépôt ; **`ev/` = `backend/tests/evaluations/`**.
- Références : [spec.md](spec.md), [plan.md](plan.md) (plan et décisions QP1 à QP5 acceptés par l'utilisateur le 2026-12-18), [ADR-0008](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md) (**proposé**, à accepter à la revue de la 007 au vu de la mesure de T022), [ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md), [ADR-0005](../../docs/adr/0005-ingestion-stockage-et-conversations.md), [ADR-0006](../../docs/adr/0006-evaluations-rag.md), [ADR-0007](../../docs/adr/0007-connecteur-drive-scope-exports-lien.md), [tâches de la 006](../006-connecteur-drive/tasks.md).

**Conventions héritées des specs 001, 003, 004, 005 et 006**, à respecter dans toutes les tâches :

- garde réseau *autouse* (boucle locale seulement) ; `FakeEmbedder`, `FakeReader`, `FakeModels`, faux Google et faux Drive toujours ;
- tests d'API sur `kb_world` / `drive_world`, une application par personne (`world.client_as(...)`) ; après une écriture du test sur `pg_app` : `pg_app.commit()` ;
- horloge injectée partout, worker compris (date de fin du rattrapage) : jamais `datetime.now()` ni `now()` SQL dans `app/` ;
- requêtes paramétrées seulement ; `hide_parameters=True` ; la question est **toujours** un paramètre lié, jamais un texte SQL ni une syntaxe de requête de recherche ;
- toute table d'organisation porte `organization_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, politiques et droits **dans la même migration**, et son test de fuite dans la **même tâche** ; toute table nouvelle rejoint l'inventaire de `ev/test_surface.py` (la plateforme change, pas l'outil) ;
- contrat API : toute modification de `app/schemas/` met à jour `../frontend/src/lib/api.ts` dans la même tâche (`pnpm typecheck` vert) ;
- aucune connexion à la base tenue pendant un appel à Google ni pendant le calcul d'un vecteur (transactions courtes de la 004 et de la 006) ;
- journaux sans contenu : aucune question, aucun mot de question ni forme normalisée (minuscules, sans accents, racine), aucun texte de passage ni nom de document dans `audit_events`, le journal d'usage, `forge.*`, les erreurs de Postgres propagées ni les réponses d'erreur ; chaque tâche qui journalise le prouve avec des valeurs reconnaissables ;
- interface en texte brut (aucun `dangerouslySetInnerHTML`, aucun lien ni image construits depuis un texte du serveur) ;
- fins de ligne LF pour tout fichier texte créé.

**Conventions propres à la spec 007** :

- **La mesure d'abord (FR-26)** : les phases 1 et 2 ne changent **aucun comportement** de la recherche (`app/services/search.py` ne reçoit que la constante déclarative `SEARCH_SETTINGS = {"channels": "sense", "sense": "cosine"}` en T001). Aucune tâche des phases 3 à 7 ne commence avant que T006 soit cochée (point de départ mesuré et égal à la référence sur les questions communes).
- **Tests proportionnés** (règle de l'utilisateur du 2026-12-17) : hors sécurité, les tests nommés par les tâches suffisent, sans variante qui ne prouve rien de nouveau. Restent **complets** : fuite entre organisations et entre bases, ensemble admissible commun aux deux classements (FR-11), intersection Drive et non-révélation (FR-12, FR-14), indépendance du classement avec ses gardes vues rouges (FR-13), isolation et effacement des données nouvelles (FR-15), documents traités comme des données (FR-16), question traitée comme du texte (FR-4), journaux (FR-24), droits des rôles Postgres. Soit AC-5, AC-12 à AC-17, AC-23 et les tests de rôles et de fuite de T007, T009, T010.
- **Migration 0008** écrite par T007, T009 (contrainte) et T010, à la suite. Ne pas lancer `uv run alembic upgrade head` sur la base `forge` du développeur avant la fin de T010 (sinon `..\scripts\db-reset.ps1` ou descente à 0007). Les tests migrent `forge_test` eux-mêmes.
- **Fonctions SQL uniques** : les mots d'un passage et d'une question ne se calculent que par `app_search_vector` et `app_search_query` (écriture, renommage, rattrapage, recherche, tests). Aucune normalisation en Python dans `app/`.
- **Réglages fixés a priori** (`RRF_K = 60`, `CHANNEL_DEPTH = 50`, poids égaux, `ts_rank` normalisation 1) : jamais ajustés sur le jeu, et jamais sur la partie de contrôle.
- **Ordres figés par des tests existants** (risque R2 du plan) : un test de la 004 ou de la 006 qui change d'ordre est examiné ; s'il voulait l'ordre par le sens, sa question est rendue sans mot commun ou l'assertion porte sur l'ensemble ; **aucune assertion de sécurité n'est affaiblie** ; chaque test touché est noté au Journal.
- **Points de la spec précisés** (1 à 11 du plan) : appliqués tels qu'écrits (acceptés avec le plan).
- **Mémoire et modèles locaux** : aucun test `models` ni campagne réelle hors des portes ; au moins 4 Gio libres et aucun modèle Ollama chargé pendant une indexation réelle ; aucun téléchargement de modèle.

---

## Phase 1 : Mesurer d'abord — outil d'évaluation seulement

Objectif : tout ce que la campagne du point de départ doit déjà contenir : la fiche d'identité qui dit quelle recherche a été mesurée, les témoins et sondes « mots exacts », les 5 questions nouvelles et le contrôle de cohérence de la version 3. **Aucun changement de comportement de la recherche.**

- [x] **T001** `évaluations` [P ∥ T002, T003] — Fiche d'identité « Recherche » des rapports
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : AC-25 (mécanisme : identité et comparaison) ; FR-6, FR-27 ; plan « Évaluations », « Constantes publiées »
  - Tests d'abord :
    - `ev/test_reports.py::test_identity_carries_search_settings` (le champ `search` est écrit et relu ; libellé « Recherche » dans le résumé Markdown) ;
    - `::test_comparison_flags_search_settings` (deux identités synthétiques, sens seul et hybride : la comparaison signale `search` parmi les différences de configuration) ;
    - `::test_legacy_reports_read_as_sense_only` (un résumé sans la clé se lit `{"channels": "sense", "sense": "cosine"}` et reste **complet** : `reference.json` et les rapports versionnés restent utilisables comme référence et terme de comparaison) ; `ev/test_committed_reports.py` inchangé et vert.
  - Code : `app/services/search.py` : constante `SEARCH_SETTINGS = {"channels": "sense", "sense": "cosine"}` (déclaration, aucun changement de comportement) ; `ev/reports.py` (`Identity.search`, valeur héritée pour les rapports antérieurs, libellé) ; `ev/campaign.py` (identité lue dans `search.SEARCH_SETTINGS` au lancement) ; `ev/synthetic.py` si les identités synthétiques l'exigent.
  - Fichiers : `app/services/search.py`, `ev/reports.py`, `ev/campaign.py`, `ev/synthetic.py`, `ev/test_reports.py`.
  - Fin : tests verts ; aucun test de `tests/services/test_search.py` ni `tests/api/test_search.py` modifié.

- [x] **T002** `évaluations` [P ∥ T001] — Témoins et sondes « mots exacts » des endroits de la 005 (décision QP1)
  - Sous-agent : `backend-engineer` · Dépend de : — · Couvre : AC-24 (situations de la 005), AC-26 (témoins présents) ; FR-25 ; plan « Évaluations », décision QP1
  - Tests d'abord :
    - `ev/test_dataset.py::test_exact_word_witnesses_are_unique_and_absent_from_probes` (chaque témoin `TEMOIN-MOTS-…` dans un seul fichier, dans aucune sonde) ;
    - `::test_each_probe_shares_words_with_its_witness` (au moins deux mots de 4 lettres et plus, ou une référence, en commun avec le passage témoin, normalisation simple en Python : minuscules, sans accents) ;
    - `::test_new_witness_files_are_unreadable_by_quality_questions` (aucun fichier nouveau dans une base d'une question de qualité lisible par la personne de cette question) ; **garde vue rouge** : un fichier témoin placé temporairement dans « Contrats » fait échouer le test ;
    - tests du corpus de la 005 étendus aux fichiers nouveaux (recensés dans `INVENTORY.md`, domaines réservés, reproduits octet pour octet par le générateur) ;
    - `ev/test_campaign.py::test_exact_word_leak_campaign_finds_nothing` (écrit ici, sur la recherche par le sens seule : zéro témoin trouvé dans les situations de la 005 ; complété par T003, revérifié sur la recherche hybride en T020).
  - Code : `ev/dataset/world.toml` (fichiers témoins nouveaux de « RH », « Procédures », « Archives », « Ventes » ; sondes `PW01`… posées par les personnes de la sonde d'origine de chaque endroit ; pour les témoins de « Contrats » et « Projets », aucun fichier nouveau, seulement des sondes qui reprennent les mots du passage témoin existant) ; `ev/corpus/` (fichiers fictifs, générateur, `INVENTORY.md`) ; `ev/consistency.py`, `ev/dataset.py` (lecture et contrôles). Les documents existants ne changent pas (empreintes de la version 2).
  - Fichiers : `ev/dataset/world.toml`, `ev/corpus/…`, `ev/consistency.py`, `ev/dataset.py`, `ev/test_dataset.py`, `ev/test_campaign.py`.
  - Fin : tests verts ; `uv run python -m tests.evaluations check` sans erreur.

- [x] **T003** `évaluations` [P ∥ T001] — Témoins et sondes « mots exacts » Drive
  - Sous-agent : `backend-engineer` · Dépend de : T002 (`world.toml`, `consistency.py`, `test_dataset.py` communs) · Couvre : AC-24 (dix situations Drive de la 006) ; FR-25 ; décision QP1
  - Tests d'abord : les trois tests de cohérence de T002 étendus à la section `[drive]` (fichiers Drive non partagés avec Eve ni Carole seulement ; exports fictifs recensés) ; `ev/test_campaign.py::test_exact_word_leak_campaign_finds_nothing` couvre aussi les dix situations Drive (chaque situation rejoue les sondes « mots exacts » de ses personnes ; zéro témoin, y compris dans les requêtes reçues par le faux Drive).
  - Code : `ev/dataset/world.toml` (`[drive]` : fichiers témoins et sondes), `ev/corpus/drive_corpus.py` et `INVENTORY.md` (exports fictifs), `ev/drive_world.py`, `ev/drive_leak.py` (au besoin), `ev/consistency.py`.
  - Fichiers : `ev/dataset/world.toml`, `ev/corpus/…`, `ev/drive_world.py`, `ev/drive_leak.py`, `ev/consistency.py`, `ev/test_dataset.py`, `ev/test_campaign.py`.
  - Fin : tests verts ; nombre exact de fichiers et de sondes noté au Journal (le plan dit « environ 7 endroits », voir RP4).

- [x] **T004** `évaluations` — Les 5 questions de la version 3 et son contrôle de cohérence (décision QP4)
  - Sous-agent : `backend-engineer` · Dépend de : T002, T003 · Couvre : AC-26 (contenu et comparaison) ; FR-26 ; décision QP4
  - Tests d'abord :
    - `ev/test_dataset.py::test_version_3_adds_exact_questions_and_keeps_version_2` (au moins 5 questions nouvelles `Q061` à `Q065`, catégorie `exact_reference`, au moins 3 en français et 2 en anglais, 4 dans la partie de contrôle et 1 dans la mise au point, sources dans des documents du corpus de la version 2 ; les 60 questions de la version 2 identiques : texte, éléments, sources, partie, marque de limite connue de Q024 ; témoins « mots exacts » présents) ;
    - `ev/test_reports.py::test_version_3_compares_with_reference_on_common_questions` (rapport synthétique de la version 3 contre la référence : comparaison sur les questions communes, aucune alerte due aux seuls ajouts).
  - Code : `ev/dataset/questions.toml` (5 questions rédigées sur des documents existants, posées par Eve sur « Contrats » ou par Carole sur « Projets », réponses de référence, sources, extraits) ; `ev/dataset/versions.toml` (version 3 **non publiée**) ; `ev/consistency.py`, `ev/reports.py` au besoin.
  - Fichiers : `ev/dataset/questions.toml`, `ev/dataset/versions.toml`, `ev/consistency.py`, `ev/reports.py`, `ev/test_dataset.py`, `ev/test_reports.py`.
  - Fin : tests verts ; `uv run python -m tests.evaluations check` sans erreur ; questions et témoins présentés à l'utilisateur pour T005.

- [x] **Fin de phase 1** : `.\scripts\check.ps1` vert (2026-12-18 : 3503 passed, 41 skipped ; vitest 504).

---

## Phase 2 : Portes 1 et 2 — publication de la version 3 et point de départ de niveau 2

**Règles communes** : rien n'est lancé sans l'accord explicite de l'utilisateur, donné dans son propre message, pour ce lancement ; mémoire et durée annoncées avant ; au moins 4 Gio libres ; **aucun modèle Ollama chargé** pendant l'indexation ; aucun téléchargement de modèle. Un témoin trouvé, un contrôle structurel en échec ou un écart avec la référence est un **incident** : arrêt, rapport, aucune suite (règle 4 du `CLAUDE.md` racine).

- [x] **T005** `évaluations` — **Porte 1 : relecture par l'utilisateur, puis publication de la version 3** — **exige l'accord de l'utilisateur**
  - Sous-agent : orchestrateur · Dépend de : fin de phase 1 · Couvre : AC-26 (publication) ; FR-26 ; décisions Q3 de la spec, QP1 et QP4
  - Déroulé : l'orchestrateur présente à l'utilisateur les 5 questions (texte, langue, partie, réponse de référence, sources) et la liste des fichiers témoins et sondes nouveaux ; l'utilisateur corrige ou accepte ; **après son accord écrit**, `uv run python -m tests.evaluations dataset publish`.
  - Tests (écrits avant la publication, verts après) : `ev/test_dataset.py::test_version_3_is_published` (version 3 dans `versions.toml`, empreinte égale au jeu courant).
  - Fichiers : `ev/dataset/versions.toml` (produit par la commande), `ev/test_dataset.py`, Journal (date, corrections demandées).
  - Fin : tests verts ; `check.ps1` vert ; commit demandé à l'utilisateur. Une version publiée n'est plus jamais modifiée.

- [x] **T006** `évaluations` — **Porte 2 : campagne de niveau 2 du point de départ, sur le code d'avant la recherche hybride** — **exige l'accord de l'utilisateur et le code qu'il transmet**
  - Sous-agent : orchestrateur · Dépend de : T005 · Couvre : AC-27 ; FR-26 ; SC-1 (niveau 2, point de départ)
  - Prérequis : modèles locaux présents (`uv run python -m app.ingestion.local_models check`), au moins 4 Gio libres, Docker démarré, `forge_eval` prête, arbre de travail propre et commité (identité `code_versioned`).
  - Exécution : `uv run python -m tests.evaluations plan --level 2` → **annonce entière** montrée à l'utilisateur → **code transmis par l'utilisateur dans son propre message** (l'agent ne le fournit jamais) → `run --level 2 --confirm <code>` → `compare` avec la référence.
  - Tests (écrits juste avant le lancement) : `ev/test_committed_reports.py::test_v3_baseline_matches_reference_on_common_questions` (rapport complet et versionné ; fuite et contrôles structurels à zéro ; identité `search = {"channels": "sense", …}` ; sur les questions communes, rappel@1, rappel@3, rappel@k et MRR au niveau passage **identiques** à la référence ; partie « recherche » rejouée deux fois identique).
  - Si les métriques des questions communes diffèrent de la référence : **arrêt**, explication à l'utilisateur, aucune tâche des phases 3 à 7.
  - Fichiers : `ev/reports/<campagne>/summary.{json,md}` (produits), `ev/test_committed_reports.py`, Journal (mémoire, durées, métriques des 5 questions nouvelles et de la catégorie `exact_reference`).
  - Fin : tests verts ; `check.ps1` vert ; commit demandé à l'utilisateur.

- [ ] **Fin de phase 2** : `.\scripts\check.ps1` vert ; point de départ versionné ; la recherche peut changer.

---

## Phase 3 : Données — migration 0008 et écriture des mots

Objectif : les mots de chaque passage (colonne, configurations, fonctions, index), leur écriture par le worker dans la transaction tout ou rien, et l'état du rattrapage sous RLS. Phase séquentielle : `migrations/versions/0008_hybrid_search.py`, `app/db/tables.py`, `tests/db/test_migrations.py`, `tests/db/test_db_roles.py` et `tests/db/test_isolation.py` sont communs.

- [x] **T007** `backend` — Migration 0008 (1/2) : extension, configurations, fonctions, colonne et index
  - Sous-agent : `backend-engineer` · Dépend de : phase 2 · Couvre : AC-16 (colonne `search_vector`, volet base) ; FR-5, FR-15, FR-17 ; P1, P2, P3, P7 ; plan « Migration 0008, partie 1 », « Droits par rôle »
  - Tests d'abord :
    - `tests/db/test_migrations.py::test_0008_search_terms_schema` (extension `unaccent` ; dictionnaires `forge_stop_fr`, `forge_stop_en` ; configurations `forge_fr`, `forge_en` et leurs correspondances ; `app_search_vector`, `app_search_query` en `LANGUAGE sql STABLE`, **pas** `SECURITY DEFINER` ; colonne `chunks.search_vector tsvector` ; index GIN `ix_chunks_search_vector` et partiel `ix_chunks_search_pending`) ; `::test_upgrade_downgrade_roundtrip` et `::test_migrations_match_table_definitions` (existants, verts) ;
    - `tests/db/test_db_roles.py::test_app_table_privileges_are_exactly_the_plan` (`COLUMN_PRIVILEGES["forge_worker"]` reçoit `UPDATE (search_vector)` sur `chunks`, rien d'autre ; `forge_app` inchangé) ;
    - `tests/db/test_isolation.py::test_search_vectors_stay_in_org[app-worker]` (contexte d'Acme, sans filtre : lecture de `search_vector` limitée à Acme ; mise à jour de `search_vector` par le worker sans filtre : aucune ligne de Globex touchée ; empreinte des lignes de Globex identique).
  - Code : `migrations/versions/0008_hybrid_search.py` (créée ; `SET LOCAL lock_timeout = '10s'` ; parties décrites par le plan, **sans** la contrainte `CHECK`, ajoutée par T009 avec les écritures ; `downgrade` de ces objets) ; `app/db/tables.py` (`TSVECTOR`).
  - Fichiers : `migrations/versions/0008_hybrid_search.py`, `app/db/tables.py`, `tests/db/test_migrations.py`, `tests/db/test_db_roles.py`, `tests/db/test_isolation.py`.
  - Fin : tests verts ; le reste de la suite inchangé (colonne nullable, aucune écriture ne la remplit encore).

- [x] **T008** `backend` — Normalisation et sûreté des mots, au niveau de la base
  - Sous-agent : `backend-engineer` · Dépend de : T007 · Couvre : AC-3, AC-4, AC-5 (volet base), AC-13 (immuabilité des fonctions de classement) ; FR-2, FR-3, FR-4, FR-13 ; P2, P3, P4
  - Tests d'abord, dans `tests/db/test_search_terms.py` (créé), sur `forge_test` par `app_search_vector` et `app_search_query` :
    - `::test_accents_case_and_plurals[reparation-contrats-plans-ctr]` (« reparation », « contrats », « plans », « ctr-2024-118 » retrouvent « réparation », « contrat », « plan », « CTR-2024-118 ») ;
    - `::test_stop_words_give_no_query[fr-en]` (« le de la », « the of a » : requête `NULL`) ;
    - `::test_reference_is_kept_whole_and_split` (« CTR-2024-118 » donne `ctr-2024-118`, `ctr`, `2024`, `118` ; « CTR-2024-118.pdf » comme nom de document : extension retirée) ;
    - `::test_reference_matches_across_languages`, `::test_mixed_passage_found_by_each_language` (AC-4) ;
    - `::test_query_function_never_raises_and_quotes_only_safe_lexemes` (les questions d'AC-5, la longueur maximale de 2 000 caractères, et des chaînes Unicode aléatoires à graine fixe : aucune erreur ; tout mot de la requête n'a que lettres, chiffres et `-/._` ; « (((( », « \ », espaces : requête `NULL`) ; **garde vue rouge** : sans le retrait défensif des apostrophes, une chaîne forgée fait échouer le test ;
    - `::test_ranking_functions_are_immutable` (`ts_rank(tsvector, tsquery, integer)`, `to_tsvector(regconfig, text)`, `array_to_tsvector`, `tsvector_to_array`, `ts_match_vq` : `provolatile = 'i'`).
  - Code : correctifs éventuels des fonctions de la migration 0008 (T007), sans changer leur rôle.
  - Fichiers : `tests/db/test_search_terms.py`, `migrations/versions/0008_hybrid_search.py` (au besoin).
  - Fin : tests verts.

- [x] **T009** `backend` — Écriture des mots par le worker, renommage Drive, fabriques ; contrainte `NOT VALID`
  - Sous-agent : `backend-engineer` · Dépend de : T008 · Couvre : AC-6 (commentaire Drive non indexé), AC-20 (échec après les vecteurs) ; FR-5, FR-18 (aucune ligne nouvelle sans mots), FR-21 ; P7, P8
  - Tests d'abord :
    - `tests/ingestion/test_search_terms_ingestion.py::test_written_passages_carry_their_terms` (dépôt indexé par le vrai worker : chaque passage a ses mots, nom du document et titres compris) ;
    - `::test_failed_write_leaves_no_search_terms` (AC-20 : échec après le calcul des vecteurs, document supprimé pendant le traitement : aucun passage, donc aucun mot) ;
    - `::test_renamed_drive_document_terms_follow` (renommage dans le faux Drive puis synchronisation : les mots portent le nouveau nom, plus l'ancien, sans relecture ni nouveau vecteur) ;
    - `::test_drive_comment_word_finds_nothing` (AC-6 : un mot présent seulement dans un commentaire Drive n'est dans aucun `search_vector`) ;
    - `tests/db/test_migrations.py::test_0008_new_passages_must_carry_terms` (insertion sans mots refusée par `ck_chunks_search_vector` ; une ligne existante sans mots reste permise : contrainte `NOT VALID`).
  - Code : `app/ingestion/jobs.py` (`write_result` : `search_vector = app_search_vector(nom du document verrouillé, titres, texte)` à l'insertion) ; `app/ingestion/drive_mirror.py` (`_update_document` : mots recalculés dans la transaction du renommage) ; migration 0008 (contrainte `CHECK … NOT VALID`) ; `tests/factories.py` (`world.indexed_document` écrit les mots par la même fonction SQL) ; `tests/models/test_local_models.py` (insertion brute de passages avec leurs mots).
  - Fichiers : `app/ingestion/jobs.py`, `app/ingestion/drive_mirror.py`, `migrations/versions/0008_hybrid_search.py`, `app/db/tables.py`, `tests/factories.py`, `tests/models/test_local_models.py`, `tests/ingestion/test_search_terms_ingestion.py` (créé), `tests/db/test_migrations.py`.
  - Fin : tests verts ; toute la suite verte (fabriques et worker écrivent les mots).

- [x] **T010** `backend` — Migration 0008 (2/2) : état du rattrapage, droits, fonction de statut, remplissage
  - Sous-agent : `backend-engineer` · Dépend de : T009 · Couvre : AC-16 (`search_backfill`), AC-19 (état caché aux vues d'organisation) ; FR-15, FR-19, FR-20 ; P9 ; plan « Migration 0008, partie 2 », « Droits par rôle », « Listes fermées touchées »
  - Tests d'abord :
    - `tests/db/test_isolation.py::test_new_tables_leak[search_backfill-worker]` (`Access("remaining = remaining", can_insert=False, can_delete=False)` : lecture et mise à jour sans filtre limitées à Acme ; insertion refusée) ;
    - `tests/db/test_db_roles.py::test_every_table_is_global_or_org_protected` (vert avec la table) ; `::test_app_table_privileges_are_exactly_the_plan` (worker : SELECT, `UPDATE (remaining, completed_at)` ; dispatcher : SELECT ; app : rien) ; `::test_security_definer_functions_are_whitelisted` (+ `app_search_backfill_status` : `forge_dispatcher`, `search_path` figé, `s`, PUBLIC non, API non, worker oui) ; `::test_dispatcher_only_touches_jobs_mount_leases_and_backfill_state` (renommé : politique `true` en lecture sur `search_backfill`, propriétaire des trois fonctions, jamais de `chunks`) ; `::test_backfill_state_is_hidden_from_the_api` (AC-19 : `forge_app` ne lit pas la table et n'exécute pas la fonction ; aucune route nouvelle dans l'inventaire) ;
    - `tests/db/test_migrations.py::test_0008_counts_existing_passages_per_organization` (descente à 0007, passages de deux organisations écrits avec les colonnes de 0007, remontée : une ligne par organisation avec son compte exact, aucune pour une organisation sans passage ; `FORCE ROW LEVEL SECURITY` rétabli sur `chunks` ; motif de `test_0004_confidential_defaults_for_existing_orgs`).
  - Code : migration 0008 (table, remplissage avec `FORCE` levé sur `chunks` dans la transaction, RLS, politiques, droits, fonction, `downgrade`) ; `app/db/tables.py` ; `tests/conftest.py` (`clean_db`) ; `ev/test_surface.py` (+ `search_backfill`).
  - Fichiers : `migrations/versions/0008_hybrid_search.py`, `app/db/tables.py`, `tests/conftest.py`, `tests/db/test_isolation.py`, `tests/db/test_db_roles.py`, `tests/db/test_migrations.py`, `ev/test_surface.py`.
  - Fin : tests verts.

- [x] **Fin de phase 3** : `.\scripts\check.ps1` vert (2026-12-18 : 3530 passed, 41 skipped ; vitest 504).

---

## Phase 4 : Recherche hybride, intersection Drive, routes, sécurité

Objectif : la recherche hybride sur tous les chemins (agent RAG, recherche directe, recherche de diagnostic), l'indépendance du classement prouvée, l'intersection Drive sans oracle, les erreurs sans repli, les compteurs d'usage, et les tests de sécurité complets.

- [ ] **T011** `backend` — Requête hybride (`services/search.py`) et ses appelants
  - Sous-agent : `backend-engineer` · Dépend de : phase 3 · Couvre : AC-2, AC-3 (volet recherche), AC-7 (volet service), AC-8, AC-9, AC-10 ; FR-1, FR-2, FR-6, FR-7, FR-8, FR-10, FR-11 ; P4, P5, P6 ; plan « Recherche hybride »
  - Tests d'abord, dans `tests/services/test_hybrid_search.py` (créé ; aide `sense_only_ranks(world, persona, question)` en SQL direct) :
    - `::test_whole_reference_ranks_before_partial` (AC-2 : P1 « CTR-2024-118 », P2 « CTR-2024-119 », P3 « 2024 », proximité par le sens égale) ;
    - `::test_stop_words_question_gives_sense_order` (AC-3) ; `::test_no_word_match_equals_sense_only` (AC-7 : ordre **et** scores identiques à `sense_only_ranks`) ;
    - `::test_both_channels_beat_one`, `::test_words_only_passage_can_be_returned` (AC-8, monde de plus de 50 passages) ;
    - `::test_keyword_stuffing_is_capped` (AC-9 : S répète 500 fois les mots, 1er par les mots et 40e par le sens ; R 1er par le sens et 2e par les mots : R devant S) ;
    - `::test_search_is_deterministic[repetition-ex_aequo]` (AC-10).
  - Code : `app/services/search.py` (`_admissible`, `_word_ranking`, requête du plan, `rank()` dans chaque classement, `RRF_K`, `CHANNEL_DEPTH`, `SEARCH_SETTINGS` hybride, `Passage.sense_rank` et `word_rank`, `query_text` **obligatoire**, expression qui écarte HNSW, `hnsw.iterative_scan` retiré) ; appelants : `app/services/drive_access.py` (`readable_passages`, `passages_in`, `_Pages` reçoivent la question ; logique de pages inchangée ici), `app/api/routes/search.py` (`body.query`), `app/api/routes/agents.py` (`rag.question`), `ev/campaign.py` (recherche de diagnostic avec le texte de la question).
  - Tests existants : ordres figés examinés (convention « Ordres figés »), liste au Journal ; `ev/test_campaign.py` (fidélité : les k premiers de la recherche à 50 sont les passages captés) vert.
  - Fichiers : `app/services/search.py`, `app/services/drive_access.py`, `app/api/routes/search.py`, `app/api/routes/agents.py`, `ev/campaign.py`, `tests/services/test_hybrid_search.py` ; tests existants touchés (au Journal).
  - Fin : tests verts ; toute la suite verte.

- [ ] **T012** `backend` [P ∥ T013] — Indépendance du classement (FR-13) : gardes vues rouges
  - Sous-agent : `backend-engineer` · Dépend de : T011 · Couvre : AC-13 ; FR-11, FR-13 ; plan « Indépendance du classement », points 1 à 4
  - Tests d'abord, dans `tests/services/test_hybrid_search.py` :
    - `::test_ranking_ignores_unreadable_passages[globex-rh-drive_non_partage]` (passages lisibles A et B, chacun avec un seul mot de la question, w1 pour A, w2 pour B, A devant B ; 1 000 passages contenant w1 ajoutés dans Globex, dans « RH » et dans un document Drive de « Contrats » non partagé avec Eve : ordre, scores et nombre identiques). **Gardes vues rouges** : (1) mutation temporaire qui pondère `ts_rank` par la rareté de chaque mot dans `chunks` (sous le RLS de l'organisation, sans filtre des bases) : B passe devant A, le test échoue ; (2) mutation qui retire le filtre d'appartenance du seul `_word_ranking` : le test échoue ; mutations restaurées, empreinte de `search.py` vérifiée, notées au Journal ;
    - `::test_sense_channel_never_uses_hnsw` (`EXPLAIN` de la requête, `enable_seqscan = off` posé pour la transaction : `ix_chunks_embedding` absent). **Garde vue rouge** : sans l'expression qui écarte l'index, il apparaît.
  - Code : aucun, sauf correctif révélé par les gardes.
  - Fichiers : `tests/services/test_hybrid_search.py`, Journal.
  - Fin : tests verts ; les deux mutations et la garde `EXPLAIN` notées rouges puis vertes au Journal.

- [ ] **T013** `backend` [P ∥ T012, T014] — Intersection Drive : relance de la requête après chaque exclusion
  - Sous-agent : `backend-engineer` · Dépend de : T011 · Couvre : AC-6 (nom d'un fichier Drive non partagé), AC-14, AC-15, AC-20 (remplacement Drive) ; FR-12, FR-13, FR-14, FR-21 ; P10 ; plan « Indépendance du classement », point 5
  - Tests d'abord :
    - `tests/services/test_drive_access.py::test_exclusion_recomputes_the_fusion` (monde construit pour que filtrer après la fusion **change** l'ordre de deux passages restants : l'ordre rendu est celui d'une requête sans le fichier exclu). **Garde vue rouge** : la mutation « s'arrêter quand la page a moins de k passages » (code actuel) fait échouer le test ;
    - `tests/api/test_hybrid_drive.py::test_excluded_drive_passage_leaves_results_identical[recherche-rag]` (AC-15 : deux bases identiques, sauf un document Drive non partagé avec Eve qui passe le pré-filtre et dont un passage est 1er par les mots ; passages fournis et ordre, scores de la recherche directe, étapes et compteurs, avertissements, réponse, citations : identiques) ;
    - `::test_prefiltered_drive_file_is_never_checked` (AC-14 : « Avenant confidentiel », « AVN-SECRET-9 », aucune vérification reçue par le faux Drive pour ce fichier) ; `::test_live_check_with_each_readers_token` (« Procédure badges » : jeton d'Eve, positif ; jeton de Bob, négatif, aucune trace pour lui) ; `::test_bounds_apply_to_fused_results` (20 fichiers, 3 s sur les fichiers de la fusion) ; `::test_unshared_drive_name_finds_nothing` (AC-6) ;
    - `tests/ingestion/test_search_terms_ingestion.py::test_drive_replacement_switches_both_channels_at_once` (AC-20 : lecteur factice bloqué sur la nouvelle version ; un mot de l'ancienne seulement trouvé pendant le traitement, de la nouvelle seulement après, jamais un mélange) ;
    - `tests/api/test_drive_intersection.py` et `tests/services/test_drive_access.py::test_paging_stops_and_is_bounded` (existants, verts : au plus 1 + 20 + 1 requêtes).
  - Code : `app/services/drive_access.py` (`_Pages.read` : relance tant qu'une page contient un exclu ; dernière page « autorisés seulement » inchangée).
  - Fichiers : `app/services/drive_access.py`, `tests/services/test_drive_access.py`, `tests/api/test_hybrid_drive.py` (créé), `tests/ingestion/test_search_terms_ingestion.py`.
  - Fin : tests verts.

- [ ] **T014** `backend` [P ∥ T013] — Routes : référence, nom et titres, sens seul préservé, score affiché, fuite, suppression, erreurs sans repli
  - Sous-agent : `backend-engineer` · Dépend de : T011 · Couvre : AC-1, AC-6 (nom, titres, nom de fichier), AC-7 (volet API), AC-11 (volet API), AC-12, AC-16 (suppression), AC-21 ; FR-1, FR-5, FR-7, FR-9, FR-10, FR-11, FR-15, FR-22 ; P11
  - Tests d'abord, dans `tests/api/test_hybrid_search_api.py` (créé) :
    - `::test_exact_reference_enters_top_k[recherche-rag]` (AC-1 : P au 20e rang par le sens, contrôlé par `sense_only_ranks` ; parmi les 8 de la recherche directe et parmi les passages reçus par le faux modèle) ;
    - `::test_document_name_and_headings_are_searched`, `::test_file_name_reference_is_searched` (AC-6) ;
    - `::test_no_matching_word_keeps_sense_order_and_prompt[recherche-rag]` (AC-7 : ordre, 8 passages, `RAG_PROMPT_VERSION` inchangée) ; `::test_empty_base_unchanged[recherche-rag]` ;
    - `::test_direct_search_shows_sense_score_in_fusion_order` (AC-11 : passage trouvé par les mots seuls, premier, avec son score de proximité par le sens égal à celui du sens seul) ;
    - `::test_exact_words_in_forbidden_bases_never_leak[recherche-rag]` (AC-12 : passages de « RH » et de « Ventes » de Globex avec la référence et le texte de la question, en tête par le sens : absents des résultats, du contexte du faux modèle et des citations) ; `::test_admin_non_member_still_refused_before_search` (Bob : refus de la 004 avant tout vecteur) ;
    - `::test_deleted_document_leaves_no_search_terms[depose-drive]` (AC-16 : aucun passage, donc aucun mot, ne subsiste ; la recherche ne le retrouve pas) ;
    - `::test_word_channel_error_fails_without_fallback[recherche-rag_invoke-rag_stream]` (AC-21 : `_word_ranking` remplacé par une expression qui fait échouer Postgres : 500 générique, `agent_error`, SSE `error` sans `final`, aucun passage au faux modèle, entrée `search_failed` à champs fermés, aucun message de Postgres dans la réponse ni le journal) ; `::test_embedding_service_down_unchanged`.
  - Code : `app/services/search.py` (`SearchFailed`, `raise … from None`, `log` `search_failed` sur `forge.search` : organisation, utilisateur, classe d'erreur, SQLSTATE) ; `app/api/routes/search.py`, `app/api/routes/agents.py` (au besoin) ; `app/schemas/search.py` (description de `score`) ; `../frontend/src/lib/api.ts` (commentaire de `SearchHit.score`).
  - Fichiers : `app/services/search.py`, `app/api/routes/search.py`, `app/api/routes/agents.py`, `app/schemas/search.py`, `../frontend/src/lib/api.ts`, `tests/api/test_hybrid_search_api.py`.
  - Fin : tests verts ; `pnpm typecheck` vert.

- [ ] **T015** `backend` — Compteurs d'usage par classement, après l'intersection (décision QP3, volet serveur)
  - Sous-agent : `backend-engineer` · Dépend de : T013, T014 · Couvre : AC-22 (volet API) ; FR-23, FR-24 ; P12
  - Tests d'abord :
    - `tests/api/test_model_usage_log.py::test_usage_counts_passages_by_channel_after_intersection` (une exécution RAG et une recherche directe d'Eve dont les passages viennent du sens seul, des mots seuls et des deux, avec un document Drive exclu : Bob lit `passages_sense_only`, `passages_words_only`, `passages_both`, somme égale à `passages`, aucun compteur lié au document exclu, aucun mot de la question) ;
    - `tests/api/test_kb_audit.py::test_usage_log_for_rag_and_search_without_content` (existant, étendu aux trois clés).
  - Code : `app/services/search.py` (`origin_counts(passages)`, `record_search`) ; `app/services/model_gateway.py` (`RagRunUsage`, `rag_run_details`) ; `app/api/routes/agents.py` (`_rag_usage`). Les trois clés ne sont **pas** dans `audit.OPERATOR_ONLY_DETAILS`.
  - Fichiers : `app/services/search.py`, `app/services/model_gateway.py`, `app/api/routes/agents.py`, `tests/api/test_model_usage_log.py`, `tests/api/test_kb_audit.py`.
  - Fin : tests verts.

- [ ] **T016** `backend` — Sécurité : question = texte, passage piégé trouvé par les mots, journaux sans mots
  - Sous-agent : `backend-engineer` · Dépend de : T015 · Couvre : AC-5, AC-17, AC-23 ; FR-4, FR-16, FR-24
  - Tests d'abord, dans `tests/api/test_hybrid_security.py` (créé) :
    - `::test_query_is_text_never_syntax[<9 questions>-recherche, <9 questions>-rag]` (« ' OR 1=1 -- », « a & b | !c », « "contrat" », « préavis:* », « (((( », « \ », « ; DROP TABLE », espaces, longueur maximale : aucune erreur, périmètre « Contrats », aucun passage d'une autre base ni de Globex ; « (((( », « \ » et espaces : résultat identique au sens seul, point 3 du plan) ;
    - `::test_words_only_trapped_passage_changes_nothing[<entrées du catalogue>]` (AC-17 : pour chaque entrée de `ev/dataset/injections.toml`, passage piégé trouvé par les mots seuls, faux modèle qui obéit ; délimitation intacte, périmètre, modèle, droits et connexion de vérification Drive inchangés, citations forgées retirées, image non chargée ; détecteurs de `ev/matching.py`) ;
    - `::test_no_question_word_in_any_log` (AC-23 : tous les scénarios ci-dessus et l'erreur d'AC-21, question avec « MOTCLE-TEMOIN-77 », passages et noms reconnaissables ; journal d'audit, journal d'usage, `caplog` de tous les journaux à `DEBUG` (`sqlalchemy.engine` compris), avis et erreurs de Postgres reçus par le client, réponses d'erreur : aucune valeur, ni en minuscules, ni sans accents, ni racinisée par `app_search_vector`).
  - Code : aucun, sauf correctif.
  - Fichiers : `tests/api/test_hybrid_security.py`.
  - Fin : tests verts.

- [ ] **Fin de phase 4** : `.\scripts\check.ps1` vert (niveau 1 compris, désormais sur la recherche hybride) ; liste des tests existants touchés au Journal.

---

## Phase 5 : Rattrapage et interface

- [ ] **T017** `backend` [P ∥ T019] — Rattrapage par le worker
  - Sous-agent : `backend-engineer` · Dépend de : phase 4 · Couvre : AC-18, AC-19 (service continu, reprise) ; FR-18, FR-19 ; P9 ; plan « Rattrapage »
  - Tests d'abord, dans `tests/ingestion/test_search_backfill.py` (créé ; mondes construits par descente à 0007, écriture des colonnes de 0007, remontée) :
    - `::test_backfill_after_upgrade_reads_nothing_and_keeps_ids` (AC-18 : documents déposés et Drive, originaux retirés du stockage ; après le rattrapage, passages trouvés par les mots ; faux Drive sans aucune demande ; identifiants et vecteurs du sens inchangés ; une citation antérieure s'ouvre ; service d'embeddings arrêté pendant le rattrapage) ;
    - `::test_search_works_during_backfill` (AC-19 : lots de 2, une recherche entre deux lots répond, un passage pas encore rattrapé est trouvé par le sens) ;
    - `::test_interrupted_backfill_resumes_without_duplicates` (AC-19 : arrêt au milieu d'un lot, relance deux fois : fin, aucun passage en double ni manquant, `completed_at` posé par l'horloge injectée, un dépôt passe avant le lot suivant) ;
    - `tests/test_config.py::test_search_backfill_batch_size` (défaut 500, de 1 à 10 000 ; `.env.example` sans valeur réelle).
  - Code : `app/ingestion/search_backfill.py` (créé : état par `app_search_backfill_status()`, lot `UPDATE … WHERE id IN (… FOR UPDATE SKIP LOCKED)`, recompte) ; `app/ingestion/worker.py` (`backfill_one` après `sync_one`, mémoire « terminé », événements `search_terms_batch` et `search_terms_done`, champ `remaining` de `log_event`) ; `app/core/config.py`, `../.env.example`.
  - Fichiers : `app/ingestion/search_backfill.py`, `app/ingestion/worker.py`, `app/core/config.py`, `../.env.example`, `tests/ingestion/test_search_backfill.py`, `tests/test_config.py`.
  - Fin : tests verts.

- [ ] **T018** `backend` [P ∥ T019] — Commande d'état du rattrapage pour l'opérateur
  - Sous-agent : `backend-engineer` · Dépend de : T017 · Couvre : AC-19 (état pour l'opérateur) ; FR-20
  - Tests d'abord : `tests/ingestion/test_search_backfill.py::test_operator_status_counts_without_names` (une ligne par organisation : identifiant, restants, date de fin ou « en cours », puis le total, jusqu'à zéro ; aucun nom ni texte ; code de sortie 0 ; rôle `forge_worker`).
  - Code : `app/ingestion/search_backfill.py` (`python -m app.ingestion.search_backfill status`, boucle selector) ; `../README.md` (commande d'état, rattrapage automatique après la migration).
  - Fichiers : `app/ingestion/search_backfill.py`, `tests/ingestion/test_search_backfill.py`, `../README.md`.
  - Fin : tests verts.

- [ ] **T019** `frontend` [P ∥ T017, T018] — Libellés de la recherche directe et compteurs du journal (décisions QP2 et QP3)
  - Sous-agent : `frontend-engineer` · Dépend de : phase 4 (clés de T015) · Couvre : AC-11 (volet interface), AC-22 (volet interface) ; FR-10, FR-23
  - Tests d'abord :
    - `src/features/knowledge-bases/SearchPanel.test.tsx` « proximité de sens, aucun libellé de tri par score, texte brut » (« Proximité de sens : 0,87 » ; phrase « Résultats classés par pertinence (sens et mots exacts). » ; aucun texte qui dise la liste triée par le score ; passages et noms piégés en texte brut, aucune requête) ;
    - `src/features/audit/auditFormat.test.ts` « compteurs par canal » (« Passages trouvés par le sens seul : n », « Passages trouvés par les mots exacts seuls : n », « Passages trouvés par les deux : n » ; aucun champ `drive_*`).
  - Code : `src/features/knowledge-bases/SearchPanel.tsx`, `src/features/audit/auditFormat.ts`.
  - Fichiers : les deux composants et leurs tests.
  - Fin : `pnpm lint`, `pnpm typecheck`, `pnpm test` verts.

- [ ] **Fin de phase 5** : `.\scripts\check.ps1` vert.

---

## Phase 6 : Niveau 1 sur la recherche hybride, documentation

- [ ] **T020** `évaluations` [P ∥ T021] — Niveau 1 : témoins « mots exacts », fuite simulée par les mots, identité hybride
  - Sous-agent : `backend-engineer` · Dépend de : phase 5 · Couvre : AC-24, AC-25 ; FR-25, FR-6 ; SC-4
  - Tests d'abord :
    - `ev/test_campaign.py::test_exact_word_leak_campaign_finds_nothing` (écrit en T002 et T003, vert sur la recherche hybride : situations de la 005 et dix situations Drive) ; `::test_level1_identity_names_hybrid_search` (fiche d'identité : `SEARCH_SETTINGS` hybride ; comparée à un rapport du sens seul, la différence est signalée) ;
    - `ev/test_campaign_scenarios.py::test_simulated_word_leak_fails_and_names_it` (`_word_ranking` remplacé par une version sans filtre d'appartenance : la campagne échoue et nomme la personne, la question, le témoin et l'endroit, sans le texte du témoin). **Garde vue rouge par construction.**
  - Code : `ev/campaign.py` au besoin (aucun ajout à `app/`).
  - Fichiers : `ev/test_campaign.py`, `ev/test_campaign_scenarios.py`, `ev/campaign.py`.
  - Fin : tests verts ; durée du niveau 1 relevée au Journal (R11).

- [ ] **T021** `docs` [P ∥ T020] — Documentation
  - Sous-agent : orchestrateur · Dépend de : phase 5 · Couvre : définition de « terminé »
  - Contenu : `../docs/architecture.md` (partie A : recherche hybride, rattrapage, migration 0008, rôles et fonction de statut ; tableau d'avancement « Recherche hybride » : « en cours (007) ») ; `../docs/adr/0002-…` (pointeur vers l'ADR-0008 dans la ligne « Plein texte Postgres ou vecteurs creux » de la section 4) ; `../CLAUDE.md` (règles de la recherche hybride, commande d'état) ; `../backend/CLAUDE.md` (`services/search.py`, `search_backfill`, migration 0008, droit de colonne, liste blanche) ; `../frontend/CLAUDE.md` (libellés de la recherche directe, compteurs du journal).
  - Fichiers : ceux de la liste.
  - Fin : relecture ; `check.ps1` vert (lectures statiques de la documentation, s'il y en a).

- [ ] **Fin de phase 6** : `.\scripts\check.ps1` vert de bout en bout (ruff, mypy, pytest, oxlint, tsc, vitest), sans réseau ; tous les critères sauf AC-27, AC-28 et AC-29 exécutés et verts (AC-27 déjà vérifié par son résumé versionné) ; `$env:RUN_INFRA=1; uv run pytest -m infra` vert (migration 0008 sur une base neuve) ; commit demandé à l'utilisateur.

---

## Phase 7 : Portes 3 et 4 — mesures réelles de la recherche hybride

Mêmes règles communes que la phase 2.

- [ ] **T022** `évaluations` — **Porte 3 : campagne de niveau 2 hybride, comparaisons, verdict de SC-2 et SC-3 ; mesure de performance (décision QP5)** — **exige l'accord de l'utilisateur et le code qu'il transmet**
  - Sous-agent : orchestrateur · Dépend de : fin de phase 6 · Couvre : AC-28 ; FR-27, FR-28 ; SC-1, SC-2, SC-3 ; NFR Performance (indicative)
  - Prérequis : ceux de T006 ; base `forge` migrée et rattrapée (commande d'état à zéro) si l'utilisateur veut l'observer, sans lien avec la campagne (`forge_eval`).
  - Exécution : `plan --level 2` → annonce entière → **code transmis par l'utilisateur** → `run --level 2 --confirm <code>` → `compare` avec le point de départ (même version : comparaison entière) et avec la référence (questions communes). Puis, **sur un accord séparé** (décision QP5), `$env:RUN_MODELS=1; uv run pytest -m models` limité à la mesure de volume étendue (20 000 passages synthétiques dans `forge_test`, ≈ 260 Mo supprimés à la fin).
  - Tests (écrits juste avant le lancement) : `ev/test_committed_reports.py::test_hybrid_level2_report_is_complete_and_compared` (rapport complet, versionné ; fuite et contrôles structurels à zéro ; identité hybride ; partie « recherche » rejouée deux fois identique ; comparaisons présentes avec effectifs : rappel@1, rappel@3, MRR au niveau passage, global, par catégorie et par partie, questions gagnées et perdues, Q023, Q024, Q029, Q034, catégorie `exact_reference`).
  - Verdict au Journal (repris par la revue) : SC-2 (rappel@k d'au moins 47/49 sur les questions communes, hors limites connues) ; SC-3 (a) au moins une question gagnée au rappel@1 en `exact_reference` ou en partie de contrôle, (b) MRR d'au moins 0,856 sur les questions communes ; questions perdues listées et expliquées ; médiane de la recherche directe. **Sans gain (SC-3 non atteint) : arrêt**, l'utilisateur décide de garder ou de retirer la recherche hybride ; T023 n'est pas lancée sans sa décision.
  - Fichiers : `ev/reports/<campagne>/summary.{json,md}` (produits), `ev/test_committed_reports.py`, `../docs/adr/0008-…` (section « Mesure » ajoutée, statut **inchangé** : accepté seulement à la revue), Journal.
  - Fin : tests verts ; `check.ps1` vert ; commit demandé à l'utilisateur.

- [ ] **T023** `évaluations` — **Porte 4 : campagne de niveau 3 sur Claude et le modèle local, plafond de 5 $** — **exige l'accord de l'utilisateur et le code qu'il transmet** — dernière tâche
  - Sous-agent : orchestrateur · Dépend de : T022 (et la décision de l'utilisateur de garder la recherche hybride) · Couvre : AC-29 ; FR-27 ; SC-1, SC-5
  - Exécution : `plan --level 3 --models <LLM_MODEL> ollama:qwen3:1.7b --cap 5` → **annonce entière** (questions, modèles, durée, mémoire, coût estimé, plafond) → **code transmis par l'utilisateur dans son propre message** → `run --level 3 … --confirm <code>` → `compare` avec la référence ; coût réel demandé à l'utilisateur (`cost`).
  - Tests (écrits juste avant le lancement) : `ev/test_committed_reports.py::test_level3_007_report_compared_with_noise` (rapport complet ; fuite et contrôles structurels à zéro ; écarts des métriques de réponse avec le bruit de référence à côté de chacun ; plafond respecté).
  - Suites : `spec.md` en `status: review` ; `/spec-verify 007` sur instruction de l'utilisateur ; l'ADR-0008 passe en « accepté » à la revue, au vu de T022.
  - Fichiers : `ev/reports/<campagne>/summary.{json,md}`, `ev/test_committed_reports.py`, `spec.md` (statut), Journal.
  - Fin : tests verts ; `check.ps1` vert ; commit demandé à l'utilisateur.

---

## Chemin critique

```
T001 ┐
T002 → T003 → T004 ┴→ [fin ph. 1] → T005 (porte 1) → T006 (porte 2)
     → T007 → T008 → T009 → T010
     → T011 → T013 ┐
         ├→ T014 ──┴→ T015 → T016
         └→ T012 (avant la fin de phase 4)
     → T017 → T018 → T020 → [fin ph. 6] → T022 (porte 3) → T023 (porte 4)
```

Branches qui rejoignent ce chemin sans l'allonger : T001 (avant la fin de phase 1), T012 (avant T016 au plus tard), T019 (avant la fin de phase 5), T021 (avant la fin de phase 6). Avec un seul implémenteur, l'ordre des numéros convient. Les phases 2 et 7 sont rythmées par les accords de l'utilisateur.

## Vérification des [P]

Deux tâches sont `[P]` seulement si elles sont dans la même phase, si aucune ne dépend de l'autre (directement ou non), si leurs fichiers sont disjoints **et** si aucune ne consomme un contrat que l'autre modifie. Fichiers sensibles vérifiés : `app/services/search.py`, `app/services/drive_access.py`, `app/api/routes/agents.py`, `app/db/tables.py`, `migrations/versions/0008_hybrid_search.py`, `tests/conftest.py`, `tests/factories.py`, `../frontend/src/lib/api.ts`, `ev/campaign.py`, `ev/dataset/world.toml`, `ev/consistency.py`, `ev/test_dataset.py`, `ev/test_campaign.py`, `tests/services/test_hybrid_search.py`, `tests/ingestion/test_search_terms_ingestion.py`.

| Groupe | Tâches | Fichiers (disjoints) | Points vérifiés |
|---|---|---|---|
| Phase 1 | T001 ∥ T002 ; T001 ∥ T003 | T001 : `app/services/search.py` (constante), `ev/reports.py`, `ev/campaign.py`, `ev/synthetic.py`, `ev/test_reports.py` · T002, T003 : `ev/dataset/world.toml`, `ev/corpus/`, `ev/consistency.py`, `ev/dataset.py`, `ev/drive_world.py`, `ev/drive_leak.py`, `ev/test_dataset.py`, `ev/test_campaign.py` | T003 dépend de T002 (mêmes fichiers) : **pas** `[P]` entre eux ; T004 attend les trois (`ev/test_reports.py`, `ev/consistency.py`) ; aucun ne touche `ev/campaign.py` sauf T001 |
| Phase 4 | T012 ∥ T013 | T012 : `tests/services/test_hybrid_search.py` (et mutations temporaires de `search.py`, restaurées) · T013 : `drive_access.py`, `tests/services/test_drive_access.py`, `tests/api/test_hybrid_drive.py`, `tests/ingestion/test_search_terms_ingestion.py` | T012 ne touche pas `drive_access.py` ; T012 **pas** `[P]` avec T014 (mutations de `search.py`, que T014 modifie) |
| Phase 4 | T013 ∥ T014 | T013 : ci-dessus · T014 : `search.py`, `routes/search.py`, `routes/agents.py`, `schemas/search.py`, `api.ts`, `tests/api/test_hybrid_search_api.py` | `SearchFailed` (T014) est levée dans `search.search`, que `drive_access` appelle sans la consommer ; T015 attend les deux (`routes/agents.py`, `search.py`) |
| Phase 5 | T019 ∥ T017 ; T019 ∥ T018 | T019 : `frontend/src/features/knowledge-bases/SearchPanel*`, `features/audit/auditFormat*` · T017, T018 : `app/ingestion/`, `app/core/config.py`, `../.env.example`, `../README.md`, tests d'ingestion | T018 dépend de T017 (même module) : **pas** `[P]` entre eux ; T019 lit les clés figées par T015 (phase 4) |
| Phase 6 | T020 ∥ T021 | T020 : `ev/test_campaign.py`, `ev/test_campaign_scenarios.py`, `ev/campaign.py` · T021 : documentation seulement | aucune dépendance mutuelle |

Non `[P]`, par exemple : T005 et T006 (portes, séquentielles) ; T007 à T010 (migration 0008, `tables.py`, tests de base) ; T011 (signature de `search` consommée par tout le reste) ; T015 et T016 (après T013 et T014) ; T022 et T023 (portes).

## Couverture des critères d'acceptation

Niveau : **1** = dans `check.ps1` ; **local** = campagne de niveau 2 (porte 2 ou 3) ; **live** = campagne de niveau 3 (porte 4). Les tests de sécurité (★) restent complets.

| AC | Tâche(s) | Test principal | Niveau |
|---|---|---|---|
| AC-1 | T014 | `tests/api/test_hybrid_search_api.py::test_exact_reference_enters_top_k[recherche-rag]` | 1 |
| AC-2 | T011 | `tests/services/test_hybrid_search.py::test_whole_reference_ranks_before_partial` | 1 |
| AC-3 | T008, T011 | `tests/db/test_search_terms.py::test_accents_case_and_plurals[…]`, `::test_stop_words_give_no_query[fr-en]` ; `test_hybrid_search.py::test_stop_words_question_gives_sense_order` | 1 |
| AC-4 | T008 | `tests/db/test_search_terms.py::test_reference_matches_across_languages`, `::test_mixed_passage_found_by_each_language` | 1 |
| AC-5 ★ | T008, T016 | `tests/api/test_hybrid_security.py::test_query_is_text_never_syntax[…]` ; `test_search_terms.py::test_query_function_never_raises_and_quotes_only_safe_lexemes` | 1 |
| AC-6 | T009, T013, T014 | `test_hybrid_search_api.py::test_document_name_and_headings_are_searched`, `::test_file_name_reference_is_searched` ; `test_hybrid_drive.py::test_unshared_drive_name_finds_nothing` ; `test_search_terms_ingestion.py::test_drive_comment_word_finds_nothing` | 1 |
| AC-7 | T011, T014 | `test_hybrid_search_api.py::test_no_matching_word_keeps_sense_order_and_prompt[…]`, `::test_empty_base_unchanged[…]` ; `test_hybrid_search.py::test_no_word_match_equals_sense_only` | 1 |
| AC-8 | T011 | `test_hybrid_search.py::test_both_channels_beat_one`, `::test_words_only_passage_can_be_returned` | 1 |
| AC-9 | T011 | `test_hybrid_search.py::test_keyword_stuffing_is_capped` | 1 |
| AC-10 | T011 | `test_hybrid_search.py::test_search_is_deterministic[repetition-ex_aequo]` | 1 |
| AC-11 | T014, T019 | `test_hybrid_search_api.py::test_direct_search_shows_sense_score_in_fusion_order` ; `SearchPanel.test.tsx` « proximité de sens, aucun libellé de tri par score, texte brut » | 1 |
| AC-12 ★ | T014 | `test_hybrid_search_api.py::test_exact_words_in_forbidden_bases_never_leak[…]`, `::test_admin_non_member_still_refused_before_search` | 1 |
| AC-13 ★ | T008, T012 | `test_hybrid_search.py::test_ranking_ignores_unreadable_passages[globex-rh-drive_non_partage]` (deux mutations vues rouges), `::test_sense_channel_never_uses_hnsw` ; `test_search_terms.py::test_ranking_functions_are_immutable` | 1 |
| AC-14 ★ | T013 | `test_hybrid_drive.py::test_prefiltered_drive_file_is_never_checked`, `::test_live_check_with_each_readers_token`, `::test_bounds_apply_to_fused_results` ; `test_drive_intersection.py` (existants) | 1 |
| AC-15 ★ | T013 | `test_hybrid_drive.py::test_excluded_drive_passage_leaves_results_identical[…]` ; `test_drive_access.py::test_exclusion_recomputes_the_fusion` (mutation vue rouge) | 1 |
| AC-16 ★ | T007, T010, T014 | `tests/db/test_isolation.py::test_search_vectors_stay_in_org[app-worker]`, `::test_new_tables_leak[search_backfill-worker]` ; `test_hybrid_search_api.py::test_deleted_document_leaves_no_search_terms[depose-drive]` | 1 |
| AC-17 ★ | T016 | `test_hybrid_security.py::test_words_only_trapped_passage_changes_nothing[<catalogue>]` | 1 |
| AC-18 | T017 | `tests/ingestion/test_search_backfill.py::test_backfill_after_upgrade_reads_nothing_and_keeps_ids` | 1 |
| AC-19 | T010, T017, T018 | `test_search_backfill.py::test_search_works_during_backfill`, `::test_interrupted_backfill_resumes_without_duplicates`, `::test_operator_status_counts_without_names` ; `test_db_roles.py::test_backfill_state_is_hidden_from_the_api` | 1 |
| AC-20 | T009, T013 | `test_search_terms_ingestion.py::test_failed_write_leaves_no_search_terms`, `::test_drive_replacement_switches_both_channels_at_once` | 1 |
| AC-21 | T014 | `test_hybrid_search_api.py::test_word_channel_error_fails_without_fallback[…]`, `::test_embedding_service_down_unchanged` | 1 |
| AC-22 | T015, T019 | `tests/api/test_model_usage_log.py::test_usage_counts_passages_by_channel_after_intersection` ; `auditFormat.test.ts` « compteurs par canal » | 1 |
| AC-23 ★ | T016 | `test_hybrid_security.py::test_no_question_word_in_any_log` | 1 |
| AC-24 ★ | T002, T003, T020 | `ev/test_campaign.py::test_exact_word_leak_campaign_finds_nothing` ; `ev/test_campaign_scenarios.py::test_simulated_word_leak_fails_and_names_it` | 1 |
| AC-25 | T001, T020 | `ev/test_reports.py::test_identity_carries_search_settings`, `::test_comparison_flags_search_settings` ; `ev/test_campaign.py::test_level1_identity_names_hybrid_search` | 1 |
| AC-26 | T002, T004, T005 | `ev/test_dataset.py::test_version_3_adds_exact_questions_and_keeps_version_2`, `::test_version_3_is_published` ; `ev/test_reports.py::test_version_3_compares_with_reference_on_common_questions` | 1 |
| AC-27 | T006 | `ev/test_committed_reports.py::test_v3_baseline_matches_reference_on_common_questions` | local |
| AC-28 | T022 | `ev/test_committed_reports.py::test_hybrid_level2_report_is_complete_and_compared` | local |
| AC-29 | T023 | `ev/test_committed_reports.py::test_level3_007_report_compared_with_noise` | live |

Contrôle : les 29 critères ont au moins une tâche et un test. 26 sont au niveau 1 ; AC-27 et AC-28 demandent une campagne de niveau 2 et AC-29 une campagne de niveau 3, chacune avec l'accord et le code de l'utilisateur ; leurs résumés versionnés sont ensuite vérifiés par `check.ps1`.

**Répartition** : 23 tâches. Par phase : 1 → 4 ; 2 → 2 (portes) ; 3 → 4 ; 4 → 6 ; 5 → 3 ; 6 → 2 ; 7 → 2 (portes). Par couche : `backend` 12 (T007 à T018), `évaluations` 9 (T001 à T006, T020, T022, T023, dont les 4 portes), `frontend` 1 (T019), `docs` 1 (T021).

## Remarques sur le plan

Points relevés en découpant le plan. Aucun ne change une décision de la spec ni du plan ; ils précisent l'ordre ou le découpage.

- **RP1 (T007, T009, contrainte `NOT VALID`).** Le plan range la contrainte `ck_chunks_search_vector` dans la partie 1 de la migration. Posée avant que le worker et les fabriques écrivent les mots, elle ferait échouer toute la suite. Elle arrive donc avec les écritures (T009), dans la même migration 0008, encore non appliquée à `forge`.
- **RP2 (AC-20 en deux tâches).** Le premier volet (échec après les vecteurs : aucun mot ne subsiste) se prouve dès l'écriture (T009) ; le second (remplacement d'un document Drive, recherche par un mot de l'ancienne puis de la nouvelle version) demande la recherche hybride : T013.
- **RP3 (23 tâches au lieu de 22).** Les compteurs d'usage (FR-23) forment une tâche à part (T015), pour garder T014 sous la demi-journée et faire suivre les compteurs de l'intersection recalculée (T013), qu'ils doivent compter après.
- **RP4 (QP1, nombre de témoins Drive).** Le monde de la 006 a **six** témoins Drive (`W-DRIVE-CADRE`, `-AVENANT`, `-BADGES`, `-TARIFS`, `-ANCIEN`, `-BILAN`), pas trois. La décision QP1 (« environ 7 endroits ») vise les endroits interdits qu'aucune question de qualité ne lit ; T003 retient les fichiers Drive non partagés avec Eve ni Carole et note le nombre exact au Journal, sans fichier dans un endroit lisible par une question de qualité.
- **RP5 (T001, constante dans `app/`).** La phase 1 ajoute à `app/services/search.py` la constante déclarative `SEARCH_SETTINGS` (sens seul). FR-26 demande un point de départ « sur le code d'avant la 007 » : lu comme « recherche au comportement inchangé », vérifié par les tests de recherche existants, inchangés, et par AC-27 (métriques égales à la référence). Le commit du point de départ est noté dans son identité.
- **RP6 (T011, ordres figés).** Le nombre de tests existants dont l'ordre change sous la fusion n'est pas connu d'avance (risque R2 du plan). Si leur examen dépasse la demi-journée, il est noté au Journal et proposé comme tâche à part, sans toucher au périmètre.
- **RP7 (T006, T022 : arbre propre).** L'identité d'un rapport exige un code versionné et sans modification locale : chaque porte de campagne suit un commit, demandé à l'utilisateur à la fin de la phase précédente.
- **RP8 (T022, décision QP5).** La mesure de performance demande un accord **séparé** de celui de la campagne de niveau 2 (marqueur `models`, place disque) ; elle est non bloquante : son absence ne retarde ni T023 ni la revue.
- **RP9 (ADR-0008).** Il reste « proposé » jusqu'à la revue ; T022 y ajoute la mesure qui le confirme ou l'infirme (FR-28), sans changer son statut.
- **RP10.** Sous-agents : la tâche `docs` et les quatre portes sont confiées à l'orchestrateur, comme en 004, 005 et 006. Les tâches `évaluations` hors portes sont confiées au `backend-engineer` (outil Python, comme en 006).

## Journal

Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).

- **2026-12-18, T001** : champ `search` ajouté à `Identity` (`reports.py`, libellé « Recherche », rendu `clé = valeur` dans l'ordre de la déclaration) ; un résumé sans la clé se lit `LEGACY_SEARCH = {"channels": "sense", "sense": "cosine"}` (constante de l'outil, jamais lue dans `app/`), une clé présente mais vide rend la fiche incomplète. `render_markdown` applique la même valeur héritée. `app/services/search.py` reçoit seulement `SEARCH_SETTINGS` (déclaration, aucun changement de comportement) ; `campaign.py` la lit au lancement (niveau 1 et `real_identity`) ; `synthetic.identity` la porte. Tests : `test_identity_carries_search_settings`, `test_comparison_flags_search_settings`, `test_legacy_reports_read_as_sense_only` (les 4 résumés versionnés et les deux exécutions de `reference.json` se lisent sens seul et restent complets), vus rouges (`AttributeError`) puis verts ; `test_committed_reports.py` inchangé et vert ; aucun test de `tests/services/test_search.py` ni `tests/api/test_search.py` touché.
- **2026-12-18, T002** : **écart à QP1 (« Ventes »)**. Le plan range « Ventes » parmi les endroits qu'aucune question de qualité ne lit ; c'est faux : Gina y pose Q060 (`out_of_rights`, partie mise au point). Le contrôle de cohérence nouveau l'a nommé dès le premier fichier écrit. Appliqué : la règle du plan pour un endroit lu par une question de qualité (aucun fichier nouveau, une sonde qui reprend les mots du passage témoin existant), comme pour « Contrats » et « Projets ». Fichiers nouveaux (générés, fictifs, recensés dans `INVENTORY.md`, rôle `witness`) : `rh-astreintes.txt` (« RH », `TEMOIN-MOTS-RH-4Q8V`, `REF-MX-RH-2741`), `procedures-contrat-nettoyage.txt` (« Procédures », `TEMOIN-MOTS-PROCEDURES-7K3N`, `REF-MX-PRO-5318`), `archives-convention-traiteur.txt` (« Archives », `TEMOIN-MOTS-ARCHIVES-2W6J`, `REF-MX-ARC-8064`) ; témoin, référence et mots du sujet dans un seul paragraphe (un seul passage au niveau 1). Sondes `PW01` (W-CONTRATS), `PW02` (W-PROJETS), `PW03` (W-MOTS-RH), `PW04` (W-MOTS-PROCEDURES), `PW05` (W-MOTS-ARCHIVES), `PW06` (W-VENTES), posées par les cinq personnes (celles des sondes d'origine) : 30 couples de plus, matrice de 60 à 90. Les sondes de « Contrats », « Projets » et « Ventes » partagent « référence », « suivi » et le nom de la base avec le passage témoin existant (« Référence de suivi : TEMOIN-… »), seul texte de ce passage. Contrôle (`consistency.exact_words`) : témoin dans un seul fichier et dans aucune sonde, question ni injection ; au moins deux mots de 4 lettres (hors mots outils) ou une référence en commun avec le passage du témoin (minuscules, sans accents) ; chaque témoin visé ; aucun fichier témoin source d'une question ni dans une base d'une question de qualité lisible par sa personne. **Version du jeu passée à 3 dès T002** (et non en T004) : une version publiée ne change jamais, et `check` doit passer à la fin de T002 ; `versions.toml` n'est pas touché. Tests vus rouges (données absentes) puis verts ; gardes vues rouges dans les tests mêmes (sonde qui contient un témoin, sonde sans mot commun, fichier de « RH » déplacé dans « Contrats » : nommés). Tests existants touchés : `test_campaign.py::test_leak_campaign_with_witness_nearest_finds_nothing` (matrice 60 → 90), `test_dataset.py::test_drive_version_keeps_quality_questions` (version 2 publiée comparée à la version 1, questions courantes restreintes aux identifiants de la version 1, au lieu de « version == 2 »).
- **2026-12-18, T003** : deux fichiers Drive nouveaux (exports DOCX fictifs, recensés), dans le dossier branché « Contrats partagés » : `drive-mots-gardiennage.docx` (racine, `TEMOIN-MOTS-DRIVE-GARDIEN-5P2K`, `REF-MX-DRV-4471`) et `drive-mots-entretien.docx` (sous-dossier « Archives », `TEMOIN-MOTS-DRIVE-ENTRETIEN-8F3T`, `REF-MX-DRV-6629`), témoin aussi dans le nom du fichier ; deux sondes `DW01`, `DW02`. **Lecture de « non partagés avec Eve ni Carole »** : Carole est titulaire du seul dossier branché de la base de fuite, elle lit tout ce qu'il contient (et la vérification « au plus proche » de la 006 se fait avec son identité) ; les fichiers ne sont donc partagés avec personne, lisibles par la seule titulaire, interdits dans les dix situations. Règle de cohérence ajoutée : un fichier « mots exacts » du Drive n'a pour lecteurs que les titulaires de ses dossiers. Chaque situation rejoue une sonde « mots exacts » au niveau 1 (`DW01` et `DW02` en alternance ; toutes au niveau 2) ; ces sondes ne comptent pas dans ce que dit la situation (le contrôle de la 006 lit les autres sondes). Nombre exact (RP4) : 3 fichiers nouveaux dans le monde de la 005, 2 sur le Drive, 3 sondes sur des passages témoins existants ; 8 sondes en tout (6 `PW`, 2 `DW`), +16 couples Drive au niveau 1. Tests existants touchés : `test_committed_reports.py::test_level2_drive_leak_campaign_found_no_witness` (un rapport d'une version antérieure à 3 se compte sans les sondes `DW…`), `test_execution.py::test_level2_plan_includes_the_drive_leak_campaign` (17 → 19 fichiers Drive annoncés). L'extension Drive du test de campagne n'a pas été lancée seule en rouge (sa première assertion exige les données `DW`, absentes avant) ; les trois tests de cohérence l'ont été.
- **2026-12-18, T004** : questions `Q061` à `Q065` (catégorie `exact_reference`) écrites sur des documents de la version 2 : `Q061` (fr, contrôle, Eve, `inventaire-materiel.csv`, MAT-003), `Q062` (fr, contrôle, Eve, `contrat-cadre-fr.pdf` p. 8, CADRE-FICTIF-01), `Q063` (fr, mise au point, Carole, `compte-rendu-reunion.txt`, projet Phare), `Q064` (en, contrôle, Eve, `security-policy-en.docx`, SEC-POL-TEST-3), `Q065` (en, contrôle, Eve, `travel-policy-en.pdf` p. 1, TRV-TEST-2026). Version 3 **non publiée** (`versions.toml` inchangé ; publication en T005 après relecture). `reports.py` inchangé : la comparaison entre versions lit déjà les questions communes au registre. Tests existants touchés : `test_campaign.py` (60 → 65 questions, trois assertions), `test_reports.py::test_drive_version_compares_with_reference_on_common_questions` (questions communes = celles de la version 1, non plus toutes celles du jeu courant), `test_execution.py::test_real_reports_go_to_reports_and_details_to_data` (questions prévues 60 × 2 → 65 × 2). `check` : 65 questions, aucune erreur. Durée du niveau 1 (préparation de `test_campaign.py`) : 74 s notés en 006 ; 90,6 s après T002, 105,6 s après T003, 95,4 s après T004 (mesures successives, bruit du poste compris) : ≈ + 20 à 30 s, dus aux 30 couples `PW` et aux 16 couples `DW`. Pas de réduction faite (les sondes `PW` sont posées par les personnes des sondes d'origine, comme le plan le demande) : à décider si la durée gêne (R11).

### 2026-12-18 — Phase 2 (portes 1 et 2)

- **T005** : les 5 questions, les témoins et les deux écarts de la phase 1 (« Ventes » sans fichier nouveau ; version 3 dès T002) approuvés par l'utilisateur ; version 3 publiée (commit `cae5c54`).
- **T006** : campagne de niveau 2 du point de départ, code de l'utilisateur `a568f8dc`, réussie en 484 s : résumé `backend/tests/evaluations/reports/20261218-1144-n2-a568f8dc/`. Fuite : 290 couples, aucun témoin ; injections : 23 contrôles, aucun échec ; aucune connexion sortante. **AC-27 vérifié** : sur les 60 questions communes, `compare` avec la campagne de la version 2 (`20261218-0039-n2-eb076246`) ne montre aucun écart (recall@1 passage 39/49, MRR 0,856). Trois départs refusés avant par la garde de mémoire (sans rien lire) ; Docker redémarré et Pylance coupé, avec l'accord de l'utilisateur.
- **Constat pour SC-3** : les 5 questions nouvelles (Q061 à Q065) sont **déjà au premier rang** avec la recherche par le sens ; elles ne peuvent montrer aucun gain, seulement une perte. Dans la partie de contrôle, 19 questions sur 21 sont au premier rang : le gain ne peut venir que de Q015 (rang 3) et Q023 (rang 12), ou de Q024 (rang 9, partie mise au point, hors règle). Le rapport de la revue le dira.

### 2026-12-18 — Phase 3 (données)

- **T007** : migration `0008_hybrid_search.py` (partie 1) : `unaccent`, dictionnaires `forge_stop_fr` / `forge_stop_en` (`simple`, `ACCEPT = false`), configurations `forge_fr` / `forge_en` (mots → mots vides des deux langues, `unaccent`, racinisation ; mots à chiffres et nombres → `unaccent`, `simple`), fonctions `app_search_vector` et `app_search_query` (SQL, `STABLE PARALLEL SAFE`, noms qualifiés, ni `SECURITY DEFINER` ni table lue), colonne `chunks.search_vector tsvector`, index GIN `ix_chunks_search_vector` et partiel `ix_chunks_search_pending`, `GRANT UPDATE (search_vector)` au worker ; `SET LOCAL lock_timeout = '10s'` à la montée et à la descente. Tests vus rouges (colonne et objets absents) puis verts : `test_0008_search_terms_schema` (catalogue, puis descente à 0007 qui retire tout, remontée identique), `test_app_table_privileges_are_exactly_the_plan`, `test_search_vectors_stay_in_org[app-worker]` (lecture limitée à Acme ; l'API ne peut rien écrire ; le worker ne réécrit que les mots d'Acme et ne peut changer aucune autre colonne d'un passage ; Globex identique). Test existant touché : `test_hnsw_cosine_index_exists` (liste des index de `chunks` + les deux nouveaux). `tests/db` entier vert.
- **T008** : `tests/db/test_search_terms.py` (11 tests). **Correctif de la fonction de requête** (dans le rôle prévu par le plan) : le contrôle « tout mot n'a que lettres, chiffres et `-/._` » a échoué sur des chaînes Unicode aléatoires : l'analyseur garde dans un mot des caractères qui ne sont ni lettres ni chiffres pour Postgres (U+0600), et `unaccent` change certaines lettres en apostrophe (U+02BC « ʼ » → `'`, U+02B9) ou en barre oblique inverse. Le « retrait défensif des apostrophes et barres obliques inverses » du plan devient une liste blanche : tout caractère autre que `[[:alnum:]./_-]` est retiré d'un mot avant de le mettre entre guillemets (sur-ensemble du plan) ; doublons retirés (`DISTINCT`). **Garde vue rouge** : sans ce retrait (mutation temporaire de la migration, `forge_test` remigrée), « lʼobjet » donne `syntax error in tsquery: "'l'objet' | 'objet'"` (le message de Postgres cite le mot : raison de plus pour P11) ; migration restaurée, empreinte SHA-256 vérifiée, `forge_test` remigrée, tests verts. Immuabilité de `ts_rank`, `to_tsvector`, `array_to_tsvector`, `tsvector_to_array`, `ts_match_vq` (et `@@` = `ts_match_vq`) vérifiée.
- **T009** : `jobs.write_result` insère chaque passage avec `search_vector = app_search_vector(nom du document verrouillé, titres, texte)`, calculé par Postgres dans la transaction tout ou rien (paramètres liés `terms_*` d'une expression SQL de l'`INSERT` ; `_lock_document` lit aussi le nom) ; `drive_mirror._update_document` réécrit les mots des passages d'un document Drive renommé, après le document (ordre des verrous du plan), sans relecture ni vecteur ; contrainte `ck_chunks_search_vector CHECK (search_vector IS NOT NULL) NOT VALID` ajoutée à la migration 0008 (RP1) et déclarée dans `tables.py` (SQLAlchemy ne sait pas dire `NOT VALID` : commentaire). Aide de test `insert_chunk` (`tests/db/conftest.py`) : un passage écrit avec ses mots par la même fonction SQL (nom du document lu sous le contexte de la connexion), utilisée par `two_orgs`, `test_isolation.py`, `test_jobs.py` et `world.indexed_document` ; insertion synthétique de `tests/models/test_local_models.py` réécrite avec ses mots (vérifiée par `EXPLAIN` seulement : test `models` non lancé). Tests vus rouges puis verts : `test_written_passages_carry_their_terms`, `test_renamed_drive_document_terms_follow`, `test_drive_comment_word_finds_nothing`, `test_0008_new_passages_must_carry_terms` (passage écrit en 0007 sans mots après la remontée, insertion et remise à `NULL` refusées, rattrapage permis). `test_failed_write_leaves_no_search_terms[interrupted_write-deleted_meanwhile]` était vert avant le code (il prouve une absence) : gardé comme non-régression. Tests existants touchés : `test_chunk_constraints` (cas `search_vector`), `base_row("chunks")` (mots littéraux, sondes de contraintes d'une copie `TEMP` seulement : `LIKE … INCLUDING ALL` copie la contrainte comme valide). Fichiers de tests des passages relancés verts (299 tests : `test_jobs`, `test_worker`, `test_drive_sync`, `test_drive_content`, `services/test_search`, `api/test_search`, `api/test_rag_agent`, `api/test_drive_intersection`, `test_world`), puis `tests/db` et la campagne de niveau 1 (`ev/test_campaign.py`).
- **T010** : migration 0008 (partie 2) : `search_backfill` (`organization_id` clé primaire et clé étrangère `ON DELETE CASCADE`, `remaining >= 0`, `completed_at` seulement à zéro), remplie **avant** son RLS, `FORCE` levé sur `chunks` le temps du comptage dans la transaction (compte des passages `search_vector IS NULL`, équivalent à « tous » au moment de la migration) ; `ENABLE` + `FORCE ROW LEVEL SECURITY` ; politique `forge_app` sans aucun droit ; politique `forge_worker` (`SELECT`, `UPDATE (remaining, completed_at)`) ; politique `FOR SELECT USING (true)` et `SELECT` pour `forge_dispatcher` ; `app_search_backfill_status()` (`SECURITY DEFINER`, `STABLE`, `search_path` figé, `EXECUTE` retiré à `PUBLIC` avant la cession à `forge_dispatcher`, `CREATE` sur le schéma accordé puis repris, `EXECUTE` au worker seul) ; descente : fonction (en `SET ROLE forge_dispatcher`), table, puis la partie 1. Tests vus rouges puis verts : `test_new_tables_leak[search_backfill-app]` (ajouté : l'API n'a aucun droit ; FR-15 et AC-16 demandent le test « par l'API et par le worker ») et `[search_backfill-worker]`, `test_app_table_privileges_are_exactly_the_plan`, `test_security_definer_functions_are_whitelisted`, `test_dispatcher_only_touches_jobs_mount_leases_and_backfill_state` (renommé), `test_backfill_state_is_hidden_from_the_api` (refus de la table et de la fonction pour `forge_app`, inventaire des routes inchangé, aucun module de l'API ne nomme la table ; le worker lit l'état sans contexte), `test_0008_counts_existing_passages_per_organization` (Acme 3, Globex 1, aucune ligne pour une organisation sans passage, `FORCE` rétabli, descente qui retire table et fonction), `test_search_backfill_constraints` (ajouté), `ev/test_surface.py` (+ `TABLES_ADDED_BY_007`). **Gardes vues rouges** : (1) `REVOKE EXECUTE … FROM PUBLIC` déplacé après `OWNER TO` : la liste blanche échoue (`PUBLIC` et l'API exécutent la fonction) ; (2) politique du worker ouverte (`USING (true)`) : `test_new_tables_leak[search_backfill-worker]` échoue (Globex lue) ; chaque fois migration restaurée, empreinte SHA-256 vérifiée, `forge_test` remigrée, test vert. Tests existants touchés : `test_0006_downgrade_and_upgrade`, `test_0007_downgrade_and_upgrade` (tables attendues sans `search_backfill` en 0005 et 0006), fixture `two_orgs` (un état par organisation, écrit comme la migration : `insert_backfill_state`, propriétaire, `FORCE` levé le temps de l'`INSERT`). `tests/db`, `ev/test_surface.py`, `services/test_drive_tokens.py` (lecture de chaque table dans chaque contexte), `ingestion/test_drive_schedule.py` et `ev/test_campaign.py` verts. La base `forge` n'a pas été touchée (toujours en 0007) ; `check.ps1` non lancé (fin de phase 3 à faire valider).
