# ADR-0015 — Compteur de dépense de la plateforme

**Statut** : accepté par l'utilisateur le 23 décembre 2026  
**Date** : 23 décembre 2026  
**Spec** : [013](../../specs/013-quotas/spec.md)  
**Complète** : [ADR-0003](0003-persistance-et-contexte-de-securite.md), point 3 (liste fermée de fonctions `SECURITY DEFINER`)

## Contexte

L'exploitant fixe un plafond mensuel pour toute la plateforme (spec 013, FR-5, Q8). Avant chaque appel payant, il faut donc savoir si le total de **toutes** les organisations le permet.

Or l'API se connecte avec `forge_app`, à qui le RLS ne montre que l'organisation active. C'est voulu : une organisation ne doit rien apprendre d'une autre. Un total global lisible suffirait à trahir : dans une plateforme de deux organisations, il donne la dépense de l'autre par soustraction.

Le contrôle doit aussi être exact quand plusieurs demandes arrivent ensemble, sur plusieurs processus.

## Décision

1. **Une table globale `platform_spending`**, avec une ligne par mois et un montant. Elle ne contient ni organisation, ni personne.
2. **`forge_app` n'a aucun droit sur cette table.** Il peut seulement exécuter une fonction `SECURITY DEFINER`, `app_count_platform_spending(mois, variation, plafond)`. Elle ajoute la variation si le plafond le permet, et répond vrai ou faux. Elle ne rend jamais de montant.
3. **La fonction appartient à un nouveau rôle, `forge_spending`** : `NOLOGIN`, `NOBYPASSRLS`, avec `SELECT`, `INSERT` et `UPDATE` sur cette seule table. `search_path` figé, `EXECUTE` retiré à `PUBLIC`.
4. **La ligne du mois est le verrou unique des réservations.** Elle est prise au début d'une transaction courte, jamais pendant un appel au modèle.

## Options écartées

| Option | Pour | Contre |
|---|---|---|
| Table globale lisible par `forge_app` | Aucune fonction | N'importe quelle requête de l'API peut lire le total, donc déduire la dépense d'une autre organisation |
| Droits par colonne, sans `SELECT` | Aucune fonction | Un `UPDATE` conditionnel lit la colonne : Postgres exige alors `SELECT` |
| Fonction qui additionne les dépenses de toutes les organisations | Aucun compteur en plus | Son propriétaire doit lire les données de toutes les organisations ; il faut quand même un verrou global |
| Politique RLS qui montre toutes les lignes pour ce calcul | Peu de code | Ouvre une brèche dans l'isolation des organisations |
| Fonction possédée par `forge_dispatcher` | Aucun nouveau rôle | Donnerait un point commun à l'API et au rôle du worker, dont les droits sont fixés par un test |
| Fonction possédée par `forge_owner` | Aucun nouveau rôle | Une erreur dans la fonction agirait avec les droits du propriétaire de toutes les tables |
| Redis ou un autre service | Rapide | Un service de plus, et deux vérités à garder d'accord avec Postgres |

## Conséquences

- La liste blanche des fonctions `SECURITY DEFINER` passe de six à sept. Pour la première fois, l'une d'elles **écrit** pour le compte de l'API ; elle n'écrit qu'un nombre.
- Le rôle est créé par le script déjà rejoué par `dev.ps1` et `check.ps1`. En production, il devra être créé avant la migration `0012`.
- Les réservations de toute la plateforme passent une par une : environ 18 ms chacune, 190 ms quand dix arrivent ensemble (médianes mesurées le 2026-12-24 sur un poste chargé ; à mesurer de nouveau en production). Si ce point devient lent, on pourra réserver par tranches ; ce n'est pas nécessaire pour un plafond de 200 $ par mois.
- Le plafond est donné par l'API à chaque appel, car il vient de la configuration. Un attaquant capable d'exécuter du SQL libre avec `forge_app` pourrait donc le contourner, ou deviner le total par essais. Ce cas est hors du modèle de menace de l'ADR-0003 : il pourrait déjà choisir l'organisation active.
- Un refus dû à la plateforme apprend que son total est épuisé, sans montant. L'utilisateur l'a accepté (Q8).
