# Plan technique : spec 017 — Fichiers joints à une discussion, privés, supprimés avec elle, cités comme les autres documents

> Écrit le 2026-12-26 par l'agent, recommandations acceptées d'avance par l'utilisateur. ADR : [ADR-0022](../../docs/adr/0022-fichiers-joints-documents-de-conversation.md). Part de la 014 terminée (branche `feat/014-historique-des-conversations`, migration 0021, ADR-0021) ; branche `feat/017-fichiers-joints`, migration `0022`.

## Résumé de l'approche

Un fichier joint est une ligne de `documents` rattachée à une **conversation** au lieu d'une base : la chaîne de la 004 (contrôles du dépôt, processus de lecture isolé, découpage, vecteurs locaux, termes de recherche, balayage des orphelins) le traite sans code nouveau. Le RLS de `forge_app` sur `documents` et `chunks` ajoute « et, pour un fichier joint, la personne courante » ; la clé vers `conversations` en cascade le supprime avec sa conversation, quelle qu'en soit la cause (014). La recherche de `rag` et des agents configurés prend, dans la même requête et le même classement, les bases lisibles et les fichiers prêts de la conversation. Le plafond de l'organisation se calcule par une fonction de `forge_expiry` ; les conversations sans question partent par la fonction d'expiration de la 014, redéfinie. Aucune dépendance nouvelle.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 017, décisions Q1 à Q16 ; H3 et H4 précisées, FR-4 et FR-22 corrigées avec ce plan |
| II. TDD | ✅ | Un test par AC ; tests de sécurité complets, gardes vues rouges |
| III. Pas de vrai LLM en test | ✅ | Modèles factices, lecteur et vecteurs factices, faux serveur MCP (024), horloge factice ; aucun test `live` |
| IV. Agents déterministes | ✅ | Aucun agent, outil ni consigne nouveaux ; la recherche reste une étape du système |
| V. Un seul chemin vers le modèle | ✅ | Inchangé : `decide()` et `get_chat_model` ; un dépôt n'appelle aucun modèle |
| VI. Contrat API | ✅ | `schemas/attachments.py`, `schemas/search.py`, `schemas/agents.py`, `api.ts`, `sse.ts`, `errors.ts` dans la même tâche |
| VII. Simplicité | ✅ | Tables de la 004 réutilisées (ADR-0022) ; aucune dépendance ; corps brut comme le dépôt de la 004 |
| VIII. Observabilité | ✅ | Journal technique : identifiants, codes, tailles, durées ; aucune entrée d'audit pour un fichier joint |
| IX. Sécurité | ✅ | Contrôles du dépôt de la 004, limites plus basses, lecture isolée sans réseau ; original toujours téléchargé comme fichier |
| X. Isolation | ✅ | RLS « organisation et personne » sur les lignes de fichier joint ; tests de fuite sur chaque colonne nouvelle |
| XI. Aucune élévation | ✅ | Filtre de la conversation et de la personne dans la requête de recherche ; droits relus à chaque action ; Invité sans dépôt |
| XII. Documents = données | ✅ | Passages et nom d'un fichier délimités comme ceux d'un document ; aucune image distante |

## Choix

### P1. Les données (ADR-0022, points 1 et 2)

- `documents` (0022) :
  - `knowledge_base_id` devient `NULL`-able ; `conversation_id uuid NULL`, `attachment_level text NULL`.
  - CHECK `ck_documents_base_or_conversation` : `(knowledge_base_id IS NULL) <> (conversation_id IS NULL)` ; CHECK `ck_documents_attachment` : `(conversation_id IS NULL) = (attachment_level IS NULL)`, `attachment_level IN ('standard', 'confidential')`, et un fichier joint a `uploaded_by` et pas de `drive_item_id`.
  - Clé `fk_documents_conversations (organization_id, uploaded_by, conversation_id) REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE`.
  - `uq_documents_attachment (organization_id, uploaded_by, conversation_id, id)` (cible de la clé des passages) ; index uniques partiels `uq_documents_conversation_name_key (conversation_id, name_key)` et `uq_documents_conversation_sha256 (conversation_id, sha256)` `WHERE conversation_id IS NOT NULL` ; index `ix_documents_attachments (organization_id, uploaded_by) WHERE conversation_id IS NOT NULL` (volume personnel).
- `chunks` : `knowledge_base_id` `NULL`-able ; `conversation_id uuid NULL`, `user_id uuid NULL` ; CHECK `(knowledge_base_id IS NULL) <> (conversation_id IS NULL)` et `(conversation_id IS NULL) = (user_id IS NULL)` ; clé `fk_chunks_attachments (organization_id, user_id, conversation_id, document_id) REFERENCES documents (organization_id, uploaded_by, conversation_id, id) ON DELETE CASCADE` ; index `ix_chunks_conversation (organization_id, conversation_id) WHERE conversation_id IS NOT NULL`.
- Politique `app_org_isolation` de `forge_app` (`ALTER POLICY`, `USING` et `WITH CHECK`) :
  - `documents` : `organization_id = app_current_org() AND (conversation_id IS NULL OR uploaded_by = app_current_user())` ;
  - `chunks` : `organization_id = app_current_org() AND (conversation_id IS NULL OR user_id = app_current_user())`.
