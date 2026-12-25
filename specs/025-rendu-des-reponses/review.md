# Revue : spec 025 — Réponses bien affichées

Date : 2026-12-25 · Code relu : `origin/main` → `e292e1f` · **Verdict : CHANGEMENTS REQUIS**

Aucun problème bloquant. 3 problèmes majeurs, 3 mineurs. Aucune fuite, aucune exécution de code et aucune requête cachée n'a été trouvée. Les trois problèmes majeurs viennent des formules.

**`check.ps1`** : le premier passage complet était rouge (Journal, T025). Un second tournait sur `e292e1f` pendant cette revue ; son résultat n'est pas connu ici. Après les corrections, il en faut de toute façon un nouveau, complet et vert.

## Ce qui a été vérifié, et comment

- **Par exécution** : trois sondes écrites hors du dépôt, avec les vrais composants, dans jsdom. PC chargé : les durées sont des ordres de grandeur.
- **Par lecture seule** : le code du serveur et de l'interface, le contrat, les documents changés, et les tests cités plus bas. Aucun fichier de tests du dépôt n'a été relancé pendant la revue.

**Non vérifié** :

- le résultat du `check.ps1` en cours ;
- les gardes « vues rouges » : seul le Journal le dit ;
- le parcours dans Chrome, les contrastes, Excel et les mesures de vitesse : Journal seulement ;
- un lecteur d'écran réel, un vrai modèle ;
- le blocage de la page par les formules dans un vrai navigateur : mesuré dans jsdom.

## Critères d'acceptation

| AC | Test | Statut | Note |
|---|---|---|---|
| 1 | `Answer.test.tsx` « chaque forme de FR-3 » ; « même affichage ; question, passage et nom en texte brut » dans `ChatPanel`, `ConfiguredConversation`, `AnalystConversation`, `WorkflowResult`, `ApprovalStep` | ✅ couvert | Les écrans vérifient cinq formes ; toutes passent par le même composant |
| 2 | `streaming.test.tsx` « petit à petit ou d'un coup… » ; `growingAnswer.test.ts` | ✅ couvert | Chaque exemple de la page |
| 3 | `Answer.test.tsx` « contenu piégé, dans chaque place » | ✅ couvert | 16 contenus, 7 places |
| 4 | `Answer.test.tsx` « un bloc mal formé ou en panne… », « tableau mal formé » | ⚠️ partiel | Un `$$` dans deux lignes d'un tableau en efface une (problème 3) |
| 5 | `safeAddress.test.ts` « adresse interdite » | ✅ couvert | 36 adresses |
| 6 | `LinkDialog.test.tsx` | ✅ couvert | |
| 7 | `CodeBlock.test.tsx` « nom, texte et copie exacts », « long » ; `highlight.test.ts` | ✅ couvert | |
| 8 | `CodeBlock.test.tsx` « caractères invisibles visibles » et noms de fichier | ✅ couvert | |
| 9 | `TableBlock.test.tsx` « alignement et lignes restantes » | ✅ couvert | |
| 10 | `tableText.test.ts` ; `TableBlock.test.tsx` « copie et export » | ✅ couvert | 17 autres cas essayés pendant la revue : aucune formule avec `;` |
| 11 | `Formula.test.tsx` ; `test_zones.py::test_amounts_are_not_formulas` | ⚠️ partiel | Formule fausse dans une citation (problème 1) ; `$$` pris pour une formule (problème 3) |
| 12 | `sources.test.tsx` ; `mask.test.ts` | ✅ couvert | |
| 13 | `test_citations.py` (codes intacts, référence déplacée, invariant) ; `test_blocks_write.py::test_code_survives_a_rewriting` ; `test_workflow_rewriting.py::test_code_is_intact_in_the_result` ; `withoutSources.test.ts` | ✅ couvert | `rag` et Analyste : par la fonction commune |
| 14 | `streaming.test.tsx` ; `ChatPanel.test.tsx` « brouillon sans action, remplacé en entier » | ✅ couvert | |
| 15 | `ConversationLayout.test.tsx` « remonter, puis revenir à la fin » | ✅ couvert | |
| 16 | `test_stopped_runs.py` ; `test_stopped_answers.py` ; `useChat.test.tsx` ; `test_model_usage_log.py::test_page_closed_before_the_first_call_is_logged` | ✅ couvert | |
| 17 | `useChat.test.tsx` « connexion coupée » ; `ConversationLayout.test.tsx` | ✅ couvert | Au milieu d'un tableau |
| 18 | `Answer.test.tsx` « arabe : chaque bloc dans son sens » | ✅ couvert | |
| 19 | `keyboard.test.tsx` ; `ConversationLayout.test.tsx` « annonces » | ✅ couvert | |
| 20 | Parcours dans Chrome, Journal T025 | ✅ manuel | Prévu ainsi au plan ; non rejoué |
| 21 | `readAnswer.test.ts` « textes hostiles » ; « les autres messages ne sont pas refaits » ; `build.test.ts` | ⚠️ partiel | La **lecture** est bornée, pas le **dessin** des formules (problème 2) |
| 22 | `build.test.ts` ; `Demo.test.tsx` | ✅ couvert | |
| 23 | `ChatPanel.test.tsx` « la place du passage… » et « fermer la citation rend le focus » | ✅ couvert | Écart avec FR-33 : problème 4 |

