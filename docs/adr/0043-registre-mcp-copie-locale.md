# ADR-0043 : garder une copie locale du registre MCP officiel

- **Statut** : accepté (2026-12-31, spec 054)
- **Complète** : [ADR-0020](0020-outils-de-serveurs-mcp-dans-l-assistant.md), sans rien ouvrir de plus

## Contexte

Le registre officiel publie les fiches de serveurs MCP par une API ouverte, en lecture seule. Il est en préversion, sans garantie de disponibilité, et demande à ceux qui le reprennent de garder leur copie et de ne le relire que rarement ([documentation](https://modelcontextprotocol.io/registry/registry-aggregators)). Ses fiches sont écrites par n'importe qui : une fiche n'est pas une preuve de confiance.

## Décision

1. **Une copie locale, commune à l'installation** : `registry_servers` et `registry_state`. Ce sont des données publiques, sans organisation. Le worker seul les écrit ; l'API les lit et peut seulement demander une mise à jour.
2. **Un seul paquet parle au registre** (`app/registry/`), à une adresse écrite dans le code, avec les protections de l'ADR-0020 : IP publique épinglée, aucune redirection, tailles et délais bornés.
3. **Tout ou rien** : les pages sont lues en entier, puis écrites dans une transaction. Le point de reprise n'avance qu'à ce moment. Ensuite, `updated_since`, avec une heure de recouvrement.
4. **Une fiche n'ouvre rien.** La liste des hôtes reste celle de l'exploitant. Le registre ne fait que préremplir un nom et une adresse, que le serveur contrôle de nouveau.
5. **L'état d'un serveur est calculé, pas enregistré** : à partir du dernier essai (`tested_at`, `test_outcome`), de la coupure et des hôtes permis. Rien ne peut donc rester « Connecté » par oubli.

## Écarté

- **Interroger le registre à chaque recherche** : les mots tapés partiraient dehors, et une panne viderait l'écran.
- **Permettre un hôte en un clic** : une fiche publiée par un inconnu suffirait à faire sortir des données.
- **Lancer les programmes des fiches** (npm, PyPI, images) : ce serait exécuter du code venu d'un catalogue.

## Conséquences

- Une table de plus, sans donnée personnelle : environ 82 000 lignes le 2026-12-31, sur 113 443 fiches.
- Le registre peut changer de format. Forge garde alors l'ancienne copie et dit que la mise à jour a échoué.
