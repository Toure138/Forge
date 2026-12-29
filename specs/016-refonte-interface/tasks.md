# Tâches : spec 016 — Une interface plus simple, d'un même style partout

## Phase 1 — Le champ de message

- [x] **T001** `frontend` — `Composer` : champ de plusieurs lignes, Entrée et Maj + Entrée, au centre puis en bas. **Tests** : `Composer.test.tsx`, `ConversationLayout.test.tsx`. **AC-1, AC-3.**
- [x] **T002** `frontend` — « Ajouter » : bases, fichier, serveur, tableau ; choix visibles une fois fermé ; ouvert pour un agent qui exige des bases. **Tests** : `Composer.test.tsx`, `ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx`, `AnalystConversation.test.tsx`. **AC-2.**
- [x] **T003** `frontend` — Modèle sur une ligne, titres courts, phrases d'aide retirées. **Tests** : `ModelPicker.test.tsx`. **AC-1.**

## Phase 2 — Changer d'agent

- [x] **T004** `frontend` — `chatDraft` : texte et fichiers gardés ; « Mes bases » et « Joindre un fichier » depuis l'assistant. **Tests** : `ChatPanel.test.tsx`. **AC-4.**
- [x] **T005** `frontend` — « @ ». **Tests** : `mention.test.ts`, `ChatPanel.test.tsx`. **AC-5.**

## Phase 3 — Conversations récentes

- [x] **T006** `frontend` — `RecentConversations` et `useRecent`. **Tests** : `RecentConversations.test.tsx`. **AC-6, AC-7.**
- [x] **T007** `frontend` — Dans le menu, avec la garde de sortie et la mise à jour. **Tests** : `App.test.tsx`. **AC-6.**

## Phase 4 — Un seul style

- [x] **T008** `frontend` — `styles.test.ts` (rouge d'abord), variable `ok`. **AC-8.**
- [x] **T009** `frontend` — Bases de connaissances. **AC-8.**
- [x] **T010** `frontend` — Mon Drive, Membres, Journal, Modèles, Organisation. **AC-8.**
- [x] **T011** `frontend` — Connexion, sans organisation, coque ; `theme-light` et `action` retirés. **AC-8, AC-9.**

## Phase 5 — Clôture

- [x] **T012** `docs` — `docs/frontend/`, `architecture.md`, ADR-0002 (onzième amendement), `frontend/CLAUDE.md`.
- [x] **T013** `docs` — Parcours au navigateur de chaque écran, deux largeurs, deux thèmes, clavier. **AC-9, AC-10.**
- [x] **T014** `docs` — `review.md`.

## Journal

- **T001 à T005** : « Mes bases » et « Joindre un fichier » de l'assistant ne sont proposés qu'avant le premier message : ensuite, ils auraient ouvert une autre conversation sans prévenir. Un envoi refusé avant de commencer rouvre « Ajouter » : c'est là que les bases se changent.
- **T004** : seuls les fichiers choisis depuis l'assistant suivent la personne (FR-7). Des fichiers choisis dans un agent et pas encore joints restent perdus si elle en change, comme avant.
- **T007** : la liste est aussi relue à la fin de chaque réponse : une conversation commencée par un fichier n'a son titre qu'après sa première question, et l'ordre suit la dernière activité.
- **T008** : vu rouge sur 226 endroits, puis vert.
- **T013** : sur la version construite. Consigne des bases en double retirée, titre réduit sur téléphone (il se coupait après « voulez- »).
