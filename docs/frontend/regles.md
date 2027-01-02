# Règles, tests et accessibilité

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Règles
- `pnpm add` uniquement. Pas de routeur ni de bibliothèque de cache de requêtes : hooks et contexte suffisent (constitution VII).
- Chaque appel au backend passe par `lib/api.ts`, dont les types reflètent exactement `backend/app/schemas/`. Toute modification d'un schéma Pydantic impose la mise à jour de `api.ts` dans la même tâche. Les événements SSE sont typés par l'union `StreamEvent` et validés à la lecture.
- Les tests portent sur le comportement visible : `getByRole`, `getByLabelText`, `findByText`. Simule `fetch` avec `mockFetch` (`src/test/fetch.ts`, routes `"MÉTHODE /chemin"`) et vérifie les appels avec `callsTo`. Une requête sans route simulée fait **échouer** le test. Pour un flux SSE simulé : `new Response('event: token\ndata: {"text":"x"}\n\n')`.
- **Minuteurs** : un comportement temporel (rafraîchissement des statuts) se teste avec des minuteurs simulés, `vi.useFakeTimers()` puis `await vi.advanceTimersByTimeAsync(ms)` (voir `KnowledgeBaseView.test.tsx`) : à l'échéance exacte, arrêt quand plus rien n'est en cours, arrêt au démontage, reprise après une erreur passagère. Jamais d'attente réelle.
- **Garde vue rouge** : un test nouveau se voit d'abord échouer, au besoin par une mutation temporaire du code (sauvegardée, restaurée et vérifiée par empreinte), notée au Journal de la tâche.
- Textes visibles en français. Accessibilité clavier : onglets selon le motif WAI-ARIA, à la verticale (haut, bas, Début, Fin), formulaires avec labels, régions `role="status"` / `aria-live="polite"` pour les statuts et les résultats (jamais autour d'une réponse qui arrive : une zone cachée dit seulement « en cours », « terminée » ou « arrêtée »), focus rendu après une navigation (titre de la base à l'ouverture, bouton de la base au retour).
- **Aucune phrase d'aide affichée d'emblée** (demande de l'utilisateur, 2026-12-29) : un titre, un champ ou un choix n'a pas de sous-titre qui l'explique. Ce qui reste utile se replie dans `layout/MoreAbout.tsx` (« En savoir plus »). Restent visibles les conséquences : coût, suppression, refus, erreur, données qui sortent de Forge.
- Pas de `any`, pas de `!` non justifié. L'état d'une fonctionnalité vit dans un hook (`useX`), et le composant se contente de l'afficher. Les composants de gestion sont pilotés par props (`onChanged`).
- En dev, `StrictMode` double les requêtes au montage : c'est normal.
- Fins de ligne LF (règle `* text=auto eol=lf`).
- Vérifications : `pnpm lint`, `pnpm typecheck` et `pnpm test`, tous verts.

## Missions sans leur page (spec 059)
- **Suivre** : `useMission` lit le même flux après un accord ou à la reprise. Chaque flux raconte la Mission depuis son début : l'état des tâches repart donc de « en attente ». Une connexion perdue est reprise, trois fois au plus ; rien n'est approuvé de nouveau.
- **Arrêter** : par la route seule. Si elle échoue, la Mission travaille encore et l'écran le dit ; fermer le flux n'arrête rien.
- **Ailleurs** : `useActivity` (dans `App`) relit toutes les 10 secondes tant qu'une Mission travaille ou attend, ou que le panneau « Activité » est ouvert, sinon chaque minute et à chaque changement d'écran. `MissionNotice` ne dit jamais ce qui est à l'écran ; ouvrir la conversation vaut « vu ». Le panneau ouvert (`features/activity/`, *064*) prend sa place. Son bouton vient par `ActivityToggleContext` ; les sources d'une réponse le recouvrent.

## Analyste (spec 012)
- **États** : chaque demande a un état dans `useAnalysis` (`preparing`, `planned`, `reading`, `finished`, `refused`, `replaced`, `stopped`, `failed`). Le serveur décide seul. Seuls `plan_not_pending` et `conversation_not_found` retirent le plan ; tout autre refus le laisse en attente, avec son message.
- **Arrêter** : la route d'abord, puis la fermeture du flux. Quitter l'écran ferme le flux, ce qui arrête aussi l'analyse. Un flux terminé sans `final` valide ne montre aucun résultat.
- **« Non lu »** : jamais de raison, ni dans le texte ni en info-bulle : elle pourrait révéler un droit.
- **Résultat incomplet** : il est annoncé avant le texte, avec les limites atteintes.
- **Montants** : `formatSpending` arrondit au centime **supérieur** (dépense, maximum, plafond) et `formatRemaining` au centime **inférieur** (ce qu'il reste) : l'écran ne promet jamais plus que le serveur n'accepte.
- **Refus par une limite de dépense** : rien n'a été créé, donc l'échange quitte le fil, la question revient dans le champ et le plan qui attendait sert encore. Le message passe par `useRefusalMessage` : avec `spending:manage`, il renvoie à l'onglet « Dépenses », ou à l'exploitant pour la limite de la plateforme ; sinon, à un administrateur.
- **Focus** : `useArrival` le donne au titre du plan, puis à celui du résultat. Pendant un envoi, un bouton prend `aria-disabled`, pas `disabled`, pour ne pas perdre le focus.
- **Tests** : données communes dans `src/test/analysis.ts`. Un test qui affiche l'Analyste simule aussi `GET /api/agents/analyst/models`.

## Workflows (specs 018 à 021)
- **Le serveur décide** : `workflowDraft.ts` contrôle les mêmes règles avant l'envoi, seulement pour placer l'erreur à son étape. Un refus ne fait jamais perdre une saisie ni une réponse.
- **Exemples** (019) : `examples.json` contient des textes et des réglages, jamais une base, un modèle ni une personne. Ces textes sont publics : ils sont dans le code livré au navigateur. Le backend contrôle ce fichier avec ses vrais schémas et le compare à la spec (`backend/tests/test_workflow_examples.py`) : changer un texte demande de changer les deux, puis de relancer ce test.
- **Éditeur prérempli** (019) : `draftFrom` copie l'exemple. La copie n'est pas « modifiée » tant que la personne n'a rien changé, et rien n'est envoyé avant « Créer » ou « Essayer », qui enregistre aussi. Le retour va aux exemples jusqu'au premier enregistrement, puis aux agents.
- **Décrire son besoin** (021) : `WorkflowScreen` garde le besoin, et lui seul ; ni `localStorage`, ni adresse. `useProposal` envoie une demande à la fois ; quitter l'écran ou « Arrêter » ferme le flux, et ce qui arrive après est ignoré. Un modèle retiré n'est jamais remplacé tout seul.
- **Éditeur rempli par une proposition** (021) : les raisons sont rangées par clé d'étape, donc elles suivent l'étape et disparaissent avec elle. Elles n'entrent jamais dans `inputOf`. Une proposition non enregistrée est un travail à perdre, même sans modification. Tout texte du modèle est du texte React, sous « Écrit par un modèle d'IA, qui peut se tromper » ; jamais le rendu des réponses, qui crée des liens.
- **Lancement** : l'accord porte sur l'empreinte affichée. Après `launch_changed`, le nouvel écran remplace l'ancien et chaque réponse suit sa question. Rien ne se lance pendant le recalcul du coût.
- **Exécution** (`useWorkflowRun`) : états `opening`, `unreachable`, `unfinished`, `working`, `waiting`, `finished`, `over`, `failed`. Un refus d'accord laisse l'exécution en attente, sauf si le serveur dit qu'elle n'attend plus. On n'approuve que ce qui est affiché. Un flux coupé ne dit rien de l'exécution : elle est relue (`opening`, `again: true`) avant toute annonce ; illisible, elle se réessaie (`unreachable`), sans jamais inviter à relancer. Relue encore au travail après une coupure (`unfinished`), l'écran le dit et propose « Réessayer », sans relecture automatique ; « dans une autre page » ne vaut que pour une exécution ouverte depuis la liste.
- **Quitter** : `useLeaveGuard(actif, 'run')` pendant qu'une étape travaille, car quitter l'arrête ; `'unsaved'` pour une saisie. Une exécution en attente ne bloque pas.
- **Résultat** : il n'existe que dans la page, et l'écran le dit. « Copier sans les numéros » ne retire que les marqueurs des sources connues, hors des codes et des formules.
- **Boutons** : `MAIN_BUTTON` pour créer et enregistrer, `DARK_BUTTON` pour une décision (lancer, approuver) ; une seule action principale par écran.
- **Workflow reçu** (020) : ni « Modifier » ni « Supprimer », jamais `GET /workflows/{id}`, réservé au propriétaire. Les modèles du lancement viennent de `listWorkflowModels` ; si le défaut manque, la personne choisit, même s'il n'en reste qu'un.
- **Exécution arrêtée sans la personne** (`ended_early`) : une seule phrase, quelle que soit la cause. Elle pourrait révéler un retrait.
- **Retrait, suppression, désignation** : toujours la même confirmation, `RUNS_MAY_STOP`, sans dire s'il y a des exécutions.
- **Texte de l'auteur** : le message d'une validation est introduit par « Message de l'auteur du workflow ».
- **Gestion** : agents et workflows sont deux lectures ; la panne de l'une ne cache pas l'autre. `kind` choisit la route de chaque action.
- **Tests** : données communes dans `src/test/workflowRun.ts` et `src/test/proposal.ts`.

## Méthodes (spec 039)
- **Rien n'est remplacé par le modèle** : `methodForm.ts` met `{{nom}}` à la place d'une valeur, à l'endroit choisi et accepté par la personne.
- **Relire** : une case, sans laquelle « Créer » s'arrête et y ramène. Un changement ensuite est relu par qui l'écrit : pas de nouvelle case.
- **Lancer** n'appelle aucun modèle : la conversation s'ouvre avec son plan, et l'accord est celui d'une Mission.
- **Méthode reçue** : une consigne vide se dit « cachée », sans dire de qui. Les mots d'une recherche web restent montrés.

## Style (spec 009, P7)
- **Couleurs** : seulement les variables de `src/index.css` (`bg-page`, `text-ink`, `text-muted`, `border-line`, `border-edge`, `bg-control`, `text-warn`, `text-danger`, `bg-brand`…). `text-ok` dit un succès. Aucune couleur en dur : `src/styles.test.ts` échoue sinon, et calcule les contrastes. Seule exception : le voile noir derrière une fenêtre. Chaque variable porte sa valeur claire et sa valeur sombre (`light-dark()`) : pas de préfixe `dark:`.
- **Couleurs à deux valeurs** : elles restent dans `@theme inline` et s'emploient par une classe ou `@apply`, jamais par `var(--color-…)`. Sinon, `theme-dark` (le menu) marche avec `pnpm dev` mais plus dans la version construite (menu illisible). Aucun test ne le voit : après une modification de `index.css`, regarde aussi la version de `pnpm build`, dans les deux thèmes.
- **Thème** : celui de l'ordinateur (`prefers-color-scheme`), sans réglage dans l'interface, sur tous les écrans (016). `theme-dark` ne sert qu'au menu et à l'en-tête sans organisation.
- **Contraste** : au moins 4,5:1 pour un texte, 3:1 pour un contour utile, dans les deux thèmes. `brand` n'est jamais une couleur de texte : il porte du texte `on-brand`. Au survol, le rouge fonce, car plus clair il passerait sous 4,5:1.
- **Polices** : Noto Sans pour l'interface, Noto Serif pour les passages cités, livrées avec l'application. Rien n'est chargé depuis un autre site.
- **Tailles d'écran** : à partir de `split` (820 px), la source ouverte s'affiche à côté de la réponse, qui a toute la largeur sinon (025) ; à partir de `wide` (1100 px), le menu est toujours visible. En dessous, un bouton l'ouvre ; Échap, « Fermer le menu », le fond ou un choix le ferment, et le focus revient au bouton.
- **Au doigt** (050) : avec `pointer-coarse`, 44 px au moins pour ce qui se touche. Le champ de message reste au-dessus du clavier (`interactive-widget` dans `index.html`).
- **Un seul mot** (050) : l'interface dit « assistant », jamais « agent » ; `src/styles.test.ts` échoue sinon. Deux boutons voisins ne commencent pas par le même mot.
- **Accueil** (050) : `HomeChoices`, visible tant que la discussion est vide. Un geste n'y paraît que s'il marche.
- **Applications** (051) : une fiche dit l'état donné par le serveur, jamais un état supposé ; un geste n'y paraît que s'il marche. Une application de plus : ses mots dans `words.ts`, son geste dans `USES`.
- **Données publiques** (051) : `PublicData` s'ouvre par-dessus la discussion (`files.pick`). Son champ commence toujours vide : seuls les mots tapés là partent.
- **Données de l'entreprise** (052) : `CompanyData` s'ouvre comme `PublicData` (`files.pick`), dans le même `PickDialog`. Changer un choix retire l'aperçu : il ne montrerait plus ce qui serait pris. `CompanyDataAllowed` est faux tant que le serveur n'a pas dit qu'une table est ouverte à la personne.
- **Google Drive** (053) : `DriveFiles` s'ouvre par `files.pick`, comme les deux autres. Choisir le niveau prend le fichier. La connexion se fait dans une fenêtre à part (`Authorize kind="drive"`) : la question tapée reste là. « Relire la source » dit toujours son résultat et son heure, sous le fichier.
- **Connecteurs** (serveurs MCP, 054) : les mots et les couleurs des six états sont dans `tool-servers/serverWords.ts`. L'état vient du serveur. `RegistryCatalogue` dit pourquoi un serveur ne peut pas être ajouté, et l'ajout passe par le formulaire : niveau et secret ne sont jamais préremplis.
- **Voix** (050) : `useDictation` et `ListenButton` n'emploient que ce qui marche **sur l'appareil** ; sinon, aucun bouton. Jamais un service à distance.
- **Refus d'un fichier** (050) : `mayPass` dit que le fichier n'est pas en cause (réseau, serveur, trop de demandes) ; « Réessayer » le renvoie avec le même niveau.
- **Tout écran commence par `PageHeader`** : sans lui, le menu ne s'ouvre pas sur téléphone.
- **Boutons et champs** (046) : les classes de `features/agents/styles.ts`, jamais réécrites dans un écran. Le titre de niveau 1 est le nom de l'entrée du menu ; `layout/Views.tsx` sépare les vues d'un écran, qui restent montées et cachées.
- **Sources ouvertes** : à partir de `split`, la liste **ou** le passage se place à droite par rapport à `ChatFrame`, qui lui fait une place seulement tant que `data-source` est dans la page (même règle dans `WorkflowFrame`). Aucun élément positionné ne doit donc s'intercaler entre les deux. En dessous, la liste est sous la réponse, et le passage sous sa ligne.
- **`useIsWide`** : seulement pour ce que le style ne sait pas faire, ici retirer la liste cachée du clavier et des lecteurs d'écran. Son seuil est celui de `split`, un test compare les deux. Dans les tests, `setScreenWidth` (`src/test/screenWidth.ts`) change la largeur ; grand écran par défaut.
- **Étapes d'une réponse** (spec 026) : `steps.ts` calcule leur état, `AnswerSteps` l'affiche par un mot et un signe, jamais par la couleur seule. Seule une étape terminée a une coche. Un outil s'affiche par une phrase de `lib/assistantTools.ts`, jamais par son nom : un nouvel outil y ajoute la sienne.
- **Tri d'un tableau** (spec 026) : `tableSort.ts` trie toutes les lignes, avant la coupe à 50. Copie et export suivent l'ordre affiché ; la copie de la réponse entière garde le texte d'origine.
- **Graphiques** (spec 027) : `TableBlock` montre le tableau d'abord, et le même bouton y ramène ; le graphique s'ouvre d'emblée si la question le demande (065 : `asksForChart.ts`, règle fixe, et le contexte `ChartAsked`). La mention sous le dessin dit d'où viennent les chiffres : sources, message de la personne, ou réponse non vérifiée. Un nombre entier de cinq chiffres ou plus s'écrit par groupes de trois. Une série a une couleur **et** un motif ou une forme (`charts/signs.ts`), jamais la couleur seule. Aucune graduation : sur une échelle, seulement des valeurs écrites dans le tableau, et le zéro. Les barres partent toujours de zéro. Une valeur absente s'écrit « non renseigné ». `charts/` reste hors du premier fichier (`demo/build.test.ts`).
- **Champ de message** (spec 016) : `Composer`, toujours au même endroit de l'arbre, sinon il perd son texte et son focus. « Joindre », « Outils » et « Envoyer » gardent leur nom à toutes les largeurs (050). Tout ce qui complète une question va dans « Outils » : `add` jusqu'au premier message (bases, serveur), `attach` et `offersTable` ensuite aussi. Ce qui est choisi et reste actif se redit par `chosen`, visible quand « Outils » est fermé. `needsChoice` l'ouvre au départ.
- **Changer d'agent** (spec 016) : `chatDraft.ts` garde en mémoire le texte, et les fichiers choisis depuis l'assistant ; rien n'est écrit dans le navigateur. « @ » ne propose que les agents de la liste. Hors d'`AgentChat`, le contexte est absent : ni « @ », ni passage.
- **Conversations récentes** (spec 016) : portées dans le menu, relues quand `ConversationFrame` signale un début ou une fin de réponse, et après un renommage ou une suppression. Les ouvrir passe par la garde de sortie, même depuis le chat.
- **Répondre avec un tableau** (spec 027) : dans « Outils », seulement si l'écran passe `offersTable` à `ConversationFrame`. Il vaut pour une question, se désactive à l'envoi, et revient activé avec la question si une limite de dépense la refuse.
- **Poids de `Answer`** : 40 000 octets au plus, avec ses imports directs (`demo/build.test.ts`). Il en restait environ 1 100 à la fin de la 027 : ce qui ne sert pas à chaque réponse se charge à la demande.
