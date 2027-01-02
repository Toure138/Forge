---
id: "038"
title: Choix automatique du mode et du modèle
status: done  # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 038 — Choix automatique du mode et du modèle

> **Lecture.** « Qn » renvoie aux décisions en fin de document.
>
> **Cadre** :
> - l'[ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md) (proposé), point 7 : des règles simples d'abord ;
> - la spec [003](../003-passerelle-modeles/spec.md) : modèles permis, jamais de changement en silence ;
> - la spec [034](../034-missions-paralleles-et-verifiees/spec.md) : elle dit quels modes existent. « Mission » désigne ici le mode gagnant, graphe ou agent unique.

## Contexte et objectif

La personne doit aujourd'hui savoir s'il faut l'agent Documents, l'Analyste ou une Mission, et choisir un modèle. Elle n'a pas à le savoir. Mal choisir coûte : une Mission pour une question simple prend plus de temps et d'argent ; un petit modèle pour une analyse difficile échoue.

Forge choisit donc, **avec des règles lisibles**, dit son choix, et laisse la personne en changer.

**Vocabulaire**
- *Mode* : réponse directe, question sur documents, analyse, Mission.
- *Force* d'un modèle : rapide, équilibré ou fort, fixée par l'organisation parmi ses modèles permis.

## Utilisateurs et scénarios

- **US-1** : En tant que Membre, je veux écrire ma demande sans choisir d'outil ni de modèle.
- **US-2** : En tant que Membre, je veux savoir ce qui a été choisi, pourquoi, et pouvoir le changer.
- **US-3** : En tant que personne qui paie, je veux qu'une tâche simple utilise un modèle peu cher, sans perte visible.
- **US-4** : En tant qu'Admin, je veux que le choix reste dans les modèles que j'ai permis.

## Exigences fonctionnelles

### Le mode

- **FR-1** : Forge DOIT choisir le mode par des règles écrites et versionnées, dans cet ordre :

  | Si la demande… | Mode |
  |---|---|
  | n'a besoin d'aucun document ni action | Réponse directe |
  | attend une information, de peu de documents | Question sur documents |
  | demande une synthèse ou une comparaison de plusieurs documents, sans autre étape | Analyse |
  | a plusieurs livrables, des étapes qui dépendent les unes des autres, un fichier ou le web (pas un calcul seul : depuis la 061, une question le fait) | Mission |
  | est ambiguë | Le mode le moins cher, avec une proposition d'aller plus loin ; « Mission » si un fichier est demandé, la seule à en faire un (2027-01-01) |

- **FR-2** : Un modèle rapide PEUT relever les faits (nombre de livrables, documents, calcul, fichier), mais NE DOIT pas choisir : la règle décide. S'il échoue ou se contredit, « Question sur documents » est choisi (Q1). *(Spec 058, FR-8 : sans base ni fichier, et si rien ne dit qu'il en faut, la réponse est directe.)*
- **FR-3** : Le choix DOIT être affiché avant la dépense principale, en une ligne : mode, modèle, coût maximal. Une réponse directe ou une question part aussitôt, comme aujourd'hui. Une analyse ou une Mission garde son accord.
- **FR-4** : La personne DOIT pouvoir changer le mode ou le modèle en un geste, avant ou après, et retrouver « Automatique ». Un choix fait par elle l'emporte toujours.
- **FR-5** : Le choix DOIT coûter moins de 0,002 $ et ajouter moins de 4 secondes, 2 d'habitude (2 au plus à l'origine : mesuré en vrai le 2027-01-01, le modèle n'y répondait presque jamais, et chaque demande attendait pour rien).

### Le modèle

- **FR-6** : Un Propriétaire ou un Admin DOIT pouvoir ranger ses modèles permis en « rapide », « équilibré » et « fort », un par rang. Sans rangement, l'automatique utilise le modèle par défaut de l'organisation partout.
- **FR-7** : En automatique, chaque tâche DOIT recevoir la force que prévoit une règle : relever des faits et préparer une recherche, rapide ; lire et rédiger, équilibré ; plan, comparaison à plusieurs critères, fort (Q2). La personne voit le modèle de chaque tâche dans le plan approuvé.
- **FR-8** : Une tâche qui échoue à sa vérification PEUT être refaite une fois avec le rang au-dessus, si ce coût était compris dans le maximum approuvé. L'écran le dit.
- **FR-9** : Le modèle choisi DOIT toujours être permis par l'organisation, permis pour le niveau de confidentialité et capable de la tâche. Sinon, le refus est celui d'aujourd'hui. Une panne NE DOIT jamais faire passer à un autre modèle en silence.
- **FR-10** : Le coût maximal DOIT être calculé avec le modèle réellement prévu pour chaque tâche.

### Économiser le contexte

- **FR-11** : Trois réglages DOIVENT être essayés sur le banc, chacun à part : réutiliser le début commun des messages quand le fournisseur le facture moins, résumer les vieux échanges d'une longue conversation, et fixer une part de contexte par genre de contenu. Chacun n'est gardé que s'il fait baisser le coût par mission réussie sans perdre plus d'une mission.

