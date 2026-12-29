# Plan technique : spec 028 — Images et pages de PDF montrées par Forge, à partir de ses propres aperçus

> Écrit le 2026-12-26 par l'agent, recommandations acceptées d'avance par l'utilisateur. ADR : [ADR-0023](../../docs/adr/0023-apercus-servis-par-forge.md). Part de la 017 terminée (branche `feat/017-fichiers-joints`, migration 0022, ADR-0022), elle-même partie de la 014 (0021) ; branche `feat/028-medias-servis-par-forge`, migration `0023`.

## Résumé de l'approche

Après une lecture réussie, le worker demande au processus de lecture isolé de la 004 une seconde opération qui refait chaque page d'un PDF, d'un TIFF, d'un PNG ou d'un JPEG en un JPEG propre (pypdfium2 et Pillow, déjà installés), borné et sans métadonnées. Les aperçus entrent en base (`document_previews`, `bytea`) dans la transaction qui indexe le document : ils partent par cascade avec lui, sont isolés par la RLS de son document et comptés dans le plafond. Une seule route, `GET /api/previews/{id}`, les sert en relisant le droit de télécharger l'original ; la vue d'une source, un bloc typé « galerie » fait par le serveur et la liste des fichiers joints portent leurs identifiants. L'interface les télécharge en `Blob`, sans cache ; aucun modèle ne les voit.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 028, décisions Q1 à Q20 ; H2, H3 et H4 précisées, FR-9 et AC-5 corrigés avec ce plan |
| II. TDD | ✅ | Un test par AC ; tests de sécurité complets, six gardes vues rouges |
| III. Pas de vrai LLM en test | ✅ | Modèles factices, lecteur factice, horloge factice, faux Google ; images et PDF fictifs fabriqués par les tests ; aucun test `live` ni `models` |
| IV. Agents déterministes | ✅ | Aucun agent, outil ni consigne ; la galerie est faite par le serveur après la vérification |
| V. Un seul chemin vers le modèle | ✅ | Inchangé ; aucune image n'est envoyée à un modèle (FR-17) |
| VI. Contrat API | ✅ | `schemas/previews.py`, `schemas/answer_blocks.py`, `schemas/search.py`, `schemas/attachments.py`, `schemas/errors.py`, `lib/api.ts`, `lib/errors.ts` dans la même tâche |
| VII. Simplicité | ✅ | Aucune bibliothèque téléchargée : Pillow devient directe à sa version verrouillée ; un seul format de sortie ; cascade et RLS existantes plutôt que des fichiers |
| VIII. Observabilité | ✅ | `forge.ingestion` : identifiants, nombres, tailles, durées, raisons d'une liste fermée ; aucune entrée d'audit pour une image vue |
| IX. Sécurité | ✅ | Image refaite dans l'enfant sans réseau ; contrôle du résultat par le parent ; en-têtes de service fermés (ADR-0023) |
| X. Isolation | ✅ | RLS « organisation et document visible » ; tests de fuite sur la table et chaque champ nouveau |
| XI. Aucune élévation | ✅ | Un aperçu exige exactement le droit de télécharger l'original, relu à chaque image |
| XII. Documents = données | ✅ | Seuls les aperçus faits par Forge s'affichent ; une image écrite reste du texte ; aucune image distante |

## Choix

### P1. Les données (ADR-0023, points 3 à 5)

