# Revue de la spec 048 : calculer sur un fichier joint, et lire une photo

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 à AC-7 | `B/api/test_attachment_calculations.py`, `B/calculation/`, `B/api/test_choices.py` ; `F/features/chat/Calculations.test.tsx`, `useChat.test.tsx` | Prouvé |
| AC-8 | `B/api/test_photo_readings.py` (offre sans appel, un seul appel, doutes du modèle et de Forge, total après correction) ; `F/features/chat/PhotoReading.test.tsx`, `Attachments.test.tsx` | Prouvé |
| AC-9 | `test_a_photo_becomes_a_table_to_check` : 1 568 px, aucune information cachée ; `B/ingestion/test_light_reader.py` : dans le vrai processus isolé | Prouvé |
| AC-10 | `test_what_the_model_says_is_bounded_and_commands_nothing`, `test_refused_before_any_call`, `test_nothing_is_kept_nor_logged`, `test_route_protection.py`, `test_db_roles.py` | Prouvé |
| AC-11 | Tests au clavier ; parcours au navigateur à 1 440 px (clair) et 360 px (sombre), sans débordement | Prouvé |

## Écart avec le plan

- La photo est réduite dans le processus isolé de lecture (celui de la 047), et non dans l'API : une image piégée n'est jamais décodée par l'API. Il n'y a donc pas de `services/photo_reading.py` ; la route est `api/routes/photo_readings.py`.

## Limites connues

- Toutes les réponses viennent d'un faux modèle. La qualité de lecture d'une vraie écriture n'est pas mesurée : un appel réel demande l'accord de l'utilisateur.
- Le format envoyé à Anthropic, OpenAI et Google a été vérifié hors ligne, sans appel.
- Forge ajoute ses propres doutes seulement dans une colonne de montants. Un nom mal lu et non signalé par le modèle reste à l'œil de la personne, la photo à côté.
- Le coût maximum d'une question simple avec un tableau joint (2,21 $ dans la démonstration) est un plafond très au-dessus du coût courant, et il inquiète. À revoir dans la 049.
