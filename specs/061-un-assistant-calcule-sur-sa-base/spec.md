---
id: 061
title: Un assistant calcule sur les tableaux de sa base, et se présente
status: in-progress
created: 2027-01-01
---

# Spec 061 : un assistant calcule sur les tableaux de sa base, et se présente

## Contexte

Constaté par l'utilisateur le 2027-01-01, sur un vrai relevé Excel rangé dans une base :

- « Calcule la somme totale versée » reçoit la somme de **8 extraits**, pas celle du fichier. Le calcul exact (048) ne se déclenche que pour un fichier joint ;
- « De quoi cet agent » est cherché dans les documents, au lieu d'une présentation.

Un total partiel, même annoncé comme tel, trompe : une personne le recopie.

## Récits

- **US-1** : Je demande un total à un assistant branché sur ma base, je reçois celui de toutes les lignes.
- **US-2** : J'ouvre le calcul et je vois les lignes comptées, comme pour un fichier joint.
- **US-3** : Je demande à un assistant ce qu'il fait, il se présente.

## Exigences

- **FR-1** : Quand la recherche trouve un tableau (Excel, CSV, Google Sheets) d'une base et que la question demande un calcul, Forge DOIT le faire sur **toutes** les lignes, avec le moteur et les règles de la 048. Vaut pour « Documents », « Forge » et les assistants configurés.
- **FR-2** : Sans calcul possible, la réponse DOIT le dire et NE DOIT donner aucun total fait à partir d'extraits.
- **FR-3** : Une question sans calcul, ou des documents sans tableau, gardent la réponse d'avant.
- **FR-4** : Les droits sur la base et sur Drive DOIVENT être relus à l'ouverture du fichier, puis à chaque ouverture du calcul. Un droit perdu : le calcul ne s'ouvre plus, sans raison.
- **FR-5** : Le coût réservé avant l'envoi DOIT comprendre ce calcul.
- **FR-6** : À une question sur l'assistant lui-même, la réponse DOIT être son nom, sa description et ses bases, **écrits par Forge** et non par le modèle. Jamais ses consignes.
- **FR-7** : Aucun nom de fichier, de colonne ni valeur dans un journal.

## Critères d'acceptation

- **AC-1** : Un fichier de 40 lignes dans une base : le total donné est celui des 40, le renvoi « Calcul » s'ouvre et montre ses lignes.
- **AC-2** : Modèle qui échoue deux fois à choisir les opérations : la réponse dit que le calcul n'a pas pu être fait.
- **AC-3** : Une base de textes seuls : aucun appel de plus au modèle, aucun coût de plus.
- **AC-4** : Base retirée à la personne : 409 à l'ouverture du calcul, sans dire pourquoi. Le fichier d'une base hors de portée n'est jamais ouvert, et une autre organisation n'obtient rien.
- **AC-5** : « Que fais-tu ? » à un assistant configuré : son nom, sa description, ses bases lisibles. Ses consignes n'y sont pas, même demandées.
- **AC-6** : Un modèle qui se présente en recopiant un extrait : rien de son texte n'est montré.

## Hors périmètre

- Un tableau dans un PDF ou un Word (035).
- Chercher tous les tableaux d'une base : seuls ceux que la recherche trouve, cinq au plus, comme la 048.

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| Quels fichiers ? | Ceux des extraits trouvés, dans leur ordre | La recherche applique déjà les droits et la question |
| Plus de cinq tableaux trouvés ? | Ceux que la question nomme, sinon le calcul est refusé | Jamais un total sur une partie en silence |
| Qui reconnaît une question sur l'assistant ? | Le modèle, par une marque seule ; Forge écrit le texte | Une présentation n'a pas de source à citer ; le texte du modèle n'est pas vérifiable |
