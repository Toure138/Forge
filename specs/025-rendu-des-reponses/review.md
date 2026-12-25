# Revue : spec 025 — Réponses bien affichées

Date : 2026-12-25 · Code relu : `origin/main` → `996dbd8` · **Verdict : APPROUVÉ, sous réserve d'un `check.ps1` complet et vert sur le code final**

Deux passages. Le premier (`e292e1f`) demandait des changements : 3 problèmes majeurs, 3 mineurs. Les corrections (`996dbd8`) tiennent. Il reste 0 bloquant, 0 majeur et 3 mineurs, dont aucun n'empêche la fusion.

**`check.ps1`** : un passage complet tournait sur `996dbd8` pendant cette relecture. Son résultat n'est pas connu ici.

## Ce qui a été vérifié, et comment

- **Premier passage** : lecture de tout le code, du contrat, des documents et des tests cités ; trois sondes hors du dépôt.
- **Second passage** : lecture des corrections ; un tirage au hasard sur les fonctions du serveur et deux sondes de l'interface, hors du dépôt, sans base de données ni réseau.
- Les durées viennent d'un PC chargé, dans jsdom : ce sont des ordres de grandeur.

**Non vérifié** :

- le résultat du `check.ps1` ; aucun fichier de tests du dépôt n'a été relancé pendant la revue ;
- les tests et gardes « vus rouges » : seul le Journal le dit ;
- le parcours dans Chrome, les contrastes, Excel et les mesures de vitesse : Journal seulement, et avant les corrections ;
- un lecteur d'écran réel, un vrai modèle.

## Premier passage : problèmes et suites

| N° | Gravité | Problème | Suite |
|---|---|---|---|
| 1 | Majeur | Formule sur plusieurs lignes dans une citation : `x = 1` s'affichait `> x = 1 >` | ✅ corrigé (T027) |
| 2 | Majeur | Beaucoup de formules bloquaient la page : 3 400 signes, 87 000 éléments, 3,3 s, sans limite au total | ✅ corrigé (T028) |
| 3 | Majeur | Deux `$$` éloignés devenaient une formule ; une ligne d'un tableau de prix disparaissait | ✅ corrigé pour les cas signalés (T029) ; reste le problème A |
| 4 | Mineur | Échap ne fermait pas un passage ouvert depuis la liste des sources | ✅ corrigé (T030) |
| 5 | Mineur | La même phrase relue à chaque numéro | ✅ corrigé (T030) |
| 6 | Mineur | `AnswerText` ne sert plus qu'à la page de démonstration | Laissé, choix assumé |

## Second passage : ce qu'on a essayé de casser

- **Les deux lecteurs** (`zones.py`, `zones.ts`) : 40 000 textes au hasard, riches en `$$`. Aucun écart.
- **« Tout `[n]` hors zone a été écrit par le serveur »** : 240 000 vérifications, 22 000 formules `$$` dans les réponses. Aucun contre-exemple, y compris quand un numéro retiré change ce qui est une formule.
- **Temps de lecture** : proportionnel jusqu'à 200 000 signes, sur huit textes hostiles à la nouvelle règle. Vérifier 100 000 signes prend 1,2 s au plus.
- **Citation** (`mask.ts`) : les `>` ne partent que dans une citation, et pas plus que sa profondeur. La longueur du masque et le texte source ne changent jamais (40 000 textes). 90 000 `>` de suite : aucune erreur, 12 ms.
- **Total de formules** : même lecture signe par signe et d'un coup, sur 6 000 textes au hasard et sans erreur. Le total est décidé dans l'ordre du texte : une formule déjà dessinée le reste.
- **Contournement du total** : 29 commandes répétées, sans définition (`\binom`, `\\`, `\KaTeX`, `\frac`, `array`, `gather`, primes…). Le travail reste borné, quelle que soit la longueur de la réponse. Voir le problème B.
- **Réponse piégée du premier passage**, à 59 000 signes : 0,35 s et 4 300 éléments. 15 000 fois `$x$` : 1,4 s et 6 500 éléments.
- **Échap** (`Citations.tsx`) : n'agit que si un passage est ouvert, et l'événement ne va pas plus loin. Le focus revient à ce qui avait ouvert le passage.

