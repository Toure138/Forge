---
id: 060
title: Une mission mène à la création d'un assistant
status: in-progress
created: 2027-01-01
---

# Spec 060 : une mission mène à la création d'un assistant

## Contexte

Constaté par l'utilisateur le 2027-01-01. À « Je veux créer un assistant d'analyse de données pour cette base », l'agent « Mission » répond que Forge n'en crée pas, et propose un document à la place. Forge en crée (spec 049), mais seule la discussion « Forge » y menait.

## Récits

- **US-1** : Je demande un assistant à « Mission » ; j'arrive là où il se crée, sans récrire ma demande.

## Exigences

- **FR-1** : « Mission » NE DOIT PAS dire que Forge ne crée pas d'assistant, ni proposer un plan à la place.
- **FR-2** : À cette demande, l'écran DOIT proposer « Créer l'assistant ». Ce bouton ouvre la création guidée (spec 049) avec la demande déjà donnée, depuis « Mission », « Forge » et l'historique.
- **FR-3** : Sans la permission de créer un assistant, l'écran DOIT le dire, sans bouton.
- **FR-4** : Rien n'est créé sans l'accord de la spec 049. Une création commencée n'est jamais perdue sans choix.

## Critères d'acceptation

- **AC-1** : Le modèle relève la demande d'un assistant : aucun plan, aucune tâche, aucun coût à approuver.
- **AC-2** : Le bouton ouvre la première question, la demande étant transmise telle quelle.
- **AC-3** : Sans permission : une phrase, aucun bouton.

## Hors périmètre

- Une demande mêlant un assistant et un autre travail : l'assistant d'abord, le reste se redemande.
- La base cochée d'avance : elle se choisit sur la fiche, avec les droits du moment.

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| Qui reconnaît la demande ? | Le modèle, dans un champ oui/non de la préparation | Une liste de mots prendrait « un rapport sur notre assistant » pour une création |
| Un nouvel état de mission ? | Non : « impossible », avec un indicateur dans le plan | Aucune migration |
