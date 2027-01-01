# ADR-0045 : un Google Sheets se crée par Drive, comme un Google Docs

- **Statut** : accepté (2027-01-01)
- **Modifie** : [ADR-0018](0018-envoi-vers-google-fichiers-crees-par-forge.md), points 3 et 6

## Contexte

Le 30 décembre 2026, avec un vrai compte Google, deux envois vers Google Sheets ont été refusés en 0,3 seconde (`export_refused`). Six secondes plus tard, le même résultat partait vers Google Docs avec la même autorisation.

Google Docs passe par l'API Drive ; Google Sheets passait par l'API Sheets. Dans la console Google, chaque API s'active à part, et le guide d'installation ne demande que celle de Drive. L'ADR-0018 annonçait pourtant qu'aucune action n'était nécessaire dans la console.

Le corps du refus n'est jamais journalisé : cette cause est donc **déduite, pas lue**. L'autre cause possible, un tableau que l'API Sheets refuserait, disparaît aussi avec la décision ci-dessous.

## Décision

1. Forge écrit un fichier Excel (`services/spreadsheet_file.py`) et Drive le convertit en Google Sheets, par le même appel `files.create` que pour un Google Docs.
2. L'API Sheets n'est plus appelée : `sheets.googleapis.com` sort de `GOOGLE_HOSTS`.
3. Toujours `drive.file`, toujours une seule demande, sans nouvel essai.
4. Jamais de formule : chaque texte est écrit comme un texte dans le fichier, et un texte qui commence par `=`, `+`, `-` ou `@` porte en plus la marque `quotePrefix`.

## Écarté

- **Demander d'activer l'API Sheets** : une étape de plus pour chaque installation, et un échec obscur pour qui l'oublie.
- **Envoyer un CSV** : un seul onglet, et Google y lirait les formules.

## Conséquences

- Une cellule de plus de 32 767 caractères est refusée (`result_too_large`), jamais coupée.
- La conversion par le vrai Google reste à constater, avec l'accord de l'utilisateur : `tests/live/test_result_export_live.py`.
