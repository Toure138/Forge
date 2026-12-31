# Revue de la spec 047 : lire un fichier tout de suite, sans l'indexer

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_immediate_attachments.py` : huit formats, deux questions, service d'embeddings en panne, sans worker, file vide, aucun vecteur | Prouvé |
| AC-2 | `B/ingestion/test_light_reader.py`, `test_a_file_not_read_leaves_nothing` ; le vrai processus isolé dans `test_in_its_real_child_process` | Prouvé |
| AC-3 | Petit fichier entier ; 9 000 lignes : la ligne demandée est trouvée et la part lue annoncée | Prouvé |
| AC-4 | Le numéro de ligne est une colonne du passage cité, CSV et Excel | Prouvé |
| AC-5 | `F/features/chat/Attachments.test.tsx` : photo et document scanné | Prouvé |
| AC-6 | `test_after_its_end_nothing_is_left_even_unswept`, `B/ingestion/test_conversation_expiry.py`, `B/db/test_immediate_reading.py` | Prouvé |
| AC-7 | `B/api/test_keep_attachment.py`, `F/features/chat/Attachments.test.tsx` | Prouvé |
| AC-8 | Tests au clavier ; parcours au navigateur à 1 440 et 360 px, thème clair, sans débordement | Prouvé, thème sombre non parcouru |
| AC-9 | `test_only_its_owner`, `test_an_instruction_in_the_file_is_only_data`, `B/db/test_immediate_reading.py`, `test_db_roles.py` | Prouvé |

## Limites connues

- Toutes les réponses viennent d'un faux modèle : la qualité avec un vrai modèle n'est pas mesurée.
- Le total d'une colonne est encore écrit par le modèle. Le calcul exact et ses lignes retenues viennent avec la 048.
- Avant un gros fichier, les extraits sont choisis par les mots de la question : une question formulée autrement peut manquer sa ligne. La part lue est toujours annoncée.
