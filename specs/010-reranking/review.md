# Revue de la campagne T019 du 21 décembre 2026

**Verdict** — campagne de niveau 2 interrompue au contrôle de fidélité Drive. Sur les 65 recherches de qualité, le diagnostic est revenu 65 fois à l'ordre hybride. Les résultats disponibles justifient le maintien de la recherche hybride par défaut. [Résumé partiel](../../backend/tests/evaluations/reports/20261221-2153-n2-103190b9/summary.md)

## Déroulement

La campagne a pris 807 s sur `forge_eval` avec le jeu v3, la même clé de cache que la 007 et BAAI à 50 candidats, révision `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, délai de 2 s. Les 65 diagnostics de qualité comptent 63 refus pour service occupé et 2 délais dépassés. Le contrôle `D03/gina/other_organization/ses-bases` a levé `ChainDiverged` après la comparaison de trois passages captés côté modèle avec trois passages attendus côté diagnostic. La cause exacte de cet écart reste à établir.

Les contrôles achevés couvrent 155 couples de fuite, sans trouvaille ni tentative de connexion sortante. Le rejeu complet des rangs, la matrice Drive complète, les contrôles d'injection et la fuite dans le temps restent à exécuter. La vérification après arrêt confirme 0 octet de données dans les 24 tables de campagne. La mention « réussie (partiel) » du résumé décrit le verdict des contrôles achevés, tandis que le code de sortie 1 signale l'arrêt de l'exécution. Le rapport identifie la révision Git de départ et les modifications locales du code exécuté.

## Classement

Les 65 rangs de passage et de document concordent avec la 007 à corpus v3 identique. Pour les passages, le rappel@8 vaut 51/54 et le MRR 0,844 dans les deux rapports. Les 54 questions avec source attendue ont toutes une source dans le lot. Pour trois questions français vers anglais, la première source attendue est au-delà du huitième rang. [Rapport hybride de la 007](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

| Groupe | Questions | Rappel@1 | Rappel@8 | MRR passage |
|---|---:|---:|---:|---:|
| V3 entière | 65 | 43/54 | 51/54 | 0,844 |
| Références exactes | 10 | 8/10 | 10/10 | 0,883 |
| Français vers anglais | 5 | 0/5 | 2/5 | 0,176 |
| Anglais vers français | 6 | 4/6 | 6/6 | 0,732 |
| Questions françaises | 39 | 24/31 | 28/31 | 0,821 |
| Questions anglaises | 26 | 19/23 | 23/23 | 0,874 |
| Mise au point | 41 | 26/33 | 32/33 | 0,840 |
| Contrôle | 24 | 17/21 | 19/21 | 0,850 |

| Seuil de la 010 | Mesure | Verdict |
|---|---:|---|
| Rappel@8 passage sur les 60 questions communes, au moins 47/49 | 46/49 | Manqué |
| MRR passage sur les 60 questions communes, au moins 0,856 | 0,838 | Manqué |
| Rappel@1 passage « références exactes » en v3, au moins 8/10 | 8/10 | Atteint par le classement hybride issu du repli |

Sur la partie contrôle commune avec la référence, Q015 passe du rang 3 au rang 1 et Q023 du rang 12 au rang 5. Q036 passe du rang 1 au rang 16 et Q038 du rang 1 au rang 12. Le rappel@8 y passe de 16/17 à 15/17 et le MRR de 0,907 à 0,844. Ces écarts existaient déjà dans la 007. [Référence](../../backend/tests/evaluations/reports/reference.json)

## Budget

La RAM libre au départ de T019 était de 4,10 Gio. Le pic résident observé du processus de reclassement est de 3,20 Gio, au-dessus des 2,91 Gio qui avaient servi à calculer le seuil préalable de 3,91 Gio. La marge de 1 Gio reste à confirmer avec cette pointe.

La mesure appariée T002 couvre les 60 lots de 50 candidats sur ce poste avec les embeddings actifs. Elle mesure le temps de bout en bout avec le reclasseur dans le banc, avant son intégration au service local.

| Périmètre | Paires | Hybride médiane / p95 | Tentative médiane / p95 | Replis |
|---|---:|---:|---:|---:|
| Sans Drive | 30 | 420 / 618 ms | 2 400 / 2 509 ms | 30/30 |
| Avec Drive simulé | 30 | 468 / 546 ms | 2 462 / 2 543 ms | 30/30 |

Le délai de 2 s échoue comme budget de calcul complet à 50 candidats sur ce poste. T019 confirme le repli systématique sur les diagnostics de qualité avec le transport du service. La latence appariée de bout en bout avec ce transport et un lot complet reste à mesurer. [Protocole T002](plan.md#mesures-appariées-à-chaud-t002)

## Critères

| Critère | État observé |
|---|---|
| AC-1 | Test factice du passage remonté du 16ᵉ rang, avec identité et source conservées. |
| AC-2 | Contrôle d'accès vérifié en campagne factice. La campagne réelle s'arrête pendant la matrice Drive. |
| AC-3 | Stabilité des égalités et du préfixe vérifiée avec le reclasseur factice. Le rejeu réel complet reste à exécuter. |
| AC-4 | Rangs et effectifs disponibles pour les catégories interlangues et les références exactes. Les recherches réelles de qualité ont utilisé le repli. |
| AC-5 | Affichage et fidélité vérifiés avec le reclasseur factice. La fidélité en campagne réelle échoue au contrôle Drive. |
| AC-6 | Retour à l'ordre hybride vérifié par les tests factices et observé pour les 65 diagnostics réels. |
| AC-7 | Parcours sans passage vérifié avec les modèles factices. |
| AC-8 | Validation inachevée, deux seuils manqués sur les données disponibles et rejeu complet restant à exécuter. |
| AC-9 | Budget de 2 s manqué à 50 candidats. Le pic résident observé demande une nouvelle mesure de la marge mémoire. |

La décision sur la fenêtre, le délai et la configuration de la prochaine mesure reste ouverte en T003. Une nouvelle campagne demande son propre accord. [Critères de la spec et décisions](spec.md)
