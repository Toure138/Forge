# ADR-0032 — Lecture de l'agenda Google : une autorisation en lecture seule, limitée à ses propres agendas

**Statut** : accepté le 30 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 30 décembre 2026  
**Spec** : [029](../../specs/029-lire-son-agenda/spec.md)  
**Suit** : [ADR-0019](0019-lecture-gmail-en-lecture-seule.md), dont il reprend le modèle. **Amende** : [ADR-0013](0013-workflows-assembles-par-blocs.md) (point 2, bloc Chercher). Répond au sixième amendement de l'[ADR-0002](0002-architecture-rag-multi-organisations.md).

## Contexte

Un workflow doit pouvoir lire les événements de l'agenda principal de la personne qui le lance, après son accord sur la liste. Une invitation est écrite par n'importe qui : c'est une donnée, comme un courriel.

Faits lus dans la documentation de Google le 30 décembre 2026 :

- **G1.** `calendar.events.owned.readonly` : « See the events on Google calendars you own ». `events.list` et `events.get` l'acceptent. C'est la plus étroite qui lise un titre et une description ([permissions](https://developers.google.com/workspace/calendar/api/auth), [events.list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), [events.get](https://developers.google.com/workspace/calendar/api/v3/reference/events/get)).
- **G2.** Google cite la lecture des événements comme exemple de permission **« sensible »** ([vérification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)) : vérification de l'application avant une ouverture au public. La documentation ne donne pas la classe de cette permission précise : **la console la montre**, à confirmer par l'utilisateur. Une permission « restreinte », comme celle de Gmail, exigerait en plus une évaluation de sécurité.
- **G3.** Une page de résultats peut être incomplète, même vide : seul `nextPageToken` dit la fin. `timeMin` borne la **fin** d'un événement, `timeMax` son **début**, tous deux exclus.
- **G4.** `singleEvents=true` donne une ligne par date d'un événement répété ; c'est exigé pour trier par début.
- **G5.** La façon dont `q` combine plusieurs mots **n'est pas documentée**.
- **G6.** La description « peut contenir du HTML ».

## Décision

1. **Permission `calendar.events.owned.readonly`**, et elle seule. Elle ne lit pas les agendas partagés par d'autres : la limite de la spec (Q2) est ainsi tenue par Google aussi.
2. **Une autorisation à part**, table `calendar_connections`, but `calendar`, même client et même adresse de retour que les trois autres. Retirer l'une ne touche pas les autres.
3. **Deux appels seulement**, `events.list` et `events.get`, sur l'agenda `primary`, par `app/drive/calendar.py`. Jamais `insert`, `patch`, `delete`, `move`, `watch`, `freebusy`, `acl`, ni une adresse prise dans un événement.
4. **Forge cherche les mots lui-même**, dans le titre, le lieu, la description et les participants : tous les mots doivent y être, sans tenir compte des accents ni des majuscules. `q` n'est pas envoyé (G5) : le résultat se prouve, et les mots ne sortent pas.
5. **Le fuseau est celui de l'agenda**, lu chez Google avant de calculer la période.
6. **Un réglage d'organisation à part** de celui des courriels, coupé par défaut.
7. **Un événement change, un courriel non** : la référence gardée porte aussi l'empreinte de ses heures, et le numéro d'un passage dépend de son texte. Déplacé, l'événement est « non lu » ; réécrit, la source n'est « plus disponible ». Forge ne montre jamais un autre texte que celui qui a été cité.
8. **Le reste suit l'ADR-0019** : références chiffrées et liées à l'exécution, rien de gardé, Faire valider puis Lire obligatoires.

## Options écartées

| Option | Raison |
|---|---|
| `calendar.readonly`, `calendar.events.readonly` | Lisent aussi les agendas des autres |
| `calendar.events.freebusy` | Ne dit ni titre ni description |
| Élargir l'autorisation Gmail | Les deux seraient retirées ensemble, et chacune s'élargirait |
| Chercher avec `q` | Combinaison des mots non documentée |
| Un outil de l'assistant qui lit l'agenda | Pas de liste validée (ADR-0019) ; la 044 l'ouvrira aux Missions, avec sa règle |

## Conséquences

- **Plus facile** : aucune dépendance ; lecture, rédaction, sources et envoi de la 023 servent tels quels.
- **Plus difficile** : une quatrième autorisation à renouveler chaque semaine en mode « Testing ».
- **À faire par l'utilisateur** : activer l'API Google Calendar, déclarer la permission, regarder sa classe dans la console, faire l'essai réel.
