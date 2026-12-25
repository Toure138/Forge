# Plan technique de la spec 026 — Sources plus riches et état des étapes

**État** : validé par l'utilisateur le 2026-12-25, recommandations comprises. [Spec 026](spec.md) · [Tâches](tasks.md) · base lue : code de la 025 (`ab9f3ae`). La branche partira de `main` avec la 025 **et** la clôture de la 006, qui touche aussi Drive.

## Résumé de l'approche

Le serveur ajoute deux choses : le **nom de la base** d'une source, lu au moment de l'envoi et jamais pour un Invité, et l'état **« passée »** d'une étape. Il n'envoie plus le texte des passages avec la réponse.
L'interface fait le reste : un bouton « Sources », un volet qui montre la liste **ou** le passage, des étapes avec leur état, et le tri des tableaux par une fonction pure.
« Ouvrir dans Drive » réutilise la route et le composant de la 006.
Aucune migration, aucun nouveau droit, aucune route, aucune dépendance, aucune consigne de modèle modifiée.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | Oui | D1 à D11 décidées. Écarts trouvés et corrigés dans la spec : voir plus bas |
| II. TDD | Oui | Test d'abord ; gardes nommées dans `tasks.md` |
| III. Pas de vrai LLM en test | Oui | Faux modèles, faux Drive |
| IV. Agents déterministes | Oui | Mêmes graphes, mêmes appels. Le graphe `rag` dit en plus qu'une étape est passée |
| V. Un seul chemin vers le modèle | Oui | Rien ne change |
| VI. Contrat API | Oui | Schémas et `api.ts` changent dans la même tâche |
| VII. Simplicité | Oui | Aucune dépendance ; le volet garde son principe actuel |
| VIII. Observabilité | Oui | Journaux inchangés |
| IX. Sécurité | Oui | Noms, sections et chemins en texte React |
| X. Isolation des organisations | Oui | Une lecture de plus, filtrée par organisation et par personne, sous RLS |
| XI. Aucune élévation de privilèges | Oui | Le nom d'une base ne part qu'à une personne qui la lit et qui a `knowledge_bases:use` |
| XII. Documents = données | Oui | La liste et les étapes viennent du serveur, jamais du texte d'une réponse |

## Conception de l'agent

Mêmes graphes, outils et prompts, aucun appel de plus. Les empreintes de `test_rag_prompt.py`, `test_blocks_prompts.py`, `test_analyst_prompt.py` et `test_workflow_prompts.py` ne changent pas.

## Choix

### P1. Le nom de la base

**Aujourd'hui** : une source porte `knowledge_base_id`, pas de nom (`schemas/search.py:103`). Les agents fabriquent les sources avec `citation_of` (`rag/citations.py:158`), sans savoir qui lit.

**Choix** : une seule fonction, `services/shown_sources.py`, appelée au moment d'envoyer. Elle reçoit les sources vérifiées et la personne. Elle rend des `CitedSource`, avec `knowledge_base_name` rempli si **deux** conditions sont vraies :

1. la personne a `knowledge_bases:use`. L'Invité ne l'a pas (`core/authz.py:217`) ;
2. elle est membre de la base à cet instant : jointure SQL sur `knowledge_base_members`, avec filtre d'organisation.

Sinon, le champ vaut `null`. **Un oubli dans le code donne donc un nom absent, jamais une fuite.** Le nom n'entre ni dans l'état des agents, ni dans un prompt.

Ce n'est pas une information nouvelle : un Membre voit déjà ce nom dans « Bases de connaissances ».

