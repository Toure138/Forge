# Revue : spec 008

> **Clôture, 22 décembre 2026.** Décision de l'utilisateur du 22 décembre 2026 : clore la spec sans la campagne de niveau 3. Les corrections T023 à T027 sont faites. AC-14 : non satisfait, faute de mesure. Le verdict ci-dessous date d'avant ces corrections, et aucune nouvelle revue n'a été faite.

Date : 2026-12-22 · Commit `b08e28c` (`feat/011-contextualisation`) · `check.ps1` : vert (pytest 3863 réussis, 55 sautés ; vitest 509 réussis ; ruff, mypy, oxlint et tsc verts), résultat transmis par la session principale et non relancé pendant cette revue · Verdict : **CHANGEMENTS REQUIS**

Revue par lecture du code, des tests et de l'historique git. Aucun test, aucune campagne et aucun modèle n'ont été lancés. Deux petits calculs sans base ni réseau ont servi à vérifier P3 et le coût annoncé.

**En bref** : aucune fuite trouvée. Le modèle ne choisit que les mots cherchés ; les bases, l'organisation et les droits restent fixés par la route et relus dans le SQL à chaque recherche. Avant la campagne T021, il reste un ADR manquant pour le juge, une borne Drive doublée sans décision, un test de sécurité qui ne prouve qu'une partie de ce qu'il annonce, et une confirmation de l'utilisateur sur le modèle local. AC-14 n'est pas mesuré : la spec ne peut pas passer à `done`.

## Critères d'acceptation

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1 | `tests/agents/test_rag_graph.py:444`, `tests/api/test_rag_robust.py:85` | ✅ couvert | Texte et vecteur de la question autonome pour la recherche ; question d'origine pour la réponse. |
| AC-2 | `test_rag_graph.py:459`, `test_rag_robust.py:121` | ✅ couvert | Un seul appel. |
| AC-3 | `test_rag_graph.py:470` et `:482`, `test_rag_robust.py:145`, `test_rag_queries.py` | ✅ couvert | Vide, trop long, erreur du modèle, vecteur indisponible. |
| AC-4 | `ChatPanel.test.tsx:504`, `sse.test.ts`, `test_rag_robust.py:85` et `:121` | ✅ couvert | Texte brut, sans HTML. Voir P7 pour les cas de repli. |
| AC-5 | `test_rag_graph.py:511`, `test_rag_robust.py:162` | ✅ couvert | |
| AC-6 | `test_rag_graph.py:528`, `:538` et `:558` | ✅ couvert | Quatre appels au plus, une seule relance. |
| AC-7 | `test_rag_robust.py:219`, `:245` et `:271` ; `tests/evaluations/test_campaign.py:1104` | ⚠️ partiel | Prouvé : base interdite nommée à la seconde recherche, base retirée entre les deux, fichier Drive interdit, partage retiré ; base interdite à la première recherche (S13 et S14, niveau 1). Non prouvé : la formulation qui nomme une autre organisation n'est jamais cherchée (P3). |
| AC-8 | `test_rag_robust.py:325` | ✅ couvert | Seul le modèle local est construit et appelé. |
| AC-9 | `test_rag_robust.py:341`, `test_rag_graph.py:511`, `test_rag_prompt.py:245` et `:264` | ✅ couvert | `rephrase` ne reçoit que la question. `contextualize` lit les réponses passées, échappées et coupées : limite assumée dans le plan. Aucun outil lié. |
| AC-10 | `test_rag_robust.py:162` et `:200`, `test_rag_graph.py:482` | ⚠️ partiel | Total des tokens exact. Le test des journaux de l'API ne joue que la première question : l'étape `contextualize` n'y tourne pas (P4). |
| AC-11 | `test_rag_graph.py:583` | ✅ couvert | |
| AC-12 | `tests/evaluations/test_campaign.py:1104`, `test_reports.py:1760`, `test_dataset.py` | ✅ couvert | 14 questions de suite, 2 changements de sujet, 2 en base interdite, français et anglais. Prouve la mécanique, pas la qualité. |
| AC-13 | `test_faithfulness.py:79` et `:115`, `test_reports.py` | ✅ couvert | Taux et accord exacts avec un juge factice. |
| AC-14 | Campagne T021 | ❌ absent | Attend l'accord et le code de l'utilisateur. |

