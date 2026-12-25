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

- [ ] **T012** `frontend` — Le registre et les textes.
  - **Tests** — `Answer.test.tsx` « chaque forme de FR-3 » ; « contenu piégé, dans chaque place » ; « un bloc mal formé ou en panne laisse les autres intacts » ; « arabe : chaque bloc dans son sens ». Reprend tous les cas de `RichText.test.tsx` ; seules les attentes listées dans le plan changent.
  - **Fichiers** — `Answer.tsx`, `blocks.tsx`, `BlockBoundary.tsx`.
  - **Garde** — `htmlText` réactivé et image rendue en `<img>`.
  - **Dépend de T006, T008, T010. FR-3, FR-4, FR-5, FR-6. AC-1, AC-3, AC-4, AC-18.**
- [ ] **T013** `frontend` — Les numéros de source dans chaque endroit.
  - **Tests** — `sources.test.tsx` « un numéro vérifié dans chaque endroit » (tableau de FR-21, `[**2**]`, `[9]`, `&#91;1]`) ; « `[1](https://…)` ouvre la source, jamais le site » ; « la phrase avant une source ouverte est soulignée ».
  - **Fichiers** — `CitationButton.tsx`, `blocks.tsx`, `chat/AnswerText.tsx`.
  - **Garde** — bouton permis dans un nœud de code.
  - **Dépend de T012. FR-21, FR-23. AC-12.**
- [ ] **T014** `[P]` `frontend` — Le bloc tableau.
  - **Tests** — `TableBlock.test.tsx` « alignement et lignes restantes » ; « copie et export : toutes les lignes, sans numéros de source » ; « trop de cases : texte ; texte collé dessous : paragraphe ».
  - **Fichiers** — `TableBlock.tsx`.
  - **Dépend de T009, T013. FR-15, FR-16. AC-9, AC-10.**
- [ ] **T015** `[P]` `frontend` — Les formules.
  - **Tests** — `Formula.test.tsx` « chaque genre de formule, lisible par un lecteur d'écran » ; « montants : du texte » ; « invalide, trop longue, sans fin, `\href`, `\includegraphics`, `\htmlClass` : telle qu'écrite, sans requête » ; « une formule n'agit pas sur la suivante ».
  - **Fichiers** — `Formula.tsx`, `katex.ts` (chargé à la demande), `formula.css`.
  - **Garde** — `trust: true` ; `macros` partagé.
  - **Dépend de T012. FR-18, FR-19, FR-20. AC-11.**
- [ ] **T016** `[P]` `frontend` — La couleur du code.
  - **Tests** — `highlight.test.ts` « chaque langage a sa couleur, texte identique » ; « grammaire en échec ou code trop long : sans couleur » ; « codes hostiles en bash, rust, yaml, javascript, c++ et xml : pas de blocage ».
  - **Fichiers** — `highlight.ts` (à la demande), `CodeBlock.tsx`, `index.css`.
  - **Repli** — une grammaire 11.13 incompatible avec `lowlight` : voir P6 du plan, et le noter au Journal.
  - **Dépend de T005, T012. FR-11. AC-7.**
- [ ] **T017** `frontend` — Analyste et workflows.
  - **Tests** — `chat/AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx` « même affichage ; question, passage et nom en texte brut » ; texte à valider d'un workflow compris.
  - **Fichiers** — `AnalysisResult.tsx`, `WorkflowResult.tsx`, `ApprovalStep.tsx` ; supprimer `RichText.tsx` et son test, après avoir vérifié que chaque cas est repris ; `src/demo/Demo.tsx` montre alors `Answer`.
  - **Dépend de T011 (mesure faite), T014. FR-1. AC-1.**
- [ ] **T018** `frontend` — La Discussion et le brouillon.
  - **Tests** — `chat/ChatPanel.test.tsx`, `chat/ConfiguredConversation.test.tsx` « même affichage ; question, passage et nom en texte brut » ; `streaming.test.tsx` « contenu incomplet » (chaque ligne de FR-24) ; « brouillon sans action, remplacé en entier ». Attente changée : « réponse piégée affichée en texte brut ».
  - **Fichiers** — `ConversationLayout.tsx`, `Answer.tsx` (mode en cours).
  - **Garde** — numéro ou lien actif dans un brouillon.
  - **Dépend de T017. FR-1, FR-24, FR-25. AC-1, AC-14.**

**Fin de phase 3** — commit et push.

## Phase 4 — La vie de la réponse

