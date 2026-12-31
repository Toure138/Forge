---
id: "049"
title: Créer son assistant en discutant
status: in-progress   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 049 — Créer son assistant en discutant

> Troisième des specs de la [refonte « copilote »](../../docs/refonte-copilote.md). S'appuie sur les agents configurés ([009](../009-agents-configurables/spec.md), [015](../015-refonte-ui-ux/spec.md)), la discussion avec « Forge » ([040](../040-discussion-forge/spec.md)), la [047](../047-lire-un-fichier-tout-de-suite/spec.md) et la [048](../048-calculer-sur-un-fichier-joint/spec.md).

## Contexte et objectif

Créer un agent demande aujourd'hui un formulaire en étapes et **au moins une base de connaissances**. Une commerçante qui tient un cahier n'en a pas. Ici, elle dit ce qu'elle veut, répond à une question à la fois, essaie, puis garde un vrai assistant privé.

## Utilisateurs et scénarios

- **US-1** : En tant que commerçante, je crée « Mes ventes » en répondant à quelques questions, sans connaître le mot « agent ».
- **US-2** : En tant que commerçante, je l'essaie sur mon fichier, ou sur un exemple, avant de le garder.
- **US-3** : Après une réponse utile, je dis « Fais-en un assistant ».
- **US-4** : J'arrête au milieu et je reprends plus tard.

## Exigences fonctionnelles

### Le guidage

- **FR-1** : La personne DOIT pouvoir commencer sans rien écrire, ou par une demande libre qui parle d'un assistant. Une demande libre sert de première réponse.
- **FR-2** : Forge pose **une seule** question courte à la fois, avec 2 à 4 choix, une réponse libre et « Je ne sais pas ». Il NE DOIT PAS redemander ce qui est déjà dit, ni d'où viennent les données quand un tableau est déjà joint. Quatre questions au plus, puis une proposition.
- **FR-3** : Quand la réponse demande un fichier ou une photo, les boutons de la question DOIVENT ouvrir directement le bon sélecteur, ou proposer un exemple signalé comme tel.
- **FR-4** : La personne PEUT revenir à la question précédente, annuler, ou partir et reprendre plus tard, pendant 30 jours. Un seul guidage par personne et par organisation.

### La proposition

- **FR-5** : La proposition est une fiche modifiable : le nom, ce que l'assistant fera, ce qu'il pourra consulter (un fichier demandé à chaque fois, ou des bases que la personne choisit), ses consignes et ses questions de départ. Elle est contrôlée par le serveur, comme tout agent.
- **FR-6** : La fiche DOIT dire ce que l'assistant demandera avant de répondre, et qu'il ne modifie ni n'envoie rien.
- **FR-7** : « Essayer » pose une question avec les consignes de la fiche, dans la discussion en cours et sur ses fichiers. Rien n'est créé ni envoyé.
- **FR-8** : « Créer mon assistant » crée un agent **privé** par le service existant. Un double clic, une reprise réseau ou un rechargement NE DOIT PAS en créer un second. L'assistant s'ouvre ensuite.

### Un assistant qui travaille sur un fichier

- **FR-9** : Un agent PEUT n'avoir aucune base : il travaille alors sur les fichiers joints à sa discussion. Sans fichier, il le demande, et aucun modèle n'est appelé.

### « Fais-en un assistant »

- **FR-10** : Sous une réponse terminée de la discussion, une action DOIT démarrer la proposition à partir de la **demande** seule. Ni la réponse, ni le contenu ou le nom des fichiers, ni une valeur calculée ne servent.

### Droits, dépenses, journaux

- **FR-11** : Créer exige `configured_agents:create`, comme aujourd'hui. Le guidage d'une personne n'existe pour personne d'autre, administrateur compris.
- **FR-12** : Ce que la personne écrit est une donnée : il ne donne à l'assistant ni outil, ni base, ni droit. Le modèle ne nomme jamais une base.
- **FR-13** : Les appels passent par les limites de dépenses. Aucun texte du guidage dans un journal.
- **FR-14** : Tout est possible au clavier et à 360 px.

## Critères d'acceptation

- **AC-1** (FR-1 à FR-3, FR-5) : Le dialogue de référence (boutique → ventes → cahier → photo) mène à « Mes ventes », une question à la fois.
- **AC-2** (FR-2) : Demande complète dès le premier message, tableau joint : la proposition vient sans question. Après quatre questions, le modèle ne peut plus que proposer.
- **AC-3** (FR-4) : Après rechargement, le guidage reprend au même endroit ; revenir rend la question d'avant sans appel ; annuler efface ; échu, il n'existe plus et la base ne le garde pas.
- **AC-4** (FR-5) : Une proposition invalide (nom vide, consigne trop longue, deux appels, aucun appel) ne casse rien : une nouvelle tentative, puis un message.
- **AC-5** (FR-7) : L'essai répond avec les consignes de la fiche ; aucun agent n'existe après.
- **AC-6** (FR-8) : Deux créations en même temps donnent un seul agent, privé, retrouvé après rechargement.
- **AC-7** (FR-9) : Un agent sans base répond sur un fichier joint ; sans fichier, il le demande sans appel. Les autres agents ne changent pas.
- **AC-8** (FR-10) : Le modèle reçoit la demande, jamais la réponse, le nom ou le contenu du fichier.
- **AC-9** (FR-11 à FR-13, constitution X, XI, XII) : Autre personne, administrateur, autre organisation, Invité : rien. Une consigne piégée n'ajoute ni base ni droit. Aucun témoin dans un journal.
- **AC-10** (FR-14) : Parcours au clavier et à 360 px.

## Hors périmètre

- La nouvelle page d'accueil, le menu et la dictée : spec 050.
- Relier l'assistant à une application (PostgreSQL, Supabase…) : spec 051.

## Décisions prises par l'agent (2026-12-31)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Un modèle choisit la question suivante, dans une fiche fermée ; la toute première est fixe | Il déduit ce qui est déjà dit ; ouvrir le guidage ne coûte rien | Un arbre fixe, qui redemande tout |
| Q2 | Un agent peut n'avoir aucune base | Sinon la commerçante doit créer une base vide | Une base cachée par assistant |
| Q3 | L'essai se fait dans la discussion en cours, avec les consignes de la fiche | Le fichier y est déjà ; rien à nettoyer | Créer un agent provisoire |
| Q4 | Un seul guidage par personne, gardé 30 jours | Une reprise simple, sans liste à gérer | Plusieurs brouillons |
| Q5 | Le découpage passe de deux à trois specs (049, 050, 051) | Plus de 30 tâches sinon | Tout dans la 049 |
