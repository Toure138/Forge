# ADR-0030 — Choisir le mode et le modèle : des faits, puis une règle

- **Statut** : accepté
- **Date** : 2026-12-30
- **Spec** : [038](../../specs/038-choix-du-mode-et-du-modele/spec.md)
- **Complète** : [ADR-0004](0004-passerelle-modeles.md), [ADR-0015](0015-compteur-de-depense-de-la-plateforme.md), [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md) point 7

## Contexte

La personne doit choisir l'agent et le modèle avant d'écrire. Se tromper coûte. Un modèle pourrait choisir à sa place, mais son choix ne s'explique pas, change d'un jour à l'autre et peut être tourné par un texte collé dans la demande.

## Décision

1. **Le modèle relève, la règle choisit.** Un appel court rend sept faits fermés (documents nécessaires, nombre de documents, livrables, étapes, calcul, fichier, web, clarté). Il ne connaît ni les modes, ni les modèles. Une fonction pure, versionnée, choisit le mode. Faits absents, illisibles ou contradictoires : « Question sur documents ».
2. **L'appel n'a lieu que si son maximum tient sous 0,002 $**, et dure 4 secondes au plus (2 à l'origine ; mesure du 2027-01-01 : Claude Haiku 5.5 répond en 2,1 secondes, 2,9 au plus, avec l'effort le plus bas).
3. **Trois rangs, fixés par l'organisation** : rapide, équilibré, fort. Un rang est un identifiant de modèle permis. Vide, il vaut le modèle par défaut. Un rang n'ouvre aucun droit : il passe par `decide()`, comme un modèle demandé par la personne, avec les refus d'aujourd'hui.
4. **Le modèle suit la tâche, dans les Missions.** Une règle pure donne le rang de chaque tâche. Le plan montre le modèle de chacune, l'empreinte de l'accord les contient, et le coût maximal est calculé avec eux.
5. **Le prix suit le modèle appelé.** `MeteredModel` connaît son entrée ; `Meter` s'en sert pour réserver et compter. Aucun autre endroit ne choisit un prix.
6. **Une conversation garde son agent et son modèle.** Changer de mode ou de modèle refait la demande dans une nouvelle discussion. Un seul agent dans une seule discussion est l'affaire de la 040.

## Options écartées

| Option | Raison |
|---|---|
| Demander « quel mode ? » au modèle | Ni explicable, ni stable ; un texte collé peut l'influencer |
| Une note calculée à partir de poids | Aucune mesure ne justifie des poids |
| Des mots-clés, sans modèle | Trop fragile en français libre ; reste la règle de repli |
| Classer les modèles par leur prix | Le prix ne dit pas la capacité ; l'organisation décide |
| Passer à un autre modèle quand le rang est indisponible | Changement en silence, interdit par la 003 |

## Conséquences

- **Plus facile** : dire pourquoi un mode a été choisi ; tester chaque ligne du tableau.
- **Plus difficile** : une Mission peut envoyer ses textes à plusieurs fournisseurs. Chacun est montré avant l'accord, et chacun doit être permis pour les bases du plan.
- **À surveiller** : sans modèle « rapide » assez peu cher, les faits ne sont pas relevés, et l'automatique répond toujours par une question sur documents. L'écran le dit.
