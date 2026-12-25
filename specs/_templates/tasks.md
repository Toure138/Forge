# Tâches : spec NNN — <Titre>

Légende : `[P]` = parallélisable avec les autres `[P]` de la même phase · couche : `backend` | `agent` | `frontend` | `docs`.
Chaque tâche suit le TDD : écrire le test → le voir échouer → implémenter → fichiers de tests de la tâche verts → cocher. `check.ps1` complet : une seule fois, à la fin de la spec.

## Phase 1 : Fondations
- [ ] **T001** `backend` : <description> — test : `tests/test_x.py::test_y` — couvre AC-1
- [ ] **T002** `agent` [P] : …

## Phase 2 : Cœur de la fonctionnalité
- [ ] **T003** …

## Phase 3 : Interface
- [ ] **T00x** `frontend` : …

## Phase 4 : Finalisation
- [ ] **T00x** `docs` : mettre à jour `docs/architecture.md` et les CLAUDE.md impactés
- [ ] **T00x** : `.\scripts\check.ps1` complet et vert, avant la revue

## Journal
Notes d'implémentation, écarts au plan, décisions prises en cours de route (avec date).
