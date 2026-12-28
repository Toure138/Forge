# Plan technique : spec 014 — Historique des conversations, lisible par leur seul auteur

> Écrit le 2026-12-26 par l'agent, recommandations acceptées d'avance par l'utilisateur. ADR : [ADR-0021](../../docs/adr/0021-historique-suppression-reelle-et-expiration.md). Part de la 024 terminée (branche `feat/024-serveurs-mcp`, migration 0020, ADR-0020) ; branche `feat/014-historique-des-conversations`, migration `0021`.

## Résumé de l'approche

Aucune nouvelle mémoire : l'historique lit celles qui existent (`conversation_messages`, `analyses`, et l'état du checkpointer de l'assistant, relu par un graphe dont le modèle refuse tout appel). `conversations` gagne un titre, une clé de recherche et la date du dernier message ; une seule règle SQL dit ce qu'une personne voit (elle seule, la permission du type d'agent, pas expirée). Chaque réponse relue passe par un contrôle des droits du moment sur **tous** ses documents, en SQL puis Drive en direct, et est masquée au moindre doute. Supprimer est un `DELETE` de la conversation, le reste part par cascade ; une clé étrangère nouvelle rattache la mémoire de l'assistant à sa conversation, si bien qu'une réponse en cours ne peut plus rien écrire. L'expiration et le départ passent par deux fonctions de `forge_expiry`. Aucune dépendance nouvelle.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 014, décisions Q1 à Q18 ; H3 et H6 corrigées dans la spec avec ce plan |
| II. TDD | ✅ | Un test par AC ; tests de sécurité complets, gardes vues rouges |
| III. Pas de vrai LLM en test | ✅ | Modèles factices, faux Drive, faux serveur MCP (024), horloge factice ; aucun test `live` |
| IV. Agents déterministes | ✅ | Aucun agent ni outil nouveau ; titres sans modèle ; masquage et suppression en code et en base |
| V. Un seul chemin vers le modèle | ✅ | Inchangé. `ClosedModel` (`app/core/llm/`) ne sert qu'à relire un état : tout appel lève une erreur, aucun fournisseur construit |
| VI. Contrat API | ✅ | `schemas/conversations.py`, `schemas/agents.py`, `api.ts`, `sse.ts`, `errors.ts` dans la même tâche |
| VII. Simplicité | ✅ | Aucune dépendance, aucune extension Postgres ; cascades existantes ; pages par curseur |
| VIII. Observabilité | ✅ | `agent.run` `stopped` avec `reason: conversation_deleted` ; journal technique de l'expiration (nombre, durée) ; aucun contenu |
| IX. Sécurité | ✅ | Titres en texte, jamais donnés à un modèle ; mots cherchés dans le corps d'un POST, jamais dans une adresse ni un journal |
| X. Isolation | ✅ | RLS « organisation et personne » inchangé sur `conversations` et ses tables ; tests de fuite des colonnes et droits nouveaux |
| XI. Aucune élévation | ✅ | Droits du moment à chaque ouverture et à chaque message ; Drive en direct, le doute exclut ; `forge_expiry` ne lit ni titre ni contenu |
| XII. Documents = données | ✅ | Réponses relues masquées si une source n'est plus lisible ; aucune image distante ; titre jamais dans un prompt |

## Choix

### P1. Les données

- `conversations` (0021) :
  - `title text` : NULL seulement pour une conversation d'avant la 014 dont le titre n'est pas encore calculé (P2) ; CHECK `title IS NULL OR char_length(title) BETWEEN 1 AND 100`.
  - `title_key text` : le titre normalisé pour le filtre (P2) ; NULL si et seulement si `title` est NULL (CHECK).
  - `last_message_at timestamptz NOT NULL` : date du dernier message **envoyé** (vocabulaire de la spec), écrite à la création et à chaque message accepté, avec l'horloge injectée.
  - Index `ix_conversations_history (organization_id, user_id, last_message_at DESC, id DESC)` pour la liste, et `ix_conversations_last_message_at (last_message_at)` pour l'expiration.
- `conversation_messages.discarded boolean NOT NULL DEFAULT false` : échange écarté après un arrêt (P9), posé sur la réponse.
- `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` : `conversation_id uuid GENERATED ALWAYS AS (split_part(thread_id, '/', 3)::uuid) STORED NOT NULL`, clé `fk_<table>_conversations (organization_id, user_id, conversation_id) REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE`, index `ix_<table>_conversation (organization_id, user_id, conversation_id)` (ADR-0021, point 2).
- `analyses` : index `ix_analyses_conversation_id (conversation_id)` (cascade et liste).
- **Conversations d'avant la 014** (FR-24, H6) : dans la migration, `FORCE ROW LEVEL SECURITY` levé le temps des seules mises à jour (méthode de 0004, verrou `ACCESS EXCLUSIVE` jusqu'à la fin de la révision) :
  - `rag` et `configured` : `last_message_at` = date du dernier message de `conversation_messages` ;
  - `analyst` : date de la dernière demande de `analyses` ;
  - `assistant`, et toute conversation sans message : **la date de la migration** (`now()` de la révision : c'est la mise en service, une écriture unique, pas une décision ; Q11). La mémoire de l'assistant n'a pas de date fiable : seul un horodatage interne de LangGraph, pris sur son horloge, ce qui la rend inconnue au sens de FR-24.
  - Les titres restent NULL : ils sont calculés en Python à la première liste (P4), pour qu'une seule fonction les fasse.
  - Lignes orphelines des tables du checkpointer (sans conversation) : supprimées avant la clé ; aucune route ne peut les lire. Aucune n'est attendue : une conversation est toujours créée avant sa première exécution.

### P2. Les titres

`app/services/conversation_titles.py`, fonctions pures :

- `make_title(question)` (FR-3) : caractères de contrôle et de format retirés (catégories Unicode `Cc` et `Cf`, dont les inversions de sens), tout blanc (retours à la ligne compris) ramené à une espace, bords retirés. 60 caractères au plus : sinon coupé au dernier blanc avant le 61e caractère (au 60e s'il n'y en a pas), puis « … ». Vide : « Sans titre ». Jamais de modèle.
- `title_key(title)` (FR-4) : NFKD, marques combinantes retirées, `casefold`, blancs réduits. La même fonction normalise les mots cherchés.
- `RenameInput.title` (FR-5) : bords retirés, puis 1 à 100 caractères, sans caractère `Cc` ni `Cf` (retour à la ligne compris) ; sinon 422 de validation, sans la valeur.
- Le titre est écrit à la création de la conversation, à partir de la question envoyée (`conversations.create(..., title=make_title(question))`), et n'est plus jamais recalculé : seul le renommage le change, et le calcul tardif de P4 ne touche que `title IS NULL`.

### P3. Ce qu'une personne voit

`conversations.visible(ctx, now)` : une seule expression SQL, reprise par toutes les actions de la spec, en plus du RLS :

1. `organization_id` = organisation active **et** `user_id` = la personne (filtre explicite, RLS dessous) ;
2. le type d'agent permis **maintenant** (FR-17) : `assistant`, `rag`, `analyst` avec `agents:use` ; `configured` avec `configured_agents:use` ;
3. pas expirée (FR-23) : `last_message_at > now - CONVERSATION_RETENTION_DAYS`, horloge injectée.

`listed` = `visible` **et** une question enregistrée (FR-1) : une réponse non écartée dans `conversation_messages` (`rag`, `configured`), une ligne `analyses` (`analyst`), un point de sauvegarde de l'espace principal (`checkpoint_ns = ''`, `assistant`). Liste, ouverture et pages plus anciennes utilisent `listed` ; renommer, supprimer et poursuivre utilisent `visible` (une conversation dont le premier message a échoué peut être poursuivie par son onglet). Hors de cette règle : 404 `conversation_not_found`, la réponse d'une conversation inexistante, pour toute action. `conversations.find` (poursuivre) et `_require_own` (ouvrir une citation) passent à `visible`.

### P4. Lister et filtrer

- `POST /api/conversations/list` (et non `GET`) : les mots cherchés sont dans le corps, donc ni dans l'adresse, ni dans le journal des requêtes d'uvicorn (FR-4). `ConversationQuery` : `words` (0 à 100 caractères, 10 mots au plus), `after` (curseur `{last_message_at, id}` de la dernière entrée vue, ou rien).
- Requête : `listed`, puis chaque mot normalisé doit être dans `title_key` (`LIKE '%' || :mot || '%' ESCAPE '\'`, paramétré, `%`, `_` et `\` échappés), tri `last_message_at DESC, id DESC`, 50 entrées, la 51e dit qu'il en reste (« Afficher plus », Q18). Jamais sur le texte des messages.
- **Titres d'avant la 014** : avant la requête, les conversations `listed` de la personne sans titre reçoivent le leur, calculé par `make_title` sur leur première question (premier message `user` de `conversation_messages`, première demande d'`analyses`, premier `HumanMessage` de l'état de l'assistant, P5), et `title_key`. Une seule fois par conversation.
- **Agent** (FR-2) : `kind` (`assistant`, `rag`, `analyst`, `configured`) ; pour `configured`, `agent_name` = le nom actuel si l'agent existe et que la personne peut l'interroger maintenant (`authz.agent_actions` contient `agent:run`), sinon `null` (« Agent non accessible »). L'interface nomme les agents intégrés comme la Discussion.
- La réponse dit aussi `retention_days` (phrase de FR-22) et `deletable_count` : le nombre de conversations de la personne dans l'organisation active, non expirées et avec une question enregistrée, **sans** la condition de permission (FR-19, pour la confirmation de « Tout supprimer »). Jamais un texte de message, un nom de base ni un modèle (AC-1).

### P5. Relire : une page d'échanges

`GET /api/conversations/{id}` (en-tête, P7, et les 20 derniers échanges) et `GET /api/conversations/{id}/exchanges?before=<position>` (20 de plus, plus anciens). Chaque échange : `position`, `question`, `answer`. `position` est un entier croissant propre à la conversation : `seq` de la question (`rag`, `configured`), rang de la demande (`analyst`), rang du tour (`assistant`). `has_older` dit s'il en reste.

- **`rag` et agents configurés** : paires de `conversation_messages`, réponses `discarded` exclues avec leur question (FR-9).
- **Analyste** : chaque ligne `analyses` donne la question (`request`) ; sa réponse est le message `message_id` s'il existe (`completed`, `empty`), sinon `status: "none"` (« Aucun résultat » : refusée, arrêtée, en échec, abandonnée, ou plan en attente, que l'historique ne reprend pas, Q17). `limits` est rendu pour dire un résultat incomplet.
- **Assistant** (H2, vérifiée) : `AgentRegistry.reader("assistant")` compile le graphe avec `ClosedModel` (ADR-0021, point 4), sur le checkpointer dédié de la personne ; `graph.aget_state` rend les messages (canal `delta`). `assistant_turns(messages)`, fonction pure : un tour commence à chaque `HumanMessage` (un message de résumé marqué `lc_source = "summarization"` est ignoré, par prudence) ; sa réponse est le texte (`_text` : blocs `text` seulement, jamais de raisonnement) des `AIMessage` du tour, **si** le dernier message du tour est un `AIMessage` sans appel d'outil. Sinon `status: "stopped"`, sans aucun texte (« Réponse arrêtée », FR-8). Jamais un `ToolMessage`, un appel d'outil ni ses paramètres (024), ni le travail d'un sous-agent, qui n'est pas dans cette liste. Une exécution en échec se montre aussi « Réponse arrêtée ». Limite connue de la 025 : un assistant arrêté juste après son dernier morceau a son texte en mémoire, et il est montré.
- `status` d'une réponse, liste fermée : `shown`, `hidden` (FR-10), `stopped` (assistant), `none` (Analyste sans résultat).

### P6. Les droits du moment : masquer une réponse

`app/services/answer_access.py`, pour une page (ouverture ou plus ancienne) ou pour l'historique donné au modèle (P8) :

1. **Documents d'une réponse** : les références de ses citations (`rag`, `configured`, Analyste) et, pour l'Analyste, **tous** les documents lus de son analyse (`analysis_documents.reading IN ('full', 'partial')`, H4, vérifiée).
2. **SQL, une requête pour la page** : un document compte seulement si sa base existe et est lisible maintenant par la personne (`knowledge_bases.readable_now`, règles de son rôle ; un Propriétaire ou Admin non membre ne lit pas, **sans** entrée d'audit : un masquage n'est pas un refus d'accès), si le document existe dans cette base, `indexed`, et, pour une citation, si son passage existe encore.
3. **Drive en direct** : connexion relâchée, puis `FileAccess.readable` (permission `drive:connect`, connexion de la personne, partages copiés, réponse de Google) sur les fichiers Drive de la page, dans l'ordre d'affichage (le plus récent d'abord) : 20 fichiers et 3 secondes au plus, réponses franches réutilisées 5 minutes (FR-11). Un fichier refusé, en erreur, en retard ou non vérifié faute de place est incertain.
4. Un seul document qui échoue ou reste incertain **masque** la réponse : `status: "hidden"`, sans texte, sources, blocs, nom de document ni de base (FR-10). La question reste.
5. **Réponse montrée** (FR-12) : sources construites avec les noms et chemins lus maintenant, puis `shown_sources.shown` (nom de base seulement pour qui a `knowledge_bases:use` et est membre : jamais un Invité) ; `blocks_of(texte, citations avec le texte des passages lus maintenant, outcome, truncated=False)`, jamais enregistrés. Les passages ne sont jamais envoyés : chaque ouverture passe par la route des citations, qui relit les droits.
6. Une réponse sans source (assistant, `not_found`, `no_source`, `no_documents`) est montrée sans vérification (FR-13).

### P7. L'en-tête d'une conversation rouverte

- `title`, `agent` (P4), `model` (`id`, `display_name`, `provider` : le catalogue ne supprime jamais une entrée), `last_message_at`.
- `knowledge_bases` (`rag`, `configured`, FR-7) : `readable`, `total` et, pour qui a `knowledge_bases:use`, les noms des bases lisibles ; jamais le nom d'une base illisible ; `null` pour les autres agents.
- `continuation` (FR-14, FR-15) : `possible: bool`, `reason: "model_unavailable" | "agent_unavailable" | null`. `agent_unavailable` : agent configuré supprimé ou plus partagé avec la personne. `model_unavailable` : `decide()` refuse le modèle de la conversation avec les règles, le catalogue et la confidentialité d'aujourd'hui (bases lisibles pour `rag` et `configured` ; niveau du serveur de la 024 pour l'assistant ; aucune base pour l'Analyste, dont chaque message choisit les siennes). C'est un aperçu : l'envoi refait la décision et reste seul juge (refus 409 sans appel, aucun autre modèle, Q8).

### P8. Poursuivre

- Inchangé : même route, même `thread_id`, modèle fixé et revérifié, bases de la 004 (FR-14, FR-15). `conversations.find` passe par `visible` (FR-17, FR-23) et écrit `last_message_at = now` dans la transaction du message (repousse l'échéance, AC-16).
- **Ce que le modèle reçoit** (FR-16, Q7) :
  - `rag` et agents configurés : `conversations.history` rend les derniers tours avec leurs références ; P6 en SQL dans `_prepare`, puis la partie Drive juste après `drive_scope`, avec son `CheckBudget` (les bornes du message, 006), avant le graphe. Une réponse masquée devient `""`, que le prompt remplace déjà par son texte fixe `UNANSWERED_ANSWER` : la question part, la réponse non. `RAG_PROMPT_VERSION` inchangée. La réserve de dépense, calculée avant, ne peut que baisser.
  - Analyste : `analyses.history` rend le résultat `None` pour un résultat masqué, avec les bornes Drive de la préparation (`DocumentAccess`).
  - Assistant : sans source, rien à masquer ; un échange arrêté ne sert déjà plus (025).
- Le titre n'entre dans aucun prompt (Q5) : aucun code de prompt ne lit `conversations.title`, et un test le prouve avec un titre piégé (AC-3).

### P9. Les échanges écartés (H3, corrigée)

H3 est fausse : la 025 ne marque rien en base. Deux écritures, sur la réponse seulement (`UPDATE conversation_messages SET discarded = true`, filtrée sur l'organisation, la personne, la conversation et `role = 'assistant'`) :

1. **Par le serveur** : dans `_rag_events`, une fois l'échange écrit, le flux retient `answer_id` ; s'il est fermé avant que `done` soit remis au client (annulation par `RunStream`, fermeture du générateur), `write_end` marque l'échange dans une transaction courte protégée de l'annulation.
2. **Par l'interface** : les `stopped_answer_ids` envoyés avec la question suivante (025) sont aussi marqués, dans la transaction du message. Ils ne peuvent toujours que retirer des échanges de sa propre conversation ; un identifiant inconnu ou d'autrui ne change rien.

`conversations.history` exclut les réponses `discarded` en plus de la liste reçue. Reste une fenêtre (spec, Risques) : le serveur a remis `done`, la personne arrête à cet instant et ferme la page sans autre question ; l'échange, vérifié et complet, reste montré.

### P10. Supprimer

- **Une** : `DELETE /api/conversations/{id}` → 204. `DELETE ... WHERE id AND visible` ; aucune ligne : 404. Cascade (ADR-0021, point 1) : messages, bases, analyses et leurs documents, confirmations de la 024, mémoire de l'assistant (paramètres et réponses d'outil compris). Un plan en attente disparaît avec son analyse : l'accord répond 404 ; une confirmation de la 024 aussi (404 `confirmation_not_found`).
- **Toutes** : `DELETE /api/conversations` → `{deleted: n}` : toutes celles de la personne dans l'organisation active, sans la condition de permission ni d'expiration (FR-19), vides comprises. Les autres organisations ne changent pas (filtre et RLS).
- **Pendant une réponse** (FR-20, AC-15) : la clé étrangère refuse la prochaine écriture. `ConversationGone`, levée par la couche qui écrit quand Postgres refuse pour une clé `fk_*_conversations` ou qu'une ligne attendue a disparu :
  - **assistant** : l'écriture du saver après une étape (`ForeignKeyViolation`) ; l'appel au modèle en cours a fini et est réglé à son coût réel ; aucun autre ne part ;
  - **`rag` et configurés** : `append_exchange` ;
  - **Analyste, préparation** : `record_plan`, `record_empty` ; **analyse** : `keep_running`, avant chaque appel (`analyses` n'a plus la ligne), puis `finish` et `close` rendent « supprimée », et le flux journalise lui-même (aucun accord ne le fera à sa place) ;
  - **024** : l'écriture de `tool_confirmations` après une pause.
  Chaque flux envoie `error` `conversation_deleted`, n'écrit plus rien dans la conversation, ferme son compte (013 : appels finis au coût réel, appel coupé à son maximum) et journalise `agent.run` `stopped`, `reason: "conversation_deleted"`. `invoke` répond 404 `conversation_not_found`. Le message suivant, d'où qu'il vienne, répond 404 (`find`).
- Aucune entrée d'audit (FR-29, Q13).

### P11. Conservation et départ

- `Settings.conversation_retention_days: int = Field(365, ge=30, le=730)`, variable `CONVERSATION_RETENTION_DAYS`, ajoutée commentée à `.env.example` (Q10).
- **Expiration** : `app/ingestion/conversation_expiry.py`, passage du worker au démarrage puis toutes les heures (horloge injectée) : `SELECT app_expire_conversations(:cutoff, 500)` jusqu'à 0, `cutoff = now - retention`. La fonction (ADR-0021, point 3) supprime au plus 500 conversations, de toutes les organisations, `WHERE last_message_at <= p_cutoff`, condition relue par Postgres sur la ligne verrouillée : un message arrivé entre-temps la sauve. Journal technique `forge.conversations` : `conversations_expired count=<n> duration_ms=<d>`, rien d'autre (FR-29). Échec : `conversation_expiry_error` avec la classe seule ; le passage suivant reprend. Délai maximal : une heure après l'échéance, tant que le worker tourne (H5).
- **Départ** (FR-25) : `memberships.leave` et `memberships.remove` appellent `conversations.delete_for_departure(db, user_id)` après la suppression de l'adhésion, dans la même transaction : `app_delete_member_conversations(p_user_id)`, qui ne supprime que dans l'organisation active, et seulement si la personne n'en est plus membre. Le passage à Invité ne supprime rien (FR-17). Supprimer une base, un document ou un agent ne supprime aucune conversation (FR-26).

### P12. Journaux

- Aucune entrée d'audit pour renommer, supprimer, tout supprimer, l'expiration ni le départ (FR-29) ; l'entrée `member.left` ou `member.removed` existante ne gagne rien.
- `agent.run` gagne le détail fermé `reason: "conversation_deleted"` pour un arrêt par suppression (P10) ; l'Analyste l'avait déjà pour ses arrêts.
- Jamais, dans un journal, une erreur ou une trace : titre, mot cherché, question, réponse, passage, nom de document, de base ou d'agent, paramètre d'outil (FR-30). Les 422 ne rendent jamais la valeur reçue (comportement actuel). Les paramètres SQL sont masqués (`hide_parameters=True`, déjà).

### P13. L'interface

- **Historique** (`features/history/`, entrée « Historique » du menu, avec `conversations:manage_own`) : champ « Filtrer par titre » (envoi après une pause de frappe, jamais dans l'adresse), liste (titre, agent, date ; « Agent non accessible »), « Afficher plus », la phrase de FR-22 avec la durée reçue, « Renommer » (champ, 100 caractères, erreurs de `messageFor`), « Supprimer » et « Tout supprimer » avec les confirmations de FR-18 et FR-19 (nombre dit ; bouton de confirmation jamais par défaut), fin annoncée (`role="status"`), focus rendu à la liste. État vide et erreur.
- **Rouvrir** (`features/chat/`) : la Discussion reçoit la conversation rouverte (`useConversationHistory`) : en-tête (agent, modèle, bases lisibles et nombre des autres), échanges rendus par les composants actuels (`Answer`, `Sources`, graphiques de la 027, `AnalysisResult`), « Messages plus anciens » qui garde la position de lecture, réponse masquée (texte de FR-10, annoncé par `role="status"`), « Réponse arrêtée », « Aucun résultat ». Si `continuation.possible` est faux : la phrase de FR-14 (ou de FR-15 pour l'agent) et « Nouvelle conversation », qui repart vide ; sinon le champ de message continue avec `thread_id`, sans `model_id` ni bases. Une erreur `conversation_deleted` dans un flux : « Cette conversation a été supprimée. »
- Tout en texte React ; aucun lien ni image chargés depuis un titre, une question ou une réponse ; aucun mot technique à l'écran.

## Conception de l'agent

N/A : aucun agent, outil, sous-agent ni consigne nouveaux ; `RAG_PROMPT_VERSION` et `ASSISTANT_PROMPT_VERSION` inchangées. Deux changements autour des agents : l'historique donné au modèle omet les réponses masquées et les échanges écartés (P8), et chaque flux s'arrête sans rien écrire quand sa conversation est supprimée (P10). `ClosedModel` ne sert qu'à relire l'état de l'assistant.

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| POST | `/api/conversations/list` | `ConversationQuery` | `ConversationPage` | 403, 422 |
| GET | `/api/conversations/{conversation_id}` | — | `ConversationView` | 404 `conversation_not_found` |
| GET | `/api/conversations/{conversation_id}/exchanges?before=` | — | `ExchangePage` | 404, 422 |
| PUT | `/api/conversations/{conversation_id}/title` | `RenameInput` | `ConversationEntry` | 404, 422 |
| DELETE | `/api/conversations/{conversation_id}` | — | 204 | 404 |
| DELETE | `/api/conversations` | — | `DeletedConversations` | 403 |
| POST | `/api/agents/{name}/stream`, `/api/configured-agents/{agent_id}/stream`, `/api/analyses/{analysis_id}/approve`, `/api/tool-confirmations/{confirmation_id}` | inchangé | SSE : `error` `conversation_deleted` | 404 pour une conversation expirée ou d'un type d'agent devenu interdit |
| POST | `/api/agents/{name}/invoke` | inchangé | inchangé | 404 `conversation_not_found` si supprimée pendant l'exécution |
| GET | `/api/conversations/{id}/messages/{mid}/citations/{n}` | inchangé | inchangé | 404 aussi pour une conversation expirée ou devenue invisible (P3) |

Permission de toutes les routes nouvelles : `conversations:manage_own` (Propriétaire, Admin, Membre, Invité), plus la règle de P3. Organisation active exigée.

- `ConversationQuery` : `words: str` (0 à 100, `extra="forbid"`), `after: HistoryCursor | None` (`last_message_at`, `id`).
- `ConversationPage` : `entries: list[ConversationEntry]`, `next: HistoryCursor | None`, `retention_days: int`, `deletable_count: int`.
- `ConversationEntry` : `id`, `title`, `agent: AgentRef` (`kind: "assistant" | "rag" | "analyst" | "configured"`, `name: str | None`), `last_message_at`.
- `ConversationView` : `ConversationEntry` + `model: ModelRef`, `knowledge_bases: ConversationBases | None` (`readable`, `total`, `names: list[str] | None`), `continuation: {possible, reason}`, `exchanges: list[Exchange]`, `has_older: bool`.
- `ExchangePage` : `exchanges`, `has_older`. `Exchange` : `position: int`, `question: str`, `answer: PastAnswer`. `PastAnswer` : `status: "shown" | "hidden" | "stopped" | "none"`, et seulement pour `shown` : `text`, `outcome: RagOutcome | None` (null pour l'assistant), `citations: list[CitedSource]`, `message_id: UUID | None`, `blocks: list[AnswerBlock]`, `limits: list[AnalysisLimit]`. Un validateur refuse tout champ de contenu hors de `shown`.
- `RenameInput` : `title` (P2). `DeletedConversations` : `deleted: int`.
- SSE : `error` gagne le code `conversation_deleted` (assistant, `rag`, configurés, Analyste, clic de la 024). Audit : `agent.run` gagne `reason: "conversation_deleted"`.
- Permission `conversations:manage_own` dans `OrganizationPermission` (`schemas/common.py`) et `lib/api.ts`.

## Applicabilité vérifiée

- **Rôles Postgres** (vérifié dans 0002, 0005, 0010, 0011, 0013 et les plans 022 à 024) :
  - `forge_app` :
    - `conversations` : a `SELECT, INSERT` (0002) ; reçoit `UPDATE (title, title_key, last_message_at)` et `DELETE`. La politique « organisation et personne » de 0002 vaut pour toutes les commandes (USING et WITH CHECK) : une personne ne change ni ne supprime que ses propres lignes. `model_id`, `agent_name`, `configured_agent_id`, `tool_server_id` et `had_tool_server` (024) restent fixés : aucun droit sur ces colonnes.
    - `conversation_messages` : a `SELECT, INSERT` ; reçoit `UPDATE (discarded)` seulement. Aucun `DELETE` : la cascade suffit.
    - `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` : `SELECT, INSERT, UPDATE, DELETE` inchangés ; la vérification de la clé étrangère à l'insertion et la cascade s'exécutent avec les droits du propriétaire, sans demander de droit sur `conversations` (même mécanisme que 0010, 0011 et 0020).
    - `conversation_knowledge_bases`, `analyses`, `analysis_documents`, `tool_confirmations` (024) : rien de nouveau ; supprimées par cascade.
    - `EXECUTE` sur `app_delete_member_conversations(uuid)`.
  - `forge_worker` : `EXECUTE` sur `app_expire_conversations(timestamptz, integer)` ; aucun droit sur une table de conversation.
  - `forge_expiry` : propriétaire des deux fonctions (`SECURITY DEFINER`, `search_path` figé, `EXECUTE` révoqué de `PUBLIC` et accordé **avant** le changement de propriétaire, `CREATE` sur le schéma le temps du transfert : méthode de 0013). Politiques `TO forge_expiry` : sur `conversations`, `FOR SELECT USING (true)` et `FOR DELETE USING (true)`, droits `SELECT (id, organization_id, user_id, last_message_at)` et `DELETE` ; sur `memberships`, `FOR SELECT USING (true)`, droit `SELECT (organization_id, user_id)`. Jamais `title`, `title_key` ni une table de contenu : la cascade ne demande rien au rôle.
  - `forge_dispatcher`, `forge_spending`, `forge_self_reader` : rien de nouveau.
- **Listes fermées** : `PastAnswer.status` (`shown`, `hidden`, `stopped`, `none`) ; `AgentRef.kind` (`assistant`, `rag`, `analyst`, `configured`, les quatre valeurs de `conversations.agent_name` pour une conversation : les workflows et les propositions n'en créent pas) ; `continuation.reason` (`model_unavailable`, `agent_unavailable`) ; code SSE `conversation_deleted` ; détail `reason` d'`agent.run`. CHECK de `title` (1 à 100) et de la paire `title`/`title_key`. `audit_events` : aucune action ni cible nouvelle.
- **Statuts** : aucun statut nouveau en base. Une conversation est visible, expirée (cachée, puis supprimée) ou supprimée (absente) ; un échange est écarté ou non, sans retour. Les statuts d'`analyses` et de `tool_confirmations` ne changent pas : leurs lignes disparaissent avec la conversation.
- **Permissions** : `conversations:manage_own` pour les quatre rôles ; P3 ajoute `agents:use` ou `configured_agents:use` selon le type. Inventaires changés en conséquence, et seulement eux : `test_permission_matrix.py`, `test_route_protection.py`, `evaluations/test_surface.py`, `test_db_roles.py`, `tests/route_requests.py`, `test_no_route_writes_the_catalog`, liste blanche des fonctions `SECURITY DEFINER`.
- **Migration** : `0021_conversation_history` (après `0020_tool_servers`).

## Données et persistance

| Objet | Contenu | Jamais |
|---|---|---|
| `conversations.title`, `title_key` | titre automatique ou choisi, et sa forme normalisée | — (texte de la personne, lisible par elle seule) |
| `conversations.last_message_at` | date du dernier message envoyé | — |
| `conversation_messages.discarded` | échange écarté après un arrêt | — |
| `checkpoint*.conversation_id` | conversation de la clé, générée | — |
| Rien d'autre | ni étapes, ni blocs, ni résultat de vérification de droits | réponse masquée gardée ailleurs, nom de base, contenu dans un journal |

Les blocs (027) et les sources montrées sont recalculés à chaque ouverture, jamais enregistrés.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0021_conversation_history.py`, `app/db/tables.py` | créer, modifier | P1, P11 |
| `app/core/config.py`, `.env.example` | modifier | P11 |
| `app/core/authz.py`, `schemas/common.py` | modifier | `conversations:manage_own` |
| `app/core/llm/closed.py` | créer | `ClosedModel` |
| `app/agents/registry.py` | modifier | `reader()` |
| `app/schemas/conversations.py`, `schemas/agents.py`, `schemas/analyses.py`, `schemas/audit.py` | créer, modifier | contrat |
| `app/services/conversation_titles.py` | créer | P2 |
| `app/services/conversations.py` | modifier | P3, P4, P5, P9, P10, P11 (départ) |
| `app/services/conversation_reading.py` | créer | P5 (pages, tours de l'assistant), P7 |
| `app/services/answer_access.py` | créer | P6 |
| `app/services/analyses.py`, `api/analysis_runs.py` | modifier | P5, P8, P10 |
| `app/services/memberships.py` | modifier | P11 |
| `app/services/model_gateway.py` | modifier | `reason` |
| `app/api/routes/conversations.py`, `api/routes/agents.py`, `app/main.py` | modifier | routes, P8, P9, P10 |
| `app/ingestion/conversation_expiry.py`, `ingestion/worker.py` | créer, modifier | P11 |
| `backend/tests/run_parts.py` | modifier | fichiers (S) |
| `frontend/src/lib/{api,errors,sse}.ts`, `features/audit/auditFormat.ts` | modifier | contrat |
| `frontend/src/features/history/*`, `features/layout/useAppMenu.ts`, `App.tsx` ou `AppFrame.tsx` | créer, modifier | P13 |
| `frontend/src/features/chat/{ChatPanel,ConversationLayout,ConfiguredConversation,AnalystConversation,PastExchanges,ConversationResume,useConversationHistory,useChat,useAnalysis}.tsx/ts` | modifier, créer | P13 |
| `docs/architecture.md`, `docs/conventions.md`, `docs/adr/0002-…`, `docs/adr/0003-…`, `docs/adr/0005-…`, `docs/backend/base-de-donnees.md`, `docs/backend/regles.md`, `docs/frontend/bases-de-connaissances.md`, `docs/commandes.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | doc |

## Stratégie de test

Données fictives des exemples de la spec ; modèles factices, faux Drive (`drive_world`), faux serveur MCP de la 024, horloge factice. Une « lecture sans filtre » se fait par la connexion du propriétaire des tables, `FORCE` levé dans une transaction annulée (aide de `tests/db/`), sur la base de test seulement.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `tests/api/test_conversation_history.py::test_four_entries_sorted_titled` (aucun appel au modèle, ni texte, ni base, ni modèle dans la réponse) ; `tests/test_conversation_titles.py` | API, unit |
| AC-2 | `test_conversation_history.py::test_pages_of_fifty`, `::test_filter_titles_only_accents` ; mot cherché absent des journaux : `tests/api/test_conversation_logs.py` (S) ; `HistoryPanel.test.tsx` « afficher plus, filtrer » | API, UI |
| AC-3 | `test_conversation_history.py::test_rename_rules` ; `tests/api/test_conversation_continue.py::test_title_never_reaches_the_model` ; `HistoryPanel.test.tsx` « titre piégé en texte » | API, UI |
| AC-4 | `tests/services/test_assistant_turns.py` ; `tests/api/test_conversation_reading.py::test_assistant_without_tools_or_partial_text` (S : phrases témoins des paramètres et réponses d'outil absentes), `::test_pages_of_twenty` | unit, API |
| AC-5 | `tests/api/test_discarded_exchanges.py` (marque par le serveur et par l'interface ; ni montré, ni donné au modèle) | API |
| AC-6 | `tests/services/test_answer_access.py` (S, chaque cause) ; `test_conversation_reading.py::test_hidden_answer_sends_nothing` (S) | service, API |
| AC-7 | `test_answer_access.py::test_drive_refused_failed_or_late`, `::test_twenty_checks_at_most` (S) | service |
| AC-8 | `test_answer_access.py::test_analysis_unread_document_hides` (S) | service |
| AC-9 | `test_conversation_reading.py::test_blocks_and_sources_recomputed` (Carole, Dave sans nom de base, aucun bloc enregistré) ; `PastExchanges.test.tsx` | API, UI |
| AC-10 | `test_conversation_continue.py::test_model_unavailable_three_causes` ; `ConversationResume.test.tsx` « nouvelle conversation vide » | API, UI |
| AC-11 | `test_conversation_history.py::test_configured_agent_renamed_unshared_deleted` ; `test_conversation_continue.py::test_agent_unavailable_refused` | API |
| AC-12 | `test_conversation_continue.py::test_hidden_answer_not_given_to_the_model` | API |
| AC-13 | `tests/api/test_conversation_rights.py::test_guest_sees_configured_only` (S), `::test_guest_deletes_all` (S) | API |
| AC-14 | `tests/api/test_conversation_deletion.py` (S : lecture sans filtre de toutes les tables, plan et confirmation 024 refusés, usage et dépense gardés, Globex intact) | API, DB |
| AC-15 | `tests/api/test_deletion_during_run.py` (S : assistant lent, `rag`, préparation et analyse ; rien en base, dépense comptée, `agent.run` `stopped`, autre onglet 404) | API |
| AC-16 | `tests/ingestion/test_conversation_expiry.py` (S) ; `tests/db/test_conversation_functions.py` (S) ; `tests/db/test_migrations.py::test_0021_legacy_dates_and_downgrade` | worker, DB |
| AC-17 | `tests/api/test_departure_conversations.py` (S) ; `tests/db/test_conversation_functions.py` (S) | API, DB |
| AC-18 | `test_conversation_rights.py` (S : chaque action par Alice, Dave, Gina ; rien modifié ; Carole dans Globex ; vues d'administration, d'audit et de dépense) ; `tests/db/test_isolation.py` ; `test_db_roles.py` | API, DB |
| AC-19 | `test_conversation_logs.py` (S : chaque action réussie ou en échec, DEBUG compris ; aucun audit) | API |
| AC-20 | `HistoryPanel.test.tsx`, `PastExchanges.test.tsx` (clavier, annonces) ; parcours au navigateur, 1 280 et 360 px, clavier seul | UI |

Gardes vues rouges (sécurité seulement) : clé étrangère du checkpointer retirée (AC-15 et AC-14 rouges) ; politique de `conversations` réduite à l'organisation (Alice supprime la conversation de Carole) ; un seul document vérifié au lieu de tous (AC-8) ; réponse Drive incertaine comptée lisible (AC-7) ; `ToolMessage` gardé dans les tours de l'assistant (AC-4) ; `app_delete_member_conversations` sans la condition « n'est plus membre » ; titre ajouté au journal d'une erreur (AC-19).

## Dépendances nouvelles

**Aucune.** `unicodedata` (bibliothèque standard) pour les titres ; ni extension Postgres (`unaccent` écartée, ADR-0021), ni paquet.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Écriture après suppression (spec, Risques) | Clé étrangère de la mémoire de l'assistant, cascades existantes ailleurs ; AC-15 pour chaque agent ; garde vue rouge |
| `ClosedModel` refusé par `create_deep_agent`, ou `aget_state` qui exige un vrai modèle | T008 le prouve en premier ; repli : graphe construit par le registre avec le modèle de la conversation et un compte fermé, jamais appelé |
| Migration lourde : réécriture des trois tables du checkpointer | Tailles locales faibles ; orphelins supprimés d'abord ; descente testée |
| Titres d'avant la 014 calculés à la première liste : lenteur une fois, si beaucoup de conversations de l'assistant | Une seule fois par conversation ; mesuré dans le parcours au navigateur |
| Masquages à tort (Google lent, 20 fichiers par page) | Le doute exclut (constitution XI) ; la réponse revient à l'ouverture suivante ; message unique |
| Graphique d'un ancien résultat coupé : la 027 retirait le dernier tableau | `truncated` n'est pas gardé : la relecture vérifie quand même chaque nombre dans ses sources ; un tableau coupé peut donner un graphique plus court |
| Fenêtre d'un arrêt simultané à la fin d'un flux du `rag` (P9) | Marque par le serveur et par l'interface ; l'échange restant est vérifié et complet |
| Une analyse supprimée libère sa place « une à la fois » avant de s'arrêter | Elle s'arrête au prochain appel (`keep_running`) ; sa dépense reste réservée jusque-là |
| Worker arrêté : rien n'expire en base | FR-23 cache quand même ; `docs/commandes.md` le dit (H5) |

## Questions

Aucune : les décisions de la spec (Q1 à Q18) suffisent. Écarts de la spec corrigés avec ce plan :

- **H3 fausse** : un échange écarté n'était reconnaissable que par l'onglet qui l'avait arrêté. Le plan le marque en base (P9) ; la spec le dit (H3, Risques, tableau des autres specs).
- **H6 en partie fausse** : `rag`, agents configurés et Analyste ont une date fiable ; l'assistant n'en a pas, et sa conservation part donc de la mise en service (P1). La spec le dit (H6).
- **H1, H2, H4, H5 vérifiées** (P1, P5, P6, P11).
- FR-4 : le filtre passe par le corps d'une requête `POST`, pour ne jamais être dans une adresse ni le journal des requêtes (P4).

## ADR créés

- [ADR-0021](../../docs/adr/0021-historique-suppression-reelle-et-expiration.md) : suppression réelle par cascade, mémoire de l'assistant rattachée à sa conversation par une clé étrangère, deux fonctions de `forge_expiry` (expiration, départ), relecture par `ClosedModel`, échanges écartés marqués ; amende l'ADR-0003 (liste fermée) et l'ADR-0005 (décision 5).
