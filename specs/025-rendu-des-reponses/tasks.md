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

- [ ] **T001** `[P]` `agent` — Le lecteur de codes et de formules.
  - **Tests** — `tests/agents/test_zones.py::test_shared_cases` (fichier commun : cas écrits à la main, emoji et `\r\n` compris, plus quelques centaines de cas courts), `::test_amounts_are_not_formulas`, `::test_hostile_text_is_linear` (100 000 signes ; borne large, contre un temps qui explose).
  - **Fichiers** — `backend/app/agents/rag/zones.py` ; `frontend/src/features/answer/zones.cases.json` ; le test.
  - **Dépend de** : rien. **FR-19, FR-22. AC-11, AC-13.**
- [ ] **T002** `agent` — La vérification des sources laisse intacts codes et formules.
  - **Tests** — `tests/agents/test_citations.py::test_code_and_formulas_are_left_intact`, `::test_real_reference_in_code_moves_after_it` (bloc non fermé, passage perdu, `[NOT_FOUND]`), `::test_every_number_outside_code_was_written_by_the_server` (cas de T001 mêlés à des numéros), `::test_strip_keeps_code` ; `tests/agents/test_blocks_write.py::test_code_survives_a_rewriting` ; `tests/api/test_workflow_rewriting.py::test_code_is_intact_in_the_result`. Le `rag` et l'Analyste utilisent la même fonction.
  - **Fichiers** — `rag/citations.py`, `blocks/write.py`. Les tests actuels de `test_citations.py` restent verts sans modification.
  - **Garde** — contrôle final retiré ; numéro inventé dans un code affiché hors du code.
  - **Dépend de T001. FR-21, FR-22. AC-13.**
- [ ] **T003** `backend` — Une réponse arrêtée ne sert jamais à la suite.
  - **Tests** — `tests/api/test_stopped_answers.py::test_answer_id_is_announced_then_stored`, `::test_answer_stopped_while_it_is_saved_is_never_used` (`rag` et agent configuré ; page fermée juste après l'enregistrement ; question suivante **et** celle d'après), `::test_stopped_answers_do_not_take_the_place_of_turns`, `::test_ids_of_others_change_nothing` (autre conversation, autre personne, autre organisation, inventé : même réponse, mémoire de chacun intacte), `::test_more_than_fifty_ids_is_422`, `::test_ids_are_not_logged`.
  - **Fichiers** — `schemas/agents.py`, `schemas/configured_agents.py`, `routes/agents.py`, `services/conversations.py`, `lib/api.ts` et son test ; `tests/run_parts.py` (`SECURITY`, avec le fichier de T004). Attente changée : `metadata` dans `test_rag_agent.py::test_stream_event_order`.
  - **Garde** — condition retirée de `history()` ; filtre de la personne retiré de la même requête.
  - **Dépend de T004** (même ligne de `run_parts.py`). **FR-29. AC-16.**
- [ ] **T004** `[P]` `backend` — Preuves de l'arrêt, serveur inchangé.
  - **Tests** — `tests/api/test_stopped_runs.py::test_assistant_goes_on_after_a_stop_inside_a_tool` (outil factice qui attend ; l'outil n'est pas relancé ; chaque demande d'outil a sa réponse), `::test_assistant_does_not_know_the_text_it_was_writing`, `::test_stopped_answer_from_documents_leaves_nothing` (`rag`, configuré), `::test_stop_counts_the_maximum_of_the_call` (appels finis au coût réel ; modèle gratuit : 0 ; aucun autre appel).
  - **Fichiers** — ce fichier seulement. Réutilise `Page` (`tests/api/analyst.py`).
  - **Arrêt** — le premier test est **le premier à lancer de la spec**. S'il échoue, ne rien corriger : s'arrêter et prévenir l'utilisateur.
  - **Dépend de** : rien. **FR-28, FR-29. AC-16.**

**Fin de phase 1** — commit et push.

## Phase 2 — Les briques

- [ ] **T005** `frontend` — Les bibliothèques et la lecture du Markdown.
  - **Tests** — `readAnswer.test.ts` : « lit chaque forme de FR-3 » ; « balises, définitions et retraits restent du texte » ; « textes hostiles : lecture bornée, sinon texte brut » (cas de `RichText.test.tsx`, plus `>`, `*`, `_`, `|` et `[` répétés).
  - **Fichiers** — `package.json`, `pnpm-lock.yaml` (les 13 paquets du plan) ; `readAnswer.ts`. Limites de taille et de profondeur notées au Journal.
  - **Dépend de l'accord sur le plan. FR-3, FR-5. AC-3, AC-21.**
- [ ] **T006** `frontend` — Les zones et le masque, côté interface.
  - **Tests** — `zones.test.ts` « mêmes cas que le serveur » ; `mask.test.ts` : « longueur et positions gardées » ; « `[**1**]` et `&#91;1]` ne deviennent jamais un numéro » ; « désaccord avec micromark : aucun numéro » ; « `2**3 et 2**4` reste tel quel ».
  - **Fichiers** — `zones.ts`, `mask.ts`.
  - **Garde** — numéros cherchés dans le texte décodé au lieu du texte source.
  - **Dépend de T001, T005. FR-19, FR-21, FR-23. AC-11, AC-12.**
- [ ] **T007** `[P]` `frontend` — Les adresses permises.
  - **Test** — `safeAddress.test.ts` « adresses interdites » (chaque genre de FR-7, avec majuscules, espaces et caractères invisibles) ; « chaque avertissement de FR-8 ».
  - **Fichiers** — `safeAddress.ts`.
  - **Garde** — nom d'utilisateur accepté dans l'adresse.
  - **Dépend de** : rien. **FR-7, FR-8. AC-5.**
- [ ] **T008** `frontend` — Le lien et sa confirmation.
  - **Tests** — `LinkDialog.test.tsx` « adresse entière, forme sans ambiguïté et avertissements » ; « annuler et Échap ne chargent rien et rendent le focus » ; « ouvrir : adresse exacte, sans provenance, et redemandé à chaque fois ».
  - **Fichiers** — `AnswerLink.tsx`, `LinkDialog.tsx`.
  - **Garde** — `noreferrer` retiré ; `<a>` à la place du bouton dans la réponse.
  - **Dépend de T007. FR-8, FR-9. AC-6.**
- [ ] **T009** `[P]` `frontend` — Le texte d'un tableau, pour la copie et le CSV.
  - **Test** — `tableText.test.ts` « aucune case ne devient une formule » (cas de l'AC-10, tabulation et signes pleine largeur en plus) ; « accents, arabe, guillemets et lignes ».
  - **Fichiers** — `tableText.ts`.
  - **Garde** — espaces de tête non ignorés avant `=`.
  - **Dépend de** : rien. **FR-16, FR-17. AC-10.**
- [ ] **T010** `[P]` `frontend` — Le bloc de code, sans couleur.
  - **Tests** — `CodeBlock.test.tsx` « nom, texte et copie exacts » (les 14 langages, absent, inconnu) ; « long : réduit, copié en entier » ; « nom de fichier fermé, texte pour un langage exécutable » ; « caractères invisibles visibles ».
  - **Fichiers** — `CodeBlock.tsx`, `languages.ts`.
  - **Garde** — nom du langage de la réponse utilisé dans le nom du fichier.
  - **Dépend de** : rien. **FR-10, FR-12, FR-13, FR-14. AC-7, AC-8.**
- [ ] **T011** `[P]` `frontend` — La page de démonstration et la mesure « avant ».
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
