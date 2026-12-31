---
id: "050"
title: Un accueil qui propose, un menu court, un téléphone à l'aise
status: in-progress   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 050 — Un accueil qui propose, un menu court, un téléphone à l'aise

## Contexte et objectif

Le prompt 02 (§2, §3, §4) demande une première page qui se comprend sans mode d'emploi, un menu de cinq entrées, un usage confortable au téléphone, et un registre d'anomalies avec des preuves. Les specs 047 à 049 ont livré ce que l'accueil doit proposer : lire un fichier, calculer, créer un assistant.

**Objectif** : une personne qui ouvre Forge pour la première fois lance une action utile en un geste ; une habituée retrouve ses assistants et ses discussions.

## Utilisateurs concernés

Tous les rôles. Les fonctions expertes restent là pour ceux qui y ont droit, au second niveau.

## Exigences

- **FR-1 Accueil** : une discussion prête, le titre « Bonjour, que voulez-vous faire aujourd'hui ? », deux gestes : « Créer mon assistant » et « Poser une question sur un fichier », qui ouvre tout de suite le choix du fichier. Le champ dit « Par exemple, je veux suivre mes ventes ». Une demande libre marche toujours. « Utiliser une application » arrive avec la 051 : aucun bouton sans effet d'ici là.
- **FR-2 Habitués** : l'accueil montre les assistants favoris (cinq au plus) et l'assistant en préparation. Un favori se choisit dans « Mes assistants » ; il est propre à la personne, et disparaît avec son droit d'utiliser l'assistant.
- **FR-3 Champ de message** : « Joindre », « Outils » et « Envoyer » se voient avec leur nom, à toutes les largeurs. « Outils » contient les bases, le mode, le modèle, le tableau, les serveurs externes. Ce qui est choisi reste visible quand il est fermé.
- **FR-4 Menu** : « Nouvelle discussion », « Mes assistants », « Mes fichiers », « Historique », puis « Réglages », replié, avec tout le reste. « Applications » arrive avec la 051. « Nouvelle discussion » en commence une, même depuis une discussion. Sur ordinateur, le menu se replie.
- **FR-5 Un seul mot** : l'interface dit « assistant » partout où elle disait « agent ».
- **FR-6 Rien ne se perd** : le texte tapé et non envoyé est là quand on revient d'un autre écran. Il ne quitte jamais la mémoire de la page.
- **FR-7 Plus tard** : « Continuer plus tard » range l'assistant en préparation sans le supprimer.
- **FR-8 Coût** : le coût maximum d'une réponse directe ou d'une question se lit dans « Détails ». Celui d'une analyse ou d'une mission reste sur la ligne. Remplace la 038, FR-3, sur ce point.
- **FR-9 Dictée** : un bouton de dictée apparaît seulement si le navigateur sait reconnaître le français **sur l'appareil**. Le texte se place dans le champ, à relire ; rien ne part seul.
- **FR-10 Lecture à voix haute** : « Écouter » sous une réponse finie, seulement avec une voix française de l'appareil. « Arrêter » l'interrompt ; quitter la réponse aussi.
- **FR-11 Téléphone** : une colonne, aucun débordement de 360 à 1 440 px ni à 200 % ; le champ et « Envoyer » restent au-dessus du clavier ; cibles de 44 px au moins au doigt.
- **FR-12 Calcul** : les étapes écrivent la valeur d'un filtre comme elle est dans le fichier ou la demande (« Payé »), pas en minuscules.
- **FR-13 Registre** : un registre des anomalies (identifiant, écran, rôle, appareil, reproduction, preuve, impact, cause, correction, priorité, test), qui sépare l'observé, le signalé et l'hypothèse ; deux compositions de l'accueil comparées ; avant et après en gestes et en délai.

## Critères d'acceptation

- **AC-1** : à l'ouverture, un geste suffit pour lancer la création ou ouvrir le choix d'un fichier (FR-1).
- **AC-2** : un favori se voit à l'accueil de sa personne seulement ; retiré, supprimé ou plus partagé, il n'y est plus ; aucune fuite entre personnes ni organisations (FR-2).
- **AC-3** : à 360 px, « Joindre », « Outils » et « Envoyer » tiennent sur une ligne avec leur nom (FR-3).
- **AC-4** : le menu d'un membre montre quatre entrées et « Réglages » ; un écran de réglages ouvert déplie le groupe ; clavier complet (FR-4).
- **AC-5** : plus aucun « agent » dans les textes de l'interface, prouvé par un test (FR-5).
- **AC-6** : le texte tapé survit à un passage par « Historique » (FR-6) ; « Continuer plus tard » garde le brouillon (FR-7).
- **AC-7** : une question montre sa ligne sans montant, le montant dans « Détails » (FR-8).
- **AC-8** : sans reconnaissance sur l'appareil, aucun bouton de dictée ; avec elle, le texte dicté attend dans le champ. Une voix à distance n'est jamais employée (FR-9, FR-10).
- **AC-9** : balayage de tous les écrans à 360, 390, 768, 1 280 et 1 440 px et à 200 % : ni débordement, ni erreur (FR-11).
- **AC-10** : l'étape dit « Payé » quand le fichier dit « Payé » (FR-12).
- **AC-11** : le registre existe, chaque anomalie corrigée nomme son test ou sa preuve (FR-13).

## Hors périmètre

« Applications » (051) ; traduction de l'interface ; dictée ou voix par un service à distance ; changement de charte.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Sous-titre « Décrivez votre besoin… Je vous guiderai »** : non repris. L'utilisateur trouve ces phrases d'aide gênantes ; le titre, les gestes et l'exemple du champ suffisent.
- **Q2 Dictée** : la reconnaissance habituelle des navigateurs envoie la voix à un tiers. Forge ne l'utilise pas. Le micro du clavier du téléphone reste disponible.
- **Q3 Favoris** : gardés par le serveur, pour être les mêmes sur le téléphone et l'ordinateur.
- **Q4 « Mes fichiers »** : c'est l'écran des bases de connaissances. Dans l'écran, une base s'appelle toujours une base : c'est là que se règlent les droits.
