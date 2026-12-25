# Plan technique de la spec 025 — Réponses bien affichées

**État** : accepté par l'utilisateur le 2026-12-25. [Spec 025](spec.md) · [Tâches](tasks.md) · [ADR-0017](../../docs/adr/0017-liens-confirmes-et-bibliotheques-d-affichage.md) · base : code de la 019 (`59f3263`)

## Résumé de l'approche

Une réponse est lue par **micromark**, qui donne un arbre, puis affichée par nos propres composants React. Aucun HTML n'existe à aucun moment.
Un petit **lecteur de zones**, écrit en Python et en TypeScript et prouvé par les mêmes cas, dit où sont les codes et les formules. Le serveur n'y touche plus, et l'interface n'y met jamais de bouton.
KaTeX et la couleur du code sont chargés seulement quand une réponse en a besoin.
« Arrêter » coupe le flux : le serveur sait déjà tout annuler. Deux champs facultatifs empêchent une réponse arrêtée de servir à la suite.
Aucune table, aucune migration, aucun nouveau droit, aucune consigne de modèle modifiée.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | D1 à D9 décidées, aucune question ouverte. |
| II. TDD | ✅ | Test d'abord ; gardes nommées dans `tasks.md`. |
| III. Pas de vrai LLM en test | ✅ | Faux modèles ; la page de démonstration n'appelle rien. |
| IV. Agents déterministes | ✅ | Graphes et prompts non modifiés (D8). Seule la vérification, une fonction pure, change. |
| V. Un seul chemin vers le modèle | ✅ | Rien ne change. |
| VI. Contrat API | ✅ | Deux ajouts facultatifs ; schémas et `api.ts` changent dans la même tâche (T003). |
| VII. Simplicité | ✅ | Nouvelles dépendances justifiées par l'ADR-0017. Aucun système d'extensions, aucune optimisation sans mesure. |
| VIII. Observabilité | ✅ | Journaux inchangés. Aucun texte, code ni adresse n'y entre. |
| IX. Sécurité | ✅ | Pas de HTML ; liens seulement après confirmation ; KaTeX sans commande dangereuse. |
| X. Isolation des organisations | ✅ | Même requête, mêmes filtres, RLS inchangé ; test entre organisations (T003). |
| XI. Aucune élévation de privilèges | ✅ | `stopped_answer_ids` ne peut que **retirer** des échanges de sa propre conversation. |
| XII. Documents = données | ✅ | Images distantes interdites. Une réponse reste un texte non fiable. |

## Conception de l'agent

N/A : mêmes graphes, mêmes outils, mêmes prompts, aucun appel de plus. Les empreintes de `test_rag_prompt.py`, `test_blocks_prompts.py`, `test_analyst_prompt.py` et `test_workflow_prompts.py` ne doivent pas changer.

## Choix

### P1. Lire le Markdown avec micromark

`fromMarkdown(texte masqué)` avec quatre extensions : tableau, barré, case à cocher, adresse nue. L'arbre porte la position de chaque nœud.

**Constructions désactivées**, par l'option documentée `disable` :

| Désactivé | Raison |
|---|---|
| `htmlFlow`, `htmlText` | Une balise reste du texte. `<br>` est reconnu ensuite, dans les nœuds de texte (H1) |
| `definition` | Sinon `[1]: https://…` disparaît et change chaque `[1]` en lien |
| `codeIndented` | Quatre espaces ne font pas un code : règle plus simple à partager avec le serveur |
| `setextUnderline` | Sinon un texte suivi d'un `-` en cours d'arrivée devient un titre, puis une liste |

**Règles ajoutées**, car la norme ne suffit pas :

| Cas | Règle | Exigence |
|---|---|---|
| Ligne de tableau avec trop de cases | tout le tableau reste en texte | FR-5 |
| Texte collé sous un tableau, sans ligne vide | le tableau s'arrête à la première ligne sans `\|`. La norme en ferait une ligne du tableau | FR-5 |
| Numéros d'une liste | lus dans le texte source : l'arbre ne garde que le premier | FR-3 |
| `2**3 et 2**4` | des `*` entre deux chiffres restent du texte | FR-5 |
| Plus de 10 niveaux | texte source | FR-5, AC-21 |
| Image | texte source, avec l'adresse | FR-4 |

