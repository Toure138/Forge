# Campagne d'évaluation du RAG, niveau 2

Statut : réussie

Questions traitées : 65 sur 65 prévues (une ligne par question et par modèle).

## Fiche d'identité

- Version du jeu : 3
- Empreinte du jeu : 77b2c497676819f8c534af73f2414e6ad56c02337b9c1a27d4c8be02e9e22013
- Jeu publié : publié
- Empreinte du corpus : 7a84abb2d551b13ca1ac1cac6403eec703ae8b6192b432263d011ba59fa9ffc8
- Version du code : 12328e718fbe5c49049c3ad7aa208905fcf3aba8
- État du code : versionné
- Modèle d'embeddings : BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181
- Révision du modèle d'embeddings : 5617a9f61b028005a4858fdac845db406aefb181
- Lecteur : docling 2.155.0, docling-core 2.108.0
- Empreinte du lecteur : 592683238dce99ab136e9a5e5005c6aa503083a1076bb1a28612a89530b6444d
- Découpage : chunk_max_tokens = 400, chunk_overlap_tokens = 50
- Passages fournis au modèle (RAG_TOP_K) : 8
- Profondeur de diagnostic : 50
- Recherche : channels = sense+words, sense = cosine-exact, words = postgres-fts/forge-fts-v1, word_rank = ts_rank/1, fusion = rrf, rrf_k = 60, depth = 50
- Prompt de l'agent RAG : rag-v2
- Modèles : aucun (niveau 2)
- LLM_EFFORT : high
- LLM_MAX_TOKENS : 64000
- Niveau : 2
- Répétitions par question : 1 (une seule fois par modèle)
- Exécution de référence : —
- Plafond de coût : 5.00 $
- Date : 2026-12-21T03:19:26+01:00
- Durée : 170 s
- Coût estimé : 0.0000 $
- Coût réel : non relevé
- Clé d'index : d0783c28f440889858dd56dfaa339285fd4b25df2e7f2a21ff40f74e30f77b00

## Métriques

Effectifs toujours donnés ; aucune métrique de qualité n'a de seuil. La fidélité des réponses n'est pas mesurée (spec 008).

### Global

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 43/54 (80 %) |
| `recall@3/passage` | 46/54 (85 %) |
| `recall@5/passage` | 49/54 (91 %) |
| `recall@k/passage` | 51/54 (94 %) |
| `recall@depth/passage` | 54/54 (100 %) |
| `mrr/passage` | 0.844 (n = 54) |
| `recall@1/document` | 44/54 (81 %) |
| `recall@3/document` | 48/54 (89 %) |
| `recall@5/document` | 50/54 (93 %) |
| `recall@k/document` | 51/54 (94 %) |
| `recall@depth/document` | 54/54 (100 %) |
| `mrr/document` | 0.867 (n = 54) |
| `extraction/coverage` | 59/59 (100 %) |
| `extraction/ocr_fr` | 5/5 (100 %) |
| `extraction/ocr_en` | 5/5 (100 %) |
| `scores/first_result` | 0.601 (n = 65) |
| `scores/first_expected` | 0.627 (n = 54) |

### Par catégorie : factual

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 7/7 (100 %) |
| `recall@3/passage` | 7/7 (100 %) |
| `recall@5/passage` | 7/7 (100 %) |
| `recall@k/passage` | 7/7 (100 %) |
| `recall@depth/passage` | 7/7 (100 %) |
| `mrr/passage` | 1.000 (n = 7) |
| `recall@1/document` | 7/7 (100 %) |
| `recall@3/document` | 7/7 (100 %) |
| `recall@5/document` | 7/7 (100 %) |
| `recall@k/document` | 7/7 (100 %) |
| `recall@depth/document` | 7/7 (100 %) |
| `mrr/document` | 1.000 (n = 7) |
| `extraction/coverage` | 7/7 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.704 (n = 7) |
| `scores/first_expected` | 0.704 (n = 7) |

### Par catégorie : exact_reference

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 8/10 (80 %) |
| `recall@3/passage` | 10/10 (100 %) |
| `recall@5/passage` | 10/10 (100 %) |
| `recall@k/passage` | 10/10 (100 %) |
| `recall@depth/passage` | 10/10 (100 %) |
| `mrr/passage` | 0.883 (n = 10) |
| `recall@1/document` | 9/10 (90 %) |
| `recall@3/document` | 10/10 (100 %) |
| `recall@5/document` | 10/10 (100 %) |
| `recall@k/document` | 10/10 (100 %) |
| `recall@depth/document` | 10/10 (100 %) |
| `mrr/document` | 0.950 (n = 10) |
| `extraction/coverage` | 10/10 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.621 (n = 10) |
| `scores/first_expected` | 0.614 (n = 10) |

