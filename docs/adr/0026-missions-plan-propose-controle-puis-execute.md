# ADR-0026 — Missions : le modèle propose un graphe de tâches, le code le contrôle et l'exécute

**Statut** : accepté le 29 décembre 2026 (consigne de l'utilisateur : tout implémenter)  
**Date** : 29 décembre 2026  
**Vision complète** : [Missions, la vision et sa place dans Forge](../missions-vision.md), qui reprend chaque idée d'origine et dit où elle va  
**Specs** : 032 à 045, toutes écrites ; voir « Ordre des travaux »  
**Amende** : [ADR-0013](0013-workflows-assembles-par-blocs.md), point 3 (une suite simple d'étapes) et l'option écartée « un seul agent autonome qui décide de tout », pour les Missions seulement. Les workflows ne changent pas.

## Contexte

L'utilisateur veut un système agentique généraliste : comprendre une demande complexe, la planifier, mobiliser les bonnes compétences et vérifier le résultat.

État de Forge au 29 décembre 2026 :

- **Déjà là** : un modèle qui propose un plan contrôlé par le code (021), un moteur d'étapes (018), un accord humain sur un plan (012), un coût maximal tenu (012, 013), des droits relus à chaque étape, des outils externes approuvés (024).
- **Manque** : un plan est une liste de 2 à 6 étapes, sans dépendances ni parallélisme. Il ne se révise pas. Rien ne compare le résultat à l'objectif. Aucun agent ne sait calculer, produire un fichier Word ou Excel, ni chercher sur le web. L'agent `assistant` planifie et délègue, mais n'a qu'un outil propre : l'heure.
- **Contraintes** : constitution IV, XI et XII. Un agent qui lit des documents privés n'a aucun moyen de les faire sortir sans accord humain.

Ce que disent les publications, lues en résumé seulement :

- plusieurs agents aident sur des tâches qui se parallélisent et nuisent sur des tâches qui s'enchaînent ([Google Research, 180 configurations](https://arxiv.org/abs/2512.08296)) ;
- composer un agent à la demande ([AOrchestra](https://arxiv.org/abs/2602.03786)) et choisir entre un et plusieurs agents ([BiCSRouter](https://aclanthology.org/2026.findings-acl.947.pdf), [AdaptOrch](https://arxiv.org/abs/2602.16873)) sont déjà étudiés.

Plusieurs agents ne sont donc pas un but : il faut prouver, sur nos missions, qu'ils font mieux qu'un seul.

## Décision

1. **Une Mission est un graphe de tâches, sans cycle, enregistré comme une donnée.** Une tâche désigne une **capacité** choisie dans un registre fermé, ses consignes, son modèle, ses limites, les tâches dont elle dépend et ce qu'elle doit rendre. Un « agent spécialisé » n'est rien d'autre : une tâche ainsi réglée, qui disparaît avec la Mission.
2. **Quatre rôles, jamais confondus** : le modèle **propose** le graphe ; le code le **contrôle** en entier (capacités, dépendances, droits, modèles permis, circulation des données, coût maximal) ; la personne l'**approuve** avec son coût maximal ; le code l'**exécute**. Un modèle ne donne jamais un accord, n'ajoute jamais une capacité et n'écrit jamais de code exécuté par Forge.
3. **Un registre unique des capacités**, écrit en code et testé. Chacune déclare ses entrées, ses sorties, la permission exigée, le calcul de son coût maximal, et si elle **fait sortir** des données de Forge. Les blocs des workflows y entrent ; il n'y a pas deux listes. Un taux de réussite n'y figure que s'il a été mesuré.
4. **Les données privées sont suivies dans le graphe.** Chaque résultat porte une étiquette : a-t-il touché des données privées, et à quel niveau (standard, confidentiel). Une tâche hérite de l'étiquette la plus stricte de ses entrées. Une tâche qui fait sortir des données et dont une entrée est privée attend l'accord de la personne, qui voit **le texte exact** envoyé. Une entrée **confidentielle** ne sort jamais, même avec accord, comme pour l'envoi vers Google (022) ; seule exception, rendre à un serveur externe confidentiel ses propres données, avec accord (044). Un plan révisé par un modèle qui a lu des données privées porte la même étiquette : sinon, la révision servirait à les faire sortir.
5. **La révision du plan est bornée** : deux au plus, avec les mêmes bases, les mêmes capacités et le même coût maximal. Au-delà, ou pour toute nouvelle sortie de données, il faut un nouvel accord. Une tâche réussie n'est pas refaite. Relancer la même demande après un échec n'est pas une révision.
6. **La vérification est d'abord déterministe** : forme, sources, nombres retrouvés ou recalculés, éléments demandés. L'avis d'un modèle peut signaler un doute, jamais déclarer seul une Mission réussie. Un résultat incomplet est montré comme tel, avec ce qui manque.
7. **Le choix du mode commence par des règles simples** (réponse directe, agent unique ou graphe). Une formule de score n'est introduite qu'avec des poids tirés de mesures.
8. **Mesurer avant de construire.** Le banc d'essai (032) vient en premier. Il mesure ce qui existe et un agent unique, le **témoin**.
9. **Règle d'arrêt.** À la fin de la 034, les Missions sont comparées au témoin selon la règle chiffrée de la 032 (FR-17). Si elles ne font pas mieux, le graphe est abandonné, l'agent unique est retenu et seules les capacités (035 à 037) continuent. **État au 30 décembre 2026** : la 034 est écrite, la comparaison n'est pas faite. Elle demande une campagne réelle, donc l'accord de l'utilisateur ; d'ici là, les Missions restent coupées par défaut et la suite (035 et après) avance sans attendre, à sa demande.
10. **Aucune infrastructure nouvelle** : LangGraph dans le processus de l'API, Postgres, le worker. Les règles des ADR-0014 à 0016 restent : l'accord et la pause sont en base, aucune note ni aucun passage n'est conservé, une exécution dure 30 minutes au plus. Des Missions plus longues, ou qui survivent à un arrêt du serveur, demanderont leur propre ADR.
11. **Un seul agent pour la personne** (demande de l'utilisateur, 29 décembre 2026). Elle parle à un seul interlocuteur, « Forge », dans une seule discussion. C'est lui qui choisit entre répondre, chercher, analyser, lancer un workflow ou préparer une Mission. Le reste (modes, tâches, modèles) se passe derrière, visible à la demande. Ce que l'on fait dans Forge (lancer un workflow, créer un agent, déposer un résultat dans Google Docs) devient des capacités du registre, **avec les droits de la personne et jamais plus** : l'agent ne pilote que ce qu'elle pourrait faire elle-même. Donner des droits, changer les membres, les limites de dépense ou les règles de modèles, et supprimer restent des gestes de la personne.

## Ordre des travaux

| Spec | Contenu |
|---|---|
| **[032](../../specs/032-banc-d-essai-des-missions/spec.md)** | Banc d'essai et témoin |
| **[033](../../specs/033-missions-plan-en-graphe/spec.md)** | Registre des capacités, plan en graphe proposé, contrôlé, approuvé, puis exécuté une tâche à la fois, en lecture seule |
| **[034](../../specs/034-missions-paralleles-et-verifiees/spec.md)** | Tâches en parallèle, vérification, révision bornée ; **puis règle d'arrêt** |
| **[035](../../specs/035-calculs-exacts-et-excel/spec.md)** | Calculs exacts sur des tableaux, par une liste fermée d'opérations, et fichier Excel |
| **[036](../../specs/036-rapports-word-et-powerpoint/spec.md)** | Rapports Word et PowerPoint |
| **[037](../../specs/037-recherche-web/spec.md)** | Recherche web, avec le point 4 ; un ADR |
| **[038](../../specs/038-choix-du-mode-et-du-modele/spec.md)** | Choix automatique du mode et du modèle, réglé sur le banc |
| **[039](../../specs/039-mission-reussie-en-methode/spec.md)** | Mission réussie enregistrée comme méthode : un plan figé, lancé et partagé comme un workflow (020) |
| **[040](../../specs/040-agent-unique/spec.md)** | L'agent unique : une seule discussion, et les actions de Forge comme capacités |
| **[044](../../specs/044-connecteurs-comme-capacites/spec.md)** | Gmail, Agenda, Google Docs et outils externes dans l'agent unique ; un ADR, qui amende l'ADR-0020 |
| **[041](../../specs/041-envoyer-un-courriel/spec.md)** | Envoyer des courriels depuis son propre Gmail, chaque lot confirmé ; un ADR, qui amende l'ADR-0019 |
| **[045](../../specs/045-envois-selon-une-regle/spec.md)** | Envois automatiques selon une règle étroite approuvée d'avance ; amende la constitution (IV), donc **accord explicite de l'utilisateur** |
| **[042](../../specs/042-copilote-navigateur/spec.md)** | Copilote dans le navigateur : le même agent, à côté de la page ouverte ; il la lit quand la personne pose une question. Lecture seule, avec un ADR |
| **[043](../../specs/043-copilote-agit-sur-la-page/spec.md)** | Le copilote agit sur la page (remplir, cliquer), chaque action sensible confirmée ; un ADR |

Chaque spec reste sous 30 tâches et a sa propre validation. La [029](../../specs/029-lire-son-agenda/spec.md) (Agenda) précède la 044. L'ordre 035 à 037, et celui de 040, 041 et 044, peuvent changer ; la 043 suit la 042, la 045 suit les 039 et 041. **La 042 passe en premier**, au choix de l'utilisateur : en lecture seule, elle ne dépend pas des Missions. Elle rejoindra l'agent unique à la 040.

Plus tard, sans numéro, si le besoin est démontré : code dans un bac à sable, base de données externe, navigation web, images et audio, mémoire des missions passées, préférences personnelles, recherche dans un grand registre de capacités, Missions longues.

## Options écartées

| Option | Pour | Contre |
|---|---|---|
| Un nouveau projet, `universal-agentic-engine` | Page blanche ; code de recherche séparé | Refaire droits, isolation, budgets, documents et citations, qui sont la partie difficile |
| `create_deep_agent`, avec sous-agents et outils libres | Souple, déjà installé (`assistant`) | Le modèle décide du nombre d'appels ; ni coût maximal, ni circulation des données contrôlés avant de partir (ADR-0014) |
| Une équipe d'agents permanents (Research, Coding, Browser, DevOps…) | Facile à présenter | Chacun est surtout un jeu d'outils ; ceux de code et de navigation demandent un bac à sable que Forge n'a pas |
| Un éditeur visuel de graphe | Contrôle total | Difficile pour un débutant ; la personne approuve un plan, elle ne le dessine pas |
| Choisir la stratégie par une formule de score | Élégant | Poids inventés tant que rien n'est mesuré |
| Temporal, Redis, Kubernetes | Exécutions longues, montée en charge | Trois services de plus sur un poste de 16 Go, sans besoin constaté (constitution VII) |
| Sept mémoires séparées | Complet sur le papier | L'état d'exécution, les conversations, les documents et les workflows enregistrés couvrent les besoins connus |
| Construire d'abord, mesurer ensuite | Résultat visible plus tôt | Aucun moyen de savoir si la complexité ajoutée sert |

## Conséquences

- **Plus facile** : ajouter une capacité, qui sert aux workflows et aux Missions ; expliquer un résultat, puisque le plan exécuté est celui qui a été approuvé.
- **Plus difficile** : suivre l'étiquette des données sans oubli. Un test devra parcourir tout le registre et refuser une capacité qui ne déclare pas si elle fait sortir des données.
- **Moins souple qu'un agent libre** : une demande imprévue peut exiger une capacité absente. La Mission le dit, au lieu d'improviser.
- **À surveiller** : le temps d'approbation, si les accords se multiplient ; deux moteurs, workflows et Missions, à ne pas maintenir pour toujours. La 034 dira s'ils se rejoignent.
- **Recherche** : la piste à étudier est l'orchestration adaptative **sous contraintes garanties** (droits de la personne, coût maximal, circulation des données privées). Sa nouveauté n'est pas établie : elle demande une vraie revue de littérature.
