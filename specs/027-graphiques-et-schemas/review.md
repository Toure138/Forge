# Revue : spec 027 — Graphiques dans les réponses

**Date** : 2026-12-26 · **Branche** : `feat/027-graphiques-et-schemas`, HEAD `8f14f92`, à jour avec `origin/main` (`ab9388f`, base de fusion identique).

**Résultat de `check.ps1`** : complet, lancé **une fois** sur `d3ded81`. Résultats : ruff vert ; mypy vert (194 fichiers) ; base, rôles et base d'évaluation verts ; pytest vert en trois parties (1 004, 3 586 et 1 290 tests, 55 sautés) ; lint et types de l'interface verts. **Un échec** : « textes hostiles » de `readAnswer.test.ts`, une borne de durée.
Depuis `d3ded81`, seuls `frontend/src/features/answer/hostile.ts`, `readAnswer.test.ts`, `spec.md` et `tasks.md` ont changé (`git diff --stat d3ded81 HEAD`). Aucun fichier du serveur n'a changé, donc ses résultats restent valables.
Après le correctif, d'après le Journal : lint, types et les 82 fichiers de tests de l'interface sont verts (1 678 tests). Relancé par la revue : `readAnswer.test.ts` et `Answer.test.tsx`, **69 tests verts** en 13 s.

**Verdict : APPROUVÉ**. Aucun problème bloquant ni majeur. Les points mineurs ci-dessous peuvent être corrigés avant la fusion, ou après.

## Critères d'acceptation

19 critères sur 19 sont prouvés par au moins un test qui vérifie vraiment le critère.

