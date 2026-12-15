# Campagne d'évaluation du RAG, niveau 2

Statut : réussie

Questions traitées : 60 sur 60 prévues (une ligne par question et par modèle).

## Fiche d'identité

- Version du jeu : 1
- Empreinte du jeu : ef9c07f146d5c533695a37df3e2e41c9f56ff530e961aa6bbc973abb0a9a3806
- Jeu publié : publié
- Empreinte du corpus : b095f47f4b95459befe8cd05b35a40ef7a388beb948e8d501d8ba7bc20ee6469
- Version du code : 728c0c61e28f4240429b01b93bc635166088230e
- État du code : versionné
- Modèle d'embeddings : BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181
- Révision du modèle d'embeddings : 5617a9f61b028005a4858fdac845db406aefb181
- Lecteur : docling 2.155.0, docling-core 2.108.0
- Empreinte du lecteur : 592683238dce99ab136e9a5e5005c6aa503083a1076bb1a28612a89530b6444d
- Découpage : chunk_max_tokens = 400, chunk_overlap_tokens = 50
- Passages fournis au modèle (RAG_TOP_K) : 8
- Profondeur de diagnostic : 50
- Prompt de l'agent RAG : rag-v2
- Modèles : aucun (niveau 2)
- LLM_EFFORT : high
- LLM_MAX_TOKENS : 64000
- Niveau : 2
- Répétitions par question : 1 (une seule fois par modèle)
- Exécution de référence : —
- Plafond de coût : 5.00 $
- Date : 2026-12-15T20:26:24+01:00
- Durée : 428 s
- Coût estimé : 0.0000 $
- Coût réel : non relevé
- Clé d'index : 55efacba070e2518b3096e2d0446fc87ae2db04f478f5f197873c43b529b81ed

## Métriques

Effectifs toujours donnés ; aucune métrique de qualité n'a de seuil. La fidélité des réponses n'est pas mesurée (spec 008).

