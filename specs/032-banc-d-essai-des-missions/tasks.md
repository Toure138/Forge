# Tâches : spec 032 — Banc d'essai des missions

> Découpées le 2026-12-29 depuis `plan.md`. Branche `feat/032-banc-d-essai-des-missions`. Commit et push à chaque fin de phase.

## Phase 1 — Le jeu

- [x] **T001** — `documents.py` et les documents fictifs. **P1.**
- [x] **T002** — `missions.py` (chargement, contrôle, versions), `calculations.py`, `missions.toml`. `test_dataset.py`. **P1, P2. AC-1, AC-2.**

## Phase 2 — Traiter et noter

- [x] **T003** — `grading.py`. `test_grading.py`. **P2, P5. AC-7.**
- [x] **T004** — `meter.py` : limites, relevés. **P3. AC-6.**
- [x] **T005** — `witness.py`. `test_witness.py`, dans `SECURITY`. **P4. AC-9, AC-10.**
- [x] **T006** — `modes.py` : les quatre modes. **P4.**

## Phase 3 — Campagnes et résultats

- [x] **T007** — `results.py` : enregistrements, résumé, rapport, décision, relecture. `test_results.py`. **P6. AC-5, AC-8, AC-11, AC-12, AC-13.**
- [x] **T008** — `campaign.py` : campagne gratuite. `test_free_campaign.py`. **P7. AC-3, AC-4, AC-6.**
- [x] **T009** — Campagne réelle : annonce, code, complément. `test_real_campaign.py`. **P7. AC-14, AC-15.**
- [x] **T010** — Commandes, `docs/backend/evaluations.md`, `commandes.md`, `architecture.md`, `review.md`.

## Journal

- **2026-12-29** — Tout est fait, sans aucun appel payant. Campagne gratuite sur les 6 missions de réglage et les 4 modes : 24 passages en 26 s.
- **2026-12-29** — Précision du plan (P4) : quand un appel du témoin dépasserait 95 000 octets, les plus anciens résultats de ses outils perdent leur texte. Un appel du témoin n'est ainsi jamais plus grand qu'un appel de Forge. Il refait une fois un appel refusé par un fournisseur saturé, comme l'Analyste.
- **2026-12-29** — Le bruit passe avant les autres critères de la décision : à 4 missions instables ou plus, le rapport dit « indécis », même avec une faute. C'est la lecture littérale de FR-17.
