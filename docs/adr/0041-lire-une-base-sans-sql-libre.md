# ADR-0041 : lire une base de l'organisation par des choix, avec un rôle en lecture seule

- **Statut** : accepté (2026-12-31, spec 052)

## Contexte

Le prompt 02 demande des outils limités pour PostgreSQL et Supabase : vues permises, échantillon, agrégats, rôle en lecture seule, règles par ligne respectées, aucune console SQL.

## Décision

1. **Trois opérations** : lister les tables ouvertes, lire un aperçu, prendre des lignes ou un résumé. Ce sont des fonctions de Forge à entrées typées. Une même fonction écrit toute requête : noms pris dans la liste ouverte, valeurs en paramètres.
2. **La personne choisit, pas un modèle.** Le résultat devient un fichier joint (ADR-0037), calculé et cité comme un autre (ADR-0038).
3. **Supabase est un Postgres** : même chemin, avec un rôle dédié. Aucune clé d'API.
4. **Le rôle est vérifié à chaque connexion**, et la lecture se fait dans une transaction `READ ONLY`. Forge ne se fie ni à l'un ni à l'autre seul.
5. **L'identité est transmise** par des réglages de la transaction : `forge.user_email`, et `request.jwt.claims` pour les règles écrites avec `auth.jwt()`.
6. **Deux listes d'adresses de l'exploitant**, publiques et privées. Le nom est résolu une fois, l'adresse vérifiée est celle qui est appelée, le certificat est vérifié sur le nom.

## Alternatives écartées

- Donner ces opérations à un modèle : une donnée lue pourrait lui dicter la lecture suivante, dans une discussion qui contient des documents privés.
- Un serveur MCP interne pour ces trois opérations : aucun client n'en a besoin aujourd'hui. Leurs entrées typées permettent de l'ajouter en 054.
- L'API de données de Supabase : elle exige l'identité Supabase de la personne, que Forge n'a pas.
- Un fichier CSV : « 1.250 » y est ambigu. Un fichier Excel garde de vrais nombres et de vraies dates.

## Conséquences

L'administrateur prépare un rôle ; [le guide](../bases-de-donnees.md) donne le SQL. `auth.uid()` reste vide : une règle qui en dépend ne montre rien. Une vue sans `security_invoker` applique les droits de son propriétaire ; l'écran le signale.
