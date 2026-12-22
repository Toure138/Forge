# Tâches : spec 008 — Agent RAG robuste

Légende : `[P]` = parallélisable avec les autres `[P]` de la même phase · couche : `backend` | `agent` | `frontend` | `docs`.
Chaque tâche suit le TDD : écrire le test → le voir échouer → implémenter → `check.ps1` vert → cocher.

## Phase 1 : Comprendre les questions de suite
- [x] **T001** `agent` : `search_query` nettoie et borne une formulation — test : `tests/agents/test_rag_queries.py` — couvre AC-3
- [x] **T002** `agent` : prompts de réécriture et de reformulation, version `rag-v3`, données échappées, réponses passées coupées et sans marqueurs — test : `tests/agents/test_rag_prompt.py` — couvre AC-9
- [x] **T003** `backend` : `RagContext.search(query)` vectorise un autre texte sans connexion tenue ; `None` garde le vecteur calculé avant le flux — test : `tests/api/` (agent RAG) — couvre AC-1, AC-3
- [x] **T004** `agent` : nœud `contextualize`, sauté au premier message, avec repli ; réglage `RAG_ROBUST_STEPS` et `.env.example` — test : `tests/agents/test_rag_graph.py` — couvre AC-1, AC-2, AC-3

## Phase 2 : Seconde chance
- [x] **T005** `agent` : nœuds `rephrase` et `retrieve_again`, une seule relance sur `not_found`, première réponse gardée sans nouveau passage ou en cas d'échec — test : `tests/agents/test_rag_graph.py` — couvre AC-5, AC-6
- [x] **T006** `agent` : citations vérifiées sur les passages de la réponse affichée seulement — test : `tests/agents/test_rag_graph.py` — couvre AC-11

## Phase 3 : API et sécurité
- [x] **T007** `backend` : contrat (`query`, `searched_question`, étapes) dans les schémas, `invoke`, le flux et `api.ts` — test : tests API de l'agent RAG, `sse.test.ts` — couvre AC-4
- [x] **T008** `backend` : journal d'usage (appels, tokens, seconde recherche), exécutions en échec comprises — test : tests API de l'agent RAG — couvre AC-10
- [x] **T009** `backend` : sécurité, autre organisation et base interdite nommées par une formulation, base retirée entre les deux recherches — test : tests API sur `kb_world` — couvre AC-7
- [x] **T010** `backend` : sécurité Drive, fichier interdit et droit retiré entre les deux recherches — test : tests API sur `drive_world` — couvre AC-7
- [x] **T011** `backend` : base confidentielle, injection par passage et par réponse passée, aucun texte dans les journaux, aucun outil — test : tests API de l'agent RAG — couvre AC-8, AC-9, AC-10

## Phase 4 : Interface
- [x] **T012** `frontend` : étapes, question cherchée en texte, brouillon vidé avant la seconde réponse — test : `ChatPanel.test.tsx` — couvre AC-4

## Phase 5 : Mesure
- [x] **T013** `backend` : questions de suite dans `dataset/follow_ups.toml` (fichier à part, voir le Journal), champs `previous` et `standalone`, contrôle de cohérence — test : `tests/evaluations/test_dataset.py` — couvre AC-12
- [x] **T014** `backend` : douze questions de suite ou plus, français et anglais — test : `python -m tests.evaluations check` et `test_dataset.py` — couvre AC-12
- [x] **T015** `backend` : la campagne joue les questions de suite avec et sans les étapes, et trace les deux tentatives — test : `test_campaign_scenarios.py` — couvre AC-12
- [x] **T016** `backend` : fidélité, découpage en affirmations, juge, taux, non jugées — test : `test_faithfulness.py` — couvre AC-13
- [x] **T017** `backend` : échantillon relu par l'utilisateur et accord avec le juge — test : `test_faithfulness.py` — couvre AC-13
- [x] **T018** `backend` : rapport (suites, refus, inventions, fidélité, appels, coût, durée) et comparaison limitée aux questions communes — test : `test_reports.py` — couvre AC-12, AC-13
- [x] **T019** `backend` : annonce et coût du niveau 3 au plus haut, plafond de 5 $ — test : `test_execution.py` — couvre AC-14

