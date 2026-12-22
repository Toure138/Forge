# Revue : spec 007 — Recherche hybride

> **Clôture, 22 décembre 2026.** Décision de l'utilisateur du 22 décembre 2026 : clore la spec sans la campagne de niveau 3. Les corrections T024 et T025 sont faites. AC-29 et SC-5 : non satisfait, faute de mesure. Le verdict ci-dessous date d'avant ces corrections, et aucune nouvelle revue n'a été faite.

Date : 2026-12-22 · Branche `feat/011-contextualisation`, commit `b08e28c` · Résultat check.ps1 : vert (transmis, non relancé par cette revue) · Verdict : **CHANGEMENTS REQUIS**

La recherche hybride est toujours en place et intacte après la fusion des specs 008, 010 et 011. La clôture attend la campagne de niveau 3 (T023, AC-29, SC-5), que FR-27 rend obligatoire. La spec reste `in-progress`.

## Vérifications

| Vérification | Résultat |
|---|---|
| `check.ps1` sur `b08e28c` | Vert le 2026-12-22 : 3 863 tests backend passés, 55 sautés, 509 tests frontend, ruff, mypy, oxlint et tsc. Résultat fourni à la revue, qui n'a lancé ni pytest, ni base, ni campagne |
| Code de la recherche | `backend/app/services/search.py` n'a pas changé depuis la revue précédente (`52b1797`) |
| Tests du tableau de couverture | Existence vérifiée par script, contenu relu pour les tests cités ci-dessous |
| AC-27 recalculé depuis les résumés versionnés | 60 questions communes, aucun écart de rappel ni de MRR avec la référence |
| AC-28 recalculé | Rappel@8 de 46/49 (référence 47/49), MRR de 0,838 (référence 0,856) |
| Jeu d'évaluation | `check` : version 3 publiée, 65 questions, aucune erreur ; 14 questions de suite, aucun problème |

