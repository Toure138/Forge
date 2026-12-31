# Missions : la vision complète et sa place dans Forge

Ce document reprend, section par section, la vision d'un système agentique généraliste apportée par l'utilisateur le 29 décembre 2026. Il dit où va chaque idée. Les décisions sont dans l'[ADR-0026](adr/0026-missions-plan-propose-controle-puis-execute.md) ; le détail de chaque étape sera dans sa spec.

**Tout ce qui est marqué 032 à 045 est codé**, et jamais essayé avec un vrai modèle ni le vrai Google, sauf mention dans la revue de la spec. « Plus tard » veut dire : gardé, sans numéro, à lancer quand le banc d'essai ou un vrai usage en montre le besoin.

## Le but

Un moteur qui détermine **comment** accomplir une demande, avec quelles compétences, quels outils, quel budget et quelles garanties, puis vérifie que l'objectif est atteint.

**Un seul agent.** La personne parle à un seul interlocuteur, qui pilote le reste avec ses droits à elle (040). Les « agents » ci-dessous sont ses compétences, pas d'autres interlocuteurs.

**Partout dans le navigateur.** Le même agent s'ouvre par une icône à côté de la page en cours (042), puis aide à y agir (043). Une page web est une donnée non fiable : elle ne donne jamais d'ordre à l'agent. Une icône sur tout l'écran de l'ordinateur, pour les logiciels hors navigateur, vient plus tard.

## Le parcours d'une Mission

```
Demande
  │
  ▼
Comprendre ── information manquante ? ──▶ question à la personne
  │
  ▼
Choisir le mode ──▶ réponse directe │ une capacité │ agent unique
  │ graphe
  ▼
Proposer le plan (modèle) ──▶ Contrôler (code) ──▶ Approuver (personne, coût maximal)
  ▲                                                    │
  │ révision, deux au plus                             ▼
  └──────────── Vérifier ◀──────────── Exécuter (code ; en parallèle si possible)
                   │                         │
                   │                         └── données privées qui sortent : accord
                   ▼
        Résultat, ou résultat incomplet qui dit ce qui manque
```

## Les composants

| Composant de la vision | Aujourd'hui | Où il va |
|---|---|---|
| Intent Analyzer | L'Analyste (012) et « Décrire votre besoin » (021) reformulent et demandent des précisions | 033 : objectif, livrables, contraintes, hypothèses et informations manquantes, séparés |
| Task Complexity Analyzer | — | 033 : des faits simples relevés sur la demande et le plan ; 038 : leur usage pour choisir, réglé sur les mesures |
| Planner | Liste de 2 à 6 étapes (021) | 033 : graphe de tâches |
| Adaptive Router | La personne choisit l'agent | 038 |
| Orchestrator, Scheduler | Une étape après l'autre (018) | 033 (une à la fois), 034 (en parallèle) |
| Agent Registry, Tool Registry | Blocs en code, serveurs MCP approuvés (024) | 033 : un seul registre des capacités |
| Recherche de capacités (mots, sens, reclassement) | — | Plus tard : inutile avec une dizaine de capacités, utile au-delà de ce que le modèle peut lire d'un coup |
| Dynamic Agent Factory | Agents configurés par les personnes (009) | 033 : une tâche réglée (modèle, consignes, capacités, limites) **est** l'agent temporaire |
| Execution Monitor | Étapes affichées en direct | 033, 034 |
| Critic, Verification Engine | Citations et nombres vérifiés | 034 : contrôle face à l'objectif |
| Recovery Engine | Nouveaux essais bornés | 034 : une réponse par type d'erreur (voir plus bas) |
| Context Engine | Filtrage des droits avant le modèle, recherche hybride | 033 : chaque tâche ne reçoit que ses entrées ; 034 : résultats volumineux par référence |
| Memory Engine | Voir « Mémoire » | 039 et plus tard |
| Security Engine | Permissions, RLS, accords, budgets | 033 : suivi des données privées dans le graphe |
| Response Engine | Réponse vérifiée, tableaux, graphiques (025 à 027) | 034 ; fichiers en 035 et 036 |

## Les modes d'exécution

| Mode de la vision | Dans Forge |
|---|---|
| Direct : un appel au modèle | Réponse directe |
| Tool Execution | Une seule capacité, sans modèle quand c'est possible |
| Single Agent | Agent unique : d'abord témoin du banc (032), dans le produit s'il gagne |
| Multi-Agent | Graphe de tâches en parallèle (034) |
| Hierarchical Multi-Agent | Plus tard : seulement si des missions dépassent un seul graphe |

## Les agents spécialisés

| Agent de la vision | Ce que c'est dans Forge | Où |
|---|---|---|
| RAG, Information Retrieval | Capacité « Chercher » | Fait (004, 007, 008) |
| Document (lecture) | Capacité « Lire » | Fait (012) |
| Reasoning, Optimization | Le modèle et le niveau choisis pour une tâche | 038 |
| Planning, Critic, Verification | Des étapes du moteur, pas des agents | 033, 034 |
| Spreadsheet, Data Science (calculs simples) | Opérations fermées : filtrer, joindre, grouper, additionner, comparer | 035 |
| Document (création), Presentation | Fichiers Word et PowerPoint | 036 |
| Research | Recherche web | 037 |
| Automation | Serveurs MCP (024), Google (022, 023, 029) comme capacités | 044, avec les mêmes règles de sortie que la 037 |
| Database | Lecture seule d'une base externe | Plus tard ; en attendant, par un serveur MCP |
| Coding, Data Science avancée | Code exécuté dans un bac à sable isolé | Plus tard ; exige un ADR de sécurité |
| Browser | Lire une page publique ; agir sur la page ouverte, sous les yeux de la personne | 037, 043 ; naviguer seul : plus tard, avec un bac à sable |
| Multimedia | Images, audio, vidéo | Plus tard ; images seules d'abord |
| DevOps | Déploiement, CI/CD | Écarté : aucun usage dans Forge, risque élevé |
| Knowledge Graph | Graphe de connaissances | Écarté tant que la recherche hybride suffit |
| Memory | Voir « Mémoire » | — |

