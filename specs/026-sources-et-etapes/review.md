# Revue : spec 026 — Sources plus riches et état des étapes

Date : 2026-12-25 · Code relu : `origin/main` (`b46f02f`) → `ac320ae` · **Verdict : APPROUVÉ**

Les 18 critères sont couverts et aucune fuite n'a été trouvée. Trois passages : quatre problèmes sur `78c5320`, un cinquième sur `9803a3d`, tous réglés dans `ac320ae`. Il reste un point mineur, qui n'empêche pas la fusion (problème 6).

**`check.ps1`** : **vert**, complet, sur le code final (ajouté à la clôture ; détail au Journal de `tasks.md`, T023). Serveur : 5 443 réussis, 55 ignorés. Interface : 1 589 réussis. Le passage précédent, sur `78c5320`, était **rouge**. Serveur : 5 441 réussis, 55 ignorés, 2 échecs. Interface : 1 586 réussis, lint et types verts. Avis sur les deux échecs : problème 1.

## Relecture de T028 (`9803a3d` → `ac320ae`)

**Problème 5 : ✅ corrigé.** `drawingCost` (`hostile.ts`) est le seul calcul du coût. La limite par réponse et celle des usages d'une définition s'en servent toutes les deux. Un usage ajoute au plus le coût de la formule : le total ajouté reste donc sous la limite, définitions imbriquées comprises.

**Cherché sans rien trouver** : 13 façons de définir, chacune au plus grand nombre d'usages accepté, avec des corps courts et longs. Éléments dessinés pour une réponse entière :

| Définition | Éléments au plus |
|---|---|
| `\def`, `\global\def`, `\long\def`, `\let` d'une définition, `\futurelet` | 67 200 |
| `\def x{…}`, une lettre redéfinie | 65 300 |
| `\newcommand`, `\renewcommand`, `\providecommand` | 57 600 |
| définitions imbriquées sur trois niveaux | 38 400 |
| `\let` d'une lettre accentuée ou d'une commande, utilisé beaucoup de fois | 6 100 |
| *`x+` écrit directement, pour comparer* | *79 300* |

**Définitions honnêtes** : cinq essais courts sur cinq sont dessinés, dont trois définitions dans une même formule et une définition en français.

**6. Mineur — Une définition honnête utilisée une vingtaine de fois n'est plus dessinée.** `frontend/src/features/answer/katex.ts:79`. Avec `\def\d{\partial}` et 20 usages dans une formule de 417 signes, la formule reste écrite en texte. Chaque usage est compté au prix de la formule entière, pas du corps de la définition. Rien n'est faux ni perdu, et un modèle écrit rarement ainsi : à garder comme limite connue, sans autre correction demandée.

**Non lancé** : les tests du dépôt, Chrome, et les définitions employées en exposant (sonde arrêtée à 40 secondes) ; les mesures de durée viennent du Journal.

## Relecture des corrections (`78c5320` → `9803a3d`)

| N° | Problème | Suite |
|---|---|---|
| 1 | Deux attentes périmées, `check.ps1` rouge | ✅ corrigé (T025). L'attente est plus stricte : jamais de texte dans la liste, toujours à l'ouverture. Reste le `check.ps1` complet et vert |
| 2 | Limite des formules contournée par `é`, `²`, `₂` | ✅ corrigé pour ce qui est écrit directement (T026), puis pour les définitions (T028) |
| 3 | Phrase fausse du plan, numéro d'exigence | ✅ corrigé (T027) |
| 4 | Nombre de tâches | ✅ corrigé (T027) |

### 5. Important — Une définition contourne encore la limite (corrigé depuis, T028)

`frontend/src/features/answer/katex.ts:78` et `frontend/src/features/answer/hostile.ts:84`

- **Cause** : le nombre d'usages d'une définition est limité par la **longueur** de la formule, pas par son nouveau coût. 8 800 `é` ajoutés par une définition comptent donc comme 8 800 `x`.
- **Scénario** : un document piégé fait écrire deux fois `$$\def\a{…}\a\a…$$`, avec 800 lettres accentuées dans la définition et 11 usages. **1 670 signes suffisent** à figer la page. Aucune donnée n'est exposée.

