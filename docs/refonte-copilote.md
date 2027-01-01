# Refonte « copilote » : où va chaque demande

Source : le prompt 02 de l'utilisateur (2026-12-31), « Refonte UX/UI, création d'agents par conversation et outils connectés ». Ce document dit, demande par demande, ce qui existait déjà et la spec qui traite le reste.

**Parcours qui guide tout** : une commerçante ouvre Forge sur son téléphone, écrit « Je veux savoir ce que j'ai vendu cette semaine », joint son fichier, obtient un total vérifiable, puis garde un assistant qui saura refaire ce travail.

## Les specs, dans l'ordre

| Spec | Ce qu'elle livre |
|---|---|
| [046](../specs/046-ecrans-plus-simples/spec.md) | Écrans de gestion simplifiés, un seul style (faite) |
| [047](../specs/047-lire-un-fichier-tout-de-suite/spec.md) | Lire un fichier joint tout de suite, sans l'indexer ; le garder seulement si on le demande (faite) |
| [048](../specs/048-calculer-sur-un-fichier-joint/spec.md) | Calculer sur un fichier joint, lignes comptées et écartées visibles ; lire la photo d'une page (faite) |
| [049](../specs/049-creer-son-assistant-en-discutant/spec.md) | Créer un assistant en discutant, l'essayer, « Fais-en un assistant » (faite) |
| [050](../specs/050-accueil-et-menu/spec.md) | Accueil guidé, menu, téléphone, dictée, [registre des anomalies](audit/registre-des-anomalies.md) (faite) |
| [051](../specs/051-applications/spec.md) | « Applications » : catalogue, états réels, données publiques de data.gouv.fr (faite) |
| [052](../specs/052-bases-de-donnees/spec.md) | PostgreSQL et Supabase, en lecture seule ; [guide](bases-de-donnees.md) (faite) |
| [053](../specs/053-fichier-externe/spec.md) | Prendre un fichier de Google Drive sans l'indexer, « Relire la source » (faite) |
| [054](../specs/054-registre-mcp/spec.md) | Registre MCP officiel, états des serveurs, [démonstration et bilan](demonstration.md) (faite) |
| [055](../specs/055-applications-avec-une-cle/spec.md) | Brancher une application avec une clé : onze applications, serveurs MCP officiels (faite) |
| [056](../specs/056-se-connecter-avec-son-compte/spec.md) | Se connecter à une application avec son compte : quatorze applications, dont Slack, Notion, Jira, Trello, HubSpot (faite) |
| [057](../specs/057-outils-des-vrais-serveurs/spec.md) | Les outils des vrais serveurs : premier essai réel, avec Notion (en cours) |
| 058 et suivantes | Les autres familles d'intégrations, une par une, quand un compte ou une licence existe (Microsoft 365, BigQuery…) |

## Demande par demande

| Demande du prompt | Déjà là | Reste, et où |
|---|---|---|
| §2 Audit et registre des anomalies | Audit de la 046 (C1 à C14) | Registre complet : 050 |
| §3 Première page, trois choix, questions courtes | Discussion ouverte sur « Forge » (040), choix du mode (038) | 050 |
| §3 Vrai agent créé, brouillon, essai, pas de doublon | Agents configurés (009), brouillon et essai (015) | Création dans la conversation : 049 |
| §3 « Fais-en un assistant » | Mission en méthode (039) | Depuis une réponse : 049 |
| §3 Photo d'un cahier, valeur peu lisible corrigée | OCR d'image à l'indexation (004) | 048 |
| §3 Dictée et lecture à voix haute | Rien | 050, avec ce que le navigateur sait faire |
| §4 Identité visuelle | Charte de Forge (009, 016) : noir, blanc, rouge. Le prompt demande de la garder quand elle existe | Rien à remplacer |
| §4 Navigation, téléphone | Menu et tiroir (016, 046) | 050 |
| §4 Rendu des réponses (prompt 01) | 025, 026, 027, 028 | Rien |
| §5 Lecture immédiate, conservation choisie | Fichiers joints (017), **toujours indexés** : problème confirmé dans le code | 047 |
| §5 Consulter la version à jour d'une source connectée | Drive relu en direct (006) | 053 |
| §6 Catalogue « Applications » | Serveurs MCP d'un administrateur (024, 044), Drive, Gmail, Agenda | 051 |
| §7 Passerelle MCP, adresses vérifiées, confirmation | Client MCP, liste d'hôtes, empreintes, confirmation par appel (ADR-0020) | Sources de données : 052 ; registre officiel, états : 054 |
| §8 Scénarios de preuve | Tests d'isolation, d'injection, de droits | Un tableau de preuves par spec |
| §9 Matrice des connecteurs, démonstration | Rien | Matrice : 051, complète en 054 ; démonstration : 054 |

## Ce qui demandera l'utilisateur

- Un appel à un vrai modèle, un vrai compte Google, Supabase ou autre, et tout téléchargement de modèle.
- Un essai avec de vraies personnes débutantes : [protocole](demonstration.md#essai-avec-de-vraies-personnes) livré, essai à faire.
