# Structure du frontend

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Structure
```
src/
├── App.tsx                       coquille : AuthProvider → LoginPage | NoOrganizationScreen | zone d'organisation
│                                 (menu latéral AppFrame, 050 ; MAIN_TABS : Nouvelle discussion · Mes assistants · Mes fichiers ·
│                                 Applications · Historique ; SETTINGS_TABS, sous « Réglages » replié : Mon Drive · Dépenses · Membres ·
│                                 Serveurs MCP · Journal · Modèles · Organisation, selon les permissions ; noms dans
│                                 lib/forge.ts, SCREEN_LABELS),
│                                 zone remontée avec key={organisation active}
├── index.css                     thème : polices locales, couleurs claires et sombres, tailles d'écran (voir regles.md, « Style »)
├── lib/api.ts                    client typé du backend (miroir exact de backend/app/schemas) : request() (JSON, corps brut,
│                                 en-têtes, paramètre répété), ApiError (existingDocument pour duplicate_content),
│                                 setCsrfToken(), setOnUnauthenticated(), une fonction par endpoint, StreamEvent validé
├── lib/errors.ts                 messageFor(code, { model, existingDocument, spending, canManageSpending… }) / errorMessage(err, …) : messages français par
│                                 code ; PROCESSING_ERROR_MESSAGES, OUTCOME_MESSAGES, CITATION_STATUS_MESSAGES,
│                                 partialAccessMessage (spec 004)
├── lib/assistantTools.ts         une phrase française par outil de l'assistant (spec 026)
├── lib/models.ts                 libellés des fournisseurs, capacités, états et destinations (Record exhaustifs), formatCost,
│                                 formatContextWindow, modelRefLabel (« Gemini 3.5 Flash · Google »), formatSpending,
│                                 formatRemaining (spec 013)
├── lib/knowledgeBases.ts         libellés des niveaux, rôles de base, statuts, raisons d'erreur, issues, formats (Record
│                                 exhaustifs) ; ACCEPTED_EXTENSIONS, ACCEPT_ATTRIBUTE, isAcceptedFileName, formatAddress
├── lib/drive.ts                  libellés Drive (spec 006), formatDrivePath, isDriveId, driveOpenUrl (seul lien construit
│                                 depuis une donnée de Drive), parseFolderInput ; lib/driveNavigation.ts (aller à « Mon Drive »)
├── lib/agents.ts                 noms affichés des agents (« Documents » pour `rag`, « Assistant », « Analyste », « Mission »), propriétaire, qui contacter
│                                 sans base lisible (spec 009) ; l'identifiant envoyé au serveur ne change pas
├── lib/roles.ts                  libellés des rôles, canManageRole, manageableRoles, canOwnAgent (miroir d'authz.py, affichage
│                                 seulement)
├── lib/format.ts                 dates, formatBytes
├── lib/leaveGuard.ts             useLeaveGuard(active, reason) (beforeunload + signal aux portées englobantes),
│                                 useLeaveGuardScope() / LeaveGuardProvider (portée : `blocked` si un travail est en cours, et
│                                 `reason` : `unsaved` ou `run`, une exécution de workflow que quitter arrêterait)
├── lib/workflows.ts              noms des blocs, blocs payants, titre d'une étape, heure limite d'une attente (spec 018)
├── lib/missions.ts               noms des capacités, des états, des causes et de l'état final, phrase d'une révision (specs 033 à 035)
├── lib/sse.ts                    parseur SSE pour fetch POST (parseSSE pur + readSSE)
├── features/layout/              AppFrame (menu latéral, tiroir sur téléphone), useAppMenu, PageHeader (en-tête d'écran, avec
│                                 le bouton du menu), FacedSelect (select natif sous une apparence libre), Icon, Brand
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
│                                 OpenInDrive, DriveNoticeBanner, ConfirmDialog, DriveErrorAlert ; spec 053 : DriveFiles (fenêtre :
│                                 lieux, dossiers, nom, niveau, prendre)
├── features/tool-servers/        spec 024 : ToolServersPanel (cartes), ToolServerForm, ToolList ; spec 054 : RegistryCatalogue ; spec 056 : serverAuthorization (l'accord de la personne)
│                                 (registre officiel), serverWords (états)
├── features/spending/            useSpending, SpendingPanel : MySpending (la mienne) et, avec spending:manage, SpendingLimits
│                                 (limites de l'organisation) + PeopleSpending (par personne et par mois, limite particulière)
├── features/agents/              AgentsPanel (listes, recherche et fiche), Catalogue (lignes et fiche, communes),
│                                 AgentEditor (lecture de la configuration) + AgentForm (étapes : AgentFormSteps), agentDraft
│                                 (saisie, ce qui est envoyé), AgentTrial, AgentVersions, SuggestedQuestionsField, PopMenu (spec 015), DefaultModelField, AgentPreview, SharingSection (commun),
│                                 AgentSharing (ses appels et ses textes pour un agent),
│                                 useAdminAgents + AdminAgentsPanel (« Gestion » : agents et workflows),
│                                 SidePane (volet de droite, plein écran sur téléphone), ConfirmBox,
│                                 UnsavedAgentBox ; CreateMenu (agent simple ou workflow) et Deletion (spec 018)
├── features/workflows/           spec 018 : WorkflowScreen (éditeur, lancement, exécution) ; WorkflowEditor, StepCard, TextField,
│                                 workflowDraft (règles et brouillon) ; WorkflowLaunch, LaunchQuestions, useLaunch,
│                                 launchAnswers ; WorkflowRun, useWorkflowRun, ApprovalStep, StopRunBox ; WorkflowResult,
│                                 useWorkflows, WorkflowRow, WorkflowFrame, StepList ; WorkflowSharing (spec 020) ;
│                                 WorkflowExamples (écran de choix), examples.json et examples.ts (exemples fournis, spec 019)
├── features/chat/                useAgents (agents partagés et intégrés), useChat (messages user / assistant / rag, cible
│                                 AgentTarget), ChatPanel (liste en deux groupes ; parcours assistant, ou RagConversation pour
│                                 rag), ConfiguredConversation (agent configuré, spec 009), ConversationLayout (fil et champ de
│                                 message, communs), ChatFrame (en-tête, et place du passage tant qu'il est ouvert), useUsableModels,
│                                 ModelPicker, KnowledgeBasePicker, useFollowEnd
│                                 (fil gardé à la fin, sauf si la personne est remontée lire) ;
│                                 spec 033 : MissionConversation, useMission, MissionPlanCard, MissionTasks, PastMission ;
│                                 spec 035 : Calculations (sous le résultat, fichier Excel), CalculationView, useCalculations ;
│                                 TurnParts et AnalysisResult servent aussi à l'Analyste,
│                                 spec 012 : AnalystConversation, useAnalysis (un état par demande), PlanCard (plan à approuver),
│                                 AnalysisProgress, AnalysisResult, useArrival (focus à ce qui arrive) ; communs avec rag : ConversationFrame, Composer (champ, « Joindre », « Outils », « @ »), chatDraft, BasesAndModel, useBasesAndModel ;
│                                 communs avec les workflows : RunProgress, DocumentChoice, Readings, CopyButton ;
│                                 spec 026 : Sources (bouton, liste, volet), Passage, groupSources, useCitationViewer, useIsWide ;
│                                 steps (états), AnswerSteps, useAnnouncement (ce qu'entend un lecteur d'écran)
├── features/answer/              spec 025, affichage d'une réponse, commun au chat, à l'Analyste et aux workflows :
│                                 Answer (entrée) ; lecture : readAnswer (Markdown → arbre), growingAnswer (pendant
│                                 l'arrivée, relire seulement la fin), zones (codes et formules), mask (ce que Markdown ne
│                                 doit pas lire), hostile (limites) ; registre : blocks, inlines, BlockBoundary, views ;
│                                 blocs : TableBlock, CodeBlock, Formula, BlockActions, ShowAllButton ; à la demande
│                                 (onDemand) : highlight, katex ; liens : AnswerLink, LinkDialog, safeAddress, invisible ;
│                                 sources : CitationButton, openedSource, sentence ; copie : AnswerCopy, withoutSources,
│                                 tableText ; tableSort (spec 026) ; direction (droite à gauche), inProgress ;
│                                 spec 027 : answerBlocks (blocs du serveur), chartOf (comparés au tableau), QuotedNames ;
│                                 charts/, chargé à la demande : Chart (cadre), Bars, Curve, Indicators, scale, signs, parts
├── features/files/               spec 036 : ResultFiles (boutons Word et PowerPoint sous un résultat), ResultFileDialog (titre,
│                                 sources, niveau), allowed (contexte : permission et réglage, posé par App, suivi par l'Excel)
├── features/applications/        spec 051 : ApplicationsPanel (fiches, états, « À brancher » (spec 055), « À l'étude »), words (nom, but, droits de chacune),
│                                 Authorize (« Connecter », dans une fenêtre à part, chez Google ou un éditeur, spec 056),
│                                 PublicData (fenêtre : mots, jeu, aperçu, prendre), Origin et originWords (provenance), allowed
│                                 (contexte : permission et réglage, posé par App)
├── features/data-sources/        spec 052 : DataSourcesPanel (écran « Bases de données »), SourceForm, TablesForm ; CompanyData,
│                                 ChoicesForm (table, période, filtres, résumé), requests (choix → demande, demande → mots)
├── features/web/                 spec 037 : WebSettings (web permis, sites) ; la liste est organizations/SiteList, partagée avec le
│                                 copilote ; dans chat/ : SendingCard (accord avant un envoi), SentToWeb (ce qui est parti),
│                                 WebPassage (page citée) et PassageFrame (cadre commun à une source)
├── (spec 044)                    dans chat/ : ToolCalls (appels et paramètres), OutsidePassage (source d'un service) ; dans
│                                 workflows/ : PersonalChoice (lignes à garder) et ResultExport (dépôt), partagés avec les
│                                 missions ; lib/personalSources
├── (spec 041)                    dans chat/ : MissionEmails et useMissionEmails (lire, corriger, confirmer, suivre) ; dans
│                                 organizations/ : MailSendingSettings ; lib/emails (mots, défauts, états)
├── (spec 045)                    dans chat/ : EmailRuleForm (texte, genres, limites, essai, activation) ; dans drive/ :
│                                 MyEmailRules ; dans organizations/ : MailRulesSettings ; lib/emailRules (mots)
├── lib/choice.ts                 spec 038 : mots du choix. Dans chat/ : ChoiceLine (« Changer », « Détails »), ModeAndModel ;
│                                 spending/UsageByMode (totaux du mois) ; models/ModelsPanel (rangs)
├── lib/forge.ts                  spec 040 : mots des actions ; lib/forgeNavigation (où une carte mène). Dans chat/ : ForgeConversation
│                                 (un tour par message), ActionCard, useDiscussion (fil partagé), useForgeBases (bases modifiables) ;
│                                 agents/AgentsPanel (`AgentsStart` : écran ouvert déjà rempli)
├── features/methods/             spec 039 : MethodScreen (fiche, éditeur, lancement), MethodEditor, MethodVariables, MethodSharing,
│                                 MethodLaunch ; methodForm (textes et variables) ; lib/methodNavigation (« Enregistrer comme méthode »)
├── features/copilot/             spec 042 : MyBrowsers (« Mes navigateurs » : relier, couper), CopilotSettings (réglage et sites
│                                 interdits de l'organisation) ; lib/copilotExtension.ts parle à l'extension
├── extension/                    spec 042, l'extension (construite à part, `vite.extension.config.ts`) : manifest, service +
│                                 background (geste, défi et code du lien), pageAccess (ordre des contrôles), readPage (injecté
│                                 dans la page), siteLevels, copilotApi (en-tête du lien), useCopilot, CopilotPanel,
│                                 CopilotExchange, refusals ; runReadPage.mjs (contrôle dans un vrai Chrome). Spec 043 : hands
│                                 (injecté : relever, entourer, faire, annuler), rules (interdit, engage), useHands (de la demande
│                                 à la fin), HandsPanel ; runHands.mjs (pages témoins et piégées, dans Chrome), chrome.mjs
├── demo/                         page de démonstration (`/demo.html`, en développement seulement) et mesure de vitesse
│                                 (`node src/demo/runMeasure.mjs`)
└── test/                         setup.ts (jest-dom, cleanup, requête non simulée = échec), fetch.ts (mockFetch,
                                  callsTo), fixtures.ts (session, organisations, membres, AS_MEMBER, QWEN_MODEL, KB_RH,
                                  KB_CONTRATS…), analysis.ts (plans, étapes et résultats de l'Analyste),
                                  workflowRun.ts (exécutions, validations et résultats d'un workflow)
```
En dev, Vite redirige `/api/*` vers `http://localhost:8000` (`vite.config.ts`). Le code appelle donc toujours `/api/...`, sans URL absolue. Le frontend et l'API sont ainsi sur la **même origine**, ce qui est indispensable pour le cookie de session (`SameSite=Lax`) et pour l'URI de redirection Google (`http://localhost:5173/api/auth/callback`).

- Spec 024 : features/tool-servers gère les serveurs et catalogues approuvés (tool_servers:manage). La Discussion de l’assistant propose le serveur avant le premier message, relit les modèles autorisés, puis affiche les appels externes et traite une confirmation personnelle à usage unique via useChat. Les paramètres et descriptions sont rendus en texte.
