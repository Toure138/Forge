# Revue de la spec 052 : bases PostgreSQL et Supabase, en lecture seule

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `D` = `frontend/src/features/data-sources/`, `P` = essai sur le serveur jetable.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/data_sources/test_reader.py`, `B/api/test_data_sources.py`, `D/DataSourcesPanel.test.tsx`, P | Prouvé |
| AC-2 | `B/data_sources/test_reader.py`, P (une vue qui insère : refusée, la table n'a pas bougé) | Prouvé |
| AC-3 | `B/data_sources/test_reader.py`, `B/api/test_data_sources.py`, P (autre autorité, autorité inconnue, autre nom) | Prouvé |
| AC-4 | `B/api/test_data_sources.py`, `B/test_tool_server_secret.py`, `D/DataSourcesPanel.test.tsx` | Prouvé |
| AC-5 | `B/data_sources/test_query.py`, `B/api/test_data_sources.py` | Prouvé |
| AC-6 | `B/api/test_data_sources.py`, `B/db/test_isolation.py`, `B/api/test_route_protection.py`, `D/CompanyData.test.tsx` | Prouvé |
| AC-7 | `B/api/test_data_sources.py` : 20 000 sur 2 lignes | Prouvé |
| AC-8 | `B/data_sources/test_query.py`, `D/requests.test.ts` | Prouvé |
| AC-9 | `B/api/test_data_sources.py`, `D/CompanyData.test.tsx`, navigateur (30 000 lignes) | Prouvé |
| AC-10 | `B/api/test_data_sources.py` (deux questions, à côté d'un fichier privé et d'un fichier public), `D/CompanyData.test.tsx` | Prouvé |
| AC-11 | `B/data_sources/test_reader.py`, P et navigateur : Alice 12 500, Carole 7 500, Bob rien | Prouvé |
| AC-12 | `B/data_sources/test_reader.py`, `D/CompanyData.test.tsx`, navigateur (serveur arrêté, puis relancé) | Prouvé |
| AC-13 | `B/data_sources/test_query.py`, `B/api/test_data_sources.py`, `D/*.test.tsx` | Prouvé |
| AC-14 | `B/api/test_data_sources.py` | Prouvé |
| AC-15 | Navigateur, 390 px et 1 440 px, clair et sombre, choix et envoi au clavier | Prouvé |

## Réel, simulé, bloqué

- **Réel** : PostgreSQL 18 dans un conteneur jetable, avec une autorité de certification à lui et le rôle créé par le SQL du guide. Vérifiés : TLS et nom du serveur, règles par ligne, rôles refusés (droit d'écriture, `BYPASSRLS`, membre d'un tel rôle, superutilisateur), 30 000 lignes comptées puis résumées en 0,06 s, vue de 60 s arrêtée à 10 s.
- **Simulé** : le modèle qui rédige ; les règles de Supabase, avec une fonction `auth.jwt()` semblable à la sienne.
- **Bloqué** : un vrai projet Supabase. Il faut un compte de l'utilisateur, un rôle créé par le guide et l'adresse du « Session pooler ».

## Corrigé pendant la relecture

- Une base arrêtée disait « ajoutez un filtre » : elle dit maintenant qu'elle ne répond pas.
- Le résumé proposait le total d'une colonne « numero ». Les colonnes qui nomment une ligne ne sont plus proposées d'office.
- Il fallait deviner la valeur exacte d'un filtre : celles des premières lignes sont proposées.
- Retirer un filtre faisait perdre le clavier : le focus reste dans la fenêtre.

## Limites connues

- Une fiche « Prêt » dit que la base est branchée et ouverte. Elle ne vérifie pas que le serveur répond à cet instant.
- « est » n'accepte qu'une valeur dans l'interface ; l'API en accepte cinq.
- Une règle fondée sur `auth.uid()` ne montre aucune ligne (voir le guide).
- Aucun essai sur un vrai téléphone ni avec un lecteur d'écran.
