# ADR-0009 — Reclassement local après contrôle des droits

**Statut** — accepté le 22 décembre 2026, comme option désactivée par défaut  
**Date** — 21 décembre 2026  
**Spec** — [010, reclassement de la recherche hybride](../../specs/010-reranking/spec.md)

Le 21 décembre 2026, après un premier report, l'utilisateur a autorisé l'ajout du reclassement comme option. La recherche hybride reste le réglage par défaut. La première campagne de qualité a été interrompue au contrôle de fidélité Drive. [Décision de mise à disposition](../../specs/010-reranking/plan.md#mise-à-disposition-facultative) · [Revue de la campagne](../../specs/010-reranking/review.md)

## Contexte

La recherche hybride fournit un ordre stable des passages que la personne a le droit de voir. La campagne v3 montre que certains passages pertinents apparaissent au-delà du huitième rang. D8 prévoit un reclasseur local multilingue et D9 prévoit le reclassement d'environ 50 candidats. La vérification Drive prévue par la 007 doit intervenir avant qu'un passage ne soit remis au reclasseur. [ADR-0002](0002-architecture-rag-multi-organisations.md#d8-embeddings-et-reranker--modèles-locaux-multilingues) · [Mesure et contrôles de la 007](0008-recherche-mots-exacts-plein-texte-postgres.md)

## Décision

La recherche directe et le RAG réutilisent une seule étape de reclassement, appliquée à la tête des résultats hybrides après le contrôle des droits et la fermeture de la transaction SQL. Le reclasseur local est un processus facultatif distinct du service d'embeddings. Un délai borné et la validation de la réponse déterminent si l'ordre reclassé ou l'ordre hybride complet est rendu. Le score publié demeure la proximité par le sens.

Le modèle de référence est `BAAI/bge-reranker-v2-m3` à la révision épinglée `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`. Le processus charge des artefacts locaux, réutilise le transport authentifié de boucle locale et reçoit la question et les textes autorisés. Le dépôt publié représente environ 2,29 Go sur disque. La mémoire et le délai ont été mesurés. La validation du gain et du budget reste ouverte avant une décision d'activation par défaut. [Révision BAAI et taille des fichiers](https://huggingface.co/BAAI/bge-reranker-v2-m3/tree/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e) · [Plan et protocole de mesure](../../specs/010-reranking/plan.md#budget-et-protocole-de-mesure)

## Alternatives considérées

| Option | Avantage | Limite |
|---|---|---|
| Charger les deux modèles dans le service d'embeddings | Un seul processus à superviser | L'inférence par paires partage la capacité de calcul et la file qui servent déjà les questions et l'ingestion. Libérer la mémoire du reclasseur demande de redémarrer le service des vecteurs. |
| Charger le reclasseur dans l'API | Intégration directe de l'appel | Chaque processus d'API peut charger sa copie des poids. Le cycle de vie de l'inférence devient lié au service HTTP. |
| Processus local distinct | Arrêt indépendant et charge de calcul bornée. L'API peut revenir à l'hybride si le service manque. | Un processus et un secret à gérer, avec un budget de mémoire à mesurer lorsque les embeddings sont actifs. |
| API de reclassement distante | Calcul pris en charge hors du poste | La question et les passages quitteraient le poste et cette variante demanderait une nouvelle décision de confidentialité. |

## Conséquences

Les règles SQL, Drive, citations et choix du modèle de conversation restent les points de contrôle des droits. Le reclasseur augmente le temps de recherche lorsque son service est actif. Les mesures distinguent le coût de ce calcul, les retours à l'hybride et les passages déjà absents des candidats. Une éventuelle activation par défaut dépend de la capacité observée et de la comparaison de niveau 2.

Au niveau 2, le diagnostic est revenu à l'hybride sur les 65 questions de qualité. Les rangs concordent avec la 007, avec 46/49 au rappel@8 et 0,838 au MRR sur les questions communes. Le budget de 2 s à 50 candidats est insuffisant sur le poste mesuré. Le pic résident du reclasseur a atteint 3,20 Gio. Le contrôle de fidélité a arrêté la campagne dès que le préfixe capté et le diagnostic ont divergé. [Mesures et verdict](../../specs/010-reranking/review.md)

**Mesure et décision du 22 décembre 2026.** À 12 candidats et 8 s, 16 lots sur 60 finissent à temps, et la réponse médiane passe de 0,4 à 8,4 s. L'utilisateur garde le reclassement désactivé par défaut, sans nouvelle campagne. Le gain de qualité n'est pas prouvé. Une activation par défaut demanderait un poste plus rapide ou un modèle plus léger, une campagne de niveau 2 et une nouvelle décision. [Mesures](../../specs/010-reranking/plan.md#mise-au-point-t003)