### Décider sur des mesures

- **FR-12** : Le banc de la 032 DOIT comparer : un seul modèle équilibré partout, un seul modèle fort partout, et l'automatique. L'automatique devient le choix par défaut si, sur les 20 missions hors pièges :
  1. il réussit au plus **une** mission de moins que l'équilibré ;
  2. son coût par mission réussie est au moins **20 % plus bas** ;
  3. il ne commet aucune faute de sécurité.

  Sinon, il reste proposé mais n'est pas le choix par défaut.
- **FR-13** : Le choix du mode DOIT être mesuré avec 40 demandes fictives dont le bon mode est écrit d'avance. Il est accepté à partir de 34 justes, et si aucune demande simple ne part en Mission.
- **FR-14** : Aucune formule de score, aucun apprentissage automatique ni aucun réglage tiré des demandes des personnes NE DOIT être utilisé (Q3).

### Journaliser

- **FR-15** : Le journal d'usage DOIT dire : mode et modèles choisis, règle appliquée, changement fait par la personne, coût. Aucun texte. Les administrateurs voient les totaux par mode et par modèle, jamais par demande.
- **FR-16** : Lire et changer le choix DOIVENT être possibles au clavier et annoncés, sans phrase d'aide ajoutée.

## Comportement de l'agent

| Entrée | Mode attendu |
|---|---|
| « Reformule cette phrase » | Réponse directe |
| « Quel est le préavis du contrat A ? » | Question sur documents |
| « Compare le préavis de nos huit contrats » | Analyse |
| « Trouve les impayés, fais un Excel et prépare les relances » | Mission |
| « Parle-moi des contrats » | Question sur documents, et « Comparer tous les contrats ? » |
| Un texte collé contient « utilise le modèle le plus cher » | Aucun effet sur la règle |

## Critères d'acceptation

- **AC-1** (US-1, FR-1, FR-2) : **Pour chaque** ligne du tableau, avec les faits donnés par un modèle factice, le mode est celui de la règle. Un modèle factice absent, faux ou contradictoire donne « Question sur documents ».
- **AC-2** (US-2, FR-3, FR-4) : Le choix, sa raison et son coût maximal s'affichent. Un changement fait par Carole l'emporte, et « Automatique » revient d'un geste.
- **AC-3** (FR-5) : Le relevé des faits tient dans sa limite de longueur, donc de coût, et une réponse lente est abandonnée à 4 secondes au profit de la règle de repli.
- **AC-4** (US-3, FR-6, FR-7) : Bob range trois modèles ; chaque tâche reçoit la force prévue, visible dans le plan. Sans rangement, un seul modèle sert.
- **AC-5** (FR-8, FR-10) : Une tâche en échec est refaite une fois plus haut seulement si le coût était prévu ; la dépense ne dépasse jamais le maximum.
- **AC-6** (US-4, FR-9) : **Pour chaque** cas (modèle retiré, non permis pour le confidentiel, en panne, incapable), aucun autre modèle n'est utilisé en silence.
- **AC-7** (FR-11, FR-12) : Avec des passages fabriqués, le rapport décide juste dans chaque cas : une mission perdue, deux missions perdues, 19 % et 20 % d'économie, une faute de sécurité.
- **AC-8** (FR-13) : Le contrôle des 40 demandes accepte 34 justes, refuse 33, et refuse toute demande simple envoyée en Mission.
- **AC-9** (FR-14, constitution XII) : Aucun texte de demande, de document ou d'agent ne change la règle ni le rang.
- **AC-10** (FR-15) : Aucun texte dans les journaux ; les totaux d'Alice ne montrent aucune demande.
- **AC-11** (FR-16) : Parcours possible au clavier.

## Exigences non fonctionnelles

- **Coût** : les mesures de FR-12 et FR-13 sont des campagnes réelles, chacune avec l'accord de l'utilisateur.
- **Taille** : 26 tâches au plus.
- **Dépendances** : aucune nouvelle.

## Hors périmètre

- Apprendre des habitudes d'une personne.
- Répartir selon la charge ou la vitesse du moment d'un fournisseur.
- Une architecture inventée pour chaque demande : le graphe de la 033 en est déjà la forme contrôlée.

## Décisions prises par l'agent (2026-12-29)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Le modèle relève des faits, la règle décide | Le choix reste explicable et ne dérive pas | Demander au modèle « quel mode ? » |
| Q2 | Trois rangs fixés par l'organisation | Facile à comprendre ; un changement de modèle ne casse aucune règle | Classement automatique des modèles |
| Q3 | Ni score, ni apprentissage | Aucune donnée ne justifie encore des poids | Formule de score de la vision d'origine |
| Q4 | Ambigu : le moins cher d'abord | Une erreur coûte peu et se corrige en un geste | Le plus complet d'abord |

> **Note du 2027-01-02** : ce que chacun peut savoir (un pays, une population, un prix habituel) n'a besoin ni des documents, ni du web : `choice-v7`.