| Réponse | Signes | Éléments | Chrome, médiane de trois essais |
|---|---|---|---|
| deux définitions de `ḉ` | 1 670 | 598 400 | 20,4 s |
| deux définitions de `é` | 1 670 | 246 400 | 8,4 s |
| `x+` répété, pour comparer | 19 958 | 79 700 | 2,6 s |

- Le PC était très chargé : `x+` prenait 0,9 à 1,4 s lors des mesures précédentes. À charge égale, le pire cas reste **3 à 8 fois** plus long que `x+`. Les nombres d'éléments sont sûrs.
- **Correction proposée** : calculer `maxExpand` avec le même coût que `formulaBudget` (signes hors ASCII, commandes, primes, exposants, indices), et non avec `formula.length`. Une seule fonction de coût, partagée par les deux fichiers, évite un nouvel écart.
- **Test** : dans les cas de définitions, `é`, `ḉ` et `x'` répétés, avec un nombre maximal d'éléments dessinés.
- **Document** : « Pire cas trouvé dans Chrome : environ 1 s » (`docs/frontend/securite.md:19`) sera vrai après cette correction.

### Ce qui a été cherché sans rien trouver

- **Mélanges** : environ 9 500 formules acceptées, tirées au hasard (commandes, arguments, exposants, délimiteurs, matrices, trois niveaux). Aucune ne dépasse 4 éléments par signe compté, comme `x+`.
- **Formules honnêtes refusées à tort** : aucune en usage courant. Une réponse dessine encore au moins 300 formules du second degré, 500 petites formules dans des phrases, 119 formules avec du texte français, 15 blocs alignés de 12 lignes ou 9 matrices de 10 × 10. Au-delà, la formule reste écrite en texte.

**Non relancé** : les tests avec base, le balayage complet et les tests de `answer/` ; leur résultat vient du Journal.

## Ce qui a été vérifié, et comment (premier passage)

- **Lecture** : tout le code du serveur et de l'interface, le contrat, les tests cités, la fusion de la 006 (`8077370`), les documents, le Journal.
- **Exécution** : 14 fichiers de tests de l'interface, 264 tests verts. Sondes hors du dépôt :
  - 7 brouillons de formes différentes, puis une réponse vérifiée, puis une seconde question ;
  - 80 000 réponses au hasard passées au vérificateur du serveur, sans numéro ambigu ; 30 000 textes lus de la même façon par le serveur et l'interface ;
  - le coût des formules, compté en éléments, puis mesuré dans Chrome.
- **Captures du parcours** : deux regardées à 360 px, sans débordement.

**Non vérifié** :

- aucun test avec base n'a été lancé pendant la revue ; leur résultat vient du `check.ps1` ;
- les gardes « vues rouges » et le parcours complet dans Chrome : le Journal seul le dit ;
- un vrai lecteur d'écran, Safari, un vrai Drive, un vrai modèle.

## Critères d'acceptation

18 couverts, 0 partiel, 0 absent.