## Critères d'acceptation

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | [test_hybrid_search_api.py:93](../../backend/tests/api/test_hybrid_search_api.py#L93) | ✅ | 20ᵉ par le sens, présent dans les 8 après fusion, recherche directe et RAG |
| AC-2 | [test_hybrid_search.py:123](../../backend/tests/services/test_hybrid_search.py#L123) | ✅ | |
| AC-3 | [test_search_terms.py:57](../../backend/tests/db/test_search_terms.py#L57), [test_hybrid_search.py:152](../../backend/tests/services/test_hybrid_search.py#L152) | ✅ | |
| AC-4 | [test_search_terms.py:83](../../backend/tests/db/test_search_terms.py#L83) | ✅ | |
| AC-5 | [test_hybrid_security.py:82](../../backend/tests/api/test_hybrid_security.py#L82), [test_hybrid_search.py:176](../../backend/tests/services/test_hybrid_search.py#L176) | ✅ | |
| AC-6 | [test_hybrid_search_api.py:117](../../backend/tests/api/test_hybrid_search_api.py#L117), [test_hybrid_drive.py:350](../../backend/tests/api/test_hybrid_drive.py#L350), [test_search_terms_ingestion.py:167](../../backend/tests/ingestion/test_search_terms_ingestion.py#L167) | ✅ | |
| AC-7 | [test_hybrid_search_api.py:154](../../backend/tests/api/test_hybrid_search_api.py#L154) | ✅ | Le test attend `rag-v3`, version posée par la 008. Le prompt de réponse n'a pas changé |
| AC-8 | [test_hybrid_search.py:229](../../backend/tests/services/test_hybrid_search.py#L229) | ✅ | |
| AC-9 | [test_hybrid_search.py:287](../../backend/tests/services/test_hybrid_search.py#L287) | ✅ | |
| AC-10 | [test_hybrid_search.py:323](../../backend/tests/services/test_hybrid_search.py#L323) | ✅ | |
| AC-11 | [test_hybrid_search_api.py:196](../../backend/tests/api/test_hybrid_search_api.py#L196), [SearchPanel.test.tsx:108](../../frontend/src/features/knowledge-bases/SearchPanel.test.tsx#L108) | ✅ | |
| AC-12 | [test_hybrid_search_api.py:221](../../backend/tests/api/test_hybrid_search_api.py#L221) | ✅ | |
| AC-13 | [test_hybrid_search.py:385](../../backend/tests/services/test_hybrid_search.py#L385), [test_hybrid_drive.py:198](../../backend/tests/api/test_hybrid_drive.py#L198) | ✅ | |
| AC-14 | [test_hybrid_drive.py:271](../../backend/tests/api/test_hybrid_drive.py#L271), [:301](../../backend/tests/api/test_hybrid_drive.py#L301), [:327](../../backend/tests/api/test_hybrid_drive.py#L327) | ⚠️ | Les bornes sont prouvées pour une recherche. Une question RAG peut maintenant en faire deux (problème I1) |
| AC-15 | [test_hybrid_drive.py:167](../../backend/tests/api/test_hybrid_drive.py#L167), [:224](../../backend/tests/api/test_hybrid_drive.py#L224) | ✅ | |
| AC-16 | [test_isolation.py:511](../../backend/tests/db/test_isolation.py#L511), [:729](../../backend/tests/db/test_isolation.py#L729), [test_hybrid_search_api.py:272](../../backend/tests/api/test_hybrid_search_api.py#L272) | ✅ | Le worker peut aussi modifier `embedding` depuis la 011, dans sa seule organisation |
| AC-17 | [test_hybrid_security.py:187](../../backend/tests/api/test_hybrid_security.py#L187) | ✅ | Adapté à la réécriture de la seconde question. Mêmes contrôles structurels |
| AC-18 | [test_search_backfill.py:99](../../backend/tests/ingestion/test_search_backfill.py#L99) | ✅ | |
| AC-19 | [test_search_backfill.py:176](../../backend/tests/ingestion/test_search_backfill.py#L176), [test_db_roles.py:744](../../backend/tests/db/test_db_roles.py#L744) | ✅ | |
| AC-20 | [test_search_terms_ingestion.py:100](../../backend/tests/ingestion/test_search_terms_ingestion.py#L100), [:217](../../backend/tests/ingestion/test_search_terms_ingestion.py#L217) | ✅ | |
| AC-21 | [test_hybrid_search_api.py:340](../../backend/tests/api/test_hybrid_search_api.py#L340), [:392](../../backend/tests/api/test_hybrid_search_api.py#L392) | ✅ | Première recherche seulement (problème M1) |
| AC-22 | [test_model_usage_log.py:289](../../backend/tests/api/test_model_usage_log.py#L289), [auditFormat.test.ts:15](../../frontend/src/features/audit/auditFormat.test.ts#L15) | ✅ | |
| AC-23 | [test_hybrid_security.py:300](../../backend/tests/api/test_hybrid_security.py#L300) | ✅ | |
| AC-24 | [test_campaign.py:696](../../backend/tests/evaluations/test_campaign.py#L696), [test_campaign_scenarios.py:529](../../backend/tests/evaluations/test_campaign_scenarios.py#L529) | ✅ | |
| AC-25 | [test_campaign.py:366](../../backend/tests/evaluations/test_campaign.py#L366), [test_reports.py:1413](../../backend/tests/evaluations/test_reports.py#L1413) | ✅ | |
| AC-26 | [test_dataset.py:2161](../../backend/tests/evaluations/test_dataset.py#L2161), [test_reports.py:1503](../../backend/tests/evaluations/test_reports.py#L1503) | ✅ | `test_version_3_is_published` n'existe pas. `test_follow_ups_are_consistent_and_leave_the_dataset_unchanged` vérifie que la version courante est publiée |
| AC-27 | [Point de départ](../../backend/tests/evaluations/reports/20261218-1144-n2-a568f8dc/summary.md) | ⚠️ | Critère satisfait par le rapport et le recalcul. Le test prévu manque (problème M2) |
| AC-28 | [test_committed_reports.py:84](../../backend/tests/evaluations/test_committed_reports.py#L84) | ✅ | Mesure complète. Son verdict sur SC-2 et SC-3 est négatif |
| AC-29 | T023 | ❌ | Campagne de niveau 3 non lancée |

## Critères de succès

- **SC-1** : zéro fuite et zéro échec structurel aux niveaux 1 et 2. Niveau 3 ouvert.
- **SC-2** : échec, 46/49 au lieu de 47/49. Q023 et Q024 entrent dans les huit premiers ; Q034, Q036 et Q038 en sortent.
- **SC-3** : échec. Le gain demandé existe (Q015, partie de contrôle), mais le MRR est de 0,838 au lieu de 0,856.
- **SC-4** : satisfait.
- **SC-5** : ouvert avec T023.

Première place gagnée : Q015, Q022, Q027. Perdue : Q035, Q036 et Q038 (un document français passe devant la source anglaise attendue), et Q065 (autre passage de la même page). La spec prévoit qu'en cas d'échec de SC-3 l'utilisateur décide. Il a choisi le 2026-12-21 de garder la recherche hybride : SC-2 et SC-3 ne bloquent donc plus la clôture. [Détail des rangs](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md#mesure-de-niveau-2-du-21-décembre-2026)

## Effet des specs fusionnées depuis

- **010, reclassement** : désactivé par défaut. Il ne reçoit que des passages déjà autorisés, après la vérification Drive et hors transaction, et revient à l'ordre hybride en cas d'échec. [drive_access.py:452](../../backend/app/services/drive_access.py#L452) · [test_reranking.py:37](../../backend/tests/api/test_reranking.py#L37)
- **011, contextualisation** : `raw-v1` reste le réglage par défaut. Les mots exacts et le texte ne dépendent pas de la politique. [test_search_terms_ingestion.py:273](../../backend/tests/ingestion/test_search_terms_ingestion.py#L273)
- **008, agent RAG** : chaque recherche passe par la même fonction, avec l'appartenance relue et Drive revérifié. Une formulation du modèle ne change que les mots cherchés. [agents.py](../../backend/app/api/routes/agents.py) · [test_rag_robust.py:219](../../backend/tests/api/test_rag_robust.py#L219), [:245](../../backend/tests/api/test_rag_robust.py#L245), [:271](../../backend/tests/api/test_rag_robust.py#L271)

## Case « Fin de phase 2 » de tasks.md

Elle est satisfaite et peut être cochée.

- **Point de départ versionné** : commit `4c02cfc` du 2026-12-18 à 11 h 54, avant la migration 0008 (`ee97750`, 13 h 01) et la recherche hybride (`f166fa9`, 20 h 06).
- **La recherche peut changer** : la condition était AC-27, noté vérifié au Journal et recalculé ici sans écart.
- **`check.ps1` vert** : le Journal ne garde pas de passage complet à ce moment précis. La fin de phase 3, le même jour, est verte avec ce rapport dans le dépôt (3 530 tests), et `b08e28c` l'est aussi.

## Faisabilité de T023

La campagne reste possible, mais plus telle que T023 la décrit.

- **Les étapes de la 008 ne se désactivent pas pour Claude.** `plan --level 3` charge toujours les questions de suite et active les étapes. Aucune option ne les retire, et `RAG_ROBUST_STEPS=false` est remplacé pendant la campagne. Une campagne sans étapes demanderait une modification de l'outil. [__main__.py:355](../../backend/tests/evaluations/__main__.py#L355) · [execution.py:214](../../backend/tests/evaluations/execution.py#L214) · [campaign.py:3678](../../backend/tests/evaluations/campaign.py#L3678)
- **Une seule campagne peut servir à la 007 et à la 008.** Elle produit le rapport complet, les contrôles de sécurité et la comparaison à la référence avec le bruit (AC-29), ainsi que les questions de suite avec et sans les étapes (AC-14 de la 008).
- **L'effet de la 007 reste lisible.** Qwen répond sans les étapes. Pour Claude, la comparaison standard mélange la recherche hybride et les étapes, mais le rapport donne aussi la ligne « sans » de chaque question isolée, qui est sa première tentative. Cette ligne n'est pas comparée automatiquement à la référence : la revue devra le faire, avec les verdicts de la règle.
- **Le coût est au bord du plafond.** Estimation recalculée au plus haut : 3,92 $ pour 395 appels de Claude et 1,06 $ pour le juge, soit **4,98 $ pour un plafond de 5 $**. Au-dessus, l'outil refuse et ne donne aucun code. Sans les étapes, Claude ferait 88 appels pour 0,87 $.
- **Mémoire** : au moins 2,5 Gio libres pendant les réponses de Claude (bge-m3 reste chargé) et 3,5 Gio pour Qwen. L'écart à l'ADR-0006 noté par la 008 est encore à confirmer par l'utilisateur.
- **Réglages** : passer `--policy raw-v1` explicitement et vérifier dans l'annonce que Claude est bien `anthropic:claude-opus-5-5`, le modèle de la référence. Le reclassement est toujours désactivé au niveau 3.

## Constitution

Aucun écart trouvé : modèles factices dans les tests, modèles construits par `get_chat_model()`, aucun outil pour l'agent `rag`, droits filtrés en SQL avant le modèle, aucune dépendance ajoutée par la 007.

## Problèmes

**Bloquant**

- **B1. T023 n'est pas faite.** AC-29 et SC-5 restent ouverts, et `test_level3_007_report_compared_with_noise` reste à écrire. [tasks.md:309](tasks.md#L309)

**Important**

- **I1. Les bornes Drive par question peuvent doubler.** FR-12 et [architecture.md:239](../../docs/architecture.md#L239) fixent 20 fichiers et 3 secondes **par question**. Chaque recherche crée son propre compteur, donc une question relancée par la 008 peut aller jusqu'à 40 vérifications et 6 secondes. Aucun droit n'est affaibli. Aucun test ne couvre ce cas. [drive_access.py:425](../../backend/app/services/drive_access.py#L425)

**Mineur**

- **M1. Une panne de la seconde recherche n'est pas montrée.** FR-22 demande que l'erreur fasse échouer la recherche. La 008 garde la première réponse (« non trouvé ») et journalise l'erreur sans contenu. Il n'y a pas de repli sur un seul classement, mais l'écart avec FR-22 n'est pas écrit. [graph.py:150](../../backend/app/agents/rag/graph.py#L150)
- **M2. Le test d'AC-27 manque**, alors que T006 est cochée. [tasks.md:100](tasks.md#L100)
- **M3. Compteur Drive approximatif.** Quand la première réponse est gardée après une seconde recherche, `drive_passages` vient de la seconde. Les trois compteurs par canal restent justes. [drive_access.py:288](../../backend/app/services/drive_access.py#L288)
- **M4. L'ADR-0008 est encore « proposé ».** Il devait être tranché à la revue, au vu de T022. [ADR-0008](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md)
- **M5. La latence à 20 000 passages n'est pas mesurée.** Cible indicative, non bloquante, soumise à un accord séparé.

## Recommandations

Tâches à ajouter ou à modifier dans `tasks.md` :

1. Réécrire T023 comme campagne commune avec T021 de la 008 : étapes actives, lecture de la ligne « sans » pour la 007, `--policy raw-v1`, seuils de mémoire et coût à jour. L'annonce et le code restent ceux de l'utilisateur.
2. Trancher I1 : partager les bornes entre les deux recherches, avec un test, ou accepter le doublement et corriger FR-12 et `architecture.md`.
3. Écrire `test_v3_baseline_matches_reference_on_common_questions`.
4. Cocher « Fin de phase 2 ».
5. Faire accepter ou refuser l'ADR-0008 par l'utilisateur, et noter l'exception de M1 dans FR-22.

Lancer la campagne commune avant tout passage à `context-v1` (011), pour garder l'index mesuré par la 007.

## Historique

- **2026-12-21, commit `52b1797`** : première revue, clôture suspendue. `check.ps1` vert (3 630 tests backend, 507 frontend) et 7 tests `infra` de la migration 0008 passés en phase 6. L'utilisateur garde la recherche hybride et reporte T023, faute de mémoire (1,4 Gio libres).
- **2026-12-22, commit `b08e28c`** : présente revue, après la fusion des specs 008, 010 et 011.
