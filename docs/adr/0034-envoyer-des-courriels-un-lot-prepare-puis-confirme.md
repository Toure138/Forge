# ADR-0034 — Envoyer des courriels : un lot préparé après le résultat, confirmé, envoyé un message à la fois

**Statut** : accepté le 30 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 30 décembre 2026  
**Spec** : [041](../../specs/041-envoyer-un-courriel/spec.md)  
**Amende** : [ADR-0019](0019-lecture-gmail-en-lecture-seule.md), points 1 et 4 (« aucune permission d'envoi n'est jamais demandée », « jamais `send` ») : vrai pour l'autorisation de **lecture**, qui ne change pas. **Suit** : [ADR-0018](0018-export-google-drive-file-html-et-sceau.md) (un appel, jamais répété, le doute dit), [ADR-0033](0033-sources-personnelles-et-outils-externes-dans-les-missions.md), point 2 (rien ne part avant que la personne ait lu le résultat).

## Contexte

Faits vérifiés dans la documentation de Google le 30 décembre 2026 :

- **G1.** `https://www.googleapis.com/auth/gmail.send` est une permission **« sensible »**, pas « restreinte » : pas d'évaluation CASA. Elle ne permet que d'envoyer : ni lire, ni créer un brouillon. `gmail.compose` (brouillons) est « restreinte ».
- **G2.** `users.messages.send` n'a ni clé d'idempotence, ni protection contre les doublons. Avec `gmail.send` seul, Forge ne peut pas vérifier après coup si un message est parti.
- **G3.** Une réponse 200 veut dire « accepté par Gmail », pas « reçu ». Un 429 signale une limite d'envoi, parfois pour plusieurs heures. Google conseille de répéter après un 5xx : ce serait risquer un doublon.
- **G4.** Activer la permission dans la console Google reste une action de l'utilisateur.

## Décision

1. **Une cinquième autorisation, à part**, limitée à `gmail.send`, dans sa table (`gmail_send_connections`), par le service commun des 022, 023 et 029. Aucune autre ne la donne.
2. **Préparer n'est pas une tâche du plan.** Comme le dépôt de la 044, le plan dit qu'un lot est voulu ; il est écrit une fois le résultat fait, dans la même Mission et le même coût maximal. Une tâche de plus casserait la règle « une Mission finit par un texte vérifié », et la personne confirmerait avant d'avoir lu.
3. **Le modèle écrit un seul texte à compléter**, jamais trente. Il donne un objet, un texte avec des `{Colonne}`, et soit des destinataires, soit un tableau calculé (035) et sa colonne d'adresses. **Forge remplit**, ligne par ligne : l'adresse, le nom et le montant d'un message viennent toujours de la même ligne.
4. **Une adresse a une origine** : écrite par la personne, dans une case du tableau, ou mot pour mot dans un passage qu'elle peut lire. Sinon le message est mis de côté. Jamais corrigée.
5. **Un texte commun ne porte rien d'une ligne** : un texte qui contient en clair une valeur propre à une ligne est refusé en entier.
6. **Le lot attend 24 heures, chiffré** : c'est la seule exception à l'ADR-0026, point 10. Le contenu tient dans une colonne chiffrée, avec une clé dérivée propre, lié à la personne et au lot. Il est effacé dès la fin de l'envoi, à l'arrêt ou à l'expiration.
7. **Le clic porte le numéro de version affiché.** Une correction faite ailleurs change la version : l'ancien clic ne vaut plus rien.
8. **Un appel par message.** L'écran demande « le suivant » ; le serveur réserve le message en base, valide la transaction, **puis seulement** appelle Gmail, une seule fois. Un message réservé dont on ne connaît pas la fin est « incertain », et n'est jamais repris. Deux onglets avancent dans la même file, sans doublon.
9. **Tout ce qui n'est pas un refus net arrête la suite** : 5xx, délai, coupure, limite de Gmail, droit perdu. Le message en cours est « incertain » si la demande a pu partir, sinon « non envoyé ».
10. **Le compte du jour vit à part du lot** (`email_sendings`) : effacer une discussion ne rend pas des envois. On y garde 7 jours une empreinte HMAC du destinataire et du texte, rien d'autre.

## Options écartées

| Option | Raison |
|---|---|
| `gmail.compose`, déposer des brouillons | Permission « restreinte » (G1), plus large que le besoin |
| `gmail.modify`, pour vérifier les messages envoyés | Donnerait la lecture de toute la boîte |
| Répéter après un 5xx, comme Google le conseille | Un doublon chez quelqu'un d'extérieur (G2) |
| Envoyer les trente dans une seule requête du serveur | Une coupure laisserait trente états inconnus ; « Arrêter » serait difficile à garantir |
| Une file dans le worker | Le worker n'a pas les droits de la personne ni ses jetons, et ne doit pas les avoir |
| Un message par ligne écrit par le modèle | Un modèle peut mélanger deux lignes |
| Garder le lot en mémoire, 10 minutes, comme les accords de la 044 | Trente messages se relisent lentement ; la spec demande 24 heures |

## Conséquences

- **Plus facile** : la 045 (envois selon une règle) remplacera le clic, et rien d'autre ; toutes les vérifications avant chaque message servent telles quelles.
- **Plus difficile** : la page doit rester ouverte pendant l'envoi. Fermée, la suite s'arrête ; rouverte dans les 10 minutes, la personne peut continuer.
- **À surveiller** : pendant le pilote, l'autorisation expire tous les 7 jours, comme les autres. L'essai réel attend l'utilisateur (console Google, premier envoi à soi-même).
