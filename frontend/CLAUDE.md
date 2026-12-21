# Frontend : conventions

React 19 · TypeScript (strict) · Vite 8 · Tailwind v4 · Vitest + Testing Library · oxlint · pnpm. Toutes les commandes se lancent depuis `frontend/`.

## Structure
```
src/
├── App.tsx                       coquille : AuthProvider → LoginPage | NoOrganizationScreen | zone d'organisation
│                                 (sélecteur, onglets Chat · Bases de connaissances · Mon Drive · Membres · Journal · Modèles ·
│                                 Organisation selon les permissions ; Bases exige knowledge_bases:use, Modèles
│                                 models:manage), zone remontée avec key={organisation active}
├── lib/api.ts                    client typé du backend (miroir exact de backend/app/schemas) : request() (JSON, corps brut,
│                                 en-têtes, paramètre répété), ApiError (existingDocument pour duplicate_content),
│                                 setCsrfToken(), setOnUnauthenticated(), une fonction par endpoint, StreamEvent validé
├── lib/errors.ts                 messageFor(code, { model, existingDocument }) / errorMessage(err, …) : messages français par
│                                 code ; PROCESSING_ERROR_MESSAGES, OUTCOME_MESSAGES, CITATION_STATUS_MESSAGES,
│                                 partialAccessMessage (spec 004)
├── lib/models.ts                 libellés des fournisseurs, capacités, états et destinations (Record exhaustifs), formatCost,
│                                 formatContextWindow, modelRefLabel (« Gemini 3.5 Flash · Google »)
├── lib/knowledgeBases.ts         libellés des niveaux, rôles de base, statuts, raisons d'erreur, issues, formats (Record
│                                 exhaustifs) ; ACCEPTED_EXTENSIONS, ACCEPT_ATTRIBUTE, isAcceptedFileName, formatAddress
├── lib/drive.ts                  libellés Drive (spec 006), formatDrivePath, isDriveId, driveOpenUrl (seul lien construit
│                                 depuis une donnée de Drive), parseFolderInput ; lib/driveNavigation.ts (aller à « Mon Drive »)
├── lib/roles.ts                  libellés des rôles, canManageRole, manageableRoles (miroir d'authz.py, affichage seulement)
├── lib/format.ts                 dates, formatBytes
├── lib/leaveGuard.ts             useLeaveGuard(active) (beforeunload + signal aux portées englobantes),
│                                 useLeaveGuardScope() / LeaveGuardProvider (portée : `blocked` si un travail est en cours)
├── lib/sse.ts                    parseur SSE pour fetch POST (parseSSE pur + readSSE)
├── features/auth/                AuthProvider (contexte de session), useAuth, LoginPage
├── features/organizations/       useOrganizations, OrganizationSwitcher, NoOrganizationScreen, MyInvitations,
│                                 CreateOrganizationForm, OrganizationSettings
├── features/members/             useMembers, MembersPanel, InviteForm
├── features/audit/               useAuditLog, AuditLogPanel, auditFormat (ACTION_LABELS, detailLines, actorLabel, targetLabel,
│                                 isHighlighted)
├── features/models/              useOrganizationModels (règles du serveur + brouillon, save), ModelsPanel (écran Modèles,
│                                 colonne « Permis pour les bases confidentielles »)
├── features/knowledge-bases/     useKnowledgeBases + KnowledgeBasesPanel (mes bases, création, ouverture d'une base),
│                                 useAdminKnowledgeBases + AdminKnowledgeBasesPanel (vue de gestion, knowledge_bases:administer),
│                                 KnowledgeBaseView (une base, blocs selon ses permissions kb:*), useDocuments + DocumentList,
│                                 useUpload + UploadZone, useKbMembers + MembersSection (membres et niveau),
│                                 useSearch + SearchPanel (recherche directe), LeaveUploadsDialog (« Dépôts en cours »)
├── features/drive/               useDriveConnection + MyDrivePanel (« Mon Drive »), useDriveResult (retour `?drive=`),
│                                 OpenInDrive, DriveNoticeBanner, ConfirmDialog, DriveErrorAlert
├── features/chat/                useAgents, useChat (messages user / assistant / rag), ChatPanel (liste des agents ; parcours
│                                 assistant, ou RagConversation pour rag, dans ConversationLayout), useUsableModels,
│                                 ModelPicker, KnowledgeBasePicker, AnswerText, Citations, useCitationViewer
└── test/                         setup.ts (jest-dom, cleanup, requête non simulée = échec), fetch.ts (mockFetch,
                                  callsTo), fixtures.ts (session, organisations, membres, AS_MEMBER, QWEN_MODEL, KB_RH,
                                  KB_CONTRATS…)
```
En dev, Vite redirige `/api/*` vers `http://localhost:8000` (`vite.config.ts`). Le code appelle donc toujours `/api/...`, sans URL absolue. Le frontend et l'API sont ainsi sur la **même origine**, ce qui est indispensable pour le cookie de session (`SameSite=Lax`) et pour l'URI de redirection Google (`http://localhost:5173/api/auth/callback`).