## Critères d'acceptation

| AC | Test | Statut | Note |
|---|---|---|---|
| 1 | `Answer.test.tsx` « chaque forme de FR-3 » ; « même affichage ; question, passage et nom en texte brut » dans `ChatPanel`, `ConfiguredConversation`, `AnalystConversation`, `WorkflowResult`, `ApprovalStep` | ✅ couvert | Les écrans vérifient cinq formes ; toutes passent par le même composant |
| 2 | `streaming.test.tsx` « petit à petit ou d'un coup… » ; `growingAnswer.test.ts` | ✅ couvert | Chaque exemple de la page |
| 3 | `Answer.test.tsx` « contenu piégé, dans chaque place » | ✅ couvert | 16 contenus, 7 places |
| 4 | `Answer.test.tsx` « un bloc mal formé ou en panne… », « tableau mal formé » ; `zones.cases.json` « prices in the rows of a table » | ✅ couvert | Reste le problème A |
| 5 | `safeAddress.test.ts` « adresse interdite » | ✅ couvert | 36 adresses |
| 6 | `LinkDialog.test.tsx` | ✅ couvert | |
| 7 | `CodeBlock.test.tsx` « nom, texte et copie exacts », « long » ; `highlight.test.ts` | ✅ couvert | |
| 8 | `CodeBlock.test.tsx` « caractères invisibles visibles » et noms de fichier | ✅ couvert | |
| 9 | `TableBlock.test.tsx` « alignement et lignes restantes » | ✅ couvert | |
| 10 | `tableText.test.ts` ; `TableBlock.test.tsx` « copie et export » | ✅ couvert | 17 autres cas essayés : aucune formule avec `;` |
| 11 | `Formula.test.tsx` ; `test_zones.py::test_amounts_are_not_formulas` ; `mask.test.ts` « sans les signes de sa citation » | ✅ couvert | Les trois montants de l'AC, et les deux gammes de prix ajoutées |
| 12 | `sources.test.tsx` ; `mask.test.ts` | ✅ couvert | |
| 13 | `test_citations.py` (codes intacts, référence déplacée, invariant) ; `test_blocks_write.py::test_code_survives_a_rewriting` ; `test_workflow_rewriting.py::test_code_is_intact_in_the_result` ; `withoutSources.test.ts` | ✅ couvert | `rag` et Analyste : par la fonction commune |
| 14 | `streaming.test.tsx` ; `ChatPanel.test.tsx` « brouillon sans action, remplacé en entier » | ✅ couvert | |
| 15 | `ConversationLayout.test.tsx` « remonter, puis revenir à la fin » | ✅ couvert | |
| 16 | `test_stopped_runs.py` ; `test_stopped_answers.py` ; `useChat.test.tsx` ; `test_model_usage_log.py::test_page_closed_before_the_first_call_is_logged` | ✅ couvert | |
| 17 | `useChat.test.tsx` « connexion coupée » ; `ConversationLayout.test.tsx` | ✅ couvert | Au milieu d'un tableau |
| 18 | `Answer.test.tsx` « arabe : chaque bloc dans son sens » | ✅ couvert | |
| 19 | `keyboard.test.tsx` ; `ConversationLayout.test.tsx` « annonces » | ✅ couvert | |
| 20 | Parcours dans Chrome, Journal T025 | ✅ manuel | Prévu ainsi au plan ; non rejoué |
| 21 | `readAnswer.test.ts` « textes hostiles » ; `mask.test.ts` « au-delà d'un total par réponse » ; « les autres messages ne sont pas refaits » ; `build.test.ts` | ✅ couvert | Lecture et dessin bornés ; voir le problème B |
| 22 | `build.test.ts` ; `Demo.test.tsx` | ✅ couvert | |
| 23 | `ChatPanel.test.tsx` « la place du passage… », « fermer la citation rend le focus » ; `Citations.test.tsx` (Échap depuis la liste) | ✅ couvert | |

