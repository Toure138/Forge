# ADR-0035 — Envoyer des courriels selon une règle approuvée d'avance

**Statut** : **proposé** le 30 décembre 2026. Attend l'accord explicite de l'utilisateur : il amende la constitution. Aucun code avant.  
**Spec** : [045](../../specs/045-envois-selon-une-regle/spec.md)  
**Amenderait** : la [constitution](../constitution.md), principe IV. **Suit** : [ADR-0034](0034-envoyer-des-courriels-un-lot-prepare-puis-confirme.md), dont toutes les vérifications avant chaque message restent.

## Contexte

La constitution dit : « Toute action à effet de bord irréversible (écriture externe, paiement, envoi d'email) passe par une validation humaine ». La 041 l'applique par un clic par lot. Pour une relance identique chaque semaine, ce clic finit par être donné sans lire.

## Décision proposée

Ajouter cette phrase, et elle seule, au principe IV :

> **Une seule exception** : un courriel envoyé selon une règle que la personne a elle-même activée (ADR-0035). La règle fixe le texte entier, la source des destinataires, le nombre, la fréquence et une date de fin. Aucun modèle n'écrit ni ne choisit rien de ce qui part. Le moindre écart redemande la validation.

Avec ces conséquences, non négociables :

1. La validation humaine ne disparaît pas, elle change de moment : la personne approuve chaque mot, après avoir vu les vrais messages du jour, avec une connexion récente.
2. La règle ne vaut que pour les courriels. Un paiement, une écriture dans un autre service ou une page web n'y entrent jamais sans un nouvel ADR.
3. La personne lance toujours la méthode elle-même. Rien ne part à une heure fixe, en son absence.
4. Coupé par défaut dans chaque organisation, par un réglage séparé de la 041.

## Options écartées

| Option | Raison |
|---|---|
| Garder la 041 seule | C'est le choix par défaut si cet ADR est refusé ; il reste sûr, au prix d'un clic par lot |
| Laisser un modèle écrire chaque message, avec un contrôle | Personne n'aurait approuvé les mots qui partent |
| Un accord général « envoie sans me demander » | Il ne dit ni quoi, ni à qui, ni combien |

## Conséquences

- **Plus facile** : une relance habituelle demande un lancement, plus un clic.
- **Plus difficile** : une erreur dans le tableau touche tout le monde à la fois. D'où la suspension au premier écart de nombre ou de forme.
- **Si refusé** : la spec 045 reste en `draft`, rien d'autre ne change.
