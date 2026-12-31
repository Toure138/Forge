# Plan de la spec 053

## Vérifié avant d'écrire (2026-12-31)

`drive.readonly` (006) suffit pour lister, chercher et lire. `files.list` : `name contains` ne cherche qu'au début des mots, l'apostrophe et la barre oblique inverse se protègent par `\` ([guide](https://developers.google.com/workspace/drive/api/guides/search-files)). `documents.origin` accepte déjà tout objet JSON. `forge_app` ne peut pas modifier un document : la **migration 0047**, réversible, lui donne `origin` et `updated_at`, et une politique restrictive le limite aux fichiers joints par la personne qui ont déjà une origine. Un fichier expiré est supprimé : on ne relit que ce qui est encore là.

## P1. Drive (`app/drive/client.py`)

- `list_files(place, limit)` : une demande, au plus 200 entrées, `place` fermé : récents, partagés, dossier, nom. Une apostrophe ne sort jamais de la valeur.
- Rien d'autre ne parle à Google. Journal : les opérations fermées de la 006.

## P2. Service `app/services/drive_files.py`

- `browse` : dossiers et fichiers, avec le motif de ceux qui ne se lisent pas.
- `take` : fiche, contrôles, lecture ou export, en mémoire, bornés à la taille d'un fichier joint ; puis le chemin d'un fichier joint. Le jeton est celui de la personne (`DriveConnections.answer`).
- `require_open(engine, ctx, conversation_id)` : les fichiers Drive de la discussion, demandés à Drive avec `LiveChecks` (cache de la 006, 5 minutes). Refus franc : fichiers retirés, 409 `drive_file_removed`. Doute : 409 ou 503 de la 006, rien d'effacé.

`LiveChecks` retient les refus francs (`refused`), à part des doutes.

## P3. Où les droits sont vérifiés

| Lecture | Moyen |
|---|---|
| Question (`rag`, assistant, « Forge ») | `require_open` avant toute dépense |
| Calcul rouvert, téléchargement | `require_open` |
| Source d'une réponse | le contrôle des documents Drive des bases (`drive_check`) |
| Réponses citées ailleurs (`answer_access`) | l'identifiant du fichier rejoint le contrôle existant |
| Aperçus, « Garder dans une base » | jamais pour ces fichiers |

## P4. API

| Méthode | Chemin | Permission |
|---|---|---|
| GET | `/drive/files?location=&id=&name=` | `drive:connect` quelque part, comme `/drive/folders` |
| POST | `…/attachments/drive` (les trois départs) | `attachments:add` et `drive:connect` |
| POST | `/conversations/{id}/attachments/{id}/refresh` | `attachments:add` |

- `DriveOrigin` : `source: "google_drive"`, `file_id`, `name`, `modified_at`, `version`, `taken_at`. `PublicOrigin` gagne `dataset_id` et `file_id`, absents des anciens fichiers, qui ne se relisent pas.
- `refresh` rend `{changed, attachment}`. Même contenu (empreinte de 006 pour un paquet Office, sinon SHA-256) : l'heure de consultation change, rien d'autre, pas même l'échéance. Sinon l'ancien est supprimé et le nouveau ajouté dans **la même transaction**.
- Refus : 404 `drive_file_not_found` ; 409 `drive_file_removed`, `attachment_not_refreshable`, `attachment_from_drive` ; 413 et 422 des fichiers joints.

## P5. Interface

- `features/drive/DriveFiles.tsx` : fenêtre `PickDialog`. « Outils », « Applications ».
- Liste des fichiers : « Relire la source », résultat annoncé.
- Connexion : dans une fenêtre à part, comme Gmail ; la discussion reste.

## Conformité constitution

- XI : droits Drive de la personne, avant le modèle. XII : aucun outil donné à `rag`. X : aucune table nouvelle. VII : aucune dépendance. [ADR-0042](../../docs/adr/0042-un-fichier-drive-dans-une-discussion.md).
