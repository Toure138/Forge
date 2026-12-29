# ADR-0013 — Workflows d'agents assemblés par blocs

**Statut** : accepté par l'utilisateur le 23 décembre 2026  
**Date** : 23 décembre 2026  
**Specs** : [012](../../specs/012-agent-analyste/spec.md), [013](../../specs/013-quotas/spec.md), [018](../../specs/018-premiers-workflows/spec.md), 020 et 019 (à écrire)  
**Complété par** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md) (2026-12-29) : une Mission reçoit un plan en graphe proposé par un modèle ; les workflows restent la suite simple décrite ici, avec le même registre de blocs

## Contexte

L'objectif de Forge est que chacun puisse créer ses propres workflows d'agents. Depuis la [009](../../specs/009-agents-configures/spec.md), chacun peut créer et partager un agent, mais tous suivent le même déroulé : chercher, puis répondre. Personne ne peut choisir ses étapes.

L'[ADR-0002](0002-architecture-rag-multi-organisations.md) (troisième amendement du 2026-12-22) avait écarté l'idée de multiplier les types d'enchaînement d'agents. Cette décision est remplacée : l'enchaînement devient un choix de l'utilisateur, à partir de blocs fournis par Forge.

## Décision

1. **Un workflow est une liste d'étapes, enregistrée comme une donnée.** Chaque étape est un **bloc** choisi dans une liste fermée, avec ses réglages. Les blocs sont du code de Forge, testé.
2. **Cinq blocs au départ** :

   | Bloc | Ce qu'il fait |
   |---|---|
   | Demander | Pose des questions au départ (client, période…) |
   | Chercher | Trouve des passages dans les bases |
   | Lire | Lit des documents entiers |
   | Rédiger | Résume, compare ou écrit selon une consigne |
   | Faire valider | Attend l'accord d'une personne |

3. **La première version est une suite simple de 2 à 6 étapes**, à créer, essayer et partager comme un agent. Ni condition, ni boucle, ni schéma visuel.
4. **Trois règles sans exception** :
   - chaque étape utilise les droits de **la personne qui lance** le workflow, relus à cette étape, jamais ceux de son créateur ;
   - aucun code n'est écrit par les utilisateurs, et leurs consignes restent une donnée non fiable (ADR-0012, point 4) ;
   - un coût maximal est affiché avant chaque lancement.
5. **Ordre des travaux** :
   1. **012, Agent Analyste** : la lecture, la rédaction, la validation et les limites y sont des parties séparées, chacune testée seule, que la 018 pourra reprendre.
   2. **013, quotas** : un workflow fait plusieurs appels payants.
   3. **018, premiers workflows**.
   4. **019, modèles prêts à copier** : adapter un exemple est plus facile que partir de zéro.
   5. **Plus tard, sans numéro** : conditions, schéma visuel, lancement programmé, envoi de courriels.

## Options écartées

| Option | Raison |
|---|---|
| Grand éditeur visuel dès le départ | Long à construire et difficile pour un débutant, avant de savoir si l'idée sert vraiment |
| Laisser écrire du code | Exécution de code arbitraire sur le serveur (ADR-0002, D12) |
| Ajouter un type d'agent en code pour chaque besoin | Chaque nouveau déroulé attendrait un développement |
| Un seul agent autonome qui décide de tout | Moins prévisible, plus cher, plus difficile à vérifier qu'une suite d'étapes connue |
| Écrire le moteur de workflows dans la 012 | Contraire à la constitution (VII, pas de code « pour plus tard ») : la 012 sépare ses parties, la 018 écrit le moteur |

## Conséquences

- L'ADR-0002 est amendé : D12 (un agent n'est plus le seul objet que chacun peut créer) et l'ordre de la section 5.
- Le texte produit par une étape entre dans la suivante. Il peut venir d'un document : il reste une donnée délimitée, à chaque étape (constitution XII).
- La confidentialité suit le contenu : une étape qui reçoit un texte tiré d'une base confidentielle n'utilise qu'un modèle permis pour ce niveau.
- Le lancement programmé demandera une décision à part : personne n'est alors présent pour donner ses droits ni sa validation.
- L'envoi de courriels ferait sortir des données : validation humaine obligatoire (constitution IV et XII).

## Amendement du 2026-12-24 — accepté par l'utilisateur

Demandé par les décisions Q2 et Q10 de la [spec 018](../../specs/018-premiers-workflows/spec.md#décisions-de-lutilisateur-2026-12-24).

- **Point 3** : la première version permet de créer, d'essayer et de lancer **ses propres** workflows. Leur partage passe dans une spec séparée, la **020**, car l'ensemble dépassait 30 tâches.
- **Point 5** : l'ordre des travaux devient **018** (créer et lancer ses workflows), **020** (partage), puis **019** (modèles prêts à copier).
- **Invités** : ils ne voient, ne reçoivent et ne lancent aucun workflow.

Les cinq blocs et les trois règles du point 4 ne changent pas.

## Amendement du 2026-12-26 — spec 023

Le point 2 est étendu par l'[ADR-0019](0019-lecture-gmail-en-lecture-seule.md). Chercher choisit une seule source : des bases de connaissances ou les courriels Gmail de la personne qui lance. Avec Gmail, aucune base n'est associée, la période est explicite et Faire valider puis Lire suivent immédiatement Chercher. Seuls les courriels gardés sont lus. Lire utilise une autorisation personnelle en lecture seule et les textes restent des données délimitées. Les cinq blocs, les limites et les trois règles du point 4 restent applicables.
