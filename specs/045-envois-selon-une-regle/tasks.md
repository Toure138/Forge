---
spec: "045"
created: 2026-12-31
---

# Tâches 045 — Envois automatiques selon une règle approuvée d'avance

## Phase 1 — La règle, sans envoi

- [x] **T001** `backend` — Migration 0040, tables, droits de chaque rôle, inventaires de fuite et d'effacement. **AC-2, AC-8.**
- [x] **T002** `backend` — `app/outgoing/rule.py` : genres, jugement de chaque message. **AC-3.**
- [x] **T003** `backend` — `Batch.basis` : ce qu'un lot d'une méthode retient, chiffré. **AC-1.**
- [x] **T004** `backend` — Schémas et réglage de l'organisation ; journal. **AC-8.**
- [x] **T005** `backend` — Brouillon, essai, activation, session récente, deux lots confirmés. **AC-1.**

## Phase 2 — Envoyer selon la règle

- [x] **T006** `agent` — Le calcul de la règle à la place de celui du modèle ; le texte sans modèle. **AC-3.**
- [x] **T007** `backend` — `settle` : deux lots, et tout ce qui fait attendre. **AC-3, AC-4.**
- [x] **T008** `backend` — Envoi du lot de règle : règle, nombre et fréquence relus avant chaque message. **AC-5, AC-6.**
- [x] **T009** `backend` — Se suspendre pendant l'envoi ; le reste rejoint le lot ordinaire. **AC-4.**

## Phase 3 — Voir, couper, finir

- [x] **T010** `backend` — Mes règles ; en couper une, toutes. **AC-6.**
- [x] **T011** `backend` — L'administrateur : nombres seulement, tout couper. **AC-8.**
- [x] **T012** `backend` — Fins : date (worker), départ, Invité, autorisation, méthode. **AC-7.**
- [x] **T013** `backend` — Droits et journaux : Eve, Gina, témoins, source piégée. **AC-2, AC-5, AC-8.**

## Phase 4 — Écran et clôture

- [x] **T014** `frontend` — Types, appels, mots. **AC-9.**
- [x] **T015** `frontend` — « Automatiser ces envois… » : texte, genres, bornes, essai, activation. **AC-1, AC-9.**
- [x] **T016** `frontend` — Compte rendu du lot de règle, qui part seul. **AC-6, AC-9.**
- [x] **T017** `frontend` — Mes règles et réglage de l'organisation. **AC-6, AC-8, AC-9.**
- [x] **T018** — Parcours au navigateur, faux modèle et faux Gmail, base jetable.
- [x] **T019** `docs` — `architecture.md`, `conventions.md`, CLAUDE.md, relecture de sécurité, `review.md`.
- [ ] **T020** — `check.ps1` complet et vert avant la fusion dans `main`.
