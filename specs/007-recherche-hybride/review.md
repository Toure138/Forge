# Revue de la spec 007 — Recherche hybride

**Date** — 21 décembre 2026  
**Branche examinée** — `feat/007-recherche-hybride`, commit `52b1797`  
**Verdict** — **Clôture suspendue.** L'utilisateur a choisi de conserver la recherche hybride. Les seuils de rappel et de rang restent en échec. La campagne de niveau 3 est reportée à sa demande. La spec reste `in-progress`.

## Vérifications

| Vérification | Résultat |
|---|---|
| `check.ps1` complet sur le commit examiné | Code 0. 3 630 tests backend passés, 41 sautés, 507 tests frontend passés. Ruff, mypy, oxlint et tsc passent |
| Migration 0008 sur un projet Docker vierge | 7 tests `infra` passés lors de la phase 6. Le code de la migration est identique sur le commit examiné |
| Cohérence du jeu d'évaluation | Contrôle relancé pendant la revue. Version 3 publiée, 65 questions, aucune erreur |
| Point de départ v3 face à la référence | Comparaison recalculée pendant la revue. Les métriques de classement sont identiques sur les 60 questions communes, dont 49 comptées pour le rappel au niveau passage |
| Rapport hybride de niveau 2 | Comparaison recalculée pendant la revue. Les deux classements sont identiques sur les 65 questions et le rapport rattache la mesure au commit `12328e7` |
| Niveau 3 | Reporté à la demande de l'utilisateur. La mesure locale de 1,4 Gio libres était inférieure aux 3,5 Gio demandés par Qwen. La campagne et les appels payants n'ont pas démarré |

Les rapports de niveau 2 sont versionnés avec leurs résumés JSON et Markdown. Git ne suit aucun fichier de `data/`. [Point de départ v3](../../backend/tests/evaluations/reports/20261218-1144-n2-a568f8dc/summary.md) · [Rapport hybride](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md) · [Référence](../../backend/tests/evaluations/reports/reference.json)

## Critères d'acceptation

« Couvert » indique qu'un test, un rapport versionné ou une vérification de la revue établit le critère. Les seuils de réussite du classement sont jugés séparément ci-dessous.

