# ADR-0021 — Historique des conversations : suppression réelle gardée par la base, expiration et départ par `forge_expiry`

**Statut** : accepté le 26 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)
**Date** : 26 décembre 2026
**Spec** : [014](../../specs/014-historique-des-conversations/spec.md)
**Amende** : [ADR-0003](0003-persistance-et-contexte-de-securite.md), point 3 et « Conséquences » (liste fermée des fonctions `SECURITY DEFINER` : deux de plus) ; [ADR-0005](0005-ingestion-stockage-et-conversations.md), décision 5 (une conversation devient supprimable, renommable et limitée dans le temps ; la mémoire de l'assistant est rattachée à sa conversation par une clé étrangère).

## Contexte

La 014 montre à chaque personne ses conversations, les lui laisse supprimer pour de bon, et les supprime d'elle-même après une durée sans message (365 jours par défaut) ou au départ de la personne. Une réponse qui s'écrit pendant la suppression ne doit rien recréer (FR-20).

Faits vérifiés le 26 décembre 2026 dans le code et les paquets installés (`backend/.venv`, `uv.lock`) :

- **C1.** Les tables du checkpointer de l'assistant (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, migration 0005) n'ont **aucune clé étrangère** vers `conversations` : `organization_id` et `user_id` y sont générés depuis la clé `organisation/personne/conversation`. Le saver (`langgraph-checkpoint-postgres` 3.2.1) écrit sur une connexion dédiée en `autocommit`, après chaque étape (`durability="sync"`). Supprimer les lignes d'une conversation pendant qu'elle répond les laisserait réapparaître à l'étape suivante.
- **C2.** `forge_app` n'a ni `UPDATE` ni `DELETE` sur `conversations` (0002), ni `UPDATE` ni `DELETE` sur `conversation_messages` (0005). `conversation_messages`, `conversation_knowledge_bases`, `analyses` (puis `analysis_documents`) et, avec la 024, `tool_confirmations` suivent déjà `conversations` par une clé composite `ON DELETE CASCADE`. Une action référentielle s'exécute avec les droits du propriétaire de la table et sans le RLS forcé : elle ne demande aucun droit à `forge_app` (déjà utilisé par 0010, 0011 et 0020).
- **C3.** `langgraph` 1.2.24 range les messages par différences (canal `delta`) : un point de sauvegarde seul est incomplet, seul `graph.aget_state` rend la liste entière (`agents/checkpoints.py::kept_messages`). Dans `deepagents` 0.7.41, le résumé automatique ne réécrit pas `state["messages"]` (`_summarization_event`), et les messages d'un sous-agent restent dans son propre espace : la liste des messages de l'agent principal distingue la personne (`HumanMessage`), l'assistant (`AIMessage`, avec ses appels d'outils) et les réponses d'outils (`ToolMessage`).
- **C4.** Un échange du `rag` arrêté par la personne n'est **pas** marqué en base (025) : l'interface envoie `stopped_answer_ids` à chaque question suivante, et l'information est perdue quand la page se ferme.
- **C5.** `forge_expiry` (`NOLOGIN`, sans `BYPASSRLS`, 018) possède déjà les fonctions qui terminent des exécutions de workflow pour toutes les organisations, sans pouvoir lire leurs textes.

## Décision

