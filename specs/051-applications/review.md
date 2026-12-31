# Revue de la spec 051 : Applications, et les données publiques de data.gouv.fr

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `A` = `frontend/src/features/applications/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `A/ApplicationsPanel.test.tsx`, `A/PublicData.test.tsx`, `App.test.tsx` ; parcours au navigateur | Prouvé |
| AC-2 | `B/api/test_applications.py`, `A/ApplicationsPanel.test.tsx` | Prouvé |
| AC-3 | `A/ApplicationsPanel.test.tsx` | Prouvé |
| AC-4 | `B/api/test_applications.py` (la réponse du serveur), `A/ApplicationsPanel.test.tsx` | Prouvé |
| AC-5 | `B/api/test_public_data.py`, `A/PublicData.test.tsx` ; parcours au clavier dans le navigateur | Prouvé |
| AC-6 | `B/api/test_public_data.py`, `A/PublicData.test.tsx`, `chat/Sources.test.tsx` | Prouvé |
| AC-7 | `B/public_data/test_client.py`, `A/PublicData.test.tsx` | Prouvé |
| AC-8 | `B/api/test_public_data.py`, `B/api/test_route_protection.py`, `A/PublicData.test.tsx` | Prouvé |
| AC-9 | `B/public_data/test_client.py`, `B/public_data/test_reading.py`, `B/api/test_public_data.py` | Prouvé |
| AC-10 | `B/public_data/test_reading.py`, `B/api/test_public_data.py` | Prouvé |
| AC-11 | `B/api/test_public_data.py` | Prouvé |

## Réel, simulé

- **Réel** : data.gouv.fr, le 2026-12-31, par le client de Forge, avec les seuls mots « population communes ». Recherche en 1,4 s, fiche en 0,9 à 1,4 s, fichier `donnees-sru-data-gouv-2026.csv` pris en entier (355 808 octets, 2 206 lignes). Total calculé par Forge : 40 312 506, le même que celui d'un compte fait à part.
- **Simulé** : le modèle qui choisit la colonne et rédige la réponse, dans tous les parcours ; data.gouv.fr dans les tests automatiques ; les connexions Google.

## Corrigé pendant la relecture

- « Fichier lu en partie » s'affichait au-dessus d'un total fait sur toutes les lignes. Le message distingue maintenant le calcul du reste de la réponse.
- Sur téléphone, « Envoyer » passait sous l'écran, et la provenance coupait « Fichiers joints » : les choix de l'accueil se retirent dès qu'un fichier est joint, et la provenance s'ouvre à la demande.
- La licence s'affichait sous son code (« lov2 »).
- La fiche des fichiers portait le même nom que le menu « Mes fichiers ».
- Un administrateur lisait « À activer par un administrateur » : il lit « À activer ».

## Limites connues

- Beaucoup de jeux n'ont que des formats que Forge ne lit pas (ZIP, ODS, GeoPackage, GeoJSON) ou des fichiers hébergés ailleurs. Le lien d'origine y mène.
- data.gouv.fr ne donne ni territoire, ni période, ni unité (Q5).
- Aucun essai sur un vrai téléphone ni avec un lecteur d'écran.
- Aucune des autres applications n'a été essayée avec son vrai service ; [la matrice](../../docs/connecteurs.md) le dit ligne par ligne.