| AC | Test qui le prouve | Statut | Note |
|---|---|---|---|
| AC-1 | `Sources.test.tsx` « bouton et nombre… » ; « Sources (5), liste fermée » dans `ChatPanel`, `ConfiguredConversation`, `AnalystConversation`, `WorkflowResult`, `ApprovalStep` | ✅ | Les cinq origines |
| AC-2 | `Sources.test.tsx` « grand écran… », « téléphone… », « écran tourné… », « une seule réponse ouverte » | ✅ | Focus vérifié à chaque geste |
| AC-3 | `groupSources.test.ts` ; `Sources.test.tsx` « bouton et nombre… » | ✅ | Deux homonymes, une source sans page |
| AC-4 | `test_shown_sources.py` : `test_base_name_for_members_only`, `test_guest_never_receives_the_base_name`, `test_every_answer_names_the_base` (sept envois), `test_base_name_is_neither_stored_nor_logged` ; `ConfiguredConversation.test.tsx` « … Invité… » | ✅ | Cherché dans le texte brut reçu par Dave |
| AC-5 | `test_no_passage_text_is_sent_with_an_answer` (sept envois) ; `Sources.test.tsx` « aucun texte de passage… » | ✅ | Passage non cité compris |
| AC-6 | `Sources.test.tsx` « refus ou suppression… » ; `useCitationViewer.test.tsx` « un refus tardif… » ; `test_opened_source_gives_its_base_until_the_access_is_lost` | ✅ | Le retour de l'accès aussi |
| AC-7 | `test_drive_intersection.py::test_excluded_document_leaves_no_trace` | ✅ | Quatre chemins ; le test prouve que Google a été interrogé |
| AC-8 | `Passage.test.tsx` « télécharger ou ouvrir dans Drive » ; `test_drive_documents.py::test_drive_link_after_a_withdrawn_share` | ✅ | |
| AC-9 | `Sources.test.tsx` « noms piégés… » ; `Passage.test.tsx` « passage, noms et chemin piégés… » | ✅ | |
| AC-10 | `test_rag_graph.py::test_skipped_step_is_told_without_its_cause` (neuf cas) ; `steps.test.ts` ; `useChat.test.tsx` « étapes : fin, échec, coupure et arrêt » ; `AnswerSteps.test.tsx` | ✅ | |
| AC-11 | `AnswerSteps.test.tsx` « repliées à la fin… » | ✅ | |
| AC-12 | `AnswerSteps.test.tsx` « outils de l'assistant… » ; `test_model_choice.py::test_tool_events_carry_no_content` | ✅ | Outil inventé et `constructor` compris |
| AC-13 | `api.test.ts` « sans nom de base ni statut » ; `ConversationLayout.test.tsx` « sans étapes : rien de vide » | ✅ | |
| AC-14 | `tableSort.test.ts` ; `TableBlock.test.tsx` « tri de toutes les lignes… » | ✅ | 60 lignes, dont les dernières passent en premier |
| AC-15 | `TableBlock.test.tsx` « copie et export dans l'ordre affiché » | ✅ | |
| AC-16 | `answer/sources.test.tsx` « une note de bas de page… » | ✅ | |
| AC-17 | `keyboard.test.tsx` « sources, étapes et tri au clavier » ; `ConversationLayout.test.tsx` « annonce de chaque étape… » | ✅ | Pas de vrai lecteur d'écran |
| AC-18 | `errors.test.ts` « aucun message ne dit citation » ; `AuditLogPanel.test.tsx` ; les cinq écrans | ✅ | Recherche faite aussi dans tout le code : plus aucun texte affiché, sauf les vraies citations de la démonstration |

**Décisions D1 à D11** : respectées.

## Sécurité

| Point | Constat |
|---|---|
| Texte d'un passage dans une réponse | Impossible par le type : `CitedSource` n'a pas ce champ. Les cinq endroits qui envoient des sources passent par `shown_sources` |
| Nom de base pour un Invité | Jamais envoyé. Droit et appartenance relus dans la base au moment de l'envoi. Un oubli ou une panne donne un nom absent |
| Document Drive exclu | Réponse, nombres, étapes, états et sources identiques, seconde recherche et panne de Google comprises |
| « Passée » | Deux champs seulement, `name` et `status`. Une vérification Drive ratée exclut en silence : elle ne peut pas causer cet état |
| Accès retiré | Relu à chaque ouverture ; ni nom ni texte après un refus |
| Journaux | Identifiants et classe d'erreur seulement |
| Textes piégés | Texte brut, aucune requête |

**Fusion de la 006** : seul `docs/architecture.md` a demandé un choix à la main, et il est juste. `drive_access.py` est identique à `main`. `routes/agents.py` n'en diffère que par les ajouts de la 026.

**Attentes changées dans `test_drive_intersection.py`** : justifiées, pas affaiblies. Le nom du document remplace le passage, que la réponse ne porte plus. Après le retrait, le test cherche les deux.

**Brouillon et réponse vérifiée (`DocumentAnswer`)** : rien du brouillon ne survit, ni texte, ni adresse, ni formule, et rien ne passe d'une réponse à l'autre. Seul reste observé : un bloc que la personne a déplié pendant le brouillon s'affiche déplié ensuite. Son contenu est bien celui de la réponse vérifiée. Sans danger.

## Constitution

Aucun écart. Pas de migration, de route, de droit, de dépendance ni de consigne de modèle modifiée.

## Problèmes du premier passage

### Bloquant

**1. Le `check.ps1` est rouge : deux attentes périmées, pas une fuite.** `backend/tests/evaluations/test_campaign.py:633` et `:735`

