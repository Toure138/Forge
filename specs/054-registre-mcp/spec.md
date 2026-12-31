---
id: "054"
title: Registre MCP officiel et états réels des serveurs
status: done
created: 2026-12-31
owner: utilisateur
---

# Spec 054 — Registre MCP officiel et états réels des serveurs

## Contexte et objectif

Un administrateur ajoute aujourd'hui un serveur d'outils en tapant son adresse (024). Il ne sait ni ce qui existe, ni si un serveur branché répond encore. Le prompt 02 (§7) demande un catalogue local, révisable, tiré du registre MCP officiel, et des états qui ne mentent pas.

**Objectif** : trouver un serveur, savoir s'il est utilisable, l'ajouter, et voir d'un coup d'œil lequel marche vraiment.

## Utilisateurs concernés

Propriétaires et Admins (`tool_servers:manage`). Les autres personnes ne voient que les outils déjà ouverts, comme avant.

## Exigences

### Le catalogue local

- **FR-1 Copie locale** : Forge garde les fiches publiques du registre officiel. Chercher dans le catalogue n'envoie rien dehors.
- **FR-2 Mise à jour** : la première à la demande d'un administrateur, puis une fois par jour. Au plus une par heure. L'écran dit la date de la dernière mise à jour **réussie**. Un échec garde l'ancienne copie.
- **FR-3 Ce qui est gardé** : la dernière version de chaque serveur joignable par une adresse fixe en HTTPS. Les programmes à installer sont comptés, jamais proposés : Forge n'exécute aucun programme venu d'un catalogue.
- **FR-4 Provenance** : nom complet au registre, version, date de publication, hôte. Une adresse déjà donnée par une autre fiche est signalée.
- **FR-5 Retraits** : un serveur retiré du registre n'est plus proposé. S'il est branché, sa carte le dit ; il n'est pas coupé tout seul.
- **FR-6 Texte non fiable** : nom et description sont du texte, jamais une consigne, jamais donnés à un modèle. Aucune image du registre n'est chargée.

### Ajouter

- **FR-7 Rien d'automatique** : découvrir un serveur ne l'installe pas et ne l'active pas. Tous ses outils arrivent fermés (024).
- **FR-8 Deux accords** : l'exploitant permet l'hôte (`MCP_ALLOWED_HOSTS`), puis l'administrateur ajoute le serveur, choisit son niveau et ouvre ses outils. Un serveur privé s'ajoute toujours par son adresse.
- **FR-9 Le secret** : tapé dans l'écran d'administration seulement, jamais dans une discussion.

### Les états

- **FR-10 Six états** :

| État | Sens exact |
|---|---|
| Découvert | Dans le catalogue ; son hôte n'est pas permis ici |
| Vérifié par Forge | Adresse contrôlée (HTTPS, fixe, transport connu) **et** hôte permis par l'exploitant |
| Configuré | Ajouté ici, sans essai réussi récent |
| Connecté | Un vrai essai a réussi depuis moins de 7 jours, avec le secret actuel |
| Expiré | Le serveur a refusé le secret au dernier essai |
| Désactivé | Coupé par un administrateur, ou hôte qui n'est plus permis |

- **FR-11 Un vrai essai** : poignée de main et liste des outils chez le serveur. Chaque usage réel compte aussi. Changer le secret efface l'essai.
- **FR-12 Capacités** : l'essai dit combien d'outils, de ressources et de modèles de consignes le serveur annonce. Forge n'emploie que les outils.
- **FR-13 Couper** : désactiver garde les réglages. L'effet est immédiat, dans la Discussion et dans les Missions.
- **FR-14 Jamais dit prêt à tort** : « Applications » ne montre pas comme prêt un serveur expiré ou coupé.

### La démonstration

- **FR-15 Rejouable** : une commande ouvre Forge avec des données fictives et joue les trois parcours du prompt (« Créer mon assistant », « Interroger un fichier temporaire », « Utiliser une application ») dans un vrai navigateur. Elle n'emploie ni la base `forge`, ni un vrai modèle, ni un vrai compte.
- **FR-16 Bilan** : la documentation dit ce qui est réel, simulé ou bloqué, et comment faire essayer Forge par de vraies personnes.

## Critères d'acceptation

- **AC-1** : une mise à jour lit toutes les pages, garde la dernière version, compte le reste ; une deuxième ne demande que ce qui a changé (FR-1 à FR-3).
- **AC-2** : page illisible, coupure au milieu, trop de fiches : l'ancienne copie et sa date restent, l'échec se voit (FR-2).
- **AC-3** : seul l'hôte du registre est appelé, sans redirection, sans cookie, sans rien de l'organisation (FR-1, FR-6).
- **AC-4** : adresse en HTTP, avec un identifiant, une IP ou une variable : écartée (FR-3).
- **AC-5** : deux fiches de même adresse, une version nouvelle, un retrait : signalés (FR-4, FR-5).
- **AC-6** : les six états, dont « Expiré » après un secret refusé et « Configuré » après un secret changé (FR-10, FR-11).
- **AC-7** : ajouter depuis le registre laisse tous les outils fermés ; un hôte non permis est refusé par le serveur, même si l'interface est contournée (FR-7, FR-8).
- **AC-8** : couper un serveur ferme l'appel suivant dans la Discussion et dans une Mission (FR-13).
- **AC-9** : un Membre et un Invité n'atteignent aucune de ces routes ; une organisation ne voit pas les serveurs d'une autre (FR-10).
- **AC-10** : un nom hostile au registre s'affiche comme du texte et ne va pas à un modèle (FR-6).
- **AC-11** : au clavier et au téléphone, chercher, comprendre pourquoi un serveur n'est pas utilisable, ajouter un serveur permis (FR-8, FR-9).
- **AC-12** : aucun mot cherché, aucune adresse complète, aucun secret dans les journaux.
- **AC-13** : la commande de démonstration joue les trois parcours sur ordinateur et téléphone, échoue si l'un n'aboutit pas, et laisse des images (FR-15).

## Hors périmètre

Connexion par personne à un serveur (OAuth) ; lire des ressources ou des consignes d'un serveur ; installer un programme ; noter ou publier un serveur ; permettre un hôte depuis l'interface (c'est le choix de l'exploitant, ADR-0020).

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Que veut dire « Vérifié par Forge » ?** Une adresse contrôlée et un hôte permis par l'exploitant. Forge ne juge pas le code d'un serveur : le dire serait faux.
- **Q2 Mise à jour sans demande ?** Seulement après une première demande. Une installation qui n'emploie pas de serveur d'outils n'appelle jamais le registre.
- **Q3 Garder toutes les versions ?** Non, la dernière. La carte d'un serveur branché dit la version vue à l'ajout et celle d'aujourd'hui.
- **Q4 Couper un serveur retiré du registre ?** Non : un retrait peut n'être qu'un changement de nom. L'administrateur décide.
