# Revue de la spec 037 : Recherche web sans fuite de données privées

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, et un parcours au clavier dans le navigateur avec un modèle, un moteur et des sites factices.

Chemins : `W` = `backend/tests/web/`, `G` = `backend/tests/agents/`, `A` = `backend/tests/api/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `G/test_mission_web.py`, `A/test_mission_web.py::test_a_public_request` ; `F/chat/MissionWeb.test.tsx` | Prouvé |
| AC-2 | `W/test_session.py`, `W/test_addresses.py` | Prouvé |
| AC-3 | `W/test_fetch.py` | Prouvé |
| AC-4 | `A/test_mission_web.py::test_a_public_request` ; `F/chat/MissionWeb.test.tsx` | Prouvé |
| AC-5 | `G/test_mission_sending.py`, `A/test_mission_sending.py` ; `F/chat/MissionWeb.test.tsx` ; parcours : le moteur a reçu exactement les mots corrigés | Prouvé |
| AC-6 | `W/test_session.py` | Prouvé |
| AC-7 | `A/test_mission_web.py`, `A/test_mission_sending.py` | Prouvé |
| AC-8 | `W/test_page.py`, `G/test_mission_sending.py` | Prouvé |
| AC-9 | `G/test_mission_web.py`, `A/test_mission_web.py::test_the_web_with_documents` | Prouvé pour l'origine et les dates données au modèle et affichées |
| AC-10 | `A/test_web_setting.py`, `A/test_mission_web.py::test_the_web_cut_during_the_run` ; `F/web/WebSettings.test.tsx` | Prouvé |
| AC-11 | `A/test_web_setting.py`, `A/test_web_logs.py` | Prouvé |
| AC-12 | `A/test_web_logs.py` ; `F/audit/AuditLogPanel.test.tsx` | Prouvé |
| AC-13 | `F/chat/MissionWeb.test.tsx` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |

## Trouvé et corrigé

- Passer de « sites interdits » à « seuls sites permis » aurait rendu permis un site interdit : chaque liste est à part, et revenir en arrière rend la sienne.
- Une réponse perdue sur le réseau aurait pu faire afficher « rien n'est parti » à tort : la carte dit alors que la mission n'attend plus, sans rien affirmer.
- Le « ? » du titre de la carte passait seul à la ligne sur un petit écran.

## Pas vu

- **Aucun vrai moteur** : ni compte ni clé Brave. Le format de ses réponses vient de sa documentation.
- **Aucun vrai modèle** : ni la qualité des recherches qu'il écrit, ni sa façon de montrer une contradiction (FR-12).

## Écarts acceptés

- Une mission arrêtée ou en échec ne montre pas ce qui était déjà parti : la liste vient avec un résultat (FR-9).
- L'écran demande toujours de choisir une base avant une mission, même pour une demande qui n'utilisera que le web.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
