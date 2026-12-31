# ADR-0037 — Lire un fichier joint tout de suite, sans l'indexer

- **Statut** : accepté le 31 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)
- **Date** : 2026-12-31
- **Spec** : [047](../../specs/047-lire-un-fichier-tout-de-suite/spec.md)
- **Amende** : [ADR-0022](0022-fichiers-joints-documents-de-conversation.md), points 1 à 4 (la chaîne de lecture d'un fichier joint) ; [ADR-0003](0003-persistance-et-contexte-de-securite.md) (liste fermée des fonctions `SECURITY DEFINER` : une de plus) ; [ADR-0005](0005-ingestion-stockage-et-conversations.md), décision 2 (l'API lance un enfant de lecture)

## Contexte

Un fichier joint suit la chaîne des documents des bases : file d'attente, worker, Docling, vecteurs. La personne attend, et rien ne marche si le worker ou le service d'embeddings est arrêté. Sa question est vectorisée elle aussi, même sans aucune base.

## Décision

1. **Deux lectures, choisies à la réception.** `documents.reading` vaut `immediate` ou `indexed`. Une lecture immédiate est faite par l'API, pendant la requête du dépôt. Elle n'écrit ni travail dans `ingestion_jobs`, ni vecteur.
2. **Même table, mêmes droits.** Le fichier reste une ligne de `documents`, ses extraits des lignes de `chunks` rattachées à la conversation : isolation par personne, citations, plafonds et suppression en cascade ne changent pas. Un extrait immédiat a `embedding` et `embedding_model` à `NULL` ; une contrainte l'interdit à tout passage d'une base.
3. **Un lecteur léger, dans le même enfant isolé.** `ingestion/light_reader.py` lit le texte des PDF, Word, PowerPoint, Excel, CSV, HTML et texte avec des bibliothèques déjà présentes, sans modèle. Il tourne dans `ReaderProcess` : sans réseau, avec les contrôles d'archive et un temps maximum. Aucune macro ni formule n'est exécutée.
4. **Ce qui est donné au modèle** : tout le fichier s'il tient dans la place prévue ; sinon les extraits qui ont les mots de la question, puis le début. Forge dit alors la part lue.
5. **Une échéance dans la base.** `documents.expires_at` : passé ce moment, la politique RLS de `forge_app` ne montre plus la ligne, quelle que soit la requête. `app_expire_attachments` efface ensuite ; elle appartient à `forge_expiry`, s'appelle depuis le worker et avant un dépôt, et ne rend qu'un nombre.
6. **`forge_app` écrit des extraits, mais seulement ceux-là** : une politique restrictive n'accepte que les siens, dans une conversation, sans vecteur.
7. **Garder est un autre geste** : la copie dans une base que la personne peut modifier suit le dépôt ordinaire, avec ses droits et son indexation.

## Options écartées

| Option | Raison |
|---|---|
| Relire l'original à chaque question, sans garder d'extrait | Une citation ne pourrait plus s'ouvrir ; chaque question paierait la lecture |
| Une table à part | Deux chemins de droits, de citations et de suppression à garder d'accord |
| Garder le worker, en priorité haute | L'attente et la dépendance restent ; le fichier passe toujours par la file |
| Envoyer le fichier entier au fournisseur du modèle | Contraire à la règle des modèles permis pour le confidentiel, et sans adresse vérifiable |

## Conséquences

- **Plus facile** : joindre un fichier ne demande ni worker, ni service d'embeddings, ni Docling.
- **Plus difficile** : `Passage.embedding_model` peut être vide ; une lecture par le sens ne voit pas ces extraits.
- **À surveiller** : une image et un PDF scanné n'ont pas de texte. Ils passent encore par la lecture longue, dite comme telle, jusqu'à la spec 048.
