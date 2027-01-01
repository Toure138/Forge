# Revue de la spec 059 : une mission continue sans la page

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-01.** Relecture du 2027-01-01.

`B` = `backend/tests/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_mission_away.py` (lecture et rédaction), parcours « mission » | Prouvé |
| AC-2 | `B/api/test_mission_runs.py`, page ouverte et fermée | Prouvé |
| AC-3 | `B/api/test_following.py`, `B/api/test_mission_away.py` | Prouvé |
| AC-4 | Les mêmes : texte soumis à l'accord rendu, puis oublié | Prouvé |
| AC-5 | `B/api/test_mission_away.py`, `F/history/MissionNotice.test.tsx` | Prouvé |
| AC-6 | `B/api/test_mission_rights.py` | Prouvé |
| AC-7 | `B/api/test_mission_away.py` : personne retirée de l'organisation | Prouvé |
| AC-8 | Les mêmes : serveur arrêté pendant un appel | Prouvé |
| AC-9 | `F/chat/MissionConversation.test.tsx`, `App.test.tsx`, parcours « mission » | Prouvé |

## Limites connues

- Un arrêt du serveur de Forge met fin à la mission : elle est dite arrêtée, pas reprise.
- « Arrêter » coupe l'appel en cours. Le fournisseur peut le facturer ; Forge compte alors le montant réservé.
- Forge ne prévient que dans Forge : ni courriel, ni téléphone.
- Un seul processus sert l'API. Plusieurs demanderaient de savoir lequel tient la mission (ADR-0046).
