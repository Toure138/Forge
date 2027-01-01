---
id: "057"
title: Les outils des vrais serveurs
status: in-progress
created: 2027-01-01
owner: utilisateur
---

# Spec 057 — Les outils des vrais serveurs

## Contexte et objectif

Le 2027-01-01, l'utilisateur a connecté son compte Notion : la connexion a réussi, mais **les 66 outils annoncés étaient « non utilisables »**. 46 à cause d'un mot de description inconnu de Forge (`$schema`, sur tous), 18 pour une description de plus de 1 000 caractères, 2 pour des paramètres de plus de 4 000. Les règles de la spec 024 (FR-4, Q12) avaient été écrites sans vrai serveur.

Deux autres défauts vus le même jour : la liste des outils se refermait à chaque choix, et « Utiliser » une application ouvrait une discussion où elle n'était pas choisie.

Objectif : une application connectée sert vraiment.

## Exigences

- **FR-1** : Un outil dont les paramètres emploient un vocabulaire plus large DOIT être utilisable : Forge en donne au modèle une forme que tous les fournisseurs lisent. Ce qui ne fait que restreindre une valeur peut être omis, le serveur reste juge. L'administrateur voit et approuve toujours le texte d'origine.
- **FR-2** : Reste « non utilisable » ce qu'aucun modèle ne peut suivre : référence extérieure, sans fin ou introuvable, type inconnu, choix à la racine sans propriétés. Rien n'est jamais téléchargé.
- **FR-3** : Une description va jusqu'à 4 000 caractères, des paramètres jusqu'à 20 000. Les outils ouverts d'un serveur tiennent **ensemble** dans 100 000 caractères, le maximum qu'autorisait déjà la spec 024 : le coût d'un message n'augmente pas.
- **FR-4** : Le modèle NE DOIT PAS recevoir comme obligatoire ce que le serveur dit facultatif, à aucune profondeur.
- **FR-5** : La liste des outils reste ouverte pendant qu'on choisit, abrège les longues descriptions, et se cherche au-delà de dix outils.
- **FR-6** : « Utiliser » une application ouvre une discussion où elle est choisie, et qui le dit avant l'envoi.

## Critères d'acceptation

- **AC-1** : Un outil qui réunit tout ce que Notion emploie est utilisable ; le texte montré à l'administrateur est celui du serveur.
- **AC-2** : Chaque forme impossible de FR-2 est refusée, y compris des références qui se multiplient.
- **AC-3** : Le sixième outil de 19 000 caractères est refusé avec une raison propre.
- **AC-4** : La requête réellement envoyée à chaque fournisseur n'exige que ce que le serveur exige. Ollama : à la racine seulement, son client n'envoie rien en dessous.
- **AC-5** : FR-5, dans l'interface.
- **AC-6** : FR-6, dans l'interface.

## Questions tranchées par l'agent

| Question | Choix | Raison |
|---|---|---|
| Simplifier, ou refuser comme avant ? | Simplifier | Refuser rend inutilisables les serveurs réels |
| Ouvrir d'office les outils de lecture ? | Non | L'indice « lecture seule » n'est pas fiable (ADR-0020) ; l'administrateur choisit |

## Hors périmètre

Choisir l'application depuis « Forge » (automatique) ; ouvrir plusieurs outils d'un coup.
