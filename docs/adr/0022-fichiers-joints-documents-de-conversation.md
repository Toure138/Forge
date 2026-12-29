# ADR-0022 — Fichiers joints : des documents de conversation dans les tables de la 004, isolés par personne jusque dans la base

**Statut** : accepté le 26 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 26 décembre 2026  
**Spec** : [017](../../specs/017-fichiers-joints/spec.md)  
**Amende** : [ADR-0003](0003-persistance-et-contexte-de-securite.md), point 3 et « Conséquences » (liste fermée des fonctions `SECURITY DEFINER` : une de plus, deux redéfinies) ; [ADR-0005](0005-ingestion-stockage-et-conversations.md), décisions 1 à 3 (un document appartient à une base **ou** à une conversation) ; [ADR-0021](0021-historique-suppression-reelle-et-expiration.md), point 3 (l'expiration supprime aussi les conversations restées sans question).

## Contexte

La 017 permet de joindre un fichier à une conversation avec `rag` ou un agent configuré. Le fichier est lu, découpé, vectorisé et cherché comme un document déposé, mais il n'appartient à aucune base, n'est lisible que par son auteur, dans sa conversation, et disparaît avec elle.

Faits vérifiés le 26 décembre 2026 dans le code (`backend/app`, migrations 0004 à 0018, plans 014, 023 et 024) :

- **C1.** La chaîne de lecture tient dans `documents`, `ingestion_jobs` et `chunks` : réservation par `app_claim_ingestion_job` (propriété de `forge_dispatcher`), `jobs.start`, lecture dans le processus isolé, `jobs.write_result` (passages et termes de recherche en une transaction), `jobs.fail`, balayage des originaux orphelins (`worker.sweep_orphans`, qui lit `documents` sous `forge_worker`). Rien de ces étapes ne lit `knowledge_base_id`, sauf pour le recopier dans `chunks` et dans l'entrée d'audit d'un contenu dangereux.
- **C2.** Sur `documents` et `chunks`, la politique de `forge_app` ne regarde que l'organisation ; les droits sur les bases sont filtrés dans chaque requête (`search._citable_chunks` : `knowledge_base_id IN` bases dont la personne est membre, et bases demandées). Toute lecture qui passe par une base (recherche directe, Analyste, workflows, évaluations, statistiques des bases, citations) exige donc `knowledge_base_id IN (...)` : une ligne dont la base est `NULL` n'y entre jamais.
- **C3.** Les clés étrangères composites sont `MATCH SIMPLE` : une ligne dont une colonne de la clé est `NULL` n'est pas contrôlée. La clé `chunks (organization_id, knowledge_base_id, document_id)` ne protégerait plus un passage sans base.
- **C4.** Le plafond de stockage de l'organisation (004, FR-18) est la somme de `documents.size_bytes` de l'organisation, lue par `forge_app`. Si les fichiers joints ne sont visibles que de leur auteur, `forge_app` ne peut plus faire cette somme.
- **C5.** Le journal d'usage d'une question (`agent.run`, détail `document_ids`) est lisible par les administrateurs (`audit:read`).
- **C6.** Le balayage des orphelins ne retire un fichier que s'il a plus d'une heure (`ORPHAN_MIN_AGE`), toutes les dix minutes.

## Décision

1. **Un fichier joint est une ligne de `documents`, rattachée à une conversation au lieu d'une base.**
   - `documents` : `knowledge_base_id` devient facultatif ; `conversation_id` et `attachment_level` (`standard`, `confidential`) s'ajoutent. CHECK : exactement l'un de `knowledge_base_id` et `conversation_id` ; `attachment_level` présent si et seulement si `conversation_id` l'est ; un fichier joint a un `uploaded_by` (son auteur) et aucun fichier Drive.
   - Clé `(organization_id, uploaded_by, conversation_id)` vers `conversations (organization_id, user_id, id)` `ON DELETE CASCADE` : supprimer une conversation, quelle qu'en soit la cause (014), supprime ses fichiers ; un fichier n'est jamais dans la conversation d'une autre personne.
   - Doublons (FR-8) : index uniques partiels `(conversation_id, name_key)` et `(conversation_id, sha256)`, jamais comparés hors de la conversation.
   - `chunks` : `knowledge_base_id` facultatif ; `conversation_id` et `user_id` s'ajoutent, présents ensemble, pour un passage de fichier joint seulement. Clé `(organization_id, user_id, conversation_id, document_id)` vers `documents (organization_id, uploaded_by, conversation_id, id)` `ON DELETE CASCADE` (C3).
2. **Isolation par personne dans la base.** La politique `app_org_isolation` de `forge_app` sur `documents` et `chunks` devient : même organisation **et** (ligne d'une base **ou** ligne de la personne courante), en `USING` et en `WITH CHECK`. Pour une ligne de base, rien ne change. `forge_worker` garde sa politique d'organisation : il lit et indexe le fichier sous l'organisation du travail, comme un document (FR-25).
3. **Une seule recherche.** L'ensemble admissible de `search` devient : les passages des bases demandées et lisibles (inchangé) **ou** ceux des fichiers joints prêts de la conversation, de la personne, filtrés dans la même requête. Les deux classements et la fusion ne changent pas. Les autres lectures (C2) restent sur leurs bases et ne voient donc jamais un fichier joint.
4. **Les fichiers joints passent devant.** `ingestion_jobs.for_attachment` (posé par l'API) ; `app_claim_ingestion_job` est redéfinie, même signature : fichiers joints, puis documents des bases, puis rafraîchissements de contexte.
5. **Plafond de l'organisation par une fonction.** `app_organization_attachment_bytes()`, `SECURITY DEFINER`, propriété de `forge_expiry`, `EXECUTE` pour `forge_app` : la somme des tailles des fichiers joints de l'organisation **active**, un seul nombre, jamais rendu au client (il ne sert qu'à décider « espace plein »). `forge_expiry` reçoit une politique `FOR SELECT` sur `documents` limitée à l'organisation active et aux fichiers joints, et les colonnes `organization_id`, `conversation_id`, `size_bytes`.
6. **Conversation sans question supprimée après 24 heures** (FR-4). `conversations.unasked_until` : posé à `now + 24 h` à la création par un dépôt et repoussé à chaque dépôt tant qu'aucune question n'est enregistrée ; effacé avec la première question enregistrée. `app_expire_conversations` (ADR-0021) est redéfinie avec une échéance de plus : `(p_cutoff, p_now, p_limit)` supprime aussi les conversations dont `unasked_until <= p_now`. `forge_expiry` lit en plus `unasked_until`, jamais un titre ni un contenu.
7. **Les originaux.** Même dossier et même nom (identifiants) que les documents : `ORIGINALS_DIR/<organisation>/<document>`. Une suppression par l'API (fichier, conversation, « Tout supprimer ») efface les originaux après le commit ; l'expiration et le départ, faits par une fonction qui ne rend qu'un nombre, les laissent au balayage des orphelins (C6).
8. **Rien pour les administrateurs.** Aucune entrée d'audit d'organisation pour un fichier joint (dépôt, refus de contrôle, contenu dangereux, suppression) ; le détail `document_ids` du journal d'usage ne garde que les documents des bases (C5).

## Options écartées

| Option | Raison |
|---|---|
| Tables à part (`attachments`, `attachment_chunks`, file de travail à part) | Isolation aussi bonne, mais il faudrait doubler la réservation, la lecture, l'écriture des passages, le balayage, les termes de recherche et réécrire la recherche en union de deux tables : plus de 10 tâches de plus, et deux chaînes de lecture à garder d'accord (C1) |
| `documents` réutilisée avec la politique d'organisation seule, filtre de la personne dans le code | Contraire à FR-25 et à la constitution X : une requête sans filtre de l'API montrerait les fichiers des autres membres |
| Une base personnelle cachée par personne | Les règles des bases (membres, Propriétaire, administrateurs non membres, statistiques, Drive) devraient toutes l'exclure une à une ; une seule omission fait fuir un fichier |
| Compter le plafond sans les fichiers joints des autres | Le plafond de l'organisation ne tiendrait plus (spec, FR-7) |
| Un compteur d'octets tenu par l'API | Une suppression par cascade (expiration, départ) ne le décompterait pas |
| Une fonction de plus pour les conversations sans question | La même fonction d'expiration suffit, avec une échéance de plus ; la liste fermée ne grandit pas |
| Nouveau rôle propriétaire de la fonction de comptage | Un rôle de plus dans le script d'initialisation ; `forge_expiry` ne lit déjà que des métadonnées de conversation, jamais de contenu |

## Conséquences

- **Plus facile** : lecture isolée, limites, contenu dangereux, termes de recherche, rafraîchissement de contexte, balayage et suppression par cascade servent aux fichiers joints sans code nouveau ; la recherche garde un seul classement.
- **Plus difficile** : `Passage.knowledge_base_id` et la référence d'une citation peuvent être vides ; chaque lecture qui joint `chunks` à `documents` sur `knowledge_base_id` doit joindre sur l'identifiant du document. La liste blanche des fonctions `SECURITY DEFINER` gagne une entrée (`app_organization_attachment_bytes`) et en change deux (`app_claim_ingestion_job`, `app_expire_conversations`).
- **À surveiller** :
  - toute nouvelle lecture de `documents` ou `chunks` qui ne passe pas par une base doit dire pourquoi elle peut voir les fichiers joints de la personne courante ;
  - un original effacé par l'expiration ou le départ reste sur le disque jusqu'au balayage (au plus une heure et dix minutes après son dépôt, dix minutes au-delà sinon), illisible par toute route ;
  - le worker doit tourner pour que les conversations sans question soient supprimées (spec, H2).

**Amendement du point 5 (ADR-0023, spec 028).** Le volume d'une personne et celui de l'organisation
comptent aussi les aperçus (`documents.preview_bytes`). `forge_expiry` lit cette colonne de plus.