| Endroit qui envoie des sources | Code actuel | Changement |
|---|---|---|
| `rag` et agents configurés, réponse directe et flux | `routes/agents.py:1684` et `:1958` | nom lu dans la transaction de `_append_exchange` (`:1636`) |
| Analyste, résultat | `analysis_runs.py:495` | dans la transaction de `_record` |
| Workflow, résultat | `workflow_streams.py:441` | lu **avant** d'écrire la fin, comme `_named` (`:421`) : une panne de lecture n'annule pas une fin déjà payée |
| Workflow, texte à valider, dans le flux et à la réouverture | `workflow_streams.py:185` et `:212` | dans `_read`, transaction courte |
| Ouverture d'une source, Discussion et Analyste | `conversations.py:371` | `readable_now` (`:388`) lit déjà le nom |
| Ouverture d'une source, workflow | `routes/workflow_runs.py:59` | transaction courte, car la connexion de la requête est déjà rendue |

**Ce qui est enregistré : rien de plus.** `citation_reference` (`conversations.py:194`) écrit une liste fixe de clés, sans aucun nom. Une contrainte CHECK refuse toute autre clé dans `conversation_messages` (migration `0005`) et dans `workflow_runs` (`0013`). Le nom est relu à chaque envoi.

| Option écartée | Pourquoi non |
|---|---|
| Nom ajouté dans la recherche SQL et dans `Passage` | Il faudrait le retirer pour l'Invité à chaque sortie : un oubli serait une fuite |
| L'interface lit `GET /knowledge-bases` et associe les identifiants | Aucun code serveur, mais une requête, un chargement et une panne possibles de plus sur cinq écrans |
| Nom enregistré avec la réponse | Migration, et un nom gardé après un retrait d'accès |

### P2. Ne plus envoyer le texte des passages

**C'est simple, donc retenu pour tous les écrans.** La fonction de P1 passe déjà à chaque endroit. `CitedSource` n'a pas de `text` ; `Citation` est un `CitedSource` avec `text`, et ne sert plus qu'à l'ouverture.

