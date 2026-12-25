# Tâches de la spec 026 — Sources plus riches et état des étapes

**État** : terminée. 28 tâches, dont 4 corrections après la revue. [Spec](spec.md) · [Plan](plan.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push, rien de plus. `check.ps1` complet : une seule fois, en T023, jamais par un sous-agent.
- **Garde** : mutation temporaire qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Il y en a cinq, seulement celles nommées ici.
- `[P]` : aucun fichier commun avec les autres `[P]` de la même phase. Jamais deux `pytest` en même temps.
- **Attentes qui changent** : seulement celles du tableau « Tests existants dont l'attente change » du plan. Toute autre différence est un défaut.
- **Interdits** : modifier une consigne de modèle ; ajouter une migration, une route, un droit ou une dépendance ; écrire `dangerouslySetInnerHTML`. Si l'un semble nécessaire, s'arrêter : le plan est faux.
- Textes, noms et adresses fictifs. Aucun modèle payant, aucun test `live`, aucun vrai Drive.
- Tests du backend sous `backend/tests/`. Fichiers du frontend sous `frontend/src/features/`, sauf `lib/`, `test/` et `demo/`, sous `frontend/src/`.
- **Branche** : `feat/026-sources-et-etapes`, créée depuis `main` une fois la 025 **et** la clôture de la 006 fusionnées. Relire alors `Citations.tsx`, `ConversationLayout.tsx` et `test_drive_intersection.py`, qui ont pu bouger depuis le plan.

## Phase 1 — Le serveur

- [x] **T001** `backend` — Une seule fonction pour les sources montrées.
  - **Tests** — `api/test_shown_sources.py::test_base_name_for_members_only` (Alice, Carole et Eve ; un Propriétaire non membre et une autre organisation n'ont rien), `::test_guest_never_receives_the_base_name` (Dave, lecteur de la base), `::test_base_name_needs_the_membership_of_the_moment`. Ici, la fonction seule.
  - **Fichiers** — `schemas/search.py` (`CitedSource`, `Citation`), `services/shown_sources.py`, le test ; `tests/run_parts.py` (`SECURITY`).
  - **Garde** — condition `knowledge_bases:use` retirée de `shown_sources`.
  - **Dépend de** : rien. **FR-5. AC-4.**
- [x] **T002** `backend` — La Discussion : nom de la base en plus, texte des passages en moins.
  - **Tests** — `api/test_shown_sources.py` : les deux premiers tests de T001 passent aussi par le `rag` et un agent configuré, réponse directe et flux, sur le texte brut de la réponse HTTP ; `::test_no_passage_text_is_sent_with_an_answer` (phrase témoin dans un passage cité et dans un passage non cité) ; `::test_base_name_is_neither_stored_nor_logged` ; `lib/api.test.ts` « sans nom de base ni statut », pour le nom.
  - **Fichiers** — `schemas/agents.py`, `routes/agents.py`, `lib/api.ts` ; types dans `Citations.tsx`, et exemples de `test/`.
  - **Attentes changées** — `test_rag_agent.py`, `test_conversation_persistence.py`, `test_configured_agent_guests.py`, `test_configured_agent_runs.py`, `test_kb_admin.py`, `test_search.py` ; `tests/live/test_rag_live.py`, corrigé sans être lancé.
  - **Garde** — `text` laissé dans `CitedSource`.
  - **Dépend de T001. FR-5, FR-6, FR-14. AC-4, AC-5, AC-13.**
- [x] **T003** `backend` — Même chose pour l'Analyste et les workflows.
  - **Tests** — `api/test_shown_sources.py`, mêmes tests : résultat de l'Analyste, résultat d'un workflow, texte à valider (flux et réouverture) ; `::test_failed_name_reading_keeps_a_paid_end` (panne de lecture : la fin est écrite, sans nom).
  - **Fichiers** — `schemas/analyses.py`, `schemas/workflows.py`, `analysis_runs.py`, `workflow_streams.py`, `lib/api.ts` ; type dans `WorkflowRun.tsx`.
  - **Attentes changées** — `test_workflow_runs.py` ; `tests/live/workflow_trial.py`, corrigé sans être lancé.
  - **Dépend de T002. FR-5, FR-6. AC-4, AC-5.**
- [x] **T004** `backend` — Le nom de la base à l'ouverture d'un passage.
  - **Test** — `api/test_shown_sources.py` : ouverture en Discussion, avec l'Analyste et dans un workflow ; nom pour Eve, rien pour Dave ; accès retiré : ni nom ni texte.
  - **Fichiers** — `services/conversations.py`, `routes/workflow_runs.py`.
  - **Dépend de T003. FR-5, FR-7. AC-4, AC-6.**
- [x] **T005** `agent` — « Passée », sans la cause.
  - **Tests** — `agents/test_rag_graph.py::test_skipped_step_is_told_without_its_cause` (chaque cas de P3 ; seules clés envoyées : `name` et `status`) ; `api/test_model_choice.py::test_tool_events_carry_no_content` (outil réussi, en erreur, inconnu ; phrase témoin dans l'appel et la réponse) ; `lib/api.test.ts` « sans nom de base ni statut », pour le statut.
  - **Fichiers** — `rag/graph.py`, `routes/agents.py` (événement `tool`), `lib/api.ts`.
  - **Garde** — classe de l'erreur ajoutée à l'événement `skipped`.
  - **Dépend de T002** (mêmes fichiers). **FR-10, FR-13, FR-14. AC-10, AC-12, AC-13.**
- [x] **T006** `backend` — Rien ne trahit un document Drive exclu.
  - **Tests** — `api/test_drive_intersection.py::test_excluded_document_leaves_no_trace`, étendu : seconde recherche, panne de Google, étapes et états comparés, au nom de la base près ; `api/test_drive_documents.py::test_drive_link_after_a_withdrawn_share` (partage retiré, 5 minutes passées : refus, sans identifiant).
  - **Fichiers** — ces deux tests seulement. Si l'un échoue, c'est une fuite : s'arrêter et prévenir.
  - **Dépend de T005. FR-8, FR-9. AC-7, AC-8.**

**Fin de phase 1** — commit et push.

## Phase 2 — Les fonctions pures de l'interface

- [x] **T007** `[P]` `frontend` — L'état de chaque étape.
  - **Test** — `chat/steps.test.ts` « chaque fin donne chaque état » (tableau de P3) ; « même outil de suite : une étape et un nombre ».
  - **Fichiers** — `chat/steps.ts`.
  - **Dépend de T005. FR-10, FR-12. AC-10, AC-12.**
- [x] **T008** `[P]` `frontend` — Les sources par document.
  - **Test** — `chat/groupSources.test.ts` « cinq sources, trois documents, deux de même nom ».
  - **Fichiers** — `chat/groupSources.ts`.
  - **Dépend de T002. FR-4. AC-3.**
- [x] **T009** `[P]` `frontend` — L'ordre des lignes d'un tableau.
  - **Tests** — `answer/tableSort.test.ts` « chaque ligne de FR-17, vides, tirets seuls, égalités, retour » (`-`, `–`, `—`, et `— [1]` ; `1 234 €` après `999 €` malgré un tiret ; `-5 %` reste un nombre) ; « textes hostiles ».
  - **Fichiers** — `answer/tableSort.ts`.
  - **Dépend de** : rien. **FR-16, FR-17. AC-14.**

**Fin de phase 2** — commit et push.

## Phase 3 — Les étapes à l'écran

- [x] **T024** `agent` — Deux restes de la 025 (revue, problèmes A et B). À faire avec la phase 2, sans attendre.
  - **Règle** — un `$$…$$` sur plusieurs lignes commence sa ligne **et** : le premier `$$` y est seul, ou la formule a `\`, `^`, `_` ou `=`. Ainsi `- $$ : Le Zinc` suivi de `- $$ : La Table`, et deux lignes `$$ | Zinc`, restent du texte (025, FR-19). Limite gardée et écrite dans le plan de la 025 : `| $$ | n = 4 | $$ |`.
  - **Tests** — cas écrits à la main dans `answer/zones.cases.json`, lus par `agents/test_zones.py` et `zones.test.ts`.
  - **Fichiers** — `rag/zones.py`, `answer/zones.ts`, `zones.cases.json`. La mesure dans Chrome de la pire réponse de formules (primes, lignes `\\`) se fait en T023, PC au repos ; si la page bloque plus d'une seconde, compter ces signes dans `hostile.ts`.
  - **Dépend de** : rien.
- [x] **T010** `frontend` — La liste des étapes.
  - **Tests** — `chat/Steps.test.tsx` « seule une étape terminée a une coche » ; « repliées à la fin, dépliées après un échec ou un arrêt » ; « outils de l'assistant en français, répétés, inconnus, `constructor` ».
  - **Fichiers** — `chat/Steps.tsx`, `lib/assistantTools.ts`, `layout/Icon.tsx` (deux signes). Les phrases disent déjà « source » : « Vérification des sources ».
  - **Dépend de T007. FR-10 à FR-13. AC-10, AC-11, AC-12.**
- [x] **T011** `frontend` — Les étapes dans la Discussion, et leur annonce.
  - **Tests** — `chat/useChat.test.tsx` « étapes : fin, échec, coupure et arrêt » ; `chat/ConversationLayout.test.tsx` « sans étapes : rien de vide » ; « annonce de chaque étape ».
  - **Fichiers** — `chat/useChat.ts` (`tools` devient `steps`), `ConversationLayout.tsx`, `ConversationFrame.tsx`.
  - **Attentes changées** — `ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx` : lignes d'étapes seulement.
  - **Dépend de T010. FR-10, FR-11, FR-14. AC-10, AC-13, AC-17.**

**Fin de phase 3** — commit et push.

## Phase 4 — Les sources

- [x] **T012** `frontend` — « Source » partout à la place de « citation ».
  - **Tests** — `lib/errors.test.ts` « aucun message ne dit citation » ; `audit/AuditLogPanel.test.tsx` ; `chat/AnalystConversation.test.tsx` « vérification des sources » ; « Ouvrir la source n » dans le test de chacun des cinq écrans.
  - **Fichiers** — les textes du tableau « Mots » (P5) : `CitationButton.tsx`, `Citations.tsx`, `AnalysisProgress.tsx`, `lib/errors.ts`, `lib/knowledgeBases.ts`, `audit/auditFormat.ts`. Remplacement mécanique dans les tests. Noms du code, contrat et clés d'audit inchangés.
  - **Dépend de T011. FR-20. AC-18.**
- [x] **T013** `[P]` `frontend` — Liste ouverte, passage choisi, documents refusés.
  - **Tests** — `chat/useCitationViewer.test.tsx` « liste, passage, retour, fermeture : le focus revient » ; « un refus tardif compte, une panne ne retire rien ; une réussite rend les informations ».
  - **Fichiers** — `chat/useCitationViewer.ts`. Ajouts seulement : `Citations.tsx` marche encore jusqu'à T018.
  - **Garde** — refus tardif ignoré.
  - **Dépend de T012. FR-3, FR-7. AC-2, AC-6.**
- [x] **T014** `[P]` `frontend` — Le passage, et le document d'origine.
  - **Tests** — `chat/Passage.test.tsx` « télécharger ou ouvrir dans Drive » (Dave n'a aucun des deux ; refus de Drive : message, aucune adresse) ; « nom de la base au-dessus du passage, sauf s'il manque ».
  - **Fichiers** — `chat/Passage.tsx`, `drive/OpenInDrive.tsx` (couleurs de Forge).
  - **Dépend de T004, T012. FR-5, FR-9. AC-4, AC-8.**
- [x] **T015** `frontend` — Le bouton et la liste.
  - **Tests** — `chat/Sources.test.tsx` « bouton et nombre, liste fermée, aucun bouton sans source » ; « aucun texte de passage dans la liste » ; « refus ou suppression : le document disparaît de toutes ses lignes, puis revient » ; « noms piégés : texte brut, aucune requête ».
  - **Fichiers** — `chat/Sources.tsx`.
  - **Dépend de T008, T013, T014. FR-1, FR-4 à FR-7. AC-1, AC-5, AC-6, AC-9.**
- [x] **T016** `frontend` — Volet sur grand écran, liste sur téléphone.
  - **Tests** — `chat/Sources.test.tsx` « grand écran : liste, passage, retour, Échap » ; « téléphone : la liste, avec le passage sous sa ligne » ; « une seule réponse ouverte » ; « le seuil est celui de `index.css` ».
  - **Fichiers** — `chat/Sources.tsx`, `chat/useIsWide.ts`, `test/setup.ts` (faux `matchMedia`).
  - **Dépend de T015. FR-2, FR-3. AC-2.**
- [x] **T017** `frontend` — Brancher la Discussion.
  - **Tests** — `chat/ChatPanel.test.tsx` « Sources (5), liste fermée ; aucun bouton avec l'assistant » ; `chat/ConfiguredConversation.test.tsx` « Invité : aucun nom, aucune place vide ».
  - **Fichiers** — `ConversationLayout.tsx`.
  - **Dépend de T016. FR-1, FR-5. AC-1, AC-4.**
- [x] **T018** `frontend` — Brancher l'Analyste et les workflows.
  - **Tests** — `chat/AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx`, `workflows/ApprovalStep.test.tsx` « Sources (5), liste fermée ».
  - **Fichiers** — `AnalysisResult.tsx`, `WorkflowResult.tsx`, `ApprovalStep.tsx` ; supprimer `Citations.tsx` et son test, après avoir vérifié que chaque cas est repris, Échap depuis la liste compris (025, FR-33).
  - **Dépend de T017. FR-1. AC-1.**

**Fin de phase 4** — commit et push.

## Phase 5 — Tableaux et clôture

- [x] **T019** `frontend` — Trier un tableau.
  - **Tests** — `answer/TableBlock.test.tsx` « tri de toutes les lignes, sources comprises, seulement une fois terminé » (plus de 50 lignes) ; « copie et export dans l'ordre affiché » (tirets gardés ; la réponse entière garde l'ordre d'origine).
  - **Fichiers** — `answer/TableBlock.tsx`. Attente changée : case d'angle dans `Answer.test.tsx`.
  - **Garde** — tri fait après la coupe à 50 lignes.
  - **Dépend de T009, T012. FR-15, FR-16, FR-18. AC-14, AC-15.**
- [x] **T020** `frontend` — Notes de bas de page et clavier.
  - **Tests** — `answer/sources.test.tsx` « une note de bas de page reste du texte » (une seule source dans la liste) ; `answer/keyboard.test.tsx` « sources, étapes et tri au clavier » (focus stable à l'arrivée d'une étape).
  - **Fichiers** — ces tests. Aucun code attendu pour la note ; pour le clavier, corrections dans `Sources.tsx`, `AnswerSteps.tsx` ou `TableBlock.tsx`.
  - **Dépend de T018, T019. FR-3, FR-15, FR-19. AC-16, AC-17.**
- [x] **T021** `frontend` — La page de démonstration.
  - **Test** — `demo/Demo.test.tsx` « liste, chaque état d'une étape et tri ».
  - **Fichiers** — `demo/Demo.tsx`, `demo/samples.ts`. Réponse du serveur simulée dans la page, sans réseau.
  - **Dépend de T020. Exigence « Démonstration » ; montre AC-2, AC-10 et AC-14.**
- [x] **T022** `docs` — Les règles changées.
  - **Fichiers** — `docs/architecture.md` (contrat, `skipped`), `docs/frontend/` et `docs/backend/` (fichiers listés dans le plan), huitième amendement de l'ADR-0002 (déjà ajouté) ; une ligne « remplacé par la 026 » dans les specs 004, 006 et 025.
  - **Dépend de T021.**
- [x] **T023** `docs` — Clôture, par l'agent principal.
  - **Parcours navigateur** — page de démonstration à 360, 820 et 1 440 px, thèmes clair et sombre : nom très long, écran tourné avec un passage ouvert, étapes qui se replient sans saut de page. Le volet est vu sur les cinq écrans, avec un modèle factice.
  - **Vérification** — mise à jour avec `main`, puis `.\scripts\check.ps1` complet et vert, une seule fois. Résultat et écarts au Journal.
  - **Dépend de T022.**

**Fin de spec** — commit et push, puis `/spec-verify 026`.

### Corrections après la revue (2026-12-25)

- [x] **T025** `backend` — Les deux contre-épreuves de `evaluations/test_campaign.py` : le texte d'un passage, jamais dans la liste des sources, toujours à l'ouverture.
- [x] **T026** `frontend` — Le coût de dessin d'une formule, sur tout ce que KaTeX accepte (`answer/hostile.ts`, `answer/mask.test.ts`).
- [x] **T027** `docs` — Spec, plan et `docs/frontend/securite.md` corrigés.
- [x] **T028** `frontend` — Le coût d'une définition de formule : un seul calcul, partagé par `answer/hostile.ts` et `answer/katex.ts`.

## Couverture

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T015, T017, T018 | AC-10 | T005, T007, T010, T011 |
| AC-2 | T013, T016 | AC-11 | T010 |
| AC-3 | T008 | AC-12 | T005, T007, T010 |
| AC-4 | T001 à T004, T014, T017 | AC-13 | T002, T005, T011 |
| AC-5 | T002, T003, T015 | AC-14 | T009, T019 |
| AC-6 | T004, T013, T015 | AC-15 | T019 |
| AC-7 | T006 | AC-16 | T020 |
| AC-8 | T006, T014 | AC-17 | T011, T020 |
| AC-9 | T015 | AC-18 | T012 |

## Ordre et parallélisme

| Lot | Tâches |
|---|---|
| Serveur, à la suite | T001 → T002 → T003 → T004 ; T005 → T006 |
| En parallèle | T007, T008, T009, T024 ; T009 peut commencer dès le début |
| Étapes, puis mots | T010 → T011 → T012 |
| Sources | T013 et T014 en parallèle → T015 → T016 → T017 → T018 |
| Fin | T019 → T020 → T021 → T022 → T023 |

T005 passe après T004 si un seul agent travaille sur le serveur : `lib/api.ts` et `routes/agents.py` sont communs.

## Journal

### T009 — Le tri (2026-12-25)

- **Fichiers** : `answer/tableSort.ts` et son test, 16 verts. `sortedRows` rend les places des lignes, pas les lignes : `TableBlock` garde ainsi la clé de chacune.
- **Unités** : comparées telles qu'écrites. « 1 jour » et « 2 jours » n'ont pas la même : la colonne est lue comme un texte, où les nombres se suivent quand même.

### T024 — Les prix en début de ligne (2026-12-25)

- **Tests** : rouges dans les deux lecteurs (listes et lignes de tableau), puis verts ; 500 tests de `answer/` verts, ruff, mypy, lint et types aussi.
- **Attente changée** : la formule « a block in a formula never closed » commence maintenant par `$$` seul sur sa ligne.
- **À relancer** : `agents/test_blocks_write.py`, qui demande la base, occupée par la vérification de la 006.

### T001 à T005 — Le serveur (2026-12-25)

- **Tests** : ceux des tâches et ceux dont l'attente change, verts avec base ; ruff, mypy, types et lint verts.
- **Gardes vues rouges**, fichiers rétablis à la même empreinte : `knowledge_bases:use` retirée de `shown_sources`, 2 échecs ; `text` laissé dans `CitedSource`, 10 échecs.
- **Deux autres attentes changées, trouvées en lançant** : `test_configured_agent_logs.py` lit le passage en ouvrant la source, puisque la réponse ne l'apporte plus ; `test_drive_intersection.py::test_excluded_document_leaves_no_trace` compare les réponses au nom de la base près, comme T006 le dit.
- **Garde de T005, vue rouge** : classe de l'erreur ajoutée à l'événement `skipped` de la recherche (`rag/graph.py`) ; `test_skipped_step_is_told_without_its_cause[vector of the question]` échoue. Fichier restauré, même empreinte (`6030afb2…`). Sans le code de T005, huit cas sur neuf échouent ; le neuvième, « même question », n'attend aucun `skipped`.
- **Droits relus** : `shown_sources` relit aussi la permission `knowledge_bases:use` au moment d'envoyer, pas seulement l'appartenance.
- **Panne de lecture du nom** : tolérée partout (point de reprise dans la transaction), pas seulement pour un workflow. Le journal ne reçoit que la classe de l'erreur.
- **Attentes changées hors du tableau du plan** : `api/test_workflow_approval.py` et `ingestion/test_search_backfill.py`, qui comparaient la source envoyée et la source ouverte ; `lib/sse.test.ts`. Même raison : plus de `text`, un nom en plus.

### T007 et T008 — États des étapes, sources par document (2026-12-25)

- **Fichiers** : `chat/steps.ts`, `chat/groupSources.ts` et leurs tests, 5 verts.
- **Plusieurs outils à la fois** : un modèle peut en demander deux d'un coup. Le début de l'un ne termine donc pas l'autre ; chacun reste « en cours » jusqu'à sa propre fin.

### T010 à T012 — Étapes à l'écran, « source » partout (2026-12-25)

- **Tests** : rouges d'abord, puis verts : 245 tests de `chat/`, 406 pour les autres fichiers touchés ; types et lint verts.
- **Nom changé** : `chat/AnswerSteps.tsx` et son test, au lieu de `Steps.tsx`. Sous Windows, `./Steps` et `./steps` désignent le même fichier. T020 et T022 : lire `AnswerSteps.tsx`.
- **En plus du plan** : `chat/useAnnouncement.ts`. Il dit chaque étape qui change, une seule fois, puis où en est la réponse, dans la zone qui existe. `ConversationFrame.tsx` ne change que d'un commentaire. Les phrases et les mots des états sont dans `steps.ts`.
- **Coupure avant le premier mot** : l'outil reste affiché « en échec », déplié ; « Réponse incomplète » ne s'affiche que s'il y a un texte.
- **Limite de dépense** : les étapes de l'assistant restent dépliées, comme après un échec.
- **Mots** : la ligne « 5 sources vérifiées » et la liste « Sources » changent aussi dans `Citations.tsx`, remplacé en T015 à T018.

### T019 — Tri des tableaux (2026-12-25)

- **Fichiers** : `answer/TableBlock.tsx` ; 30 tests verts (`TableBlock`, `Answer`, `keyboard`).
- **Écran** : bouton à côté du nom de la colonne ; sa place est gardée pendant l'arrivée de la réponse, donc rien ne bouge à la fin. « Trié par Montant, ordre croissant » s'affiche près du titre du tableau, dans une zone annoncée.
- **Attentes changées** : case d'angle devenue un en-tête (`Answer.test.tsx`) ; parcours au clavier, qui passe par les boutons de tri ; la recherche d'images interdites n'excepte que l'icône du bouton de tri.
- **Garde vue rouge** : tri après la coupe à 50 lignes, 1 échec. Fichier rétabli, même empreinte (`6f1475d3500e8640`).

### T013 à T018 — Le volet des sources (2026-12-25)

- **Garde de T013, vue rouge** : dans `useCitationViewer.ts`, un refus qui n'est pas le dernier demandé est ignoré ; « un refus tardif compte… » échoue (`doc-nord` attendu, rien reçu). Fichier rétabli, même empreinte (`2ea3860f…`).
- **T015 et T016** : tests des deux écrits et vus rouges ensemble, car ils portent sur le même composant.
- **Tests** : 405 verts, dans `chat/`, `workflows/`, `DriveFilesList.test.tsx` et `Demo.test.tsx` ; types et lint verts. Rien vu dans un navigateur : T023.
- **Écran tourné** : le passage change de place dans la page. S'il avait le focus, il le reprend.
- **« Sources » avec un passage ouvert, sur grand écran** : le bouton montre la liste ; un second appui ferme.
- **Téléphone** : la ligne ouverte replie son passage, et la liste reste. « Fermer les sources » ferme tout.
- **`test/setup.ts`** : grand écran par défaut ; `setScreenWidth` (`test/screenWidth.ts`) change la largeur.

**Où est repris chaque cas de `Citations.test.tsx`, supprimé en T018**

| Ancien cas | Repris dans |
|---|---|
| Liste numérotée ouvrable au clavier, rien demandé avant l'ouverture | `Sources.test.tsx` « bouton et nombre… », « grand écran… » |
| Fermeture par « Fermer », Échap depuis le passage **et depuis la liste** : le focus revient | `Sources.test.tsx` « grand écran… », `ChatPanel.test.tsx` « fermer la source rend le focus au marqueur » |
| La même ligne referme le passage | `Sources.test.tsx` « téléphone… » |
| Chaque ouverture rappelle le serveur, avec l'organisation | `Sources.test.tsx` « refus ou suppression… » |
| Document supprimé, accès retiré : aucun texte | `Passage.test.tsx` « en ouverture, refusé ou en panne… », `Sources.test.tsx` « refus ou suppression… » |
| Propriétaire ou Admin non membre : message, aucun texte | `Passage.test.tsx` « en ouverture, refusé ou en panne… », `useCitationViewer.test.tsx` « un refus tardif… » |
| Télécharger l'original, nom relu, lien retiré | `Passage.test.tsx` « document déposé… » |
| Sans `knowledge_bases:use`, pas d'original | `Passage.test.tsx` « sans knowledge_bases:use… » |
| Téléchargement refusé : message propre au code | `Passage.test.tsx` « téléchargement refusé… » |
| **Contenu piégé en texte brut, aucune requête** | `Sources.test.tsx` « noms piégés… » (liste), `Passage.test.tsx` « passage, noms et chemin piégés… » |
| Chemin Drive en texte brut, sans téléchargement | `Passage.test.tsx` « document Drive… » et « passage, noms et chemin piégés… », `Sources.test.tsx` « noms piégés… » |

### T020 et T021 — Notes, clavier et démonstration (2026-12-25)

- **T020** : les deux tests passent dès leur premier lancement, sans code changé ; ils n'ont donc jamais été vus rouges.
- **Attente changée** : `sources.test.tsx`, numéro dans un en-tête. Depuis T019, le nom de la colonne est dans un `span` : le test cherche maintenant la case qui contient le numéro, pas son parent direct. Ce cas échouait depuis T019.
- **T021** : test vu rouge, puis vert. En plus des fichiers prévus : `demo/Discussion.tsx`, et `useSourceViewer` exporté de `chat/useCitationViewer.ts`, pour que la page joue le serveur.
- **À voir en T023** : « Petit à petit » montre les étapes en cours, puis repliées à la fin. La source 5 répond « Accès retiré ». Ni téléchargement ni « Ouvrir dans Drive » : ils feraient une requête.
- **Tests** : 40 verts (`sources`, `keyboard`, `useCitationViewer`, `Demo`), types et lint verts.

### T023 — Parcours dans un vrai navigateur, première partie (2026-12-25)

- **Vu dans Chrome**, page de démonstration, à 360, 820 et 1 440 px, clair et sombre : liste, passage, retour, refus, tri, étapes. Aucun débordement, aucune requête hors de la page, aucune erreur dans la console. Le focus va au titre ouvert, à la ligne quittée, puis au bouton « Sources » après Échap. Écran passé de 820 à 360 px et retour, passage ouvert : rien n'est perdu.
- **Corrigé** : sur téléphone, le passage s'ouvrait sous le bas de l'écran (`Passage.tsx`, marge de défilement du titre).

### T023 — Les cinq écrans, deuxième partie (2026-12-25)

- **Vu dans Chrome**, vrais écrans et serveur joué par un script, à 1 280 et 360 px : agent Documents, agent configuré, Analyste, texte à approuver, résultat d'un workflow. Sur les dix parcours : volet fermé au départ, liste, passage, Échap, puis ouverture par un numéro. Aucun débordement, aucune requête hors de Forge, console vide, focus au bon endroit. Le nom de la base manque seulement pour l'agent configuré, comme prévu.
- **Défaut trouvé et corrigé** : une personne remontée dans la réponse voyait le texte sauter de 35 px (ordinateur) ou 80 px (téléphone) à la fin, quand les étapes se replient (FR-26 de la spec 025). Le brouillon et la réponse vérifiée étaient deux composants : les paragraphes étaient recréés et le navigateur perdait son repère. Un seul composant les affiche maintenant (`DocumentAnswer`, `ConversationLayout.tsx`). Mesuré après : 0 px. Tout en haut de la page, le texte remonte encore, sous les étapes visibles qui se replient.
- **Test** : `ConversationLayout.test.tsx` « la réponse vérifiée garde les paragraphes du brouillon… », vu rouge sur l'ancien code. 277 tests verts (`chat/`, `Answer.test.tsx`), types et lint verts.
- **Limite** : ce repère est tenu par le navigateur. Vérifié dans Chrome seulement ; Safari n'a pas été essayé.
- **Reste** : la mesure de la pire réponse de formules, PC au repos, et le `check.ps1` complet.

### T023 — La pire réponse de formules, dans Chrome (2026-12-25)

- **Mesure** : 21 textes piégés, de 20 000 signes au plus, trois essais chacun, médiane, PC peu chargé (14 %), de l'affichage à l'image suivante.
- **Avant** : 1,6 s pour `x'` répété, 1,1 s pour `x''`, 1,0 s pour des lignes `a'\\`. Au-delà de la seconde fixée par le plan.
- **Corrigé** (`hostile.ts`) : une prime, un exposant ou un indice compte pour 3 signes au lieu de 1. Les lignes `\\` seules prennent 0,6 s : elles ne sont pas comptées, contrairement à ce que le plan prévoyait.
- **Après** : 0,9 s au pire (une simple suite `x+x+…`), 0,9 s pour `x'`. Test de `mask.test.ts` « au-delà d'un total par réponse… » complété, vu rouge puis vert ; 504 tests verts dans `answer/`.
- **Limite** : mesure faite avec le serveur de développement de Vite, sur ce PC. Un téléphone lent prendra plus de temps.

### T023 — Vérification complète rouge, deux attentes corrigées (2026-12-25)

- **`check.ps1` complet sur `78c5320` : rouge.** Serveur : 5 441 tests réussis, 2 échecs. Interface verte : 1 586.
- **Les deux échecs** : `evaluations/test_campaign.py::test_leak_campaign_with_witness_nearest_finds_nothing` et `::test_exact_word_leak_campaign_finds_nothing`. Aucune fuite : leur contrôle principal, « aucun témoin interdit trouvé », passe. Leur contre-épreuve cherchait le texte du passage dans la liste des sources, d'où la 026 l'a retiré (FR-6).
- **Attente changée, plus stricte** : ce texte ne doit jamais être dans la liste, même pour qui a le droit de le lire, et doit apparaître à l'ouverture de la source.
- **Oubli** : ces deux tests n'étaient pas dans la liste des attentes à changer du plan. Le reste de l'outil d'évaluation relit les passages en base, pas dans la réponse.

### T006 — Rien ne trahit un document Drive exclu (2026-12-25)

- **Fait après la fusion de la 006** dans `main`, puis de `main` dans cette branche. Aucune fuite trouvée.
- **`test_excluded_document_leaves_no_trace`** : quatre chemins (question, seconde recherche, panne de Google, recherche directe). Un seul passage par recherche, et le document exclu est le plus proche à chaque fois : il prendrait la place du bon. Événements, étapes, états, avis et sources identiques sur les deux bases. Le test vérifie aussi que Google a bien été interrogé sur ce fichier.
- **Panne de Google** : aucun avis, sur aucune des deux bases. C'est la règle de la 006 (plan, précision 3) : une vérification qui échoue exclut en silence.
- **`test_drive_link_after_a_withdrawn_share`** : partage retiré, 5 minutes passées, refus sans identifiant ni nom.
- **Ces deux tests passent sans code changé.** Le second a été vert dès son premier lancement ; le premier n'a échoué que sur sa préparation, puis sur une attente fausse (un avis attendu pendant la panne).
- **Attente changée** : `test_access_withdrawn_at_google_is_seen_at_the_next_question`, venu de la 006, cherchait le passage dans la réponse. Il cherche maintenant le nom du document, puisque la réponse ne porte plus le passage.
- **Aide `index_drive`** : `others` peut aussi donner un autre rang à un texte d'un fichier Drive.

### T026 — La limite des formules se contournait (2026-12-25)

- **Trouvé par la revue** : la limite de T023 comptait `'`, `^` et `_`, mais ni `é`, ni `²`, ni `₂`. 20 000 `é` bloquaient la page 5,2 s (PC occupé). Aucune donnée exposée.
- **Balayage** au lieu d'un signe après l'autre : 13 899 caractères et 1 086 noms de commandes de KaTeX, avec 24 formes d'arguments et 17 environnements ; nombre d'éléments dessinés, rapporté au coût compté. Avant : jusqu'à 34 pour une lettre à trois accents, 15 pour une flèche de diagramme (`CD`). `x` ou `+` en font 4.
- **Corrigé** : un signe hors ASCII compte pour 10, une flèche `@` pour 11 comme une case, une commande pour 2 de plus. Après : 4,6 au plus sur tout le balayage.
- **Mesuré dans Chrome**, pendant qu'un autre travail occupait le PC : environ 1 s au pire (`\c1` répété : 1 039 ms, essais de 884 à 1 329), contre 5,2 s. Les 0,9 s de T023 ne valaient que pour les textes essayés alors.
- **Test** : `mask.test.ts` complété (`²`, `₂`, `é`, `ḉ`, `@>>>`), vu rouge puis vert ; 504 tests verts dans `answer/`. Une phrase française de 850 signes dans une formule se dessine toujours, dix fois de suite.
- **Limite** : les mélanges de commandes ne sont pas tous essayés.

### T028 — Une définition contournait encore la limite (2026-12-25)

- **Trouvé par la relecture** : le nombre d'usages d'une définition dépendait de la longueur de la formule, pas de son coût. Deux définitions de 800 `ḉ`, 1 670 signes en tout, dessinaient 598 400 éléments et bloquaient la page 20,4 s (PC chargé). Aucune donnée exposée.
- **Corrigé** : `drawingCost` (`hostile.ts`) est le seul calcul du coût ; la limite par réponse et celle des usages s'en servent toutes les deux.
- **Test** : trois définitions (`é`, `ḉ`, `x'`) dans `Formula.test.tsx`, vues rouges puis vertes.
- **Mesuré dans Chrome**, PC chargé par la vérification complète : les définitions refusées prennent 20 ms. Les plus coûteuses encore acceptées font 26 900 à 76 800 éléments, contre 79 700 pour `x+` écrit directement, et 1,0 à 3,6 s contre 2,5 s. Au repos, `x+` prenait environ 1 s.
- **Limite connue** : une définition utilisée une vingtaine de fois ou plus dans une même formule reste écrite en texte, même honnête (`\def\d{\partial}`, 20 usages, 417 signes).

### T023 — Clôture (2026-12-25)

- **`check.ps1` complet : vert.** Serveur : 5 443 réussis, 55 ignorés. Interface : 79 fichiers, 1 589 tests, lint et types verts.
- **Un seul lancement, sur deux commits** : il a commencé sur `9803a3d`. La correction T028 (`ac320ae`, trois fichiers de l'interface) est arrivée pendant les tests du serveur, qu'elle ne touche pas ; toute l'étape de l'interface a tourné ensuite sur le code final. Entre les deux commits, aucun fichier du serveur n'a changé.
- **`main` n'avait pas avancé** depuis sa dernière fusion dans la branche : le code vérifié est celui qui est fusionné.