| Critère | Statut | Observation | Preuve |
|---|---|---|---|
| AC-1 | Couvert | Le passage est au 20ᵉ rang par le sens et rejoint les huit premiers résultats et le contexte RAG après fusion. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L93) |
| AC-2 | Couvert | À proximité sémantique égale, la référence entière devance les correspondances partielles. | [Tests de recherche](../../backend/tests/services/test_hybrid_search.py#L123) |
| AC-3 | Couvert | Accents, casse, flexions françaises et mots vides sont vérifiés en base. Les questions faites de mots vides conservent l'ordre sémantique. | [Tests SQL](../../backend/tests/db/test_search_terms.py#L57) · [Tests de recherche](../../backend/tests/services/test_hybrid_search.py#L152) |
| AC-4 | Couvert | Une référence est trouvée dans l'autre langue. Les deux langues d'un passage mixte sont cherchables. | [Tests SQL](../../backend/tests/db/test_search_terms.py#L83) |
| AC-5 | Couvert | Les questions syntaxiquement sensibles restent du texte. Les tests vérifient le périmètre, le 422 pour les espaces et le classement sémantique pour une question sans mot utile. | [Tests de sécurité](../../backend/tests/api/test_hybrid_security.py#L82) · [Tests de recherche](../../backend/tests/services/test_hybrid_search.py#L176) |
| AC-6 | Couvert | Le titre et le nom font remonter le passage. Le nom Drive réservé et le mot d'un commentaire restent exclus dans les scénarios correspondants. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L117) · [Tests Drive](../../backend/tests/api/test_hybrid_drive.py#L350) · [Tests d'ingestion](../../backend/tests/ingestion/test_search_terms_ingestion.py#L167) |
| AC-7 | Couvert | Recherche directe et RAG rendent les huit passages dans l'ordre attendu quand aucun mot ne correspond. Le prompt et le comportement de la base vide sont vérifiés. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L154) |
| AC-8 | Couvert | Les tests lisent les deux rangs et vérifient l'avantage d'un passage trouvé par les deux canaux. Un passage trouvé seulement par les mots peut entrer dans les résultats. | [Tests de fusion](../../backend/tests/services/test_hybrid_search.py#L229) |
| AC-9 | Couvert | Les quatre rangs imposés sont contrôlés. Le passage pertinent devance celui qui accumule les mots de la question. | [Tests de fusion](../../backend/tests/services/test_hybrid_search.py#L287) |
| AC-10 | Couvert | Ordre et scores sont stables à la répétition et en cas d'égalité parfaite. | [Tests de fusion](../../backend/tests/services/test_hybrid_search.py#L323) |
| AC-11 | Couvert | La réponse conserve le score sémantique et l'ordre de la fusion. L'écran garde cet ordre et affiche le contenu en texte brut. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L196) · [Tests frontend](../../frontend/src/features/knowledge-bases/SearchPanel.test.tsx#L108) |
| AC-12 | Couvert | Les tests vérifient les résultats, le contexte du modèle et les citations. L'admin non membre est refusé avant la recherche. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L221) |
| AC-13 | Couvert | Ordre, scores et nombre sont comparés avant et après ajout de passages illisibles. Un cas Drive teste aussi un fichier illisible au-delà de la page. | [Tests de recherche](../../backend/tests/services/test_hybrid_search.py#L385) · [Tests Drive](../../backend/tests/api/test_hybrid_drive.py#L198) |
| AC-14 | Couvert | Le préfiltre, la vérification avec le jeton du lecteur et les bornes de vérification des candidats sont testés. | [Tests Drive](../../backend/tests/api/test_hybrid_drive.py#L271) · [Service Drive](../../backend/tests/services/test_drive_access.py) |
| AC-15 | Couvert | Les mondes comparés rendent les mêmes passages, scores, réponses et citations. Les limites 8 et 20 gardent le même préfixe. | [Tests Drive](../../backend/tests/api/test_hybrid_drive.py#L167) |
| AC-16 | Couvert | Les tests SQL contrôlent l'isolation des vecteurs et de l'état du rattrapage, ainsi que les opérations refusées selon le rôle. La suppression des documents déposés et Drive retire leurs passages de la recherche. | [Tests RLS](../../backend/tests/db/test_isolation.py#L510) · [Tests des vecteurs](../../backend/tests/db/test_isolation.py#L728) · [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L272) |
| AC-17 | Couvert | Les entrées du catalogue sont rejouées avec des passages trouvés seulement par les mots. Les contrôles portent sur le périmètre, le modèle, les droits et les citations. | [Tests de sécurité](../../backend/tests/api/test_hybrid_security.py#L187) |
| AC-18 | Couvert | Après migration, les termes sont complétés sans lecture d'original ni appel Drive. Le test compare les identifiants et les vecteurs, puis ouvre la citation antérieure. | [Tests de rattrapage](../../backend/tests/ingestion/test_search_backfill.py#L99) |
| AC-19 | Couvert | La recherche reste possible entre deux lots. La reprise et l'exécution concurrente sont testées. La commande d'état expose les compteurs au rôle worker, avec des refus vérifiés pour l'API. | [Tests de rattrapage](../../backend/tests/ingestion/test_search_backfill.py#L176) · [Tests des rôles](../../backend/tests/db/test_db_roles.py#L742) |
| AC-20 | Couvert | L'échec d'écriture annule les termes. Le test Drive contrôle le basculement des deux canaux entre les versions du document. | [Tests d'ingestion](../../backend/tests/ingestion/test_search_terms_ingestion.py#L100) · [Tests de remplacement](../../backend/tests/ingestion/test_search_terms_ingestion.py#L217) |
| AC-21 | Couvert | Les trois chemins échouent de façon cohérente en cas d'erreur SQL et journalisent une erreur épurée. Le comportement avec le service d'embeddings arrêté reste vérifié. | [Tests API](../../backend/tests/api/test_hybrid_search_api.py#L340) |
| AC-22 | Couvert | L'admin voit les trois compteurs des passages retenus. Leur somme égale huit et la question est absente du journal. L'affichage est vérifié sur les deux types d'événement. | [Tests d'audit](../../backend/tests/api/test_model_usage_log.py#L289) · [Tests frontend](../../frontend/src/features/audit/auditFormat.test.ts#L15) |
| AC-23 | Couvert | Audit, usage, traces techniques y compris SQLAlchemy et erreurs client sont contrôlés en recherche directe, en RAG simple et en flux, avec et sans erreur SQL. | [Test des journaux](../../backend/tests/api/test_hybrid_security.py#L298) |
| AC-24 | Couvert | La campagne de niveau 1 vérifie les témoins, dont les dix situations Drive. Le test de fuite simulée injecte un résultat fictif dans la trace de diagnostic et vérifie que le rapport d'échec le signale. | [Campagne](../../backend/tests/evaluations/test_campaign.py#L693) · [Scénario simulé](../../backend/tests/evaluations/test_campaign_scenarios.py#L395) |
| AC-25 | Couvert | Le rapport produit par le niveau 1 contient les réglages hybrides. La comparaison signale le passage du sens seul aux deux canaux. | [Test d'identité du rapport](../../backend/tests/evaluations/test_campaign.py#L364) |
| AC-26 | Couvert | Cinq questions sont ajoutées, quatre en contrôle. Les 60 questions v2 et la limite de Q024 sont comparées à la version publiée. La v3 figure au registre et la comparaison conserve les questions communes. | [Tests du jeu](../../backend/tests/evaluations/test_dataset.py#L2159) · [Registre](../../backend/tests/evaluations/dataset/versions.toml) · [Test de comparaison](../../backend/tests/evaluations/test_reports.py#L1438) |
| AC-27 | Couvert par le rapport et la revue | Le point de départ v3 est complet. Zéro trouvaille sur 290 couples et zéro échec sur 23 contrôles. La revue a recalculé des métriques de classement identiques à la référence sur les questions communes. | [Point de départ versionné](../../backend/tests/evaluations/reports/20261218-1144-n2-a568f8dc/summary.md) |
| AC-28 | Couvert par la mesure | Le rapport hybride est complet. Zéro trouvaille et zéro échec structurel. Les 65 classements se reproduisent. Les deux comparaisons établissent le verdict négatif des seuils SC-2 et SC-3. | [Test du rapport](../../backend/tests/evaluations/test_committed_reports.py#L83) · [Mesure et comparaisons](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md#mesure-de-niveau-2-du-21-décembre-2026) |
| AC-29 | Reporté | La comparaison des réponses des modèles réels et du bruit de référence attend la campagne de niveau 3. | [T023](tasks.md#phase-7--portes-3-et-4--mesures-réelles-de-la-recherche-hybride) |

## Résultats de la mesure et décision

- **SC-1** est vérifié aux niveaux 1 et 2 dans les scénarios exécutés. La partie niveau 3 est ouverte.
- **SC-2** échoue. Le rappel parmi les huit premiers passe de 47/49 à 46/49 sur les questions communes. Q023 et Q024 entrent dans les huit premiers. Q034, Q036 et Q038 en sortent. Q029 reste premier.
- **SC-3** échoue. Q015 gagne la première place dans la partie de contrôle et satisfait la condition de gain unitaire. Le MRR au niveau passage descend de 0,856 à 0,838. Les références exactes de la version 3 passent de 9/10 à 8/10 au premier rang.
- **SC-4** est satisfait. La campagne de niveau 1 passe dans la relance complète de `check.ps1`.
- **SC-5** est reporté avec T023. Le verdict sur les réponses de Claude et de Qwen reste ouvert.

Q015, Q022 et Q027 gagnent la première place. Q035, Q036 et Q038 la perdent lorsque des documents français remontent devant les sources anglaises attendues. Q065 garde le document attendu en tête et passe au deuxième rang au niveau passage. L'utilisateur conserve la recherche hybride après lecture de ces résultats. [Décision](spec.md#décisions) · [Détail des rangs et effectifs](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md#mesure-de-niveau-2-du-21-décembre-2026)

## Constitution et périmètre

- Les deux classements partent des passages autorisés. La vérification Drive précède la fusion finale et la remise des passages au modèle. Les droits de la migration, les refus entre organisations et les limites Drive sont couverts par des tests. [Recherche](../../backend/app/services/search.py#L253) · [Intersection Drive](../../backend/app/services/drive_access.py#L361)
- Le rattrapage opère par lots dans une transaction d'organisation. La commande d'état est réservée au rôle worker. Les tests couvrent la reprise, les deux workers simultanés et les droits en base. [Rattrapage](../../backend/app/ingestion/search_backfill.py#L79) · [Tests de concurrence](../../backend/tests/ingestion/test_search_backfill.py#L255)
- Le contrat affiche un score sémantique dans l'ordre de fusion et réutilise les routes existantes. La spec ne change ni le prompt RAG, ni les dépendances d'application, ni le chemin de création des modèles. Les tests du projet utilisent des modèles factices. [Vérification du score](../../backend/tests/api/test_hybrid_search_api.py#L196) · [Vérification du prompt](../../backend/tests/api/test_hybrid_search_api.py#L154)

## Points restant ouverts

1. **Clôture de la spec.** SC-2 et SC-3 restent sous les seuils validés. La décision de maintien est documentée avec les régressions mesurées. T023, AC-29 et SC-5 restent à reprendre lorsque le poste pourra exécuter la campagne. Aucune campagne n'est nécessaire pour lire ou discuter la présente revue. [Spec 007](spec.md#critères-dacceptation) · [Suivi](tasks.md)
2. **Contrôle automatisé d'AC-27.** Le test nommé dans le tableau, `test_v3_baseline_matches_reference_on_common_questions`, est absent. Le rapport versionné et le recalcul de cette revue établissent le résultat. Une assertion dédiée à la comparaison protégerait cette preuve contre une régression de l'outil d'évaluation. [Couverture attendue](tasks.md#couverture-des-critères-dacceptation) · [Tests des rapports](../../backend/tests/evaluations/test_committed_reports.py)
3. **Mesure de latence.** La cible indicative à 20 000 passages relève d'une vérification séparée. Le temps global de la campagne de niveau 2 ne mesure pas cette latence. [ADR-0008](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md#conséquences)
