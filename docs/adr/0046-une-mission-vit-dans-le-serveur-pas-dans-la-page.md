# ADR-0046 : une mission vit dans le serveur, pas dans la page

- **Statut** : accepté (2027-01-01, spec 059)
- **Complète** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md)

## Contexte

Une exécution avançait avec la réponse HTTP de la page : la fermer l'annulait. Une mission peut durer trente minutes.

## Décision

1. Une mission approuvée avance dans une **tâche du processus de l'API**, qui n'appartient à aucune requête. Les pages ne font que la suivre.
2. Ses événements restent **en mémoire** jusqu'à sa fin, pour une page qui revient. Ce qu'elle montrait pour un accord est oublié dès que l'accord est donné, refusé ou passé.
3. La base ne reçoit qu'un booléen de plus : finie sans que la personne la voie.
4. À l'arrêt du serveur, chaque mission en cours est annulée et sa fin écrite.

## Écarté

- **Le worker** : il n'a ni les clients de Google, ni les droits de lecture d'une personne ; les demandes d'accord devraient passer par la base, avec leur contenu.
- **Un point de reprise LangGraph en base** : il écrirait des passages de documents, ce que l'ADR-0026 refuse.

## Conséquences

- Un redémarrage du serveur arrête les missions en cours.
- Avec plusieurs processus d'API, il faudrait diriger une personne vers celui de sa mission.
