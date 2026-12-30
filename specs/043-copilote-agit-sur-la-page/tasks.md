# Tâches 043 — Le copilote agit sur la page

## Phase 1 — Droits et réglages

- [ ] **T001** Vérifier dans Chrome : l'état du monde isolé survit entre deux injections et la page ne le voit pas. (risque 1)
- [ ] **T002** Migration 0039, tables, droits, isolation. Tests : `tests/db/`. (P6 ; FR-1, FR-19)
- [ ] **T003** Permission `copilot:act`, lien `may_act`, réglage et liste des sites, audit, fiche de support. Tests : `test_copilot_links.py`, `test_copilot_actions.py`, matrice. (FR-1, FR-19, FR-21 ; AC-10)

## Phase 2 — Proposer

- [ ] **T004** Schémas ; outil, consignes et contrôle de la proposition. Test : `agents/test_hands.py`. (P2 ; FR-4, FR-5 ; AC-2)
- [ ] **T005** Origines et signalements. Test : le même. (FR-5, FR-16 ; AC-2)
- [ ] **T006** Route : refus dans l'ordre, recherche, un appel, journal. Test : `test_copilot_actions.py`. (P6 ; FR-1, FR-2, FR-15 ; AC-1, AC-8)
- [ ] **T007** Fin : nombres, historique, journal ; fuites. Tests : `test_copilot_actions_leaks.py`, inventaires, `SECURITY`. (P7 ; FR-20, FR-21 ; AC-11)

## Phase 3 — Les mains

- [ ] **T008** `rules.ts` : interdits, valeurs, ce qui engage. Test : `rules.test.ts`. (P3 ; FR-9, FR-10 ; AC-4, AC-5)
- [ ] **T009** `hands.ts` : regarder, nommer, visibilité. Tests : `hands.test.ts`, `runHands.mjs`. (P1 ; FR-4, FR-17 ; AC-9)
- [ ] **T010** Entourer ; faire et relire. Tests : les mêmes. (P5 ; FR-11, FR-13 ; AC-3, AC-6, AC-7)
- [ ] **T011** Interrompre, confirmer un clic, remettre comme avant, oublier. Tests : les mêmes. (FR-8, FR-12, FR-14 ; AC-6, AC-7)

## Phase 4 — Écrans

- [ ] **T012** Client, manifeste, droit par site. Test : `manifest.test.ts`. (FR-18 ; AC-10)
- [ ] **T013** `useHands` : de la demande à la fin. Test : `useHands.test.tsx`. (P4, P5 ; AC-1, AC-3, AC-11)
- [ ] **T014** Panneau : liste, correction, accord, suite, confirmation. Test : `HandsPanel.test.tsx`. (FR-6 à FR-8, FR-22 ; AC-12)
- [ ] **T015** Réglage de l'organisation, « Mes navigateurs », historique, journal d'audit.

## Phase 5 — Fin

- [ ] **T016** Documentation.
- [ ] **T017** Parcours dans Chrome, pages piégées, 360 px et sombre.
- [ ] **T018** Relecture de sécurité à part, `review.md`, statut `review`.
