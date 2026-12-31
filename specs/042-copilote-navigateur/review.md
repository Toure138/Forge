# Revue de la spec 042 : copilote dans le navigateur, lecture seule

**Verdict : prête**. Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours dans un vrai Chrome.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `background.test.ts`, parcours (icône) | Prouvé ; raccourci enregistré par Chrome, jamais frappé |
| AC-2 | `useCopilot.test.tsx` (aucun autre onglet sans geste), `manifest.test.ts`, parcours | Prouvé |
| AC-3 | `runReadPage.mjs` (huit pages témoins dans Chrome), `readPage.test.ts`, `useCopilot.test.tsx` | Prouvé |
| AC-4 | `pageAccess.test.ts`, `readPage.test.ts`, `useCopilot.test.tsx` | Prouvé |
| AC-5 | `pageAccess.test.ts`, `readPage.test.ts`, `test_copilot_ask.py::test_refusals_before_any_model`, parcours (mot de passe) | Prouvé |
| AC-6 | `useCopilot.test.tsx`, `test_copilot_ask.py::test_the_strictest_level_decides` | Prouvé |
| AC-7 | `test_rag_page.py`, `test_copilot_ask.py::test_the_stream`, parcours | Prouvé avec un modèle factice |
| AC-8 | `test_rag_page.py`, `CopilotPanel.test.tsx`, `manifest.test.ts`, parcours (copie) | Prouvé |
| AC-9 | `test_page_injection.py`, `CopilotPanel.test.tsx`, parcours | Prouvé |
| AC-10 | `test_copilot_ask.py::test_the_spending_limit_counts_the_page`, `::test_a_stop_keeps_no_page` | Prouvé |
| AC-11 | `test_copilot_routes.py`, `test_copilot_links.py`, `background.test.ts` | Prouvé |
| AC-12 | `api/` et `services/test_copilot_links.py`, `MyBrowsers.test.tsx`, parcours | Prouvé |
| AC-13 | `test_copilot_rights.py`, `test_isolation.py` | Prouvé |
| AC-14 | `test_copilot_setting.py`, `CopilotSettings.test.tsx`, parcours | Prouvé |
| AC-15 | `test_copilot_leaks.py`, `test_copilot_history.py`, `useCopilot.test.tsx`, parcours (`chrome.storage`) | Prouvé |
| AC-16 | `CopilotPanel.test.tsx`, `MyBrowsers.test.tsx`, parcours à 320 pixels | Prouvé, sauf un vrai lecteur d'écran |

## Pas vu

- La qualité des réponses avec un vrai modèle : essai de l'utilisateur, quelques centimes.
- Le raccourci `Alt+Maj+F`, Edge et un vrai lecteur d'écran.

## Écarts acceptés

- Une page qui bloque son onglet par une boîte de dialogue n'est pas lisible ; le panneau le dit.
- Une personne devenue invitée ne voit plus « Mes navigateurs » ; elle coupe depuis l'extension, ou son lien meurt après 30 jours sans usage.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
