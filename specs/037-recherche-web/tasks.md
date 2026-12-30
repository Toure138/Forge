---
spec: "037"
status: in-progress
created: 2026-12-30
---

# Tâches 037

> Tests de la tâche, ruff et mypy (ou lint et typecheck) à chaque tâche ; commit et push par phase.

## Phase 1 — Le paquet `app/web`

- [ ] **T001** `addresses.py` : adresses permises, site, adresses de la demande. Test : `tests/web/test_addresses.py`. (FR-2, FR-4 ; AC-2, AC-3)
- [ ] **T002** `page.py` : texte sans script ni texte caché, passages, limites. Test : `test_page.py`. (FR-3, FR-10 ; AC-8)
- [ ] **T003** `fetch.py` : adresse épinglée, redirections, `robots.txt`, tailles. Test : `test_fetch.py`, dans `SECURITY`. (FR-3, FR-4 ; AC-3)
- [ ] **T004** `engine.py` : Brave et moteur factice, erreurs fermées. Test : `test_engine.py`. (FR-1, FR-16 ; AC-11)
- [ ] **T005** `session.py` : adresses connues, compteurs, réglage du moment, paiement. Test : `test_session.py`, dans `SECURITY`. (FR-2, FR-8, FR-14 ; AC-2, AC-6, AC-10)

## Phase 2 — Organisation, droits, données

- [ ] **T006** Migration 0032, `tables.py`, effacement, fiche de support. Tests : `tests/db`. (FR-14, FR-17)
- [ ] **T007** Permissions `web:use` et `web:manage`, `services/web_settings.py`, routes, journal. Test : `test_web_setting.py`, dans `SECURITY`. (FR-14 à FR-16 ; AC-10, AC-11)
- [ ] **T008** Clé et moteur dans la configuration, `.env.example`. (FR-16 ; AC-11)

## Phase 3 — Missions

- [ ] **T009** Registre : `web_search`, `web_read`, genres `links` et `pages`. Test : `test_capabilities.py`. (FR-1)
- [ ] **T010** Plan : mots exacts, adresses par numéro, web offert ou non. Tests : `test_mission_plan.py`, `test_mission_prompts.py`. (FR-2, FR-5 ; AC-2, AC-4)
- [ ] **T011** `WebAccess` et tâches web ; ordre, coût, 20 documents. Test : `test_mission_web.py`. (FR-1, FR-8 ; AC-1, AC-6)
- [ ] **T012** Origine et dates dans les consignes ; contradictions. (FR-11 à FR-13 ; AC-9)
- [ ] **T013** La porte de sortie : étiquettes, attente, refus, une seule fois. Test : `test_mission_sending.py`, dans `SECURITY`. (FR-6, FR-7 ; AC-5)
- [ ] **T014** Pages piégées. (FR-10 ; AC-8)

## Phase 4 — API

- [ ] **T015** `missions.sending`, route d'accord, événement `sending`, offre sans base. Test : `tests/api/test_mission_sending.py`, dans `SECURITY`. (FR-7 ; AC-5)
- [ ] **T016** `missions.web`, `final`, historique. Test : `tests/api/test_mission_web.py`. (FR-9, FR-11, FR-17 ; AC-1, AC-7)
- [ ] **T017** Sources web dans les fichiers de la 036. (FR-11)
- [ ] **T018** Journal d'usage et fuites. Test : `test_web_logs.py`, dans `SECURITY`. (FR-17, FR-18 ; AC-11, AC-12)

## Phase 5 — Écran

- [ ] **T019** `lib/api.ts`, `lib/errors.ts` : contrat et messages.
- [ ] **T020** Réglage de l'organisation, fiche de support, journal d'audit. (FR-14 ; AC-10)
- [ ] **T021** Plan : recherches mot pour mot, adresses. (FR-5 ; AC-4)
- [ ] **T022** Carte d'accord. (FR-7, FR-19 ; AC-5, AC-13)
- [ ] **T023** Sources « Web » et ce qui est parti, y compris dans l'historique. (FR-9, FR-11, FR-19 ; AC-1, AC-7, AC-13)

## Phase 6 — Fin

- [ ] **T024** Documentation : architecture, règles, structure, commandes, tests.
- [ ] **T025** Parcours au clavier dans le navigateur, puis `review.md`. Revoir la fenêtre des fichiers de la 036.
