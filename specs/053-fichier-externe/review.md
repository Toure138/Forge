# Revue de la spec 053 : un fichier de Google Drive dans une discussion, et « Relire la source »

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `T` = `B/api/test_drive_attachments.py`, `D` = `frontend/src/features/drive/DriveFiles.test.tsx`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `T` : deux questions, total juste, service d'index éteint, aucune tâche ; navigateur | Prouvé |
| AC-2 | `T` : toutes les feuilles, sans les commentaires des relecteurs | Prouvé |
| AC-3 | `T` : chaque refus, et rien sur le disque ni en base ; `D` | Prouvé |
| AC-4 | `T` : question, source, calcul, original ; navigateur | Prouvé |
| AC-5 | `T` : panne, connexion retirée, à refaire ; reprise ensuite | Prouvé |
| AC-6 | `T`, `B/api/test_route_protection.py`, `B/api/test_configured_agent_guests.py`, `B/db/test_db_roles.py` | Prouvé |
| AC-7 | `T` (20 000 puis 21 000), `D`, navigateur | Prouvé |
| AC-8 | `T` | Prouvé |
| AC-9 | `T` | Prouvé |
| AC-10 | `T`, `D` | Prouvé |
| AC-11 | `T`, `B/test_security_log.py` | Prouvé |
| AC-12 | `D`, navigateur : 390 px clair et 1 440 px sombre ; liste, fichier, niveau et envoi au clavier | Prouvé |
| AC-13 | `T`, `D` | Prouvé |

## Réel, simulé, bloqué

- **Réel** : le navigateur, Postgres, la lecture des fichiers, le calcul.
- **Simulé** : Google Drive (`FakeDrive`) et le modèle qui rédige.
- **Bloqué** : un vrai Drive. Il faut l'accord de l'utilisateur et un compte connecté (« Mon Drive »).

## Corrigé pendant la relecture

- Un fichier retiré par Drive disparaissait de l'écran sans un mot : le motif reste maintenant affiché au-dessus du message.
- Le rôle Postgres de l'API ne pouvait pas noter l'heure d'une relecture. La migration 0047 lui ouvre deux colonnes, pour les fichiers pris par la personne seulement.
- Google refait un fichier Office à chaque export : le contenu est comparé, pas les octets. Sans cela, « Nouvelle version » s'affichait à chaque fois.

## Limites connues

- La recherche porte sur le nom, et sur le début des mots seulement : c'est la règle de Google.
- La réponse de Drive sur un droit est gardée 5 minutes, comme pour les bases (ADR-0007).
- Un raccourci Drive ne s'ouvre pas.
- Aucun essai sur un vrai téléphone ni avec un lecteur d'écran.
