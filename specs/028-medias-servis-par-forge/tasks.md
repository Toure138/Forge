# Tâches : spec 028 — Images et pages de PDF montrées par Forge, à partir de ses propres aperçus

**État** : phase 1 faite (T001 à T004). 27 tâches en 7 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0023](../../docs/adr/0023-apercus-servis-par-forge.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Six, toutes de sécurité.
- **Interdits** : un nom de document ou de fichier joint, un passage, un texte reconnu, une question, une réponse ou une image dans un journal, une erreur ou une trace ; une entrée d'audit pour une image vue ; un aperçu, une image ou un original envoyé à un modèle ; une image chargée depuis une adresse reçue (`<img src>` vers le serveur, adresse d'une réponse) ; un aperçu d'un document Drive ; une raison d'erreur de document nouvelle ; un appel à un vrai modèle ou au vrai Google ; une lecture de la base `forge` ; `dangerouslySetInnerHTML`. L'agent ne modifie jamais `.env`.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_route_protection.py`, `tests/route_requests.py` et `evaluations/test_surface.py` parmi ses tests.
- **Données** : Acme, Globex, Carole (Membre, Lecteur de « Chantiers »), Dave (Invité, « Suivi chantier » d'Alice partagé avec lui), Alice (Admin, non membre de « Chantiers »), Gina (Membre de Globex) ; « photo-tableau-blanc.jpg », « plan-étage.png », « Rapport visite.pdf » (12 pages), « croquis.jpg » joint, « Relevé.pdf » de Drive (spec, exemples). Images et PDF fictifs fabriqués par les tests ; modèles, lecteur et vecteurs factices, faux Google, horloge factice.
- **Branche** : `feat/028-medias-servis-par-forge`, partie de `feat/017-fichiers-joints` terminée. Migration `0023_document_previews`.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0023_document_previews` : table, colonnes, politiques.
  - **Contenu** — Plan P1 : `document_previews` (colonnes, CHECK de taille, de JPEG et de dimensions, clé en cascade vers `documents`, unique par page et genre, `STORAGE EXTERNAL`, RLS forcée, `app_org_isolation` de `forge_app` avec l'`EXISTS` sur `documents`, `worker_org_isolation`, droits) ; `documents.preview_bytes`, `previews_made_at` et leurs CHECK ; `ck_ingestion_jobs_kind` avec `previews`. Descente : travaux `previews` supprimés, table et colonnes retirées.
  - **Tests** — (S) `tests/db/test_preview_rows.py` (Globex ne lit rien d'Acme ; Alice et une autre personne d'Acme ne lisent aucun aperçu du fichier joint de Carole, Carole oui ; un aperçu de base se lit comme son document ; `forge_app` n'insère, ne modifie ni ne supprime ; worker sous Globex : rien ; un contenu qui n'est pas un JPEG, de plus de 1 Mio ou trop grand pour son genre est refusé ; un document Drive avec `preview_bytes` refusé ; supprimer le document emporte ses aperçus) ; `tests/db/test_isolation.py` ; `test_db_roles.py` ; `tests/db/test_migrations.py::test_0023_previews_and_downgrade`.
  - **Fichiers** — `migrations/versions/0023_document_previews.py`, `app/db/tables.py`.
  - **Garde** — politique de `document_previews` rendue à l'organisation seule.
  - **FR-9, FR-18, FR-23. AC-5, AC-15.**
- [x] **T002** `backend` — Les deux fonctions redéfinies.
  - **Contenu** — `app_claim_ingestion_job` (même signature : fichiers joints, documents, contexte, puis aperçus) ; `app_organization_attachment_bytes()` (somme `size_bytes + preview_bytes`) et `SELECT (preview_bytes)` pour `forge_expiry` ; liste blanche des fonctions `SECURITY DEFINER` relue ; descente vers les définitions de 0022.
  - **Tests** — (S) `tests/db/test_preview_functions.py` (réservation : un travail `previews` passe après 500 documents en attente, un fichier joint et une reprise de contexte ; somme : aperçus des fichiers joints de l'organisation active comptés, Globex exclu ; `forge_expiry` ne lit ni nom ni contenu) ; `test_db_roles.py` ; `test_migrations.py` (descente).
  - **Fichiers** — `migrations/versions/0023_document_previews.py`.
  - **FR-8, FR-10. AC-4, AC-6, AC-15.**
- [x] **T003** `backend` [P] — Limites et Pillow directe.
  - **Contenu** — `uv add "pillow>=13.0.0"` (version déjà verrouillée : rien n'est téléchargé ; noter au Journal la sortie de `uv`) ; réglages de P2 avec leur validateur ; `.env.example` (lignes commentées).
  - **Tests** — `tests/test_config.py::test_preview_limits` (valeurs par défaut ; une valeur plus basse acceptée ; une valeur plus haute refusée sans la valeur dans le message).
  - **Fichiers** — `backend/pyproject.toml`, `backend/uv.lock`, `app/core/config.py`, `.env.example`.
  - **FR-6. AC-3.**
- [x] **T004** `backend` — Le contrat, des deux côtés.
  - **Contenu** — `PreviewRef`, `SourcePreview`, `GalleryItem`, `GalleryBlock`, `AttachmentPreview` ; `AnswerBlocks` discriminée par `kind` ; `CitationView.preview` ; `Attachment.preview` ; code `preview_not_found` ; `lib/api.ts` (types, `fetchPreview` avec `cache` dans `RequestOptions`) ; `lib/errors.ts`.
  - **Tests** — `tests/test_preview_schemas.py` (`image` présent si et seulement si `available` ; galerie de 1 à 8 entrées, `more` positif, aucun champ de nom ni d'adresse ; au plus une galerie, en dernier ; dix graphiques et une galerie acceptés ; onze graphiques refusés) ; `lib/api.test.ts` « aperçu : adresse fixe et identifiant seul ; identifiant en forme d'adresse : aucune requête ; réponse d'un autre type refusée » ; `lib/errors.test.ts`.
  - **Fichiers** — `schemas/previews.py`, `schemas/answer_blocks.py`, `schemas/search.py`, `schemas/attachments.py`, `schemas/errors.py`, `lib/api.ts`, `lib/errors.ts`.
  - **FR-14, FR-21. AC-8, AC-16.**

**Fin de phase 1** — commit et push.

## Phase 2 — Fabriquer

- [x] **T005** `backend` — Refaire une page ou une image en aperçu.
  - **Contenu** — `app/ingestion/previews.py` (plan P3) : PDF par pdfium, images par Pillow au seul lecteur de leur type, contrôle des pixels dans l'en-tête, première image d'une animation, orientation, transparence, reconstruction par `Image.frombytes`, JPEG 80 puis 60, vignettes, bornes, inventaire et raisons fermées.
  - **Tests** — (S) `tests/ingestion/test_previews_maker.py` : `::test_formats` (PDF de 3 pages : 3 aperçus sans vignette ; TIFF de 2 pages : 2 et 2 ; PNG et JPEG : 1 et 1 ; DOCX refusé) ; `::test_trapped_images` (PNG suivi de HTML et d'un script ; JPEG avec position GPS, auteur, commentaire, profil ICC et orientation 6 ; PNG animé : sortie JPEG seule, sans segment EXIF, XMP, ICC ni commentaire, rien après `FF D9`, sens corrigé, une seule image) ; `::test_bounds` (en-tête PNG de 101 Mpx sur quelques octets : sauté sans décodage ; limite de poids baissée : `too_heavy` ; total : `document_limit` ; durée dépassée : `time_limit` ; image tronquée : `unreadable`, les autres pages faites).
  - **Fichiers** — `app/ingestion/previews.py`.
  - **Garde** — aperçu enregistré depuis l'image transposée, sans reconstruction (EXIF présent).
  - **FR-1, FR-2, FR-5, FR-6. AC-1, AC-2, AC-3.**
- [x] **T006** `backend` — L'opération `previews` de l'enfant de lecture.
  - **Contenu** — Plan P4 : requête et réponse JSON strictes, `ReaderProcess.previews`, `decode_previews_reply`, `previews.collect` (chemins calculés par le parent, tailles, marqueurs JPEG, pages, doublons), dossier `previews-<hex>`, purge des dossiers de plus d'une heure (`OriginalStore.purge_staging`).
  - **Tests** — (S) `tests/ingestion/test_preview_child.py` : `::test_made_offline` (vrai enfant avec le lecteur factice : aperçus d'un PNG et d'un PDF, aucune connexion ; un fabricant qui tente une connexion est bloqué et compté) ; `::test_answer_checked` (réponses malformées, page hors du document, taille annoncée fausse, fichier qui n'est pas un JPEG, chemin dans la réponse ignoré : tout est refusé) ; `::test_staging_purged` (dossier de plus d'une heure supprimé, récent gardé).
  - **Fichiers** — `app/ingestion/reader_process.py`, `app/ingestion/previews.py` (`collect`), `app/services/storage.py`.
  - **Garde** — parent qui accepte un fichier sans le contrôle JPEG.
  - **FR-4, FR-23. AC-1, AC-2, AC-5.**
- [x] **T007** `backend` — Les aperçus dans la lecture d'un document.
  - **Contenu** — Plan P5 : étape `_make_previews` du worker sous `_guarded` (délai, arrêt forcé, enfant remplacé), `write_result(previews=…)` (suppression des anciens, insertion, `preview_bytes`, `previews_made_at`), `fail` qui retire les aperçus, événements `previews_made` et `previews_none`.
  - **Tests** — `tests/ingestion/test_preview_ingestion.py` : `::test_only_illustrated_documents` (PDF, TIFF, PNG, JPEG déposés et joints : aperçus ; DOCX, XLSX, texte, HTML, document Drive : aucun) ; `::test_never_fails_the_document` (fabrication factice de plus de 2 minutes, enfant planté, réponse refusée : document « indexé », passages cherchables, aucun aperçu, aucune raison d'erreur nouvelle ; « no_text », « en erreur » et contenu dangereux : aucun aperçu) ; `::test_read_again_replaces` (relecture : anciens identifiants partis, nouveaux écrits).
  - **Fichiers** — `app/ingestion/worker.py`, `app/ingestion/jobs.py`.
  - **FR-4, FR-5, FR-7, FR-9. AC-1, AC-3, AC-5.**
- [x] **T008** `backend` — Le plafond et le volume personnel.
  - **Contenu** — Plan P5 (place vérifiée à l'écriture) et P6 (`used_storage`, volume personnel de la 017).
  - **Tests** — `test_preview_ingestion.py::test_storage_counted` (organisation proche du plafond : aperçus comptés, dépôt suivant refusé au même seuil qu'avec des originaux ; aperçus qui ne tiennent pas : document prêt sans aucun aperçu, `previews_none` `storage_full` ; fichier joint image : volume de Carole augmenté de ses aperçus, refus `personal_volume_full` si plein ; aucun dépôt refusé pour des aperçus pas encore faits).
  - **Fichiers** — `app/ingestion/jobs.py` (`_store_previews`), `app/services/documents.py`, `app/services/attachments.py`.
  - **FR-8. AC-4.**
- [x] **T009** `backend` — Supprimer réellement, pour chaque cause.
  - **Contenu** — Aucune suppression à coder (cascade, P1) ; vérification de chaque chemin et du dossier temporaire.
  - **Tests** — (S) `tests/api/test_preview_deletion.py` : `::test_each_cause` (suppression du document, relecture, suppression de « Chantiers », du fichier joint, de sa conversation, expiration à 366 jours, « Tout supprimer », départ de Carole : lecture sans filtre de toutes les tables d'Acme sans aucun aperçu ni `preview_bytes` restant, demande par l'ancien identifiant : 404 `preview_not_found`) ; `::test_staging_never_served` (dossier laissé par un enfant tué : aucun identifiant, purgé à une heure) ; `::test_deleted_while_read` (document supprimé pendant la fabrication : rien écrit, dossier effacé).
  - **Fichiers** — aucun, ou correctifs dans `jobs.py`, `worker.py`.
  - **FR-9. AC-5.**

**Fin de phase 2** — commit et push.

## Phase 3 — Rattraper

- [x] **T010** `backend` — La commande de l'exploitant.
  - **Contenu** — `app/ingestion/preview_backfill.py` (`status`, `enqueue --organization <id> [--limit N]`, rôle `forge_worker`, nombres seulement).
  - **Tests** — `tests/ingestion/test_preview_backfill.py::test_enqueue_and_status` (documents illustrés indexés sans aperçu, fichier joint compris ; Drive, DOCX, déjà faits, déjà en file : laissés ; rejouée : rien de plus ; sortie sans nom).
  - **Fichiers** — `app/ingestion/preview_backfill.py`.
  - **FR-10. AC-6.**
- [x] **T011** `backend` — Le worker traite les travaux `previews`.
  - **Contenu** — Plan P7 : `jobs.start_previews`, `jobs.write_previews` (`indexed_at` inchangé, place, travail supprimé), branche `previews` de `Worker._process`, original absent.
  - **Tests** — `test_preview_backfill.py::test_twice_once` (deux passages : chaque original conservé reçoit ses aperçus une fois, l'original détruit aucun et n'est plus repris ; passages, vecteurs, termes de recherche et citations identiques à un instantané ; un nouveau dépôt en attente lu avant les travaux de rattrapage ; document relu pendant le travail : rien écrit).
  - **Fichiers** — `app/ingestion/jobs.py`, `app/ingestion/worker.py`.
  - **FR-10, FR-27. AC-6.**

**Fin de phase 3** — commit et push.

## Phase 4 — Servir et montrer

- [x] **T012** `backend` — La route qui sert une image.
  - **Contenu** — Plan P8 : `app/services/previews.py` (`viewable`, `serve`), `app/api/routes/previews.py`, en-têtes fermés, aucune entrée d'audit.
  - **Tests** — (S) `tests/api/test_preview_serving.py` : `::test_headers` (Carole : `image/jpeg`, `nosniff`, CSP `default-src 'none'; frame-ancestors 'none'; sandbox`, `Cache-Control: no-store, private`, CORP `same-origin`, `Referrer-Policy`, `inline; filename="apercu.jpg"` quel que soit le nom du document) ; `::test_no_copy_and_read_again` (deux demandes de la même image, droit retiré entre les deux : la seconde refusée) ; inventaires de routes.
  - **Fichiers** — `app/services/previews.py`, `app/api/routes/previews.py`, `app/main.py`.
  - **Garde** — réponse sans `nosniff` ni CSP.
  - **FR-21, FR-22, FR-23, FR-25. AC-2, AC-16.**
- [x] **T013** `backend` — Les droits de chaque image.
  - **Tests** — (S) `tests/api/test_preview_rights.py` : `::test_who_sees_what` (Carole, Dave, Alice, Gina × aperçu et vignette de « plan-étage.png », de « croquis.jpg » joint par Carole, identifiant inconnu : seule Carole reçoit ; Dave : 403 du téléchargement de l'original, identique que l'aperçu existe ou non ; Alice : 403 `not_a_knowledge_base_member` journalisé pour la base, 404 pour le fichier joint ; Gina : 404 identique à l'identifiant inconnu ; Membre d'Acme non membre de la base : 404 ; aucun contrôle ne teste un nom de rôle) ; `::test_rights_read_again` (accès retiré, document supprimé : refus ; accès rendu : image ; Carole passée Invitée : ses fichiers joints oui, « Chantiers » non ; conversation devenue invisible : 404).
  - **Fichiers** — `app/services/previews.py` (correctifs).
  - **Garde** — route sans `knowledge_bases.authorize`.
  - **FR-18, FR-19, FR-20. AC-12, AC-13.**
- [x] **T014** `backend` — « Voir la page » dans la vue d'une source.
  - **Contenu** — Plan P9 : `CitationView.preview` dans `open_citation` et dans le chemin des fichiers joints de la 017 ; rien pour une source de workflow.
  - **Tests** — (S) `tests/api/test_source_preview.py` : `::test_view_the_page` (photo et page 7 : aperçu disponible ; DOCX : `null` ; page sans aperçu : `unavailable` ; dans une réponse de `rag`, de « Suivi chantier », de l'Analyste et dans une conversation relue ; Dave : `null`) ; `::test_drive_has_none` (« Relevé.pdf » et une image Drive : `null` pour Carole qui peut l'ouvrir et pour une personne qui ne le peut pas, vues identiques au lien près ; faux Google : aucune requête d'image).
  - **Fichiers** — `app/services/conversations.py`, `app/services/previews.py`.
  - **FR-11, FR-12, FR-18, FR-20. AC-7, AC-14.**
- [x] **T015** `backend` — La galerie.
  - **Contenu** — Plan P10 : `app/services/galleries.py` ; branchée dans `_append_exchange` (flux et `invoke` de `rag` et des agents configurés), dans l'Analyste et dans la relecture de la 014.
  - **Tests** — (S) `tests/api/test_gallery.py` : réponse qui cite deux fois la photo, une fois le plan et une page du PDF : deux vignettes dans l'ordre de leur première source, avec leurs numéros, sans page de PDF ; 10 images citées : 8 et `more = 2` ; réponse « non trouvé », sans image citée, arrêtée, en erreur : aucune galerie ; aucune adresse, aucun nom, aucun texte dans le bloc ; rien en base ; relecture : refaite avec les droits du moment (Carole retirée de la base : plus de galerie) ; Dave : aucune galerie.
  - **Fichiers** — `app/services/galleries.py`, `app/api/routes/agents.py`, `app/api/analysis_runs.py`, `app/services/conversation_reading.py`.
  - **Garde** — galerie sans `previews.viewable`.
  - **FR-13, FR-14, FR-20. AC-8.**
- [x] **T016** `backend` [P] — La vignette d'un fichier joint.
  - **Tests** — `tests/api/test_attachment_previews.py::test_thumbnail_of_image_only` (« croquis.jpg » prêt : `preview` avec vignette et page ; PDF joint prêt : `null` ; image en attente : `null`).
  - **Fichiers** — `app/services/attachments.py`.
  - **FR-15. AC-9.**

**Fin de phase 4** — commit et push.

## Phase 5 — Sécurité

- [x] **T017** `backend` — Nulle part ailleurs, aucune fuite.
  - **Tests** — (S) `tests/api/test_preview_leaks.py` : `::test_nowhere_else` (assistant, résultat et texte à valider d'un workflow, source d'un workflow, liste des documents, recherche directe, envoi d'un résultat vers Google par le faux Google : aucun identifiant d'aperçu connu dans les réponses ni dans ce qui est envoyé) ; `::test_unfiltered_reads` (lecture sans filtre au nom de Globex et d'une autre personne d'Acme, par l'API et par le worker : aucun aperçu du fichier joint de Carole ni d'Acme).
  - **FR-16, FR-18. AC-10, AC-15.**
- [x] **T018** `backend` [P] — Le modèle ne voit rien de plus, et rien ne coûte.
  - **Tests** — (S) `tests/api/test_preview_model.py` : `::test_same_messages` (sources illustrées, standard et confidentielles : messages au modèle factice identiques, au caractère près, à un instantané pris avant la branche, sans image) ; `::test_written_images_stay_text` (exemple 5 et un faux bloc « galerie » écrit dans un document, une question et une réponse : aucun bloc de plus que la galerie du serveur, texte inchangé) ; `::test_same_reserve_and_cost` (même question avant et après les aperçus : même réserve, même nombre d'appels, même coût ; lecture, rattrapage et affichage ne comptent rien).
  - **FR-17, FR-27. AC-11, AC-18.**
- [x] **T019** `backend` [P] — Les journaux.
  - **Tests** — (S) `tests/api/test_preview_logs.py` : noms de documents et de fichiers joints, textes reconnus, questions et réponses reconnaissables, nom avec une balise et un caractère qui inverse la lecture ; pour chaque action de la spec (fabrication réussie, sautée et refusée, rattrapage et sa commande, service réussi et chaque refus, vue d'une source, galerie, liste des fichiers joints) : absents des journaux (DEBUG et journal des requêtes compris), des messages d'erreur et des traces ; adresse demandée faite d'identifiants ; journal d'audit d'Acme sans entrée pour une image vue ; refus journalisés sans nom ; entrée d'usage d'une question inchangée.
  - **FR-25, FR-26. AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Interface

- [x] **T020** `frontend` — Charger, montrer et agrandir une image.
  - **Contenu** — `features/previews/usePreview.ts`, `PreviewImage.tsx`, `PreviewDialog.tsx`, `previewLabel.ts` (plan P12).
  - **Tests** — `usePreview.test.tsx` (chaque montage redemande ; seule `/api/previews/<uuid>` est appelée, avec l'organisation et `no-store` ; identifiant en forme d'adresse : aucune requête ; `Blob` révoqué et requête annulée à la fermeture ; refus : code rendu) ; `PreviewDialog.test.tsx` (« Agrandir » ouvre, redemande l'image, défile dans sa zone, « Fermer » et Échap, focus rendu au bouton) ; `previewLabel.test.ts` (« Page 3 de « Rapport visite.pdf » », « Image « plan-étage.png » », « Image 2 sur 5 de la galerie » suivi du nom ; balise en texte, caractère invisible rendu visible).
  - **Fichiers** — `features/previews/*`.
  - **FR-21, FR-22, FR-24, FR-28. AC-16, AC-17, AC-19.**
- [x] **T021** `frontend` — « Voir la page » dans la vue d'une source.
  - **Tests** — `Passage.test.tsx` « photo et page 7 au-dessus du passage, avec Agrandir ; DOCX comme avant ; page sans aperçu : « Aperçu indisponible pour cette page. » ; image refusée : la source est rouverte et son message (« accès retiré », « document supprimé ») s'affiche, sans image ; place réservée, focus inchangé à l'arrivée de l'image ».
  - **Fichiers** — `features/chat/Passage.tsx`, `features/chat/useCitationViewer.ts`.
  - **FR-11, FR-12, FR-20, FR-28. AC-7, AC-13, AC-19.**
- [x] **T022** `frontend` [P] — La galerie sous la réponse.
  - **Tests** — `Gallery.test.tsx` (vignettes avec leur numéro, flèches, un seul arrêt de tabulation, Entrée ouvre la source `n`, « 2 autres images dans les sources », textes de remplacement) ; `Answer.test.tsx` « galerie seulement après l'arrivée ; graphiques de la 027 inchangés avec une galerie ; image écrite vers `/api/previews/…` : texte, aucune requête ».
  - **Fichiers** — `features/answer/Gallery.tsx`, `features/answer/Answer.tsx`, `features/answer/answerBlocks.ts`.
  - **FR-13, FR-14, FR-17, FR-28. AC-8, AC-11, AC-19.**
- [x] **T023** `frontend` [P] — La vignette d'un fichier joint.
  - **Tests** — `Attachments.test.tsx` « image prête : vignette à côté du nom, activée au clavier, s'agrandit ; PDF joint : aucune vignette ; nom piégé en texte ».
  - **Fichiers** — `features/chat/Attachments.tsx`.
  - **FR-15, FR-28. AC-9, AC-19.**
- [x] **T024** `frontend` — La page de démonstration.
  - **Contenu** — « Voir la page », « Agrandir », galerie, vignette de fichier joint, page « sans aperçu », nom piégé, image très haute et très large ; images fictives d'un chargeur injecté, sans serveur.
  - **Tests** — `demo/Demo.test.tsx` « chaque cas s'affiche sans requête au serveur ».
  - **Fichiers** — `demo/Demo.tsx`, `demo/samples.ts`, `demo/previews.ts`.
  - **FR-28, FR-29. AC-19.**

**Fin de phase 6** — commit et push.

## Phase 7 — Documentation et clôture

- [x] **T025** `docs` — ADR-0023 accepté (écrit avec le plan) ; **ADR-0002, dixième amendement** (« 028 : images et pages de PDF en aperçus faits par Forge, servis par Forge seul ; audio et vidéo reportés avec leurs règles ») ; ADR-0003 (liste fermée : deux fonctions redéfinies) ; ADR-0005 (aperçus dans l'enfant de lecture, gardés en base) ; ADR-0022 (point 5 : aperçus comptés) ; `architecture.md` (route, table, colonnes, politique, travaux `previews`, galerie, feuille de route ligne 028) ; `conventions.md` (« jamais en image » : sauf les aperçus faits par Forge d'un document que la personne peut télécharger ; toute lecture de `document_previews` passe par `previews.viewable`) ; `docs/backend/base-de-donnees.md` ; `docs/frontend/` (aperçus, `fetchPreview`, jamais `<img src>` vers le serveur) ; `docs/commandes.md` (`preview_backfill`, limites) ; `backend/CLAUDE.md` et `frontend/CLAUDE.md` (puces « Aperçus »).
  - **Preuve** — relecture ; pas de test.
- [x] **T026** `docs` — Parcours au navigateur avec les faux modèles et le vrai lecteur local (1 280 et 360 px, clair et sombre, clavier seul, lecteur d'écran : déposer une photo et un PDF scanné, ouvrir une source, agrandir, parcourir la galerie, joindre une image, image très haute et très large, page de PDF de travers, nom très long ; mesure des durées de la spec, sans seuil bloquant ; rattrapage sur une base de démonstration ; captures), Journal.
  - **AC-19.**
- [x] **T027** `docs` — Clôture : `tasks.md`, `architecture.md` (« fait (028) »), relecture `/spec-verify 028` sans `check.ps1`.

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T005, T006, T007 | AC-11 | T018, T022 |
| AC-2 | T005, T006, T012 | AC-12 | T013 |
| AC-3 | T003, T005, T007 | AC-13 | T013, T021 |
| AC-4 | T002, T008 | AC-14 | T014 |
| AC-5 | T001, T006, T007, T009 | AC-15 | T001, T002, T017 |
| AC-6 | T002, T010, T011 | AC-16 | T004, T012, T020 |
| AC-7 | T014, T021 | AC-17 | T019, T020 |
| AC-8 | T004, T015, T022 | AC-18 | T018 |
| AC-9 | T016, T023 | AC-19 | T020, T021, T022, T023, T024, T026 |
| AC-10 | T017 | | |

## Journal

- **2026-12-29, phase 1 (T001 à T004)**. Garde de T001 vue rouge : politique rendue à l'organisation seule → `test_read_like_its_document` échoue ; migration restaurée, même empreinte sha256 (`66c6c695…`). `uv add "pillow>=13.0.0"` : « Resolved 210 packages, Checked 170 packages », rien téléchargé, deux lignes de `uv.lock`. Contrat : `AnswerBlocks` (graphiques puis une galerie) pour `rag`, l'Analyste et l'historique ; `AnswerCharts` (graphiques seuls) pour les workflows, qui ne peuvent donc pas porter de galerie (FR-16). `schemas/errors.py` inchangé : le code est une chaîne libre, posée par le service (T012).
- **2026-12-29, phase 2 (T005 à T009)**. Gardes vues rouges, fichiers restaurés à l'identique : T005, image enregistrée sans reconstruire ses pixels → le **commentaire** du JPEG passe (l'EXIF annoncé par le plan est déjà écarté par Pillow, le commentaire non) ; T006, `collect` sans contrôle du début du fichier → deux tests rouges. T007 : la lecture et la fabrication partagent `Worker._in_reader` (délai, enfant tué, connexions comptées) ; `write_result` rend `storage_full` ou `personal_volume_full` quand le document est écrit sans ses aperçus. `_set_error` retire les aperçus, donc aussi quand les tentatives sont épuisées. T009 : aucun correctif ; la demande par l'ancien identifiant (404) est prouvée en T013, avec la route. Un document supprimé reste nommé par son identifiant dans le journal d'audit (004), comme avant : ses aperçus, non.
- **2026-12-29, phase 3 (T010, T011)**. Le rattrapage reprend la forme de `context_refresh` (011). Un travail devenu sans objet est retiré avec l'événement existant `unchanged` ; des tentatives épuisées comptent comme « faites » : la commande ne les reprend plus.
- **2026-12-29, phase 4 (T012 à T016)**. Gardes vues rouges puis restaurées, mêmes empreintes : réponse sans `nosniff` (T012), route sans `knowledge_bases.authorize` (T013 : Alice et Carole retirée reçoivent l'image), galerie sans `previews.viewable` (T015 : Dave reçoit une galerie). Le service est en deux modules, `previews.py` (qui peut voir quoi) et `preview_serving.py` (la route), pour ne pas importer `conversations` en boucle ; `ILLUSTRATED` et `PreviewKind` sont dans `schemas/previews.py` : l'API ne charge aucun décodeur d'images. La galerie d'une conversation relue est calculée avant les contrôles Drive, qui rendent la connexion. Un fichier joint suit sa conversation (014) : devenu Invité, son auteur garde ceux d'un agent configuré, pas ceux de « Mes documents », comme la conversation elle-même.
- **Trouvé en route** : `test_guest_reader_is_refused_everywhere_else` était rouge depuis les specs 014, 017, 022 et 023, dont les routes manquaient à l'inventaire `OPEN_TO_GUESTS`. Les 17 routes relues une à une : la personne y agit sur ses propres conversations ou son propre compte Google ; inventaire complété, avec ses raisons. Aucun changement de droit.

### Phase 5 (2026-12-29)

- **T017 à T019** — `test_preview_leaks.py`, `test_preview_model.py` et `test_preview_logs.py`, ajoutés à `SECURITY`. Aucun défaut trouvé : les messages reçus par le modèle, le nombre d'appels, le coût et l'entrée du journal sont les mêmes avant et après la fabrication des aperçus (flux, agent configuré, Analyste ; standard et confidentiel).
- **T018** — la comparaison se fait dans le même test, avant puis après les aperçus, et non avec un instantané écrit avant la branche : elle prouve la même chose sans fichier à tenir à jour.
- **Listes fermées** — `test_kb_admin.py` (une source d'un PDF lu avant les aperçus dit « indisponible ») et `evaluations/test_surface.py` (la route de la 028). `test_kb_permission_matrix.py` relancé : vert.

### Phase 6 (2026-12-29)

- **T020** — « Agrandir » et la fenêtre sont dans `PreviewDialog.tsx` (`EnlargeButton`), qui garde aussi le focus à rendre. Un chargeur injecté (`PreviewLoader`) sert à la page de démonstration.
- **T021** — une image refusée fait relire la source **une seule fois** : si la source est toujours donnée, le passage reste, avec « Aperçu indisponible pour cette page. ». Sans cette borne, un refus qui dure ferait relire sans fin.
- **T022** — écart de forme avec le plan : `Gallery` est placée sous la réponse par les trois écrans qui la reçoivent (Discussion, conversation relue, Analyste), et non par `Answer`. Elle a besoin de l'organisation et des noms des sources, que `Answer` ignore, et `Answer` était à 1 100 octets de sa limite de poids. Comportement identique.
- **T024** — `demo/Previews.tsx` et `demo/previewSamples.ts`.

### Phase 7 (2026-12-29)

- **T025 à T027** — documentation à jour, parcours au navigateur et relecture dans [review.md](review.md). Le `check.ps1` complet se lance une seule fois, à la fin de la série.