| AC | Tests (preuve) | Statut | Note |
|---|---|---|---|
| AC-1 | `backend/tests/api/test_answer_blocks.py::test_every_answer_on_documents_has_its_blocks` : sept sorties (`invoke`, `stream`, agent configuré, Analyste, workflow, texte à valider, texte rouvert), bloc comparé en entier ; `::test_assistant_has_none`. Interface : « Voir en graphique » dans `ChatPanel.test.tsx` (Assistant : aucun), `ConfiguredConversation.test.tsx` (Invité compris), `AnalystConversation.test.tsx`, `WorkflowResult.test.tsx`, `ApprovalStep.test.tsx` | ✅ | |
| AC-2 | `api/test_answer_blocks.py::test_without_the_button_nothing_changes` (`{}` et `as_table: false` donnent les mêmes messages, appels, réserves, coûts, texte et blocs ; Analyste identique même avec `true`) ; `::test_workflow_never_gets_the_table_rule` ; `::test_assistant_makes_nothing_of_as_table` ; empreinte `MESSAGES_FINGERPRINT` inchangée (`agents/test_rag_prompt.py::test_table_rule_is_fixed`) ; `lib/api.test.ts` « sans blocs » ; `TableBlock.test.tsx` « copie identique, avec et sans bloc » | ✅ | |
| AC-3 | `agents/test_numbers.py::test_every_line_of_the_table` : chaque ligne du tableau de P3, donc de FR-6 ; `services/test_answer_blocks.py::test_source_in_the_cell_the_row_or_the_header` (case, ligne, en-tête, priorité de la case, aucune source) ; `::test_unit_of_a_row_name_or_a_header_counts` (k€) | ✅ | |
| AC-4 | `services/test_answer_blocks.py::test_one_number_not_found_refuses_its_column` (seule la colonne fautive est dans `not_found`) ; `TableBlock.test.tsx` « colonne refusée : la phrase, sans détail » | ✅ | |
| AC-5 | `charts/Chart.test.tsx` : la source 2 s'ouvre depuis les barres, la courbe et les indicateurs (même `onCite` et même bouton de source que dans le texte) ; `chat/Sources.test.tsx` « accès retiré, depuis un graphique » | ✅ | Le test « accès retiré » utilise la source 1, pas la 2 : c'est le même chemin |
| AC-6 | `services/test_answer_blocks.py::test_views_of_each_table` (barres, courbe, indicateurs, années en première colonne, trimestres), `::test_two_units_never_share_a_chart` (une colonne sans unité reste seule) ; `Chart.test.tsx` « barres : titre, noms, valeurs écrites », « indicateurs… », « deux unités : la personne choisit la colonne » | ✅ | |
| AC-7 | `services/test_answer_blocks.py::test_absent_values_dates_and_totals` (case vide, « non trouvé », dates irrégulières, `**Total :**` absent des sources sans blocage) ; `charts/scale.test.ts` (zéro, négatifs, vraie distance) ; `Chart.test.tsx` « non renseigné, total signalé », « aucune graduation », « échelle dite » | ✅ | |
| AC-8 | `ChatPanel.test.tsx` « le bouton selon l'agent » ; `ConfiguredConversation.test.tsx` « pour Dave aussi » ; `ConversationLayout.test.tsx` « activé pour une question, puis désactivé ; gardé après un refus de dépense » (corps des requêtes vérifiés) ; `WorkflowLaunch.test.tsx` « aucun bouton » | ✅ | |
| AC-9 | `agents/test_rag_graph.py::test_table_rule_in_every_writing_and_nowhere_else` (première question, suite, seconde recherche après `[NOT_FOUND]` ; consigne absente des reformulations et de l'état) ; `api/test_answer_blocks.py::test_table_rule_is_paid_and_never_kept` (réserve plus grande de la taille exacte de la consigne, coût réel sous la réserve, question enregistrée seule, suite sans consigne, même nombre d'appels) | ✅ | |
| AC-10 | `agents/test_rag_prompt.py::test_table_rule_is_fixed` (empreinte, version) ; `::test_hostile_texts_never_enter_the_table_rule` (question, document, tour passé, instructions) ; `api/test_answer_blocks.py::test_as_table_is_true_or_false_only` (`"oui"`, `"true"`, texte, `1`, `0`, `null`, liste donnent un 422 sur quatre agents, sans modèle construit ni conversation créée) | ✅ | |
| AC-11 | `api/test_answer_blocks.py::test_button_never_changes_the_checks` : phrase, « non trouvé » avec un tableau, chiffres absents ; trois sorties, avec et sans le bouton | ✅ | |
| AC-12 | `TableBlock.test.tsx` « tri, vue, copie, export, retour » ; `Chart.test.tsx` « une courbe garde l'ordre des dates » | ✅ | |
| AC-13 | `services/test_answer_blocks.py::test_last_table_of_a_cut_answer_has_none` ; `api/test_answer_blocks.py::test_cut_answer_has_no_chart_for_its_last_table` (sept sorties, workflow compris) ; `ConversationLayout.test.tsx` « aucune vue pendant l'arrivée, après un arrêt ou une coupure » | ✅ | Le cas « en erreur » n'a pas de test d'interface à part. Il suit le même chemin qu'une coupure : aucun `final`, donc aucun `blocks`. La propagation de `truncated` des textes précédents d'un workflow a été vérifiée dans `agents/workflow/graph.py:202` |
| AC-14 | `chartOf.test.ts` (35 contenus invalides, limites, désaccords) ; `Answer.test.tsx` « un bloc refusé entre deux blocs valides » (9 cas, dessin en échec compris) ; `services/test_answer_blocks.py::test_limits_and_the_eleventh_table` ; `lib/api.test.ts` « un bloc mal formé ne fait jamais perdre la réponse », « dix blocs au plus » | ✅ | |
| AC-15 | `answer/keyboard.test.tsx` « demander un tableau, changer de vue, choisir, ouvrir une source, revenir » (`aria-pressed`, nom et résumé de la figure, Échap) ; `Chart.test.tsx` « nom, résumé, un signe par série » | ✅ | Le focus visible ne se teste pas dans jsdom. Il a été vu dans Chrome, dans les deux thèmes (Journal de T027) |
| AC-16 | `Chart.test.tsx` « contenus piégés : du texte, aucune requête » (en-tête, nom et unité, dans les trois vues ; `fetch` jamais appelé ; aucun attribut piégé) ; « noms longs et noms en arabe » ; `api/test_answer_blocks.py::test_false_block_creates_nothing` (document, question, instructions et réponse, en texte et en code) | ✅ | |
| AC-17 | `api/test_drive_intersection.py::test_excluded_document_leaves_no_trace` : quatre chemins sans le bouton, trois avec ; mêmes blocs sur les deux bases, colonne du nombre secret dans `not_found`, une seule demande à Google ; `api/test_answer_blocks.py::test_lost_source_reads_as_a_forgotten_one` | ✅ | |
| AC-18 | `api/test_answer_blocks.py::test_guest_gets_the_same_blocks_without_any_name` : texte brut de la réponse HTTP pour Eve et Dave, ni passage, ni document, ni base, ni nombre non cité | ✅ | |
| AC-19 | `api/test_answer_blocks.py::test_blocks_are_neither_stored_nor_logged` : réponse terminée, bloc refusé, `blocks_of` en panne avec le texte dans l'exception, `final` en échec ; toute la base relue, journaux de la plateforme et de SQLAlchemy compris ; `::test_reopened_text_makes_its_blocks_again` ; `::test_reopened_text_out_of_reach_shows_nothing` | ✅ | |