- **`document_previews`** (0023) :
  - `id uuid PRIMARY KEY` (aléatoire, posé par le worker : l'identifiant servi), `organization_id uuid NOT NULL`, `document_id uuid NOT NULL`, `page integer NOT NULL CHECK (page >= 1)`, `kind text NOT NULL CHECK (kind IN ('page', 'thumbnail'))`, `media_type text NOT NULL CHECK (media_type = 'image/jpeg')`, `width integer`, `height integer`, `content bytea NOT NULL`, `size_bytes integer GENERATED ALWAYS AS (octet_length(content)) STORED`, `created_at timestamptz NOT NULL`.
  - CHECK `ck_document_previews_size` : `octet_length(content) BETWEEN 4 AND 1048576` ; `ck_document_previews_jpeg` : `substring(content FROM 1 FOR 3) = '\xffd8ff'::bytea` ; `ck_document_previews_dimensions` : `width >= 1 AND height >= 1 AND greatest(width, height) <= CASE kind WHEN 'page' THEN 1600 ELSE 320 END`.
  - Clé `fk_document_previews_documents (organization_id, document_id) REFERENCES documents (organization_id, id) ON DELETE CASCADE` (`uq_documents_organization_id_id` existe depuis 0004) ; unique `uq_document_previews_page (organization_id, document_id, kind, page)`.
  - `ALTER TABLE document_previews ALTER COLUMN content SET STORAGE EXTERNAL` (un JPEG ne se compresse pas).
  - RLS activée et forcée dans la même migration : `app_org_isolation TO forge_app` en `USING` et `WITH CHECK` : `organization_id = app_current_org() AND EXISTS (SELECT 1 FROM documents d WHERE d.organization_id = document_previews.organization_id AND d.id = document_previews.document_id)` ; `worker_org_isolation TO forge_worker` : `organization_id = app_current_org()`.
- **`documents`** : `preview_bytes bigint NOT NULL DEFAULT 0` (CHECK `>= 0`, et `drive_item_id IS NULL OR preview_bytes = 0`), `previews_made_at timestamptz NULL` (fabrication passée, quel qu'en soit le résultat ; P7).
- **`ingestion_jobs`** : `ck_ingestion_jobs_kind` devient `kind IN ('content', 'context', 'previews')` ; la politique de `forge_app` reste `kind = 'content'`.
- **Fonctions** (méthode de 0013, 0021 et 0022 : `SECURITY DEFINER`, `search_path` figé, `EXECUTE` révoqué de `PUBLIC`, accordé avant le changement de propriétaire, `CREATE` sur le schéma le temps du transfert) :
  - `app_claim_ingestion_job` redéfinie, même signature, propriétaire `forge_dispatcher` : `ORDER BY CASE WHEN f.kind = 'previews' THEN 3 WHEN f.kind = 'context' THEN 2 WHEN f.for_attachment THEN 0 ELSE 1 END, f.created_at, f.id` ;
  - `app_organization_attachment_bytes()` redéfinie (ADR-0022, point 5), propriétaire `forge_expiry` : somme de `size_bytes + preview_bytes`.
- Descente : table supprimée, colonnes et contrainte d'avant, fonctions de 0022 réinstallées ; les travaux `previews` en file sont supprimés avant de rétablir la contrainte.

### P2. Limites (FR-6, Q10)

`Settings` (variables commentées dans `.env.example`) : `preview_page_max_side` (1 600), `preview_thumbnail_max_side` (320), `preview_max_bytes` (1 Mio), `preview_document_max_bytes` (100 Mio), `preview_max_source_pixels` (100 000 000), `preview_timeout_seconds` (120). Chacune est un entier strictement positif ; un validateur refuse une valeur **au-dessus** de sa valeur par défaut (l'exploitant peut baisser, jamais relever), sans afficher la valeur reçue. Aucun écran ne les change. Le worker tue l'enfant à `preview_timeout_seconds + 30` (marge fixe `PREVIEW_KILL_GRACE`).

### P3. Fabriquer un aperçu (FR-2, FR-4 à FR-7 ; ADR-0023, point 1)

`app/ingestion/previews.py`, sans Docling ni réseau, importé par l'enfant seulement en production :

- `make(path, media_type, limits: PreviewLimits, out_dir, *, page_count, started) -> PreviewManifest` ; `PreviewLimits` vient des réglages de P2 ; `started` est l'instant de départ (horloge `time.monotonic` de l'enfant : l'enfant n'a pas l'horloge injectée).
- **Types** : `pdf`, `png`, `jpeg`, `tiff` (`ILLUSTRATED`, liste fermée) ; tout autre type lève `ValueError` (le worker ne le demande jamais, AC-1).
- **PDF** : `pypdfium2.PdfDocument(path)`, pour chaque page de 1 à `page_count` : `scale = side / max(largeur, hauteur)` en points, `page.render(scale=scale, may_draw_forms=False)`, `to_pil()`. Le document est fermé dans un `finally`.
- **Images** : `Image.open(path, formats=[FORMAT[media_type]])`, `Image.MAX_IMAGE_PIXELS = limits.max_source_pixels`, avertissement de bombe changé en erreur ; pour chaque image (`n_frames` d'un TIFF, bornée par `page_count` ; la **première seulement** d'un PNG animé) : `largeur × hauteur` lus dans l'en-tête, au-delà de la limite → page sautée `source_too_large` sans décodage ; `draft("RGB", (side, side))` pour un JPEG ; `ImageOps.exif_transpose` ; transparence aplatie sur du blanc ; `convert("RGB")` ; `thumbnail((side, side), Image.LANCZOS)`.
- **Toujours** : `clean = Image.frombytes("RGB", image.size, image.tobytes())` (C3 de l'ADR-0023) puis `clean.save(out, "JPEG", quality=80, optimize=True)` ; au-dessus de `max_bytes`, qualité 60 ; encore au-dessus, page sautée `too_heavy`. Vignette d'une image : même chemin, depuis `clean`, à 320 pixels.
- **Bornes** : total au-delà de `document_max_bytes` → pages suivantes `document_limit` ; durée au-delà de `timeout_seconds` (vérifiée entre deux pages) → pages suivantes `time_limit` ; une page illisible (exception de Pillow ou de pdfium) → `unreadable`, les autres continuent.
- Fichiers écrits `out_dir/<page:05d>-<kind>.jpg` ; `PreviewManifest` : liste de `(page, kind, width, height, size)` et compteurs de pages sautées par raison (`PreviewSkip`, liste fermée : `source_too_large`, `too_heavy`, `unreadable`, `document_limit`, `time_limit`). Jamais un nom, un texte ni un chemin.

### P4. Dans l'enfant de lecture (FR-4 ; ADR-0023, point 1)

- `reader_process` : une requête porte `"op"` (`"read"` par défaut, ou `"previews"`). `previews` reçoit le chemin de l'original, le type, les limites, `page_count` et le dossier de sortie ; l'enfant appelle `previews.make` sous sa garde réseau ; réponse `{"kind": "previews", "manifest": …, "blocked_connections": n}` ou l'exception (classe et cadres), comme la lecture. Le lecteur Docling n'est pas sollicité.
- `ReaderProcess.previews(...)` (bloquant, appelé dans un fil par `_guarded`) et `decode_previews_reply` : JSON strict (entiers bornés, genres de la liste, pages entre 1 et `page_count`, aucun doublon, tailles positives et au plus `max_bytes`, somme au plus `document_max_bytes`, raisons de la liste) ; sinon `ReaderCrashed`.
- **Contrôle du parent** (`previews.collect(out_dir, manifest, limits)`) : chemin recalculé par le parent à partir de `(page, kind)`, jamais lu dans la réponse ; taille sur le disque égale à l'inventaire ; début `FF D8 FF` et fin `FF D9` ; un fichier qui ne passe pas fait écarter **tous** les aperçus du document (`invalid_output`). Le parent ne décode jamais une image.
- Le dossier de sortie : `STAGING_DIR/previews-<hex aléatoire>/`, créé par le parent, supprimé dans un `finally`. `OriginalStore.purge_staging` supprime aussi les dossiers `previews-*` de plus d'une heure (arrêt brutal du worker).
- Mode `inline` (tests) : `previews.make` dans un fil du worker, ou un `PreviewMaker` factice injecté (temps, plantage).

### P5. Dans la lecture d'un document (FR-5, FR-7, FR-8, FR-9)

`Worker._index` (documents déposés et fichiers joints ; jamais un document Drive : `content is None`) :

1. lecture et découpage comme aujourd'hui ; un échec (`ReadError`, `no_text`, délai) : `fail`, aucun aperçu ;
2. si le type est illustré : `_make_previews` sous `_guarded(lease, …, preview_timeout_seconds + PREVIEW_KILL_GRACE)` ; un délai, un plantage, une exception ou une réponse refusée → aucun aperçu, événement `previews_none` avec sa raison, enfant tué et remplacé, **la lecture continue** ;
3. vecteurs ;
4. `jobs.write_result(..., previews=collected)` : dans la même transaction, après le verrou du document : `DELETE` des aperçus du document (relecture), puis `_store_previews` :
   - place : `used = Σ (size_bytes + preview_bytes)` des documents non Drive de l'organisation (politique de `forge_worker`, filtre explicite de l'organisation) moins l'ancien `preview_bytes` du document ; si `used + nouveaux > organization_storage_quota_bytes` → aucun aperçu (`storage_full`) ;
   - pour un fichier joint, en plus : `Σ (size_bytes + preview_bytes)` des fichiers joints de son auteur dans l'organisation ; au-delà de `attachment_personal_quota_bytes` → aucun aperçu (`personal_volume_full`) ;
   - sinon `INSERT` des lignes, `preview_bytes` = leur somme ;
   - dans tous les cas `previews_made_at = now`.
   Un document supprimé pendant la lecture : `write_result` ne trouve plus la ligne et n'écrit rien (004) ; le dossier temporaire est effacé.
5. `jobs.fail` (document qui passe « en erreur », y compris « contenu dangereux ») : `DELETE` des aperçus du document, `preview_bytes = 0` (FR-7).

Journal `forge.ingestion` : `previews_made` (`pages`, `previews`, `thumbnails`, `bytes`, `duration_ms`, compteurs par `PreviewSkip`) et `previews_none` (`reason` : `time_limit`, `reader_crashed`, `invalid_output`, `failed`, `storage_full`, `personal_volume_full`, `original_missing`). `IngestionEvent` gagne ces deux valeurs.

### P6. Le plafond et le volume personnel (FR-8)

- `documents.used_storage` : `Σ (size_bytes + preview_bytes)` des documents de base non Drive + `app_organization_attachment_bytes()` (redéfinie, P1). Le dépôt dans une base et celui d'un fichier joint l'utilisent tous les deux, comme en 017.
- Volume personnel (017, `services/attachments.py`) : `Σ (size_bytes + preview_bytes)` des fichiers joints de la personne ; la liste des fichiers joints rend ce nombre.
- La vue d'administration des bases ne change pas (spec, Hors périmètre).

### P7. Le rattrapage (FR-10, Q12)

- `app/ingestion/preview_backfill.py`, `status|enqueue --organization <id> [--limit N]`, rôle `forge_worker`, boucle `selector` (comme `context_refresh` de la 011) :
  - `status` : documents illustrés indexés non Drive de l'organisation, faits (`previews_made_at` posé), à faire, travaux `previews` en attente et en cours : des nombres seulement ;
  - `enqueue` : au plus `limit` documents à faire (indexés, illustrés, non Drive, `previews_made_at IS NULL`, sans travail), fichiers joints compris, en travaux `kind = 'previews'` ; `ON CONFLICT (document_id) DO NOTHING`. Rejouer la commande ne double rien.
- Worker : `job.kind == "previews"` → `jobs.start_previews` (document absent : `document_deleted` ; pas indexé, Drive, non illustré ou déjà fait : travail supprimé ; tentatives épuisées : `previews_made_at = now`, travail supprimé) ; original absent du disque (perdu ou détruit, AC-6) : `previews_made_at = now`, aucun aperçu (`original_missing`) ; sinon `_make_previews` sous bail, puis `jobs.write_previews` : document verrouillé, bail détenu, `indexed_at` inchangé depuis le début (sinon une relecture a eu lieu : rien écrit), `_store_previews` (P5), travail supprimé. Ni les passages, ni les vecteurs, ni les termes de recherche, ni l'état du document ne changent.
- Priorité : après toute lecture de contenu et toute reprise de contexte (P1). `docs/commandes.md` décrit la commande (T025).

### P8. Servir une image (FR-18, FR-19, FR-21 à FR-23, FR-25 ; ADR-0023, point 6)

`GET /api/previews/{preview_id}`, déclarée `require("configured_agents:use")` (les quatre rôles, comme l'ouverture d'une citation), service `app/services/previews.py` :

1. `SELECT` de l'aperçu joint à son document : organisation active, identifiant, `documents.status = 'indexed'`, `drive_item_id IS NULL` (RLS dessous : un fichier joint d'une autre personne n'existe pas).
2. Ligne de **fichier joint** : conversation `visible` (014, P3) et permission `conversations:manage_own` lue maintenant ; sinon 404 `preview_not_found`. L'auteur passé Invité garde ses aperçus (017, FR-26).
3. Sinon (ligne de base, ou aucune ligne) : `knowledge_bases:use` absent des permissions → 403 `permission_denied`, journalisé par `db.record_denial` comme `require`, **avant** de regarder la ligne (Dave reçoit la même réponse que l'aperçu existe ou non) ; aucune ligne → 404 `preview_not_found` ; puis `knowledge_bases.authorize(db, ctx, base, "kb:read", administer=False, now)` : Propriétaire ou Admin non membre → 403 `not_a_knowledge_base_member` journalisé (004, FR-13) ; autre non-membre → 404 `knowledge_base_not_found`, rendu 404 `preview_not_found`.
4. `Response(content, media_type="image/jpeg", headers=PREVIEW_HEADERS)` : `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; sandbox`, `Cache-Control: no-store, private`, `Cross-Origin-Resource-Policy: same-origin`, `Referrer-Policy: no-referrer`, `Content-Disposition: inline; filename="apercu.jpg"`. Aucune entrée d'audit ; aucun journal en cas de succès.

La règle de droit est une seule fonction, `previews.viewable(db, ctx, documents)` (document de base : `knowledge_bases:use` et membre de la base ; fichier joint : sa ligne est visible), utilisée par la route, la vue d'une source (P9), la galerie (P10) et la liste des fichiers joints (P11).

### P9. « Voir la page » (FR-11, FR-12, FR-20)

`conversations.open_citation` (rag, agents configurés, Analyste, conversations relues ; et le chemin des fichiers joints de la 017) : pour `status = "available"`, `CitationView.preview` :

- `None` si le document n'est pas illustré, vient de Drive, ou si `previews.viewable` le refuse (Invité, droit perdu) : la vue reste celle d'aujourd'hui ;
- sinon `SourcePreview(status="available", page, label, image=PreviewRef)` si l'aperçu `page` de `address.page_start` (1 pour un PNG ou un JPEG) existe, ou `SourcePreview(status="unavailable", page, label, image=None)` (« Aperçu indisponible pour cette page. »). `label` : `"page"` pour un PDF ou un TIFF, `"image"` pour un PNG ou un JPEG.
- Un passage sur deux pages montre la première (H3 précisée).
- `open_workflow_source` (018) ne pose jamais `preview` (FR-16).

### P10. La galerie (FR-13, FR-14, Q5)

- `app/services/galleries.py`, `gallery_of(db, citations, outcome) -> GalleryBlock | None` : seulement pour une réponse vérifiée (`outcome == "answered"`) ; parcourt les citations dans l'ordre de `n` ; garde celles d'un document PNG, JPEG ou TIFF, non Drive, que `previews.viewable` accepte maintenant, et dont la vignette `(document, page_start)` existe ; une entrée par page d'image distincte, avec le numéro de sa première source ; 8 au plus, `more` = le reste. Une requête pour toutes les citations.
- Appelée dans la transaction qui écrit l'échange et calcule les sources montrées (`routes/agents.py`, `_append_exchange`, flux et `invoke` de `rag` et des agents configurés ; `api/analysis_runs.py` pour l'Analyste), et dans la relecture de la 014 (`services/conversation_reading.py`, droits du moment). Le bloc est ajouté **après** les graphiques de `blocks_of` ; il n'est ni enregistré ni journalisé. Aucune galerie dans `workflow_streams` ni dans l'assistant.
- Une erreur de la galerie est journalisée (classe seulement) et ne retire qu'elle (règle de la 027).

### P11. Les fichiers joints (FR-15)

`GET /api/conversations/{id}/attachments` (017) : `Attachment.preview: AttachmentPreview | None` (`thumbnail` et `page` de la page 1) pour un fichier joint PNG, JPEG ou TIFF `indexed` qui a les deux ; jamais pour un PDF.

### P12. L'interface (FR-11 à FR-15, FR-20 à FR-24, FR-28, FR-29)

- **`lib/api.ts`** : `fetchPreview(orgId, previewId, signal)` : refuse sans requête un identifiant qui n'est pas un UUID ; `request('/previews/' + id(previewId), { orgId, signal, cache: 'no-store' })` (`RequestOptions` gagne `cache`) ; refuse une réponse dont le type n'est pas `image/jpeg` ; rend un `Blob`.
- **`features/previews/usePreview.ts`** : à chaque montage, `fetchPreview` puis `URL.createObjectURL` ; `revokeObjectURL` et `abort` au démontage ; états `loading`, `ready`, `refused` (code). Jamais de mémoire entre deux montages.
- **`PreviewImage.tsx`** : cadre à la proportion de `PreviewRef` (place réservée, aucun déplacement à l'arrivée), `<img alt>` sans `aria-live`, aucune animation ; texte de remplacement de FR-28 fait par `previewLabel(...)`, nom passé par `visibleInvisibles` (025).
- **`PreviewDialog.tsx`** (« Agrandir ») : dialogue modal, image à sa taille dans une zone qui défile (la seule), « Fermer » et Échap, focus rendu au bouton ; il redemande l'image.
- **`Passage.tsx`** : au-dessus du passage, si `view.preview` : l'image et « Agrandir », ou « Aperçu indisponible pour cette page. » ; une image refusée relance l'ouverture de la source (`useCitationViewer`) et montre son message (« accès retiré », « document supprimé »), sans image.
- **`features/answer/Gallery.tsx`** : liste de boutons (`role="list"`, déplacement par les flèches, un seul arrêt de tabulation), vignette et numéro de source, « N autres images dans les sources » ; Entrée ouvre la source `n` par le chemin des numéros de source existant. `Answer.tsx` et `answerBlocks.ts` séparent les blocs par `kind` : les graphiques restent rattachés à leur tableau, la galerie va sous la réponse, et seulement hors de l'arrivée.
- **`features/chat/Attachments.tsx`** : vignette à côté du nom d'une image prête ; l'activer ouvre `PreviewDialog`.
- **Démonstration** (`demo/`) : « Voir la page », « Agrandir », galerie, vignette de fichier joint, page « sans aperçu », nom piégé (balise et caractère qui inverse la lecture), images fictives fournies par un chargeur injecté, sans serveur.
- Vocabulaire : « aperçu », « page », « image » ; jamais « rendu », « miniature générée » ni « OCR ».

## Conception de l'agent

N/A : aucun agent, outil, sous-agent ni consigne nouveaux ; `RAG_PROMPT_VERSION` inchangée. Les messages envoyés aux modèles ne changent pas, au caractère près (AC-11). La galerie est une étape du serveur après la vérification des sources (P10).

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| GET | `/api/previews/{preview_id}` | — | `image/jpeg`, au plus 1 Mio, en-têtes de P8 | 403 `permission_denied` (journalisé), 403 `not_a_knowledge_base_member` (journalisé), 404 `preview_not_found` |
| GET | `/api/conversations/{id}/messages/{mid}/citations/{n}` | inchangé | `CitationView.preview: SourcePreview \| None` | inchangé |
| POST | `/api/agents/rag/stream`, `/invoke`, `/api/configured-agents/{id}/stream`, `/invoke` | inchangé | `blocks` : graphiques, puis au plus une `GalleryBlock` | inchangé |
| POST | flux de l'Analyste (012) | inchangé | idem | inchangé |
| GET | pages d'une conversation relue (014) | inchangé | `PastAnswer.blocks` : idem, refaits avec les droits du moment | inchangé |
| GET | `/api/conversations/{id}/attachments` (017) | inchangé | `Attachment.preview: AttachmentPreview \| None` | inchangé |
| GET | `/api/workflow-runs/{id}/sources/{n}` | inchangé | `preview` toujours `null` | inchangé |

- `PreviewRef` : `id: UUID`, `width: int` (1 à 1 600), `height: int` (1 à 1 600).
- `SourcePreview` : `status: "available" | "unavailable"`, `page: int ≥ 1`, `label: "page" | "image"`, `image: PreviewRef | None` ; validateur : `image` présent si et seulement si `available`.
- `GalleryItem` : `n: int ≥ 1`, `image: PreviewRef` (vignette, au plus 320 pixels).
- `GalleryBlock` : `version: 1`, `id: "gallery"`, `kind: "gallery"`, `items` (1 à 8), `more: int ≥ 0`. Ni adresse, ni nom, ni texte.
- `AnswerBlocks` : liste discriminée par `kind` (`AnswerBlock` de la 027 ou `GalleryBlock`) ; validateur : au plus `MAX_BLOCKS` graphiques, au plus une galerie, en dernier.
- `AttachmentPreview` : `thumbnail: PreviewRef`, `page: PreviewRef`.
- Code d'erreur `preview_not_found` (`schemas/errors.py`, `lib/errors.ts` : « Cette image n'est pas disponible. »).
- Aucun événement SSE nouveau.

## Applicabilité vérifiée

- **Rôles Postgres** (vérifié dans 0004, 0006, 0009, les plans 014 et 017 et l'ADR-0022) :
  - `forge_app` : `document_previews` : `SELECT` seulement, politique de P1 (son `EXISTS` lit `documents`, où `forge_app` a `SELECT` sous la politique « organisation et personne » de 0022). `documents` : `SELECT, INSERT, DELETE` inchangés ; il lit `preview_bytes` (droit de table) ; il ne met jamais à jour une ligne. Cascades `documents` → `document_previews` : faites par la contrainte, sans droit demandé à `forge_app` (comme `chunks`, qui n'a que `SELECT`). `EXECUTE` sur `app_organization_attachment_bytes()` inchangé.
  - `forge_worker` : `document_previews` : `SELECT, INSERT, DELETE`, politique d'organisation ; `documents` : `UPDATE` de table (0004) couvre `preview_bytes` et `previews_made_at`, `SELECT` de table couvre le calcul de la place (toutes les lignes non Drive de l'organisation du travail, fichiers joints compris : politique d'organisation) ; `ingestion_jobs` : `INSERT` (0006) sous la politique d'organisation pour le rattrapage, `SELECT, UPDATE, DELETE` (0004) ; `EXECUTE` sur `app_claim_ingestion_job`. Aucun droit sur `organizations` : l'écriture des aperçus ne prend pas le verrou d'un dépôt (Risques).
  - `forge_dispatcher` : `SELECT, UPDATE` sur toute `ingestion_jobs` (0004) : lit `kind` ; reste propriétaire de `app_claim_ingestion_job`.
  - `forge_expiry` : propriétaire de `app_organization_attachment_bytes()` ; reçoit `SELECT (preview_bytes)` sur `documents`, sous sa politique de 0022 (organisation active, fichiers joints) ; jamais un nom ni un contenu. Ses suppressions de conversations (014, 017) emportent les aperçus par cascade, sans droit sur `document_previews`.
  - `forge_spending`, `forge_self_reader` : rien de nouveau.
- **Listes fermées** : `document_previews.kind` (`page`, `thumbnail`) ; `media_type` (`image/jpeg`) ; `ingestion_jobs.kind` (+ `previews`) ; `IngestionEvent` (+ `previews_made`, `previews_none`) ; `PreviewSkip` (5 raisons) ; raisons de `previews_none` (7) ; genres de bloc (+ `gallery`) ; `SourcePreview.status`, `label` ; code d'erreur `preview_not_found`. Inchangés : statuts et raisons d'erreur de `documents` (FR-7), actions et cibles d'audit. Fonctions `SECURITY DEFINER` : aucune nouvelle, deux redéfinies (même signature) ; liste blanche de `test_db_roles.py` relue.
- **Statuts** : ceux de `documents` (`pending` → `processing` → `indexed` | `error`) ne changent pas ; `previews_made_at` passe de `NULL` à une date, revient à `NULL` seulement par une relecture du document (`write_result`), qui pose aussitôt la nouvelle date. Travail `previews` : réservé, puis supprimé.
- **Permissions** : aucune nouvelle. Route nouvelle déclarée `configured_agents:use` ; refus internes `knowledge_bases:use`, `kb:read` (004) et `conversations:manage_own` (014) relus à chaque demande. Inventaires changés en conséquence, et seulement eux : `test_route_protection.py`, `tests/route_requests.py`, `evaluations/test_surface.py`, `test_db_roles.py`.
- **Migration** : `0023_document_previews` (après `0022_conversation_attachments`).

## Données et persistance

| Objet | Contenu | Jamais |
|---|---|---|
| `document_previews` | JPEG refait (au plus 1 Mio), page, genre, dimensions, document, organisation | un nom, un texte reconnu, une métadonnée de l'original, une image lisible par une autre personne que celles qui peuvent télécharger l'original |
| `documents.preview_bytes` | somme des aperçus du document | — |
| `documents.previews_made_at` | fabrication passée (rattrapage) | — |
| `ingestion_jobs` (`kind = 'previews'`) | travail de rattrapage | — |
| `STAGING_DIR/previews-<hex>/` | aperçus d'une fabrication en cours, minutes au plus | servis, gardés après la fabrication (purge à une heure) |
| Bloc `gallery` | numéros de source, identifiants, dimensions | enregistré, journalisé, une adresse, un nom, un texte |
| Journal `forge.ingestion` | identifiants, nombres, tailles, durées, raisons fermées | un nom, un chemin, un texte |

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0023_document_previews.py`, `app/db/tables.py` | créer, modifier | P1 |
| `backend/pyproject.toml`, `uv.lock` | modifier (`uv add "pillow>=13.0.0"`) | Pillow directe |
| `app/core/config.py`, `.env.example` | modifier | P2 |
| `app/schemas/previews.py`, `schemas/answer_blocks.py`, `schemas/search.py`, `schemas/attachments.py`, `schemas/errors.py` | créer, modifier | contrat |
| `app/ingestion/previews.py` | créer | P3, P4 |
| `app/ingestion/reader_process.py` | modifier | P4 |
| `app/services/storage.py` | modifier | purge des dossiers `previews-*` |
| `app/ingestion/worker.py`, `ingestion/jobs.py` | modifier | P5, P7 |
| `app/services/documents.py`, `services/attachments.py` | modifier | P6, P11 |
| `app/ingestion/preview_backfill.py` | créer | P7 |
| `app/services/previews.py`, `app/api/routes/previews.py`, `app/main.py` | créer, modifier | P8 |
| `app/services/conversations.py` | modifier | P9 |
| `app/services/galleries.py` | créer | P10 |
| `app/api/routes/agents.py`, `api/analysis_runs.py`, `services/conversation_reading.py` | modifier | P10 |
| `backend/tests/run_parts.py` | modifier | fichiers (S) |
| `frontend/src/lib/{api,errors}.ts` | modifier | contrat, `fetchPreview` |
| `frontend/src/features/previews/{usePreview,PreviewImage,PreviewDialog,previewLabel}.ts(x)` | créer | P12 |
| `frontend/src/features/chat/{Passage,useCitationViewer,Attachments}.tsx/ts` | modifier | P12 |
| `frontend/src/features/answer/{Gallery,Answer,answerBlocks}.tsx/ts` | créer, modifier | P12 |
| `frontend/src/demo/{Demo,samples,previews}.ts(x)` | modifier, créer | démonstration |
| `docs/adr/0023-…` (créé avec ce plan), `docs/adr/0002-…`, `0003-…`, `0005-…`, `0022-…`, `docs/architecture.md`, `docs/conventions.md`, `docs/backend/base-de-donnees.md`, `docs/frontend/…`, `docs/commandes.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | doc (T025) |

## Stratégie de test

Données fictives de la spec ; modèles, lecteur et vecteurs factices, faux Google, horloge factice. Images et PDF fictifs fabriqués par les tests (Pillow, pypdfium2) : petits, sans internet. Une « lecture sans filtre » se fait par la connexion du propriétaire des tables, `FORCE` levé dans une transaction annulée (aide de `tests/db/`), sur `forge_test` seulement.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `tests/ingestion/test_previews_maker.py::test_formats` (S : PDF de 3 pages, TIFF de 2 pages, PNG, JPEG ; autre type refusé) ; `tests/ingestion/test_preview_ingestion.py::test_only_illustrated_documents` (DOCX, XLSX, texte, HTML, Drive : aucune ligne) ; `tests/ingestion/test_preview_child.py::test_made_offline` (S : vrai enfant, garde réseau, aucune connexion) | worker |
| AC-2 | `test_previews_maker.py::test_trapped_images` (S : PNG avec HTML et script, JPEG avec position et orientation, PNG animé : JPEG seul, aucun segment EXIF, ICC ni commentaire, rien après la fin, sens appliqué, une image) ; `tests/api/test_preview_serving.py::test_headers` (S : type déclaré, `nosniff`, CSP, CORP, nom fixé) | worker, API |
| AC-3 | `test_previews_maker.py::test_bounds` (S : en-tête de 101 Mpx jamais décodé, aperçu trop lourd, total, délai, image illisible) ; `test_preview_ingestion.py::test_never_fails_the_document` (délai factice, enfant planté, résultat refusé : « indexé », cherchable, aucune raison nouvelle ; « en erreur » et contenu dangereux : aucun aperçu) | worker |
| AC-4 | `test_preview_ingestion.py::test_storage_counted` (plafond proche : dépôt suivant refusé au même seuil ; place insuffisante : prêt sans aperçu ; fichier joint : volume personnel de Carole) | worker, API |
| AC-5 | `tests/api/test_preview_deletion.py::test_each_cause` (S : suppression, relecture, base, fichier joint, conversation, expiration, « Tout supprimer », départ : lecture sans filtre vide, ancien identifiant 404) ; `::test_staging_never_served` (dossier laissé par un enfant tué : jamais servi, purgé à une heure) ; `::test_deleted_while_read` | API, worker |
| AC-6 | `tests/ingestion/test_preview_backfill.py::test_twice_once` (deux passages, original détruit, passages, vecteurs et citations inchangés, dépôt en attente lu avant) | worker |
| AC-7 | `tests/api/test_source_preview.py::test_view_the_page` (S : photo, page 7, DOCX, page sans aperçu ; `rag`, « Suivi chantier », Analyste, conversation relue) ; `Passage.test.tsx` « Voir la page, Agrandir, aperçu indisponible » | API, UI |
| AC-8 | `tests/api/test_gallery.py` (S : ordre et numéros, pas de page de PDF, 8 et « 2 autres », aucune galerie en cours, arrêtée, en erreur, « non trouvé » ou sans image ; rien d'autre que numéros et identifiants ; non enregistrée ; relue avec les droits du moment) ; `Gallery.test.tsx` | API, UI |
| AC-9 | `tests/api/test_attachment_previews.py::test_thumbnail_of_image_only` ; `Attachments.test.tsx` « vignette d'une image, agrandie ; PDF sans » | API, UI |
| AC-10 | `tests/api/test_preview_leaks.py::test_nowhere_else` (S : assistant, résultat et texte à valider d'un workflow, source d'un workflow, liste des documents, recherche directe, envoi vers Google (faux Google) : aucun identifiant d'aperçu) | API |
| AC-11 | `tests/api/test_preview_model.py::test_same_messages` (S : messages au modèle factice identiques à un instantané d'avant la 028, confidentiel ou non, sans image) ; `::test_written_images_stay_text` (S : exemple 5, faux bloc « galerie » dans un document, une question, une réponse) ; `Answer.test.tsx` « image écrite vers /api/previews : texte, aucune requête » | API, UI |
| AC-12 | `tests/api/test_preview_rights.py::test_who_sees_what` (S : Carole, Dave, Alice, Gina × aperçu de base, de fichier joint, inconnu ; page et vignette ; refus journalisés ; réponses identiques ; aucun nom de rôle testé) | API |
| AC-13 | `test_preview_rights.py::test_rights_read_again` (S : accès retiré, document supprimé, accès rendu, Carole Invitée) ; `Passage.test.tsx` « image refusée : message du passage, sans image » | API, UI |
| AC-14 | `test_source_preview.py::test_drive_has_none` (S : faux Google sans requête d'image ; vue identique au lien près) | API |
| AC-15 | `tests/db/test_preview_rows.py` (S : Globex, Alice et une autre personne d'Acme ne lisent aucun aperçu du fichier joint de Carole ; `forge_app` n'écrit ni ne supprime ; worker sous Globex : rien) ; `tests/db/test_isolation.py` ; `test_db_roles.py` ; `test_preview_leaks.py::test_unfiltered_reads` | DB, API |
| AC-16 | `test_preview_serving.py::test_no_copy_and_read_again` (S : `no-store`, deux demandes, droits relus) ; `usePreview.test.tsx` (chaque montage redemande ; seule l'adresse fixe ; identifiant en forme d'adresse : aucune requête ; `Blob` oublié à la fermeture) | API, UI |
| AC-17 | `tests/api/test_preview_logs.py` (S : chaque action de la spec, réussie ou refusée, DEBUG compris : aucun nom, texte, question ni réponse ; aucune entrée d'audit pour une image vue ; usage inchangé ; refus journalisé sans nom) ; `previewLabel.test.ts` (nom piégé en texte, caractère rendu visible) | API, UI |
| AC-18 | `test_preview_model.py::test_same_reserve_and_cost` | API |
| AC-19 | `Gallery.test.tsx`, `PreviewDialog.test.tsx`, `Attachments.test.tsx` (clavier, focus, textes de remplacement, place réservée) ; parcours au navigateur, 1 280 et 360 px, clair et sombre | UI |

Gardes vues rouges (sécurité seulement) : politique de `document_previews` rendue à l'organisation seule (AC-15) ; aperçu enregistré depuis l'image transposée sans reconstruction (AC-2 : EXIF présent) ; parent qui accepte un fichier sans le contrôle JPEG (`test_preview_child.py`) ; route sans `knowledge_bases.authorize` (AC-12) ; galerie sans `previews.viewable` (AC-8 : Dave reçoit une galerie) ; réponse sans `nosniff` ni CSP (AC-2).

## Dépendances nouvelles

**Aucune à télécharger.** H2 vérifiée : l'enfant de lecture a déjà **pypdfium2 5.15.2** (dépendance directe, Apache-2.0 ou BSD-3-Clause) et **Pillow 13.0.0** (installé par Docling et ses voisins, licence MIT-CMU, lecteurs PNG, JPEG, TIFF). Pillow devient une **dépendance directe** à sa version déjà verrouillée : `uv add "pillow>=13.0.0"` (T003), qui change `pyproject.toml` et la section racine de `uv.lock` sans rien télécharger. Raison : Forge l'appelle lui-même pour une règle de sécurité ; il ne doit pas disparaître si Docling en change. Écartés : PyMuPDF (AGPL, lecteur de plus), un service de conversion, une bibliothèque de lecture de PDF dans l'interface.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Une faille du décodeur de Pillow ou de pdfium déclenchée par un fichier déposé | Seul l'enfant sans réseau décode, comme pour la lecture de la 004 ; il est tué et remplacé après un incident ; le parent ne décode jamais ; le navigateur ne reçoit qu'un JPEG refait |
| Un enfant compromis rend autre chose qu'un JPEG | Chemins calculés par le parent, contrôle des marqueurs et des tailles, CHECK `FF D8 FF` en base, `nosniff` et CSP `sandbox` au service |
| Base plus grosse (jusqu'à 100 Mio par document) | Comptée dans le plafond (FR-8) ; `STORAGE EXTERNAL` ; sauvegardes à surveiller (ADR-0023) |
| Plafond dépassé de peu par une écriture d'aperçus simultanée à un dépôt | Au plus les aperçus d'un document ; le dépôt suivant est refusé ; `forge_worker` ne reçoit aucun droit sur `organizations` |
| Une page reste longue à rendre et l'enfant ne s'arrête pas de lui-même | Arrêt forcé à 2 min 30 ; document prêt sans aperçu ; la lecture ne dépend jamais des aperçus |
| Mémoire de l'enfant pour une image de 100 Mpx | Même ordre que la lecture de la 004, qui la décode déjà ; `draft` pour un JPEG ; image libérée page par page |
| Couleurs un peu différentes (profil ICC retiré) | Accepté pour un aperçu ; l'original reste téléchargeable |
| L'interface traite un bloc `gallery` comme un graphique | Union discriminée des deux côtés ; tests des blocs de la 027 relancés avec une galerie (T004, T022) |
| Documents anciens sans aperçu | Rattrapage par l'exploitant (P7), décrit dans `docs/commandes.md` |

## Questions

Aucune : les décisions de la spec (Q1 à Q20) suffisent. Écarts de la spec corrigés avec ce plan :

- **H2 vérifiée, avec une précision** : l'enfant de lecture a déjà les bibliothèques (pypdfium2, Pillow), mais Docling ne garde pas ses images de pages ; les aperçus sont faits par une seconde opération de l'enfant, avec les mêmes bibliothèques, sans nouveau lecteur. Pillow devient directe. La spec le dit.
- **H3 précisée** : un passage sur plusieurs pages montre sa première page. La spec le dit.
- **H4 et FR-9 corrigées** : les aperçus sont en base et partent par cascade avec leur document, au même moment, quelle que soit la cause ; aucun fichier d'aperçu ne reste à balayer. Seul le dossier temporaire d'une fabrication interrompue peut rester, jamais servi, purgé après une heure. AC-5 le dit.
- **FR-9, « nouvelle version d'un document »** : la 004 n'a pas de version d'un document déposé (un même nom est refusé) ; la cause testée est la relecture d'un document, qui remplace ses aperçus avec ses passages.
- **H1, H5, H6 vérifiées** (plans 014 et 017 ; P7 ; ADR-0023).

## ADR créés

- [ADR-0023](../../docs/adr/0023-apercus-servis-par-forge.md) : aperçus refaits en JPEG dans l'enfant de lecture, gardés en base avec une RLS qui suit leur document, comptés dans le plafond, servis par une seule route qui relit les droits avec des en-têtes fermés, demandés par l'interface en `Blob` sans cache ; galerie en bloc typé du serveur ; rattrapage par la file de la 004 ; amende l'ADR-0003, l'ADR-0005 et l'ADR-0022. Le dixième amendement de l'ADR-0002 est écrit en T025.
