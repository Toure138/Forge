# Revue de la spec 050 : un accueil qui propose, un menu court, un téléphone à l'aise

**Verdict : prête**, sous réserve du `check.ps1` complet avant toute fusion. Relecture du 2026-12-31.

`B` = `backend/tests/`, `C` = `frontend/src/features/chat/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `C/HomeChoices.test.tsx` ; parcours au navigateur | Prouvé |
| AC-2 | `B/api/test_agent_favorites.py` (dans `SECURITY`), `B/db/test_isolation.py`, `test_db_roles.py` | Prouvé |
| AC-3 | Balayage à 360 px ; `C/Composer.test.tsx` | Prouvé |
| AC-4 | `F/App.test.tsx` | Prouvé |
| AC-5 | `F/styles.test.ts` | Prouvé |
| AC-6 | `F/App.test.tsx`, `C/AssistantGuide.test.tsx` | Prouvé |
| AC-7 | `F/lib/choice.test.ts` | Prouvé |
| AC-8 | `C/useDictation.test.tsx`, `F/features/answer/ListenButton.test.tsx` | Prouvé, avec un faux navigateur seulement |
| AC-9 | Balayage à six tailles, thèmes et rôles répartis ; détail dans le registre, § 5 | Prouvé ; 200 % vérifié par une fenêtre de 640 × 400 |
| AC-10 | `B/calculation/` ; parcours au navigateur | Prouvé |
| AC-11 | [Registre](../../docs/audit/registre-des-anomalies.md) : 16 anomalies corrigées, deux compositions, avant et après | Prouvé |

## Corrigé pendant la relecture

- Un fichier refusé par une coupure de réseau se renvoie avec « Réessayer ».
- Sans fichier ni base, Forge invite à joindre un fichier.
- « Continuer plus tard » devient « Finir plus tard » : il se confondait avec « Continuer ».
- L'écran d'un invité sans assistant s'appelait encore « Chat ».
- Les cases et les « En savoir plus » se touchent sur 44 px.

## Limites connues

- Aucun essai sur un vrai téléphone, sur Safari, ni avec un lecteur d'écran.
- Au jour de la relecture, ni Chrome ni Edge n'ont le français sur l'appareil par défaut : le bouton de dictée n'y apparaît pas.
- Les réponses viennent d'un faux modèle.
