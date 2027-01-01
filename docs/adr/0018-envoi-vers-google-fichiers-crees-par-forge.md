# ADR-0018 — Envoi vers Google : une autorisation limitée aux fichiers créés par Forge

**Statut** : accepté le 26 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 26 décembre 2026  
**Spec** : [022](../../specs/022-envoyer-vers-google/spec.md)

> Modifié par l'[ADR-0045](0045-un-tableur-google-cree-par-drive.md) : un Google Sheets se crée aussi par Drive, sans l'API Sheets.

## Contexte

L'ADR-0002 (sixième amendement) exige un ADR avant toute nouvelle autorisation Google. La 022 est la première écriture de Forge hors de lui-même : créer un Google Doc ou un Google Sheet à partir du résultat d'un workflow, avec l'accord de la personne à chaque envoi.

La connexion Drive de la 006 est en lecture seule (`drive.readonly`) et sert à la recherche. Le résultat d'un workflow n'est pas conservé par Forge (018, H9).

## Décision

1. **Permission `drive.file`** : Forge ne voit et ne modifie que les fichiers qu'il a créés. Il ne peut ni lire ni abîmer un autre fichier de la personne. C'est la moins sensible des permissions Google qui permettent d'écrire.
2. **Une autorisation à part**, dans une table à part (`drive_export_connections`), jamais mélangée avec la connexion de la 006 : retirer l'une ne retire pas l'autre, et aucune ne s'élargit.
3. **Même client OAuth et même adresse de retour** que la 006 : la demande en cours porte son but (`purpose`), et le retour de Google est aiguillé selon lui. Aucune action n'est donc nécessaire dans la console Google.
4. **La fenêtre de Google s'ouvre à part** (fenêtre surgissante) : la page du résultat, qui n'est pas conservé, reste ouverte.
5. **Le résultat revient du navigateur, scellé par Forge** : à la fin d'une exécution, Forge signe le résultat (HMAC-SHA256, clé dérivée de `DRIVE_TOKEN_ENCRYPTION_KEY` avec un libellé propre), lié à l'exécution, à la personne et à l'organisation. Un résultat modifié, ou venu d'une autre exécution, est refusé. Rien de plus n'est conservé.
6. **Deux API seulement** : l'envoi d'un fichier HTML écrit par Forge, converti en Doc par Drive (`files.create`), et la création d'un Sheet avec ses valeurs (`spreadsheets.create`). Aucune lecture, mise à jour, suppression ni partage.

## Options écartées

| Option | Raison |
|---|---|
| Élargir la connexion Drive à `drive` (lecture et écriture) | Forge pourrait modifier ou supprimer tous les fichiers de la personne ; permission « restreinte » chez Google |
| `documents` et `spreadsheets` | Donnent accès à tous les Docs et Sheets de la personne |
| Conserver les résultats pour les envoyer plus tard | Contraire à la 018 (FR-34, H9) |
| Accepter le texte envoyé par le navigateur sans sceau | Un résultat confidentiel pourrait être présenté comme venant d'une autre exécution |
| Une nouvelle adresse de retour OAuth | Demande une action dans la console Google |

## Conséquences

- `GOOGLE_HOSTS` gagne `sheets.googleapis.com`.
- Une table `drive_export_connections` (par personne, comme `drive_connections`), une table `result_exports` (par organisation, RLS forcé, sans texte) et une colonne `organizations.result_export_enabled`.
- Le jour où la Discussion conservera ses réponses (014), le même envoi pourra les accepter sans nouvelle autorisation.
- **Risque à vérifier avec le vrai Google (revue I1, 2026-12-26)** : l'autorisation d'envoi et la connexion Drive viennent du même client OAuth. Forge demande deux accords séparés, sans `include_granted_scopes` (garde : `tests/services/test_drive_oauth.py::test_no_incremental_authorization`). Mais une révocation chez Google (`oauth2.googleapis.com/revoke`) peut retirer tout l'accord du client pour cette personne. Retirer l'une couperait alors aussi l'autre, ce qui contredit FR-19. Le refus à l'échange (`partial`, `wrong_account`) révoque aussi ce qui vient d'être reçu. Dans ce cas, la dégradation reste propre : au prochain usage, le renouvellement du jeton échoue, l'autre accord passe « à renouveler » (`reconnect_required`) et la personne est invitée à le redonner. Il n'y a ni page d'erreur ni échec silencieux (faux Google en révocation globale : `tests/api/test_drive_export_connection.py::test_a_global_revocation_asks_for_the_other_again`). L'essai réel `tests/live/test_result_export_live.py::test_removing_one_leaves_the_other_at_google` le tranche, avec l'accord de l'utilisateur. Si la révocation est globale, cet ADR est à rouvrir avant la mise en service, avec deux options : (a) un second client OAuth, qui demande une action dans la console Google et donc l'accord de l'utilisateur ; (b) ne pas révoquer chez Google quand l'autre accord existe, ce qui suppose de modifier FR-20.
