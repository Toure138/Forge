# Tâches : spec 033 — Missions, un plan en graphe approuvé puis exécuté

> Découpées le 2026-12-29 depuis `plan.md`. Branche `feat/033-missions-plan-en-graphe`, partie de la 032. Commit et push à chaque fin de phase.

## Phase 1 — Registre et blocs communs

- [x] **T001** — `capabilities/labels.py`, `capabilities/registry.py`, contrôle au démarrage. `test_capabilities.py`. **P1. AC-1.**
- [x] **T002** — `find_documents` et `read_documents` extraits des workflows, coût par capacité ; les workflows passent par le registre, leurs tests inchangés. **P1. AC-1.**
- [x] **T003** — `blocks/write.write_from` : notes, passages et textes ensemble, `supports`. `test_blocks_write.py`. **P1, P4. AC-9, AC-10.**

## Phase 2 — L'agent

- [x] **T004** — `schemas/missions.py`, `mission/plan.py` : l'outil et le contrôle. `test_mission_plan.py`. **P2. AC-3, AC-4.**
- [x] **T005** — `mission/prompts.py`, dans `SECURITY`. `test_mission_prompts.py`. **P2, P4. AC-13.**
- [x] **T006** — `mission/cost.py` et la réserve des rédactions du `Meter`. **P3. AC-6.**
- [x] **T007** — `mission/graph.py` : préparer. **P2. AC-3, AC-4.**
- [x] **T008** — `mission/graph.py` : exécuter, étiquettes, échecs, arrêt. `test_mission_graph.py`, dans `SECURITY`. **P4. AC-7, AC-8, AC-9, AC-11, AC-13.**

## Phase 3 — Données et API

- [x] **T009** — Migration 0028, `db/tables.py`, `test_isolation.py`, `test_db_roles.py`. **P5. AC-10.**
- [x] **T010** — `MISSIONS_ENABLED`, agent caché. **P5. AC-2.**
- [x] **T011** — `services/missions.py`, `person_runs.at_work`. `test_missions.py`. **P3, P5. AC-5, AC-6.**
- [x] **T012** — `PlanStream` commun, `mission_runs.py`, préparation dans `routes/agents.py`. `test_mission_plan.py`. **P6. AC-3, AC-4, AC-5.**
- [x] **T013** — `routes/missions.py` : relire, approuver, refuser, arrêter, coût de préparation. `test_mission_runs.py`. **P3, P6. AC-5 à AC-9.**
- [x] **T014** — Droits, Drive, confidentialité, autre organisation. `test_mission_rights.py`, dans `SECURITY`. **AC-2, AC-10, AC-12.**
- [x] **T015** — Journaux et effacement. `test_mission_logs.py`, dans `SECURITY`. **P6. AC-14.**
- [x] **T016** — Historique : exchanges, titre, liste, plan en attente. **P6. FR-25.**
- [x] **T017** — Banc : mode « Missions », `free_reply`. **P8. AC-15.**

## Phase 4 — Interface

- [x] **T018** — Contrat dans `lib/api.ts`, `errors.ts`, `agents.ts`, journal. **P7.**
- [x] **T019** — `useMission`. **P7. AC-5, AC-8.**
- [x] **T020** — `MissionPlanCard`, `MissionTasks`, `MissionConversation`, sélecteur d'agent. **P7. AC-2, AC-5, AC-16.**
- [x] **T021** — Historique : Mission passée, plan en attente repris. **P7. FR-25.**

## Phase 5 — Fin

- [x] **T022** — Parcours réel dans Chrome avec un modèle factice, clavier et 360 px. **AC-16.**
- [x] **T023** — Documentation (`architecture.md`, `docs/backend/`, `docs/frontend/`, `.env.example`), `review.md`.

## Journal

- **2026-12-29, phase 1.** Registre, étiquettes et blocs communs écrits. Les tests des workflows passent sans changement. `test_blocks_alone.py`, qui fige la liste des fonctions des blocs, a reçu les trois nouvelles. `write_from` a son propre fichier de tests, `test_blocks_write_from.py`.
- **Rattrapage de la 030** : les contrôles « rien dans les journaux » lisent maintenant `erased_organizations` avec son propriétaire ; ils échouaient depuis cette table.
- **2026-12-29, phase 2.** L'agent est écrit : `mission/{plan,prompts,context,cost,tasks,graph}.py`. Un seul événement `mission` remplace les quatre prévus. Un texte écarté parce qu'il doit quelque chose à un document perdu rend le résultat « incomplet », sans dire pourquoi.
- **2026-12-29** — Phase 3. `plan_runs.py` porte ce que l'Analyste et les Missions partagent : paiement, fin, journal. `services/missions.py` est prouvé par les tests de l'API, sans fichier de service à part. Un plan que le modèle ne sait pas faire après deux essais n'est pas enregistré : l'erreur `mission_not_planned` dit pourquoi, et le plan qui attendait attend toujours. L'historique montre un échange par message, avec le plan tel qu'il était. Le banc a un cinquième mode, « Missions » ; la mesure de départ garde ses quatre modes. Deux gardes laissées rouges par la 031 sont corrigées (inventaire des routes, nom `decide`).
- **2026-12-29** — Phase 4. L'interface reprend le cadre de l'Analyste (`TurnParts.tsx`, `AnalysisResult.tsx` partagés). Une correction qui échoue ou qu'on arrête laisse le plan précédent à approuver. Un prix changé pendant l'affichage montre le plan à jour avant tout nouvel accord. Dans l'historique, un plan en attente se reprend avec son offre du moment.
- **2026-12-29** — Phase 5. Parcours complet dans Chromium avec un modèle factice : 360 px et 1 280 px sombre, au clavier seul, sans erreur de console. Un défaut trouvé et corrigé : un texte caché (`sr-only`) dans le plan faisait défiler la page entière.
