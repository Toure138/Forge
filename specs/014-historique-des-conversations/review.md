# Revue de la spec 014

Statut : en cours. Relecture des exigences et des tests le 2026-12-29. Le parcours au navigateur de T025 et les captures restent a faire : l'hote Computer Use ne voit aucun navigateur ni application. Le verdict final est donc reporte.

| Critere | Verification disponible | Etat |
| --- | --- | --- |
| AC-1 | API de liste, titres et agents (T003-T010), frontend (T021) | Couvert par tests |
| AC-2 | Pagination 50/50/20 et filtre des titres (T009, T021) | Couvert par tests |
| AC-3 | Renommage valide et affichage en texte (T010, T020, T022) | Couvert par tests |
| AC-4 | Memoire Assistant sans outils, echanges pagines (T006, T011, T023) | Couvert par tests |
| AC-5 | Echanges ecartes exclus de la lecture et de la reprise (T013, T014) | Couvert par tests |
| AC-6 | Masquage et restauration selon les droits actuels (T007, T012) | Couvert par tests |
| AC-7 | Drive incertain et limite de 20 fichiers (T007) | Couvert par tests |
| AC-8 | Documents lus par l'Analyste (T007) | Couvert par tests |
| AC-9 | Sources et graphiques relus avec les droits actuels (T012, T023) | Couvert par tests |
| AC-10 | Modele fixe, reprise refusee, nouvelle conversation (T014, T024) | Couvert par tests |
| AC-11 | Agent configure retire ou renomme (T008, T014, T024) | Couvert par tests |
| AC-12 | Historique RAG epure avant le modele (T014) | Couvert par tests |
| AC-13 | Permission d'agent et suppression globale personnelle (T008, T018) | Couvert par tests |
| AC-14 | Suppression des quatre types, plan et MCP ; depense gardee (T019) | Couvert par tests |
| AC-15 | Suppression pendant Assistant, RAG et Analyste (T015) | Couvert par tests |
| AC-16 | Retention, migration historique et purge (T001, T016) | Couvert par tests |
| AC-17 | Depart et retour d'un membre (T017) | Couvert par tests |
| AC-18 | Isolation utilisateur et organisation (T001, T002, T018) | Couvert par tests |
| AC-19 | Absence de contenu dans les journaux (T020) | Couvert par tests |
| AC-20 | Tests frontend (T021-T024), parcours clavier et mobile de T025 | Parcours navigateur restant |

Les tests backend cibles de l'Assistant, du RAG, de l'Analyste, des conversations et du MCP passent sur `forge_test`. Les 44 tests frontend cibles, le typage et le lint passent. Aucun service reel ni modele payant n'a ete utilise. Le script global `scripts/check.ps1` est differe comme convenu jusqu'a la fin des specs prevues.

La fixture `frontend/history-fixture.html` utilise uniquement des donnees fictives et simule les endpoints de l'historique pour le parcours visuel. Le controle du navigateur et les mesures de temps de la spec restent a executer avant de passer la spec a `done`.
