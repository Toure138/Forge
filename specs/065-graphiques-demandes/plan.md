# Plan — Spec 065

- **P1, demande** : `frontend/src/features/answer/asksForChart.ts`, règle fixe. Elle active `as_table` (027, FR-14) à l'envoi (`Composer`), et ouvre le graphique de la réponse (contexte React `ChartAsked`, `TableBlock`).
- **P2, consignes** : `table-rule-v4`, `assistant-v4`, `analyst-write-v3`, `mission-prepare-v10`, `mission-write-v9` et `mission-opinion-v3` : le tableau suffit, Forge dessine ; ni caractères, ni refus.
- **P3, réponse directe** : `direct_blocks(text, asked, truncated)`, où `asked` est tout ce que la personne a écrit jusque-là, dans `services/answer_blocks.py`, pure comme `blocks_of`. `AnswerBlock.origin` : `sources`, `message` ou `answer` ; les sources sont exigées dans le premier cas, interdites dans les autres. Événement SSE `blocks` juste avant `done` ; recalculé à la relecture, jamais gardé.
- **P4, sécurité** : ni table, ni route, ni droit nouveau. Le bloc ne contient que des nombres déjà écrits dans la réponse, et l'interface revérifie chaque case.
- **P5, total général** : calculé par Forge dans `calculation/engine.py`, dit dans les notes de l'étape, hors de l'empreinte. `_without_totals` écarte d'un graphique une colonne qui répète la somme d'une autre.
- **P6, culture générale** : `choice-v7` (`RecordFacts.needs_documents` et `web`) répond sans réclamer de fichier.
