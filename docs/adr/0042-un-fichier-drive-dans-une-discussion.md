# ADR-0042 : un fichier Drive pris dans une discussion garde les droits Drive

- **Statut** : accepté (2026-12-31, spec 053)

## Contexte

La 053 laisse une personne prendre un fichier de son Drive dans une discussion, sans index. Forge en garde une copie pendant 7 jours au plus, comme de tout fichier joint. La constitution (XI) veut, pour un document venu de Drive, les droits Drive de la personne qui lit.

## Décision

1. **Les droits Drive sont redemandés à chaque lecture** de la copie : question, source, calcul, téléchargement. La réponse de Drive sert 5 minutes, comme en 006.
2. **Un non de Drive retire la copie.** Un doute n'efface rien et ne lit rien.
3. **Relire remplace.** Une nouvelle version prend la place de l'ancienne dans la même transaction.
4. **La copie ne va pas dans une base** : elle y perdrait les droits Drive.

## Alternatives écartées

- Traiter la copie comme un fichier téléchargé par la personne : plus simple, et la discussion marcherait sans connexion à Drive ; mais un partage retiré resterait lisible 7 jours.
- Ne garder aucune copie et relire Drive à chaque question : la réponse changerait sans que cela se voie, et chaque question attendrait un téléchargement.
- Le sélecteur de Google (`drive.file`) : code de Google dans la page et clé à créer dans la console.

## Conséquences

En mode test, la connexion à Drive se renouvelle chaque semaine (ADR-0007) : jusque-là, une question sur ce fichier est refusée avec « Reconnectez Google Drive ». Le reste de la discussion reprend si la personne retire le fichier.
