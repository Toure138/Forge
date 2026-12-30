---
spec: "041"
created: 2026-12-30
---

# Tâches 041 — Envoyer des courriels depuis son Gmail, avec accord

Pendant une tâche : ses tests, ruff et mypy, ou lint et typecheck. Fin de phase : commit et push.

## Phase 1 — Autoriser

- [x] **T001** Migration 0038 : tables, réglage, droits, RLS, fonction d'expiration, fiche de support. Tests : `tests/db/`. (P7, P11 ; AC-12)
- [x] **T002** Autorisation `send` : OAuth, jetons, connexion, routes. Test : `test_mail_sending_connection.py`. (P1 ; FR-1, FR-2 ; AC-1)
- [x] **T003** Permissions et réglage de l'organisation. Test : `test_mail_sending_setting.py`, matrice, inventaire. (P2 ; FR-15, FR-18, FR-19 ; AC-10)
- [x] **T004** `gmail_send.py` : le message et l'appel unique. Test : `tests/services/test_gmail_send.py`. (P1 ; FR-4, FR-7, FR-14)

## Phase 2 — Préparer

- [x] **T005** `app/outgoing/addresses.py`, `batch.py` : adresses, remplissage, refus, mises de côté. Test : `tests/outgoing/test_batch.py`. (P5 ; FR-3 à FR-7 ; AC-2, AC-3)
- [x] **T006** Signalements. Test : le même. (P6 ; FR-9, FR-15)
- [x] **T007** Souhait dans le plan, offre, motif fermé, coût. Test : `test_mission_emails.py`. (P3)
- [x] **T008** Écrire le texte à compléter, après le résultat. Test : `test_mission_emails.py`. (P4 ; FR-6, FR-17 ; AC-3)

## Phase 3 — Confirmer et envoyer

- [x] **T009** Ranger le lot chiffré ; le lire ; résultat et historique. Test : `test_email_batches.py`. (P7 ; FR-8, FR-12)
- [x] **T010** Corriger et retirer. Test : le même. (P8 ; FR-10 ; AC-4)
- [x] **T011** Confirmer. Test : le même. (P9 ; FR-11, FR-17 ; AC-5, AC-9)
- [x] **T012** Le suivant, l'arrêt, le doute. Test : `test_email_sending.py`. (P10 ; FR-13, FR-14, FR-16 ; AC-6, AC-8)
- [x] **T013** Limites du jour, doublons de 7 jours. Test : le même. (FR-15 ; AC-7)
- [x] **T014** Expiration par le worker. Test : `test_email_expiry.py`. (P11 ; FR-12, FR-21)
- [x] **T015** Injection, journaux, `SECURITY`, inventaires. Test : `test_email_logs.py`, `test_email_batches.py`. (P13 ; FR-20 à FR-22 ; AC-11, AC-12)
- [x] **T016** Méthodes. Test : `test_method_services.py`. (P14)

## Phase 4 — Écran

- [x] **T017** `lib/api.ts`, erreurs, journal d'usage.
- [x] **T018** « Mon Drive » : autorisation d'envoi ; réglage de l'organisation. (FR-2, FR-18)
- [x] **T019** Plan : souhait et motif. Carte du lot : lire, corriger, retirer. (FR-8 à FR-10, FR-23 ; AC-4, AC-13)
- [x] **T020** Envoyer, suivre, arrêter, continuer ; historique. (FR-11, FR-13 ; AC-13)

## Phase 5 — Fin

- [x] **T021** Documentation, `.env.example` si besoin.
- [x] **T022** Parcours au navigateur, 360 px et sombre.
- [x] **T023** Relecture de sécurité à part, `review.md`, statut `review`.
