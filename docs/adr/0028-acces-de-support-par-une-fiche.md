# ADR-0028 — Accès de support : une fiche fermée, lue par un rôle qui ne voit que l'organisation qui a accepté

**Statut** : accepté le 29 décembre 2026, par l'accord donné d'avance par l'utilisateur  
**Date** : 29 décembre 2026  
**Spec** : [031](../../specs/031-acces-de-support/spec.md)  
**Amende** : [ADR-0003](0003-persistance-et-contexte-de-securite.md) (liste fermée des fonctions `SECURITY DEFINER` : quatre de plus ; un neuvième rôle). Complète la spec 001 (FR-36), qui interdit tout contournement de l'isolation.

## Contexte

L'opérateur doit voir l'état technique d'une organisation dont il n'est pas membre, avec l'accord d'un Propriétaire. Aujourd'hui, toute lecture passe par `forge_app`, dont les politiques montrent **toutes** les lignes de l'organisation active. Poser Acme comme organisation active pour l'opérateur lui ouvrirait donc tout son contenu à la première erreur de code.

## Décision

1. **Un rôle `forge_support`** (`NOLOGIN`, sans `BYPASSRLS`) possède les fonctions de support. Il n'a le droit de lire que les colonnes de la fiche : ni nom de base, de document ou de dossier, ni conversation. La base refuse le reste, même si la fonction se trompe.
2. **Ses politiques** ne montrent que les organisations où la personne courante a un accès **ouvert** : `organization_id IN (demandes ouvertes de app.user_id)`. La fonction vérifie en plus la date, la suspension et l'appartenance.
3. **`forge_app` ne pose jamais l'organisation** pour un opérateur. Il appelle une fonction, qui vérifie, **inscrit la consultation au journal, puis** rend la partie demandée. Une consultation sans trace est impossible.
4. **Les opérateurs sont un réglage** (`SUPPORT_OPERATORS`), relu par le serveur à chaque requête. La base ne le connaît pas : elle vérifie l'accord, le serveur vérifie la personne.
5. **Une demande faite avec un code inconnu est gardée sans organisation.** Ainsi la réponse **et** la liste de l'opérateur sont les mêmes, et la limite de dix demandes par heure se compte au même endroit.

## Options écartées

| Option | Raison |
|---|---|
| Poser l'organisation dans `forge_app` et filtrer dans les routes | Une seule barrière, et tout le contenu derrière |
| Un rôle « support » dans l'organisation (adhésion temporaire) | Apparaîtrait parmi les membres et recevrait les droits de toute route future |
| Une vue matérialisée de la fiche | Copierait des données de clients hors de leur organisation, à effacer séparément |
| Lire la fiche avec le worker | Il voit déjà les documents ; l'accord n'y serait pas vérifié à chaque lecture |

## Conséquences

- **Plus facile** : prouver ce que l'opérateur peut voir ; ce sont les droits de colonnes de `forge_support`.
- **Plus difficile** : un neuvième rôle, à créer avant la migration 0027, en production aussi. Ajouter une information à la fiche demande un `GRANT`, la fonction, le schéma et la spec.
- **À surveiller** : `audit_events.details` est du JSON ; les droits de colonnes ne le découpent pas. La fonction n'en sort que le modèle et la raison, et seulement s'ils ont la forme d'un code.
- **Limite connue** : la personne qui administre les machines peut toujours lire la base. À traiter avec le déploiement.