**Tâches** : les 27 cases de `tasks.md` sont cochées. Les quatre gardes du plan ont été vues rouges, puis rétablies avec vérification d'empreinte : T007, T010, T013 et T015 (Journal).
**Code et plan** : le code suit le plan.
- Les fichiers sont ceux qui étaient prévus. Les écarts sont notés au Journal : `answerBlocks.ts`, `QuotedNames.tsx`, `charts/parts.tsx`, `signs.ts`, `blockFor.ts` et `demo/charts.ts`.
- Le contrat est le même des deux côtés : les champs `blocks` de `RagResult`, `RagFinal`, `AnalysisFinal`, `WorkflowApproval` et `WorkflowFinal`, et `as_table: StrictBool` sur `RunRequest` et `ConfiguredRunRequest`. Ils ont leur miroir dans `api.ts` et passent par `toAnswerBlocks`, `getWorkflowRun` compris.
- Il n'y a aucune nouvelle route, migration, dépendance ni variable d'environnement.

## Constitution

| Principe | Constat |
|---|---|
| III. Pas de vrai LLM | Respecté : `FakeModels` et `RecordingModels` partout, faux Drive, prix connus. Aucun test `live` ni `models` |
| V. Un seul chemin vers le modèle | Respecté : aucun modèle construit hors de `get_chat_model`. La consigne passe par `build_messages` |
| IV. Prompts versionnés | Respecté : `TABLE_RULE` est fixe, versionné (`table-rule-v1`) et protégé par une empreinte. Les empreintes existantes n'ont pas changé |
| VI. Contrat API | Respecté : schémas et `api.ts` changent dans les mêmes tâches. Le protocole SSE est décrit dans `docs/architecture.md`, en partie seulement (voir mineur 3) |
| VII. Simplicité | Respecté : aucune dépendance ajoutée (`package.json`, `pyproject.toml`, fichiers de verrouillage inchangés). Les dessins sont en HTML, CSS et SVG |
| VIII. Observabilité | Respecté : une panne de `blocks_of` journalise la classe de l'erreur seulement (`services/answer_blocks.py:81`) |
| IX. Sécurité | Respecté : `as_table` est strict (422). Aucun secret. Pas de `dangerouslySetInnerHTML`, `<img>`, `<a>` ni `url()` ajoutés |
| X, XI. Isolation, privilèges | Respecté : aucune requête SQL ajoutée. Seuls les passages **cités** et déjà vérifiés sont lus (`blocks_of` reçoit les `Citation` de la réponse vérifiée) |
| XII. Documents = données | Respecté : un bloc ne vient que du calcul du serveur. Un faux bloc dans un document, une question ou des instructions reste du texte (prouvé par AC-16) |
| IV. Validation humaine | Sans objet : aucune action irréversible ajoutée |

Aucun écart.

## Problèmes

### Bloquant

Aucun.

### Majeur

Aucun.

### Mineur

