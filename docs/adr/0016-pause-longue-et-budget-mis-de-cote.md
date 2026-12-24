# ADR-0016 — Pause longue d'un workflow et budget mis de côté

**Statut** : accepté par l'utilisateur le 24 décembre 2026  
**Date** : 24 décembre 2026  
**Spec** : [018](../../specs/018-premiers-workflows/spec.md)  
**Complète** : [ADR-0003](0003-persistance-et-contexte-de-securite.md), point 3 (liste fermée de fonctions `SECURITY DEFINER`) ; [ADR-0014](0014-analyste-graphe-fixe-et-accord-en-base.md) ; [ADR-0015](0015-compteur-de-depense-de-la-plateforme.md)

## Contexte

Une étape « Faire valider » peut attendre 24 heures, page fermée et serveur redémarré. Pendant ce temps :

- aucun texte de document ni note ne doit être conservé ;
- le reste du budget est « mis de côté », et ce qui a servi est « dépensé » ;
- après l'heure limite, le texte est effacé et le budget rendu en une heure au plus, **même si personne ne revient**.

Or chaque ligne privée n'est visible que par sa personne (RLS), et une réservation de la 013 n'est réglée que par le programme qui l'a ouverte.

## Décision

1. **La pause est une ligne en base**, comme l'accord de l'Analyste. Elle garde le numéro de l'étape, des identifiants et le texte à approuver, jamais l'état du graphe. L'accord lance une nouvelle exécution du graphe à l'étape suivante.
2. **À chaque pause et à chaque reprise, la réservation est coupée en deux** dans une seule transaction : une part réglée au coût réel, une part neuve pour le reste, dans le même mois. Le total ne change pas.
3. **Le worker termine les attentes expirées**, dans une tâche à côté de sa boucle, toutes les 5 minutes.
4. **Deux fonctions `SECURITY DEFINER`** appartiennent à un nouveau rôle, `forge_expiry` (`NOLOGIN`, `NOBYPASSRLS`) : l'une pour l'expiration, exécutable par `forge_worker` seul ; l'autre pour un départ, exécutable par `forge_app` et limitée à l'organisation active. Ce rôle efface les textes sans pouvoir les lire.
5. **Un seul ordre de verrous** : personne, adhésion, workflow, exécutions, mois de la plateforme (du plus ancien au plus récent), réservation, compte de la personne.

## Options écartées

| Option | Pour | Contre |
|---|---|---|
| `interrupt()` et checkpointer LangGraph | Mécanisme prévu pour cela | Conserve les passages et les notes ; usage unique, expiration et budget resteraient à écrire |
| Rendre le reste à la pause, réserver de nouveau à l'accord | Rien n'est bloqué | Une exécution déjà payée en partie pourrait être refusée à la reprise |
| Tâche périodique dans l'API | Aucun rôle de plus pour le worker | L'API ne voit qu'une organisation et une personne à la fois ; avec plusieurs processus, plusieurs tâches |
| Droits directs de `forge_worker` sur les exécutions | Aucune fonction | Le worker pourrait lire des textes privés |
| Fonctions possédées par `forge_spending` | Aucun nouveau rôle | L'ADR-0015 limite ce rôle à une seule table, sans organisation |
| Service planifié séparé | Indépendant de l'indexation | Un programme de plus à installer et à surveiller |

## Conséquences

- La liste blanche des fonctions `SECURITY DEFINER` passe de sept à neuf, et Forge compte un rôle Postgres de plus. En production, il devra exister avant la migration `0013`.
- La promesse d'une heure dépend du worker. S'il est arrêté, l'accord est quand même refusé après 24 heures ; le reste attend son redémarrage ou le retour de la personne.
- Un arrêt du serveur **pendant** une étape laisse toute la réserve en cours comptée, comme dans la 013.
- Aucune reprise d'une étape interrompue n'est possible, puisque rien n'en est gardé.

## Amendement du 2026-12-25 — accepté

**Statut** : accepté par l'utilisateur le 2026-12-25, avec le [plan de la spec 020](../../specs/020-partage-workflows/plan.md) (FR-12, FR-21). Il complète les points 3 à 5 de la décision.

1. **Le worker termine aussi les exécutions coupées** par un arrêt du serveur, 10 minutes après la fin du délai de leur étape. Leur réserve reste comptée. Une exécution arrêtée garde ce délai jusqu'à ce que sa fin soit écrite.
2. **Une troisième fonction de `forge_expiry`**, `app_end_workflow_runs`, exécutable par `forge_app` seul et limitée à l'organisation active. Elle termine les exécutions des personnes qui perdent l'accès à un workflow, ou de toutes s'il est supprimé. Elle ne rend que ce qu'exige le journal.
3. **Une suppression détache les exécutions au travail** au lieu de les effacer avec le workflow. Le worker les efface une fois leur fin écrite.
4. **Droits de `forge_expiry`** : il lit en plus le délai, la fin, la raison et le workflow supprimé, modifie le lien vers le workflow, et peut supprimer des exécutions. Il ne lit toujours ni étapes, ni réponses, ni texte en attente.
5. **Ordre des verrous** : les partages s'ajoutent entre le workflow et les exécutions.

La liste blanche passe de neuf à dix fonctions. Aucun rôle Postgres de plus.

| Option écartée | Raison |
|---|---|
| Ouvrir les exécutions au propriétaire du workflow par une politique RLS | Il pourrait les lire |
| Laisser le worker terminer aussi les attentes après un retrait | Le texte et le budget resteraient jusqu'au passage suivant, ou plus si le worker est arrêté |
| Écrire la fin au moment de la suppression | Le coût serait faux chaque fois que le flux est vivant |