- `conversations.unasked_until timestamptz NULL` (P9) ; `forge_app` reçoit `UPDATE (unasked_until)`.
- `ingestion_jobs.for_attachment boolean NOT NULL DEFAULT false` (P6).
- Descente : fichiers joints supprimés (`FORCE` levé le temps du `DELETE`, méthode de 0004), colonnes, contraintes et politiques d'avant rétablies, fonctions d'avant réinstallées.

### P2. Limites et réglages

`Settings` (variables commentées dans `.env.example`, Q7) : `attachment_max_file_bytes` (20 Mo), `attachment_max_per_conversation` (10), `attachment_personal_quota_bytes` (1 Gio), `attachment_read_max_pages` (200), `attachment_read_timeout_seconds` (600). Un validateur refuse une valeur au-dessus de la limite correspondante de la 004 (`upload_max_file_bytes`, `read_max_pages`, `read_timeout_seconds`) ou de `organization_storage_quota_bytes`, sans afficher la valeur. Aucun écran ne les change.

### P3. Permission

`attachments:add` dans `OrganizationPermission` : Propriétaire, Admin, Membre ; pas Invité (Q2). Lister, ouvrir, télécharger et supprimer un fichier joint relèvent de `conversations:manage_own` (014, quatre rôles) **et** de la règle `conversations.visible` (014, P3) : l'auteur passé Invité garde ses fichiers dans les conversations qu'il voit encore (FR-26). Joindre exige aussi la permission de l'agent (`agents:use` pour `rag`, `agent:run` pour un agent configuré). Un refus de permission est journalisé par `require()`, comme aujourd'hui, avant toute lecture des en-têtes : jamais un nom de fichier.

### P4. Déposer un fichier (FR-1 à FR-9, FR-19)

Trois routes, un seul service `app/services/attachments.py`, dans l'ordre du dépôt de la 004 (un fichier par requête, corps brut, `X-File-Name`) :

1. **Porte** : `attachments:add` puis l'agent. Seules les routes de `rag` et des agents configurés existent (FR-1) : l'assistant, l'Analyste, les workflows et la recherche n'en ont pas, et une conversation d'un autre agent répond 404 `conversation_not_found` (son `agent_name` n'est ni `rag` ni `configured`).
2. **En-têtes** (avant le corps) : `read_upload_headers` de la 004, paramétrée par la taille maximale (`attachment_max_file_bytes` : 413 `file_too_large`) et sans `X-Upload-Batch-Size` ; `X-Attachment-Level` (`standard` ou `confidential`, absent ou autre : 422 `attachment_level_required`, Q5). Un nom refusé pour raison de sécurité : 422 `invalid_file_name`, **sans** entrée d'audit (FR-27).
3. **Conversation et modèle**, avant de recevoir le corps :
   - **existante** (`POST /api/conversations/{id}/attachments`) : `conversations.visible` (014) et `agent_name` `rag` ou `configured`, sinon 404 ; `continuation` de la 014 (P7) : modèle retiré ou non permis, agent supprimé ou plus partagé → 409 `conversation_closed` (FR-5, AC-3) ; nombre de fichiers (10 : 409 `too_many_attachments`) ; `decide(conversation_model_id, confidential = bases lisibles confidentielles OU fichiers joints existants confidentiels OU fichier déposé confidentiel)` : refus → 409 `conversation_model_not_confidential`, le message de la 004, aucun autre modèle (FR-19) ;
   - **nouvelle avec `rag`** (`POST /api/agents/rag/attachments?knowledge_base_ids=…&model_id=…`) : 0 à 10 bases distinctes, chacune lisible (`require_readable`, comme au premier message), puis `decide(requested_model_id, confidential = bases OU fichier)` ;
   - **nouvelle avec un agent configuré** (`POST /api/configured-agents/{agent_id}/attachments?model_id=…`) : `require_agent("agent:run")`, bases de l'agent lisibles (`_scope_refusal` de la 009 : aucune lisible n'est plus un refus, puisque le fichier suffit), `decide(…, agent_default_model_id, confidential)`.
   Un refus de modèle est journalisé comme aujourd'hui (`agent.run` refusé, sans nom de fichier). Puis la connexion est relâchée.