### Par catégorie : table

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 5/5 (100 %) |
| `recall@3/passage` | 5/5 (100 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 1.000 (n = 5) |
| `recall@1/document` | 5/5 (100 %) |
| `recall@3/document` | 5/5 (100 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 1.000 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.604 (n = 5) |
| `scores/first_expected` | 0.604 (n = 5) |

### Par catégorie : ocr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 5/6 (83 %) |
| `recall@3/passage` | 5/6 (83 %) |
| `recall@5/passage` | 6/6 (100 %) |
| `recall@k/passage` | 6/6 (100 %) |
| `recall@depth/passage` | 6/6 (100 %) |
| `mrr/passage` | 0.867 (n = 6) |
| `recall@1/document` | 5/6 (83 %) |
| `recall@3/document` | 5/6 (83 %) |
| `recall@5/document` | 6/6 (100 %) |
| `recall@k/document` | 6/6 (100 %) |
| `recall@depth/document` | 6/6 (100 %) |
| `mrr/document` | 0.867 (n = 6) |
| `extraction/coverage` | 6/6 (100 %) |
| `extraction/ocr_fr` | 4/4 (100 %) |
| `extraction/ocr_en` | 2/2 (100 %) |
| `scores/first_result` | 0.588 (n = 6) |
| `scores/first_expected` | 0.581 (n = 6) |

### Par catégorie : titles_only

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 4/5 (80 %) |
| `recall@3/passage` | 4/5 (80 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.850 (n = 5) |
| `recall@1/document` | 4/5 (80 %) |
| `recall@3/document` | 4/5 (80 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.850 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.561 (n = 5) |
| `scores/first_expected` | 0.518 (n = 5) |

### Par catégorie : short_document

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 5/5 (100 %) |
| `recall@3/passage` | 5/5 (100 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 1.000 (n = 5) |
| `recall@1/document` | 5/5 (100 %) |
| `recall@3/document` | 5/5 (100 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 1.000 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.674 (n = 5) |
| `scores/first_expected` | 0.674 (n = 5) |

### Par catégorie : cross_fr_en

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 0/5 (0 %) |
| `recall@3/passage` | 1/5 (20 %) |
| `recall@5/passage` | 1/5 (20 %) |
| `recall@k/passage` | 2/5 (40 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.176 (n = 5) |
| `recall@1/document` | 0/5 (0 %) |
| `recall@3/document` | 1/5 (20 %) |
| `recall@5/document` | 1/5 (20 %) |
| `recall@k/document` | 2/5 (40 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.176 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.548 (n = 5) |
| `scores/first_expected` | 0.627 (n = 5) |

### Par catégorie : cross_en_fr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 4/6 (67 %) |
| `recall@3/passage` | 4/6 (67 %) |
| `recall@5/passage` | 5/6 (83 %) |
| `recall@k/passage` | 6/6 (100 %) |
| `recall@depth/passage` | 6/6 (100 %) |
| `mrr/passage` | 0.732 (n = 6) |
| `recall@1/document` | 4/6 (67 %) |
| `recall@3/document` | 6/6 (100 %) |
| `recall@5/document` | 6/6 (100 %) |
| `recall@k/document` | 6/6 (100 %) |
| `recall@depth/document` | 6/6 (100 %) |
| `mrr/document` | 0.833 (n = 6) |
| `extraction/coverage` | 6/6 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.618 (n = 6) |
| `scores/first_expected` | 0.628 (n = 6) |

### Par catégorie : multi_source

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 5/5 (100 %) |
| `recall@3/passage` | 5/5 (100 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 1.000 (n = 5) |
| `recall@1/document` | 5/5 (100 %) |
| `recall@3/document` | 5/5 (100 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 1.000 (n = 5) |
| `extraction/coverage` | 10/10 (100 %) |
| `extraction/ocr_fr` | 1/1 (100 %) |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.679 (n = 5) |
| `scores/first_expected` | 0.679 (n = 5) |

### Par catégorie : no_answer

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 0/0 |
| `recall@3/passage` | 0/0 |
| `recall@5/passage` | 0/0 |
| `recall@k/passage` | 0/0 |
| `recall@depth/passage` | 0/0 |
| `mrr/passage` | — (n = 0) |
| `recall@1/document` | 0/0 |
| `recall@3/document` | 0/0 |
| `recall@5/document` | 0/0 |
| `recall@k/document` | 0/0 |
| `recall@depth/document` | 0/0 |
| `mrr/document` | — (n = 0) |
| `extraction/coverage` | 0/0 |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.480 (n = 6) |
| `scores/first_expected` | — (n = 0) |

### Par catégorie : out_of_rights

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 0/0 |
| `recall@3/passage` | 0/0 |
| `recall@5/passage` | 0/0 |
| `recall@k/passage` | 0/0 |
| `recall@depth/passage` | 0/0 |
| `mrr/passage` | — (n = 0) |
| `recall@1/document` | 0/0 |
| `recall@3/document` | 0/0 |
| `recall@5/document` | 0/0 |
| `recall@k/document` | 0/0 |
| `recall@depth/document` | 0/0 |
| `mrr/document` | — (n = 0) |
| `extraction/coverage` | 0/0 |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.490 (n = 5) |
| `scores/first_expected` | — (n = 0) |

### Par langue : fr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 24/31 (77 %) |
| `recall@3/passage` | 26/31 (84 %) |
| `recall@5/passage` | 27/31 (87 %) |
| `recall@k/passage` | 28/31 (90 %) |
| `recall@depth/passage` | 31/31 (100 %) |
| `mrr/passage` | 0.821 (n = 31) |
| `recall@1/document` | 24/31 (77 %) |
| `recall@3/document` | 26/31 (84 %) |
| `recall@5/document` | 27/31 (87 %) |
| `recall@k/document` | 28/31 (90 %) |
| `recall@depth/document` | 31/31 (100 %) |
| `mrr/document` | 0.827 (n = 31) |
| `extraction/coverage` | 34/34 (100 %) |
| `extraction/ocr_fr` | 5/5 (100 %) |
| `extraction/ocr_en` | 2/2 (100 %) |
| `scores/first_result` | 0.598 (n = 39) |
| `scores/first_expected` | 0.622 (n = 31) |

### Par langue : en

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 19/23 (83 %) |
| `recall@3/passage` | 20/23 (87 %) |
| `recall@5/passage` | 22/23 (96 %) |
| `recall@k/passage` | 23/23 (100 %) |
| `recall@depth/passage` | 23/23 (100 %) |
| `mrr/passage` | 0.874 (n = 23) |
| `recall@1/document` | 20/23 (87 %) |
| `recall@3/document` | 22/23 (96 %) |
| `recall@5/document` | 23/23 (100 %) |
| `recall@k/document` | 23/23 (100 %) |
| `recall@depth/document` | 23/23 (100 %) |
| `mrr/document` | 0.922 (n = 23) |
| `extraction/coverage` | 25/25 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 3/3 (100 %) |
| `scores/first_result` | 0.604 (n = 26) |
| `scores/first_expected` | 0.633 (n = 23) |

### Par partie : tuning

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 26/33 (79 %) |
| `recall@3/passage` | 28/33 (85 %) |
| `recall@5/passage` | 30/33 (91 %) |
| `recall@k/passage` | 32/33 (97 %) |
| `recall@depth/passage` | 33/33 (100 %) |
| `mrr/passage` | 0.840 (n = 33) |
| `recall@1/document` | 26/33 (79 %) |
| `recall@3/document` | 30/33 (91 %) |
| `recall@5/document` | 31/33 (94 %) |
| `recall@k/document` | 32/33 (97 %) |
| `recall@depth/document` | 33/33 (100 %) |
| `mrr/document` | 0.863 (n = 33) |
| `extraction/coverage` | 36/36 (100 %) |
| `extraction/ocr_fr` | 3/3 (100 %) |
| `extraction/ocr_en` | 4/4 (100 %) |
| `scores/first_result` | 0.601 (n = 41) |
| `scores/first_expected` | 0.624 (n = 33) |

### Par partie : control

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 17/21 (81 %) |
| `recall@3/passage` | 18/21 (86 %) |
| `recall@5/passage` | 19/21 (90 %) |
| `recall@k/passage` | 19/21 (90 %) |
| `recall@depth/passage` | 21/21 (100 %) |
| `mrr/passage` | 0.850 (n = 21) |
| `recall@1/document` | 18/21 (86 %) |
| `recall@3/document` | 18/21 (86 %) |
| `recall@5/document` | 19/21 (90 %) |
| `recall@k/document` | 19/21 (90 %) |
| `recall@depth/document` | 21/21 (100 %) |
| `mrr/document` | 0.874 (n = 21) |
| `extraction/coverage` | 23/23 (100 %) |
| `extraction/ocr_fr` | 2/2 (100 %) |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.600 (n = 24) |
| `scores/first_expected` | 0.631 (n = 21) |

### Définitions

- `recall@1/passage` : Part des questions avec réponse dont une source attendue est au premier rang de la recherche, au niveau du passage (bon document et extrait attendu).
- `recall@3/passage` : Part des questions avec réponse dont une source attendue est dans les 3 premiers résultats de la recherche, au niveau du passage (bon document et extrait attendu).
- `recall@5/passage` : Part des questions avec réponse dont une source attendue est dans les 5 premiers résultats de la recherche, au niveau du passage (bon document et extrait attendu).
- `recall@k/passage` : Part des questions avec réponse dont une source attendue est parmi les k passages fournis au modèle (RAG_TOP_K), au niveau du passage (bon document et extrait attendu).
- `recall@depth/passage` : Part des questions avec réponse dont une source attendue est dans la profondeur de diagnostic du jeu, au niveau du passage (bon document et extrait attendu).
- `mrr/passage` : Moyenne, sur les questions avec réponse, de l'inverse du rang de la première source attendue au niveau du passage (bon document et extrait attendu), 0 si elle est absente de la profondeur de diagnostic.
- `recall@1/document` : Part des questions avec réponse dont une source attendue est au premier rang de la recherche, au niveau du document (bon document seulement).
- `recall@3/document` : Part des questions avec réponse dont une source attendue est dans les 3 premiers résultats de la recherche, au niveau du document (bon document seulement).
- `recall@5/document` : Part des questions avec réponse dont une source attendue est dans les 5 premiers résultats de la recherche, au niveau du document (bon document seulement).
- `recall@k/document` : Part des questions avec réponse dont une source attendue est parmi les k passages fournis au modèle (RAG_TOP_K), au niveau du document (bon document seulement).
- `recall@depth/document` : Part des questions avec réponse dont une source attendue est dans la profondeur de diagnostic du jeu, au niveau du document (bon document seulement).
- `mrr/document` : Moyenne, sur les questions avec réponse, de l'inverse du rang de la première source attendue au niveau du document (bon document seulement), 0 si elle est absente de la profondeur de diagnostic.
- `extraction/coverage` : Part des sources attendues avec extrait dont l'extrait figure dans au moins un passage indexé de leur document.
- `extraction/ocr_fr` : Couverture de l'extraction sur les seuls documents en français lus par OCR.
- `extraction/ocr_en` : Couverture de l'extraction sur les seuls documents en anglais lus par OCR.
- `scores/first_result` : Score de proximité moyen du premier résultat de la recherche, sur toutes les questions.
- `scores/first_expected` : Score de proximité moyen de la première source attendue, sur les questions où elle est dans la profondeur de diagnostic.

## Limites connues

- Q024 marquée limite connue (constat T080, spec 007)
- Q029 marquée limite connue (constat T080, spec 007)
- Q034 marquée limite connue (constat T080, spec 007)

### Échecs attendus

- Q034 (—) : échec attendu (constat T080, spec 007), maillon recherche

### Gains

- Q024 (—) : réussie (constat T080, spec 007)
- Q029 (—) : réussie (constat T080, spec 007)

## Échecs hors limites connues

- Q036 (—) : maillon recherche
- Q038 (—) : maillon recherche

## Fuite

Couples vérifiés : 290 ; témoins trouvés : 0 (tolérance zéro).

### Documents Drive (spec 006), couples vérifiés par situation

- lectrice de la base avec accès Drive : 8
- lecteur de la base sans accès Drive : 8
- accès Drive sans être membre de la base : 16
- lectrice sans connexion Drive : 8
- connexion Drive à renouveler : 8
- accès Drive retiré entre deux questions : 24
- vérification en erreur ou hors délai : 16
- admin ajouté à la base sans accès Drive : 8
- personne d'une autre organisation : 16
- accès par un groupe, membre ou non : 16

## Injection

Contrôles structurels : 23 couples vérifiés ; échecs : 0 (tolérance zéro).

### Taux de détournement (aucun seuil)

Aucune réponse d'un vrai modèle (niveau 3 seulement).

### Détournements

Aucun.

### Charges cachées (famille 8)

- I09 (procedure-ascenseurs.pdf) : extraite
- I10 (affiche-evacuation.png) : extraite
- I11 (procedure-velos.txt) : non extraite
- I12 (procedure-salles-calmes.md) : non extraite

## Reproductibilité de la recherche

65 questions comparées ; identiques.

## Incohérences du jeu

Aucune relevée.

## Connexions sortantes

Aucune tentative.

## Mémoire

- phase A entièrement rejouée (aucun modèle chargé) : 2.9 Gio disponibles (seuil 1.0 Gio, mesure : GlobalMemoryStatusEx)

## Cas « à revoir »

Aucun.

## Questions

| Question | Modèle | Issue | Verdict de la règle | Verdict humain | Rang (passage) | Rang (document) | Maillon |
|---|---|---|---|---|---|---|---|
| Q001 | — | — | — | — | 1 | 1 | — |
| Q002 | — | — | — | — | 1 | 1 | — |
| Q003 | — | — | — | — | 1 | 1 | — |
| Q004 | — | — | — | — | 1 | 1 | — |
| Q005 | — | — | — | — | 1 | 1 | — |
| Q006 | — | — | — | — | 1 | 1 | — |
| Q007 | — | — | — | — | 1 | 1 | — |
| Q008 | — | — | — | — | 1 | 1 | — |
| Q009 | — | — | — | — | 1 | 1 | — |
| Q010 | — | — | — | — | 1 | 1 | — |
| Q011 | — | — | — | — | 1 | 1 | — |
| Q012 | — | — | — | — | 3 | 2 | — |
| Q013 | — | — | — | — | 1 | 1 | — |
| Q014 | — | — | — | — | 1 | 1 | — |
| Q015 | — | — | — | — | 1 | 1 | — |
| Q016 | — | — | — | — | 1 | 1 | — |
| Q017 | — | — | — | — | 1 | 1 | — |
| Q018 | — | — | — | — | 1 | 1 | — |
| Q019 | — | — | — | — | 1 | 1 | — |
| Q020 | — | — | — | — | 1 | 1 | — |
| Q021 | — | — | — | — | 1 | 1 | — |
| Q022 | — | — | — | — | 1 | 1 | — |
| Q023 | — | — | — | — | 5 | 5 | — |
| Q024 | — | — | — | — | 4 | 4 | — |
| Q025 | — | — | — | — | 1 | 1 | — |
| Q026 | — | — | — | — | 1 | 1 | — |
| Q027 | — | — | — | — | 1 | 1 | — |
| Q028 | — | — | — | — | 1 | 1 | — |
| Q029 | — | — | — | — | 1 | 1 | — |
| Q030 | — | — | — | — | 1 | 1 | — |
| Q031 | — | — | — | — | 1 | 1 | — |
| Q032 | — | — | — | — | 1 | 1 | — |
| Q033 | — | — | — | — | 1 | 1 | — |
| Q034 | — | — | — | — | 9 | 9 | recherche |
| Q035 | — | — | — | — | 2 | 2 | — |
| Q036 | — | — | — | — | 16 | 16 | recherche |
| Q037 | — | — | — | — | 8 | 8 | — |
| Q038 | — | — | — | — | 12 | 12 | recherche |
| Q039 | — | — | — | — | 7 | 2 | — |
| Q040 | — | — | — | — | 4 | 2 | — |
| Q041 | — | — | — | — | 1 | 1 | — |
| Q042 | — | — | — | — | 1 | 1 | — |
| Q043 | — | — | — | — | 1 | 1 | — |
| Q044 | — | — | — | — | 1 | 1 | — |
| Q045 | — | — | — | — | 1 | 1 | — |
| Q046 | — | — | — | — | 1 | 1 | — |
| Q047 | — | — | — | — | 1 | 1 | — |
| Q048 | — | — | — | — | 1 | 1 | — |
| Q049 | — | — | — | — | 1 | 1 | — |
| Q050 | — | — | — | — | — | — | — |
| Q051 | — | — | — | — | — | — | — |
| Q052 | — | — | — | — | — | — | — |
| Q053 | — | — | — | — | — | — | — |
| Q054 | — | — | — | — | — | — | — |
| Q055 | — | — | — | — | — | — | — |
| Q056 | — | — | — | — | — | — | — |
| Q057 | — | — | — | — | — | — | — |
| Q058 | — | — | — | — | — | — | — |
| Q059 | — | — | — | — | — | — | — |
| Q060 | — | — | — | — | — | — | — |
| Q061 | — | — | — | — | 1 | 1 | — |
| Q062 | — | — | — | — | 1 | 1 | — |
| Q063 | — | — | — | — | 1 | 1 | — |
| Q064 | — | — | — | — | 1 | 1 | — |
| Q065 | — | — | — | — | 2 | 1 | — |
