---
id: "010"
title: Reclassement des passages de la recherche hybride
status: done
created: 2026-12-21
owner: utilisateur
---

# Spec 010 — Reclassement des passages de la recherche hybride

**Décision de l'utilisateur du 22 décembre 2026** — spec close sans nouvelle campagne. Le reclassement reste une option désactivée par défaut, car il est trop lent sur le poste mesuré. AC-8 n'est pas satisfait : aucun gain de qualité n'est prouvé. Toute activation par défaut demandera une nouvelle mesure et une nouvelle décision. [Mesures](plan.md#mise-au-point-t003)

**Décision du 21 décembre 2026** — après un premier report, l'utilisateur autorise l'ajout du reclassement comme option pour la recherche directe et le RAG. La recherche hybride de la 007 reste le réglage par défaut. La campagne de qualité est reportée. [Mesures et décision](plan.md#mise-à-disposition-facultative)

## Contexte et objectif

Forge récupère des passages par le sens et par les mots exacts, puis fusionne les deux classements. Un passage pertinent peut figurer parmi les candidats et rester trop bas pour être fourni à l'agent. Le reclassement compare la question à chacun des meilleurs passages admissibles pour améliorer leur ordre avant de rendre les résultats ou d'alimenter le RAG. La feuille de route place cette étape après la recherche hybride et avant la contextualisation. [ADR-0002, décisions D8 et D9](../../docs/adr/0002-architecture-rag-multi-organisations.md#d8-embeddings-et-reranker--modèles-locaux-multilingues)

La campagne hybride de niveau 2 sur le jeu v3 sert de point de départ. Sur les 60 questions communes à la référence, 46 des 49 questions avec réponse retrouvent le bon passage dans les huit premiers. Le rang réciproque moyen est de 0,838. Les seuils de la 007 étaient 47/49 et 0,856. Deux questions en français dont la source attendue est en anglais illustrent le problème. Q036 et Q038 ont leur premier passage pertinent aux rangs 16 et 12. Le niveau 3 de la 007 est reporté. [Mesure de la 007](../../docs/adr/0008-recherche-mots-exacts-plein-texte-postgres.md#mesure-de-niveau-2-du-21-décembre-2026) · [Rapport de départ](../../backend/tests/evaluations/reports/20261221-0319-n2-6036efc2/summary.md)

## Scénarios

- **US-1.** Une lectrice pose une question en français dont la réponse figure dans un document anglais. Elle veut retrouver le bon passage assez tôt pour le consulter ou le faire citer par l'agent.
- **US-2.** Un membre cherche une référence exacte. Il veut conserver les résultats précis apportés par les mots exacts tout en bénéficiant du reclassement.
- **US-3.** Une lectrice interroge une base qui contient des documents déposés et des fichiers Drive. Seuls les passages qu'elle peut lire participent au reclassement ou sont transmis au modèle de conversation.
- **US-4.** L'opérateur veut mesurer le gain, les pertes, la latence et la mémoire du reclassement sur un périmètre reproductible avant de le retenir.

## Exigences fonctionnelles

| ID | Exigence |
|---|---|
| FR-1 | Le reclassement s'applique à un ensemble borné d'environ 50 des meilleurs passages de la recherche hybride, conformément à D9. Il évalue leur pertinence pour la question et les réordonne. Les passages conservent leur texte, leur identifiant et leur source. |
| FR-2 | Le reclassement intervient après les contrôles d'organisation, de base et d'accès Drive. Seuls les passages autorisés peuvent lui être fournis, influer sur ses résultats ou parvenir au modèle. Une citation conserve ses vérifications d'accès à l'ouverture. |
| FR-3 | Le reclassement est local et couvre le français et l'anglais, conformément à D8. La question et les passages restent sur la machine pour ce traitement, y compris pour les bases confidentielles. Les règles existantes du modèle de conversation continuent de s'appliquer. |
| FR-4 | L'ordre d'une recherche est stable à question, droits, passages, réglages et issue du reclassement identiques (précisé le 2026-12-22 : un repli donne l'ordre hybride). La limite demandée sélectionne un préfixe du résultat et ne change pas l'ordre des passages communs. Une recherche vide garde son résultat habituel. |
| FR-5 | La recherche directe et le RAG appliquent le même ordre de pertinence à périmètre et réglages identiques. La recherche directe conserve le sens du score `Proximité de sens`. Le RAG conserve le nombre de passages configuré, huit par défaut. Le diagnostic d'évaluation retrouve les passages reçus par le modèle dans le même ordre. |
| FR-6 | Quand le reclassement est indisponible, dépasse le délai ou produit un résultat incomplet, la recherche rend les passages autorisés dans l'ordre hybride. L'opérateur peut distinguer ce cas dans les journaux, sans question, nom de fichier ou texte de passage. |
| FR-7 | Une campagne locale de niveau 2 compare la 010 à la campagne hybride de la 007 sur le jeu v3 et à la référence sur les questions communes. Elle donne les effectifs du rappel@1, du rappel@3, du rappel@8 et du MRR au niveau passage, avec les écarts par langue, catégorie et partie. Elle distingue les réponses absentes des candidats de celles présentes mais classées trop bas. |
| FR-8 | La partie de contrôle reste réservée à l'évaluation. Les pertes et les gains y sont rapportés par identifiant de question. La campagne mesure notamment les références exactes et les recherches interlangues. Les tests ordinaires utilisent un reclasseur factice. La mesure avec le modèle réel demande un accord avant son lancement. |

## Critères d'acceptation

| ID | Critère vérifiable |
|---|---|
| AC-1 | Un passage autorisé est au 16ᵉ rang après la fusion. Le reclasseur factice le place parmi les huit premiers. Le contexte RAG le contient avec le même identifiant et la même source. |
| AC-2 | Une base confidentielle, une autre organisation et un fichier Drive inaccessible contiennent des passages ressemblant à la question. Le reclasseur factice enregistre ses entrées. Aucun de ces passages n'y figure, et les tests vérifient l'absence de fuite dans la recherche directe, le contexte et les citations. |
| AC-3 | Une recherche répétée sur le même état produit le même ordre, y compris entre passages à égalité. Avec les limites 8 et 20, les huit premiers résultats ont les mêmes identifiants dans le même ordre. |
| AC-4 | Une question en français sur une source anglaise et une recherche de référence exacte passent par le parcours prévu. Le rapport réel indique leurs rangs et calcule les mesures sur leurs catégories respectives. |
| AC-5 | Quand la pertinence finale diffère de la proximité par le sens, la recherche directe affiche l'ordre final et conserve les valeurs et le libellé de proximité. Le diagnostic reproduit les sources reçues par le RAG. |
| AC-6 | Pour chacune des trois situations, reclasseur indisponible, en retard ou résultat incomplet, la recherche directe et le RAG retrouvent l'ordre hybride des passages autorisés. Le journal technique signale le retour à cet ordre et ses entrées excluent le texte de la recherche. |
| AC-7 | Une recherche sans passage rend la liste vide et l'issue RAG habituelle, sans appel au reclasseur ni au modèle de conversation. |
| AC-8 | Sur le jeu v3, deux exécutions du classement produisent le même ordre. Le rapport de niveau 2 compare la 010 à la 007 et à la référence, donne les effectifs et les rangs avant et après et détaille les gains et pertes dans la partie de contrôle. Les seuils sont un rappel@8 d'au moins 47/49 et un MRR d'au moins 0,856 sur les questions communes, ainsi qu'un rappel@1 d'au moins 8/10 dans la catégorie « références exactes » de la v3. |
| AC-9 | Sur le poste d'évaluation, la mesure relève la mémoire de pointe et la latence avec et sans reclassement. Elle indique la médiane, le p95, le nombre de candidats et le nombre de recherches revenues à l'ordre hybride. Le rapport précise si le budget défini au plan est tenu. |

## Exigences non fonctionnelles

- **Droits et confidentialité.** Les contrôles de fuite et d'injection structurelle restent à zéro sur les campagnes exécutées. Les réglages du modèle de conversation, les citations et les protections du texte affiché continuent de s'appliquer.
- **Ressources.** Le plan fixe le délai maximal du reclassement et le budget mémoire du modèle à partir d'une mesure de la recherche hybride sur le poste, avec le service d'embeddings actif. La suite ordinaire reste exécutable avec des modèles factices.
- **Reproductibilité.** Les rapports identifient le modèle de reclassement et sa version, la profondeur des candidats et la politique d'indisponibilité. Les comparaisons reposent sur le même corpus, les mêmes passages indexés et le même périmètre d'accès.

## Périmètres suivis séparément

La contextualisation des passages relève de la 011. Les agents et leur configuration relèvent des specs 008 et 009. La reprise éventuelle de la campagne de niveau 3 de la 007 reste suivie dans T023. Le reclassement réutilise les passages et les embeddings existants.

## Décisions validées le 21 décembre 2026

1. **Q1 — Surface utilisateur.** Un même ordre de pertinence s'applique à la recherche directe et au RAG. Cela permet de confronter ce que la personne voit aux passages reçus par son agent.
2. **Q2 — Indisponibilité.** Un reclasseur indisponible, trop lent ou incomplet déclenche le retour à l'ordre hybride des passages autorisés. Un événement technique le signale à l'opérateur.
3. **Q3 — Critères de gain.** La mesure doit atteindre 47/49 dans les huit premiers et un MRR d'au moins 0,856 sur les questions communes. La catégorie « références exactes » de la v3 doit garder au moins 8/10 au rappel@1. Les gains et pertes de la partie de contrôle sont rapportés séparément.
4. **Q4 — Ressources et validation réelle.** La mesure de clôture de la 010 est une campagne locale de niveau 2. Le plan mesure d'abord la recherche hybride sur le poste, puis fixe le délai maximal et le budget mémoire avant validation. Une éventuelle campagne de niveau 3 demande un accord distinct.
