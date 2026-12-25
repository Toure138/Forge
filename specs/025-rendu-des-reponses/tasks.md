# Tâches de la spec 025 — Réponses bien affichées

**État** : accepté par l'utilisateur le 2026-12-25. 25 tâches en 5 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0017](../../docs/adr/0017-liens-confirmes-et-bibliotheques-d-affichage.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push, rien de plus. `check.ps1` complet : une seule fois, en T025.
- **Garde** : mutation temporaire qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Seules les gardes nommées ici sont exigées.
- `[P]` : aucun fichier commun avec les autres `[P]` de la même phase. Jamais deux `pytest` en même temps.
- **Interdits** : modifier un prompt (D8), ajouter une migration ou un droit, écrire `dangerouslySetInnerHTML`. Si l'un semble nécessaire, s'arrêter : le plan est faux.
- Textes fictifs, adresses en `.example`. Fichiers du frontend : `src/features/answer/`, sauf indication.
- **Branche** : `feat/025-rendu-des-reponses`, créée depuis la 019 ; mise à jour avec `main` après la fusion de la 019.

## Phase 1 — Le serveur

- [x] **T001** `[P]` `agent` — Le lecteur de codes et de formules.
  - **Tests** — `tests/agents/test_zones.py::test_shared_cases` (fichier commun : cas écrits à la main, emoji et `\r\n` compris, plus quelques centaines de cas courts), `::test_amounts_are_not_formulas`, `::test_hostile_text_is_linear` (100 000 signes ; borne large, contre un temps qui explose).
  - **Fichiers** — `backend/app/agents/rag/zones.py` ; `frontend/src/features/answer/zones.cases.json` ; le test.
  - **Dépend de** : rien. **FR-19, FR-22. AC-11, AC-13.**
- [x] **T002** `agent` — La vérification des sources laisse intacts codes et formules.
  - **Tests** — `tests/agents/test_citations.py::test_code_and_formulas_are_left_intact`, `::test_real_reference_in_code_moves_after_it` (bloc non fermé, passage perdu, `[NOT_FOUND]`), `::test_every_number_outside_code_was_written_by_the_server` (cas de T001 mêlés à des numéros), `::test_strip_keeps_code` ; `tests/agents/test_blocks_write.py::test_code_survives_a_rewriting` ; `tests/api/test_workflow_rewriting.py::test_code_is_intact_in_the_result`. Le `rag` et l'Analyste utilisent la même fonction.
  - **Fichiers** — `rag/citations.py`, `blocks/write.py`. Les tests actuels de `test_citations.py` restent verts sans modification.
  - **Garde** — contrôle final retiré ; numéro inventé dans un code affiché hors du code.
  - **Dépend de T001. FR-21, FR-22. AC-13.**
- [x] **T003** `backend` — Une réponse arrêtée ne sert jamais à la suite.
  - **Tests** — `tests/api/test_stopped_answers.py::test_answer_id_is_announced_then_stored`, `::test_answer_stopped_while_it_is_saved_is_never_used` (`rag` et agent configuré ; page fermée juste après l'enregistrement ; question suivante **et** celle d'après), `::test_stopped_answers_do_not_take_the_place_of_turns`, `::test_ids_of_others_change_nothing` (autre conversation, autre personne, autre organisation, inventé : même réponse, mémoire de chacun intacte), `::test_more_than_fifty_ids_is_422`, `::test_ids_are_not_logged`.
  - **Fichiers** — `schemas/agents.py`, `schemas/configured_agents.py`, `routes/agents.py`, `services/conversations.py`, `lib/api.ts` et son test ; `tests/run_parts.py` (`SECURITY`, avec le fichier de T004). Attente changée : `metadata` dans `test_rag_agent.py::test_stream_event_order`.
  - **Garde** — condition retirée de `history()` ; filtre de la personne retiré de la même requête.
  - **Dépend de T004** (même ligne de `run_parts.py`). **FR-29. AC-16.**
