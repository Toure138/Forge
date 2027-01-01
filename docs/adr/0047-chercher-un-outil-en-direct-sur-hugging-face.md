# ADR-0047 : chercher un outil en direct sur Hugging Face

- **Statut** : accepté (2027-01-01, spec 062, demande de l'utilisateur)
- **Complète** : [ADR-0043](0043-registre-mcp-copie-locale.md)

## Contexte

L'ADR-0043 écarte la recherche en direct dans le registre : les mots tapés partiraient dehors. La norme « Agentic Resource Discovery » n'existe qu'en direct : la recherche par le sens se fait chez celui qui tient le service, et aucune copie n'est prévue.

## Décision

1. **Un seul service, écrit dans le code** : Hugging Face Discover. Ni adresse à saisir, ni passage d'un service à un autre (`federation` : `none`).
2. **Un geste de l'administrateur** : rien ne part à l'ouverture, le bouton et le champ nomment Hugging Face, et seuls les mots partent. L'exploitant peut couper (`MCP_DISCOVERY_ENABLED`).
3. **Une trouvaille n'ouvre rien** : les mêmes accords que pour le registre, et un hôte à permettre par outil.
4. **Le score n'est pas montré** : il dit la ressemblance des mots, pas la confiance.
5. **Rien n'est gardé** : ni les mots, ni les résultats.

## Écarté

- **Permettre tout `*.hf.space`** : n'importe qui y publie.
- **Laisser un agent chercher et brancher un outil** : un texte trouvé déciderait d'une sortie de données.
- **Télécharger les « skills »** : ce sont des consignes écrites par des inconnus.

## Conséquences

- Un outil peut s'arrêter ou changer de propriétaire chez Hugging Face : l'essai de la 054 le dira.
- La norme est jeune. Si la réponse change de forme, la recherche dit qu'elle n'est pas disponible.
