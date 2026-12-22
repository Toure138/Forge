---
id: "011"
title: Contextualisation des passages pour la recherche par le sens
status: done
created: 2026-12-21
owner: utilisateur
---

# Spec 011 — Contextualisation des passages

**Décision de l'utilisateur du 22 décembre 2026** — spec close sans campagne réelle. `raw-v1` reste la valeur par défaut et `context-v1` reste disponible, sans être recommandée. **AC-7 et AC-8 ne sont satisfaits qu'en partie** : le calcul des rapports est testé, mais aucun rapport réel n'existe. L'effet sur la recherche (décision 3), la durée de reprise et les ressources avec le vrai modèle ne sont pas mesurés. [Suivi](tasks.md)

## Contexte et objectif

Un passage comme « Le délai est de trois mois » perd une partie de son sens hors de son document. Forge conserve déjà le nom du document et le chemin des sections avec ses passages. La recherche par mots exacts de la 007 utilise ces informations, tandis que le vecteur d'un passage représente aujourd'hui son seul texte. La 011 associe le contexte du document à cette représentation pour mieux retrouver les passages ambigus et les passages dont le sujet figure dans un titre. [ADR-0002, D9](../../docs/adr/0002-architecture-rag-multi-organisations.md#d9-recherche--découpage-structuré-recherche-hybride-reranking) · [Spec 007](../007-recherche-hybride/spec.md)

Le rapport hybride v3 de la 007 fournit le point de comparaison. Il retrouve la source attendue parmi les huit premiers passages sur 51 questions avec réponse sur 54. Pour les questions qui désignent une source par un titre, la source attendue arrive première dans 4 cas sur 5. Pour les questions en français dont la source attendue est en anglais, elle figure dans les huit premiers résultats dans 2 cas sur 5. [Rapport hybride v3](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

## Utilisateurs et scénarios

- **US-1.** Une lectrice cherche le délai de résiliation d'un contrat. Elle veut retrouver le passage du bon contrat même si son texte seul ne nomme pas le contrat.
- **US-2.** Un membre interroge le RAG à partir du sujet d'une section d'un document déposé ou d'un fichier Drive autorisé. Il veut une citation qui ouvre le passage et sa source.
- **US-3.** Une lectrice recherche dans une base qui contient aussi des fichiers Drive auxquels elle n'a pas accès. Elle veut des résultats limités aux documents qu'elle peut lire et des citations soumises aux mêmes droits.
- **US-4.** L'opérateur veut appliquer la contextualisation au corpus existant et mesurer son effet sur la qualité, la durée de réindexation et les ressources.

## Exigences fonctionnelles

| ID | Exigence |
|---|---|
| FR-1 | La représentation utilisée par la recherche par le sens intègre le texte du passage, le nom du document et les titres de section disponibles dans leur ordre hiérarchique. Un passage sans titre de section s'appuie sur le nom et le texte disponibles. |
| FR-2 | Le contexte provient du document du passage. Les documents déposés et les fichiers Drive éligibles suivent les mêmes règles. La contextualisation fonctionne avec les textes et titres en français et en anglais. |
| FR-3 | Le texte source, le découpage logique, les repères de citation et la question saisie par la personne gardent leur rôle actuel. Le contexte sert à la recherche par le sens. Le canal des mots exacts conserve les éléments indexés et le comportement défini par la 007. |
| FR-4 | L'ajout de contexte respecte la limite d'entrée du modèle d'embeddings. Un nom ou un chemin long ne doit pas faire perdre silencieusement le texte source qui entrait auparavant dans la limite. |
| FR-5 | Une fois la réindexation d'une modification terminée, les passages consultables et leur représentation correspondent à la même version du document. Un fichier Drive renommé adopte le nom reconnu par la synchronisation. |
| FR-6 | La recherche directe et le RAG appliquent les droits existants sur les bases, l'organisation et Drive. La contextualisation est locale, y compris pour les bases confidentielles. Les noms et les titres sont traités comme des données du document. Une citation conserve ses vérifications lors de l'ouverture. |
| FR-7 | L'opérateur peut distinguer les documents issus de l'indexation historique des documents contextualisés et suivre la progression de la reprise du corpus existant. Une interruption laisse un état reprenable, cohérent pour chaque document. |
| FR-8 | La mesure de qualité compare au rapport hybride de la 007 avec le même corpus v3, le même découpage et le même modèle d'embeddings, avec le reclassement désactivé dans les deux parcours. Le rapport indique les effectifs, le rappel@1, le rappel@8 et le MRR au niveau passage. Il détaille les titres seuls, les références exactes et les recherches interlangues, par partie de mise au point et de contrôle. |
| FR-9 | Le rapport distingue le coût de la reprise de l'index et la latence des recherches courantes. Les tests ordinaires utilisent des embeddings factices. Une campagne réelle utilise le processus de confirmation du projet. |

## Critères d'acceptation

| ID | Critère vérifiable |
|---|---|
| AC-1 | Deux documents portent des noms et des titres de section différents et contiennent le même texte de passage. Un embedder factice reçoit pour chacun son propre contexte, dans l'ordre attendu, et permet de retrouver le bon document sur une question ciblée. Le scénario couvre un dépôt et un fichier Drive simulé. |
| AC-2 | Pour un passage sans titres de section et un passage dont le chemin est très long, l'entrée obtenue par l'embedder factice tient dans sa limite et contient le texte source attendu. |
| AC-3 | À corpus et vecteur de question identiques, la contextualisation change uniquement la représentation destinée à la recherche par le sens. Un test vérifie les résultats du canal mots exacts, le texte du passage cité et ses repères source. |
| AC-4 | Un renommage Drive puis une modification des titres de section font évoluer le contexte du document concerné. Après réindexation, le diagnostic retrouve le contexte de la bonne version et l'ouverture de la citation mène au passage attendu. |
| AC-5 | Deux organisations, une base illisible et un fichier Drive interdit contiennent des titres distinctifs. Les passages correspondants restent absents des résultats, du contexte transmis au modèle et des citations pour la personne testée. L'ouverture d'une citation après perte du droit Drive reste refusée. |
| AC-6 | Une interruption pendant la reprise de deux documents laisse chaque document dans un état lisible et cohérent. Après la reprise, les deux documents apparaissent contextualisés et le nombre de passages concorde avec le découpage d'origine. |
| AC-7 | Le rapport d'une comparaison sur le jeu v3 indique les deux états d'indexation, les effectifs et les rangs par catégorie et partie. Un test sur données synthétiques vérifie que les gains et pertes au rappel@1, au rappel@8 et au MRR sont calculés sur les bonnes questions. |
| AC-8 | Le rapport contient la durée et les ressources de réindexation, puis la médiane et le p95 des recherches appariées. Un test avec mesures factices vérifie la lecture du rapport et la séparation des deux coûts. |

## Exigences non fonctionnelles

- **Confidentialité.** L'indexation garde le traitement local et les frontières d'organisation. Les mesures et journaux utilisent des identifiants, des compteurs et des durées. Les rapports versionnés respectent la séparation entre métriques et détail local prévue par la 005.
- **Reproductibilité.** À document, structure et configuration identiques, le contexte d'un passage est stable. La campagne utilise la partie de mise au point pour ajuster les règles et réserve la partie de contrôle à la validation.
- **Disponibilité.** La reprise d'indexation respecte les limites d'ingestion et les protections du service d'embeddings. Les règles d'autorisation continuent de s'appliquer pendant la transition.

## Périmètres suivis à part

Le reclassement dépend de la [spec 010](../010-reranking/spec.md). L'évolution du comportement des agents relève de la 008. Cette spec porte sur l'indexation des passages et la mesure de son effet sur la recherche.

## Décisions validées le 22 décembre 2026

1. Utiliser uniquement le nom du document et ses titres de section pour cette première version. Le contexte est déterministe et le traitement reste local.
2. Réindexer progressivement, document par document. Les passages de la dernière indexation réussie restent consultables pendant le traitement, sous réserve des règles d'accès habituelles.
3. Conserver au minimum le rappel@8 global de 51/54, le MRR passage global de la 007 (0,844 à trois décimales) et le rappel@1 de 8/10 sur les références exactes. Exiger en plus un gain au rappel@1 sur les titres seuls ou au rappel@8 sur les questions interlangues. Consigner le coût mesuré avant la décision d'activation.

[Plan technique](plan.md) · [Tâches d'implémentation](tasks.md)
