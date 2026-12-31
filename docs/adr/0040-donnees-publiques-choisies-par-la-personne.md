# ADR-0040 : des données publiques choisies par la personne, prises en entier

- **Statut** : accepté (2026-12-31, spec 051)

## Contexte

Le prompt 02 demande une source publique, à commencer par le serveur MCP de data.gouv.fr. La 024 donne déjà les outils d'un serveur MCP à un modèle, dans une discussion d'assistant sans document privé.

## Décision

1. **La personne cherche, pas un modèle.** Forge appelle quatre outils du serveur, avec les mots qu'elle a tapés ou un identifiant déjà reçu.
2. **Le fichier est pris en entier** sur le serveur de fichiers de data.gouv.fr, puis suit le chemin d'un fichier joint (ADR-0037). Le calcul (ADR-0038) porte donc sur toutes les lignes.
3. **Deux hôtes écrits dans le code**, hors de `MCP_ALLOWED_HOSTS`. Un fichier hébergé ailleurs n'est pas pris : Forge en donne le lien.
4. **La provenance est relue par Forge**, jamais reçue de l'interface, et gardée avec le fichier.

## Alternatives écartées

- Donner ces outils à l'agent `rag` : il lit des documents privés et n'a aucun outil (constitution, XII).
- Lire un extrait avec `query_resource_data` : 200 lignes au plus par page ; un total serait faux sans que cela se voie.
- L'API JSON de data.gouv.fr : plus facile à lire, mais le prompt demande le serveur MCP, et le client existe.

## Conséquences

Le serveur rend du texte, dont la forme peut changer. Un texte imprévu donne « Ne répond pas », jamais une donnée fausse. Le territoire, la période et l'unité ne sont pas donnés.