| Option écartée | Pourquoi non |
|---|---|
| Étendre `RichText.tsx` | Emphase, citations, liens et listes mixtes en feraient un lecteur Markdown maison |
| `react-markdown` | Sûr, mais deux conversions de plus et 11 dépendances directes, pour des composants que nous remplaçons tous. **Repli** si notre conversion grossit trop |
| `streamdown`, `marked` | Bien plus lourd ; ou tourné vers le HTML |

### P2. Le masque : ce que le Markdown ne doit pas lire

Avant micromark, certaines parties du texte sont remplacées par **autant** de caractères d'un signe absent du texte, écrit ou codé (`&#x28ff;`) : une case braille. (Précisé pendant T006 : Markdown prend un signe privé pour une lettre, et `_mot_[1]` perdrait son italique.) Les positions restent justes.

| Partie masquée | Affichée ensuite |
|---|---|
| Formule | par le composant des formules |
| `[n]` d'une source vérifiée, hors zone | par le bouton de source |
| `[1](https://…)` | le numéro (bouton s'il est vérifié, texte sinon), puis l'adresse **en texte** |
| `[**1**]`, `[_1_]`… : chiffres mis en forme entre crochets | tel qu'écrit |
| `*` entre deux chiffres | tel quel |

**Pourquoi masquer les numéros ?** Un bouton vient ainsi du **texte source que le serveur a vérifié**, jamais du texte décodé. `&#91;1]`, une fois décodé, donne `[1]` : ce n'est pas un numéro vérifié, et il restera du texte (FR-23).

Les masques sont retrouvés par position, nœud par nœud. Un seul composant affiche un morceau de texte source (tableau mal formé, bloc en erreur) : il garde les boutons de source. **Dans un nœud de code, le texte d'origine est remis, sans bouton.**

### P3. Codes et formules : même lecture au serveur et à l'écran (FR-22)

**Le risque** : si le serveur croit être dans un code et l'écran non, un `[1]` écrit par le modèle devient une fausse source.

| Zone | Début | Fin |
|---|---|---|
| Bloc de code | ligne qui commence, après les signes de liste et de citation, par au moins 3 `` ` `` ou `~` | ligne faite d'au moins autant du même signe ; sinon la fin du texte |
| Code dans une phrase | N signes `` ` `` | groupe suivant d'exactement N, sans ligne vide entre eux ; sinon pas de zone |
| Formule | `\[` ou `\(` | signe correspondant, sans ligne vide entre eux ; sinon pas de zone |
| Formule `$$…$$` | même règle, et la condition ci-dessous | `$$` suivant |
| Formule courte `$…$` | règle ci-dessous | même ligne |

Une seule passe, de gauche à droite ; la première zone ouverte gagne. Un signe précédé d'un `\` impair n'ouvre rien.

**`$…$` est une formule seulement si** : 200 caractères au plus ; pas d'espace juste à l'intérieur ; ni lettre ni chiffre collé à l'extérieur ; et le contenu a `\`, `^` ou `_`, ou est une seule lettre. « 5 $ et 10 $ », « $5 and $10 », « 5$ ou 10$ », « 5$/mois à 10$ » restent du texte. `$a+b$` aussi : c'est le prix de la prudence.

**`$$…$$` est une formule seulement si** (décision de l'utilisateur du 2026-12-25, après la revue) : tout tient sur une ligne, et le premier `$$` commence sa ligne ou la formule a `\`, `^`, `_`, `=` ou une seule lettre ; ou bien elle va sur plusieurs lignes, son premier `$$` commence sa ligne, et il y est seul ou la formule a un de ces signes (précisé dans la 026, T024). Les signes de liste et de citation ne comptent pas. Jamais si un troisième `$` suit. Sinon, « Le Zinc ($$), la Table ($$) » devient une formule, et deux lignes d'un tableau de prix fusionnent. Le prix : `$$a+b$$` dans une phrase reste du texte. **Limite connue** : `| $$ | n = 4 | $$ |` forme encore une formule.

**Trois protections** :

1. les deux lecteurs passent les mêmes cas, `zones.cases.json`. On compare des **textes**, pas des positions : Python compte en caractères, JavaScript en unités UTF-16 ;
2. un bouton demande l'accord du lecteur **et** de micromark ;
3. le serveur relit son propre résultat (P4).

| Option écartée | Pourquoi non |
|---|---|
| Un lecteur Markdown complet au serveur | Deux bibliothèques différentes divergent sur bien plus de cas |
| Zones envoyées par le serveur | Le contrat et les réponses enregistrées changeraient |

### P4. `verify_citations` et les zones

| Endroit | Entre crochets | Effet |
|---|---|---|
| Hors zone | tout | comme aujourd'hui |
| Dans une zone | identifiants, dont au moins un d'un passage fourni | retirés ; un `[n]` par passage encore citable, **juste après la zone** |
| Dans une zone | nombre, identifiant inventé, autre texte | intact, non compté dans `citations_removed` |

- Après un bloc de code, les `[n]` sont sur leur propre ligne, après une ligne vide. Un bloc non fermé est d'abord fermé, sinon le numéro serait dans le code.
- Une réponse dont les seules sources sont dans un code est `answered`. Même règle pour un texte `[NOT_FOUND]`, où aucun `[n]` n'est ajouté.
- **Contrôle final** : le serveur relit les zones du résultat. Si un numéro laissé intact se retrouve hors zone, il refait la vérification **avec la règle d'aujourd'hui**, sans zones. Invariant : *tout `[n]` hors zone a été écrit par le serveur.*
- `strip_citation_markers`, `blocks/write.py::to_keep` et `withoutSources` ignorent aussi les zones. `cited_chunk_ids` ne change pas.
- `tests/evaluations/matching.py` suit sans modification. Une réponse d'évaluation qui contient du code serait donc lue un peu autrement qu'avant.

### P5. Formules : KaTeX

`katex.render` crée des nœuds un par un ; le fichier publié ne contient pas `innerHTML`.

| Réglage | Valeur | But |
|---|---|---|
| `trust` | fonction qui note le refus et répond `false` | adresse, image, HTML : toute la formule reste écrite telle quelle |
| `throwOnError` | `true`, attrapée | formule invalide : texte source, jamais le message de KaTeX |
| `maxExpand`, `maxSize` | 500 et 10 ; avec une définition, moins : 10 000 signes ajoutés au plus. Définition à argument, `\edef`, `\xdef` : texte source | définition sans fin, taille énorme. (Précisé pendant T015 : `maxExpand` compte les usages, pas ce qu'ils ajoutent ; 1 900 signes bloquaient la page 56 s) |
| `macros`, `globalGroup` | objet neuf, `false` | une formule n'agit pas sur la suivante |
| `strict` | `ignore` | aucun texte de réponse dans la console |
| Longueur | 2 000 caractères | au-delà, texte source |
| Total par réponse (ajouté après la revue) | 20 000 signes ; 40 au moins par formule, 10 de plus par case de matrice, 10 000 avec une définition | au-delà, texte source : beaucoup de petites formules bloquaient la page |

- `contain: paint` : une formule ne peut pas dessiner sur le reste de la page.
- `\boxed{1}` dessine un cadre : son style doit être très différent du bouton de source (FR-23).
- Sortie `htmlAndMathml` : le lecteur d'écran lit le MathML.
- 20 polices, 260 ko, servies par Forge ; le navigateur ne charge que celles utilisées.

Écartés : **MathJax**, bien plus gros ; **Temml**, plus léger mais moins répandu, avec des défauts d'affichage signalés dans Chromium ; **`micromark-extension-math`**, qui ne lit pas `\(…\)` et impose KaTeX 0.16.

### P6. Couleur du code : `lowlight`, avec des grammaires récentes

`lowlight` donne un arbre, pas du HTML. Il exige `highlight.js ~11.11.0`, et c'est vérifié dans son `package.json`.

**Mais cette version a des défauts gênants pour nous.** Le journal de `highlight.js` 11.12 et 11.13 corrige des lectures qui peuvent bloquer la page (« ReDoS ») dans **bash, rust, yaml, javascript, typescript, c++ et xml**. Aucune alerte n'est publiée, donc un outil d'audit ne dirait rien. Or un document piégé peut dicter un code.

**Choix** : `highlight.js ^11.13.0` en dépendance directe, **seulement pour les 13 grammaires**. `lowlight` garde son propre moteur 11.11. Les défauts cités sont dans les grammaires, et `lowlight` accepte des grammaires fournies par nous. Les deux versions sont installées, mais un seul moteur est livré.

| Option écartée | Pourquoi non |
|---|---|
| Tout en `~11.11.1` | Garde les défauts connus |
| Forcer 11.13 dans `lowlight` | Sort de ce que `lowlight` déclare supporter. **Repli** si une grammaire 11.13 ne marche pas avec le moteur 11.11 |
| Shiki, Prism | Bien plus lourd ; ou API tournée vers le HTML |

**Si une faille est publiée** :

- dans une grammaire : mettre à jour `highlight.js`, sans attendre `lowlight` ;
- dans le moteur 11.11 : forcer la version corrigée, ou retirer la couleur. FR-11 l'accepte : le code reste entier et lisible.

`lowlight` n'a rien publié depuis décembre 2024 : c'est noté dans l'ADR.

**Usage** : un seul fichier chargé à la demande ; couleur à la **fermeture** du bloc, sans changer sa hauteur ; pas de couleur au-delà de 20 000 caractères ; une grammaire qui échoue laisse le code sans couleur. `classPrefix` propre à Forge, couleurs `light-dark()` dans `index.css`.

### P7. Liens

- `safeAddress`, fonction pure : `https:` ou `http:`, sans nom d'utilisateur ni caractère invisible. Sinon, texte.
- Dans la réponse, un lien est un **`<button>`**. Le seul `<a>` est dans la fenêtre : `target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer"`. Clic du milieu et glisser ne contournent donc pas la confirmation.
- La fenêtre est un `alertdialog` en React, focus sur « Annuler », Échap, et Tab qui reste dedans. Pas de `<dialog>` natif : le jsdom installé ne connaît pas `showModal`, il ne serait donc pas testable.
- `new URL().hostname` donne la forme sans ambiguïté (`xn--…`).

### P8. Arrêter

`RunStream` annule déjà le run et l'appel au modèle quand le client part, puis écrit la fin (`interrupted`). `metered.py` compte alors toute la réserve de l'appel coupé (D9).

**La course du `rag`.** Le serveur enregistre l'échange, **puis** envoie `final`. Un arrêt entre les deux laisserait un échange dit « arrêté » servir à la question suivante. Voir « Contrat API » pour la solution.

| Option écartée | Pourquoi non |
|---|---|
| Regarder si le client est encore là avant d'enregistrer | Réduit la fenêtre sans la fermer |
| Supprimer l'échange | `forge_app` n'a pas DELETE sur cette table ; une écriture tardive échapperait encore |
| Route d'arrêt et liste des runs en mémoire | Fausse dès deux processus |

**L'assistant arrêté pendant un outil** accepte la question suivante, d'après le code installé :

1. `durability="sync"` : la question et la demande d'outil sont écrites avant l'outil ;
2. à la question suivante, LangGraph abandonne la tâche inachevée : l'outil n'est pas relancé ;
3. `PatchToolCallsMiddleware` ajoute une réponse d'outil « did not complete » : l'historique est valide pour le fournisseur.

Un outil parallèle déjà fini, dans l'étape coupée, est perdu. **C'est lu, pas exécuté** : T004 le prouve tôt. Si elle échoue, on s'arrête.

**Limite connue : assistant arrêté juste après le dernier morceau.** Son texte complet peut déjà être dans sa mémoire, alors que l'écran dit « Réponse arrêtée ». L'écran montre alors ce texte en entier ou presque : rien de caché, aucune source fausse. Le corriger demanderait d'effacer un point de sauvegarde LangGraph. C'est pourquoi FR-30 dit « peut ne pas être gardé ».

### P9. Arrivée du texte

**Fait d'emblée**, car des critères l'exigent : `Message` mémorisé avec un identifiant stable ; blocs mémorisés sur leur texte source ; une zone `role="status"` à la place de l'`aria-live` de toute la conversation.

**Seulement si la mesure le demande** : un rendu par image (`requestAnimationFrame`), puis la relecture du seul dernier bloc. Pas de virtualisation.

**Mesure** : page de démonstration servie par Vite, mêmes textes, trois passages, PC au repos, avant (T011) et après (T022) : durée par morceau (`Profiler`), tâches de plus de 50 ms, déplacement de la page, lecture de 20 000 et 60 000 caractères. Le mode développement est plus lent que la version livrée : un seuil tenu ici l'est aussi en vrai. Résultats au Journal ; jamais un test bloquant.

### P10. Registre

`Record<genre, composant>` typé sur les genres de l'arbre : TypeScript refuse un oubli. Une limite d'erreur par bloc affiche le texte source. La 026 et la 027 ajouteront une ligne ; rien d'autre n'est préparé.

## Contrat API

| Élément | Changement | Agents |
|---|---|---|
| Événement `metadata` | `answer_id: UUID`, l'identifiant que recevra la réponse si elle est enregistrée | `rag`, configurés. Absent pour l'assistant |
| `RunRequest`, `ConfiguredRunRequest` | `stopped_answer_ids: list[UUID] \| None`, 50 au plus, facultatif | lu pour `rag` et configurés, dans une conversation existante ; sans effet ailleurs |

**Déroulement** :

1. le serveur crée `answer_id` avant le graphe ; `append_exchange` l'utilise, et `final.message_id` est le même ;
2. l'interface garde les `answer_id` des réponses arrêtées de la conversation ouverte, et envoie les 50 derniers à **chaque** question suivante ;
3. `history()` écarte ces échanges, question et réponse, **dans la requête SQL**, avant de compter les 10 derniers tours.

Le moment de l'arrêt n'a plus d'importance : si l'échange a été enregistré, il est écarté ; sinon, l'identifiant ne correspond à rien.

**Pourquoi `stopped_answer_ids`, qui vient du client, ne donne aucun droit** :

- il n'ajoute qu'une condition `NOT IN` à une requête déjà limitée à la conversation, à la personne et à l'organisation, et toujours sous RLS ;
- il ne rend rien, n'écrit rien et n'efface rien. Au pire, une personne raccourcit sa propre mémoire ;
- un identifiant inventé, d'une autre conversation, personne ou organisation donne **la même réponse** : on n'apprend pas s'il existe ;
- il n'est pas écrit dans les journaux.

Plus de 50 : 422, erreur de validation habituelle. Aucun nouveau code d'erreur.

**Arrêt avant `metadata`** au premier message : pas d'identifiant connu ; la question suivante ouvre une autre conversation, et une conversation vide reste en base. Accepté.

**Pour la 014** : un échange écarté peut exister en base. Elle devra décider comment le montrer.

## Applicabilité vérifiée

| Point | Vérifié dans le code |
|---|---|
| Droits Postgres | Lecture et insertion par `forge_app` sur `conversation_messages`, déjà accordées ; ni UPDATE ni DELETE (`tests/db/test_isolation.py`). Aucun droit de plus |
| Migration, listes fermées | Aucune ; `outcome` et `result` gardent leurs valeurs |
| Permissions, routes | Aucune nouvelle ; inventaires inchangés |
| Paires de messages | question à `seq` pair, réponse à `seq + 1` : écarter la paire est sûr |
| `append_exchange` | aussi appelé par `analyses.py` : `answer_id` facultatif, l'Analyste ne change pas |
| Test du contrat | `test_stream_event_order` compare `metadata` exactement : attente à changer dans T003. Celle de l'assistant ne change pas |
| Arabe (H7) | la police installée n'a pas l'arabe : police de l'ordinateur |
| CSS des citations | rien autour de `Citations` ne doit être positionné : `contain` seulement dans une formule |
| pnpm | un paquet importé doit être déclaré : d'où 12 paquets directs |

## Frontend

Nouveau dossier `src/features/answer/`, utilisé par `chat` et `workflows`.

| État | Écran |
|---|---|
| En cours, assistant | texte mis en forme, sans action ; « Arrêter » à la place d'« Envoyer » ; le champ reste utilisable |
| En cours, `rag` | brouillon atténué, mis en forme, sans bouton |
| Terminée | actions disponibles ; « Copier », ou avec / sans les numéros |
| Arrêtée | assistant : texte gardé ; `rag` : étapes seules. « Réponse arrêtée. Ce texte peut ne pas être gardé. Un arrêt peut compter plus qu'une réponse complète. » |
| Coupée | assistant : « Réponse incomplète » ; `rag` : brouillon effacé et erreur |
| Fichier à la demande non chargé | code sans couleur ; formule telle qu'écrite |

## Données et persistance

Aucune nouvelle donnée. Les identifiants arrêtés vivent en mémoire de l'onglet, avec la conversation.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/app/agents/rag/zones.py` | créer | lecteur de zones |
| `backend/app/agents/rag/citations.py`, `blocks/write.py` | modifier | FR-22 |
| `backend/app/schemas/agents.py`, `configured_agents.py` | modifier | `stopped_answer_ids` |
| `backend/app/api/routes/agents.py`, `services/conversations.py` | modifier | `answer_id`, historique |
| `backend/tests/run_parts.py` | modifier | deux fichiers dans `SECURITY` |
| `frontend/src/features/answer/*` | créer | lecture, blocs, liens, copie |
| `frontend/src/features/workflows/copyResult.ts` et son test | déplacer vers `answer/`, modifier | partagé avec la Discussion |
| `frontend/src/features/chat/RichText.tsx` et son test | supprimer | remplacés par `Answer` et `Answer.test.tsx` |
| `chat/AnswerText.tsx` | modifier | ne sert plus qu'à la page de démonstration (texte brut de la mesure) ; le bouton de source est partagé |
| `chat/ConversationLayout.tsx`, `ConversationFrame.tsx`, `useChat.ts`, `useFollowEnd.ts` | modifier | Discussion, arrêt |
| `chat/AnalysisResult.tsx`, `workflows/WorkflowResult.tsx`, `ApprovalStep.tsx` | modifier | même affichage |
| `frontend/src/lib/api.ts` | modifier | contrat |
| `frontend/src/index.css` | modifier | couleurs du code, formules |
| `frontend/demo.html`, `src/demo/*` | créer | page de démonstration |
| `docs/frontend/securite.md`, `structure.md`, `docs/conventions.md`, `docs/architecture.md`, `docs/backend/regles.md`, `frontend/CLAUDE.md` | modifier | règles changées |

### Ce qui change dans les attentes de `RichText.test.tsx`

Tous ses cas passent dans `Answer.test.tsx`. **Seules ces attentes changent** ; toute autre différence est un défaut.

| Cas actuel | Nouvelle attente | Raison |
|---|---|---|
| `[le site](https://…)`, adresse nue, `<https://…>` : texte | un **bouton** de lien ; toujours aucun `<a>` ni requête | FR-7 |
| `<br>` : texte ; `&lt;b&gt;` : tel quel | un retour à la ligne ; `<b>` **en texte** | FR-4, norme Markdown |
| `---` et `****` : texte | un séparateur | FR-3 |
| Interdits : `br` ; aucun `[style]` | `br` permis ; `svg` et `[style]` permis dans le cadre d'une formule seulement | FR-4, KaTeX |
| Tab : du tableau 1 au tableau 2 | passe aussi par « Copier » et « Exporter » | FR-16 |

Restent **identiques** : image, `javascript:`, script et balises en texte ; tableaux mal formés ; `[**2**]` et `[9]` ; `2**3 et 2**4`, `f(**kwargs)…`, `#sans espace`, `1.5 million` ; texte juste après un tableau ; numéros de liste écrits ; textes hostiles, avec d'autres en plus.

Autres attentes changées : « réponse piégée affichée en texte brut » (`ChatPanel.test.tsx`), où le lien devient un bouton. `AnswerText.test.tsx` garde les siennes, car ce composant ne sert plus qu'à la page de démonstration.

## Stratégie de test

Backend sous `backend/tests/`, frontend sous `frontend/src/features/answer/` sauf indication.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `Answer.test.tsx` « chaque forme de FR-3 » ; `chat/ChatPanel.test.tsx`, `chat/ConfiguredConversation.test.tsx`, `chat/AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx` « même affichage ; question, passage et nom en texte brut » | UI |
| AC-2 | `streaming.test.tsx` « chaque exemple : petit à petit ou d'un coup, même affichage, rien ne disparaît » | UI |
| AC-3 | `Answer.test.tsx` « contenu piégé, dans chaque place » | UI |
| AC-4 | `Answer.test.tsx` « un bloc mal formé ou en panne laisse les autres intacts » | UI |
| AC-5 | `safeAddress.test.ts` « adresses interdites » | unit |
| AC-6 | `LinkDialog.test.tsx` « adresse entière, avertissements, annuler, ouvrir, redemander » | UI |
| AC-7 | `CodeBlock.test.tsx` « nom, texte et copie exacts » ; `highlight.test.ts` « chaque langage » | UI, unit |
| AC-8 | `CodeBlock.test.tsx` « nom de fichier fermé, caractères invisibles visibles » | UI |
| AC-9 | `TableBlock.test.tsx` « alignement et lignes restantes » | UI |
| AC-10 | `tableText.test.ts` « aucune case ne devient une formule » | unit |
| AC-11 | `Formula.test.tsx` « chaque genre, montants, formules refusées » | UI |
| AC-12 | `sources.test.tsx` « un numéro vérifié dans chaque endroit » | UI |
| AC-13 | `agents/test_citations.py::test_code_and_formulas_are_left_intact`, `::test_real_reference_in_code_moves_after_it` ; `agents/test_blocks_write.py::test_code_survives_a_rewriting` ; `withoutSources.test.ts` | unit |
| AC-14 | `streaming.test.tsx` « contenu incomplet », « les blocs finis ne sont pas refaits », « brouillon sans action » | UI |
| AC-15 | `chat/ConversationLayout.test.tsx` « remonter, puis revenir à la fin » | UI |
| AC-16 | `api/test_stopped_runs.py` ; `api/test_stopped_answers.py` ; `chat/useChat.test.tsx` « arrêter, pour chaque agent » ; avant le premier appel : `api/test_model_usage_log.py::test_page_closed_before_the_first_call_is_logged`, déjà présent | API, UI |
| AC-17 | `chat/useChat.test.tsx` « connexion coupée » | UI |
| AC-18 | `Answer.test.tsx` « arabe : chaque bloc dans son sens » | UI |
| AC-19 | `keyboard.test.tsx` « tout au clavier, focus stable » ; `chat/ConversationLayout.test.tsx` « annonces » | UI |
| AC-20 | parcours navigateur, T025 | manuel |
| AC-21 | `readAnswer.test.ts` « textes hostiles » ; `chat/ConversationLayout.test.tsx` « les autres messages ne sont pas refaits » ; `src/demo/build.test.ts` ; mesures T011 et T022 | unit, UI, mesure |
| AC-22 | `src/demo/build.test.ts` « la page de démonstration est absente de la version livrée » ; `src/demo/Demo.test.tsx` « toutes les formes, sans requête » | construction, UI |
| AC-23 | `chat/ChatPanel.test.tsx` « la place du passage n’existe que pendant qu’une citation est ouverte » ; largeur vue dans Chrome | UI, manuel |

**Page de démonstration** : `demo.html` est une seconde entrée que Vite sert en développement et ne construit pas. `build.test.ts` appelle `build({ write: false })`, cherche les modules de `src/demo/` et une phrase témoin, vérifie que KaTeX et la couleur ne sont pas dans le premier fichier, et borne le poids ajouté. Quelques secondes ; `check.ps1` n'a pas d'étape de plus.

## Dépendances nouvelles

Toutes dans `frontend/`. Le backend n'en a **aucune**. Versions, licences et failles vérifiées le 2026-12-25 (registre npm, base OSV).

| Paquet | Version | Licence | Rôle |
|---|---|---|---|
| `mdast-util-from-markdown` | ^2.1.0 | MIT | lire le Markdown |
| `micromark-extension-gfm-table` | ^2.1.2 | MIT | tableaux |
| `micromark-extension-gfm-strikethrough` | ^2.1.0 | MIT | barré |
| `micromark-extension-gfm-task-list-item` | ^2.1.0 | MIT | cases à cocher |
| `micromark-extension-gfm-autolink-literal` | ^2.1.0 | MIT | adresses nues |
| `mdast-util-gfm-table` | ^2.0.1 | MIT | idem, dans l'arbre |
| `mdast-util-gfm-strikethrough` | ^2.0.1 | MIT | |
| `mdast-util-gfm-task-list-item` | ^2.0.1 | MIT | |
| `mdast-util-gfm-autolink-literal` | ^2.1.2 | MIT | |
| `katex` | ^0.19.1 | MIT | formules ; 6 failles publiées, toutes corrigées avant |
| `lowlight` | ^3.3.0 | MIT | couleur du code ; moteur `highlight.js` 11.11 inclus |
| `highlight.js` | ^11.13.0 | BSD-3-Clause | grammaires seulement (P6) ; 2 failles, corrigées en 2020 |
| `@types/mdast` (développement) | ^4.0.4 | MIT | types |

**Poids** (premier chargement aujourd'hui : 556 ko, environ 160 compressés) :

| Partie | Compressé | Quand |
|---|---|---|
| Lecture et composants | 33 à 52 ko, estimation | premier chargement ; **borne proposée : 55 ko**, à resserrer dans T023 |
| Couleur du code | environ 35 ko | premier code terminé d'un langage connu |
| KaTeX | environ 80 ko, plus les polices utilisées | première formule |

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Fausse source par désaccord des deux lecteurs | Cas communs, double accord, contrôle final, numéros pris dans le texte source (T001, T002, T006, T013) |
| Assistant arrêté pendant un outil : lu, pas exécuté | T004, en phase 1. Rouge : arrêt, et question à l'utilisateur |
| micromark lent sur un texte construit pour cela | Essai dès T005, avec limite de taille et de profondeur, puis texte brut |
| Grammaire 11.13 avec moteur 11.11 | Les 14 langages testés (T016) ; repli en P6 |
| Code piégé qui bloque la couleur | Grammaires corrigées, 20 000 caractères au plus, textes hostiles dans T016. Une grammaire peut encore cacher un cas lent |
| Formule qui déborde ou imite un bouton | `contain: paint`, style des cadres, page de démonstration |
| Une adresse porte une information dans son chemin ou son nom de site | Aucun avertissement ne le voit. L'adresse entière est la vraie protection ; risque assumé (ADR-0017) |
| Analyste et workflows changent d'aspect | Remplacement en une seule tâche (T017), attentes changées listées ci-dessus |
| Fusion avec la 019 | Branche créée depuis la 019 ; mise à jour avec `main` après sa fusion. Conflit possible : `run_parts.py`, `structure.md` |

## ADR créés

- [ADR-0017](../../docs/adr/0017-liens-confirmes-et-bibliotheques-d-affichage.md), **accepté** : liens après confirmation, et bibliothèques d'affichage.