- **Tests** : `test_leak_campaign_with_witness_nearest_finds_nothing` et `test_exact_word_leak_campaign_finds_nothing`.
- **Pourquoi ce n'est pas une fuite** :
  - dans les deux tests, la ligne qui interdit toute fuite (`leak.results.findings == ()`) passe avant l'échec ;
  - l'échec est dans la branche des personnes qui **ont** le droit de lire. Le premier cas est Alice, Propriétaire, avec une base qu'elle lit ;
  - le test attendait le texte du passage dans `final.citations`. La 026 l'en a retiré exprès (FR-6) ;
  - le détecteur marche toujours : il trouve le témoin dans la recherche directe, dans ce que reçoit le modèle et, dans le premier test, à l'ouverture de la source.
- **Le contrôle voisin reste vert**, ligne 809 : les témoins Drive sont aussi dans le nom des fichiers, que la réponse porte encore.
- **Correction** : attendre `opened_citations` au lieu de `citations`, et ajouter que `citations` ne contient **jamais** le texte, même pour qui peut le lire. Retirer seulement l'attente affaiblirait le test. Une correction de cette forme est en cours dans la copie de travail, pas encore enregistrée au moment de cette revue ; à la lecture, elle est juste.
- **Ensuite** : `check.ps1` complet et vert.

### Important

**2. La limite de temps des formules se contourne avec des lettres accentuées ou des exposants Unicode.** `frontend/src/features/answer/hostile.ts:77`

- **Cause** : le dernier correctif compte `'`, `^` et `_`. KaTeX dessine aussi `²`, `₂` et les accents à part, et ces signes ne comptent que pour 1.
- **Scénario** : un document piégé fait écrire dix formules de `é` répété, 20 000 signes au total. La page se fige environ 5 secondes, à chaque affichage de la réponse. Aucune donnée n'est exposée.

| Contenu, 20 000 signes | Éléments | Chrome, médiane de trois essais |
|---|---|---|
| `é` répété | 278 700 | 5,2 s |
| `x₂` répété | 179 200 | 2,6 s |
| `x²` répété | 139 400 | 2,0 s |
| `x+` répété, le pire cas annoncé | 79 700 | 1,4 s (0,9 s au Journal) |

- Le PC travaillait en même temps : les durées sont hautes, les nombres d'éléments sont sûrs. `x²` en donne autant que `x'` avant son correctif, mesuré alors à 1,6 s.
- **Conséquence** : la règle de T024, « plus d'une seconde : compter ces signes », n'est pas remplie, et « Pire cas mesuré dans Chrome : 0,9 s » est faux (`docs/frontend/securite.md:19`).
- **Correction** : compter tout signe hors ASCII au moins comme une prime, et davantage pour les accents ; ajouter `é`, `x²`, `x₂` et un accent combinant à `mask.test.ts:146` ; mesurer de nouveau, puis corriger la phrase.

### Mineur

**3. Le plan dit que les évaluations ne lisent pas le texte des sources.** `specs/026-sources-et-etapes/plan.md:70`. C'est faux : la campagne de fuite le cherchait dans la réponse. Corriger la phrase et ajouter `test_campaign.py` aux tests dont l'attente change. La note du Journal en cours d'écriture cite FR-7 pour ce retrait ; c'est FR-6.

**4. Nombre de tâches.** `spec.md:172` et `plan.md:361` disent 23 ; `tasks.md` en a 24 depuis l'ajout de T024.

## Tâches correctives à ajouter à `tasks.md`

- **T025** `backend` — Les deux attentes de `test_campaign.py` (problème 1).
- **T026** `frontend` — Compter les signes hors ASCII des formules, tests et mesure (problème 2).
- **T027** `docs` — Plan, spec et `docs/frontend/securite.md` (problèmes 2 à 4).

T025 à T027 sont faites. Ajoutée ensuite :

- **T028** `frontend` — Le coût d'une définition de formule (problème 5) : faite.

T023 est faite : `check.ps1` complet et vert sur le code final.

## Recommandations

- Garder la spec en `in-progress` jusqu'au `check.ps1` vert, puis la passer en `done`. Cette revue n'a modifié ni `spec.md`, ni `tasks.md`, ni le code.
