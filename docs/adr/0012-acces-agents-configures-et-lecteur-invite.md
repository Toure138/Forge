# ADR-0012 — Accès aux agents configurés et Lecteur invité

**Statut** : accepté par l'utilisateur le 22 décembre 2026  
**Date** : 22 décembre 2026  
**Spec** : [009](../../specs/009-agents-configures/spec.md)

## Contexte

L'[ADR-0002](0002-architecture-rag-multi-organisations.md) (D3, D12) permet de partager un agent sans partager ses bases. La 009 ouvre ces agents aux Invités et leur permet d'être Lecteurs d'une base, avec un accès réduit : les réponses et les passages cités, sans original, liste, recherche directe ni Drive (décision Q5).

Il faut donc séparer deux choses que le rôle Lecteur réunissait : pouvoir être lu par la recherche d'un agent, et pouvoir parcourir la base.

## Décision

1. **La permission d'organisation borne le rôle de base.** Un Invité a le rôle `reader` ordinaire. Les routes de bases exigent `knowledge_bases:use`, qu'il n'a pas. Il ne lit une base qu'à travers un agent et ses citations, avec `configured_agents:use`.
2. **Les droits sur un agent viennent d'une seule fonction** d'`app/core/authz.py`, à partir des permissions, de la propriété et des partages. Partager un agent n'écrit jamais dans les membres d'une base.
3. **Drive exige `drive:connect` dans l'organisation active** pour toute lecture, et plus seulement une connexion utilisable. Une personne peut être Invitée ici et avoir connecté son Drive ailleurs.
4. **Les instructions d'un agent sont une donnée non fiable.** Elles sont échappées dans une zone délimitée du message utilisateur, après les règles du type, jamais dans le message système. Seule la rédaction de la réponse les reçoit.

## Options écartées

| Option | Raison |
|---|---|
| Un quatrième rôle de base, « Lecteur réduit » | Nouvelle valeur en base et dans chaque matrice, pour une limite qui dépend du statut dans l'organisation |
| Donner `knowledge_bases:use` aux Invités et filtrer route par route | Un oubli sur une route ouvrirait la base |
| Déduire de l'agent un droit sur ses bases | Contraire à D3 : l'agent deviendrait une identité |
| Instructions dans le message système | Un texte d'utilisateur y aurait la même autorité que les règles de sécurité |

## Conséquences

- Une nouvelle route de base est fermée aux Invités par défaut. Un test parcourt toutes les routes déclarées pour le vérifier.
- L'ouverture d'une citation passe de `agents:use` à `configured_agents:use`, que tous les rôles possèdent. L'appartenance de la conversation reste contrôlée.
- Les règles FR-6 et FR-65 de la spec 004 sont modifiées : un Invité peut être Lecteur d'une base, et rien de plus.
- Donner plus tard un accès complet à un Invité demandera de changer son rôle dans l'organisation, pas dans la base.

## Amendement du 2026-12-24 — accepté par l'utilisateur

Demandé par la [spec 018](../../specs/018-premiers-workflows/spec.md) (FR-3, FR-4, FR-31).

Le point 4 dit que seule la rédaction de la réponse reçoit les instructions. Dans un **workflow**, l'étape Lire et chaque étape Rédiger reçoivent les consignes de l'utilisateur, le nom de l'étape et les réponses données au lancement.

La règle de sécurité ne change pas : ces textes restent une donnée non fiable, échappée dans une zone délimitée du message utilisateur, jamais dans le message système. Ils ne changent ni les étapes, ni les bases, ni les droits, ni le modèle, ni les limites, ni une validation, ni la vérification des sources. Chercher n'appelle aucun modèle et ne reçoit pas ces consignes, seulement un texte à chercher.

Rien ne change pour les agents configurés de la 009.

## Amendement du 2026-12-29 (ADR-0024, spec 015)

Une modification ne s'applique plus en l'enregistrant : elle va dans un brouillon, que seul le propriétaire lit, puis il la publie. Seul le partage agit encore aussitôt. Les règles d'accès ne changent pas.
