# ADR-0031 — Une discussion, un mode par message

- **Statut** : accepté
- **Date** : 2026-12-30
- **Spec** : [040](../../specs/040-agent-unique/spec.md)
- **Amende** : [ADR-0004](0004-passerelle-modeles.md) (le modèle d'une conversation est fixe) et [ADR-0005](0005-ingestion-stockage-et-conversations.md) (ses bases aussi), pour les seules discussions avec « Forge »
- **Complète** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md) point 11, [ADR-0030](0030-des-faits-puis-une-regle-pour-choisir.md)

## Contexte

Une conversation a aujourd'hui un agent, un modèle et des bases, fixés à sa création. Changer d'avis oblige à en ouvrir une autre, qui ne sait rien de la première. L'utilisateur veut un seul interlocuteur, dans une seule discussion.

## Décision

1. **Une conversation de l'agent `forge` n'a pas de mode à elle.** Chaque échange porte le sien (réponse directe, question, analyse, mission, agent partagé), son modèle et, le cas échéant, son agent. Les graphes existants répondent, inchangés : `forge` n'est pas un graphe de plus.
2. **Une seule mémoire.** Tous les échanges, réponses directes comprises, sont dans `conversation_messages`. Chaque mode reçoit les derniers, relus avec les droits du moment : ce que la personne ne peut plus lire n'est plus transmis.
3. **Le modèle est décidé à chaque message** par `decide()`, comme pour une première question. Un plan garde celui qui l'a préparé.
4. **Les bases changent, l'étiquette reste.** Retirer une base ne l'efface pas : elle cesse d'être cherchée. Une discussion qui a eu une base, un fichier ou un agent confidentiel reste confidentielle jusqu'à sa fin, pour tous les modes.
5. **Une action est une carte, jamais un acte.** Les actions de Forge sont une liste fermée, dans le paquet des capacités. Aucune n'a de fonction à exécuter : elle nomme un écran et la permission de cet écran. La personne clique, et c'est l'écran existant qui demande l'accord, vérifie et journalise.
6. **Seule la demande de la personne fait naître une action.** Elle est relevée dans les faits de l'ADR-0030, qui ne lisent que ses propres messages. Ni un document, ni une réponse, ni les consignes d'un agent n'y entrent.
7. **Trouver est du code** : les noms des workflows, des agents et des discussions sont comparés aux mots de la demande, dans une requête limitée aux droits. Aucun nom n'est envoyé à un modèle.

## Options écartées

| Option | Raison |
|---|---|
| Un agent avec des outils (lancer, partager, inviter…) | Un texte piégé pourrait agir ; il faudrait refaire chaque accord et chaque contrôle |
| Une discussion faite de conversations reliées | Fichiers, titres, durée, suppression et étiquette seraient à recopier de l'une à l'autre |
| Passer les anciennes conversations à `forge` | Rien à y gagner, et un retour en arrière impossible |
| Accepter « oui » dans la discussion | Un texte peut être collé ou mal compris (spec 040, Q3) |

## Conséquences

- **Plus facile** : ajouter une action ne demande qu'une ligne et un écran qui existe déjà.
- **Plus difficile** : l'historique d'une discussion mélange trois tables ; sa page est assemblée en une requête.
- **À surveiller** : une discussion confidentielle ne peut plus utiliser les modèles non permis, même après le retrait de la base. L'écran le dit, et propose une nouvelle discussion.
