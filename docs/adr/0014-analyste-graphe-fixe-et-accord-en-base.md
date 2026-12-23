# ADR-0014 — Agent Analyste : graphe fixe et accord enregistré en base

**Statut** : accepté par l'utilisateur le 23 décembre 2026  
**Date** : 23 décembre 2026  
**Spec** : [012](../../specs/012-agent-analyste/spec.md)  
**Amende** : [ADR-0002](0002-architecture-rag-multi-organisations.md), D10 (technologie et déroulé de l'Agent Analyste)

## Contexte

L'ADR-0002 (D10) prévoit `deepagents` pour l'Analyste : le modèle planifie, délègue chaque lecture à un sous-agent et écrit dans des fichiers de travail.

Depuis, la spec 012 a fixé des garanties que le code doit tenir seul :

- un coût qui ne dépasse jamais le maximum annoncé, rédaction comprise ;
- aucune lecture hors du plan approuvé, même si le modèle la demande ;
- les notes d'un document jetées si son droit de lecture est retiré ;
- aucun texte de document conservé ;
- cinq parties séparées, qui appliquent elles-mêmes leurs contrôles (ADR-0013).

Avec `create_deep_agent` (0.7.41, vérifié dans le paquet installé), le modèle décide du nombre d'appels et de sous-agents. Le paquet ajoute aussi ses propres intergiciels (fichiers, sous-agents, reprise des appels d'outils), et les textes lus restent dans les messages et les fichiers de l'état.

## Décision

1. **L'Analyste est un `StateGraph` LangGraph fixe**, comme `rag`. Le modèle comprend la demande, propose des recherches et des documents, relève des informations et rédige. Le code cherche, lit, compte et s'arrête.
2. **Chaque document est lu dans un appel séparé**, sans voir les autres. C'est l'isolement que D10 attendait des sous-agents.
3. **L'accord est une ligne en base**, à usage unique, et non un `interrupt()` : la préparation et l'analyse sont deux exécutions distinctes. Aucun état de graphe n'est conservé entre les deux, donc aucun texte de document.

Le reste de D10 ne change pas : deux types d'agents, trois capacités en lecture seule, approbation humaine et nombre d'essais limité. `assistant` continue d'utiliser deepagents.

## Options écartées

| Option | Pour | Contre |
|---|---|---|
| `create_deep_agent` avec `interrupt_on` | Conforme à D10 ; le modèle s'adapte à des demandes imprévues | Nombre d'appels choisi par le modèle ; coût, arrêt et oubli des notes à imposer de l'extérieur, contre le fonctionnement du paquet ; textes dans l'état ; parties difficiles à reprendre dans la 018 |
| deepagents pour préparer, graphe fixe pour lire | Recherche plus souple | Deux mécanismes à maintenir et à sécuriser, pour une préparation qui tient en deux appels |
| `StateGraph` avec `interrupt()` et checkpointer | Mécanisme prévu par LangGraph | Conserve l'état, donc des passages (contraire à FR-22) ; l'usage unique et l'expiration resteraient à écrire en base |
| Simples fonctions Python, sans graphe | Le plus court | Perd ce que Forge utilise déjà pour `rag` : registre, étapes diffusées, LangGraph Studio |

## Conséquences

- Chaque garantie se teste avec un modèle factice, sans dépendre de son comportement.
- Les cinq parties deviennent des modules que la 018 pourra appeler.
- L'Analyste est moins souple : il ne lance pas de nouvelle recherche en cours de lecture. S'il manque un document, la personne le précise dans un nouveau message (spec, Q7).
- La lecture ne modifie rien : elle n'est pas une « action irréversible » au sens de la constitution (IV). Une future étape qui écrit ou envoie devra respecter ce principe.
- D10 renvoie vers cet ADR.
