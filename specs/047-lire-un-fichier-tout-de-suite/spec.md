---
id: "047"
title: Lire un fichier tout de suite, sans l'indexer
status: in-progress   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 047 — Lire un fichier tout de suite, sans l'indexer

> Première des specs de la [refonte « copilote »](../../docs/refonte-copilote.md). Décision : [ADR-0037](../../docs/adr/0037-lire-un-fichier-joint-sans-l-indexer.md).

## Contexte et objectif

Aujourd'hui, tout fichier joint à une discussion est indexé : la personne attend, et rien ne marche si l'indexation est arrêtée. Or elle veut le plus souvent poser une question sur un fichier, une fois.

Ici, un fichier joint est **lu tout de suite et oublié ensuite**. Le garder devient un choix.

## Utilisateurs et scénarios

- **US-1** : En tant que Membre, je joins un fichier et je pose ma question sans attendre.
- **US-2** : En tant que Membre, je pose une deuxième question sur le même fichier.
- **US-3** : En tant que Membre, je sais quand mon fichier sera effacé, et je peux l'effacer avant.
- **US-4** : En tant que Membre, je garde un fichier dans une base, si je le décide.

## Exigences fonctionnelles

### Lire

- **FR-1** : Joindre un fichier texte, Markdown, CSV, HTML, Excel, Word, PowerPoint ou PDF avec du texte DOIT le rendre utilisable à la fin du dépôt. Aucun travail d'indexation, aucun vecteur et aucune entrée dans une base NE DOIVENT être créés.
- **FR-2** : Une question sur ces seuls fichiers NE DOIT pas être vectorisée. Elle DOIT marcher sans worker ni service d'embeddings.
- **FR-3** : Les contrôles d'un dépôt restent : type, contenu, taille, archive piégée, mot de passe, droits, modèle permis. Aucune macro, formule ni lien n'est exécuté. La lecture a un temps maximum.
- **FR-4** : Si le fichier tient dans la place prévue, il DOIT être lu en entier. Sinon, Forge DOIT dire combien d'extraits il a lus sur combien.
- **FR-5** : Une réponse DOIT citer ses extraits, avec la page, la feuille ou la ligne quand elle existe. Une ligne d'un tableau garde son numéro dans le fichier.
- **FR-6** : Une image, ou un PDF sans texte, NE DOIT pas passer en silence par l'indexation : Forge dit que la lecture sera longue, et la personne la demande (jusqu'à la 048).

### Oublier

- **FR-7** : Un fichier lu tout de suite DOIT avoir une échéance de 7 jours, affichée. Passée l'échéance, son contenu est refusé partout, tout de suite, même si l'effacement n'a pas encore eu lieu.
- **FR-8** : L'effacement et le retrait DOIVENT supprimer l'original et les extraits. Les réponses déjà données restent dans l'historique, avec les règles de la 017.
- **FR-9** : Un fichier effacé peut être joint de nouveau, dans la même discussion.

### Garder

- **FR-10** : « Garder » DOIT demander la base, montrer ses membres et dire que le fichier y restera jusqu'à sa suppression. L'indexation ne commence qu'après la confirmation.
- **FR-11** : Seules les bases où la personne peut déposer sont proposées. Un fichier confidentiel ne va que dans une base confidentielle.

### Écran

- **FR-12** : Choisir le niveau du fichier (standard ou confidentiel) DOIT suffire à le joindre : aucun bouton de plus. Aucun niveau n'est présélectionné (017).
- **FR-13** : Chaque fichier montre son nom, son état, son échéance et le bouton pour le retirer. « Garder » est dans le même menu.

### Droits et journaux

- **FR-14** : Isolation par organisation, personne et discussion inchangée. Aucun nom ni texte dans un journal.

## Critères d'acceptation

- **AC-1** (FR-1, FR-2) : **Pour chaque** format, avec un service d'embeddings qui échoue à tout appel et sans worker, deux questions sur le même fichier obtiennent une réponse citée. La file d'attente reste vide et aucun vecteur n'existe.
- **AC-2** (FR-3) : Un fichier piégé, chiffré, trop gros ou illisible est refusé et ne laisse rien.
- **AC-3** (FR-4) : Un petit fichier est donné en entier. Un grand donne les extraits de la question, et la part lue est annoncée.
- **AC-4** (FR-5) : La citation d'une ligne d'un CSV et d'un Excel montre son numéro de ligne.
- **AC-5** (FR-6) : Une image n'est pas envoyée à l'indexation sans un geste de plus.
- **AC-6** (FR-7, FR-8, FR-9) : Après l'échéance, sans aucun balayage, la liste, le téléchargement, la citation et une question ne donnent plus rien. Le même fichier peut être rejoint. Le balayage efface les lignes et l'original.
- **AC-7** (FR-10, FR-11) : Rien n'est indexé avant la confirmation. Une base où la personne ne peut que lire n'est ni proposée ni acceptée. Un fichier confidentiel est refusé dans une base standard.
- **AC-8** (FR-12, FR-13) : Un geste sur le niveau joint le fichier ; le parcours est possible au clavier et à 360 px.
- **AC-9** (FR-14, constitution X et XII) : Une autre personne ou une autre organisation n'obtient rien, même par une requête sans filtre. Une consigne écrite dans le fichier ne change rien.

## Hors périmètre

- Calculer sur le fichier et lire une photo (048).
- Relire à la demande un fichier d'une application connectée (050).

## Décisions prises par l'agent (2026-12-31)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | 7 jours | Couvre « la même question lundi prochain » sans garder longtemps | 24 heures ; la durée de la discussion |
| Q2 | Le niveau reste demandé | Règle de la 017, qui protège le confidentiel ; un seul geste suffit | Présélectionner « standard » |
| Q3 | « Garder » va dans une base, pas dans un assistant | Un assistant lit des bases ; la base a déjà ses droits et ses membres | Une copie propre à l'assistant |
