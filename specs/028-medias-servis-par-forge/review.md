# Revue de la spec 028 : images et pages de PDF montrées par Forge

**Verdict : prête.** Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours au navigateur sur le vrai serveur.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_previews_maker.py::test_formats`, `test_preview_child.py::test_made_offline`, `test_preview_ingestion.py::test_only_illustrated_documents` | Prouvé |
| AC-2 | `test_trapped_images`, `test_preview_serving.py::test_headers` | Prouvé |
| AC-3 | `test_bounds`, `test_child_incidents`, `test_never_fails_the_document`, `test_in_error_has_none` | Prouvé |
| AC-4 | `test_storage_counted`, `test_personal_volume_counted`, `test_preview_functions.py` | Prouvé |
| AC-5 | `test_preview_deletion.py` (chaque cause, dossier temporaire, supprimé pendant la fabrication), `test_read_again_replaces` | Prouvé |
| AC-6 | `test_preview_backfill.py`, `test_previews_wait_for_every_reading` | Prouvé |
| AC-7 | `test_source_preview.py`, `Passage.test.tsx` ; vu au navigateur (photo, page scannée) | Prouvé |
| AC-8 | `test_gallery.py`, `Gallery.test.tsx` ; vu au navigateur | Prouvé |
| AC-9 | `test_thumbnail_of_image_only`, `Attachments.test.tsx` ; vu au navigateur | Prouvé |
| AC-10 | `test_preview_leaks.py::test_nowhere_else` | Prouvé |
| AC-11 | `test_same_messages_reserve_and_cost`, `test_written_images_stay_text`, `Answer.test.tsx` | Prouvé |
| AC-12 | `test_preview_rights.py::test_who_sees_what`, `test_route_protection.py` | Prouvé |
| AC-13 | `test_rights_read_again`, `test_deleted_file`, `Passage.test.tsx` (source rouverte, son message sans image) | Prouvé |
| AC-14 | `test_drive_has_none` | Prouvé |
| AC-15 | `test_unfiltered_reads`, `test_preview_rows.py`, `tests/db/test_isolation.py` | Prouvé |
| AC-16 | `test_no_copy_and_read_again`, `test_only_an_identifier`, `usePreview.test.tsx` | Prouvé |
| AC-17 | `test_preview_logs.py`, `previewLabel.test.ts` | Prouvé |
| AC-18 | `test_same_messages_reserve_and_cost`, `test_reading_costs_nothing` | Prouvé |
| AC-19 | `Gallery.test.tsx`, `PreviewDialog.test.tsx`, `Attachments.test.tsx` ; parcours à 1 280 et 360 px ([captures](captures/)) | Prouvé, sauf un vrai lecteur d'écran |

Gardes vues rouges puis restaurées : `nosniff` retiré, contrôle du droit retiré de la route, `viewable` retiré de la galerie.

## Parcours au navigateur

Vrai serveur, vraie base (jetable), vrai lecteur Docling ; modèles et calcul des vecteurs factices. Images et PDF scanné fictifs. 1 280 px clair, 360 px sombre.

- Déposer, joindre, agrandir, défiler dans la fenêtre au clavier, fermer par Échap, parcourir la galerie aux flèches, ouvrir chaque source : tout marche, et le focus revient au bouton.
- Image de 5 000 × 220 et de 300 × 4 000 : proportions gardées, aucune page qui défile à l'horizontale. Aucune erreur dans la console, aucune requête hors de Forge.
- Quatre images et PDF déposés ensemble, prêts en moins de 2 minutes, premier démarrage du lecteur compris.
- Une image est à l'écran moins de 1,1 seconde après l'ouverture de sa source, trois vignettes moins de 1,5 seconde après la réponse. Ce sont des bornes lues sur les captures, pas une mesure ; la galerie de 8 n'a pas été chronométrée.
- Un nom avec une balise et un caractère qui inverse la lecture est refusé dès le dépôt dans une base (règle de la 004). Son affichage est prouvé par les tests et la page de démonstration.

## Pas vu au navigateur

- La page de travers du PDF scanné et un nom très long. Une photo prise de côté est remise droite (`test_trapped_images`) ; une page numérisée de travers reste de travers, comme dans l'original.
- Le rattrapage : prouvé par ses tests, pas joué sur une base de démonstration.
- Un vrai lecteur d'écran : seuls les rôles et les noms accessibles sont vérifiés.

## À savoir

- Les documents déjà lus n'ont pas d'image avant le rattrapage ([commandes](../../docs/commandes.md#aperçus-des-images-et-des-pdf)).
- Écart de forme avec le plan : la galerie est placée par les écrans, et non par `Answer` (Journal, phase 6).

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