## Sécurité côté interface (spec 001)
- **Le serveur est la seule autorité.** L'interface masque les écrans et les choix non permis, mais elle ne protège rien : chaque action reste contrôlée par le backend.
- **Tester des permissions, jamais des rôles** : `organization.permissions.includes("members:manage")`, et non `role === "admin"`. Seul `lib/roles.ts` connaît la correspondance rôle → permission de gestion, pour filtrer les listes déroulantes. Pour une base, ce sont ses `permissions` (`kb:read`, `kb:write`, `kb:manage`, renvoyées par `GET /knowledge-bases/{id}`), jamais son rôle affiché.
- **Jeton CSRF** : obtenu par `GET /api/auth/session`, gardé **en mémoire du module** `lib/api.ts` (jamais `localStorage` ni `sessionStorage`), ajouté par `request()` en `X-CSRF-Token` sur toute méthode non sûre.
- **Organisation active** : passée **explicitement** (`orgId`) à chaque fonction d'organisation, envoyée en `X-Organization-Id`. Elle est propre à l'onglet. La seule clé `localStorage` autorisée est `forge.activeOrganizationId`, qui sert à choisir l'organisation d'un nouvel onglet et est toujours revalidée contre la liste des organisations.
- **401** : `setOnUnauthenticated` ramène à la page de connexion avec « Votre session a pris fin ».
- **Messages d'erreur** : n'afficher que `messageFor(code)` / `errorMessage(err)`, jamais `error.message` ni un texte brut du serveur (FR-47). Un événement SSE `error` s'affiche aussi avec un message générique.
- **Clés des fournisseurs** : l'écran Modèles ne reçoit que `configured: boolean` par fournisseur ; aucune partie de clé n'existe côté interface.