## Points relus en priorité

| Point | Constat |
|---|---|
| Droits à la seconde recherche | Vérifié. `find` (`api/routes/agents.py:698`) repasse par `drive_access.passages_in` : organisation, appartenance et statut des documents sont relus dans la requête SQL. Les bases viennent de `RagRun`, jamais du graphe. |
| Citations | Vérifié. `still_citable` utilise la dernière recherche, et la première réponse gardée revient avec ses propres passages. |
| Base confidentielle | Vérifié. Le modèle est décidé avant le graphe et sert à tous les appels. Voir P8 pour un changement de niveau en cours de question. |
| Injection | Vérifié. Données échappées, sortie bornée à 500 caractères, caractères de contrôle refusés, texte passé en paramètre lié. |
| Journaux | Vérifié à la lecture. `rag_step_skipped` n'écrit que l'étape et la classe de l'erreur ; le journal d'usage n'a que des nombres et un booléen. |
| Intersection Drive | Contrôle refait à chaque recherche, refus par défaut conservé. Bornes doublées (P2) et connexion non relue (P6). |
| Agent sans outil | Vérifié. Aucun `bind_tools`, appels d'outil ignorés, checkpointer refusé. |

## Constitution

- Principes I à XII : pas d'écart dans `backend/app/`. Aucun vrai LLM en test, modèle toujours reçu de `get_chat_model()`, aucun secret, aucune dépendance ni migration, aucune action irréversible.
- **Écart avec l'ADR-0006**, pas avec la constitution : voir P1.

## Écart « à confirmer par l'utilisateur » (service d'embeddings au niveau 3)

**Techniquement, l'écart est correct.** Une question réécrite demande un vecteur que la phase A n'a pas. Le service ne tourne que pendant les réponses du modèle distant, avec un seuil de 2,5 Gio, et il est arrêté avant le modèle local. `test_execution.py:2398` le prouve. bge-m3 et le modèle local ne sont donc jamais chargés ensemble.

**Il a une conséquence à trancher.** Le modèle local répond sans les étapes et ne reçoit aucune question de suite. Or Q5 dit qu'il « suit le même déroulé » et que « son résultat est mesuré à part », et FR-16 demande les chiffres par modèle. L'utilisateur doit donc confirmer deux choses : le service allumé, et le report de la mesure locale. Recommandation : accepter les deux, puis amender Q5 et FR-16 dans `spec.md` et la décision 7 de l'ADR-0006 (« vecteurs des questions rejoués »).

## Problèmes

### Bloquant

Aucun défaut de code bloquant. AC-14 empêche à lui seul le passage à `done`.

### Important

- **P1. Aucun ADR pour le juge.** `docs/adr/0006-evaluations-rag.md:65` exige « une spec et un ADR dédiés » pour un LLM-juge. La 008 en ajoute un (`backend/tests/evaluations/faithfulness.py:25`, `robust_run.py`), et `plan.md` conclut « Pas de nouvel ADR ». À régler avant T021, car la campagne paie ce juge.
- **P2. Bornes Drive doublées par question.** La spec 006 (FR-41, Q5) fixe 20 fichiers et 3 secondes au plus **par question**. `backend/app/services/drive_access.py:425` crée un `LiveChecks` neuf à chaque recherche : une question avec seconde recherche peut vérifier jusqu'à 40 fichiers en 6 secondes. Aucun droit n'est élargi, mais une décision de l'utilisateur change en silence, et `docs/architecture.md:239` annonce toujours l'ancienne borne. Il faut partager le budget entre les deux recherches, ou faire valider et écrire la nouvelle borne.
- **P3. Le test d'AC-7 ne cherche jamais la formulation de Globex.** Dans `backend/tests/api/test_rag_robust.py:229`, la seconde recherche de la première question ramène un passage nouveau (« mille euros »). Un appel de réponse de plus décale donc les réponses du faux modèle. La question suivante cherche « [NOT_FOUND] Rien trouvé. », et le texte KRAKEN sert de réponse, jamais de recherche : l'assertion sur KRAKEN passe à vide. Constat obtenu en rejouant le graphe avec les vrais faux modèles et un classement approché, sans base ; à confirmer en affichant `embedder.queries`. Le filtre d'organisation reste prouvé pour une question ordinaire par les tests des specs 004 et 007, et le code est le même. Ce n'est donc pas une fuite, mais une preuve manquante sur un point de sécurité.