1. **Le correctif de `hostile.ts` est sain, mais un peu trop large.** `frontend/src/features/answer/hostile.ts:13,34-36`.
   - **Pourquoi il est sain** :
     - il ajoute une borne de la même famille que les autres, mesurée (0,4 s pour 6 000 lignes, 6,5 s pour 12 000) et placée avec une marge (3 000) ;
     - il donne le même résultat que les autres refus : un texte brut affiché en entier ;
     - il a été vu rouge sans la borne ;
     - le test « une longue réponse ordinaire n'est jamais refusée » reste vert ;
     - il protège aussi la page contre un document piégé qui dicterait un paragraphe interminable.
   - **Son effet de bord** : le compteur compte toutes les lignes non vides qui se suivent, celles d'un bloc de code et les lignes d'un tableau comprises. Plus de 3 000 lignes de code (ou de lignes d'un tableau) sans aucune ligne vide, en moins de 100 000 signes, font donc afficher **toute** la réponse en texte brut.
   - **Son impact** : c'est rare (lignes de 33 signes en moyenne), et cela dégrade l'affichage sans rien fausser. Les blocs de graphiques de cette réponse sont alors ignorés, faute de tableau lu, comme prévu par P2.
2. **Le retour à zéro du compteur n'est pas testé.** `readAnswer.test.ts:203`. Si l'on oubliait `lines = 0` à la ligne vide (`hostile.ts:34`), aucun test ne le verrait : la longue réponse ordinaire du test suivant a moins de 3 000 lignes en tout. Il manque un cas « deux paragraphes de 3 000 lignes, séparés par une ligne vide : lus ».
3. **La documentation n'est pas tout à fait à jour.**
   - `docs/architecture.md:308-309` : les lignes `approval` et `final` des workflows ne citent pas `blocks`. Les lignes `rag` et Analyste le font, et le paragraphe « Graphiques d'une réponse » le dit.
   - `docs/architecture.md:516` : la feuille de route dit encore « **en cours (027)** ».
   - `docs/frontend/securite.md:23` : la liste des textes hostiles ne cite pas la nouvelle borne (« des milliers de lignes dans un même paragraphe »).
   - `specs/027-graphiques-et-schemas/tasks.md:3` : l'état dit encore « prêt à implémenter ».
4. **`blocks_of` tourne de façon synchrone dans la boucle d'événements**, et pour l'Analyste, pendant la transaction d'écriture. Lieux : `api/routes/agents.py:1671-1674` et `:1999`, `api/analysis_runs.py:507`, `api/workflow_streams.py:199` et `:463`.
   - **Coût mesuré** : de 44 à 98 ms en temps normal, 0,4 s pour le pire texte. C'est accepté par la précision 11.
   - **Borne théorique** : la limite de 1 000 000 signes de passages correspond à environ 6 s mesurées (Journal de T001 à T007). Pendant ce temps, toutes les requêtes du processus attendent.
   - **Pourquoi c'est mineur** : il faut que la réponse cite des centaines de passages longs dans ses tableaux. C'est hors de portée d'une conversation (environ 50 000 signes), moins certain pour une Analyste qui cite beaucoup de documents.
5. **`invokeAgent` ne relit pas `blocks`.** `frontend/src/lib/api.ts:2288-2300` renvoie le JSON de `/invoke` sans passer par `toAnswerBlocks`, alors que le type `RagResult.blocks` admet des blocs « invalides ». Aucun écran n'utilise `invokeAgent` aujourd'hui : il n'y a pas d'effet visible.

## Ce qui reste connu (sans défaut)

- **Limites écrites et acceptées** :
  - une échelle écrite loin du nombre (« montants en milliers d'euros » dans un titre) n'est pas vue ;
  - un mot inconnu du passage compte comme une unité absente (« 12 litres » justifie « 12 kg ») ;
  - un petit nombre peut être retrouvé par hasard ;
  - « $1,234 » est toujours exclu, ce qui donnera peu de graphiques pour les documents anglais.
- **Plus strict que le plan, jamais moins** : ces écarts sont listés au Journal de T001 à T007. Une colonne qui mélange deux unités n'est pas dessinée, sans phrase.
- **Une panne de `blocks_of` retire tous les blocs de la réponse**, pas seulement celui du tableau fautif. C'est le choix du plan (P1), sans danger : le texte reste.
- **Non mesuré** : la qualité des réponses avec le bouton. Il faudrait une campagne payante, avec l'accord de l'utilisateur, et elle ne conditionne pas la clôture.
- **« Dessin en échec »** n'a pas d'exemple dans la page de démonstration, car il dépend du réseau. Il a été vu dans Chrome, réseau coupé.

## Recommandations

- Corriger les mineurs 2 et 3 avant la fusion : un test et quelques lignes de documentation, sans changement de comportement.
- Mineur 1 : envisager de ne pas compter les lignes d'un bloc de code délimité dans `MAX_PARAGRAPH_LINES`. Il faudrait d'abord mesurer que micromark y reste linéaire.
- Mineur 4 : si l'Analyste cite un jour beaucoup de passages, passer `blocks_of` dans `asyncio.to_thread`, ou abaisser `MAX_PASSAGES_LENGTH`, par exemple à 200 000 signes.
- Si du code change pour ces corrections, relancer le `check.ps1` complet avant la fusion, comme le veut la règle. S'il s'agit seulement de documentation et d'un test de l'interface, le fichier de test touché, le lint et les types suffisent avant de relancer ce `check.ps1` complet sur le code fusionné.
- Statut : la spec peut passer en `status: done`. **Je ne l'ai pas modifiée**, car la consigne de cette revue limitait l'écriture à `review.md`. Le changement est laissé à l'agent principal.
