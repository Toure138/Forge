# ADR-0024 — La ligne de l'agent est sa version publiée ; l'essai est une conversation rattachée au brouillon

**Statut** : accepté le 29 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 29 décembre 2026  
**Spec** : [015](../../specs/015-versions-d-agents/spec.md)  
**Amende** : [ADR-0012](0012-acces-agents-configures-et-lecteur-invite.md) (une modification passe par un brouillon, puis une publication) ; [ADR-0021](0021-historique-suppression-reelle-et-expiration.md), point 3 (`app_expire_conversations` supprime aussi les essais de plus de 24 heures).

## Contexte

La 015 donne à chaque agent une version publiée, un brouillon, 20 versions gardées et un essai du brouillon. Trois exigences pèsent sur la forme :

- aucun message ni aucune liste ne doit voir un mélange de deux versions (FR-9), et un brouillon ne doit jamais servir hors d'un essai (FR-2) ;
- un essai disparaît pour de bon dans huit cas, dont deux où celui qui agit n'en est pas l'auteur : un administrateur désigne un autre propriétaire ou supprime l'agent (FR-13) ;
- une base supprimée doit rester reconnaissable dans une ancienne version (FR-15).

Vérifié dans le code : `run_configuration` lit déjà l'agent et ses bases en une seule instruction ; le RLS de `conversations` cache à un administrateur les conversations d'autrui ; une clé étrangère en cascade s'exécute sans ce RLS.

## Décision

1. **`configured_agents` et `configured_agent_knowledge_bases` sont la version publiée.** Aucun lecteur existant ne change : listes, droits, messages, départs. Publier réécrit ces lignes dans une transaction, sous le verrou de l'agent.
2. **Le brouillon est une ligne à part** (`configured_agent_drafts`, une par agent). Seuls les services du propriétaire la lisent.
3. **Les versions sont des copies jamais modifiées** (`configured_agent_versions`, 20 au plus, la publiée comprise). Leurs bases sont une liste d'identifiants **sans clé étrangère** : un identifiant sans base est une « base supprimée ». Il n'est jamais donné à l'interface comme un nom.
4. **L'essai est une conversation dont `trial_agent_id` pointe vers le brouillon**, en cascade et unique. Supprimer le brouillon supprime l'essai dans la même instruction, quelle que soit la personne qui agit, sans droit nouveau. `configured_agent_id` y est nul : un essai n'est jamais trouvé comme une conversation de l'agent.
5. **`conversations.visible()` exclut les essais.** Seules l'ouverture d'une citation et les images de sources acceptent un essai (`readable()`), pour son auteur.
6. **L'état ouvert accompagne chaque action** : `{version, revision}`. La `revision` est un identifiant neuf à chaque enregistrement. Un autre état donne 409 `draft_changed`.
7. **Le modèle par défaut n'est contrôlé qu'à la publication**, même s'il n'a pas changé. Le journal d'audit ne reçoit que la création, la publication et la duplication.

## Options écartées

| Option | Raison |
|---|---|
| Tout mettre dans une table de versions, avec un pointeur vers la publiée | Chaque lecteur de l'agent (droits, listes, messages, départs) changerait de requête : beaucoup de risque pour le même résultat |
| Un champ `draft` en JSON sur l'agent | Lu par toute requête sur l'agent ; une fuite par simple oubli |
| Un essai gardé en mémoire du serveur | Perdu au redémarrage, sans citation à ouvrir, et un second chemin d'exécution |
| Supprimer l'essai d'autrui par une fonction `SECURITY DEFINER` | Une fonction puissante de plus, alors que la cascade suffit |
| Garder les bases des versions avec une clé étrangère | Une base supprimée disparaîtrait de la version, au lieu d'être dite supprimée |

## Conséquences

- **Plus facile** : tout nouveau lecteur de `configured_agents` lit la version publiée sans y penser.
- **Plus difficile** : un nouveau champ du contenu d'un agent s'ajoute à quatre endroits : la ligne, le brouillon, les versions et `AgentField`.
- **À surveiller** : une nouvelle route qui lit une conversation passe par `visible()`, sauf si la spec dit qu'elle vaut pour un essai.
