# Plan 047

Décision : [ADR-0037](../../docs/adr/0037-lire-un-fichier-joint-sans-l-indexer.md). Aucune dépendance nouvelle.

## Données (migration 0041, réversible)

- `documents.reading text NOT NULL DEFAULT 'indexed'` (`immediate`, `indexed`) ; `documents.expires_at timestamptz`. CHECK : `immediate` ⇔ `expires_at` présent, et seulement pour un fichier joint.
- `chunks.embedding` et `chunks.embedding_model` facultatifs. CHECK : présents ensemble ; absents seulement avec `conversation_id`.
- RLS : `app_org_isolation` de `documents` exige en lecture `expires_at IS NULL OR expires_at > now()`. `chunks` : politique restrictive `app_immediate_passages` pour l'INSERT de `forge_app`, avec le droit INSERT.
- `app_expire_attachments(p_limit)` : `SECURITY DEFINER`, propriétaire `forge_expiry`, EXECUTE pour `forge_app` et `forge_worker`.
- Retour en arrière : les fichiers `immediate` sont supprimés, car ils n'ont pas de vecteur.

## Serveur

- `ingestion/light_reader.py` : un `DocumentReader` sans modèle. `services/immediate_reading.py` : un `ReaderProcess` par processus de l'API, une lecture à la fois, un temps maximum, puis `chunk()` avec un compteur simple.
- `services/attachments.py` : en-tête `X-Attachment-Reading`, absent = `immediate` : aucun client n'indexe sans le demander. Lecture entre le contrôle du corps et la transaction ; le document naît `indexed` (prêt), ses extraits dans la même transaction.
- `services/search.py` : `immediate_passages` (tout, ou les mots puis le début). `routes/agents.py` : vecteur calculé seulement s'il reste une base ou un fichier indexé ; notice `attachments_partly_read`.
- `POST /knowledge-bases/{kb_id}/documents/from-attachment` (`conversation_id`, `attachment_id`) : même porte que le dépôt ordinaire (`kb:write`), puis le dépôt ordinaire.

## Interface

- `AttachmentLevel` : le niveau est le bouton. `Attachments` : échéance, menu « Garder », « Retirer ». Image : lecture longue annoncée.

## Conformité constitution

II et III (tests d'abord, modèle factice), V, VI (`lib/api.ts` avec les schémas), VII (aucune table ni dépendance), X et XI (RLS, test de fuite), XII (extraits délimités comme avant).
