# Revue de la spec 014

**Verdict : prête.** Relecture des exigences et des tests, puis parcours au navigateur sur le vrai serveur, le 2026-12-29.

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
| AC-20 | Tests frontend (T021-T024), parcours clavier et mobile de T025 ([captures](captures/)) | Prouvé |

Les tests backend cibles de l'Assistant, du RAG, de l'Analyste, des conversations et du MCP passent sur `forge_test`. Les 44 tests frontend cibles, le typage et le lint passent. Aucun service reel ni modele payant n'a ete utilise. Le script global `scripts/check.ps1` est differe comme convenu jusqu'a la fin des specs prevues.

## Parcours au navigateur

Vrai serveur, vraie base (jetable), faux modèles et faux Drive, clavier seul, à 1 280 et 360 px. La page factice `history-fixture.html`, devenue inutile, est retirée.

- 1 000 conversations : la première page de l'historique s'affiche en **0,16 à 0,2 s** (0,6 s à 360 px, ouverture du menu comprise ; limite : 1 s). Une conversation avec Drive s'ouvre en 0,1 s, avec un faux Drive qui répond aussitôt. « Tout supprimer » (1 001 conversations) : 0,2 s.
- Accès Drive retiré : la réponse est masquée et l'annonce est faite ; accès rendu : elle revient. Le délai de 5 minutes de la 006 (`DRIVE_ACCESS_CACHE_SECONDS`) s'applique aussi ici.
- Défauts trouvés et corrigés, avec un test : une longue conversation s'ouvrait sur ses échanges les plus anciens de la page, elle s'ouvre maintenant sur les derniers ; « Messages plus anciens » perdait la position de lecture ; une liste vidée prenait le focus au lieu du champ de recherche ; « Afficher plus » perdait le focus avec la dernière page ; l'agent `rag` s'appelait « Recherche » dans l'historique et « Documents » dans la Discussion ; « 1 conversations supprimées ».

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