4. **Corps** : `receive_body` (staging, SHA-256) puis `check_content` (vrai type, texte valide) ; un refus supprime le fichier de staging, sans entrée d'audit.
5. **Une transaction** : droits relus (permission, conversation visible, agent, bases lisibles), organisation verrouillée `FOR NO KEY UPDATE` (comme la 004 : les dépôts d'une organisation passent un par un, bases comprises), puis dans cet ordre :
   - nombre de fichiers de la conversation (409 `too_many_attachments`) ;
   - **volume personnel** : somme des `size_bytes` des fichiers joints de la personne dans l'organisation (visible par son RLS) + taille > `attachment_personal_quota_bytes` → 409 `attachment_quota_full`, avec `used_bytes` et `limit_bytes` (les siens seulement) ;
   - **plafond de l'organisation** : `documents.used_storage` (P7) → 409 `storage_full`, le message de la 004 ;
   - doublon dans la conversation : même `name_key` → 409 `duplicate_name`, même SHA-256 → 409 `duplicate_content` avec le fichier existant (FR-8) ; jamais comparé ailleurs (les index uniques sont par conversation) ;
   - nouvelle conversation : `conversations.create` (014) avec agent, bases, modèle, `configured_agent_id`, `title = NULL`, `last_message_at = now`, **sans** `_open_account` ni appel au modèle (FR-3, Q8) ;
   - `unasked_until` : `now + 24 h` pour une nouvelle conversation, et repoussé à `now + 24 h` pour une existante dont `unasked_until` n'est pas `NULL` (P9) ;
   - `documents` (`conversation_id`, `attachment_level`, `uploaded_by`, `status = 'pending'`) et `ingestion_jobs` (`for_attachment = true`) ; **aucune** entrée d'audit ;
   - original déplacé dans `ORIGINALS_DIR/<organisation>/<document>` avant le commit, supprimé si le commit échoue (méthode de la 004).
6. Réponse 201 `AttachmentAdded` sans attendre la lecture.

Le choix des modèles d'une nouvelle conversation tient compte du niveau du fichier (FR-19, AC-6) : `GET /api/agents/rag/models` et `GET /api/configured-agents/{id}/models` acceptent `confidential_attachment=true` (seuls les modèles permis pour le confidentiel), et `knowledge_base_ids` vide pour `rag`.

### P5. Lister, télécharger, supprimer

- `GET /api/conversations/{id}/attachments` : la conversation `visible` de la personne ; ses fichiers (nom, taille, niveau, état, raison d'erreur, date), les plus anciens d'abord, et le volume personnel (`used_bytes`, `limit_bytes`). L'interface relit toutes les 3 secondes tant qu'un fichier est `pending` ou `processing` (FR-12).
- `GET /api/conversations/{id}/attachments/{attachment_id}/original` : `original_response` de la 004 (toujours `attachment`, `application/octet-stream`, `nosniff`, CSP sandbox, `no-store`), connexion relâchée avant l'envoi ; original détruit (contenu dangereux) ou absent : 404 `attachment_not_found` (FR-18, Q15).
- `DELETE /api/conversations/{id}/attachments/{attachment_id}` → 204 : `DELETE` filtré sur l'organisation, la personne, la conversation et l'identifiant (RLS dessous) ; passages et travail par cascade ; commit, puis `storage.delete_originals` (un fichier retenu est laissé au balayage, FR-22). Un fichier en lecture : le worker trouve le document supprimé au renouvellement du bail et abandonne sans rien écrire (comportement de la 004, AC-12).
- Fichier d'une autre personne, d'une autre conversation ou d'une autre organisation : 404 `attachment_not_found`, pour chaque action (FR-24).

### P6. Lire (FR-10, FR-11)

- `app_claim_ingestion_job` redéfinie, même signature et même propriétaire (`forge_dispatcher`) : `ORDER BY CASE WHEN f.kind = 'context' THEN 2 WHEN f.for_attachment THEN 0 ELSE 1 END, f.created_at, f.id`.
- `jobs.start` rend `attachment: bool` (le document a une conversation). Le worker choisit alors les limites : `ReadLimits.max_pages = attachment_read_max_pages`, délai `attachment_read_timeout_seconds` ; les autres limites (décompression, entrées d'archive) restent celles de la 004.
- `jobs.write_result` recopie dans chaque passage `knowledge_base_id`, `conversation_id` et `user_id` du document verrouillé (`_LockedDocument` les lit).
- `jobs.fail` : pour un fichier joint, **aucune** entrée `document.rejected_dangerous` (FR-27) ; l'original est détruit comme aujourd'hui. Journal technique `forge.ingestion` inchangé (identifiants, codes, durées).
- Rafraîchissement de contexte (011) et termes de recherche (007) : inchangés, ils traitent aussi les fichiers joints, gratuitement et en local.

### P7. Le plafond de l'organisation (ADR-0022, point 5)

`documents.used_storage(db, organization_id)` = somme des originaux des **bases** (`conversation_id IS NULL`, `drive_item_id IS NULL`, lisibles par `forge_app`) + `app_organization_attachment_bytes()`. Le dépôt dans une base et celui d'un fichier joint l'utilisent tous les deux. La vue d'administration des bases ne change pas : elle somme par base, donc sans fichier joint (Q12).

### P8. Chercher et citer (FR-13 à FR-18)

- **Recherche** (`services/search.py`) : `_Scope` gagne `conversation_id: UUID | None`. L'ensemble admissible (`_citable_chunks`) devient `(knowledge_base_id IN bases demandées AND IN bases dont la personne est membre) OR (conversation_id = :conversation AND user_id = :personne)`, documents `indexed`, filtre de Drive inchangé (un fichier joint n'a pas de fichier Drive). Les jointures `chunks`–`documents` se font sur `(organization_id, id)` au lieu de `knowledge_base_id` (une base vide n'est égale à rien). Un seul classement, une seule fusion, aucune place réservée (Q6). `search`, `drive_candidates` et `still_citable` prennent `conversation_id` ; `passages_by_id`, `list_documents`, `read_document`, `files_to_list`, `files_of` et la recherche directe n'en ont pas : ils ne voient jamais un fichier joint (FR-15).
- `Passage.knowledge_base_id: UUID | None`, `Passage.attachment: bool`.
- **Le flux de `rag` et des agents configurés** (`routes/agents.py`) :
  - `_conversation_scope` et `_prepare_configured` : une conversation qui a au moins un fichier joint (quel que soit son état) n'est plus refusée faute de base lisible (004, FR-46 amendée) ; sans base ni fichier : refus d'aujourd'hui ;
  - confidentialité de la conversation (FR-19) : bases lisibles confidentielles **ou** un fichier joint confidentiel, lu dans la même transaction que les bases ;
  - `RagRun` gagne `conversation_id` (fichiers de la conversation) et `attachments_not_ready` (nombre de fichiers `pending` ou `processing` à la préparation) ; une nouvelle conversation ne peut pas avoir de fichier ;
  - `_rag_context.find` : `drive_access.passages_in(…, conversation_id=…)` ; `_bases_for_model` devient `_scope_for_model` : si le modèle n'est plus permis pour le confidentiel, bases **et** fichiers confidentiels sont retirés de la recherche (008, FR-9) ; si ni base ni fichier ne restent, `[]` (réponse de la 004, FR-48, sans appel) ; la seconde recherche de la 008 passe par la même fonction ;
  - `citable` : `still_citable(…, conversation_id=…)` ;
  - événement `notice` `{"code": "attachments_not_ready", "count": n}` après `metadata` et avant la première étape, quand `n > 0` (FR-13) : il ne dépend que des états ;
  - `_rag_usage` : `passage_document_ids` ne garde que les passages des bases ; `passages` et `origins` comptent tous les passages (FR-27).
- **Mémoire et citations** : la référence d'une citation d'un fichier joint a `knowledge_base_id: null` (le CHECK de 0005 ne regarde que les clés). `conversations.open_citation` : base vide → `_attachment_passage_now` (le passage, dans un document `indexed` de **cette** conversation, de cette personne) ; sinon `document_deleted` sans texte (FR-18). La source rendue a `knowledge_base_id: null`, `knowledge_base_name: null`, `attachment: true` : l'interface écrit « Fichier joint » (FR-17).
- **Relecture et suite (014)** : `answer_access` vérifie une référence de fichier joint par la même règle, en SQL, dans la requête de la page ; un fichier supprimé masque la réponse (FR-20, AC-13) et la retire de l'historique donné au modèle, par le mécanisme de la 014.
- **Première question** : `conversations.append_exchange` efface `unasked_until` et écrit `title = make_title(question)` si le titre est vide (014, P2), dans la transaction de l'échange.

### P9. Supprimer avec la conversation (FR-4, FR-21, FR-22)

- `DELETE` d'une conversation et « Tout supprimer » (014) : la cascade supprime fichiers, passages et travaux ; le service lit d'abord les identifiants des fichiers joints concernés (RLS de la personne), puis, après le commit, efface leurs originaux.
- Expiration et départ (014) : la cascade supprime les lignes ; les originaux restent au balayage des orphelins (lignes absentes, plus d'une heure, passage toutes les dix minutes).
- **Conversations sans question** : `app_expire_conversations(p_cutoff, p_now, p_limit)` (redéfinie, ADR-0022) supprime aussi `WHERE unasked_until <= p_now`, condition relue sur la ligne verrouillée. `conversation_expiry.py` (014) lui passe `now`. Délai : au plus une heure après l'échéance, tant que le worker tourne (H2).
- Supprimer une base, un document ou un agent ne touche aucun fichier joint (FR-23) : la base d'un fichier joint est vide, et la conversation reste (014, FR-26).

### P10. Journaux

- Aucune entrée d'audit d'organisation pour un dépôt, un refus de contrôle, un contenu dangereux, une suppression, une expiration de fichier joint (FR-27). Les refus de permission (`require`) et de modèle (`agent.run` refusé) restent journalisés comme aujourd'hui, sans nom de fichier.
- Journal technique : `forge.attachments` (`attachment_added`, `attachment_refused` avec le code, `attachment_deleted`, `original_delete_locked`) : identifiants, codes, tailles, durées. Jamais un nom de fichier, un passage, une question, une réponse ; les 422 ne rendent jamais la valeur reçue.

### P11. L'interface

- **Panneau « Fichiers joints »** (`features/chat/Attachments.tsx`, `useAttachments.ts`) dans `ConversationLayout`, pour `rag` et les agents configurés, avec `attachments:add` pour joindre : bouton « Joindre un fichier » (sélecteur de fichiers, plusieurs) et dépôt par glisser dans la conversation ; pour chaque fichier, avant l'envoi, le choix « Standard » ou « Confidentiel » (groupe de boutons radio, aucun choisi, phrase de FR-9), envoi un par un ; liste : nom (texte), taille, niveau, état (« En attente », « En cours », « Prêt », « Erreur : `raison` » de `documentErrorLabel`), « Supprimer » avec la confirmation de FR-20 (bouton par défaut : « Annuler ») ; volume personnel et limite. Annonces `role="status"` : changement d'état, refus, fin d'une suppression.
- **Nouvelle conversation** (`ChatPanel`, `ConfiguredConversation`) : avec un fichier choisi, `rag` accepte zéro base ; les modèles proposés tiennent compte du niveau du fichier ; le premier dépôt crée la conversation (`thread_id` reçu) ; un refus « modèle non permis pour le confidentiel » propose « Nouvelle conversation ».
- **Message** : `notice` `attachments_not_ready` → « 1 fichier joint n'est pas encore prêt : il n'a pas été lu pour cette question. » (pluriel accordé).
- **Sources** (`Sources.tsx`, `Passage.tsx`, `groupSources.ts`) : « Fichier joint » à la place du nom de la base ; « Télécharger l'original » vers la route du fichier joint.
- **Conversation rouverte** (014) : le panneau se charge avec la conversation ; conversation close : liste et suppression gardées, dépôt fermé.
- Tout en texte React ; aucun mot technique (« prêt », « source »).

## Conception de l'agent

N/A : aucun agent, outil, sous-agent ni consigne nouveaux ; `RAG_PROMPT_VERSION` inchangée. La recherche liée par la route au contexte de `rag` (`RagContext.search`, `still_citable`) porte aussi sur les fichiers joints prêts de la conversation (P8) ; le graphe de la 008 ne change pas. Les passages d'un fichier joint entrent dans la zone délimitée des documents comme les autres (004, FR-57).

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| POST | `/api/conversations/{conversation_id}/attachments` | corps brut ; `X-File-Name`, `X-Attachment-Level`, `Content-Length` | 201 `AttachmentAdded` | 403, 404 `conversation_not_found`, 409 `conversation_closed`, `too_many_attachments`, `attachment_quota_full`, `storage_full`, `duplicate_name`, `duplicate_content`, `conversation_model_not_confidential`, 411, 413 `file_too_large`, 415, 422 `invalid_file_name`, `file_type_mismatch`, `invalid_text_file`, `attachment_level_required` |
| POST | `/api/agents/rag/attachments?knowledge_base_ids=&model_id=` | idem | 201 `AttachmentAdded` | idem, et les refus du premier message (bases, modèle) |
| POST | `/api/configured-agents/{agent_id}/attachments?model_id=` | idem | 201 `AttachmentAdded` | idem, 404 `agent_not_found` |
| GET | `/api/conversations/{conversation_id}/attachments` | — | `AttachmentList` | 404 |
| GET | `/api/conversations/{conversation_id}/attachments/{attachment_id}/original` | — | fichier (`attachment`) | 404 `attachment_not_found` |
| DELETE | `/api/conversations/{conversation_id}/attachments/{attachment_id}` | — | 204 | 404 `attachment_not_found` |
| GET | `/api/agents/rag/models`, `/api/configured-agents/{agent_id}/models` | `confidential_attachment=true` (nouveau) ; `knowledge_base_ids` vide accepté pour `rag` | inchangé | inchangé |
| POST | `/api/agents/rag/stream`, `/api/configured-agents/{agent_id}/stream` | inchangé | SSE : `notice` `attachments_not_ready` | conversation sans base mais avec fichier acceptée |
| GET | `/api/conversations/{id}/messages/{mid}/citations/{n}` | inchangé | `CitationView` : source de fichier joint | 404 comme aujourd'hui |

- `Attachment` : `id`, `name`, `media_type`, `size_bytes`, `level: "standard" | "confidential"`, `status: DocumentStatus` (`pending`, `processing`, `indexed`, `error`), `error_reason: DocumentErrorReason | None`, `page_count`, `created_at`.
- `AttachmentList` : `attachments: list[Attachment]`, `volume: AttachmentVolume` (`used_bytes`, `limit_bytes`).
- `AttachmentAdded` : `conversation: {id, model: ModelRef}`, `attachment: Attachment`.
- Erreur `attachment_quota_full` : `used_bytes`, `limit_bytes` ; `duplicate_name` et `duplicate_content` : `existing_document` (le fichier de la conversation, FR-8), avec un message qui ne parle ni de base ni d'une autre conversation.
- `CitedSource` / `Citation` : `knowledge_base_id: UUID | None`, `attachment: bool` (faux par défaut). Un validateur : `attachment` vrai ⇔ `knowledge_base_id` vide, et alors `knowledge_base_name` vide.
- SSE `notice` : code `attachments_not_ready`, `count: int`.
- Permission `attachments:add` dans `OrganizationPermission` et `lib/api.ts`.

## Applicabilité vérifiée

- **Rôles Postgres** (vérifié dans 0002, 0004 à 0006, 0008, 0009, 0012, 0013 et les plans 014, 023, 024) :
  - `forge_app` :
    - `documents` : a `SELECT, INSERT, DELETE` ; rien de nouveau. La politique modifiée (P1) vaut pour toutes les commandes : un fichier joint ne s'insère qu'au nom de la personne courante, ne se lit et ne se supprime que par elle. Le dépôt dans une base (`uploaded_by` = la personne, `conversation_id` vide) passe la même politique qu'avant.
    - `chunks` : a `SELECT` ; rien de nouveau ; politique modifiée (P1).
    - `ingestion_jobs` : a `INSERT` (politique `kind = 'content'`, 0009) ; la colonne `for_attachment` est couverte par le droit de table.
    - `conversations` : reçoit `UPDATE (unasked_until)` ; a déjà `INSERT`, `DELETE`, `UPDATE (title, title_key, last_message_at)` (014).
    - `EXECUTE` sur `app_organization_attachment_bytes()`.
    - Cascades `conversations` → `documents` → `chunks`, `ingestion_jobs` : exécutées avec les droits du propriétaire, sans droit demandé à `forge_app` (C2 de l'ADR-0021).
  - `forge_worker` : politiques d'organisation inchangées sur `documents` (`SELECT, UPDATE, INSERT, DELETE`) et `chunks` (`SELECT, INSERT, DELETE`, `UPDATE (embedding, search_vector)`) : il lit le fichier joint et écrit ses passages (avec `conversation_id` et `user_id`) sous l'organisation du travail (FR-25) ; `EXECUTE` sur `app_claim_ingestion_job` et sur `app_expire_conversations` (nouvelle signature).
  - `forge_dispatcher` : `SELECT, UPDATE` sur toute `ingestion_jobs` (0004) : lit `for_attachment` sans droit nouveau ; reste propriétaire de `app_claim_ingestion_job`.
  - `forge_expiry` : propriétaire de `app_expire_conversations(timestamptz, timestamptz, integer)` (redéfinie) et de `app_organization_attachment_bytes()` ; reçoit `SELECT (unasked_until)` sur `conversations`, et sur `documents` une politique `TO forge_expiry FOR SELECT USING (organization_id = app_current_org() AND conversation_id IS NOT NULL)` avec `SELECT (organization_id, conversation_id, size_bytes)` : jamais un nom, un SHA-256 ni un passage. Méthode de 0013 et 0021 (`SECURITY DEFINER`, `search_path` figé, `EXECUTE` révoqué de `PUBLIC` et accordé avant le changement de propriétaire, `CREATE` sur le schéma le temps du transfert).
  - `forge_spending`, `forge_self_reader` : rien de nouveau.
- **Listes fermées** : `attachment_level` (`standard`, `confidential`) ; statuts et raisons d'erreur de `documents` inchangés ; codes d'erreur nouveaux (`attachment_level_required`, `too_many_attachments`, `attachment_quota_full`, `conversation_closed`, `attachment_not_found`) ; code `notice` `attachments_not_ready` ; `IngestionEvent` inchangé ; `audit_events` : aucune action ni cible nouvelle. Fonctions `SECURITY DEFINER` : une de plus (`app_organization_attachment_bytes`), deux redéfinies (`app_claim_ingestion_job` même signature, `app_expire_conversations` nouvelle signature) ; liste blanche de `test_db_roles.py` mise à jour.
- **Statuts** : ceux de `documents` (`pending` → `processing` → `indexed` | `error`), sans retour en arrière ; un fichier joint supprimé disparaît. Conversation : `unasked_until` posé, repoussé, puis effacé une fois pour toutes.
- **Permissions** : `attachments:add` (Propriétaire, Admin, Membre) ; `conversations:manage_own` (014) pour lister, télécharger et supprimer ; `agents:use` ou `agent:run` pour joindre. Inventaires changés en conséquence, et seulement eux : `test_permission_matrix.py`, `test_route_protection.py`, `evaluations/test_surface.py`, `test_db_roles.py`, `tests/route_requests.py`.
- **Migration** : `0022_conversation_attachments` (après `0021_conversation_history`).

## Données et persistance

| Objet | Contenu | Jamais |
|---|---|---|
| `documents` (fichier joint) | conversation, auteur, niveau, nom (donnée non fiable), type, taille, SHA-256, état | visible par une autre personne ; dans une base |
| `chunks` (fichier joint) | passages, vecteurs, termes, conversation et auteur | lus hors de la conversation de leur auteur |
| `ingestion_jobs.for_attachment` | priorité de lecture | — |
| `conversations.unasked_until` | échéance d'une conversation sans question | — |
| Original | `ORIGINALS_DIR/<organisation>/<document>` | un nom choisi par la personne dans un chemin |
| Journal d'usage | nombre de passages (fichiers compris) | identifiant, nom ou nombre de fichiers joints |

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0022_conversation_attachments.py`, `app/db/tables.py` | créer, modifier | P1, P6, P7, P9 |
| `app/core/config.py`, `.env.example` | modifier | P2 |
| `app/core/authz.py`, `schemas/common.py` | modifier | P3 |
| `app/schemas/attachments.py`, `schemas/search.py`, `schemas/agents.py`, `schemas/errors.py` | créer, modifier | contrat |
| `app/services/attachments.py` | créer | P4, P5 |
| `app/services/documents.py` | modifier | en-têtes paramétrés, `used_storage` (P7) |
| `app/api/routes/attachments.py`, `routes/agents.py`, `routes/configured_agents.py`, `app/main.py` | créer, modifier | routes, P8 |
| `app/ingestion/jobs.py`, `ingestion/worker.py` | modifier | P6 |
| `app/services/search.py`, `services/drive_access.py` | modifier | P8 |
| `app/services/conversations.py`, `services/answer_access.py`, `services/shown_sources.py`, `agents/rag/citations.py` | modifier | P8, P9 |
| `app/services/model_gateway.py` | modifier | usage sans identifiant de fichier joint |
| `app/ingestion/conversation_expiry.py` | modifier | P9 |
| `backend/tests/run_parts.py` | modifier | fichiers (S) |
| `frontend/src/lib/{api,errors,sse}.ts` | modifier | contrat |
| `frontend/src/features/chat/{Attachments,AttachmentLevel,useAttachments}.tsx/ts` | créer | P11 |
| `frontend/src/features/chat/{ConversationLayout,ChatPanel,ConfiguredConversation,KnowledgeBasePicker,useChat,useUsableModels,Sources,Passage,groupSources,ConversationResume}.tsx/ts` | modifier | P11 |
| `docs/architecture.md`, `docs/conventions.md`, `docs/adr/0002-…`, `0003-…`, `0005-…`, `0021-…`, `docs/backend/base-de-donnees.md`, `docs/frontend/bases-de-connaissances.md`, `docs/commandes.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | doc (tâche T022) |

## Stratégie de test

Données fictives de la spec ; modèles, lecteur et vecteurs factices, faux serveur MCP (024), horloge factice. Une « lecture sans filtre » se fait par la connexion du propriétaire des tables, `FORCE` levé dans une transaction annulée (aide de `tests/db/`), sur la base de test seulement.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `tests/api/test_attachment_rights.py::test_who_and_where` (S : chaque agent, chaque rôle ; faux serveur MCP sans requête ; refus de Dave journalisé sans nom) | API |
| AC-2 | `tests/api/test_attachment_new_conversation.py::test_rag_without_base` (aucun modèle appelé, aucune réserve) ; `tests/ingestion/test_unasked_expiry.py` (S : 24 h sans question, question reçue gardée) | API, worker |
| AC-3 | `tests/api/test_attachment_upload.py::test_closed_conversation_refused` | API |
| AC-4 | `tests/api/test_attachment_checks.py` (S : programme renommé, binaire en texte, 21 Mo, onzième, volume, plafond ; rien sur le disque ni en base ; nom avec `../` et balise) ; `tests/ingestion/test_attachment_ingestion.py::test_reading_limits` (S : contenu dangereux, 201 pages, 10 minutes) | API, worker |
| AC-5 | `test_attachment_upload.py::test_duplicates_in_conversation_only` | API |
| AC-6 | `test_attachment_upload.py::test_level_and_confidential_model` ; `test_attachment_new_conversation.py::test_confidential_models_offered` | API |
| AC-7 | `test_attachment_ingestion.py::test_read_before_bases` (500 documents en attente ; aucun fournisseur appelé) ; `Attachments.test.tsx` « états jusqu'à prêt, volume » | worker, UI |
| AC-8 | `tests/api/test_rag_attachments.py::test_not_ready_notice`, `::test_nothing_searchable` | API |
| AC-9 | `test_rag_attachments.py::test_bases_and_file_cited` (`rag` et « Juridique » ; seconde recherche ; graphique) ; `tests/services/test_search_attachments.py` (S) ; `Sources.test.tsx` « Fichier joint » | API, service, UI |
| AC-10 | `tests/api/test_attachment_leaks.py` (S : autre conversation, Dave, recherche directe, Analyste, workflow, citation forgée) | API |
| AC-11 | `tests/api/test_attachment_injection.py` (S) | API |
| AC-12 | `tests/api/test_attachment_citations.py::test_open_and_download` ; `tests/api/test_attachment_deletion.py::test_delete_one_leaves_nothing` (S : lecture sans filtre, disque, volume) ; `test_attachment_ingestion.py::test_deleted_while_read` | API, worker |
| AC-13 | `test_attachment_citations.py::test_deleted_file_hides_answer` | API |
| AC-14 | `test_attachment_deletion.py::test_each_cause` (S : suppression, tout supprimer, expiration, départ ; original retenu puis balayé ; bases et agent supprimés : fichiers gardés) | API, worker |
| AC-15 | `test_attachment_rights.py::test_others_get_not_found` (S), `::test_admin_views_show_nothing` (S) ; `tests/db/test_isolation.py` ; `tests/db/test_attachment_functions.py` (S) ; `test_db_roles.py` | API, DB |
| AC-16 | `test_attachment_rights.py::test_guest_keeps_reading` (S) | API |
| AC-17 | `tests/api/test_attachment_logs.py` (S : chaque action, DEBUG compris ; aucun audit ; usage sans identifiant ni nombre) | API |
| AC-18 | `test_rag_attachments.py::test_same_reserve` | API |
| AC-19 | `Attachments.test.tsx`, `AttachmentLevel.test.tsx` (clavier, annonces) ; parcours au navigateur, 1 280 et 360 px | UI |

Gardes vues rouges (sécurité seulement) : politique de `documents` rendue à l'organisation seule (Alice lit le fichier de Carole, AC-15) ; recherche sans le filtre de la conversation (AC-10) ; `open_citation` d'un fichier joint sans le contrôle de la conversation (AC-10, citation forgée) ; `document_ids` du journal d'usage sans le tri des fichiers joints (AC-17) ; `app_organization_attachment_bytes` sans le filtre de l'organisation active (`test_attachment_functions.py`) ; clé `fk_chunks_attachments` retirée (AC-12 : passages restés après suppression).

## Dépendances nouvelles

**Aucune.** Le dépôt reprend le corps brut et les contrôles de la 004 ; ni `python-multipart`, ni extension Postgres.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Une lecture de `documents` ou `chunks` qui ne passe pas par une base verrait les fichiers joints de la personne courante | Inventaire fait (ADR-0022, C2) ; les jointures sur `knowledge_base_id` excluent un fichier joint par construction ; AC-10 couvre chaque chemin ; règle écrite dans `conventions.md` (T022) |
| Migration sur `documents` et `chunks` (contraintes, politiques) | Colonnes ajoutées vides, `DROP NOT NULL` sans réécriture ; descente testée |
| Le classement noie un fichier sous dix bases (spec, Risques) | Conversation sans base possible ; aucune place réservée (Q6) |
| Original laissé sur le disque après une expiration ou un départ | Ligne supprimée : illisible ; balayage au plus 1 h 10 après le dépôt (FR-22 corrigée) |
| Conversation créée par un dépôt jamais interrogée | Supprimée 24 h après le dernier dépôt, au plus une heure de plus (FR-4 corrigée) |
| Mauvais niveau choisi | Phrase de FR-9, sans valeur par défaut |
| Fichier supprimé pendant sa lecture | Bail relu par le worker (004) ; AC-12 |
| Total des fichiers joints deviné par les refus « espace plein » | Le nombre n'est jamais rendu ; seule la décision l'est, comme aujourd'hui pour les bases |

## Questions

Aucune : les décisions de la spec (Q1 à Q16) suffisent. Écarts de la spec corrigés avec ce plan :

- **H3 vérifiée, avec une condition** : la chaîne de la 004 traite un document sans base si la base de `documents` et de `chunks` devient facultative et si leur RLS ajoute la personne pour un fichier joint (ADR-0022). La spec le dit.
- **H4 précisée** : le balayage ne retire un original que s'il a plus d'une heure, toutes les dix minutes ; un original laissé par l'expiration ou le départ part au premier passage qui suit. FR-22 le dit.
- **FR-4 précisée** : la suppression a lieu au plus une heure après les 24 heures (passage horaire de la 014).
- **H1, H2, H5 vérifiées** (P9, P8 : la réserve de `answer_bytes` ne dépend pas des passages).

## ADR créés

- [ADR-0022](../../docs/adr/0022-fichiers-joints-documents-de-conversation.md) : fichiers joints dans `documents` et `chunks`, rattachés à leur conversation par une clé en cascade, isolés par personne dans le RLS ; une seule recherche ; priorité de lecture ; plafond par une fonction de `forge_expiry` ; conversations sans question supprimées par la fonction d'expiration redéfinie ; amende l'ADR-0003, l'ADR-0005 et l'ADR-0021.
