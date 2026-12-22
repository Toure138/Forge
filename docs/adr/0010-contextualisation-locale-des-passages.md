# ADR-0010 — Contextualisation locale des passages

**Statut** — proposé ; code livré et désactivé par défaut, spec 011 close le 22 décembre 2026 sans campagne réelle, donc gain non mesuré  
**Date** — 22 décembre 2026  
**Spec** — [011](../../specs/011-contextualisation/spec.md)

## Contexte

La 007 indexe déjà le nom du document et ses titres de section dans le canal des mots exacts. La 011 complète la représentation vectorielle afin de retrouver des passages dont le texte prend son sens dans une section ou un document précis. Le rapport hybride v3 donne le point de comparaison. [D9 et feuille de route](0002-architecture-rag-multi-organisations.md#d9-recherche--découpage-structuré-recherche-hybride-reranking) · [Rapport hybride](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

## Décision proposée

Former l'entrée du modèle d'embeddings avec les métadonnées existantes du passage. Prioriser le corps du passage et borner le contexte à la capacité du tokenizer. Identifier la politique d'entrée sur le document et dans les campagnes. Le modèle d'embeddings et la représentation des questions restent communs au témoin et à la variante.

La reprise du corpus s'exécute par document à partir des passages déjà indexés. Le worker calcule les vecteurs hors transaction et les publie ensemble après avoir contrôlé le bail, le document et la version des passages. Cette publication préserve les identifiants utilisés dans les citations. La file d'ingestion donne la priorité aux nouvelles versions de contenu. Les contrôles d'accès de la recherche et de l'ouverture des citations s'appliquent pendant la reprise. [Plan technique](../../specs/011-contextualisation/plan.md)

## Approches examinées

| Approche | Effet sur la reprise |
|---|---|
| Relire tous les originaux | Réutilise l'ingestion intégrale. Elle refait le travail du lecteur, sollicite Drive et régénère les identifiants des passages. Elle reste appropriée lorsqu'une version de contenu change. |
| Conserver deux index complets | Permet de basculer instantanément entre les représentations. Elle augmente le volume de vecteurs, les écritures et le coût de maintien des deux états. |
| Recalculer les vecteurs en place par document | Laisse disponibles les derniers passages indexés pendant le calcul et évite de relire les originaux. Une transition progressive peut présenter des documents de politiques différentes jusqu'à la fin de la reprise. Le retour à la politique historique passe par un nouveau recalcul. |

## Conséquences

La 011 utilise le service d'embeddings existant. Une migration enregistre la politique et le type de tâche. Le rôle du worker reçoit le droit de mise à jour de la colonne des vecteurs sous la politique RLS en place. La variante de campagne garde une identité de cache distincte et se compare à un index témoin homogène. Le seuil de qualité et le coût de reprise guident la décision d'activation. [Décisions validées](../../specs/011-contextualisation/spec.md#décisions-validées-le-22-décembre-2026)
