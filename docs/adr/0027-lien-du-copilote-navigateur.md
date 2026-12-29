# ADR-0027 — Le copilote du navigateur : un lien à part, limité à ses propres routes

- **Statut** : accepté le 29 décembre 2026 par l'utilisateur
- **Date** : 2026-12-29
- **Spec liée** : [specs/042-copilote-navigateur](../../specs/042-copilote-navigateur/spec.md)

## Contexte

Une extension de navigateur doit poser des questions à Forge au nom d'une personne. C'est une nouvelle porte d'entrée :

- aujourd'hui, une seule preuve d'identité existe : le cookie `forge_session`, avec un jeton CSRF. Il ouvre **toutes** les routes ;
- une extension vit hors des pages de Forge. Sa mémoire durable (`chrome.storage.local`) n'est pas décrite comme chiffrée ;
- elle lit des pages écrites par d'autres, donc hostiles par principe (constitution XII).

Il faut un droit plus étroit que la session, que la personne peut couper à distance, et qu'une page web ne peut ni obtenir ni utiliser.

Faits de Chrome relevés dans sa documentation le 29 décembre 2026 :

- une page web citée dans `externally_connectable` peut envoyer un message à une extension dont elle connaît l'identifiant ; l'inverse est impossible ;
- `activeTab` donne accès à un seul onglet, après un geste, et se perd quand la page change de site ou se ferme ;
- la clé publique (`key`) du manifeste fixe l'identifiant d'une extension non publiée.

## Décision

1. **Un jeton propre au copilote**, le *lien* : 32 octets aléatoires, dont Forge ne garde que l'empreinte SHA-256, comme pour une session. Il voyage dans `Authorization: Bearer`.
2. **Il n'ouvre que les routes du copilote.** Une dépendance nouvelle, `require_copilot`, est la seule à le lire. Toutes les autres routes ignorent cet en-tête et répondent 401. Les routes du copilote, elles, ignorent le cookie. Un test parcourt toutes les routes et tient la liste fermée.
3. **Il part toujours de Forge.** La personne connectée clique « Relier ce navigateur » ; la page de Forge demande à l'extension un défi, dont l'extension garde le secret ; la personne confirme ; Forge donne un code valable 2 minutes et une seule fois ; l'extension l'échange contre le jeton avec son secret (S256).
4. **Il est personnel, sans organisation.** L'organisation vient de `X-Organization-Id` et l'appartenance est relue à chaque demande, comme pour une session. Les droits ne sont jamais écrits dans le lien.
5. **Il se coupe** : par la personne, un par un, dès la demande suivante ; seul après 30 jours sans usage. Cinq liens au plus.
6. **L'extension demande le minimum** : `activeTab`, `scripting`, `sidePanel`, `storage`, et l'accès au seul site de Forge. Ni `tabs`, ni `cookies`, ni `history`, ni accès permanent aux sites. Tout élargissement, dont celui de la 043, demande un nouvel ADR.

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| **Lien dédié, commencé dans Forge** (retenu) | Droit étroit, coupable à distance ; aucune adresse ni code à recopier | Une table, une dépendance et un échange en deux temps |
| Réutiliser le cookie de session | Rien à écrire | L'extension aurait tous les droits de la personne, administration comprise |
| Code affiché par l'extension, saisi dans Forge | Connu (télévisions, terminaux) | Un inconnu peut envoyer **son** code à la personne et recevoir un lien à son nom |
| `chrome.identity.launchWebAuthFlow` | Prévu pour cela | Une permission de plus ; partage de la session de Forge non garanti ; une adresse de retour à contrôler |
| Jeton copié à la main | Très simple | Un secret passe par le presse-papiers, et peut être collé ailleurs |
| Lien attaché à une organisation | Encore plus étroit | Un lien par organisation à refaire ; n'apporte rien, puisque l'appartenance est relue à chaque demande |

## Conséquences

- **Plus facile** : ouvrir plus tard une autre porte étroite sur le même modèle ; couper le copilote sans toucher à la session.
- **Plus difficile** : deux preuves d'identité à maintenir. Toute vérification ajoutée à `require`, comme la suspension de la 030, doit vivre dans le code commun aux deux. Le type qui décrit la personne perd le jeton CSRF et l'empreinte de session, réservés aux routes de session.
- **Risque qui reste** : une personne qui a accès au profil du navigateur peut lire le jeton. Elle pourrait alors interroger les bases de la personne, jamais administrer ni supprimer. La coupure à distance et les 30 jours bornent ce risque.
- **À surveiller** : la liste des routes du copilote ; l'identifiant de l'extension, qui changera si elle est publiée dans une boutique ; le passage en HTTPS au déploiement.