## Constitution

Aucun écart. Pas de vrai modèle dans les tests, aucun prompt changé, aucune migration, aucun droit, aucun secret. Les dépendances sont justifiées par l'ADR-0017.

## Sécurité : ce qui tient

- **HTML et liens** : aucun `dangerouslySetInnerHTML`. Une balise ou une image reste du texte. Le seul `<a>` tiré d'une réponse est dans la fenêtre de confirmation.
- **Arrêt** : `history()` ajoute une condition d'exclusion à une requête déjà limitée à la conversation, à l'organisation et à la personne. L'identifiant d'une autre personne donne la même réponse qu'un identifiant inventé (test). Plus de 50 : 422. Rien dans les journaux (test, requêtes SQL comprises).
- **Ce qui est enregistré et compté** : assistant, la question et les étapes finies ; `rag`, rien, ou un échange écarté ensuite. L'appel coupé compte sa réserve entière. Tout est prouvé.
- **Sources** : le serveur relit son propre résultat, et l'interface cherche les numéros dans le texte source. Aucune imitation trouvée.
- **Contrat** : `schemas/agents.py`, `schemas/configured_agents.py` et `lib/api.ts` concordent.
- **Correction `e292e1f`** : elle n'affaiblit pas les tests de non-révélation Drive. `answer_id` est un `uuid4` créé avant le graphe, sans lien avec les documents. Tout le reste est encore comparé, et `test_stopped_answers.py` prouve par ailleurs que `answer_id` est égal à `message_id`.

## Problèmes

### Majeurs

**1. Une formule sur plusieurs lignes dans une citation s'affiche fausse.** `answer/mask.ts:64`

- *Scénario* : `> $$`, `> x = 1`, `> $$`.
- *Constaté* : l'écran et le lecteur d'écran donnent `> x = 1 >`. Les signes de citation entrent dans la formule. Même défaut avec `\[ … \]`.
- *Gravité* : le sens de la formule change, sans aucun signe d'erreur (FR-18, AC-11).
- *Correction* : si la formule est dans une citation, retirer les `>` du début de ses lignes avant de la dessiner. À défaut, la laisser telle qu'écrite. Environ 10 lignes et un test.

**2. Beaucoup de formules bloquent la page.** `answer/hostile.ts:18`, `answer/katex.ts:80`