- [ ] **T019** `frontend` — Arrêtée ou coupée : l'état.
  - **Tests** — `chat/useChat.test.tsx` « arrêter, pour chaque agent » (texte gardé ou brouillon effacé, question suivante dans la même conversation, identifiants arrêtés envoyés à chaque fois, 50 au plus) ; « `final` reçu avant l'arrêt : affiché » ; « connexion coupée » ; « arrêt avant `metadata` ».
  - **Fichiers** — `useChat.ts`.
  - **Garde** — brouillon gardé après un arrêt ; identifiants envoyés une seule fois.
  - **Dépend de T003, T018. FR-27 à FR-30. AC-16, AC-17.**
- [ ] **T020** `frontend` — « Arrêter », les annonces et le retour à la fin.
  - **Tests** — `chat/ConversationLayout.test.tsx` « Arrêter remplace Envoyer, le champ reste utilisable » ; « annonces : en cours, terminée, arrêtée, jamais le texte » ; « remonter, puis revenir à la fin » ; « après l'arrêt : ce qui n'est peut-être pas gardé, et la dépense, sans montant ».
  - **Fichiers** — `ConversationFrame.tsx`, `ConversationLayout.tsx`, `useFollowEnd.ts`.
  - **Dépend de T019. FR-26, FR-28, FR-30. AC-15, AC-16, AC-19.**
- [ ] **T021** `frontend` — Copier une réponse.
  - **Tests** — `withoutSources.test.ts` (déplacé de `copyResult.test.ts`, plus « ni le code ni les formules ne changent ») ; `AnswerCopy.test.tsx` « avec ou sans les numéros, seulement une fois terminée ».
  - **Fichiers** — `withoutSources.ts`, `AnswerCopy.tsx`, `WorkflowResult.tsx` ; `ConversationLayout.tsx`.
  - **Dépend de T006, T020. FR-31. AC-13.**
- [ ] **T022** `frontend` — Ne refaire que ce qui change ; mesure « après ».
  - **Tests** — `streaming.test.tsx` « chaque exemple : petit à petit ou d'un coup, même affichage, rien ne disparaît » ; « les blocs finis ne sont pas refaits » ; `chat/ConversationLayout.test.tsx` « les autres messages ne sont pas refaits ».
  - **Fichiers** — `Answer.tsx`, `ConversationLayout.tsx`, `useChat.ts` (identifiant stable).
  - **Mesure** — mêmes textes que T011. Un seuil dépassé : regrouper par image, puis mesurer ; encore dépassé : relire seulement le dernier bloc. Sinon, ne rien ajouter.
  - **Dépend de T011, T021. FR-2, FR-24. AC-2, AC-14, AC-21.**

**Fin de phase 4** — commit et push.

## Phase 5 — Clôture

- [ ] **T023** `frontend` — Clavier et version livrée.
  - **Tests** — `keyboard.test.tsx` « tout au clavier, focus stable, chaque bouton dit ce qu'il concerne » ; `src/demo/build.test.ts` « la page de démonstration est absente de la version livrée » ; « formules et couleurs hors du premier fichier » ; « poids ajouté sous la borne ».
  - **Fichiers** — ces tests ; corrections dans `features/answer/`.
  - **Garde** — `src/demo/` importé depuis `App.tsx`.
  - **Dépend de T015, T016, T022. FR-32. AC-19, AC-21, AC-22.**
- [ ] **T024** `docs` — Les règles changées.
  - **Fichiers** — `docs/frontend/securite.md`, `docs/frontend/structure.md`, `docs/conventions.md`, `docs/architecture.md` (contrat, mémoire du `rag`, échange écarté pour la 014), `docs/backend/regles.md` (zones : deux lecteurs, un fichier de cas), `frontend/CLAUDE.md` ; une ligne « remplacé par la 025 » dans les specs 004, 012 et 018.
  - **Dépend de T023.**
- [ ] **T025** `docs` — Clôture.
  - **Parcours navigateur** — page de démonstration à 360 et 1 440 px, thèmes clair et sombre, sans défilement horizontal de la page ; contrastes, couleurs du code comprises ; `\boxed{1}` ne ressemble pas à une source ; arabe ; lien ouvert, annulé, copié ; CSV ouvert dans un tableur en français ; arrêt et question suivante, avec un modèle local ou factice. **Aucun modèle payant sans accord de l'utilisateur.**
  - **Vérification** — mise à jour avec `main`, puis `.\scripts\check.ps1` complet et vert, une seule fois. Résultat, mesures et écarts au Journal.
  - **Dépend de T024. AC-20.**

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
