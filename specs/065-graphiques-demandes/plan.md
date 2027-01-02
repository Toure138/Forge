# Plan — Spec 065

- **P1, demande** : `frontend/src/features/answer/asksForChart.ts`, règle fixe. Elle active `as_table` (027, FR-14) à l'envoi (`Composer`), et ouvre le graphique de la réponse (contexte React `ChartAsked`, `TableBlock`).
- **P2, consignes** : `table-rule-v3` et `assistant-v4` : le tableau suffit, Forge dessine ; ni caractères, ni refus.
- **P3, réponse directe** : `direct_blocks(text, question, truncated)` dans `services/answer_blocks.py`, pure comme `blocks_of`. `AnswerBlock.origin` : `sources`, `message` ou `answer` ; les sources sont exigées dans le premier cas, interdites dans les autres. Événement SSE `blocks` juste avant `done` ; recalculé à la relecture, jamais gardé.
- **P4, sécurité** : ni table, ni route, ni droit nouveau. Le bloc ne contient que des nombres déjà écrits dans la réponse, et l'interface revérifie chaque case.