- L'interface n'affiche jamais ce texte (`Citations.tsx:187` montre celui de l'ouverture).
- Les mesures des évaluations lisent `chunk_id`, pas le texte (`tests/evaluations/campaign.py:818`). *Corrigé en T025* : deux contre-épreuves de `test_campaign.py`, elles, cherchaient ce texte dans les sources.
- Coût : une dizaine d'attentes de tests, listées plus bas, dont deux outils `live`.

Après un accès retiré, la page ne garde donc aucun passage non ouvert.

### P3. Les états des étapes

**Aujourd'hui** : chaque étape du `rag` envoie son début ; seule la recherche envoie sa fin. L'écran met une coche à tout ce qui n'est pas la dernière étape (`ConversationLayout.tsx:194-219`). Une étape facultative qui échoue ne laisse qu'une ligne de journal (`rag/graph.py:120`).

**L'ajout du serveur** : le statut `skipped`, et rien d'autre. Jamais de cause.

| Cas (`rag/graph.py`) | Événement ajouté |
|---|---|
| Compréhension de la question en erreur, ou texte inutilisable (`:238`) | `{"name": "contextualization", "status": "skipped"}` |
| Vecteur de la question reformulée indisponible (`:146`) | `{"name": "retrieval", "status": "skipped"}`, puis une nouvelle recherche |
| Nouvelle formulation en erreur, ou inutilisable (`:265`) | `{"name": "rephrasing", "status": "skipped"}` |
| Seconde recherche en erreur (`:157`) | `{"name": "retrieval", "status": "skipped"}` |
| Seconde rédaction en erreur (`:249`) | `{"name": "generation", "status": "skipped"}` |
| Outil de l'assistant qui répond par une erreur (`routes/agents.py:1827`) | `{"name": …, "status": "skipped"}` à la place de `end` |

Un modèle qui rend la même question a fini normalement : l'étape est « terminée ». Un outil qui tombe vraiment en panne arrête déjà toute la réponse (`test_model_errors.py`) : « en échec ».

**Les autres états se déduisent dans l'interface**, dans `chat/steps.ts`, un fichier pur :

| Reçu | Effet |
|---|---|
| début d'une autre étape, ou `final` | l'étape en cours devient « terminée » |
| fin d'une recherche | sa ligne devient « terminée », avec ses nombres |
| `skipped` | l'étape en cours devient « passée » |
| `error`, connexion coupée, flux sans `final` | « en échec » |
| « Arrêter » | « arrêtée » |
| `done` avec un outil encore en cours | « en échec » après une limite de dépense, « passée » sinon |

Une recherche tient sur une ligne : « Recherche : préavis du bail Sud · 6 passages trouvés dans 2 documents ». Les phrases perdent leurs « … », car l'état est écrit.

**Rien n'est révélé (FR-8).** Un `skipped` vient d'un modèle, du service d'embeddings ou de la base de données, jamais d'un document : une vérification Drive qui échoue **exclut** le document sans lever d'erreur (`drive_access.py:285` et `:519`). Le test des deux bases jumelles, `test_excluded_document_leaves_no_trace`, est étendu à la seconde recherche et à une panne de Google.

**Anciennes réponses (FR-14)** : sans `status`, tout se lit comme avant ; sans étapes, rien ne s'affiche.

| Option écartée | Pourquoi non |
|---|---|
| Envoyer la fin de chaque étape | Se déduit déjà, sans doute possible |
| Donner la cause | Interdit par FR-10 |
| Étapes déduites sans rien ajouter au serveur | L'écran ne peut pas distinguer « passée » de « terminée » |

### P4. Les outils de l'assistant

La liste fermée vit dans l'interface, `lib/assistantTools.ts`, comme les autres libellés français. Une `Map`, pas un objet : un modèle peut inventer un outil nommé `constructor`.

| Outil | Phrase |
|---|---|
| `get_current_time` | Consultation de l'heure |
| `write_todos` | Organisation du travail |
| `ls`, `glob`, `grep`, `read_file` | Lecture de ses notes de travail |
| `write_file`, `edit_file`, `delete` | Écriture de ses notes de travail |
| `task` | Travail confié à un assistant secondaire |
| tout autre | Utilisation d'un outil |

Ces noms ont été relevés dans le paquet installé (deepagents 0.7.41).

- **Répétitions** : même nom que la dernière étape, donc même ligne, « · 2 fois ». L'état est « en cours » tant qu'un usage travaille, puis celui du dernier.
- **Sous-agent** : le serveur écarte déjà ce qui se passe dedans (`routes/agents.py`, filtre `checkpoint_ns`). `task` donne donc une seule étape.
- Arguments et réponses des outils ne sont pas envoyés aujourd'hui, et ne le seront pas.

Écarté : la phrase envoyée par le serveur. Ce serait le seul libellé français venu de lui, sans gain de sécurité.

### P5. Le volet et la liste

**Principe gardé** : la place à droite vient toujours du CSS, avec `data-source` (`ChatFrame.tsx:13`, `WorkflowFrame.tsx:43`). Ces deux fichiers ne changent pas.

**Ce qui change** : `data-source` passe du passage (`Citations.tsx:125-137`) à une **zone unique par réponse**, placée juste après le bouton « Sources ».

| État de la zone | Grand écran | Téléphone |
|---|---|---|
| fermée | rien | rien |
| ouverte, sans source choisie | la liste, dans le volet | la liste, sous la réponse |
| ouverte, source 3 choisie | le passage seul, avec « Toutes les sources » | la liste, avec le passage sous la ligne 3 |

Un seul état, `null` ou `{ n: number | null }`, lu de deux façons. Tourner un téléphone ou élargir la fenêtre ne perd donc rien.

**Grand ou petit écran** : un petit hook, `useIsWide`, lit `matchMedia` au même seuil que `split` (51,25 rem). Un test compare le seuil à `index.css`. *Pourquoi pas en CSS seul* : la liste cachée derrière le passage resterait atteignable au clavier et par un lecteur d'écran, et aucun test ne le verrait.

**Focus** :

| Geste | Le focus va |
|---|---|
| « Sources », ou un numéro du texte | au titre de la zone (« Sources (5) » ou « Source 3 ») |
| choisir une ligne | au titre du passage |
| « Toutes les sources » | à la ligne d'où l'on vient, qui revient à l'écran |
| « Fermer » ou Échap | à ce qui avait ouvert : le bouton, ou le numéro |

Échap marche aussi quand le focus est resté sur « Sources ».

**Une seule réponse ouverte** : `OpenedAnswerContext` (`useCitationViewer.ts:48`) le fait déjà pour un passage. Ouvrir la liste l'utilise aussi. Dans un workflow, il n'y a qu'un texte à la fois.

**Regroupement (FR-4)** : `groupSources.ts`, fonction pure, par `document_id`, dans l'ordre des premières sources. Deux documents de même nom ont deux identifiants : ils restent séparés.

**Après un refus (FR-7)** : le hook garde la liste des documents refusés. Leurs lignes n'ont plus que leur numéro, sous « Document indisponible ».

- **Refus** : statut `access_removed` ou `document_deleted`, ou réponse 403 ou 404. Le 403 est celui d'un Propriétaire ou d'un Admin qui n'est pas membre de la base (004, FR-13).
- **Pas un refus** : une panne de réseau ou une erreur 500. Les noms restent.
- Un refus qui arrive en retard compte quand même. Une réussite, seulement si c'est la dernière demande.
- Une ouverture réussie rend les informations reçues avec la réponse.

**Mots (D9, FR-20)** : « source » partout, comme le bouton « Sources ». Seuls les textes affichés changent. Les noms du code et du contrat gardent `citation`, comme les clés du journal d'audit : les renommer toucherait la base et l'API sans rien apporter à l'écran.

| Aujourd'hui | Devient | Où |
|---|---|---|
| « Ouvrir la citation 3 », « Fermer la citation 3 », « Citation 3 », « Ouverture de la citation… » | « source » | `CitationButton.tsx`, `Citations.tsx` puis ses remplaçants |
| « Vérification des citations » | « Vérification des sources » | `ConversationLayout.tsx:243`, `AnalysisProgress.tsx:20` |
| « Cette citation est introuvable. » | « Cette source est introuvable. » | `lib/errors.ts:114` |
| « Réponse avec citations », « Citations gardées », « Citations retirées » (journal d'audit) | « Réponse avec sources », « Sources gardées », « Sources retirées » | `lib/knowledgeBases.ts:52`, `audit/auditFormat.ts:834` |

| Option écartée | Pourquoi non |
|---|---|
| Volet rendu à part dans `ChatFrame` (portail) | L'ordre du clavier ne suivrait plus la réponse, et cinq écrans devraient le fournir |
| `SidePane`, celui des agents | Plein écran sur téléphone, alors que FR-2 veut la liste sous la réponse |

### P6. Depuis un passage : télécharger ou ouvrir dans Drive

- **Document déposé** : « Télécharger l'original », inchangé.
- **Document Drive** (`drive_path` présent) : le composant `OpenInDrive` et la route `GET …/drive-link` de la 006. Droits de la base, puis vérification de la personne chez Google ; un identifiant validé, jamais une adresse (`routes/documents.py:163-182`).
- Même condition que le téléchargement, `knowledge_bases:use`. Un Invité ne voit jamais de passage Drive (`test_guest_never_gets_drive_even_connected`).
- Rien de nouveau chez Google. `OpenInDrive` reçoit seulement les couleurs de Forge, car son style actuel n'a pas de thème sombre.
- Ouvrir la liste ne fait aucune requête.

### P7. Le tri

`answer/tableSort.ts`, fonction pure : lignes, colonne, sens ; elle rend les mêmes lignes dans un autre ordre.

1. **Texte d'une case** : `cellText` (`tableText.ts:13`), donc sans numéro de source ni signe de mise en forme. Une case qui n'a qu'un numéro de source est vide, comme une case dont il ne reste qu'un tiret, `-`, `–` ou `—` (D10). La copie et l'export gardent le tiret.
2. **Genre de la colonne**, d'après toutes ses cases remplies, sinon « texte » :

| Genre | Formats acceptés (liste fermée) |
|---|---|
| Nombre | signe `+`, `-` ou `−` ; groupes de trois séparés par espace, espace insécable, `.` ou `,` ; un seul signe décimal ; monnaie devant ou derrière, ou `%`, ou une unité courte derrière, **la même partout** |
| Date | `AAAA-MM-JJ` partout, ou `JJ/MM/AAAA` partout ; la date doit exister |
| Texte | `Intl.Collator('fr', { sensitivity: 'base', numeric: true })` |

- **Nombre ambigu** : un seul séparateur, `.` ou `,`, avec un à trois chiffres devant et trois derrière (`1,234`). `0,125` et `1,234.50` ne le sont pas.
- **Ordre** : les cases vides à la fin dans les deux sens ; à égalité, l'ordre d'origine. On inverse la comparaison, pas la liste.
- **Textes hostiles** : une case de plus de 40 signes n'est jamais lue comme un nombre ou une date, et les expressions régulières n'ont pas de répétition imbriquée. Au-delà de 100 000 signes, une réponse n'a déjà pas de tableau (`hostile.ts`).

**Dans `TableBlock.tsx`** :

- toutes les lignes sont triées, **puis** les 50 premières sont montrées ;
- copie et export prennent les lignes triées (`:45`) ;
- chaque ligne garde sa clé d'origine : ses numéros de source la suivent ;
- le bouton de tri est **à côté** du texte de l'en-tête, jamais autour, car l'en-tête peut contenir un numéro ou un lien. `aria-sort` sur la colonne, et une ligne visible « Trié par Montant, ordre croissant », annoncée ;
- pas de bouton pendant l'arrivée (`InProgress`) ;
- la case d'angle vide reçoit « Trier par la colonne 1 » et devient un en-tête : FR-15 dit « chaque en-tête ».

Écarté : une bibliothèque de tableaux. Un tri sur une colonne n'en demande pas.

### P8. Notes de bas de page

`[^1]` reste déjà du texte : l'extension des notes n'est pas installée, et `definition` est désactivé (`readAnswer.ts:186`). **Aucun code**, seulement le test d'AC-16.

## Contrat API

Aucune route nouvelle.

| Élément | Changement |
|---|---|
| `CitedSource` (nouveau) | `n`, `chunk_id`, `document_id`, `document_name`, `knowledge_base_id`, `knowledge_base_name: str \| None`, `address`, `drive_path` |
| `Citation` | `CitedSource` et `text` ; seulement dans `CitationView` |
| `RagResult`, `RagFinal`, `AnalysisFinal`, `WorkflowFinal`, `WorkflowApproval` | `citations: list[CitedSource]` |
| Événement `step` (`rag`, agents configurés) | statut `skipped`, pour les cas de P3 |
| Événement `tool` (`assistant`) | `status` : `start`, `end` ou `skipped` |

Dans `api.ts`, `knowledge_base_name` absent se lit `null`, comme `drive_path`. Aucun nouveau code d'erreur.

## Applicabilité vérifiée

| Point | Vérifié dans le code |
|---|---|
| Droits Postgres | `forge_app` a déjà SELECT sur `knowledge_bases` et `knowledge_base_members` (migration `0004:138`). `forge_worker` et `forge_dispatcher` ne sont pas concernés |
| Migration, listes fermées en base | Aucune. Les étapes et leurs états ne sont pas enregistrés |
| Contraintes CHECK des sources | Inchangées ; elles refusent toujours un nom |
| Permissions, inventaires de routes | Aucun changement ; `open_citation`, `open_workflow_source` et `open_in_drive` y sont déjà |
| Statut de la spec | `planned` après validation, puis `ready` avec `tasks.md`. Aucun marqueur `[À CLARIFIER]` |
| Fin d'un outil toujours envoyée | Oui, même pour `task` et `write_todos`, qui rendent une commande (langgraph 1.2.24, `_messages.py:253-268`) |
| Outil en erreur | `ToolMessage.status == "error"` (langgraph-prebuilt 1.1.3) : appel mal formé, outil inconnu, refus d'un outil de fichiers |

### Tests existants dont l'attente change

| Fichier | Changement |
|---|---|
| `api/test_rag_agent.py`, `test_conversation_persistence.py`, `test_configured_agent_guests.py`, `test_configured_agent_runs.py`, `test_kb_admin.py`, `test_search.py`, `test_workflow_runs.py` | plus de `text` dans les sources envoyées ; `knowledge_base_name` en plus. À l'ouverture, `text` reste |
| `tests/live/test_rag_live.py:230`, `tests/live/workflow_trial.py:306` | lire le texte en base ou à l'ouverture. Corrigés sans être lancés |
| `chat/Citations.test.tsx` | repris dans `Sources.test.tsx` : ouvrir la liste d'abord, « Source n » |
| `chat/ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx`, `AnalystConversation.test.tsx`, `workflows/WorkflowResult.test.tsx`, `ApprovalStep.test.tsx` | liste derrière le bouton ; étapes avec état ; recherche sur une ligne |
| `chat/useChat.test.tsx`, `ConversationLayout.test.tsx` | `tools` devient `steps` ; étapes repliées à la fin |
| `answer/Answer.test.tsx:135` | la case d'angle d'un tableau terminé est un en-tête |
| `answer/*.test.tsx`, `demo/Demo.test.tsx`, `test/answer.ts` | « Ouvrir la source n » (D9) |
| `audit/AuditLogPanel.test.tsx:838`, `chat/ChatPanel.test.tsx:798` et `:1255` | « source » au lieu de « citation » (D9) |

Toute autre différence est un défaut.

## Frontend

| État | Écran |
|---|---|
| Réponse avec sources | bouton « Sources (5) », fermé |
| Passage en ouverture, refusé, ou en panne | « Ouverture de la source… », le message habituel, ou l'erreur |
| Étapes, pendant la réponse | une par ligne : signe, phrase, mot de l'état |
| Étapes, réponse terminée | « 4 étapes », à déplier |
| Étapes, échec ou arrêt | dépliées, et repliables |
| Aucune étape | rien |

La zone d'annonce qui existe (`ConversationFrame.tsx:124`) dit aussi chaque changement d'étape. Les étapes n'ont aucun élément qui prend le focus pendant la réponse : leur arrivée ne peut pas le déplacer.

## Données et persistance

Aucune nouvelle donnée. L'ouverture du volet, les refus vus et le tri vivent en mémoire de la page.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/app/schemas/search.py`, `agents.py`, `analyses.py`, `workflows.py` | modifier | `CitedSource` |
| `backend/app/services/shown_sources.py` | créer | P1 et P2 |
| `backend/app/api/routes/agents.py`, `routes/workflow_runs.py`, `analysis_runs.py`, `workflow_streams.py`, `services/conversations.py` | modifier | envoi, ouverture, `tool` |
| `backend/app/agents/rag/graph.py` | modifier | étapes passées |
| `backend/tests/api/test_shown_sources.py`, `run_parts.py` | créer, modifier | fuites, dans `SECURITY` |
| `frontend/src/lib/api.ts`, `lib/assistantTools.ts` | modifier, créer | contrat, phrases |
| `chat/steps.ts`, `Steps.tsx` | créer | états et affichage |
| `chat/useChat.ts`, `ConversationLayout.tsx` | modifier | étapes, bouton |
| `chat/groupSources.ts`, `Sources.tsx`, `Passage.tsx`, `useIsWide.ts` | créer | remplacent `Citations.tsx`, supprimé |
| `chat/useCitationViewer.ts` | modifier | liste, refus |
| `lib/errors.ts`, `lib/knowledgeBases.ts`, `audit/auditFormat.ts`, `chat/AnalysisProgress.tsx` | modifier | mots (D9) |
| `chat/AnalysisResult.tsx`, `workflows/WorkflowResult.tsx`, `ApprovalStep.tsx`, `drive/OpenInDrive.tsx`, `answer/CitationButton.tsx`, `layout/Icon.tsx`, `test/setup.ts` | modifier | mêmes sources partout ; deux signes ; faux `matchMedia` |
| `answer/tableSort.ts`, `TableBlock.tsx` | créer, modifier | tri |
| `src/demo/*` | modifier | liste, états, tri |
| `docs/architecture.md`, `docs/frontend/{securite,structure,regles,bases-de-connaissances}.md`, `docs/backend/{regles,bases-de-connaissances}.md`, ADR-0002 | modifier | règles changées |

## Stratégie de test

Backend sous `backend/tests/`, frontend sous `frontend/src/features/`.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `chat/Sources.test.tsx` « bouton et nombre, liste fermée, aucun bouton sans source » ; le bouton, dans le test de chacun des cinq écrans | UI |
| AC-2 | `chat/Sources.test.tsx` « grand écran : liste, passage, retour, Échap » ; « téléphone : la liste, avec le passage sous sa ligne » ; « une seule réponse ouverte » | UI |
| AC-3 | `chat/groupSources.test.ts` « cinq sources, trois documents, deux de même nom » | unit |
| AC-4 | `api/test_shown_sources.py::test_base_name_for_members_only` (chaque endroit de P1), `::test_guest_never_receives_the_base_name` (réponse, flux, ouverture : texte brut de la réponse HTTP), `::test_base_name_is_neither_stored_nor_logged`, `::test_base_name_needs_the_membership_of_the_moment`, `::test_failed_name_reading_keeps_a_paid_end` ; `chat/ConfiguredConversation.test.tsx` « Invité : aucun nom, aucune place vide » | API, UI |
| AC-5 | `api/test_shown_sources.py::test_no_passage_text_is_sent_with_an_answer` ; `chat/Sources.test.tsx` « aucun texte de passage dans la liste » | API, UI |
| AC-6 | `chat/Sources.test.tsx` « refus ou suppression : le document disparaît de toutes ses lignes, puis revient » ; `chat/useCitationViewer.test.tsx` « un refus tardif compte, une panne ne retire rien » ; serveur : `test_conversation_persistence.py`, `test_reopened_citation_rechecks_drive`, déjà présents | UI, API |
| AC-7 | `api/test_drive_intersection.py::test_excluded_document_leaves_no_trace`, étendu : seconde recherche, panne de Google | API |
| AC-8 | `chat/Passage.test.tsx` « télécharger ou ouvrir dans Drive » ; serveur : `api/test_drive_documents.py::test_open_in_drive_after_live_check`, déjà présent, et `::test_drive_link_after_a_withdrawn_share` (nouveau : partage retiré, 5 minutes passées, aucun identifiant) | UI, API |
| AC-9 | `chat/Sources.test.tsx` « noms piégés : texte brut, aucune requête » | UI |
| AC-10 | `agents/test_rag_graph.py::test_skipped_step_is_told_without_its_cause` (chaque cas de P3) ; `chat/steps.test.ts` « chaque fin donne chaque état » ; `chat/Steps.test.tsx` « seule une étape terminée a une coche » | unit, UI |
| AC-11 | `chat/Steps.test.tsx` « repliées à la fin, dépliées après un échec ou un arrêt » | UI |
| AC-12 | `chat/Steps.test.tsx` « outils de l'assistant en français, répétés, inconnus, `constructor` » ; `api/test_model_choice.py::test_tool_events_carry_no_content` | UI, API |
| AC-13 | `lib/api.test.ts` « sans nom de base ni statut » ; `chat/ConversationLayout.test.tsx` « sans étapes : rien de vide » | unit, UI |
| AC-14 | `answer/tableSort.test.ts` « chaque ligne de FR-17, vides, tirets seuls, égalités, retour » ; « textes hostiles » ; `answer/TableBlock.test.tsx` « tri de toutes les lignes, sources comprises, seulement une fois terminé » | unit, UI |
| AC-15 | `answer/TableBlock.test.tsx` « copie et export dans l'ordre affiché » | UI |
| AC-16 | `answer/sources.test.tsx` « une note de bas de page reste du texte » | UI |
| AC-17 | `answer/keyboard.test.tsx` « sources, étapes et tri au clavier » ; `chat/ConversationLayout.test.tsx` « annonce de chaque étape » | UI |
| AC-18 | `lib/errors.test.ts` « aucun message ne dit citation » ; `audit/AuditLogPanel.test.tsx` ; « Ouvrir la source n » dans le test de chacun des cinq écrans ; `chat/AnalystConversation.test.tsx` « vérification des sources » | unit, UI |

**Vu dans un navigateur** : 360 px, thèmes clair et sombre, nom très long, volet à 820 px, écran tourné avec un passage ouvert.

**Gardes à voir rouges** : permission retirée de `shown_sources` ; `text` laissé dans `CitedSource` ; cause ajoutée à `skipped` ; tri après la coupe à 50 lignes ; refus tardif ignoré.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Un nouvel écran oublie `shown_sources` | Sans elle, le nom vaut `null` et le schéma n'a pas de champ pour le texte : rien ne fuit. `test_shown_sources.py` passe par chaque endroit pour voir le nom manquant |
| Un élément positionné entre la zone et `ChatFrame` casse le volet | Règle déjà écrite ; vue dans le navigateur sur les cinq écrans. Aucun `relative` autour de `Sources` |
| Beaucoup d'attentes changent dans `ChatPanel.test.tsx` | Tableau ci-dessus ; deux tâches seulement branchent les écrans (T017, T018) |
| Les étapes se replient à la fin et la page bouge | `useFollowEnd` le gère déjà pour un texte plus court ; vu dans le navigateur |
| Une nouvelle version de deepagents ajoute un outil | « Utilisation d'un outil », sans fuite |
| Fusion avec la clôture de la 006 | Partir de `main` une fois les deux fusionnées. Conflits possibles : `architecture.md`, `run_parts.py`, `test_drive_intersection.py`. Sa T077 peut envoyer un avertissement Drive entre deux étapes : l'écran l'accepte déjà |

## Écarts trouvés dans la spec

Tous appliqués dans `spec.md` le 2026-12-25.

| Où | Problème | Correction appliquée |
|---|---|---|
| FR-9 et AC-8, « à cet instant » | Un « oui » de Google sert 5 minutes (006, précision 6). Juste après un retrait, l'ouverture peut encore marcher | AC-8 : « quand elle perd le partage Drive **et que 5 minutes ont passé** », comme l'AC-46 de la 006 |
| AC-7, « la liste identique » | Les deux bases ont des noms différents, et la liste montre maintenant ce nom | Ajouter « au nom de la base près » |
| AC-6, « document supprimé » | Un workflow répond toujours « accès retiré », même après une suppression (`routes/workflow_runs.py:67`, règle de la 018) | Limiter cette phrase à la Discussion et à l'Analyste |
| FR-19, « tel qu'il est écrit » | Le texte d'une note garde sa mise en forme (gras, lien à confirmer) ; seul `[^1]` reste tel quel | Le préciser |
| FR-17, « 3 mois » et « 12 mois » | Même unité : c'est aussi un nombre, d'après la ligne du dessus | Aucune : l'ordre est le même |
| « Environ 15 tâches » | Le découpage en donne 24 | Mis à jour |
| « Hors périmètre » : les écrans de l'Analyste et des workflows gardent leurs mots | L'étape « Vérification des citations » de l'Analyste contredirait D9 | Exception écrite : seul « citation » y change |

## Questions à l'utilisateur

Closes le 2026-12-25, recommandations retenues : « source » partout (D9) ; un tiret seul est une case vide (D10) ; « Ouvrir dans Drive » gardé depuis un passage (D11).

## ADR créés

Aucun nouveau. Le huitième amendement de l'ADR-0002 (blocs typés dans la 027) est déjà rédigé, à ajouter avec la spec.
