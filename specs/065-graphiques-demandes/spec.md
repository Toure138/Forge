---
id: "065"
title: Un graphique quand on le demande
status: in-progress
created: 2027-01-02
owner: utilisateur
---

# Spec 065 — Un graphique quand on le demande

## Contexte et objectif

L'essai en direct du 2027-01-02 a montré un manque : « Montre-le en graphique » recevait « Je ne peux pas produire de graphique », ou un dessin fait de caractères. Pourtant Forge sait dessiner un tableau (spec 027). Il faut que demander suffise.

## Utilisateurs et scénarios

- **US-1** : J'écris « fais un graphique de… » : le graphique est sous mes yeux, sans autre geste.
- **US-2** : Je donne mes chiffres dans la discussion, sans fichier : j'ai aussi mon graphique.
- **US-3** : Je sais d'où viennent les chiffres dessinés.

## Exigences

- **FR-1** : Une question qui demande un graphique DOIT recevoir ses chiffres dans un tableau, dans tous les modes qui répondent dans la discussion. Forge DOIT dessiner ce tableau, et ouvrir le graphique d'emblée. Un bouton ramène au tableau.
- **FR-2** : Le modèle NE DOIT ni dessiner avec des caractères, ni dire qu'il ne peut pas faire de graphique.
- **FR-3** : Une réponse directe DOIT pouvoir être dessinée, en direct comme relue dans l'historique. Le graphique dit alors « Chiffres de votre message » si chacun y figure, sinon « Chiffres de la réponse, non vérifiés ».
- **FR-4** : Une réponse sur documents garde le contrôle de la spec 027 : un chiffre absent de ses sources n'est jamais dessiné.
- **FR-5** : Parler d'un graphique n'est pas en demander un : « que montre le graphique de la page 3 ? » reste une question normale, et sans demande le tableau s'affiche d'abord.
- **FR-6** : Ni image, ni code, ni adresse : Forge dessine lui-même, comme dans la spec 027. Rien n'est journalisé.

## Critères d'acceptation

- **AC-1** (FR-1, FR-5) : **Étant donné** une liste de phrases, **alors** celles qui demandent un graphique, et elles seules, font demander un tableau et ouvrent le graphique.
- **AC-2** (FR-2) : **Étant donné** les consignes envoyées au modèle, **alors** elles interdisent le dessin en caractères et le refus ; leurs versions sont fixées.
- **AC-3** (FR-3) : **Étant donné** une réponse directe avec un tableau de nombres, **alors** le graphique est proposé, avec la bonne mention, en direct et dans l'historique. Coupée avant la fin, son dernier tableau n'est pas dessiné.
- **AC-4** (FR-4) : **Étant donné** une réponse sur documents dont un chiffre manque dans sa source, **alors** il n'est pas dessiné, même si un graphique est demandé.
- **AC-5** (FR-6) : **Étant donné** un bloc incohérent (sources et mention qui se contredisent), **alors** le serveur comme l'interface le refusent.

## Hors périmètre

- Camemberts, axes gradués, export en image, graphiques dans un fichier Word ou Excel.

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| L'Assistant n'avait pas de graphique (027, D4) | Levé, avec une mention de l'origine | Sans source à contrôler, l'écran le dit ; le tableau affichait déjà ces chiffres |
| Le graphique d'abord ? (027, D2) | Seulement si la personne le demande dans sa question | L'écrire est une action de la personne |
| Qui reconnaît la demande ? | Une règle fixe de l'interface, sans modèle | Gratuit, immédiat, et le bouton « Répondre avec un tableau » existe déjà |