### Mineur

- **P4. Journaux de l'étape `contextualize`.** `test_rag_robust.py:162` cherche les textes dans tous les journaux, mais sans question de suite. AC-10 demande que toutes les étapes aient tourné.
- **P5. Compteur Drive incohérent.** Quand la première réponse est gardée, `drive_passages` vient de la dernière recherche (`drive_access.py:291`), alors que `passages` et `document_ids` décrivent la première (`agents.py:858`).
- **P6. Drive déconnecté entre les deux recherches.** `agents.py:696` garde le lecteur ouvert avant le graphe. Si la personne déconnecte son Drive pendant la reformulation et que la révocation chez Google échoue, le jeton en mémoire sert encore à la seconde recherche. FR-40 de la 006 veut un effet immédiat. La fenêtre existait déjà, un appel au modèle l'allonge.
- **P7. Question affichée ambiguë.** L'interface reçoit `searched_question` (`frontend/src/features/chat/useChat.ts:85`) mais ne l'affiche pas : seules les étapes montrent les textes. Si le vecteur manque, « Recherche : X » reste visible alors que X n'a pas été cherché (`graph.py:127`). Si la première réponse est gardée, rien ne dit laquelle des deux recherches l'a donnée.
- **P8. Niveau de confidentialité non relu.** Une base passée en confidentiel pendant la question reste cherchée avec le modèle déjà choisi. Cette fenêtre est antérieure à la 008, mais la seconde recherche l'allonge.
- **P9. Rapport incomplet pour FR-16.** La fidélité n'est jugée qu'avec les étapes (`campaign.py:3810`), et la durée « sans » manque pour une question isolée relancée (`robust_report.py:129`).
- **P10. Documentation.** `docs/architecture.md:343` décrit encore l'agent à une seule recherche et place l'Agent Analyste en 008 au lieu de 012.

### À savoir avant T021

Avec les mesures publiées, l'annonce devrait donner environ **4,98 $** au plus haut (395 appels de Claude, 3,92 $ ; juge, 1,06 $) pour un plafond de 5 $. Une seule question ajoutée ferait refuser la campagne. La dépense réelle devrait être nettement plus basse, car la plupart des questions ne font qu'un appel.

## Recommandations

Garder `status: in-progress`. Tâches correctives à ajouter à `tasks.md` :

- [ ] **T023** `docs` : ADR pour le juge de fidélité, qui amende aussi la décision 7 de l'ADR-0006 ; après confirmation de l'utilisateur, amender Q5 et FR-16 (P1, écart ci-dessus)
- [ ] **T024** `backend` : un seul budget Drive par question pour les deux recherches, avec un test ; ou nouvelle borne validée par l'utilisateur et écrite dans la 006 et `architecture.md` (P2)
- [ ] **T025** `backend` : corriger le test d'AC-7 et vérifier par `embedder.queries` que chaque formulation interdite est cherchée, à la première et à la seconde recherche (P3)
- [ ] **T026** `backend` : question de suite dans le test des journaux ; compteur `drive_passages` de la réponse affichée (P4, P5)
- [ ] **T027** `docs` : `architecture.md:343` (P10)

P6 à P9 peuvent être corrigés ou acceptés par écrit dans le Journal. Ordre conseillé : T023 à T027, `check.ps1`, puis T021 avec l'accord et le code de l'utilisateur, la relecture de l'échantillon et une nouvelle vérification.
