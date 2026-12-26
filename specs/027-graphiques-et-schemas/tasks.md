# Tâches de la spec 027 — Graphiques dans les réponses

**État** : terminée, revue approuvée le 2026-12-26. 27 tâches en 5 phases. [Spec](spec.md) · [Plan](plan.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push, rien de plus. `check.ps1` complet : une seule fois, en T027, par l'agent principal, jamais par un sous-agent.
- **Garde** : mutation temporaire qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Il y en a quatre, seulement celles nommées ici.
- `[P]` : aucun fichier commun avec les autres `[P]` de la même phase. Jamais deux `pytest` en même temps.
- **Attentes qui changent** : seulement celles du tableau « Tests existants dont l'attente change » du plan. Toute autre différence est un défaut.
- **Interdits** : modifier une consigne existante ; ajouter une migration, une route, un droit, une dépendance ou un appel au modèle ; écrire `dangerouslySetInnerHTML` ; lire un nombre dans l'interface pour un graphique. Si l'un semble nécessaire, s'arrêter : le plan est faux.
- Textes, noms et nombres fictifs. Aucun modèle payant, aucun test `live`, aucun vrai Drive.
- Backend : code sous `backend/app/`, tests sous `backend/tests/`. Frontend : sous `frontend/src/features/`, sauf `lib/`, `test/`, `demo/` et `index.css`, sous `frontend/src/`.
- **Branche** : `feat/027-graphiques-et-schemas`. Avant T001, elle reçoit la 026 terminée ; T008 et T010 en ont besoin (`routes/agents.py`, `test_drive_intersection.py`).

## Phase 1 — Le calcul pur

- [x] **T001** `[P]` `backend` — Le contrat des blocs, des deux côtés. Aucun bloc n'est encore fait.
  - **Tests** — `services/test_answer_blocks.py::test_schema_refuses_what_is_not_coherent` (tailles, ordre, champ en trop) ; `lib/api.test.ts` « sans blocs » et « un bloc mal formé ne fait jamais perdre la réponse » (gardé comme invalide s'il a une ligne, retiré sinon) ; `chat/useChat.test.tsx`, blocs recopiés.
  - **Fichiers** — `schemas/answer_blocks.py`, `schemas/agents.py`, `schemas/analyses.py`, `schemas/workflows.py` ; `lib/api.ts` (`toAnswerBlocks`, `getWorkflowRun` compris), `chat/useChat.ts`.
  - **Attentes changées** — `"blocks": []` dans `api/test_rag_agent.py`, `api/test_analyst_plan.py` et les exemples du frontend listés dans le plan.
  - **Dépend de** : la 026 terminée dans la branche. **FR-1, FR-2, FR-21. AC-2, AC-14.**
- [x] **T002** `[P]` `backend` — Lire les tableaux d'un texte.
  - **Tests** — `agents/test_tables.py::test_common_cases` (jeu commun) ; `::test_hostile_tables_are_linear`.
  - **Fichiers** — `agents/rag/tables.py` ; `frontend/src/features/answer/tables.cases.json`, **à écrire en premier** : T014 l'attend.
  - **Dépend de** : rien. **FR-3, FR-5. AC-3, AC-16.**
- [x] **T003** `[P]` `backend` — Lire le nombre d'une case, et comparer deux nombres.
  - **Tests** — `agents/test_numbers.py::test_number_of_a_cell` (ambigu, zéro devant, `1er`, intervalle, trop long) ; `::test_units_that_contradict` (unité absente, échelle, HT et TTC, périodes).
  - **Fichiers** — `agents/rag/numbers.py`.
  - **Dépend de** : rien. **FR-5, FR-6. AC-3.**
- [x] **T004** `backend` — Lire les nombres d'un passage.
  - **Test** — `agents/test_numbers.py::test_every_line_of_the_table` : chaque ligne du tableau de P3, dont les dates, les heures, les codes, et l'unité prise dans l'en-tête d'un tableau du passage.
  - **Fichiers** — `agents/rag/numbers.py`.
  - **Dépend de T002, T003. FR-6. AC-3.**
- [x] **T005** `backend` — La source de chaque nombre, et les colonnes refusées.
  - **Tests** — `services/test_answer_blocks.py::test_source_in_the_cell_the_row_or_the_header` ; `::test_one_number_not_found_refuses_its_column`.
  - **Fichiers** — `services/answer_blocks.py`.
  - **Dépend de T001, T004. FR-5 à FR-8. AC-3, AC-4.**
- [x] **T006** `backend` — Les vues, les unités, les dates et les totaux.
  - **Tests** — `services/test_answer_blocks.py::test_views_of_each_table` ; `::test_two_units_never_share_a_chart` (sans unité : chacune seule) ; `::test_absent_values_dates_and_totals` (total absent des sources : la colonne reste ; colonne d'années).
  - **Fichiers** — `services/answer_blocks.py`.
  - **Dépend de T005. FR-10 à FR-12. AC-6, AC-7.**
- [x] **T007** `backend` — Les limites, la réponse coupée, le texte hostile et la panne.
  - **Tests** — `services/test_answer_blocks.py::test_limits_and_the_eleventh_table` ; `::test_last_table_of_a_cut_answer_has_none` ; `::test_hostile_answer_is_linear` ; `::test_failed_blocks_keep_the_answer` (liste vide ; le journal ne reçoit que la classe de l'erreur).
  - **Fichiers** — `services/answer_blocks.py`. Noter au Journal le temps mesuré pour une réponse longue : 50 ms au plus sont visés.
  - **Garde** — texte de l'erreur journalisé au lieu de sa classe.
  - **Dépend de T006. FR-20 à FR-22, FR-30. AC-13, AC-14, AC-19.**

**Fin de phase 1** — commit et push.

## Phase 2 — Les sorties du serveur

- [x] **T008** `backend` — L'agent Documents et les agents configurés, réponse directe et flux.
  - **Tests** — `api/test_answer_blocks.py::test_every_answer_on_documents_has_its_blocks` pour ces sorties ; `::test_assistant_has_none`.
  - **Fichiers** — `api/routes/agents.py`, le test ; `tests/run_parts.py` (`SECURITY`).
  - **Dépend de T007. FR-4. AC-1.**
- [x] **T009** `backend` — L'Analyste et les workflows, texte à valider rouvert compris.
  - **Tests** — `api/test_answer_blocks.py` : le même test pour ces sorties ; `::test_reopened_text_makes_its_blocks_again` ; `::test_reopened_text_out_of_reach_shows_nothing`.
  - **Fichiers** — `api/analysis_runs.py`, `api/workflow_streams.py`.
  - **Dépend de T008. FR-4, FR-20, FR-30. AC-1, AC-13, AC-19.**
- [x] **T010** `backend` — Rien ne fuit : Drive, Invité, journaux, base.
  - **Tests** — `api/test_drive_intersection.py::test_excluded_document_leaves_no_trace`, étendu comme le dit le plan (« Base du test AC-17 ») ; avec le bouton : ajouté en T013. `api/test_answer_blocks.py::test_lost_source_reads_as_a_forgotten_one` ; `::test_guest_gets_the_same_blocks_without_any_name` ; `::test_blocks_are_neither_stored_nor_logged`.
  - **Fichiers** — ces deux tests seulement. Si l'un échoue, c'est une fuite : s'arrêter et prévenir.
  - **Garde** — dans `services/answer_blocks.py` et son appel, nombres cherchés dans tous les passages donnés au modèle, au lieu des passages cités.
  - **Dépend de T009. FR-27 à FR-30. AC-17, AC-18, AC-19.**
- [x] **T011** `backend` — Un faux bloc ne crée rien.
  - **Test** — `api/test_answer_blocks.py::test_false_block_creates_nothing` (réponse, document, question, instruction ; dans un texte et dans un code).
  - **Fichiers** — ce test. Aucun code attendu.
  - **Dépend de T010. FR-3. AC-16.**

**Fin de phase 2** — commit et push.

## Phase 3 — La consigne

- [x] **T012** `agent` — Le texte fixe, ajouté à chaque rédaction et nulle part ailleurs.
  - **Tests** — `agents/test_rag_prompt.py::test_table_rule_is_fixed` ; `::test_hostile_texts_never_enter_the_table_rule` ; `agents/test_rag_graph.py::test_table_rule_in_every_writing_and_nowhere_else` (première question, suite, seconde recherche). Les empreintes existantes ne changent pas.
  - **Fichiers** — `agents/rag/prompts.py`, `agents/rag/context.py`, `agents/rag/graph.py`.
  - **Dépend de** : la 026 terminée dans la branche. **FR-15, FR-17. AC-2, AC-9, AC-10.**
- [x] **T013** `backend` — Le champ `as_table`, sa réserve, et rien de gardé.
  - **Tests** — `api/test_answer_blocks.py::test_as_table_is_true_or_false_only` ; `::test_table_rule_is_paid_and_never_kept` ; `::test_without_the_button_nothing_changes` (chaque sortie : messages, appels, réserve, coût, texte) ; `::test_button_never_changes_the_checks` (phrase, « non trouvé » avec un tableau, chiffres absents) ; `test_excluded_document_leaves_no_trace` avec `as_table` ; `lib/api.test.ts`, champ envoyé seulement s'il est activé.
  - **Fichiers** — `schemas/agents.py`, `schemas/configured_agents.py`, `api/routes/agents.py`, `agents/rag/prompts.py` (`answer_bytes`), `lib/api.ts`.
  - **Garde** — `StrictBool` remplacé par `bool`.
  - **Dépend de T011, T012. FR-15 à FR-17, FR-31. AC-2, AC-9, AC-10, AC-11, AC-17.**

**Fin de phase 3** — commit et push.

## Phase 4 — L'interface

- [x] **T014** `frontend` — La ligne de chaque tableau.
  - **Test** — `answer/readAnswer.test.ts` « tableaux : cas communs avec le serveur », formule sur plusieurs lignes avant le tableau comprise.
  - **Fichiers** — `answer/readAnswer.ts`. Un cas commun corrigé : relancer aussi `agents/test_tables.py`.
  - **Dépend de T002. FR-1, FR-21. AC-14.**
- [x] **T015** `frontend` — Comparer le bloc au tableau affiché.
  - **Test** — `answer/chartOf.test.ts` « chaque bloc invalide, chaque limite, chaque désaccord ».
  - **Fichiers** — `answer/chartOf.ts`.
  - **Garde** — comparaison des cases retirée : un nombre non contrôlé serait dessiné.
  - **Dépend de T001, T014. FR-5, FR-21, FR-22. AC-14.**
- [x] **T016** `frontend` — Le cadre d'un graphique et les barres.
  - **Tests** — `answer/charts/scale.test.ts` « zéro, négatifs » ; `answer/charts/Chart.test.tsx` « barres : titre, noms, valeurs écrites » ; « non renseigné, total signalé » ; « nom, résumé, un signe par série » ; « ouvrir la source 2 depuis les barres » ; « aucune graduation ».
  - **Fichiers** — `answer/charts/Chart.tsx`, `Bars.tsx`, `scale.ts`, `index.css` (quatre couleurs).
  - **Dépend de T015. FR-8, FR-9, FR-11 à FR-13, FR-23 à FR-25. AC-5, AC-6, AC-7, AC-15.**
- [x] **T017** `frontend` — La courbe.
  - **Tests** — `answer/charts/scale.test.ts` « vraie distance » ; `answer/charts/Chart.test.tsx` « courbe : valeurs écrites, sources, coupure sur une valeur absente » ; « échelle dite » ; « une courbe garde l'ordre des dates ».
  - **Fichiers** — `answer/charts/Curve.tsx`, `Chart.tsx`, `scale.ts`.
  - **Dépend de T016. FR-8, FR-10, FR-12, FR-19. AC-5, AC-6, AC-7, AC-12.**
- [x] **T018** `frontend` — Les indicateurs.
  - **Test** — `answer/charts/Chart.test.tsx` « indicateurs : noms, valeurs écrites, sources ».
  - **Fichiers** — `answer/charts/Indicators.tsx`, `Chart.tsx`.
  - **Dépend de T017. FR-8, FR-10, FR-13. AC-5, AC-6.**
- [x] **T019** `frontend` — Changer de vue dans le tableau, et les phrases.
  - **Tests** — `answer/TableBlock.test.tsx` « tri, vue, copie, export, retour » ; « copie identique, avec et sans bloc » ; « colonne refusée : la phrase, sans détail » ; `answer/Answer.test.tsx` « un bloc refusé entre deux blocs valides » (dessin en échec compris).
  - **Fichiers** — `answer/Answer.tsx`, `answer/TableBlock.tsx`.
  - **Dépend de T018. FR-2, FR-7, FR-18, FR-19, FR-21. AC-2, AC-4, AC-12, AC-14.**
- [x] **T020** `frontend` — Les cinq écrans.
  - **Tests** — « Voir en graphique » dans `chat/ChatPanel.test.tsx` (assistant : aucun), `chat/ConfiguredConversation.test.tsx`, `chat/AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx`, `workflows/ApprovalStep.test.tsx` ; `chat/ConversationLayout.test.tsx` « aucune vue pendant l'arrivée, après un arrêt ou une coupure » ; `chat/Sources.test.tsx` « accès retiré, depuis un graphique ».
  - **Fichiers** — `chat/ConversationLayout.tsx`, `chat/AnalysisResult.tsx`, `workflows/WorkflowResult.tsx`, `workflows/ApprovalStep.tsx`. Dans la Discussion, `DocumentAnswer` reste **un seul composant** pour le brouillon (sans blocs) et la réponse vérifiée (avec ses blocs) : sinon le texte saute à la fin (026, T023).
  - **Dépend de T019. FR-4, FR-8, FR-20. AC-1, AC-5, AC-13.**
- [x] **T021** `frontend` — Le bouton « Répondre avec un tableau ».
  - **Tests** — `chat/ChatPanel.test.tsx` « le bouton selon l'agent » ; `chat/ConfiguredConversation.test.tsx`, le bouton pour Dave ; `chat/ConversationLayout.test.tsx` « activé pour une question, puis désactivé ; gardé après un refus de dépense » ; `workflows/WorkflowLaunch.test.tsx` « aucun bouton ».
  - **Fichiers** — `chat/ConversationFrame.tsx`, `ConversationLayout.tsx`, `ChatPanel.tsx`, `ConfiguredConversation.tsx`, `useChat.ts`.
  - **Dépend de T013, T020. FR-14, FR-16. AC-8.**
- [x] **T022** `frontend` — Clavier et lecteur d'écran.
  - **Test** — `answer/keyboard.test.tsx` « demander un tableau, changer de vue, choisir, ouvrir une source, revenir ».
  - **Fichiers** — ce test ; corrections dans `TableBlock.tsx`, `Chart.tsx` ou `ConversationFrame.tsx`.
  - **Dépend de T021. FR-14, FR-23, FR-24. AC-15.**
- [x] **T023** `frontend` — Contenus piégés.
  - **Test** — `answer/charts/Chart.test.tsx` « contenus piégés : du texte, aucune requête » (nom, unité et en-tête ; chaque vue ; noms longs et noms en arabe).
  - **Fichiers** — ce test ; corrections dans `answer/charts/`.
  - **Dépend de T022. FR-24, FR-26. AC-16.**
- [x] **T024** `frontend` — Charger les dessins à la demande.
  - **Tests** — `demo/build.test.ts` « dessins hors du premier fichier » ; `answer/TableBlock.test.tsx` « chargement en échec : la phrase et le tableau ».
  - **Fichiers** — `answer/TableBlock.tsx`.
  - **Dépend de T023. FR-21, exigence « Performance ». AC-14.**

**Fin de phase 4** — commit et push.

## Phase 5 — Clôture

- [x] **T025** `[P]` `frontend` — La page de démonstration.
  - **Test** — `demo/Demo.test.tsx` « chaque genre, chaque refus, contenus piégés ».
  - **Fichiers** — `demo/Demo.tsx`, `demo/Discussion.tsx`, `demo/samples.ts`. Données fictives, aucune requête.
  - **Dépend de T024. Exigence « Démonstration ».**
- [x] **T026** `[P]` `docs` — Les règles changées.
  - **Fichiers** — `docs/architecture.md`, `docs/conventions.md` (« en image »), `docs/backend/regles.md`, `docs/frontend/securite.md`, `structure.md`, `regles.md` ; une ligne dans la spec 025 pour ce que la 027 change. Écrire la limite « échelle écrite loin du nombre ». Le neuvième amendement de l'ADR-0002 est déjà ajouté.
  - **Dépend de T024.**
- [x] **T027** `docs` — Clôture, par l'agent principal.
  - **Parcours navigateur** — 360, 820 et 1 440 px, thèmes clair et sombre : contrastes, noms longs, arabe, quatre séries, courbe sur dix ans, bouton à 360 px. Regarder aussi la version construite (`pnpm build`), pour les couleurs.
  - **Vérification** — mise à jour avec `main`, puis `.\scripts\check.ps1` complet et vert, une seule fois. Résultat et écarts au Journal.
  - **Dépend de T025, T026.**

**Fin de spec** — commit et push, puis `/spec-verify 027`.

## Couverture

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T008, T009, T020 | AC-11 | T013 |
| AC-2 | T001, T012, T013, T019 | AC-12 | T017, T019 |
| AC-3 | T002 à T005 | AC-13 | T007, T009, T020 |
| AC-4 | T005, T019 | AC-14 | T001, T007, T014, T015, T019, T024 |
| AC-5 | T016, T017, T018, T020 | AC-15 | T016, T022 |
| AC-6 | T006, T016, T017, T018 | AC-16 | T002, T011, T023 |
| AC-7 | T006, T016, T017 | AC-17 | T010, T013 |
| AC-8 | T021 | AC-18 | T010 |
| AC-9 | T012, T013 | AC-19 | T007, T009, T010 |
| AC-10 | T012, T013 | | |

## Ordre et parallélisme

| Lot | Serveur | Interface |
|---|---|---|
| 1 | T001, T002, T003 et T012 : aucun fichier commun | T014, dès que `tables.cases.json` est écrit |
| 2 | T004 → T005 → T006 → T007 | T015 (après T001) → T016 → T017 → T018 → T019 |
| 3 | T008 → T009 → T010 → T011 → T013 | T020 |
| 4 | — | T021 (après T013) → T022 → T023 → T024 |
| 5 | T026 | T025 |
| 6 | T027, par l'agent principal | |

- Le serveur et l'interface avancent ensemble de T004 à T020 : aucun fichier commun, sauf `tables.cases.json` si un cas est corrigé.
- `lib/api.ts` est touché par T001 et T013, `api/routes/agents.py` par T008 et T013 : ces tâches se suivent.
- Si T013 est finie avant T020, T021 attend quand même : `ConversationLayout.tsx` est commun.

## Journal

### T001 à T007 — Le calcul pur (2026-12-25)

- **Tests** : rouges d'abord. Verts ensuite : 35 (`test_tables.py`), 186 (`test_numbers.py`), 138 (`services/test_answer_blocks.py`), 112 côté interface (`api`, `sse`, `useChat`, `ConversationLayout`), et 81 avec une base jetable pour les attentes changées. Ruff, mypy, types et lint verts.
- **Garde de T007, vue rouge** : texte de l'erreur journalisé au lieu de sa classe, 1 échec. Fichier rétabli, même empreinte (`58525428f83dc271`).
- **Deux lecteurs de tableaux** : en plus des 29 cas communs, comparés sur 12 000 textes tirés au hasard : 57 000 cases, dont 24 000 que le serveur dit lisibles, toutes identiques des deux côtés. Seuls le nombre de tableaux ou de lignes diffèrent parfois, sur des textes très abîmés : pas de graphique alors.
- **Temps**, PC peu chargé, médiane de neuf essais : 44 ms pour dix tableaux de 9 lignes et trente passages ; **98 ms pour dix tableaux de 30 lignes** (600 nombres), au-delà des 50 ms visés. Pire texte de 100 000 signes : 0,4 s, sous la seconde. PC chargé : deux à trois fois plus. Pour 1 000 000 signes de passages piégés, la limite du plan : 6 s ; hors de portée en pratique, car trente passages de 400 tokens font environ 50 000 signes.
- **Plus strict que le plan, jamais moins** : une date en lettres (« 15 janvier ») n'est pas un nombre ; « entre 10 et 12 M€ » donne aussi 10 M€ ; l'unité écrite dans le nom de la ligne compte aussi dans la réponse ; deux unités dans une même ligne et colonne qui se contredisent excluent ; centimes, points, trimestres, kg, km… sont des unités connues, donc contredisent ; un mot inconnu de la réponse (« 12 baux ») contredit une unité connue de la source (« 12 € »). Une même valeur est lue 200 fois au plus dans un passage.
- **Colonne qui mélange deux unités** (« 12 € » puis « 12 % ») : elle ne se dessine pas, et rien n'est dit, comme un tableau sans rien à dessiner. Seuls les indicateurs l'acceptent.
- **Champ `days`** : chaque date a `row`, `text` et `day` (`2024-01-01`). Des mois sans année sont placés en 2001 : seules les distances comptent.
- **Attentes changées** : `"blocks": []` dans `test_rag_agent.py`, `test_analyst_plan.py` et les exemples de l'interface. Dans `sse.test.ts`, le test « a malformed event is ignored whole » disait chaque champ de `final` obligatoire : il met `blocks` à part. L'exemple de `answer/keyboard.test.tsx` n'est pas changé : un champ absent est accepté.
- **Limites** : un mot inconnu du passage compte comme une unité absente, comme prévu : « 12 litres » justifie « 12 kg ». « Lot 12 200 € » se lit 12 200.

### T008 à T011 — Les sorties du serveur (2026-12-25)

- **Tests** : rouges d'abord (16 échecs, blocs vides), puis 24 verts dans `api/test_answer_blocks.py`. Ses sept sorties : `rag` direct et en flux, agent configuré, Analyste, workflow, texte à valider dans le flux et rouvert. Un agent configuré n'a qu'un flux, aucune réponse directe.
- **Test en plus** : `test_cut_answer_has_no_chart_for_its_last_table`, pour chaque sortie (AC-13).
- **Drive** : `test_excluded_document_leaves_no_trace` étendu, aucune attente retirée. En plus : une seule demande à Google par question.
- **Garde de T010, vue rouge** : nombres cherchés dans tous les passages donnés, 8 échecs, dont la source perdue et les numéros de source. Fichiers rétablis, mêmes empreintes (`58525428f83dc271`, `3508d783d6631397`). Le test Drive reste vert sous cette garde : le document exclu n'arrive jamais jusqu'aux passages donnés.
- **T011** : aucun code, comme prévu.

### T012 — En cours, arrêtée sur un point du plan (2026-12-25)

- **Fait** : `TABLE_RULE` et `build_messages(…, as_table)`, avec les deux tests de `test_rag_prompt.py`. Empreintes existantes inchangées.
- **À décider** : trois attentes à changer ne sont pas dans le tableau du plan. `api/test_workflow_approval.py::test_waiting_run_is_shown_with_what_is_set_aside` compare l'approbation en entier : rouge depuis T001 (`"blocks": []` en plus), non vu en phase 1. `agents/test_rag_graph.py::test_dependencies_live_in_context_not_state` liste les champs de `RagContext` ; `test_configured_agent_schemas.py::test_run_request_accepts_a_model_and_a_conversation` compare `ConfiguredRunRequest` en entier. Le champ `as_table`, voulu par P7, les casse forcément.

### T014 à T019 — Lire, comparer, dessiner, changer de vue (2026-12-25)

- **Tests** : rouges d'abord, puis 128 verts (`readAnswer`, `chartOf`, `charts/`, `TableBlock`, `Answer`) ; types et lint verts. Tous les cas communs passent, sans correction.
- **Garde de T015, vue rouge** : comparaison des cases retirée, 4 échecs sur 36. Fichier rétabli, même empreinte (`0fa8f58ef1d3d8a5`).
- **Fichiers en plus du plan** : `answer/answerBlocks.ts` (le contexte), `answer/QuotedNames.tsx`, `charts/parts.tsx`, `charts/signs.ts`, et `charts/blockFor.ts`, qui sert aux tests seulement.
- **Contrôle en plus** : un numéro de source d'un bloc doit être écrit, vérifié, dans le tableau affiché. Sinon, contenu invalide.
- **Barres** : seul le zéro est écrit sur l'échelle ; la plus petite et la plus grande valeur sont dans le résumé et à côté de leur barre.
- **Indicateurs sans barres** : leurs unités peuvent différer. Le résumé dit donc leur nombre, sans plus petite ni plus grande.
- **Couleurs** : contrastes d'au moins 3:1 calculés sur les deux fonds. Rien vu dans un navigateur : T027.
- **T024** : `TableBlock.tsx` importe encore `charts/Chart` directement. Un dessin en échec ramène au tableau, avec la phrase.
- **Test de durée fragile** : « textes hostiles » de `readAnswer.test.ts` (8 s au plus) a échoué deux fois sur ce PC chargé (8,1 et 9,1 s). Mesuré côte à côte, l'ancien lecteur prend le même temps.

### T020, T024 et T023 — Écrans, chargement à la demande, contenus piégés (2026-12-25)

- **Tests** : 178 verts dans les sept fichiers de T020, relancés après T024 ; 43 pour T024 (`build`, `TableBlock`, `Answer`) ; 19 dans `charts/`. Types et lint verts.
- **T020** : `DocumentAnswer` reste un seul composant ; le tableau vérifié est le même élément que celui du brouillon. « Accès retiré, depuis un graphique » est vert dès son premier lancement, car il passe par `Answer`, déjà fait en T019.
- **Données communes** : `CHARTED`, `CHARTED_BLOCKS` et `expectChart` dans `test/answer.ts`.
- **T024** : « Chargement… » pendant l'attente. Après un échec, le bouton essaie de nouveau de charger.
- **Poids** : 38 892 octets pour `Answer.tsx`, sous la borne de 40 000. Avec les dessins dans le premier fichier, il était de 41 018.
- **T023** : aucune correction nécessaire. Tests verts dès leur premier lancement, puis vus rouges (6 échecs) : caractères cachés laissés tels quels dans `chartOf.ts`, sens de lecture retiré de `charts/parts.tsx`. Fichiers rétablis, mêmes empreintes (`0fa8f58ef1d3d8a5`, `b5e3edd5b813d56d`).

### T025 — La page de démonstration (2026-12-25)

- **Tests** : 10 verts (`demo/Demo.test.tsx`, `demo/build.test.ts`), le nouveau vu rouge avant le code. Types et lint verts.
- **Exemples** : dix dessins, un contenu piégé et huit refus, en tête de page, avec leurs blocs fabriqués par la page (`blockFor`). `demo/build.test.ts` vérifie toujours que rien n'en part dans la version livrée.
- **Écart au plan** : les exemples sont dans un nouveau fichier, `demo/charts.ts`, et non dans `demo/samples.ts`, dont la liste sert aussi à trois autres tests. `demo/Discussion.tsx` n'a pas eu à changer.
- **Hors de la page** : « Dessin en échec » n'a pas d'exemple, car il dépend du réseau. À voir en coupant le réseau avant le premier « Voir en graphique ».
- Rien vu dans un navigateur : T027.

### T027 — Parcours dans un vrai navigateur, première partie (2026-12-25)

- **Vu dans Chrome**, page de démonstration, à 1 440, 820 et 360 px, clair et sombre : douze graphiques et trois vues en indicateurs. La page ne défile jamais à l'horizontale, aucun texte ne sort de son cadre, aucune requête extérieure ne part. Contenus piégés : du texte partout.
- **Dessin coupé du réseau** : la phrase et le tableau s'affichent, le focus reste sur le bouton, et un nouvel appui charge le graphique.
- **Corrigé** : un nom long était écrit en entier dans le titre et le résumé (FR-26 ; quinze lignes à 360 px). Il y est coupé à 60 signes, et reste entier dans le tableau. Test « un nom long est raccourci dans le titre et le résumé », vu rouge puis vert.
- **Reste** : le bouton « Répondre avec un tableau », la version construite, et les blocs du vrai serveur.

### T021, T022 et partie interface de T013 — « Répondre avec un tableau » (2026-12-25)

- **Tests** : 357 verts (`lib/api.test.ts`, tout `chat/`, `WorkflowLaunch`, `keyboard`, `demo/build`). Types et lint verts. Quatre nouveaux tests vus rouges avant le code ; « aucun bouton » des workflows est vert dès son premier lancement, car il prouve une absence.
- **T013, interface seulement** : `as_table: true` part si le bouton est activé, sinon le champ est absent. La case reste ouverte. Tant que le serveur n'a pas le champ, une question posée avec le bouton est refusée (422).
- **T021** : le bouton passe sur sa propre ligne quand le champ a moins de 512 px (`@container`), et pas seulement à 360 px : à 820 px, une source ouverte réduit aussi la place. Vu dans Chrome, thème sombre, de 360 à 820 px.
- **T022** : aucune correction nécessaire. Test vert dès son premier lancement, puis vu rouge par deux mutations : `aria-pressed` retiré, bouton de vue recréé à chaque changement. Fichiers rétablis, mêmes empreintes (`4c909ab8831e7d89`, `ac4bd552a5311ed7`).

### T027 — Parcours, deuxième partie : la Discussion, avec les blocs du serveur (2026-12-25)

- **Vu dans Chrome**, écran réel de l'agent Documents, à 1 280 (clair), 820 (sombre) et 360 px (clair). Le serveur est simulé, mais les blocs viennent du vrai `blocks_of`, sur un texte et trois passages fictifs. Les deux lecteurs sont d'accord : barres, courbe et indicateurs se dessinent.
- **Colonne calculée par le modèle** (« Coût total », absent des passages) : refusée, avec la phrase. « Loyer annuel » et « Charges » ne partagent pas un graphique : l'en-tête du premier dit « par an ».
- **Bouton** : atteint avec Tab, activé avec Espace, contour visible dans les deux thèmes. La demande porte `"as_table": true`, puis il se désactive. Aucun graphique dans le brouillon.
- **Source** ouverte depuis un graphique, à côté ou dessous selon la largeur. Aucun débordement, aucune requête extérieure, console vide.
- **Reste** : la version construite.

### T012, T013 et T026 — « Répondre avec un tableau », côté serveur, et les règles (2026-12-26)

- **Tests** : verts dans les sept fichiers de tests touchés (prompt, graphe, schémas, blocs, validation d'un workflow, Drive). ruff et mypy verts.
- **Garde de T013, vue rouge** : `StrictBool` remplacé par `bool`, 12 échecs (`"true"`, `1` et `0` acceptés). Le travail avait été interrompu pendant cette garde, avec la mutation en place : type rétabli, puis tests relancés (`43f928937b6e8434`).
- **Tests complétés** : un texte à valider porte `blocks`, vide sans tableau (`test_workflow_approval.py`).
- **T026** : règles écrites et comparées au code.

### T027 — Parcours, troisième partie : la version construite (2026-12-25)

- **Vu dans Chrome**, version construite (`pnpm build`) : les couleurs des graphiques sont bonnes dans les deux thèmes.
- **Reste** : la vérification complète.

### T027 — Vérification complète (2026-12-26)

- **Branche à jour avec `main`** (`ab9388f`, la 026). `check.ps1` complet lancé une fois, sur `d3ded81` : ruff, mypy (194 fichiers), base, rôles, base d'évaluation, **pytest vert** en trois parties (1 004, 3 586 et 1 290 tests, 55 sautés), lint et types verts.
- **Un échec, dans l'interface** : « textes hostiles » de `readAnswer.test.ts`. Mesuré seul, un paragraphe de 12 000 lignes courtes prend 2,5 à 8 s : avec les quatre extensions GFM réunies, micromark lit 6 000 lignes en 0,4 s et 12 000 en 6,5 s (`resolveAllText`). Le lecteur de la 025 avait le même défaut. Il échouait aussi avec le PC au repos, la suite entière tournant.
- **Correctif** (`79f1394`, `hostile.ts`) : au-delà de 3 000 lignes dans un même paragraphe, la réponse s'affiche en texte brut, sans être lue, comme pour les autres bornes. Deux motifs ajoutés au test (`a\n`, `xx a\n`) et un texte refusé. Vu rouge sans la borne, fichier rétabli (`25bdafd86a3437ef`).
- **Après le correctif**, seule l'interface a changé : lint, types et **les 82 fichiers de tests de l'interface relancés, verts** (1 678 tests). Le serveur n'a pas été relancé : aucun de ses fichiers n'a changé depuis `d3ded81`.

### Revue (2026-12-26)

- **Approuvée** : 19 critères sur 19 prouvés, aucun problème bloquant ni majeur (`review.md`).
- **Corrigés avant la fusion** : mineur 2, un test prouve que le compte des lignes repart à zéro après une ligne vide (vu rouge sans la remise à zéro, `hostile.ts` rétabli, `25bdafd86a3437ef`) ; mineur 3, documentation (`architecture.md`, `frontend/securite.md`, état de ce fichier).
- **Gardés comme limites connues** : mineurs 1, 4 et 5 (lignes de code et de tableau comptées ; `blocks_of` synchrone, 44 à 98 ms d'ordinaire ; `invokeAgent` sans `toAnswerBlocks`, qu'aucun écran n'utilise).
- **Après ces changements**, seule l'interface a changé : lint, types et les 82 fichiers de tests relancés, verts (1 679 tests). Le serveur reste celui de la vérification complète de `d3ded81`.