## La mémoire

| Mémoire | Aujourd'hui | Suite |
|---|---|---|
| Working | État d'une exécution, effacé à la fin | 033 |
| Conversation | Historique (014) | Fait |
| Semantic | Bases de connaissances | Fait |
| Artifact | Fichiers joints (017), envoi vers Google (022) | 035 et 036 : fichiers produits, transmis par référence |
| Procedural | Workflows et versions (015, 018, 020) | 039 : une mission réussie devient une méthode, relue par une personne avant d'être partagée |
| Episodic | Issue, durée et coût, sans contenu (journal d'usage) | 038 s'en sert ; garder le contenu des missions passées : plus tard, avec durée et accord |
| User | — | Plus tard : préférences écrites et visibles par la personne, jamais déduites en silence |

## Le contexte et les tokens

| Technique | Où |
|---|---|
| Lazy Tool Loading | 033 : une tâche ne voit que ses capacités |
| Semantic Retrieval | Fait |
| Artifact References | 034, 035 : un grand tableau passe par référence, avec un résumé |
| Result Deduplication, Context Pruning | 034 |
| Early Stopping | 034 : arrêt dès que l'objectif est vérifié |
| Model Routing | 038 |
| Prompt Caching | 038, si la mesure montre un gain |
| Incremental Summary, budget de contexte par partie | 038, mesurés sur le banc |

Les tokens et le coût par mission réussie sont mesurés dès la 032 : c'est la référence de tous ces gains.

## La récupération après une erreur (034)

| Erreur | Réponse |
|---|---|
| Technique (fournisseur occupé, délai) | Nouvel essai borné de la même tâche |
| De stratégie | Révision du plan, deux au plus |
| Information manquante | Recherche complémentaire, puis question à la personne |
| Autorisation nécessaire | Accord de la personne |
| Budget ou temps épuisé | Résultat incomplet, qui dit ce qui manque |

## Les niveaux de vérification

| Niveau | Où |
|---|---|
| Structurel, syntaxique | 033 : tout ce que rend un modèle est contrôlé par le code |
| Factuel (sources) | Fait, repris en 033 |
| Numérique | Nombres retrouvés : fait (027) ; recalcul : 035 |
| Fonctionnel (fichiers ouverts et relus) | 035, 036 |
| Sémantique, exhaustivité des livrables | 034 |
| Métier | Plus tard : règles écrites par l'organisation |
| Sécurité | Fait, étendu au graphe en 033 |

## L'infrastructure

| Proposé | Choix |
|---|---|
| Python, FastAPI, LangGraph, LangChain, Pydantic, PostgreSQL, pgvector, plein texte Postgres, MCP, SSE, React, Docker | Déjà en place |
| Redis | Non : Postgres suffit à la charge actuelle |
| Temporal | Non : à revoir pour des missions de plus de 30 minutes |
| Stockage S3 | Au déploiement |
| LangSmith, OpenTelemetry | Pas pendant les évaluations (ADR-0006) ; à décider au déploiement |
| Kubernetes | Non |
| Structure `universal-agentic-engine/` | Non : la structure de Forge, avec un paquet de plus dans `agents/` |

## Les axes de recherche

| Hypothèse à vérifier | Mesurée par |
|---|---|
| Choisir le nombre d'agents améliore le rapport qualité/coût | 034, puis 038 |
| Composer les compétences à la demande évite des agents permanents | 034 |
| Chercher les capacités améliore leur choix | Plus tard, avec un grand registre |
| Un contexte ciblé réduit les tokens sans perte | 032 (référence), 034 |
| La révision locale évite de refaire des tâches | 034 |
| Réutiliser une méthode améliore les missions répétées | 039 |
| Les contrôles déterministes réduisent les erreurs | 034, avec et sans contrôle |
| Choisir le modèle réduit le coût par mission réussie | 038 |

Plusieurs de ces sujets sont déjà publiés. La piste propre à Forge est de les réunir **sous contraintes garanties** : droits de la personne, coût maximal, circulation des données privées. Sa nouveauté reste à établir par une revue de littérature.

## L'exemple EcoleSaaS

« Trouve les retards de paiement, produis un Excel et prépare les relances. »

| Tâche | Capacité | Où |
|---|---|---|
| Lire les échéances, les paiements et les règles | Serveur MCP en lecture seule (à fournir par EcoleSaaS), « Chercher » | 024, 044 |
| Rapprocher, calculer, vérifier les montants | Calcul déterministe, jamais le modèle | 035 |
| Créer le fichier Excel et le contrôler | Fichier Excel | 035 |
| Écrire les relances | « Rédiger », en brouillon | Fait |
| Envoyer les relances | Envoi depuis son Gmail, chaque lot confirmé | 041 |
| Refaire le mois suivant | La méthode enregistrée ; envoi selon une règle, si l'utilisateur l'accepte | 039, 045 |
