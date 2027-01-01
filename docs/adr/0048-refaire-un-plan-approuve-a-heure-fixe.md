# ADR-0048 : refaire un plan approuvé, à heure fixe

- **Statut** : accepté (2027-01-01, spec 063)
- **Complète** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md), [ADR-0046](0046-une-mission-vit-dans-le-serveur-pas-dans-la-page.md)

## Contexte

Une mission ne part que par l'accord de sa personne, sur un plan précis. Une tâche régulière part sans elle.

## Décision

1. L'accord porte sur un **plan figé**, ses bases et leurs niveaux, ses modèles et leurs fournisseurs, un coût maximal par fois et un horaire. Forge en garde une empreinte ; le moindre écart met la tâche en pause.
2. Seules les capacités qui **lisent et écrivent dans Forge** sont permises : chercher, lire, tableau, calculer, rédiger. Rien ne sort : le principe IV n'a pas de nouvelle exception.
3. La boucle vit dans le **processus de l'API**, comme les missions. Une fonction `SECURITY DEFINER` réserve une tâche et ne rend que des identifiants ; tout le reste se fait avec les droits de la personne, sous son RLS.
4. L'horaire est lu et calculé par du **code**, jamais par un modèle.

## Écarté

- **Refaire un plan chaque fois** : la personne n'aurait rien approuvé de ce qui tourne.
- **Le worker** : il n'a pas les droits de lecture d'une personne (ADR-0046).
- **Un planificateur externe** (cron, Celery) : un service de plus, pour une requête toutes les trente secondes.

## Conséquences

- Forge éteint, rien ne part ; au retour, une seule exécution rattrape.
- Changer le plan, c'est refaire la demande.