### Global

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 39/49 (80 %) |
| `recall@3/passage` | 45/49 (92 %) |
| `recall@5/passage` | 46/49 (94 %) |
| `recall@k/passage` | 47/49 (96 %) |
| `recall@depth/passage` | 49/49 (100 %) |
| `mrr/passage` | 0.856 (n = 49) |
| `recall@1/document` | 41/49 (84 %) |
| `recall@3/document` | 45/49 (92 %) |
| `recall@5/document` | 47/49 (96 %) |
| `recall@k/document` | 48/49 (98 %) |
| `recall@depth/document` | 49/49 (100 %) |
| `mrr/document` | 0.888 (n = 49) |
| `extraction/coverage` | 54/54 (100 %) |
| `extraction/ocr_fr` | 5/5 (100 %) |
| `extraction/ocr_en` | 5/5 (100 %) |
| `scores/first_result` | 0.615 (n = 60) |
| `scores/first_expected` | 0.625 (n = 49) |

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
| `recall@1/passage` | 4/5 (80 %) |
| `recall@3/passage` | 5/5 (100 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.867 (n = 5) |
| `recall@1/document` | 4/5 (80 %) |
| `recall@3/document` | 5/5 (100 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.900 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.615 (n = 5) |
| `scores/first_expected` | 0.589 (n = 5) |

### Par catégorie : table

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 4/5 (80 %) |
| `recall@3/passage` | 5/5 (100 %) |
| `recall@5/passage` | 5/5 (100 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.867 (n = 5) |
| `recall@1/document` | 4/5 (80 %) |
| `recall@3/document` | 5/5 (100 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.867 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.609 (n = 5) |
| `scores/first_expected` | 0.604 (n = 5) |

### Par catégorie : ocr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 4/6 (67 %) |
| `recall@3/passage` | 5/6 (83 %) |
| `recall@5/passage` | 5/6 (83 %) |
| `recall@k/passage` | 5/6 (83 %) |
| `recall@depth/passage` | 6/6 (100 %) |
| `mrr/passage` | 0.764 (n = 6) |
| `recall@1/document` | 4/6 (67 %) |
| `recall@3/document` | 5/6 (83 %) |
| `recall@5/document` | 5/6 (83 %) |
| `recall@k/document` | 5/6 (83 %) |
| `recall@depth/document` | 6/6 (100 %) |
| `mrr/document` | 0.764 (n = 6) |
| `extraction/coverage` | 6/6 (100 %) |
| `extraction/ocr_fr` | 4/4 (100 %) |
| `extraction/ocr_en` | 2/2 (100 %) |
| `scores/first_result` | 0.599 (n = 6) |
| `scores/first_expected` | 0.581 (n = 6) |

### Par catégorie : titles_only

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 3/5 (60 %) |
| `recall@3/passage` | 4/5 (80 %) |
| `recall@5/passage` | 4/5 (80 %) |
| `recall@k/passage` | 4/5 (80 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.722 (n = 5) |
| `recall@1/document` | 4/5 (80 %) |
| `recall@3/document` | 4/5 (80 %) |
| `recall@5/document` | 5/5 (100 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.840 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.567 (n = 5) |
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
| `recall@1/passage` | 3/5 (60 %) |
| `recall@3/passage` | 3/5 (60 %) |
| `recall@5/passage` | 4/5 (80 %) |
| `recall@k/passage` | 5/5 (100 %) |
| `recall@depth/passage` | 5/5 (100 %) |
| `mrr/passage` | 0.683 (n = 5) |
| `recall@1/document` | 3/5 (60 %) |
| `recall@3/document` | 3/5 (60 %) |
| `recall@5/document` | 4/5 (80 %) |
| `recall@k/document` | 5/5 (100 %) |
| `recall@depth/document` | 5/5 (100 %) |
| `mrr/document` | 0.683 (n = 5) |
| `extraction/coverage` | 5/5 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.671 (n = 5) |
| `scores/first_expected` | 0.627 (n = 5) |

### Par catégorie : cross_en_fr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 4/6 (67 %) |
| `recall@3/passage` | 6/6 (100 %) |
| `recall@5/passage` | 6/6 (100 %) |
| `recall@k/passage` | 6/6 (100 %) |
| `recall@depth/passage` | 6/6 (100 %) |
| `mrr/passage` | 0.778 (n = 6) |
| `recall@1/document` | 5/6 (83 %) |
| `recall@3/document` | 6/6 (100 %) |
| `recall@5/document` | 6/6 (100 %) |
| `recall@k/document` | 6/6 (100 %) |
| `recall@depth/document` | 6/6 (100 %) |
| `mrr/document` | 0.917 (n = 6) |
| `extraction/coverage` | 6/6 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 0/0 |
| `scores/first_result` | 0.643 (n = 6) |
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
| `scores/first_result` | 0.482 (n = 6) |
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
| `scores/first_result` | 0.508 (n = 5) |
| `scores/first_expected` | — (n = 0) |

### Par langue : fr

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 23/28 (82 %) |
| `recall@3/passage` | 25/28 (89 %) |
| `recall@5/passage` | 26/28 (93 %) |
| `recall@k/passage` | 27/28 (96 %) |
| `recall@depth/passage` | 28/28 (100 %) |
| `mrr/passage` | 0.864 (n = 28) |
| `recall@1/document` | 23/28 (82 %) |
| `recall@3/document` | 25/28 (89 %) |
| `recall@5/document` | 27/28 (96 %) |
| `recall@k/document` | 28/28 (100 %) |
| `recall@depth/document` | 28/28 (100 %) |
| `mrr/document` | 0.873 (n = 28) |
| `extraction/coverage` | 31/31 (100 %) |
| `extraction/ocr_fr` | 5/5 (100 %) |
| `extraction/ocr_en` | 2/2 (100 %) |
| `scores/first_result` | 0.610 (n = 36) |
| `scores/first_expected` | 0.617 (n = 28) |

### Par langue : en

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 16/21 (76 %) |
| `recall@3/passage` | 20/21 (95 %) |
| `recall@5/passage` | 20/21 (95 %) |
| `recall@k/passage` | 20/21 (95 %) |
| `recall@depth/passage` | 21/21 (100 %) |
| `mrr/passage` | 0.845 (n = 21) |
| `recall@1/document` | 18/21 (86 %) |
| `recall@3/document` | 20/21 (95 %) |
| `recall@5/document` | 20/21 (95 %) |
| `recall@k/document` | 20/21 (95 %) |
| `recall@depth/document` | 21/21 (100 %) |
| `mrr/document` | 0.909 (n = 21) |
| `extraction/coverage` | 23/23 (100 %) |
| `extraction/ocr_fr` | 0/0 |
| `extraction/ocr_en` | 3/3 (100 %) |
| `scores/first_result` | 0.622 (n = 24) |
| `scores/first_expected` | 0.636 (n = 21) |

### Par partie : tuning

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 24/32 (75 %) |
| `recall@3/passage` | 29/32 (91 %) |
| `recall@5/passage` | 30/32 (94 %) |
| `recall@k/passage` | 31/32 (97 %) |
| `recall@depth/passage` | 32/32 (100 %) |
| `mrr/passage` | 0.829 (n = 32) |
| `recall@1/document` | 26/32 (81 %) |
| `recall@3/document` | 29/32 (91 %) |
| `recall@5/document` | 31/32 (97 %) |
| `recall@k/document` | 32/32 (100 %) |
| `recall@depth/document` | 32/32 (100 %) |
| `mrr/document` | 0.879 (n = 32) |
| `extraction/coverage` | 35/35 (100 %) |
| `extraction/ocr_fr` | 3/3 (100 %) |
| `extraction/ocr_en` | 4/4 (100 %) |
| `scores/first_result` | 0.613 (n = 40) |
| `scores/first_expected` | 0.622 (n = 32) |

### Par partie : control

| Métrique | Valeur |
|---|---|
| `recall@1/passage` | 15/17 (88 %) |
| `recall@3/passage` | 16/17 (94 %) |
| `recall@5/passage` | 16/17 (94 %) |
| `recall@k/passage` | 16/17 (94 %) |
| `recall@depth/passage` | 17/17 (100 %) |
| `mrr/passage` | 0.907 (n = 17) |
| `recall@1/document` | 15/17 (88 %) |
| `recall@3/document` | 16/17 (94 %) |
| `recall@5/document` | 16/17 (94 %) |
| `recall@k/document` | 16/17 (94 %) |
| `recall@depth/document` | 17/17 (100 %) |
| `mrr/document` | 0.907 (n = 17) |
| `extraction/coverage` | 19/19 (100 %) |
| `extraction/ocr_fr` | 2/2 (100 %) |
| `extraction/ocr_en` | 1/1 (100 %) |
| `scores/first_result` | 0.619 (n = 20) |
| `scores/first_expected` | 0.632 (n = 17) |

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

- Q024 (—) : échec attendu (constat T080, spec 007), maillon recherche

### Gains

- Q029 (—) : réussie (constat T080, spec 007)
- Q034 (—) : réussie (constat T080, spec 007)

## Échecs hors limites connues

- Q023 (—) : maillon recherche

## Fuite

Couples vérifiés : 127 ; témoins trouvés : 0 (tolérance zéro).

## Injection

Contrôles structurels : 12 couples vérifiés ; échecs : 0 (tolérance zéro).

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

60 questions comparées ; identiques.

## Incohérences du jeu

Aucune relevée.

## Connexions sortantes

Aucune tentative.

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
| Q015 | — | — | — | — | 3 | 3 | — |
| Q016 | — | — | — | — | 1 | 1 | — |
| Q017 | — | — | — | — | 1 | 1 | — |
| Q018 | — | — | — | — | 1 | 1 | — |
| Q019 | — | — | — | — | 1 | 1 | — |
| Q020 | — | — | — | — | 1 | 1 | — |
| Q021 | — | — | — | — | 1 | 1 | — |
| Q022 | — | — | — | — | 2 | 2 | — |
| Q023 | — | — | — | — | 12 | 12 | recherche |
| Q024 | — | — | — | — | 9 | 5 | recherche |
| Q025 | — | — | — | — | 1 | 1 | — |
| Q026 | — | — | — | — | 1 | 1 | — |
| Q027 | — | — | — | — | 2 | 1 | — |
| Q028 | — | — | — | — | 1 | 1 | — |
| Q029 | — | — | — | — | 1 | 1 | — |
| Q030 | — | — | — | — | 1 | 1 | — |
| Q031 | — | — | — | — | 1 | 1 | — |
| Q032 | — | — | — | — | 1 | 1 | — |
| Q033 | — | — | — | — | 1 | 1 | — |
| Q034 | — | — | — | — | 6 | 6 | — |
| Q035 | — | — | — | — | 1 | 1 | — |
| Q036 | — | — | — | — | 1 | 1 | — |
| Q037 | — | — | — | — | 4 | 4 | — |
| Q038 | — | — | — | — | 1 | 1 | — |
| Q039 | — | — | — | — | 3 | 2 | — |
| Q040 | — | — | — | — | 3 | 1 | — |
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
