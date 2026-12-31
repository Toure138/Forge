# Bases de connaissances, chat RAG et recherche

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Bases de connaissances et chat RAG (spec 004)
- **Codes d'erreur de la 004**, un message chacun dans `lib/errors.ts` (tous distincts, sans texte technique, `src/lib/errors.test.ts`) : `knowledge_base_not_found`, `not_a_knowledge_base_member`, `member_not_found`, `member_not_eligible`, `already_a_member`, `last_knowledge_base_owner`, `document_not_found`, `unsupported_format`, `file_type_mismatch`, `invalid_text_file`, `invalid_file_name`, `file_too_large`, `length_required`, `too_many_files`, `storage_full`, `duplicate_name`, `duplicate_content` (nomme le document existant, lu sur `ApiError.existingDocument`), `knowledge_bases_required`, `knowledge_bases_not_supported`, `conversation_knowledge_bases_fixed`, `no_readable_knowledge_base`, `citation_not_found`, `embedding_model_unavailable` (« recherche momentanément indisponible »), plus les trois codes de confidentialité ci-dessus. Raisons de traitement, issues du RAG (`not_found`, `no_source`, `no_documents`), états de citation et accès partiel ne sont pas des erreurs HTTP : `PROCESSING_ERROR_MESSAGES`, `OUTCOME_MESSAGES`, `CITATION_STATUS_MESSAGES`, `partialAccessMessage`.
- **Écran Bases** : création avec un niveau à choisir (deux boutons radio **sans présélection**, envoi bloqué sans niveau) ; vue de gestion seulement avec `knowledge_bases:administer`, avertissement « Votre ajout sera visible par tous les membres de la base et inscrit au journal. » **avant** de s'ajouter ; `KnowledgeBaseView` monte `UploadZone` avec `kb:write`, `DocumentList`, `SearchPanel` avec `kb:read`, la gestion de `MembersSection` avec `kb:manage`. Une base devenue introuvable (`knowledge_base_not_found`, `not_a_knowledge_base_member`) ramène à la liste avec son message.
- **Dépôt** (`useUpload`) : une requête par fichier, deux à la fois, `X-Upload-Batch-Size` = nombre de fichiers du dépôt ; plus de 500 fichiers ou une extension non acceptée (`isAcceptedFileName`) : refus avant tout envoi ; seul `File.name` est envoyé (le chemin d'un dossier est seulement affiché). Après un dépôt, `refreshToken` fait relire la liste.
- **Quitter pendant un dépôt** (T083) : tant qu'un transfert est en cours, `UploadZone` appelle `useLeaveGuard(true)` : avertissement natif `beforeunload`, et signal aux portées `useLeaveGuardScope` de `KnowledgeBaseView` (« Retour à mes bases ») et d'`OrganizationShell` (changement d'onglet). Ces deux navigations ouvrent alors `LeaveUploadsDialog` (`role="alertdialog"`, « Rester » focalisé, Échap = Rester, focus rendu au bouton de retour ou à l'onglet sélectionné ; « Quitter quand même » démonte la vue, ce qui annule les transferts). Le changement d'organisation et la déconnexion ne sont pas gardés.
- **Se retirer soi-même** (T084) : `MembersSection` reçoit `currentUserId` ; retirer sa propre adhésion a sa confirmation (« Vous allez quitter la base « nom »… », bouton « Quitter la base ») puis `useKbMembers.leave` : après succès, rien n'est relu, `onLeft` ramène à « Mes bases » avec « Vous avez quitté la base « nom ». » (`role="status"`, nom « Base quittée »), sans message d'erreur.
- **Statuts** (`useDocuments`) : relecture toutes les 3 s (`REFRESH_INTERVAL_MS`) tant que `counts.pending + counts.processing > 0` sur toute la base ; une seule minuterie, annulée au démontage ; un 403 ou 404 arrête.
- **Chat RAG** : `KnowledgeBasePicker` (1 à `MAX_CONVERSATION_KNOWLEDGE_BASES` = 10 bases) puis `ModelPicker`. `useUsableModels(orgId, agent, knowledgeBaseIds?)` est à l'état `needs_bases` (aucune requête) tant qu'aucune base n'est choisie, et redemande la liste quand les bases changent ; il expose `confidentialScope` et `notPermittedForConfidential` pour l'explication (« Claude Opus 5.5 n'est pas permis pour les bases confidentielles dans votre organisation. »). Bases et modèle envoyés au premier message seulement, puis affichés figés.
- **Agent `rag`** (T086), affiché « Documents » : proposé dans le sélecteur seulement avec `knowledge_bases:use` dans les permissions de l'organisation active ; sans elle, il n'est ni proposé ni ouvert (même s'il était choisi). Le serveur reste la seule protection.
- **Sources d'une réponse** (spec 026) : `Sources` montre le bouton « Sources (n) », la liste par document (`groupSources`) et le passage (`Passage`). Les cinq écrans qui ont des sources l'emploient. À l'écran, on dit toujours « source » ; « citation » ne reste que dans le code et le contrat.
- **Focus des sources** : un numéro `[n]` ouvre le passage et place le focus sur son titre « Source n » (`tabIndex={-1}`, `useCitationViewer.titleRef`). « Sources » ouvre la liste et place le focus sur son titre. « Toutes les sources » rend le focus à la ligne du passage. « Fermer » et Échap ferment tout et rendent le focus à ce qui avait ouvert.
- **Document refusé** : après un refus (accès retiré, document supprimé, 403 ou 404), la liste ne montre plus que les numéros de ses sources. Un refus arrivé en retard compte aussi ; une panne ne retire rien ; une ouverture réussie rend les informations.
- **`knowledge_base_name` à `null`** : rien à la place, ni texte ni ligne vide.
- **Règle du `final` absent** : le texte diffusé par `token` est un **brouillon** non vérifié (avec ses marqueurs). `final` le remplace toujours. Un flux qui se termine sans `final` valide (erreur, événement mal formé ou absent) passe le message à `failed` : le brouillon est effacé et `agent_error` s'affiche (ou le code de l'`error` reçu). Un `final` reçu sans `metadata` valide est ignoré (ses citations ne pourraient pas s'ouvrir).
- **Journal** (`auditFormat.ts`) : un libellé par action, exhaustif sur `AuditAction` (`ACTION_LABELS`, sans clé brute). `detailLines(event)` reçoit l'entrée entière (action, cible, détails) : rôles de base pour `knowledge_base.*` et `kb_member.*`, rôles d'organisation sinon ; niveaux, permissions de base, modèles permis pour le confidentiel, journal d'usage, motifs fermés des refus. **Entrée de document** (`document.*`) : seules les clés `document_id`, `knowledge_base_id`, `media_type`, `size_bytes` et `reason` sont lues, toute autre clé est ignorée, quelle qu'elle soit (aucun nom de fichier ne peut s'afficher). Seule `knowledge_base.admin_access` est mise en évidence (`isHighlighted`). **Personne concernée** (T087) : `AuditEvent.subject` (`{user_id, name}`, même forme que `actor`, nom seul) nomme la personne de `details.user_id` (« Personne concernée : nom ») ou la cible d'une entrée `member` (« Membre nom », identifiant complet en `title`), seulement si son `user_id` est bien cet identifiant ; `name` nul ou `subject` absent : l'identifiant reste. Jamais lu pour une entrée `document.*`. Texte React.

## Discussion avec un agent configuré (spec 009)

- **Deux groupes** : « Agents partagés » (`configured_agents:use`, les miens compris) et « Agents intégrés » (`agents:use`). Un groupe sans sa permission n'est ni affiché ni demandé au serveur. La clé d'un agent configuré est son identifiant : deux agents peuvent porter le même nom.
- **Cible** : `useChat` et `useUsableModels` reçoivent un `AgentTarget`, `{ kind: 'builtin', name }`, `{ kind: 'configured', id }` ou `{ kind: 'trial', id }` (l'essai, 015). Aucune base n'est envoyée pour un agent configuré.
- **Accès partiel** : deux nombres, jamais un nom de base. Avant le premier message, ils viennent de la liste des agents ; ensuite, du `notice` de chaque réponse.
- **Aucune base lisible** : pas de champ de message, et la personne à contacter (`agentContactMessage`). Même explication si le serveur répond 409 `no_readable_agent_knowledge_base`.
- **Modèle** : `default_model_id: null` ne présélectionne rien, même s'il ne reste qu'un modèle (`mustChoose`).
- **404 `agent_not_found`** : « Cet agent n'est plus disponible. » L'envoi s'arrête, les citations restent ouvrables, et « Nouveau » relit la liste des agents.
- **Une seule réponse ouverte par conversation** (`OpenedAnswerContext`) : ouvrir ses sources ferme celles d'une autre réponse. Sans cela, elles se superposent sur grand écran et celles de derrière restent atteignables au clavier.
- **Invité** : aucun appel à `/agents` ni à `/knowledge-bases` ; pas de « Télécharger l'original » (`canDownload`, qui suit `knowledge_bases:use`) ; l'avis `drive_not_permitted` n'offre pas de connexion.

## Écran « Agents » (spec 009)

- **Listes** : « Mes agents » et « Partagés avec moi » viennent de la même réponse, triée par `is_owner`. Seul un agent à moi offre « Modifier ». La recherche porte sur le nom et la description, sans accents ni casse, dans le navigateur.
- **Liste du chat** : ouvrir un onglet démonte l'autre. Le chat relit donc ses agents quand on y revient. « Discuter » l'ouvre sur l'agent choisi (`initialAgent`).
- **Formulaire** : trois étapes, un seul envoi, par le bouton de l'en-tête. Un refus ramène à l'étape de son champ (`FIELD_OF_CODE`).
- **Brouillon** (spec 015) : « Enregistrer » garde un brouillon entier (`sentBy`), « Publier » et « Essayer » enregistrent d'abord ce qui est saisi. Chaque action envoie l'état ouvert (`stateOf`). `draft_changed` propose « Recharger », sans effacer la saisie avant.
- **« Autres actions »** (`PopMenu`) : essayer, versions, dupliquer, abandonner. `AgentTrial` est un `ConversationLayout` sur la cible `trial` ; `AgentVersions`, une liste et une lecture seule.
- **Questions suggérées** : `SuggestedQuestions`, du texte React. `Composer` les copie dans le champ sans remplacer ce que la personne a écrit.
- **Base non accessible** : le serveur la donne sans nom ; elle reste cochée et peut être débranchée. Elle n'est jamais envoyée à `GET /agents/rag/models`, qui refuserait toute la demande.
- **Modèle par défaut** : facultatif. Un modèle non permis pour une base confidentielle est affiché, expliqué et non sélectionnable. Le modèle déjà choisi reste affiché, même inutilisable : rien ne change sans l'accord du propriétaire.
- **Aperçu** : les mêmes textes que le chat (`lib/agents.ts`), sans aucune requête ni modèle.
- **Partage** : chaque changement agit aussitôt, sans passer par « Enregistrer ». Une personne inconnue et une personne d'une autre organisation donnent le même message.
- **Gestion** (`configured_agents:administer`) : seuls les champs de FR-16 sont lus. Une désignation est toujours confirmée ; se désigner soi-même annonce la lecture des instructions et la trace au journal.
- **Quitter sans enregistrer** : `AgentForm` appelle `useLeaveGuard` tant que la saisie n'est pas enregistrée. Le retour aux listes et le changement d'onglet demandent alors une confirmation (`UnsavedAgentBox`).
- **Journal** : pour toute action `agent.*`, seules les clés de `AGENT_KEYS` s'affichent ; un nom ou des instructions écrits par erreur sont ignorés. La cible d'un agent configuré est abrégée à huit caractères ; un agent intégré garde son nom.

## Recherche hybride (spec 007, ADR-0008)

- **Recherche directe** (`SearchPanel`) : conserve l'ordre de pertinence renvoyé par le serveur. Le score s'affiche sous « Proximité de sens ». La liste de résultats indique que le classement tient compte du sens et des mots exacts.
- **Journal** (`auditFormat.ts`) : affiche les trois compteurs de passages trouvés par le sens seul, par les mots exacts seuls et par les deux pour `knowledge_base.search` et `agent.run` quand ces champs sont présents.

## Historique personnel (014)

Le contrat de relecture distingue les réponses montrées, masquées, arrêtées et absentes. Une
réponse masquée ne porte aucun texte ni citation. La relecture à venir affichera les échanges
par pages et vérifiera leurs droits actuels ; la recherche en corps JSON porte sur le titre seul.

## Fichiers joints (017)

- **Panneau** (`Attachments`) au-dessus du champ de message, pour `rag` et les agents configurés ; dépôt par glisser sur toute la discussion. `useAttachments` garde les fichiers choisis et ceux de la conversation, relus toutes les 3 s tant qu'un n'est pas lu.
- **Un seul geste** (047) : `AttachmentLevel` est fait de deux boutons ; choisir le niveau suffit, et `Attachments` envoie dès qu'un modèle permis est connu. `KeepAttachment` copie un fichier dans une base. `NO_TEXT` propose « Lancer la lecture longue ».
- **Photo** (048) : `PhotoReading` dit le modèle et le coût maximum, et n'envoie la photo qu'au geste « Lire la photo ». `PhotoTableDialog` montre le tableau à côté de la photo ; « Utiliser ce tableau » reste fermé tant qu'une case est à vérifier, puis `photoTable.csvOf` donne le CSV qui prend la place de la photo. Le panneau se replie quand une réponse commence (`isAnswering`).
- **Créer son assistant** (049) : `useAssistantGuide` parle au serveur, qui garde tout ; `AssistantGuide` montre une question à la fois et `AssistantCard` la fiche. Pendant ce temps, le champ de message répond à la question, puis essaie la fiche. L'exemple (`lib/exampleSales.ts`) est le seul fichier joint sans choix de niveau.
- **Rien ne part avant « Joindre »**, et le niveau n'est jamais présélectionné. Tant qu'un fichier choisi attend, « Envoyer » est fermé : la question partirait sans lui.
- **Nouvelle conversation** : les modèles proposés suivent le niveau (`confidential_attachment`) ; `useChat.begin` prend la conversation créée par le premier fichier.
- **Aucune requête inutile** : la liste n'est lue qu'après un premier fichier, ou pour une conversation rouverte.
- **Messages** : `messageFor(code, { purpose: 'attachment' })`, pour qu'un doublon parle de la discussion, jamais d'une base.
- **Sources** : `placeOf` écrit « Fichier joint » ou « Base : … ». L'original d'un fichier joint s'offre à son auteur, même Invité.

## Aperçus (028)

- **`features/previews/`** : `usePreview` (chargement), `PreviewImage` (place réservée à la bonne proportion), `EnlargeButton` (« Agrandir », fenêtre, focus rendu), `previewLabel` (textes de remplacement).
- **Vue d'une source** (`Passage`) : l'image au-dessus du passage. Refusée (403 ou 404), elle fait relire la source par `viewer.readAgain`, **une seule fois** : le message de la source remplace tout, ou le passage reste sans image.
- **Galerie** (`answer/Gallery`) : placée sous `Answer` par l'écran, avec ses sources pour les noms. `Answer` l'ignore : elle ne se fait jamais à partir du texte.
- **Fichiers joints** : vignette seulement si le serveur donne `preview`.
- **Tests** : `src/test/previews.ts` ; `stubObjectUrls`, car jsdom n'a pas de `URL.createObjectURL`. Démonstration : `PreviewLoader` donne des images dessinées par la page.