## Constitution

Aucun écart. Pas de vrai modèle dans les tests, aucun prompt changé, aucune migration, aucun droit, aucun secret. Les dépendances sont justifiées par l'ADR-0017.

## Sécurité : ce qui tient

- **HTML et liens** : aucun `dangerouslySetInnerHTML`. Une balise ou une image reste du texte. Le seul `<a>` tiré d'une réponse est dans la fenêtre de confirmation.
- **Arrêt** : `history()` ajoute une condition d'exclusion à une requête déjà limitée à la conversation, à l'organisation et à la personne. L'identifiant d'une autre personne donne la même réponse qu'un identifiant inventé (test). Plus de 50 : 422. Rien dans les journaux (test, requêtes SQL comprises).
- **Ce qui est enregistré et compté** : assistant, la question et les étapes finies ; `rag`, rien, ou un échange écarté ensuite. L'appel coupé compte sa réserve entière.
- **Sources** : le serveur relit son propre résultat, et l'interface cherche les numéros dans le texte source. Aucune imitation trouvée.
- **Contrat** : `schemas/agents.py`, `schemas/configured_agents.py` et `lib/api.ts` concordent.
- **Non-révélation Drive** (`e292e1f`) : tests non affaiblis. `answer_id` est tiré au hasard avant la recherche, sans lien avec les documents, et tout le reste est encore comparé.

## Problèmes restants (mineurs)

**A. Des prix `$$` en début de ligne forment encore une formule.** `rag/zones.py:189`, `answer/zones.ts:166`

- *Liste* : `- $$ : Le Zinc` puis `- $$ : La Table` donnent un seul élément, qui affiche « :LeZinc− : La Table ».
- *Tableau sans barre au début des lignes* : `$$ | Zinc` puis `$$ | Table` donnent une seule ligne.
- *Même ligne* : `| Zinc | $$ | n = 4 | $$ |` perd deux cases, à cause du `=`.
- C'est la règle acceptée (P3), mais FR-19 dit « dans une phrase ou un tableau ». Aucune fausse source n'en sort.
- *Correction possible* : sur plusieurs lignes, exiger qu'aucun mot ne suive le `$$` de fin ; sur une ligne, refuser un contenu avec `|` entouré d'espaces. Environ 15 lignes dans les deux lecteurs, plus les cas communs. Sinon, écrire cette limite dans le plan.

**B. Un total de formules plein reste sensible.** `answer/hostile.ts:71`

- 10 formules de 1 990 signes faites de primes (`x'x'…`) créent 139 000 éléments : environ 4,5 s dans jsdom, dont 0,5 s pour KaTeX seul. `gather` avec des lignes vides : 128 000 éléments.
- C'est borné, et réservé à un texte piégé. Le Journal annonce « environ 2 s » pour le pire cas : ce chiffre est trop bas.
- *Correction possible* : mesurer ce cas dans Chrome. S'il dépasse une seconde, compter aussi `\\` et `'` dans le coût. 2 lignes.

**C. `AnswerText`** : laissé pour la page de démonstration. Le tableau des fichiers du plan dit encore qu'il « garde le texte brut des passages », ce qui n'est pas le cas. Une ligne à corriger.

## Recommandations

- Avant la fusion : un `check.ps1` complet et vert sur le code final, puis cocher T025 et passer la spec en `done`.
- A et B peuvent attendre une correction rapide. Toute correction de A change `zones.cases.json` et les deux lecteurs ensemble, et demande un nouveau `check.ps1` complet.

**Résultat du `check.ps1` complet** (`996dbd8`, 2026-12-25) : vert. La réserve est levée.