1. **Supprimer, c'est `DELETE` de la ligne `conversations`.** `forge_app` reçoit `DELETE` sur `conversations` (politique « organisation et personne » inchangée) ; tout le reste part par cascade : messages, bases de la conversation, analyses et leurs documents, confirmations de la 024, et la mémoire de l'assistant (point 2). Ni corbeille, ni suppression logique. Restent le journal d'usage et la dépense, qui ne nomment pas la conversation.
2. **La mémoire de l'assistant est rattachée à sa conversation par la base.** Les trois tables du checkpointer reçoivent une colonne générée `conversation_id` (troisième segment de la clé) et une clé composite `(organization_id, user_id, conversation_id)` vers `conversations` `ON DELETE CASCADE`. Une écriture du saver après la suppression est donc **refusée par Postgres** (violation de clé étrangère) : la réponse s'arrête à son prochain enregistrement, sans rien recréer. Les autres mémoires ont déjà cette garde (C2). Chaque flux reconnaît ce refus (« conversation supprimée ») : il n'écrit rien d'autre, ferme son compte comme pour un arrêt et journalise `agent.run` `stopped`, raison `conversation_deleted`.
3. **Expiration et départ par deux fonctions `SECURITY DEFINER` possédées par `forge_expiry`.**
   - `app_expire_conversations(p_cutoff, p_limit)`, `EXECUTE` pour `forge_worker` seul : supprime au plus `p_limit` conversations, de toutes les organisations, dont le dernier message est antérieur ou égal à `p_cutoff`, et rend leur **nombre** seulement.
   - `app_delete_member_conversations(p_user_id)`, `EXECUTE` pour `forge_app` seul : supprime les conversations de `p_user_id` dans l'organisation **active**, seulement si cette personne n'en est plus membre (appelée après la suppression de l'adhésion, dans la même transaction).
   - `forge_expiry` ne lit des conversations que `id`, `organization_id`, `user_id` et `last_message_at`, et des adhésions que `organization_id` et `user_id` : jamais un titre ni un contenu.
4. **Relire la mémoire de l'assistant sans modèle.** `AgentRegistry.reader(name)` compile le graphe de l'agent avec `ClosedModel` (`app/core/llm/closed.py`), un modèle qui refuse tout appel, seulement pour `aget_state` (C3). Aucun fournisseur n'est construit, aucun compte ouvert.
5. **Les échanges écartés sont marqués en base.** `conversation_messages.discarded` (`forge_app` : `UPDATE (discarded)` seulement) : le flux du `rag` le pose quand il est fermé après l'écriture de l'échange et avant la remise de `done` ; les `stopped_answer_ids` envoyés par l'interface le posent aussi. Une marque ne fait que retirer un échange de sa propre conversation.
6. **Les titres se cherchent sur une clé normalisée en Python** (`title_key` : décomposition Unicode, accents retirés, minuscules), avec `LIKE` paramétré : pas d'extension `unaccent`.

## Options écartées

| Option | Raison |
|---|---|
| Supprimer les lignes du checkpointer à la main, sans clé étrangère | Une écriture du saver en cours, sur sa propre connexion, les recrée après la suppression (C1) |
| Refuser la suppression pendant une réponse | Il faudrait savoir sûrement qu'une réponse tourne, ce qu'un serveur arrêté rend faux (spec, Q16) |
| Suppression logique (`deleted_at`) ou corbeille | Le contenu resterait en base (spec, Q9 ; ADR-0002, D15) |
| Un nouveau rôle `NOLOGIN` pour l'expiration | Un rôle de plus à créer par le script d'initialisation ; `forge_expiry` a déjà ce métier et ne lit aucun contenu |
| Expirer par `forge_worker` avec une politique qui voit toutes les organisations | Le worker verrait les titres et les dates de toutes les conversations ; une fonction ne lui rend qu'un nombre |
| Lire les points de sauvegarde directement (`aget_tuple`) | Incomplet avec le canal `delta` (C3) |
| Garder `stopped_answer_ids` dans l'onglet seulement (025) | Perdu à la fermeture de la page : l'historique montrerait l'échange écarté (C4) |
| Extension `unaccent` | Une extension de plus dans la base pour un filtre de titres ; la normalisation en Python suffit |

## Conséquences

- **Plus facile** : la règle « rien ne survit à la suppression » est tenue par Postgres, quel que soit l'agent ; un nouvel agent qui garde sa mémoire dans une table rattachée à `conversations` en hérite.
- **Plus difficile** : la migration réécrit les trois tables du checkpointer (colonne générée stockée) et supprime les lignes orphelines, illisibles par toute route ; la comparaison avec le DDL de la bibliothèque (`test_checkpoint_schema_matches_library_migrations`) doit en tenir compte.
- **À surveiller** :
  - une montée de version de `langgraph-checkpoint-postgres` qui changerait ses tables ou ses écritures (le test de comparaison le signale) ;
  - la durée d'une suppression de conversation longue (cascade sur les points de sauvegarde, index sur la clé) ;
  - le worker doit rester allumé pour que l'expiration ait lieu (spec, H5) ; sinon les conversations expirées sont seulement cachées.

**Amendement du point 3 (ADR-0022, spec 017).** app_expire_conversations reçoit aussi l'heure
courante et supprime les conversations créées par un fichier joint et restées sans question 24 heures
après le dernier. Le worker l'appelle toutes les heures.

**Amendement du point 3 (ADR-0024, spec 015).** app_expire_conversations supprime aussi les essais
d'un brouillon 24 heures après leur dernier message. Un essai n'entre jamais dans l'historique.
