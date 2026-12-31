# ADR-0039 : un assistant créé en discutant, qui peut n'avoir aucune base

- **Statut** : accepté (2026-12-31, spec 049)
- **Complète** : [ADR-0012](0012-acces-agents-configures-et-lecteur-invite.md), [ADR-0024](0024-version-publiee-et-essai.md), [ADR-0037](0037-lire-un-fichier-joint-sans-l-indexer.md)

## Contexte

Un agent configuré exigeait une base de connaissances et un formulaire. Une personne sans base ne pouvait rien créer.

## Décision

- Un modèle choisit la question suivante ou propose la fiche, par deux **formulaires fermés que Forge lit** : il n'écrit rien en base, ne nomme aucune base et ne donne aucun droit.
- Le guidage est une ligne personnelle (`agent_guides`), une par personne et par organisation, effacée après 30 jours. Elle garde aussi l'agent créé : c'est ce qui empêche un doublon.
- La création passe par `configured_agents.create`, avec les droits relus. Il n'y a pas de second chemin.
- Un agent peut n'avoir **aucune base** : il travaille sur les fichiers joints à sa discussion, et les demande.
- L'essai donne les consignes de la fiche à une question ordinaire de la discussion. Aucun agent provisoire n'existe.

## Conséquences

- Un agent dont toutes les bases ont été supprimées demande maintenant un fichier, au lieu de refuser.
- Un appel de modèle par réponse au guidage, compté dans les limites habituelles.

## Écarté

- Un arbre de questions fixe : il redemande ce qui est déjà dit.
- Garder le guidage dans la mémoire du navigateur : perdu en changeant d'appareil.