## Phase 6 : Finalisation
- [x] **T020** `docs` : `docs/architecture.md`, `docs/backend/bases-de-connaissances.md`, `docs/backend/evaluations.md`, README
- **T021** : **abandonnée (décision de l'utilisateur, 22 décembre 2026)**, non réalisée. Prévu : campagne de niveau 3, **avec l'accord et le code de l'utilisateur**, puis relecture de l'échantillon — couvre AC-14
- **T022** : **close par décision de l'utilisateur (22 décembre 2026)**. Les contrôles de `check.ps1` sont verts, lancés en parts parallèles ; `/spec-verify 008` n'a pas été relancé après les corrections. Prévu : `.\scripts\check.ps1` vert de bout en bout, puis `/spec-verify 008`

## Phase 7 : Corrections de la revue (review.md, validées par l'utilisateur le 2026-12-22)
À faire avant T021. La campagne est commune avec 007-T023.
- [x] **T023** `docs` : ADR du juge de fidélité, qui amende la décision 7 de l'ADR-0006. Il note aussi que, au niveau 3, le service d'embeddings reste allumé et que la mesure du modèle local avec les étapes est reportée (décision de l'utilisateur) (P1)
- [x] **T024** `backend` : un seul budget Drive par question, 20 fichiers et 3 secondes, partagé par les deux recherches — test : une question relancée ne dépasse pas la borne (P2, 007-I1)
- [x] **T025** `backend` : corriger le test d'AC-7 et vérifier par `embedder.queries` que chaque formulation interdite est cherchée, à la première et à la seconde recherche (P3)
- [x] **T026** `backend` : question de suite dans le test des journaux ; compteur `drive_passages` de la réponse affichée (P4, P5, 007-M3)
- [x] **T027** `docs` : agent à deux recherches et numéro de l'Agent Analyste dans `docs/architecture.md` (P10) ; P6 à P9 corrigés ou acceptés au Journal

## Journal
Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).

- **22 décembre 2026 — T001 à T012.** Graphe à deux étapes de plus, contrat API, journal d'usage, interface. Quatre appels au modèle au plus par question.
- **22 décembre 2026 — T013 à T019.**
  - Écart : les questions de suite sont dans un fichier à part, avec leur propre empreinte. Une catégorie de plus dans `questions.toml` aurait changé la version publiée du jeu et rompu la comparaison avec la référence.
  - Écart, **à confirmer par l'utilisateur** : au niveau 3, le service d'embeddings reste allumé pendant les réponses d'un modèle distant, car une question réécrite demande un vecteur nouveau. Le modèle local répond aux questions isolées, étapes désactivées (ADR-0006 : jamais bge-m3 et lui ensemble en mémoire). Sa mesure avec les étapes (Q5) est reportée.
  - `test_real_assembly_plays_the_drive_world[context-v1]` (spec 011) lisait le vrai tokeniseur de `data/models` : il échouait sur un clone neuf. Il utilise maintenant un compteur factice.
- **22 décembre 2026 — Gardes vues rouges** (mutation temporaire, fichier restauré, même empreinte) : filtres d'appartenance et de bases retirés de la recherche ; appartenance non relue à la seconde recherche ; réponse de Google trop ancienne acceptée ; autre modèle que celui de la conversation sur une base confidentielle ; réponse passée non échappée ; réponse donnée à la reformulation ; question écrite dans le journal technique.
- **22 décembre 2026 — Vérifications.** ruff, mypy, oxlint, tsc et vitest (509 tests) sont verts. La suite backend complète est allée au bout avec six échecs, tous dus à l'ancien nombre d'appels ou au nouveau calcul du plafond. Les six tests adaptés passent. Avec l'accord de l'utilisateur, le commit précède la nouvelle passe complète, qui reste à faire en T022.
- **22 décembre 2026 — T020.** README, `docs/architecture.md`, `docs/commandes.md`, `docs/backend/bases-de-connaissances.md` et `docs/backend/evaluations.md` à jour.
- **22 décembre 2026 — T024 à T026** (corrections de la revue).
  - **T024** : `CheckBudget`, porté par le `DriveScope` de la question, est partagé par ses recherches. Les 3 secondes comptent le temps de vérification seulement, pas celui où le modèle écrit. Vu rouge avant le code : 30 fichiers vérifiés pour une question au lieu de 20.
  - **T025** : le constat P3 est confirmé. Quand la relance ne ramenait aucun passage nouveau, les réponses du faux modèle se décalaient. Les vecteurs sont fixés, et `embedder.queries` prouve que les textes de RH et de Globex sont cherchés.
  - **T026** : question de suite dans le test des journaux ; `drive_passages` compte les passages de la réponse affichée.
  - **Gardes vues rouges** (mutation temporaire, fichier restauré, même empreinte) : filtres d'appartenance et de bases retirés de `search.py` ; compteur pris sur la dernière recherche dans `agents.py`.
  - **Vérification** : mêmes contrôles que `check.ps1`, lancés en parts parallèles avec une base par part (`check.ps1` lui-même non relancé). ruff, mypy, oxlint, tsc et vitest verts ; pytest : 3863 réussis, 54 sautés. Dix-sept tests de `test_drive_live_scenario.py`, qui exigent la base `forge_test`, avaient échoué sur une base temporaire ; le fichier relancé sur `forge_test` passe (25 réussis).
- **22 décembre 2026 — T023 et T027 en partie.** ADR-0011 écrit, à accepter par l'utilisateur. `docs/architecture.md` corrigé (P10) ; P6 à P9 restent à corriger ou à accepter.
- **22 décembre 2026 — T027.**
  - **P6 corrigé** : avant une recherche qui suit un appel au modèle, la connexion Drive est relue (`drive_access.scope_now`). Vu rouge quand Google ne révoque pas le jeton : la seconde recherche rendait encore un passage Drive.
  - **P8 corrigé** : au même moment, les niveaux des bases et les règles sont relus (`_bases_for_model`). Une base devenue confidentielle n'est plus cherchée pour un modèle non autorisé ; les autres bases restent cherchées. Vu rouge avant le code.
  - **P7 accepté** : les étapes affichent chaque texte cherché. Dire laquelle des deux recherches a donné la réponse gardée demanderait une évolution de l'interface.
  - **P9 accepté** : juger aussi les réponses sans les étapes ferait dépasser le plafond de 5 $ (annonce déjà à 4,98 $ au plus). La durée « sans » d'une question relancée reste non mesurée ; le rapport le dit maintenant.
  - **Vérification du lot 008-T027, 011-T023 et T024** : mêmes contrôles que `check.ps1`, en parts parallèles (`check.ps1` lui-même non relancé). Backend : 3 876 réussis, 54 sautés ; interface : 509 réussis ; ruff, mypy, oxlint et tsc verts.
- **22 décembre 2026 — T023** : l'utilisateur accepte l'ADR-0011 (juge Claude Opus 5.5, 20 affirmations relues par campagne). Les corrections de la revue sont terminées ; restent T021 (campagne, avec son accord et son code) et T022.
- **Clôture, 22 décembre 2026** (décision de l'utilisateur) : T021 est abandonnée ; rien n'a été lancé ni dépensé. Non prouvés : AC-14, et la fidélité des réponses mesurée par le juge (ADR-0011), jamais utilisé en campagne réelle. L'outil est prêt : une campagne reste possible plus tard, avec une nouvelle annonce et un nouveau code.