## Texte brut (spec 004, constitution XII)
- **Tout texte venu du serveur** (réponse, brouillon, passage, nom de document, nom de base, titre, email) est rendu comme **texte React** (`{text}`) : jamais `dangerouslySetInnerHTML`, jamais de rendu Markdown ou HTML, jamais un `<img>` ni un `<a href>` construit depuis ce texte. Une image ou un lien écrit dans une réponse reste du texte.
- Seuls les marqueurs `[n]` d'une citation **vérifiée** deviennent des boutons (`AnswerText`) ; tout autre texte entre crochets reste du texte.
- Une citation affiche le numéro, le nom et l'adresse reçus avec `final`, mais **jamais son texte** tant qu'elle n'est pas ouverte : chaque ouverture appelle `openCitation` (droits revérifiés, aucun cache) et affiche le passage relu, ou le message de `document_deleted` / `access_removed` sans texte.
- Le seul lien créé est celui de `saveBlob` (téléchargement d'un original reçu en `Blob`), ajouté hors de React, cliqué puis retiré.
- Les tests le prouvent avec des contenus piégés (balises, images et liens distants) : aucun élément créé et aucune requête émise (la garde « requête non simulée » de `src/test/setup.ts`).

## Modèles (specs 003 et 004)
- **Codes d'erreur des modèles**, un message chacun dans `lib/errors.ts` : `model_not_allowed`, `conversation_model_fixed`, `conversation_model_unavailable`, `default_model_unavailable`, `no_usable_model`, `model_unavailable` (seul à nommer le modèle, par `{ model }`, nom venu du `metadata`), `model_not_available` et `invalid_model_rules` (écran Modèles), et depuis la 004 `model_not_confidential`, `conversation_model_not_confidential`, `no_confidential_model`.
- **`StreamEvent` validé** : un `metadata` sans `model` valide est ignoré en entier ; un `error` sans code ou au code inconnu est lu comme `agent_error`. Depuis la 004, `step`, `notice` et `final` sont reconstruits sans champ inconnu ; un événement mal formé (une seule citation mal formée suffit) est ignoré en entier.
- **Chat** : `model_id` n'est envoyé qu'au premier message d'une conversation ; ensuite « Modèle : … · … » est affiché et le sélecteur disparaît. « Nouveau » recharge les modèles utilisables. Le serveur décide (`decide()`) : l'interface ne fait que proposer la liste qu'il renvoie.
- **Colonne confidentielle** (`ModelsPanel`) : une case « Permis pour les bases confidentielles » par modèle **autorisé du brouillon**. Permettre un modèle dont `data_destination` n'est pas `platform` ouvre d'abord un avertissement (`role="alertdialog"`, Échap pour annuler) ; rien ne change avant la confirmation. Un modèle local ajouté aux autorisés est précoché ; un modèle retiré des autorisés perd sa case et n'est jamais envoyé dans `confidential_model_ids`. Le `PUT` envoie toujours `confidential_model_ids` (le corps fait foi côté serveur).
- **Tests** : tout test qui affiche le chat simule `GET /api/agents/assistant/models` (sinon la garde « requête non simulée » le fait échouer). jsdom ne simule pas les flèches d'un `<select>` natif ni d'un groupe radio : on teste l'ordre de tabulation et le choix sur le contrôle focalisé.
- **Aucune image distante** (l'avatar Google n'est pas affiché).

## Bases de connaissances et chat RAG (spec 004)
- **Codes d'erreur de la 004**, un message chacun dans `lib/errors.ts` (tous distincts, sans texte technique, `src/lib/errors.test.ts`) : `knowledge_base_not_found`, `not_a_knowledge_base_member`, `member_not_found`, `member_not_eligible`, `already_a_member`, `last_knowledge_base_owner`, `document_not_found`, `unsupported_format`, `file_type_mismatch`, `invalid_text_file`, `invalid_file_name`, `file_too_large`, `length_required`, `too_many_files`, `storage_full`, `duplicate_name`, `duplicate_content` (nomme le document existant, lu sur `ApiError.existingDocument`), `knowledge_bases_required`, `knowledge_bases_not_supported`, `conversation_knowledge_bases_fixed`, `no_readable_knowledge_base`, `citation_not_found`, `embedding_model_unavailable` (« recherche momentanément indisponible »), plus les trois codes de confidentialité ci-dessus. Raisons de traitement, issues du RAG (`not_found`, `no_source`, `no_documents`), états de citation et accès partiel ne sont pas des erreurs HTTP : `PROCESSING_ERROR_MESSAGES`, `OUTCOME_MESSAGES`, `CITATION_STATUS_MESSAGES`, `partialAccessMessage`.
- **Écran Bases** : création avec un niveau à choisir (deux boutons radio **sans présélection**, envoi bloqué sans niveau) ; vue de gestion seulement avec `knowledge_bases:administer`, avertissement « Votre ajout sera visible par tous les membres de la base et inscrit au journal. » **avant** de s'ajouter ; `KnowledgeBaseView` monte `UploadZone` avec `kb:write`, `DocumentList`, `SearchPanel` avec `kb:read`, la gestion de `MembersSection` avec `kb:manage`. Une base devenue introuvable (`knowledge_base_not_found`, `not_a_knowledge_base_member`) ramène à la liste avec son message.
- **Dépôt** (`useUpload`) : une requête par fichier, deux à la fois, `X-Upload-Batch-Size` = nombre de fichiers du dépôt ; plus de 500 fichiers ou une extension non acceptée (`isAcceptedFileName`) : refus avant tout envoi ; seul `File.name` est envoyé (le chemin d'un dossier est seulement affiché). Après un dépôt, `refreshToken` fait relire la liste.
- **Quitter pendant un dépôt** (T083) : tant qu'un transfert est en cours, `UploadZone` appelle `useLeaveGuard(true)` : avertissement natif `beforeunload`, et signal aux portées `useLeaveGuardScope` de `KnowledgeBaseView` (« Retour à mes bases ») et d'`OrganizationShell` (changement d'onglet). Ces deux navigations ouvrent alors `LeaveUploadsDialog` (`role="alertdialog"`, « Rester » focalisé, Échap = Rester, focus rendu au bouton de retour ou à l'onglet sélectionné ; « Quitter quand même » démonte la vue, ce qui annule les transferts). Le changement d'organisation et la déconnexion ne sont pas gardés.
- **Se retirer soi-même** (T084) : `MembersSection` reçoit `currentUserId` ; retirer sa propre adhésion a sa confirmation (« Vous allez quitter la base « nom »… », bouton « Quitter la base ») puis `useKbMembers.leave` : après succès, rien n'est relu, `onLeft` ramène à « Mes bases » avec « Vous avez quitté la base « nom ». » (`role="status"`, nom « Base quittée »), sans message d'erreur.
- **Statuts** (`useDocuments`) : relecture toutes les 3 s (`REFRESH_INTERVAL_MS`) tant que `counts.pending + counts.processing > 0` sur toute la base ; une seule minuterie, annulée au démontage ; un 403 ou 404 arrête.
- **Chat RAG** : `KnowledgeBasePicker` (1 à `MAX_CONVERSATION_KNOWLEDGE_BASES` = 10 bases) puis `ModelPicker`. `useUsableModels(orgId, agent, knowledgeBaseIds?)` est à l'état `needs_bases` (aucune requête) tant qu'aucune base n'est choisie, et redemande la liste quand les bases changent ; il expose `confidentialScope` et `notPermittedForConfidential` pour l'explication (« Claude Opus 5.5 n'est pas permis pour les bases confidentielles dans votre organisation. »). Bases et modèle envoyés au premier message seulement, puis affichés figés.
- **Agent `rag`** (T086) : proposé dans le sélecteur seulement avec `knowledge_bases:use` dans les permissions de l'organisation active ; sans elle, il n'est ni proposé ni ouvert (même s'il était choisi). Le serveur reste la seule protection.
- **Focus des citations** (T085) : un marqueur `[n]` ouvre la citation et place le focus sur son titre « Citation n » (`tabIndex={-1}`, `useCitationViewer.titleRef`) ; la fermer (bouton « Fermer », Échap, ou son bouton dans la liste) rend le focus au contrôle qui l'a ouverte (`open(n, { returnTo, moveFocus })`). Ouverte depuis la liste, le focus reste sur le bouton de la liste.
- **Règle du `final` absent** : le texte diffusé par `token` est un **brouillon** non vérifié (avec ses marqueurs). `final` le remplace toujours. Un flux qui se termine sans `final` valide (erreur, événement mal formé ou absent) passe le message à `failed` : le brouillon est effacé et `agent_error` s'affiche (ou le code de l'`error` reçu). Un `final` reçu sans `metadata` valide est ignoré (ses citations ne pourraient pas s'ouvrir).
- **Journal** (`auditFormat.ts`) : un libellé par action, exhaustif sur `AuditAction` (`ACTION_LABELS`, sans clé brute). `detailLines(event)` reçoit l'entrée entière (action, cible, détails) : rôles de base pour `knowledge_base.*` et `kb_member.*`, rôles d'organisation sinon ; niveaux, permissions de base, modèles permis pour le confidentiel, journal d'usage, motifs fermés des refus. **Entrée de document** (`document.*`) : seules les clés `document_id`, `knowledge_base_id`, `media_type`, `size_bytes` et `reason` sont lues, toute autre clé est ignorée, quelle qu'elle soit (aucun nom de fichier ne peut s'afficher). Seule `knowledge_base.admin_access` est mise en évidence (`isHighlighted`). **Personne concernée** (T087) : `AuditEvent.subject` (`{user_id, name}`, même forme que `actor`, nom seul) nomme la personne de `details.user_id` (« Personne concernée : nom ») ou la cible d'une entrée `member` (« Membre nom », identifiant complet en `title`), seulement si son `user_id` est bien cet identifiant ; `name` nul ou `subject` absent : l'identifiant reste. Jamais lu pour une entrée `document.*`. Texte React.

## Recherche hybride (spec 007, ADR-0008)

- **Recherche directe** (`SearchPanel`) : conserve l'ordre de pertinence renvoyé par le serveur. Le score s'affiche sous « Proximité de sens ». La liste de résultats indique que le classement tient compte du sens et des mots exacts.
- **Journal** (`auditFormat.ts`) : affiche les trois compteurs de passages trouvés par le sens seul, par les mots exacts seuls et par les deux pour `knowledge_base.search` et `agent.run` quand ces champs sont présents.

## Connecteur Drive (spec 006, ADR-0007)
- **Un seul lien** construit depuis une donnée de Drive : « Ouvrir dans Drive » (`OpenInDrive`). Le serveur vérifie l'accès et rend un identifiant ; `driveOpenUrl` le valide et le pose sur l'adresse fixe de Drive ; `target="_blank"`, `rel="noopener noreferrer"`, `referrerPolicy="no-referrer"`. Un identifiant mal formé ne donne aucun lien.
- **Texte brut** : noms, chemins et adresses venus de Google sont du texte React.
- **Aucun oracle** : ne jamais dire ni laisser deviner qu'un fichier est exclu, même devant une liste vide. Le seul avertissement est `DriveNoticeBanner`, une raison fermée indépendante de la question.
- **Mon Drive** appartient à la personne, pas à l'organisation : l'onglet demande `drive:connect`, ou une connexion restante à couper. La connexion à Google se fait par un `POST`, puis la navigation vers l'adresse fixe `/api/drive/authorize`, jamais vers une adresse reçue.
- **Fichiers d'un branchement** : demandés seulement au clic (une page coûte jusqu'à 20 vérifications chez Google).
- **Journal** : les champs `drive_*` d'une entrée d'usage ne sont jamais affichés (`OPERATOR_ONLY_DETAILS`).

## Règles
- `pnpm add` uniquement. Pas de routeur ni de bibliothèque de cache de requêtes : hooks et contexte suffisent (constitution VII).
- Chaque appel au backend passe par `lib/api.ts`, dont les types reflètent exactement `backend/app/schemas/`. Toute modification d'un schéma Pydantic impose la mise à jour de `api.ts` dans la même tâche. Les événements SSE sont typés par l'union `StreamEvent` et validés à la lecture.
- Les tests portent sur le comportement visible : `getByRole`, `getByLabelText`, `findByText`. Simule `fetch` avec `mockFetch` (`src/test/fetch.ts`, routes `"MÉTHODE /chemin"`) et vérifie les appels avec `callsTo`. Une requête sans route simulée fait **échouer** le test. Pour un flux SSE simulé : `new Response('event: token\ndata: {"text":"x"}\n\n')`.
- **Minuteurs** : un comportement temporel (rafraîchissement des statuts) se teste avec des minuteurs simulés, `vi.useFakeTimers()` puis `await vi.advanceTimersByTimeAsync(ms)` (voir `KnowledgeBaseView.test.tsx`) : à l'échéance exacte, arrêt quand plus rien n'est en cours, arrêt au démontage, reprise après une erreur passagère. Jamais d'attente réelle.
- **Garde vue rouge** : un test nouveau se voit d'abord échouer, au besoin par une mutation temporaire du code (sauvegardée, restaurée et vérifiée par empreinte), notée au Journal de la tâche.
- Textes visibles en français. Accessibilité clavier : onglets selon le motif WAI-ARIA (flèches, Début, Fin), formulaires avec labels, régions `role="status"` / `aria-live="polite"` pour les statuts et les résultats, focus rendu après une navigation (titre de la base à l'ouverture, bouton de la base au retour).
- Pas de `any`, pas de `!` non justifié. L'état d'une fonctionnalité vit dans un hook (`useX`), et le composant se contente de l'afficher. Les composants de gestion sont pilotés par props (`onChanged`).
- En dev, `StrictMode` double les requêtes au montage : c'est normal.
- Fins de ligne LF (règle `* text=auto eol=lf`).
- Vérifications : `pnpm lint`, `pnpm typecheck` et `pnpm test`, tous verts.