- [x] **T004** `[P]` `backend` — Preuves de l'arrêt, serveur inchangé.
  - **Tests** — `tests/api/test_stopped_runs.py::test_assistant_goes_on_after_a_stop_inside_a_tool` (outil factice qui attend ; l'outil n'est pas relancé ; chaque demande d'outil a sa réponse), `::test_assistant_does_not_know_the_text_it_was_writing`, `::test_stopped_answer_from_documents_leaves_nothing` (`rag`, configuré), `::test_stop_counts_the_maximum_of_the_call` (appels finis au coût réel ; modèle gratuit : 0 ; aucun autre appel).
  - **Fichiers** — ce fichier seulement. Réutilise `Page` (`tests/api/analyst.py`).
  - **Arrêt** — le premier test est **le premier à lancer de la spec**. S'il échoue, ne rien corriger : s'arrêter et prévenir l'utilisateur.
  - **Dépend de** : rien. **FR-28, FR-29. AC-16.**

**Fin de phase 1** — commit et push.

## Phase 2 — Les briques

- [x] **T005** `frontend` — Les bibliothèques et la lecture du Markdown.
  - **Tests** — `readAnswer.test.ts` : « lit chaque forme de FR-3 » ; « balises, définitions et retraits restent du texte » ; « textes hostiles : lecture bornée, sinon texte brut » (cas de `RichText.test.tsx`, plus `>`, `*`, `_`, `|` et `[` répétés).
  - **Fichiers** — `package.json`, `pnpm-lock.yaml` (les 13 paquets du plan) ; `readAnswer.ts`. Limites de taille et de profondeur notées au Journal.
  - **Dépend de l'accord sur le plan. FR-3, FR-5. AC-3, AC-21.**
- [x] **T006** `frontend` — Les zones et le masque, côté interface.
  - **Tests** — `zones.test.ts` « mêmes cas que le serveur » ; `mask.test.ts` : « longueur et positions gardées » ; « `[**1**]` et `&#91;1]` ne deviennent jamais un numéro » ; « désaccord avec micromark : aucun numéro » ; « `2**3 et 2**4` reste tel quel ».
  - **Fichiers** — `zones.ts`, `mask.ts`.
  - **Garde** — numéros cherchés dans le texte décodé au lieu du texte source.
  - **Dépend de T001, T005. FR-19, FR-21, FR-23. AC-11, AC-12.**
- [x] **T007** `[P]` `frontend` — Les adresses permises.
  - **Test** — `safeAddress.test.ts` « adresses interdites » (chaque genre de FR-7, avec majuscules, espaces et caractères invisibles) ; « chaque avertissement de FR-8 ».
  - **Fichiers** — `safeAddress.ts`.
  - **Garde** — nom d'utilisateur accepté dans l'adresse.
  - **Dépend de** : rien. **FR-7, FR-8. AC-5.**
- [x] **T008** `frontend` — Le lien et sa confirmation.
  - **Tests** — `LinkDialog.test.tsx` « adresse entière, forme sans ambiguïté et avertissements » ; « annuler et Échap ne chargent rien et rendent le focus » ; « ouvrir : adresse exacte, sans provenance, et redemandé à chaque fois ».
  - **Fichiers** — `AnswerLink.tsx`, `LinkDialog.tsx`.
  - **Garde** — `noreferrer` retiré ; `<a>` à la place du bouton dans la réponse.
  - **Dépend de T007. FR-8, FR-9. AC-6.**
- [x] **T009** `[P]` `frontend` — Le texte d'un tableau, pour la copie et le CSV.
  - **Test** — `tableText.test.ts` « aucune case ne devient une formule » (cas de l'AC-10, tabulation et signes pleine largeur en plus) ; « accents, arabe, guillemets et lignes ».
  - **Fichiers** — `tableText.ts`.
  - **Garde** — espaces de tête non ignorés avant `=`.
  - **Dépend de** : rien. **FR-16, FR-17. AC-10.**
- [x] **T010** `[P]` `frontend` — Le bloc de code, sans couleur.
  - **Tests** — `CodeBlock.test.tsx` « nom, texte et copie exacts » (les 14 langages, absent, inconnu) ; « long : réduit, copié en entier » ; « nom de fichier fermé, texte pour un langage exécutable » ; « caractères invisibles visibles ».
  - **Fichiers** — `CodeBlock.tsx`, `languages.ts`.
  - **Garde** — nom du langage de la réponse utilisé dans le nom du fichier.
  - **Dépend de** : rien. **FR-10, FR-12, FR-13, FR-14. AC-7, AC-8.**
- [x] **T011** `[P]` `frontend` — La page de démonstration et la mesure « avant ».
  - **Tests** — `src/demo/Demo.test.tsx` « toutes les formes, d'un coup ou petit à petit, sans requête ».
  - **Fichiers** — `frontend/demo.html`, `src/demo/main.tsx`, `Demo.tsx`, `samples.ts`. Elle montre d'abord `RichText` et le texte brut.
  - **Mesure** — protocole P9 du plan, chiffres au Journal. À faire PC au repos ; sinon la reporter **avant T017**.
  - **Dépend de** : rien. **FR-32. AC-21, AC-22.**

**Fin de phase 2** — commit et push.

## Phase 3 — L'assemblage

- [x] **T012** `frontend` — Le registre et les textes.
  - **Tests** — `Answer.test.tsx` « chaque forme de FR-3 » ; « contenu piégé, dans chaque place » ; « un bloc mal formé ou en panne laisse les autres intacts » ; « arabe : chaque bloc dans son sens ». Reprend tous les cas de `RichText.test.tsx` ; seules les attentes listées dans le plan changent.
  - **Fichiers** — `Answer.tsx`, `blocks.tsx`, `BlockBoundary.tsx`.
  - **Garde** — `htmlText` réactivé et image rendue en `<img>`.
  - **Dépend de T006, T008, T010. FR-3, FR-4, FR-5, FR-6. AC-1, AC-3, AC-4, AC-18.**
- [x] **T013** `frontend` — Les numéros de source dans chaque endroit.
  - **Tests** — `sources.test.tsx` « un numéro vérifié dans chaque endroit » (tableau de FR-21, `[**2**]`, `[9]`, `&#91;1]`) ; « `[1](https://…)` ouvre la source, jamais le site » ; « la phrase avant une source ouverte est soulignée ».
  - **Fichiers** — `CitationButton.tsx`, `blocks.tsx`, `chat/AnswerText.tsx`.
  - **Garde** — bouton permis dans un nœud de code.
  - **Dépend de T012. FR-21, FR-23. AC-12.**
- [x] **T014** `[P]` `frontend` — Le bloc tableau.
  - **Tests** — `TableBlock.test.tsx` « alignement et lignes restantes » ; « copie et export : toutes les lignes, sans numéros de source » ; « trop de cases : texte ; texte collé dessous : paragraphe ».
  - **Fichiers** — `TableBlock.tsx`.
  - **Dépend de T009, T013. FR-15, FR-16. AC-9, AC-10.**
- [x] **T015** `[P]` `frontend` — Les formules.
  - **Tests** — `Formula.test.tsx` « chaque genre de formule, lisible par un lecteur d'écran » ; « montants : du texte » ; « invalide, trop longue, sans fin, `\href`, `\includegraphics`, `\htmlClass` : telle qu'écrite, sans requête » ; « une formule n'agit pas sur la suivante ».
  - **Fichiers** — `Formula.tsx`, `katex.ts` (chargé à la demande), `formula.css`.
  - **Garde** — `trust: true` ; `macros` partagé.
  - **Dépend de T012. FR-18, FR-19, FR-20. AC-11.**
- [x] **T016** `[P]` `frontend` — La couleur du code.
  - **Tests** — `highlight.test.ts` « chaque langage a sa couleur, texte identique » ; « grammaire en échec ou code trop long : sans couleur » ; « codes hostiles en bash, rust, yaml, javascript, c++ et xml : pas de blocage ».
  - **Fichiers** — `highlight.ts` (à la demande), `CodeBlock.tsx`, `index.css`.
  - **Repli** — une grammaire 11.13 incompatible avec `lowlight` : voir P6 du plan, et le noter au Journal.
  - **Dépend de T005, T012. FR-11. AC-7.**
- [x] **T017** `frontend` — Analyste et workflows.
  - **Tests** — `chat/AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx` « même affichage ; question, passage et nom en texte brut » ; texte à valider d'un workflow compris.
  - **Fichiers** — `AnalysisResult.tsx`, `WorkflowResult.tsx`, `ApprovalStep.tsx` ; supprimer `RichText.tsx` et son test, après avoir vérifié que chaque cas est repris ; `src/demo/Demo.tsx` montre alors `Answer`.
  - **Dépend de T011 (mesure faite), T014. FR-1. AC-1.**
- [x] **T018** `frontend` — La Discussion et le brouillon.
  - **Tests** — `chat/ChatPanel.test.tsx`, `chat/ConfiguredConversation.test.tsx` « même affichage ; question, passage et nom en texte brut » ; `streaming.test.tsx` « contenu incomplet » (chaque ligne de FR-24) ; « brouillon sans action, remplacé en entier ». Attente changée : « réponse piégée affichée en texte brut ».
  - **Fichiers** — `ConversationLayout.tsx`, `Answer.tsx` (mode en cours).
  - **Garde** — numéro ou lien actif dans un brouillon.
  - **Dépend de T017. FR-1, FR-24, FR-25. AC-1, AC-14.**

**Fin de phase 3** — commit et push.

## Phase 4 — La vie de la réponse

- [x] **T019** `frontend` — Arrêtée ou coupée : l'état.
  - **Tests** — `chat/useChat.test.tsx` « arrêter, pour chaque agent » (texte gardé ou brouillon effacé, question suivante dans la même conversation, identifiants arrêtés envoyés à chaque fois, 50 au plus) ; « `final` reçu avant l'arrêt : affiché » ; « connexion coupée » ; « arrêt avant `metadata` ».
  - **Fichiers** — `useChat.ts`.
  - **Garde** — brouillon gardé après un arrêt ; identifiants envoyés une seule fois.
  - **Dépend de T003, T018. FR-27 à FR-30. AC-16, AC-17.**
- [x] **T020** `frontend` — « Arrêter », les annonces et le retour à la fin.
  - **Tests** — `chat/ConversationLayout.test.tsx` « Arrêter remplace Envoyer, le champ reste utilisable » ; « annonces : en cours, terminée, arrêtée, jamais le texte » ; « remonter, puis revenir à la fin » ; « après l'arrêt : ce qui n'est peut-être pas gardé, et la dépense, sans montant ».
  - **Fichiers** — `ConversationFrame.tsx`, `ConversationLayout.tsx`, `useFollowEnd.ts`.
  - **Dépend de T019. FR-26, FR-28, FR-30. AC-15, AC-16, AC-19.**
- [x] **T021** `frontend` — Copier une réponse.
  - **Tests** — `withoutSources.test.ts` (déplacé de `copyResult.test.ts`, plus « ni le code ni les formules ne changent ») ; `AnswerCopy.test.tsx` « avec ou sans les numéros, seulement une fois terminée ».
  - **Fichiers** — `withoutSources.ts`, `AnswerCopy.tsx`, `WorkflowResult.tsx` ; `ConversationLayout.tsx`.
  - **Dépend de T006, T020. FR-31. AC-13.**
- [x] **T022** `frontend` — Ne refaire que ce qui change ; mesure « après ».
  - **Tests** — `streaming.test.tsx` « chaque exemple : petit à petit ou d'un coup, même affichage, rien ne disparaît » ; « les blocs finis ne sont pas refaits » ; `chat/ConversationLayout.test.tsx` « les autres messages ne sont pas refaits ».
  - **Fichiers** — `Answer.tsx`, `ConversationLayout.tsx`, `useChat.ts` (identifiant stable).
  - **Mesure** — mêmes textes que T011. Un seuil dépassé : regrouper par image, puis mesurer ; encore dépassé : relire seulement le dernier bloc. Sinon, ne rien ajouter.
  - **Dépend de T011, T021. FR-2, FR-24. AC-2, AC-14, AC-21.**

**Fin de phase 4** — commit et push.

## Phase 5 — Clôture

- [x] **T023** `frontend` — Clavier et version livrée.
  - **Tests** — `keyboard.test.tsx` « tout au clavier, focus stable, chaque bouton dit ce qu'il concerne » ; `src/demo/build.test.ts` « la page de démonstration est absente de la version livrée » ; « formules et couleurs hors du premier fichier » ; « poids ajouté sous la borne ».
  - **Fichiers** — ces tests ; corrections dans `features/answer/`.
  - **Garde** — `src/demo/` importé depuis `App.tsx`.
  - **Dépend de T015, T016, T022. FR-32. AC-19, AC-21, AC-22.**
- [x] **T024** `docs` — Les règles changées.
  - **Fichiers** — `docs/frontend/securite.md`, `docs/frontend/structure.md`, `docs/conventions.md`, `docs/architecture.md` (contrat, mémoire du `rag`, échange écarté pour la 014), `docs/backend/regles.md` (zones : deux lecteurs, un fichier de cas), `frontend/CLAUDE.md` ; une ligne « remplacé par la 025 » dans les specs 004, 012 et 018.
  - **Dépend de T023.**
- [x] **T026** `frontend` — La place du passage cité, seulement quand il est ouvert (ajoutée le 2026-12-25, demande de l'utilisateur).
  - **Tests** — `ChatPanel.test.tsx` « la place du passage n’existe que pendant qu’une citation est ouverte » ; largeur vérifiée dans Chrome.
  - **Fichiers** — `ChatFrame.tsx`, `ChatPanel.tsx`, `Citations.tsx`, `WorkflowFrame.tsx`.
  - **FR-33. AC-23.**
- [x] **T025** `docs` — Clôture.
  - **Parcours navigateur** — page de démonstration à 360 et 1 440 px, thèmes clair et sombre, sans défilement horizontal de la page ; contrastes, couleurs du code comprises ; `\boxed{1}` ne ressemble pas à une source ; arabe ; lien ouvert, annulé, copié ; CSV ouvert dans un tableur en français ; arrêt et question suivante, avec un modèle local ou factice. **Aucun modèle payant sans accord de l'utilisateur.**
  - **Vérification** — mise à jour avec `main`, puis `.\scripts\check.ps1` complet et vert, une seule fois. Résultat, mesures et écarts au Journal.
  - **Dépend de T024. AC-20.**

**Corrections après la revue** (acceptées par l'utilisateur le 2026-12-25)

- [x] **T027** `frontend` — Une formule sur plusieurs lignes dans une citation, sans les `>` de la citation. `mask.ts`, `mask.test.ts`. **FR-18. AC-11.**
- [x] **T028** `frontend` — Un total de formules par réponse. `hostile.ts`, `mask.ts`, `katex.ts` ; `mask.test.ts`, `Formula.test.tsx`. **FR-20. AC-21.**
- [x] **T029** `agent` — Deux `$$` éloignés ne sont plus une formule. `rag/zones.py`, `zones.ts`, `zones.cases.json`. **FR-19, FR-22. AC-4, AC-11.**
- [x] **T030** `frontend` — Échap ferme aussi un passage ouvert depuis la liste ; une phrase n'est plus relue à chaque numéro. `Citations.tsx`, `sentence.ts`. **FR-33. AC-21, AC-23.**

**Fin de spec** — commit et push, puis `/spec-verify 025`.

## Ordre et parallélisme

| Lot | Tâches | Condition |
|---|---|---|
| D'abord | T004, premier test | décide si la spec continue |
| En parallèle, sans bibliothèque | T001, T003 (après T004), T007, T009, T010, T011 | un seul `pytest` à la fois |
| Puis | T002 ; T005 → T006 ; T008 | — |
| Assemblage | T012 → T013 → T014 → T017 → T018 ; T015 et T016 en parallèle après T012 | — |
| Fin | T019 → T020 → T021 → T022 → T023 → T024 → T025 | — |

## Journal

### T007 — Les adresses permises (2026-12-25)

- **Fichiers** : `safeAddress.ts`, `safeAddress.test.ts`, et `invisible.ts` (les caractères qu'on ne voit pas), partagé avec T009 et T010.
- **Tests** : rouge (fichier absent), puis 63 verts. Lint et typecheck verts.
- **Garde** : nom d'utilisateur accepté dans l'adresse → 4 tests rouges ; restauré, empreinte `40109d357411`.
- **Choix** : une barre inversée n'importe où, ou un nom de site écrit en codes (`%C2%AD`), est refusé, car le navigateur ouvrirait autre chose que ce qu'on lit. `https:site` et `https:/site` aussi, comme adresses incomplètes.
- **Avertissements** : « autre adresse » compare le site, puis la page si le texte en écrit une ; `www.` ne compte pas. Dans le doute, il s'affiche (« Node.js » en texte d'un lien le déclenche). Ce qui suit `#` compte comme une information : le site peut le lire.
- **Pour T012** : l'extension « adresse nue » transforme `www.site.example` en `http://www.site.example`. `safeAddress` ne peut pas le voir : il faut lui donner l'adresse **telle qu'écrite** (FR-7, adresse incomplète).

### T009 — Le texte d'un tableau (2026-12-25)

- **Fichiers** : `tableText.ts` (`tableAsText` pour coller, `tableAsCsv` pour exporter), `tableText.test.ts`.
- **Tests** : rouge (fichier absent), puis 31 verts. Lint et typecheck verts.
- **Garde** : espaces de tête non ignorés avant `=` → 6 tests rouges ; restauré, empreinte `df17fcaa28eb`.
- **Choix** : une apostrophe placée tout au début neutralise la case. Dans un CSV ouvert par un tableur, elle peut se voir. Un tiret seul (« aucun ») et un nombre signé, avec `%` ou une monnaie au plus, restent tels quels.
- **Pour T014** : les cases arrivent **sans** numéros de source. Le cas `12 % [1]` de l'AC-10 se prouve donc dans `TableBlock.test.tsx`, car un `prix[1]` dans un code doit rester.
- **Limite** : la protection vaut pour un tableur qui lit le point-virgule (H5). Un tableur réglé en anglais coupe aussi aux virgules à l'ouverture directe : une case `a,=1+1` pourrait y donner une formule. **À écrire dans la documentation en T024**, avec le conseil de choisir le point-virgule à l'import.

### T010 — Le bloc de code, sans couleur (2026-12-25)

- **Fichiers** : `CodeBlock.tsx`, `languages.ts`, `CodeBlock.test.tsx`, `invisible.ts` ; `chat/CopyButton.tsx` reçoit un `subject` facultatif, seulement entendu (« Copier **le code SQL** »).
- **Tests** : rouge (fichier absent), puis 37 verts. `WorkflowResult.test.tsx` (8) et `AnalystConversation.test.tsx` (25), qui utilisent `CopyButton`, verts. Lint et typecheck verts.
- **Garde** : nom du langage de la réponse dans le nom du fichier → 10 tests rouges ; restauré, empreinte `88b4c8a2685b`.
- **Choix** : réduit au-delà de 30 lignes ; les lignes cachées ne sont pas dans la page. Un caractère invisible est remplacé à l'écran par son numéro (« U+202E ») et une phrase le dit ; la copie et le fichier gardent le code exact. Les emojis composés ne sont pas touchés. Un langage inconnu garde son nom écrit, 30 signes au plus.
- **Pour T018** : « Copier » et « Télécharger » sont toujours actifs ici ; le mode « en cours » devra les retirer (FR-25).

### T004 — Les preuves de l'arrêt (2026-12-25)

- **Premier test de la spec : vert**, serveur inchangé. Arrêté pendant un outil, à côté d'un autre déjà fini, l'assistant répond aux deux questions suivantes. Aucun outil n'est relancé, et chaque demande d'outil a sa réponse. La lecture du code faite dans le plan (P8) est donc confirmée.
- **Fichier** : `tests/api/test_stopped_runs.py`, 10 cas verts. Ils passent dès leur écriture, puisqu'ils décrivent le serveur tel qu'il est. La tâche ne nomme aucune garde.
- **Dépense** : l'appel coupé compte sa réserve entière, les appels finis leur coût réel, un modèle gratuit 0. « Arrêt avant le premier appel : rien » était déjà prouvé par `test_model_usage_log.py::test_page_closed_before_the_first_call_is_logged`.

### T003 — Une réponse arrêtée ne sert jamais à la suite (2026-12-25)

- **Fichiers** : `schemas/agents.py`, `schemas/configured_agents.py`, `routes/agents.py`, `services/conversations.py`, `lib/api.ts` et son test, `tests/run_parts.py` (`SECURITY` : ce fichier de tests et celui de T004).
- **Tests** : `tests/api/test_stopped_answers.py`, 11 rouges (champ refusé, `answer_id` absent), puis 11 verts. `api.test.ts` : 46 verts ; le nouveau cas a été écrit après `api.ts`, il n'a pas été vu rouge.
- **Gardes**, dans `history()` : condition retirée → 5 rouges ; filtre de la personne retiré → `test_ids_of_others_change_nothing` rouge. Restauré, empreinte `bff2b9ff6406`.
- **Filtre de la personne** : le RLS cache son absence par l'API. Le test appelle donc `history()` au nom de Carole dans le contexte SQL d'Eve, comme les autres tests de filtre explicite.
- **Attentes changées** : `metadata` dans `test_rag_agent.py::test_stream_event_order` (prévue) **et** dans `test_configured_agent_runs.py::test_changes_apply_to_the_next_message` (non prévue) : ce test comparait deux `metadata` entiers, or `answer_id` change à chaque réponse. Il vérifie maintenant chaque `answer_id`, puis l'égalité du reste.
- **Choix** : `api.ts` garde lui-même les 50 derniers identifiants (`stoppedAnswerIds`, du plus ancien au plus récent) : T019 donne la liste entière.

### T011 — La page de démonstration (2026-12-25) : mesure « avant » encore à faire

- **Fichiers** : `frontend/demo.html` ; dans `src/demo/` : `main.tsx`, `Demo.tsx`, `samples.ts`, `Demo.test.tsx`, plus `measure.tsx` (la mesure) et `runMeasure.mjs` (son lancement sans fenêtre).
- **Tests** : rouge (fichier absent), puis 3 verts : toutes les formes sans requête, source ouverte, tableau de la mesure sur de petits textes. Lint et typecheck verts.
- **Page** : formes, cas limites, contenus invalides et attaques, avec `RichText` ou en texte brut, d'un coup ou petit à petit. Les sources 1 et 2 sont vérifiées partout. T017 remplace `RichText` dans `Demo.tsx` seulement.
- **Mesure à lancer, PC au repos, avant T017** : dans `frontend/`, `node src/demo/runMeasure.mjs`. À la main : `pnpm dev`, ouvrir `/demo.html`, puis « Mesurer ». Trois passages, 20 000 caractères par morceaux de 50, puis 20 000 et 60 000 d'un coup ; le tableau obtenu se colle ici.
- **Incident** : le script s'appelait d'abord `measure.mjs`, et l'import `./measure` du test l'a pris à la place de `measure.tsx`. Deux lancements d'un navigateur sans fenêtre, arrêtés avant toute mesure ; aucun processus ni dossier temporaire ne reste. D'où le nom `runMeasure.mjs`.
- **Pas vérifié** : la page dans un vrai navigateur, et le script jusqu'au bout.

### T005 — La lecture du Markdown (2026-12-25)

- **Fichiers** : `readAnswer.ts` (texte → arbre fermé de Forge), `hostile.ts` (limites), `readAnswer.test.ts`. Les paquets étaient déjà installés.
- **Tests** : rouge (fichier absent), puis 36 verts. Lint et typecheck verts.
- **Où sont les règles** : toutes dans la lecture, pas dans l'affichage (P1 : numéros écrits, tableau trop large, texte collé dessous, images, dix niveaux, `<br>`). L'arbre ne contient que ce que l'écran sait montrer.
- **Adresses** (constat de T007) : `safeAddress` reçoit l'adresse telle qu'écrite. `www.…`, un courriel, une adresse écrite avec des codes (`&#58;`, `&amp;`) ou un signe protégé (`\_`) restent donc du texte. Un lien sans texte, ou dont le texte n'est que chiffres et crochets, aussi : il imiterait une source.
- **Adresses nues** : la seconde recherche de `mdast-util-gfm-autolink-literal` est coupée. Elle lit le texte décodé et perd les positions, dont T006 a besoin.
- **Limites, choisies par essai** (60 000 signes, PC occupé). Au-delà, la réponse entière reste en texte brut :

  | Limite | Sans elle | Juste en dessous |
  |---|---|---|
  | 100 000 signes | — | 1,4 s (tableaux en série) |
  | 1 500 ouvertures de citations et de listes | `>a` et ligne vide : 4,5 s dès 30 000 signes ; `1. ` répété : 4,6 s dès 16 000 | 0,2 s |
  | signes d'emphase : somme des carrés, par paragraphe, 10 millions (environ 3 000 signes dans un paragraphe) | `*a_ ` : 3,5 s dès 16 000 | 0,6 s |
  | 3 000 crochets fermants | `[a]` : 2,4 s dès 30 000 | 0,1 s |

  Une réponse ordinaire de 60 000 signes n'est jamais refusée (test). Les autres textes répétés prennent un temps proportionnel, 1,3 s au plus.
- **Profondeur** : au-delà de 10 citations, listes ou emphases l'une dans l'autre, la partie reste telle qu'écrite.

### T001 — Le lecteur de codes et de formules (2026-12-25)

- **Fichiers** : `rag/zones.py`, `tests/agents/test_zones.py`, `frontend/src/features/answer/zones.cases.json` (468 cas : 68 écrits à la main, 400 courts tirés au hasard, toujours les mêmes).
- **Format des cas** : une suite de morceaux `[genre, texte]`, qui mis bout à bout redonnent le texte lu. Aucune position. Il est décrit dans l'en-tête du test, avec la commande qui refait les cas courts.
- **Tests** : rouge (fichier absent), puis 45 verts. 100 000 signes hostiles : 0,4 s au plus par texte.
- **Précisions de la règle du plan (P3), à suivre dans `zones.ts`** ; elles sont dans l'en-tête de `zones.py` :
  - un bloc ouvert par des `` ` `` n'a pas d'autre `` ` `` sur sa première ligne (norme Markdown) ; un signe de liste est suivi d'un espace ; `>` peut précéder la fermeture si le bloc est dans une citation ;
  - `\` protège un signe du début ou de la fin d'une formule, jamais la fin d'un code ;
  - le `$` de fin est toujours le `$` suivant ; un troisième `$` collé empêche la formule courte ;
  - « lettre », « espace » et « fin de ligne » sont des listes écrites, et les 200 caractères se comptent en caractères entiers (un emoji vaut 1) : rien ne dépend de Python ou de JavaScript.

### T002 — Codes et formules intacts (2026-12-25)

- **Fichiers** : `rag/citations.py`, `blocks/write.py`, leurs tests. Aucun prompt modifié. Les tests d'avant de `test_citations.py` n'ont pas changé.
- **Tests** : rouges d'abord (25 cas de `test_citations.py`), puis tous verts ; `test_blocks_write.py::test_code_survives_a_rewriting` vert, sans base, avec des accès factices. ruff et mypy verts.
- **Avec `forge_test`** : `test_workflow_rewriting.py`, `test_blocks_write.py`, `test_zones.py` et `test_citations.py` lancés ensemble, 124 tests verts.
- **Gardes** : contrôle final retiré → 4 rouges ; numéro inventé dans un code affiché hors du code → rouge. Restauré, empreinte `3f7a0b64a057`. En plus : `to_keep` sans zones, vu rouge (`write.py`, `e1cbeac7f9be`).
- **Trois défauts d'avant, trouvés par l'essai au hasard (9 360 textes) et corrigés**, car ils cassaient l'invariant ou bloquaient :
  - `[[7]1]` : retirer `[7]` fabriquait `[1]`, un faux bouton. Le numéro ainsi formé est retiré aussi ;
  - `[0001]` n'était pas retiré, et l'interface le lit comme 1. Il est retiré ;
  - 100 000 espaces de suite : 23 s de lecture, maintenant moins d'une seconde.
- **Choix** : un code qui ne contient que des références (« `[a1b2c3d4]` ») est remplacé par ses numéros ; dans une liste ou une citation, les numéros restent dans la liste ou la citation ; une liste qui mêle un vrai passage et autre chose est traitée comme une référence.
- **Pour T006** : 33 numéros sur 1 961, dans des textes tirés au hasard, sont hors d'un code pour les deux lecteurs mais dans un code pour micromark. Le double accord en fait du texte : jamais une fausse source, mais une source sans bouton. Le cas le moins rare : un bloc ouvert dans une liste ou une citation, dont la suite n'est pas en retrait. `zones.ts` ne doit accepter que `[1]` à `[999]`, sans zéro devant.

### T008 — Le lien et sa confirmation (2026-12-25)

- **Fichiers** : `AnswerLink.tsx`, `LinkDialog.tsx`, `LinkDialog.test.tsx`.
- **Tests** : rouge (fichier absent), puis 6 verts. Lint et typecheck verts.
- **Gardes** : `noreferrer` retiré → 1 rouge, empreinte `e226f2e6933a` ; `<a>` à la place du bouton dans la réponse → 6 rouges, empreinte `900e24012a51`. Les deux restaurés.
- **Choix** : la fenêtre est attachée à la page, hors de la réponse, car un paragraphe ne peut pas la contenir. Une adresse très longue défile dans sa zone : elle ne cache ni les avertissements ni les boutons. « Copier l'adresse » laisse la fenêtre ouverte. Un clic à côté ne fait rien.

### T006 — Les zones et le masque, côté interface (2026-12-25)

- **Fichiers** : `zones.ts`, `mask.ts` et leurs tests ; `readAnswer.ts` prend les numéros vérifiés et rend les sources et les formules à leur place dans l'arbre. `zones.cases.json` n'a pas changé.
- **Tests** : rouges (fichiers absents), puis `zones.test.ts` 2 verts (tous les cas communs du premier coup), `mask.test.ts` 22, `readAnswer.test.ts` 36. Lint et typecheck verts.
- **Garde** : numéros cherchés dans le texte décodé → 9 rouges ; restauré, empreinte `b0181068dacb`.
- **Écart avec P2, le signe du masque** : une case de l'alphabet braille, pas un signe privé. Markdown traite un signe privé comme une lettre : `_mot_[1]` ne serait plus en italique. Le braille compte comme un signe, comme `[` et `$`.
- **Piège trouvé** : ce signe écrit avec son code (`&#x28ff;`) redevient le signe après décodage, et aurait pu prendre la place d'une source. Un signe ainsi écrit dans le texte n'est donc jamais choisi (test).
- **Liens** : une source ou une formule dans un lien, ou collée à une adresse (`https://a.example/[1]`), laisse le lien entier en texte ; la source reste un bouton. `[9](https://…)`, même non vérifié, n'est jamais un lien.
- **`[01]`** reste du texte : le serveur n'écrit jamais ce numéro.
- **Essai de plus, non gardé** : 30 000 textes tirés au hasard ; aucune erreur, aucun mot perdu, jamais plus de sources que de numéros vérifiés hors zone.

### T011 — Mesure « avant » (2026-12-25, PC au repos, 54 s)

`node src/demo/runMeasure.mjs`, 20 000 signes par morceaux de 50, durées en millisecondes. « Mise en forme » est `RichText`, l'affichage d'avant.

| Affichage | Passage | Morceau, médiane | Morceau, 95 % | Morceau, maximum | React seul, médiane | Tâches > 50 ms | Déplacement | 20 000 signes d'un coup | 60 000 signes d'un coup |
|---|---|---|---|---|---|---|---|---|---|
| Mise en forme | 1 | 9,6 | 18,1 | 24,6 | 5,7 | 0 | 0,0011 | 47,7 | 136,2 |
| Texte brut | 1 | 4,3 | 9,8 | 18,3 | 1,7 | 0 | 0 | 14,8 | 62,5 |
| Mise en forme | 2 | 8,9 | 18,7 | 42,1 | 5,7 | 0 | 0,0007 | 43,9 | 145,9 |
| Texte brut | 2 | 3,3 | 6,0 | 10,2 | 1,4 | 0 | 0 | 14,5 | 45,1 |
| Mise en forme | 3 | 8,9 | 16,0 | 44,8 | 5,6 | 0 | 0,0007 | 44,3 | 128,0 |
| Texte brut | 3 | 3,2 | 5,8 | 8,8 | 1,4 | 0 | 0 | 14,8 | 43,2 |

### T012 — Le registre et les textes (2026-12-25)

- **Fichiers** : `Answer.tsx`, `blocks.tsx` (le registre), `BlockBoundary.tsx`, `direction.ts` (sens de lecture, pas prévu au plan), `Answer.test.tsx`. `readAnswer.ts` numérote les tableaux.
- **Tests** : rouge (fichier absent), puis 19 verts ; `readAnswer.test.ts` (36) et `mask.test.ts` (22) restent verts. Lint et typecheck verts.
- **Gardes** : `htmlText` réactivé → 2 rouges ; image rendue en `<img>` → 1 rouge. Restaurés, empreintes `05ab053bcc98` (`readAnswer.ts`) et `a01f67b5afab` (`blocks.tsx`).
- **Reprise de `RichText.test.tsx`** : tous ses cas y sont, sauf les deux sur les numéros, dans `sources.test.tsx` (T013). Seules les attentes listées au plan changent.
- **Sens de lecture** : calculé d'après la première lettre hors code. `dir="auto"` ne suffit pas : il ignore les éléments qui ont déjà un sens, donc les puces d'une liste resteraient à gauche. Une liste est un seul bloc : ses textes suivent son sens.
- **Bloc en panne** : son texte source le remplace, et il est réessayé quand son texte change. React écrit le nom du composant dans la console, aucun mot de la réponse (test).
- **Pour T015** : la formule s'affiche telle qu'écrite ; une seule ligne à changer, `formula` dans `INLINES` (`inlines.tsx` depuis T014).

### T013 — Les numéros de source dans chaque endroit (2026-12-25)

- **Fichiers** : `CitationButton.tsx` (repris de `AnswerText`, qui l'utilise aussi), `sentence.ts` (la phrase soulignée), `openedSource.ts` (ce qui ouvre une source, pour les blocs à toute profondeur), `blocks.tsx`, `Answer.tsx`, `chat/AnswerText.tsx`, `sources.test.tsx`.
- **Tests** : 17 rouges avant le code, puis 25 verts. `Answer` (19), `readAnswer` (36), `AnswerText` (4) et `RichText` (18) restent verts. Lint et typecheck verts.
- **Garde** : bouton permis dans un code → 1 rouge ; restauré, empreinte `b5a8598038cf`.
- **Un bouton existe seulement si** la réponse a cette source et si l'écran sait l'ouvrir. Sinon, le numéro est du texte.
- **Phrase soulignée** : même règle qu'avant, mais elle traverse maintenant le gras, l'italique et un code de la phrase. Dans un tableau, elle ne sort pas de sa case.

### T014 — Le bloc tableau (2026-12-25)

- **Fichiers** : `TableBlock.tsx`, `TableBlock.test.tsx`, `ShowAllButton.tsx` ; `cellText` dans `tableText.ts` ; `CopyButton` accepte aussi une fonction, pour ne préparer le texte qu'à la copie. Les textes d'une ligne passent de `blocks.tsx` à `inlines.tsx`, pour servir aux deux sans import circulaire.
- **Tests** : 4 rouges avant le code, puis 5 verts. Restent verts : `sources` (25), `Answer` (19), `tableText` (31), `copyResult` (10), `WorkflowResult` (8). Lint et typecheck verts. Aucune garde demandée.
- **`12 % [1]`** (AC-10) : « 12 % » dans la copie et dans le CSV. `prix[1]` dans un code et `[9]`, sans source, y restent.
- **Choix** : 50 lignes, puis « Il reste 10 lignes. » ; la copie et l'export portent sur toutes. Une ligne courte est complétée par des cases vides. L'espace avant un numéro retiré part avec lui.
- **À reprendre** : `CodeBlock` a encore son propre bouton « Tout afficher » (fichier de T016) ; `ShowAllButton` peut le remplacer. T021 déplace `copyResult.ts`, dont `tableText.ts` importe `HOLDS_TO_THE_WORD`.

### T015 — Les formules (2026-12-25)

- **Fichiers** : `Formula.tsx`, `katex.ts`, `formula.css`, `Formula.test.tsx` ; `onDemand.ts`, le chargement à la demande, partagé avec T016.
- **Tests** : rouge (fichier absent), puis 36 verts. Lint et typecheck verts.
- **Gardes** : `trust: true` → 8 rouges ; `macros` partagé → 1 rouge. Restauré, empreinte `d77b5f13d861` avant et après.
- **Écart avec P5, à relire : `maxExpand` à 500 ne suffit pas.** Il compte les emplois d'une définition, pas ce qu'elle ajoute : 330 emplois d'une définition de 900 lettres, dans 1 900 signes, ont pris 56 s. Une définition reste permise, mais avec moins d'emplois si la formule est longue (10 000 signes ajoutés au plus). Une définition à argument, `\edef` ou `\xdef` laisse la formule telle qu'écrite. Sans définition, une soixantaine de commandes imbriquées au maximum de la longueur : 50 ms au plus chacune.
- **Autres trous fermés** : `\message`, `\errmessage` et `\show` écrivent dans la console, même avec `strict: ignore` ; une adresse au protocole déguisé (`javascript&colon;`) est refusée par KaTeX sans appeler `trust` ; `50 % de y` perdait tout après `%`. Dans les trois cas, la formule reste telle qu'écrite.
- **Choix** : une formule garde les couleurs du texte (`\color` et `\colorbox` sont sans effet), pour rester lisible dans les deux thèmes et ne pas imiter une source ouverte. Un cadre est en pointillés.
- **Vu dans Chrome**, version construite, 760 px clair et 360 px sombre : la formule reste sur la ligne du texte, une formule large défile dans sa zone, la page ne défile pas, rien n'est demandé hors de Forge. KaTeX : 78 ko compressés et 8 ko de style, chargés à part.
- **À brancher** : `formula: ({ node }) => <Formula text={node.text} />` dans `inlines.tsx`.
- **Non traité** : des milliers de petites formules dans une seule réponse sont dessinées d'un coup. À regarder en T022.

### T016 — La couleur du code (2026-12-25)

- **Fichiers** : `highlight.ts`, `highlight.test.ts`, `CodeBlock.tsx` et son test, `index.css` (quatre couleurs), `languages.ts` (la grammaire de chaque langage). `CodeBlock` utilise maintenant `ShowAllButton`.
- **Tests** : rouges (fichier absent ; 6 cas de `CodeBlock`), puis verts : `highlight` 29, `CodeBlock` 43. Lint et typecheck verts. Aucune garde demandée.
- **Repli de P6 inutile** : les 13 grammaires 11.13 marchent avec le moteur 11.11 de `lowlight`.
- **Limite ajoutée** : un code qui contient un mot de plus de 200 signes n'a pas de couleur. Même en 11.13, un seul mot de 20 000 signes prenait 11 s en Java et 1,7 s en JavaScript. Avec cette limite, le pire cas trouvé est du C++ : entre 0,5 et 1 s pour 20 000 signes, PC occupé. Essai sur des centaines de motifs répétés par grammaire.
- **Choix** : les noms donnés par les grammaires deviennent cinq couleurs, posées par des classes de Forge ; aucun nom de `highlight.js` n'arrive dans la page, donc pas de `classPrefix`. Contraste calculé : 5,7:1 au moins, dans les deux thèmes. La couleur est calculée sur le code entier, même réduit.
- **Poids** : 27 ko compressés, chargés à part.
- **Pour T018** : `<CodeBlock growing>` tant que le bloc n'est pas fermé (la couleur attend) ; les boutons restent à entourer de `BlockActions`.

### T017 — Analyste et workflows (2026-12-25)

- **Fichiers** : `Demo.tsx`, `AnalysisResult.tsx`, `WorkflowResult.tsx`, `ApprovalStep.tsx` (son bouton, qui s'appelait `Answer`, devient `ReplyButton`). `RichText.tsx` et son test sont supprimés. `AnswerText.tsx` est réduit : le gras n'y servait qu'à `RichText`. `src/test/answer.ts` porte le même contrôle pour chaque écran (`expectFormed`).
- **Page de démonstration** : elle montre `Answer`. Un « Exemple complet » est ajouté en tête (sources, lien, tableau, code, formules, arabe, contenu piégé) ; les autres exemples y étaient déjà, dont le tableau de 60 lignes. Le texte mesuré ne change pas.
- **Tests** : 4 rouges avant le code (un par écran, et la page), puis verts : `Demo` (4), `WorkflowResult` (9), `ApprovalStep` (17), `AnalystConversation` (26), `AnswerText` (4, inchangé). Lint et typecheck verts. Aucune garde demandée.
- **Défaut de T005 trouvé ici, corrigé** : dans `<img src="https://…">`, l'adresse devenait un lien, avec `">` au bout. FR-4 veut toute la balise en texte. `readAnswer.ts` laisse maintenant en texte une adresse écrite dans une balise : 2 cas rouges puis verts, `readAnswer` (39), `Answer` (19).

Chaque cas de `RichText.test.tsx`, et où il est repris :

| Cas supprimé | Repris dans |
|---|---|
| Titres, listes, gras | `Answer.test.tsx` « titres sous ceux de la page, listes, gras » |
| Tableau, en-têtes, zone nommée, clavier | `Answer.test.tsx` « tableau avec en-têtes » ; `TableBlock.test.tsx` « au clavier » |
| Image, lien, HTML, `javascript:`, dans chaque place | `Answer.test.tsx` « contenu piégé, dans chaque place » ; `LinkDialog.test.tsx` |
| Trois tableaux mal formés | `Answer.test.tsx` « tableau mal formé » (trois cas) |
| Numéros vérifiés, dans une case aussi ; `[9]`, `[**2**]` | `sources.test.tsx` |
| Sans citations, les numéros restent du texte | `sources.test.tsx` « un bouton existe seulement si la réponse a cette source » |
| Neuf textes qui restent tels quels | `Answer.test.tsx` : sept identiques ; `---` et `****` deviennent un séparateur, comme prévu au plan |
| Texte long ou hostile, en temps linéaire | `Answer.test.tsx` (dernier test) ; `readAnswer.test.ts` « textes hostiles » |

### T018 — La Discussion et le brouillon (2026-12-25)

- **Fichiers** : `ConversationLayout.tsx`, `Answer.tsx` (`inProgress`), `inProgress.ts` (le contexte), `BlockActions.tsx` (les actions d'un tableau et d'un code, absentes en cours), `inlines.tsx`, `blocks.tsx`, `TableBlock.tsx`, `CodeBlock.tsx`, `Demo.tsx`.
- **Tests** : rouges avant le code, puis verts : `streaming` (23), `ChatPanel` (72), `ConfiguredConversation` (13). Attente changée, comme prévu au plan : dans « réponse piégée » (`ChatPanel`), le lien est un bouton qui demande. Lint et typecheck verts.
- **Garde** : numéro actif dans un brouillon → 1 rouge, empreinte `ce89b27c9d8f` ; lien actif → 2 rouges dans `streaming`, 2 dans `ChatPanel`, empreinte `11452c4f5bbc`. Restauré les deux fois.
- **Branché, avec un test chacun** : `Formula` (phrase d'une source ouverte, liste, tableau) ; `growing` : un code prend sa couleur à sa fermeture, sans attendre la fin de la réponse ; boutons de `CodeBlock` dans `BlockActions`.
- **Défauts des tâches précédentes trouvés ici, corrigés**, chacun avec un test rouge d'abord :
  - T013 : ouvrir une source recréait son bouton, qui perdait le focus à la fermeture. Chaque texte garde maintenant sa place (`sentence.ts`).
  - T006 : une formule pas encore fermée perdait ses `\` (`\(` devenait `(`, `\\` devenait `\`). Elle reste telle qu'écrite (`mask.ts`), aussi dans une réponse finie (AC-11).
  - T005 : `**gras*` passait un instant en italique, et `-` ou `1.` seuls en liste vide. Ils restent du texte (`readAnswer.ts`).
- **Choix** : dans un brouillon, un lien écrit `[texte](adresse)` est souligné mais inactif. Une adresse seule reste du texte simple, car elle peut être le début d'un tel lien.
- **Limites** : après un `$` collé à un texte, dans le même paragraphe, `\\` ou `\{` garde sa barre. Un code de plus de 30 lignes est réduit aussi pendant qu'il arrive ; « Tout afficher » y reste utilisable. « Les blocs finis ne sont pas refaits » (AC-14) est pour T022.

### T019 — Arrêtée ou coupée : l'état (2026-12-25)

- **Fichiers** : `useChat.ts` (`stop`, `ending`, `id` de chaque message), `useChat.test.tsx`. Le serveur ne change pas.
- **Tests** : 13 rouges, puis 13 verts. Restent verts : `ChatPanel` (72), `ConfiguredConversation` (13).
- **Gardes** : brouillon gardé après un arrêt → 3 rouges ; identifiants envoyés une seule fois → 3 rouges. Restauré les deux fois, empreinte `19edffcf937e`.
- **Arrêt** : l'écran change aussitôt, sans attendre le serveur, et la requête est fermée. Un événement déjà reçu mais pas encore montré est ignoré. Une réponse vérifiée déjà affichée reste, et son identifiant n'est pas envoyé : elle a été lue.
- **Coupure** : une fin sans l'événement `done` compte aussi comme une coupure pour l'assistant. Le message dit « Le serveur est injoignable. » ; avant, c'était l'erreur inconnue. Une erreur de l'agent au milieu d'un texte le marque aussi « incomplet ».
- **Non couvert** : si la connexion se coupe (sans arrêt) juste après l'enregistrement d'une réponse du `rag`, l'échange sert encore à la question suivante, comme aujourd'hui. FR-29 ne parle que de l'arrêt.

### T020 — « Arrêter », les annonces et le retour à la fin (2026-12-25)

- **Fichiers** : `ConversationFrame.tsx`, `ConversationLayout.tsx`, `useFollowEnd.ts`, `AnalystConversation.tsx` (même cadre), `errors.ts` (les phrases), `ConversationLayout.test.tsx`.
- **Tests** : 7 rouges sur 8, puis 8 verts. Aucune garde demandée. Restent verts : `ChatPanel`, `ConfiguredConversation`, `AnalystConversation` (26), `useAnalysis` (29).
- **Focus** : après « Envoyer », il va au champ, jamais sur « Arrêter », qu'un second appui activerait. Si « Arrêter » a le focus quand la réponse finit, il revient au champ. Sinon, la fin d'une réponse ne le déplace pas.
- **Annonces** : une zone `role="status"` cachée remplace l'`aria-live` de toute la conversation. Elle dit « Réponse en cours », « Réponse terminée » ou « Réponse arrêtée ». Une coupure est dite par l'erreur (`alert`). Les étapes du `rag` ne sont donc plus annoncées une par une.
- **Phrase après l'arrêt** : pour le `rag`, ou sans aucun texte reçu, « Cet échange peut ne pas être gardé », car aucun texte ne reste à l'écran. Avec un texte de l'assistant : « Ce texte… », comme au plan.
- **Suivi de la fin** : remonter, même un peu, l'arrête (avant, moins de 80 px ne suffisait pas). « Revenir à la fin » apparaît alors au-dessus du champ, aussi pour l'Analyste, qui a le même cadre.

### T021 — Copier une réponse (2026-12-25)

- **Fichiers** : `withoutSources.ts` et son test (déplacés de `workflows/copyResult`), `AnswerCopy.tsx` et son test, `WorkflowResult.tsx`, `ConversationLayout.tsx`, `tableText.ts` (son import).
- **Tests** : rouges (fichiers absents ; 2 cas de `ConversationLayout`), puis verts : `withoutSources` (14), `AnswerCopy` (2), `tableText` (31), `ConversationLayout` (10), `WorkflowResult` (9). Aucune garde demandée.
- **Codes et formules** : `withoutSources` utilise le même lecteur de zones que l'écran (`readZones`). `prix[1]` et `\sqrt[1]{x}` restent ; `[1]` juste après un code part.
- **Choix** : le texte d'une réponse arrêtée ou incomplète de l'assistant se copie aussi, puisqu'il peut ne pas être gardé. Une réponse sans source a un seul bouton, « Copier la réponse » pour un lecteur d'écran.
- **Limite** : un numéro seul sur sa ligne, après un bloc de code, laisse une ligne vide de plus dans la copie sans numéros.

### T022 — Ne refaire que ce qui change : le code et les tests (2026-12-25) ; mesure « après » encore à faire

- **Fichiers** : `Answer.tsx` (un bloc est comparé à ce qu'il était), `ConversationLayout.tsx` (`Message` mémorisé, clé stable), `streaming.test.tsx`, `ConversationLayout.test.tsx`, `measure.tsx`, `samples.ts`.
- **Tests** : « les blocs finis ne sont pas refaits » (4 rendus au lieu de 1) et « les autres messages ne sont pas refaits » (6 au lieu de 2) vus rouges, puis verts : `streaming` (76), `ConversationLayout` (11), `Demo` (4), `Answer` (19). Lint et typecheck verts.
- **AC-2** : chaque exemple de la page est lu petit à petit, puis comparé au même texte affiché d'un coup. Ces cas étaient verts dès l'écriture. Un texte de plus de 600 signes avance de 13 signes à la fois, pour la durée du test.
- **Écart avec P9** : un bloc n'est pas comparé sur son seul texte source. La suite peut changer son sens (`**a*` en fin de texte), donc ce qui a été lu est comparé aussi.
- **Mesure** : une colonne de plus, « 500 formules d'un coup » (`manyFormulas`), après un premier passage qui charge KaTeX. Les textes de T011 ne changent pas. Commande : `node src/demo/runMeasure.mjs`, PC au repos.

### T022 — Mesure « après », premier passage (2026-12-25) : un seuil dépassé

| Affichage | Passage | Morceau, médiane | Morceau, 95 % | Morceau, maximum | React seul, médiane | Tâches > 50 ms | La plus longue | Déplacement | 20 000 signes d'un coup | 60 000 signes d'un coup | 500 formules d'un coup |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Mise en forme | 1 | 22,7 | 37,2 | 65,3 | 20,5 | 5 | 69,0 | 0,0748 | 191,3 | 442,0 | 501,0 |
| Mise en forme | 2 | 25,4 | 40,7 | 83,0 | 23,2 | 10 | 88,0 | 0,0748 | 256,5 | 593,7 | 457,0 |
| Mise en forme | 3 | 22,9 | 53,7 | 70,6 | 20,9 | 50 | 75,0 | 0,0748 | 335,4 | 629,8 | 588,9 |

- Mode développement ; une relecture (019) tournait en même temps. Texte brut inchangé : 5 ms par morceau.
- **Tenu** : 60 000 signes en moins d'une seconde. **Dépassé** : 50 ms par morceau, en fin de réponse. P9 s'applique : un rendu par image, puis la relecture du seul dernier bloc si cela ne suffit pas.

### T022 — Ne relire que la fin, et ne plus bouger (2026-12-25)

- **Où part le temps** (15 000 à 20 000 signes, médianes) : Markdown (micromark) 35 ms ; zones, masque et coût 0,8 ms ensemble ; comparaison des blocs 0,7 ms. La mise en page est la petite différence entre « morceau » et « React seul ». C'est donc la lecture seule qui dépassait.
- **Fichiers** : `growingAnswer.ts` et son test, `readAnswer.ts` (`readFrom`), `Answer.tsx`, `BlockActions.tsx`, `useChat.ts`, `ConversationFrame.tsx`, `measure.tsx`, `Demo.tsx`.
- **Un rendu par image** (`useChat.ts`) : 2 tests rouges, puis verts. Un onglet caché n'a pas d'image : le texte attend l'événement suivant ou la fin, rien ne se perd. « Arrêter » montre d'abord ce qui est reçu. La mesure envoyait déjà un morceau par image : ce changement n'y paraît pas.
- **Ne relire que la fin** : Markdown repart du dernier bloc qui commence une ligne, après une ligne vide, hors d'une liste qui peut continuer et hors d'une balise ouverte. Les zones, le masque, les sources et la limite de coût se calculent toujours sur le texte entier ; `zones.ts`, `mask.ts` et `hostile.ts` ne changent pas. Une réponse terminée est relue en entier.
- **Preuve** : `growingAnswer.test.ts` compare la lecture par la fin à la lecture entière, morceau par morceau, sur chaque exemple de la démo et sur 100 textes au hasard. Hors des tests, 4 000 autres textes, 145 827 lectures : aucun écart. Test et code écrits ensemble, donc rougis après coup : sans la règle des listes, sans celle des balises, sans celle de la marque d'ordre des octets, sans aucune règle, et sans le raccourci, un test au moins est rouge. Fichier restauré, empreinte `a5e06eb3388e`.
- **Défaut d'avant, trouvé par cet essai et corrigé** : une marque d'ordre des octets au début d'une réponse décalait d'un signe les textes montrés tels quels. Test rouge, puis vert.
- **Déplacement** : deux causes, toutes deux chez nous. 0,071 sur 0,075 : la barre de défilement, qui apparaît et rétrécit le texte ; sa place est maintenant gardée, dans la Discussion et dans la mesure. À la fin de la réponse, les boutons agrandissaient chaque bandeau de code et de tableau (0,374, que l'ancienne mesure ne voyait pas) ; leur hauteur est réservée. Reste 0,02, surtout quand les numéros de source deviennent des boutons.
- **La mesure change sur trois points** : le texte arrive comme dans la Discussion (`inProgress`), la place de la barre est gardée, et une colonne donne la fin de la réponse. Mêmes textes. La première ligne ci-dessous est refaite dans ces conditions, avec la lecture entière.

| Mise en forme, passages 1 / 2 / 3 | Morceau, médiane | Morceau, 95 % | Morceau, maximum | Tâches > 50 ms | Déplacement | Fin de la réponse | 20 000 signes d'un coup | 60 000 signes d'un coup | 500 formules d'un coup |
|---|---|---|---|---|---|---|---|---|---|
| Lecture entière | 20,3 / 22,6 / 19,2 | 41,3 / 40,4 / 38,2 | 90,5 / 94,7 / 83,8 | 9 / 8 / 5 | 0,374 | 131 / 123 / 113 | 184 / 148 / 160 | 421 / 453 / 393 | 810 / 365 / 377 |
| Lecture de la fin | 3,5 / 3,0 / 2,8 | 5,9 / 4,9 / 5,4 | 33,1 / 8,4 / 8,2 | 1 / 1 / 1 | 0,022 / 0,021 / 0,021 | 113 / 109 / 105 | 173 / 145 / 139 | 391 / 414 / 527 | 432 / 346 / 732 |

- **Tenu** : 50 ms par morceau (33 au plus) et 60 000 signes en moins d'une seconde. Mode développement.
- **Limite 1** : la seule tâche de plus de 50 ms qui reste est la fin de la réponse, une fois, 105 à 113 ms. Elle est relue en entier et ses boutons arrivent. Le seuil de la spec ne parle que des morceaux.
- **Limite 2** : une réponse faite d'une seule liste ou d'un seul tableau de 20 000 signes n'a pas d'endroit où repartir. Sa lecture reste à 35 ms en médiane, 96 au plus, comme avant : le seuil n'y est pas tenu. Un seul code : 5 ms ; un seul paragraphe : 22 ms, 40 au plus.
- **Limite 3** : à 360 px, les boutons d'un tableau peuvent passer sous son nom ; ce bandeau gagne alors une ligne à la fin.

### T023 — Clavier et version livrée (2026-12-25)

- **Fichiers** : `features/answer/keyboard.test.tsx`, `src/demo/build.test.ts`. Aucune correction nécessaire dans `features/answer/`.
- **Tests** : verts dès l'écriture, car le comportement existait : `keyboard` (4), `build` (3, environ 3 s, rien n'est écrit sur le disque).
- **Garde** : `src/demo/` importé depuis `App.tsx` → 1 rouge ; restauré, empreinte `6b779a1315c8`. En plus, une zone de code recréée à sa fermeture → le test du focus est rouge ; restaurée.
- **Clavier** : chaque arrêt de Tab est vérifié dans l'ordre, avec son nom (« Copier le code SQL », « Tout afficher (60 lignes) du tableau 1 »). Le focus reste sur un code ou un tableau pendant que le texte arrive, à la fin de la réponse et quand la couleur vient.
- **Poids** : lecture et composants, 34,6 ko compressés ; borne resserrée de 55 à 40 ko. Premier chargement de Forge : 194 ko compressés. KaTeX et la couleur du code n'y sont pas.

### Deux défauts vus dans la vraie Discussion (2026-12-25)

- **« Revenir à la fin » restait affiché** alors que tout tenait à l'écran (`useFollowEnd.ts`). Le suivi reprend maintenant dès que la fin est visible : texte plus court, fenêtre agrandie. Deux tests ajoutés à `ConversationLayout.test.tsx`.
- **Texte et champ décalés** d'environ 7 px sur ordinateur (`ConversationFrame.tsx`) : le champ garde la même place que la barre de défilement. Vu dans Chrome à 1 280, 840 et 390 px : mêmes bords, au demi-pixel près.
- **Délais des tests** : trois tests de l'interface ont dépassé 5 s quand le PC était chargé, sans être faux. `testTimeout` passe à 30 s. Pour les textes hostiles (`readAnswer.test.ts`), une lecture de plus de 8 s est refaite une fois : un pic à 10,7 s a été vu sur `** a`, mais le même texte, lu deux fois de suite, prend 0,6 s au plus et reste proportionnel à sa taille.

### T026 — La place du passage cité (2026-12-25)

- **Pourquoi** : la moitié droite de l'écran restait vide tant qu'aucune source n'était ouverte.
- **Comment** : `Citations` marque le passage ouvert (`data-source`) ; `ChatFrame` et `WorkflowFrame` lui font une place en CSS (`:has`). Les phrases d'attente (« Le passage cité s'affichera ici. ») disparaissent.
- **Tests** : `ChatPanel`, `ConversationLayout`, `AnalystConversation` et `workflows` verts. Test écrit après le code, puis vu rouge sans `data-source` ; restauré, empreinte `fd3d948e37f2`.
- **Vu dans Chrome** : à 1 280 px, la réponse passe de 720 à 487 px à l'ouverture, puis revient ; la source cliquée reste visible (50 px plus bas) ; le focus va au passage, puis revient au numéro. À 390 px, rien ne change.

### T024 — Les règles changées (2026-12-25)

- **Fichiers** : ceux de la tâche, plus `docs/frontend/regles.md`. Une ligne « Remplacé par la 025 » sous FR-59 (004), FR-10 (012) et FR-20 (018).
- **`AnswerText`** ne sert plus qu'à la page de démonstration, pour le texte brut de la mesure ; il reste aussi le propriétaire du type `CitationMarkers`. Gardé.

### T025 — Parcours dans Chrome (2026-12-25), sans modèle

- **Page de démonstration** à 360 et 1 440 px, clair et sombre : la page ne défile jamais à l'horizontale, rien ne sort de l'écran hors d'une zone qui défile.
- **Contrastes** : 1 301 textes mesurés par thème, aucun sous 4,5:1 ; couleurs du code entre 7,1:1 et 10,3:1.
- **Arabe** : textes, listes et tableau de droite à gauche ; code et phrase française de gauche à droite.
- **Lien** : adresse entière montrée, focus sur « Annuler », puis rendu au lien ; copie exacte ; ouverture en `noopener noreferrer`, `no-referrer`.
- **CSV** : ouvert dans Excel en français ; aucune formule, `-5,2` et une case sur deux lignes intacts. L'apostrophe de protection se voit (`'=1+1`), comme prévu en T009.
- **Arrêt** : assistant et Documents, à 1 280, 840 et 390 px, avec de fausses réponses ; la question suivante est prouvée par les tests (T019).
- **`\boxed{1}`** : cadre en pointillés, sans fond ni bouton.

### T025 — Premier `check.ps1` complet (2026-12-25) : rouge, sans défaut du produit

- **Serveur, quatre tests rouges** : ils ne connaissaient pas encore les champs de la 025. `answer_id` est tiré au hasard, comme `message_id` qu'il annonce ; `stopped_answer_ids` vaut `null` par défaut. Trois de ces tests comparent deux réponses pour prouver qu'un document Drive exclu ne laisse aucune trace : `answer_id` y est écarté comme `message_id`, et tout le reste est toujours comparé, et identique.
- **Interface, un test rouge** : les formules de la page de démonstration, chargées à la demande, ont pris plus d'une seconde sur un PC chargé. L'attente passe à 10 s (`src/test/setup.ts`).
- **Relancés seuls** : 118 tests du serveur et 26 de l'interface verts.

### T027 à T030 — Corrections après la revue (2026-12-25)

- **Rouge d'abord** : 6 tests de l'interface et 3 du serveur, puis verts. Ensuite, 502 tests de l'affichage et tous ceux des codes, des citations et des réécritures ; lint, types, ruff et mypy verts.
- **Total de formules** : un premier essai à 25 000 signes laissait 6 s de blocage à des matrices vides, d'où le coût de chaque case. Mesures dans jsdom, plus lent qu'un navigateur : la réponse piégée de la revue passe de 3,3 s à 0,05 s ; 2 500 fois `$x$`, de 2,9 à 0,4 s ; pire cas trouvé, presque 100 000 signes, environ 2 s. Non mesuré dans Chrome.
- **Définition et cases** : une définition ne peut plus contenir `&`, car elle répéterait les cases d'une matrice.
- **`$$…$$`** : les cas « short » du fichier commun ont été relus par le lecteur du serveur, et l'interface donne les mêmes. `$$x[1]$$` dans une phrase est maintenant du texte : un test de `test_citations.py` utilise donc `$$x = y[1]$$`.
- **`AnswerText`** : laissé, il sert à la page de démonstration.

### Fin de spec — `check.ps1` complet vert (2026-12-25, `996dbd8`)

- **Serveur** : 5 343 tests verts, 55 non lancés (`live`, `models`, `infra`). **Interface** : 1 523 verts. Ruff, mypy, lint et types verts. Après ce passage, seuls des documents ont changé.
- **Revue** : approuvée au second passage. Reportés dans la 026 : les prix `$$` en début de ligne, et la mesure dans Chrome du pire texte de formules (environ 4,5 s dans jsdom, et non 2 s comme écrit plus haut).
