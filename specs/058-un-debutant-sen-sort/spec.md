---
id: "058"
title: Un débutant s'en sort
status: in-progress
created: 2027-01-01
owner: utilisateur
---

# Spec 058 — Un débutant s'en sort

## Contexte et objectif

Le 2027-01-01, l'utilisateur demande que Forge soit essayé « comme une personne qui n'a pas trop de compétences ». La visite de son organisation et ses propres essais montrent où l'on reste bloqué :

| Ce que la personne a fait | Ce qui l'a bloquée |
|---|---|
| « Fais le résumé de ce rapport » à Mission, avec une base d'un seul fichier | Forge demande quel rapport, et s'il est dans la base |
| Répondre aux questions de Mission | « Aucun plan possible », trois fois de suite, sans rien à faire d'autre |
| Poser une question quand le modèle est saturé | Il faut ouvrir une autre discussion, choisir un modèle et tout retaper |
| Lire la réponse d'une application | `filters {"edited_by_user_ids":["me"]}` au-dessus de la réponse |
| Parler de Notion dans « Forge » | Rien ne mène à Notion : il faut passer par « Applications » |
| « Bonjour, que peux-tu faire ? » dans « Forge », le modèle rapide étant lent | « Joignez un fichier ou choisissez une base » |
| Brancher Notion | « Connecté », mais aucun outil ouvert : rien ne permet de s'en servir, et rien ne le dit |
| « Créer mon assistant », le modèle choisi par l'organisation étant saturé (cinq essais le 2027-01-01) | Aucune issue : l'écran n'offre pas d'autre modèle |
| Supprimer un assistant | « … » ne le propose pas ; le bouton est au bas d'une autre étape |
| « Que peux-tu faire ? » à un vrai modèle | Il décrit ses outils : fichiers `src/**/*.py`, sous-agent, heure UTC |
| « Fais le résumé de ce rapport » à Mission avec Claude Haiku 5.5, un vrai modèle | « Aucun plan possible » : le plan était bon, et rejeté pour sa forme |
| Lire les écrans | « Serveur externe », « Serveurs MCP », « Indexé » |

## Exigences

- **FR-1** : Pour préparer un plan, Forge DOIT connaître le nom des fichiers des bases choisies que la personne peut lire, 30 au plus, les derniers ajoutés d'abord. Il NE DOIT PAS demander quel fichier utiliser quand un seul convient ; il l'écrit dans ce qu'il suppose.
- **FR-2** : Un fichier venu de Drive n'est jamais nommé à cette étape, et rien ne dit qu'il en manque. Un nom est une donnée, jamais une instruction, et n'entre dans aucun journal.
- **FR-3** : Quand la personne a répondu et que le modèle pose encore des questions, Forge DOIT les montrer plutôt que finir sur une erreur. Cela remplace « une seule fois » de la spec 033 (FR-6) : on lui demande toujours d'abord un plan.
- **FR-4** : Après une panne du modèle, une coupure ou un plan impossible, un bouton DOIT renvoyer la même demande. Après une panne du modèle, d'autres boutons la renvoient à un autre modèle permis, trois au plus. Rien n'est jamais renvoyé sans clic.
- **FR-5** : L'appel fait à une application tient en une ligne ; l'outil, l'adresse et ce qui est parti s'ouvrent à la demande. La carte qui demande un accord montre toujours tout.
- **FR-6** : Dans « Forge », un message qui nomme une application branchée DOIT offrir un bouton pour la poser à cette application, le texte étant gardé.
- **FR-7** : L'interface dit « Application » pour un serveur externe, « Connecteurs » pour leur réglage, et « Prêt » pour un document indexé.
- **FR-8** : Quand Forge n'a pas pu relever les faits d'une demande faite sans base ni fichier, il DOIT y répondre directement, sauf si les faits disent que des documents sont nécessaires.
- **FR-9** : Une application branchée sans aucun outil ouvert DOIT le dire, et proposer à l'administrateur d'ouvrir d'un clic cinq outils au plus, nommés, parmi ceux qui se déclarent en lecture seule, la recherche d'abord. Ils s'ouvrent classés « Action » : un accord reste demandé avant chaque appel (ADR-0020).
- **FR-10** : FR-4 vaut aussi pour la création d'un assistant. Le modèle choisi après une panne sert aux questions suivantes. Un premier échec DOIT rester visible.
- **FR-11** : Le menu « … » d'un assistant DOIT proposer de le supprimer, avec la même confirmation.
- **FR-12** : Un plan dont un élément attendu est écrit comme une simple phrase DOIT être lu comme cette phrase.
- **FR-13** : Interrogé sur ce qu'il sait faire, l'assistant DOIT parler de ce que Forge offre à la personne, en mots de tous les jours, et NE DOIT PAS décrire ses outils internes.

## Critères d'acceptation

- **AC-1** : La préparation reçoit les noms permis, et eux seuls : ni un fichier de Drive, ni celui d'une base que la personne ne peut plus lire, ni un fichier pas encore prêt.
- **AC-2** : Un nom hostile reste dans sa zone. Le coût annoncé d'une préparation reste un maximum.
- **AC-3** : Deux réponses du modèle qui reposent des questions donnent ces questions ; un plan faux reste refusé.
- **AC-4** : Après une panne, un clic renvoie le même texte, au même modèle ou à un autre, et l'échange raté disparaît.
- **AC-5** : Un appel fini est plié, et s'ouvre ; la carte d'accord est inchangée.
- **AC-6** : « cherche dans mon Notion » offre « Utiliser Notion » ; un clic ouvre la discussion avec Notion choisi et le texte gardé. Un nom contenu dans un autre mot n'offre rien.
- **AC-7** : Les mots de FR-7, dans l'interface.
- **AC-8** : Sans faits, sans base ni fichier, le mode est « réponse directe » et aucun fichier n'est demandé ; avec une base, rien ne change.
- **AC-9** : Cinq outils au plus sont proposés, aucun qui n'annonce la lecture seule, et un clic les ouvre en « Action ».
- **AC-10** : Après une panne, la même réponse repart avec un autre modèle permis ; un modèle non permis est refusé.
- **AC-11** : « … », « Supprimer » ouvre la confirmation ; « Garder » ne supprime rien.
- **AC-12** : Le plan réellement reçu de Claude Haiku 5.5 est accepté ; une phrase vide reste refusée.
- **AC-13** : Posée à un vrai modèle, la question reçoit une réponse sans outil interne (essai réel, avec l'accord de l'utilisateur).

## Questions tranchées par l'agent

| Question | Choix | Raison |
|---|---|---|
| Changer de modèle tout seul après une panne ? | Non | Le coût et la destination des données changent : la personne clique |
| Dire à Mission qu'il y a aussi des fichiers de Drive ? | Non | Le doute exclut, et rien ne le révèle |
| Router « Forge » vers une application par un modèle ? | Non, par le nom écrit | Gratuit, prévisible, et rien ne part vers l'application sans clic |
| Ouvrir ces premiers outils sans clic, ou en « Lecture » ? | Non | « Lecture seule » est une déclaration du serveur, pas une preuve |

## Hors périmètre

Ouvrir un dossier de l'ordinateur ; réunir « Mission », « Analyste » et « Documents » ; un essai avec de vraies personnes.
