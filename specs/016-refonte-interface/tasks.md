# Tâches : spec 016 — Une interface plus simple, d'un même style partout

## Phase 1 — Le champ de message

- [x] **T001** `frontend` — `Composer` : champ de plusieurs lignes, Entrée et Maj + Entrée, au centre puis en bas. **Tests** : `Composer.test.tsx`, `ConversationLayout.test.tsx`. **AC-1, AC-3.**
- [x] **T002** `frontend` — « Ajouter » : bases, fichier, serveur, tableau ; choix visibles une fois fermé ; ouvert pour un agent qui exige des bases. **Tests** : `Composer.test.tsx`, `ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx`, `AnalystConversation.test.tsx`. **AC-2.**
- [x] **T003** `frontend` — Modèle sur une ligne, titres courts, phrases d'aide retirées. **Tests** : `ModelPicker.test.tsx`. **AC-1.**

## Phase 2 — Changer d'agent

- [x] **T004** `frontend` — `chatDraft` : texte et fichiers gardés ; « Mes bases » et « Joindre un fichier » depuis l'assistant. **Tests** : `ChatPanel.test.tsx`. **AC-4.**
- [x] **T005** `frontend` — « @ ». **Tests** : `mention.test.ts`, `ChatPanel.test.tsx`. **AC-5.**

## Phase 3 — Conversations récentes

- [ ] **T006** `frontend` — `RecentConversations` et `useRecent`. **Tests** : `RecentConversations.test.tsx`. **AC-6, AC-7.**
- [ ] **T007** `frontend` — Dans le menu, avec la garde de sortie et la mise à jour. **Tests** : `App.test.tsx`. **AC-6.**

## Phase 4 — Un seul style

- [ ] **T008** `frontend` — `styles.test.ts` (rouge d'abord), variable `ok`. **AC-8.**
- [ ] **T009** `frontend` — Bases de connaissances. **AC-8.**
- [ ] **T010** `frontend` — Mon Drive, Membres, Journal, Modèles, Organisation. **AC-8.**
- [ ] **T011** `frontend` — Connexion, sans organisation, coque ; `theme-light` et `action` retirés. **AC-8, AC-9.**

## Phase 5 — Clôture

- [ ] **T012** `docs` — `docs/frontend/`, `architecture.md`, ADR-0002 (onzième amendement), `frontend/CLAUDE.md`.
- [ ] **T013** `docs` — Parcours au navigateur de chaque écran, deux largeurs, deux thèmes, clavier. **AC-9, AC-10.**
- [ ] **T014** `docs` — `review.md`.

## Journal
