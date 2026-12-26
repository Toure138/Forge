# ADR-0019 — Lecture de Gmail : une autorisation en lecture seule, par personne, pour le bloc Chercher

**Statut** : accepté le 26 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 26 décembre 2026  
**Spec** : [023](../../specs/023-lire-ses-courriels/spec.md)  
**Amende** : [ADR-0013](0013-workflows-assembles-par-blocs.md) (point 2, bloc Chercher). Répond au sixième amendement de l'[ADR-0002](0002-architecture-rag-multi-organisations.md), qui exige un ADR avant toute nouvelle autorisation Google.

## Contexte

La 023 permet à un workflow de chercher dans les courriels Gmail de la personne qui le lance, de lui montrer la liste, puis de lire les seuls courriels qu'elle garde. C'est la première fois que Forge lit une boîte de courriels : des données de tiers, écrites par n'importe qui, donc la source d'injection la plus facile à atteindre.

Faits vérifiés en ligne le 26 décembre 2026 :

- **G1.** `https://www.googleapis.com/auth/gmail.readonly` est une permission **« restreinte »**. Une application ouverte au-delà de ses testeurs exige la vérification de Google **et** une évaluation de sécurité par un tiers (CASA, niveau 2 ou 3, plusieurs semaines, à renouveler chaque année).
- **G2.** En mode « Testing », 100 utilisateurs au plus, l'avertissement « application non vérifiée », et des autorisations (jetons de rafraîchissement) qui expirent **7 jours** après le consentement, comme pour la 006 (ADR-0007, G1 et G2).
- **G3.** `gmail.metadata` (en-têtes seuls) est aussi « restreinte » et ne permet pas de lire le texte. D'après la référence de l'API, elle refuse aussi le paramètre de recherche `q` : à confirmer par l'essai réel (AC-19), sans effet sur la décision.
- **G4.** Activer l'API Gmail et déclarer la permission dans le projet Google sont des actions de l'utilisateur dans la console Google, jamais de l'agent (CLAUDE.md, « Google »).

## Décision

1. **Permission `gmail.readonly`**, et elle seule : la plus étroite qui permette de chercher par mots et de lire le texte. Aucune permission de modification, d'envoi ni de brouillon n'est jamais demandée.
2. **Une autorisation à part**, dans une table à part (`gmail_connections`, personnelle, RLS forcé sur la personne, rien pour `forge_worker`), comme l'autorisation d'envoi de la 022 (ADR-0018, point 2). Connexion Drive, autorisation d'envoi et lecture des courriels sont indépendantes : retirer l'une ne retire pas les autres, aucune ne s'élargit.
3. **Même client OAuth et même adresse de retour** que la 006 et la 022 : la demande en cours porte le but `mail`, le retour est aiguillé selon lui (`?mail=…`). Le jeton chiffré porte ce but : un chiffré d'une autre autorisation ne s'ouvre pas ici. Le service de la 022 est rendu générique par son but plutôt que copié.
4. **Seul `app/drive/` parle à Google**, Gmail compris (`app/drive/gmail.py`), par le transport limité aux hôtes de Google, qui gagne `gmail.googleapis.com`. Trois appels seulement : `users.messages.list` (avec `q`), `users.messages.get` en `format=metadata` pour la liste, en `format=full` pour la lecture. Jamais `modify`, `trash`, `send`, `drafts`, `threads`, `attachments`, `batchModify`, `watch` ni `history`.
5. **Forge écrit seul la requête de recherche** : la période (`after:`), l'exclusion des brouillons, et les mots du créateur et des réponses réduits à des mots (lettres et chiffres), en minuscules et entre guillemets. Aucun texte d'une personne ou d'un modèle ne devient une commande de Gmail.
6. **Le texte d'un courriel est fait par Forge, sans rien charger** : partie texte, sinon HTML réduit à son texte par l'analyseur de la bibliothèque standard ; pièces jointes, images et liens jamais demandés ; 60 000 caractères au plus, en-têtes compris, découpés en passages délimités comme ceux d'un document.
7. **Rien du contenu n'est gardé.** Pendant une attente, l'identifiant Gmail de chaque courriel de la liste n'est gardé que **chiffré** (Fernet, clé dérivée par HKDF de `DRIVE_TOKEN_ENCRYPTION_KEY`, libellé propre), lié à la personne et à l'exécution ; il en va de même pour la référence d'une source. Le navigateur ne reçoit qu'un identifiant opaque, propre à l'exécution.
8. **Le bloc Chercher gagne une source** (amendement de l'ADR-0013, point 2) : « dans des bases » ou « dans mes courriels », jamais les deux. Toujours cinq blocs. Un workflow qui cherche dans les courriels exige Faire valider puis Lire juste après Chercher.
9. **Le réglage de l'organisation décide** : « coupée » (par défaut), « permise » (règles d'une base standard) ou « permise, avec les modèles du confidentiel » (règles d'une base confidentielle, D11). Il est relu avant chaque appel au modèle.

## Options écartées

| Option | Raison |
|---|---|
| `gmail.metadata` | Aussi restreinte, ne lit pas le texte et ne cherche pas par mots (G3) |
| `gmail.modify` ou plus | Permettrait d'écrire, de déplacer ou de marquer comme lu : contraire à FR-16 |
| Élargir la connexion Drive ou l'autorisation d'envoi | Chacune s'élargirait ; une seule à retirer pour tout perdre (Q4) |
| Un outil de l'assistant qui lit les courriels | L'assistant déciderait seul quoi lire, sans liste validée ni coût maximal (Q2) |
| Bibliothèque HTML (BeautifulSoup, html2text) | Une dépendance pour extraire du texte ; l'analyseur standard suffit et ne charge rien |
| Garder les identifiants Gmail en clair pendant l'attente | Une copie de la base suffirait à savoir quels courriels ont été lus (FR-28) |
| Lien « ouvrir dans Gmail » | Adresse construite par Forge et non vérifiée (Q11) |

## Conséquences

- **Plus facile** : aucune nouvelle bibliothèque ; tout se prouve avec un faux Gmail ; la lecture, la rédaction et la vérification des sources de la 018 sont reprises telles quelles, derrière un accès aux courriels qui a la même forme que l'accès aux documents.
- **Plus difficile** : pendant le pilote, chaque personne renouvelle son autorisation chaque semaine (G2) ; trois fonctions `SECURITY DEFINER` de fin d'exécution sont recréées pour porter la source et les nombres de courriels ; `workflow_runs` accepte une exécution sans base.
- **À surveiller** :
  - la vérification de Google et l'évaluation CASA (G1) avant toute ouverture hors du pilote, avec le déploiement (010) ;
  - les règles d'« usage limité » des données Gmail : envoyer le texte au fournisseur du modèle choisi, pour la seule tâche demandée, sans entraînement, est à confirmer pour chaque fournisseur avant toute ouverture (H4 de la spec) ;
  - les faits non vérifiés par un essai réel (ordre de `messages.list`, `after:` en secondes, lecture sans changement de l'état « lu ») : chacun est vérifié par l'essai AC-19, avec l'accord de l'utilisateur ;
  - l'Agenda (029) reprendra ce modèle : une autorisation à part, un réglage d'organisation, une liste validée.