- *Scénario* : un document piégé fait écrire `$$\def\a{x…}\def\b{\a\a…}\b\b…$$`, répété.
- *Constaté* : 84 signes donnent 2 171 éléments dans la page. Une réponse de 3 400 signes prend 3,3 s et en crée 87 000. Un texte de 59 000 signes du même genre (environ 700 formules, soit 1,5 million d'éléments) n'est refusé par aucune limite.
- *Sans définition aussi* : 2 500 fois `$x$` (10 000 signes) prennent 2,9 s.
- *Gravité* : chaque formule est bornée, pas leur total. AC-21 demande de ne pas bloquer la page. Le Journal (T015) l'avait noté ; T022 n'a mesuré que 500 formules simples.
- *Correction* : un budget par réponse, par exemple 500 formules et 20 000 signes, une formule avec définition comptant pour 10 000. Au-delà, elles restent telles qu'écrites. Environ 20 lignes et un test.

**3. Deux `$$` éloignés deviennent une formule, et une ligne de tableau disparaît.** `rag/zones.py:174`, `answer/zones.ts:146`

- *Scénario* : `$$` comme niveau de prix.
- *Constaté dans une phrase* : « Le Zinc ($$), la Table ($$) » s'affiche « Le Zinc (`),laTable(`) ».
- *Constaté dans un tableau* : avec `| Zinc | $$ |` puis `| Table | $$ |`, la ligne « Table » disparaît et la case de « Zinc » contient `||Table|`.
- *Gravité* : le contenu n'est plus lisible (FR-5) et le tableau trompe. Le serveur suit la même règle : il déplacerait aussi les sources placées entre les deux `$$`.
- *Correction* : une formule `$$` ne s'étend sur plusieurs lignes que si `$$` commence sa ligne ; sur une seule ligne, hors de ce cas, elle doit contenir `\`, `^`, `_` ou `=`. À changer dans les deux lecteurs et dans `zones.cases.json`. Environ 40 lignes, tests compris. Le plan (P3) est à mettre à jour.

### Mineurs

**4. Échap ne ferme pas un passage ouvert depuis la liste des sources.** `chat/Citations.tsx:132`

- Le focus reste sur la ligne de la liste, hors du passage, et seul le passage écoute Échap. FR-33 cite pourtant les deux façons d'ouvrir. Ce défaut existait avant la 025.
- *Correction* : écouter Échap sur l'élément de liste. Environ 5 lignes et un test.

**5. Ouvrir une source peut prendre un temps non proportionnel.** `answer/sentence.ts:32`

- 60 000 signes suivis de 3 000 fois `[1]` : 0,8 s à l'ouverture de la source 1. La même phrase est relue à chaque numéro.
- *Correction* : ne pas relire une phrase déjà traitée. 2 lignes.

**6. `AnswerText` ne sert plus à la version livrée.** `chat/AnswerText.tsx`

- Il ne reste que pour la page de démonstration, avec 122 lignes de tests. Le commentaire de `Citations.tsx:12` le cite encore, et le plan dit à tort qu'il affiche les passages.
- *Correction* : garder le type `CitationMarkers`, afficher le texte brut de la démonstration avec un simple `<p>`, et supprimer le reste. Environ 200 lignes retirées.

## Recommandations

Tâches correctives à ajouter à `tasks.md` :

- [ ] **T027** `frontend` — Formule dans une citation (problème 1). Test : `Formula.test.tsx` ou `Answer.test.tsx`, « une formule dans une citation garde son sens ».
- [ ] **T028** `frontend` — Budget de formules par réponse (problème 2). Test : `readAnswer.test.ts`, « trop de formules : telles qu'écrites », avec et sans définition.
- [ ] **T029** `agent` + `frontend` — Règle de `$$` dans les deux lecteurs (problème 3). Tests : cas ajoutés à `zones.cases.json`, `test_amounts_are_not_formulas`, un tableau de prix dans `Answer.test.tsx`. Plan P3 à corriger.
- [ ] **T030** `frontend` — Problèmes 4 à 6.

La spec reste en `in-progress`. Ensuite : un `check.ps1` complet et vert, puis une relecture limitée à ces corrections.
