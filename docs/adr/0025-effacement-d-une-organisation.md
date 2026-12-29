# ADR-0025 — Effacer une organisation : un rôle qui ne voit que les condamnées, par lots, journal d'audit compris

**Statut** : accepté le 29 décembre 2026, par l'accord donné d'avance par l'utilisateur  
**Date** : 29 décembre 2026  
**Spec** : [030](../../specs/030-suppression-d-une-organisation/spec.md)  
**Amende** : [ADR-0003](0003-persistance-et-contexte-de-securite.md), point 3 et « Conséquences » (liste fermée des fonctions `SECURITY DEFINER` : trois de plus ; un rôle de plus). Remplace, pour ce seul cas, la règle de la spec 001 (FR-40) : « le journal d'audit n'est pas supprimable par l'application ».

## Contexte

Un Propriétaire peut supprimer son organisation (ADR-0002, D3). La 030 le fait en deux temps : suspension immédiate, puis effacement 14 jours plus tard. L'effacement est la première opération de Forge qui détruit toutes les données d'un client, sans personne derrière l'écran.

Relevé le 29 décembre 2026 sur `forge_test` (migration 0024) :

- `forge_app` ne peut supprimer ni `organizations`, ni `audit_events`, ni `workflow_runs`, ni les dépenses. Les conversations d'autrui lui sont cachées par le RLS. `forge_worker` ne voit qu'une partie des tables.
- Presque toutes les tables d'organisation remontent à `organizations` par des clés étrangères, la plupart sans cascade. Exception : une ligne de `workflow_runs` détachée d'un workflow supprimé.
- Une action en cascade s'exécute avec les droits du propriétaire de la table et sans le RLS forcé (ADR-0021, C2).

## Décision

1. **Un rôle `forge_eraser`** (`NOLOGIN`, sans `BYPASSRLS`) possède les fonctions d'effacement. Ses politiques ne lui montrent que les lignes des organisations dont l'effacement a **commencé** ; il ne lit que des clés, jamais un contenu.
2. **Les fonctions choisissent elles-mêmes l'organisation**, d'après la date enregistrée et l'heure reçue. Aucun appelant ne peut leur dire laquelle effacer. Seul `forge_worker` les exécute.
3. **Par lots**, une transaction chacun. L'état est dans la base (`deletion_started_at`) : une panne reprend, et une organisation entamée ne peut plus être rétablie.
4. **La ligne `organizations` part en dernier**, après les fichiers. Les clés étrangères **sans cascade** vers elle sont la preuve qu'il ne reste rien. On ne les transforme donc pas en cascades. Les exécutions détachées, que rien ne retient, sont contrôlées à part.
5. **Le journal d'audit est effacé avec le reste.** `forge_app` garde l'interdiction de le supprimer ; seul `forge_eraser` le peut.
6. **Une trace de quatre champs** (`erased_organizations`) reste 365 jours : identifiant, auteur, date de la décision, date de fin. Ni l'API ni le worker ne peuvent la lire.
7. **La suspension est refusée par le serveur**, dans `authz.require`, et non par le RLS : elle ne sépare pas deux organisations, et le règlement des dépenses doit encore s'écrire.

## Options écartées

| Option | Raison |
|---|---|
| `ON DELETE CASCADE` partout, puis supprimer la ligne `organizations` | Une seule transaction énorme, des verrous longs, et plus aucune preuve : une table oubliée partirait ou resterait en silence |
| Donner ces droits à `forge_expiry` | Il traverse déjà toutes les organisations pour ses propres tâches ; lui donner tous les `DELETE` ferait d'une petite erreur une perte générale |
| Donner ces droits à `forge_worker` ou à `forge_app` | Une faille dans la lecture d'un document, ou dans une route, pourrait effacer un client |
| Suspendre par une politique RLS restrictive sur chaque table | Bloquerait aussi le règlement des dépenses et le départ ; environ 40 politiques à tenir |
| Garder le journal d'audit un an | Il décrit l'activité de personnes ; contraire à « tout effacer » (spec, Q4) |
| Suppression logique définitive | Le contenu resterait en base (ADR-0002, D15) |

## Conséquences

- **Plus facile** : prouver l'effacement ; ajouter une table d'organisation, que le test et la clé étrangère obligent à prendre en compte.
- **Plus difficile** : un huitième rôle Postgres, à créer avant la migration 0026, en production aussi (`20-knowledge-bases.sql`). `forge_app` n'a plus `UPDATE` sur toute la table `organizations` : une future colonne modifiable demande son `GRANT`.
- **À surveiller** : la durée d'un lot avec de gros documents ; les futures sauvegardes, qui garderont une organisation effacée jusqu'à leur propre expiration (à régler avec le déploiement).
