---
id: "064"
title: Un panneau à côté de la discussion
status: in-progress
created: 2027-01-01
owner: utilisateur
---

# Spec 064 — Un panneau à côté de la discussion

## Contexte et objectif

Des missions continuent sans la page (059) et d'autres partent seules (063). Il faut un endroit qui dise, d'un regard, ce que Forge fait, fera, et attend. Le 2027-01-01, l'utilisateur dit oui au « panneau à côté de la discussion ».

## Utilisateurs et scénarios

- **US-1** : Pendant que je discute, je vois ce qui est en cours, prévu, et ce que je dois valider.
- **US-2** : Je clique sur une ligne : j'arrive à l'endroit où agir.
- **US-3** : J'arrête ou je change une tâche régulière depuis le panneau.
- **US-4** : Je ferme le panneau ; il reste fermé, mais je vois qu'une chose m'attend.

## Exigences

- **FR-1** : Quatre groupes, dans cet ordre, montrés seulement s'ils ne sont pas vides : **À valider**, **En cours**, **Terminé**, **Prévu**. Sans rien : une courte phrase.
- **FR-2** : À valider : plan de mission ou questions qui attendent, accord demandé par une mission, exécution de workflow en attente, tâche régulière mise en pause par Forge. Celle que la personne a mise en pause reste dans « Prévu ».
- **FR-3** : En cours : ma mission au travail. Terminé : mes missions finies sans moi, jusqu'à ce que je les voie.
- **FR-4** : Prévu : mes tâches régulières, la plus proche d'abord, avec leur prochaine date.
- **FR-5** : Chaque ligne DOIT mener à sa discussion ou à son exécution.
- **FR-6** : Le panneau DOIT se fermer et s'ouvrir par un bouton qui porte le nombre de choses à valider. Ce choix est retenu sur l'appareil. Ouvert, il NE DOIT PAS cacher la discussion sur un grand écran ; sur un téléphone, il s'ouvre par-dessus, fermé au départ.
- **FR-7** : Il DOIT se mettre à jour seul, sans rechargement.
- **FR-8** : Il ne montre que ce qui est à la personne, dans l'organisation active, et seulement ce que les droits du moment laissent voir.
- **FR-9** : Utilisable au clavier et par un lecteur d'écran ; aucune phrase d'explication.

## Critères d'acceptation

- **AC-1** : Chaque sorte de ligne paraît dans son groupe, et disparaît une fois traitée ou expirée.
- **AC-2** : Autre personne, autre organisation, administrateur : rien. Discussion expirée ou supprimée : rien.
- **AC-3** : Un clic mène au bon endroit ; le panneau se ferme alors sur un téléphone.
- **AC-4** : Ouvert ou fermé, retenu ; le bouton dit combien de choses attendent.
- **AC-5** : Aucun débordement de 360 à 1 440 px ; `Échap` ferme sur un téléphone et rend le focus au bouton.

## Hors périmètre

- Notifications hors de Forge ; l'activité des autres ; l'historique complet (écran « Historique »).

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| Où ? | À droite de la discussion | C'est là qu'on travaille ; les sources s'ouvrent par-dessus |
| Ouvert au départ ? | Fermé ; une pastille signale ce qui attend | Un écran nu (demande constante de l'utilisateur) |
| Le bandeau de la 059 ? | Gardé hors de la discussion, remplacé par le panneau ouvert | Une chose n'est dite qu'une fois |
