---
id: "053"
title: Prendre un fichier de Google Drive, et consulter la version à jour
status: done
created: 2026-12-31
owner: utilisateur
---

# Spec 053 — Prendre un fichier de Google Drive, et consulter la version à jour

## Contexte et objectif

Google Drive ne sert aujourd'hui qu'aux bases de connaissances : un dossier entier, indexé. Pour une question sur un seul fichier, il faut le télécharger puis le joindre. Le prompt 02 (§5, §6) demande de choisir un document et de le lire sans indexation, puis de pouvoir relire une source à jour.

**Objectif** : une personne choisit un fichier de son Drive sans quitter la discussion, pose sa question, et relit la version du moment en un geste.

## Utilisateurs concernés

Toute personne qui peut joindre un fichier (`attachments:add`) et connecter son Drive (`drive:connect`). Les invités n'ont ni l'un ni l'autre.

## Exigences

### Choisir et prendre

- **FR-1 Où** : « Google Drive » est dans « Outils » et dans « Applications ». Sans connexion, la fiche propose de se connecter, et la demande déjà tapée reste.
- **FR-2 Choisir** : fichiers récents, Mon Drive, partagés avec moi, Drive partagés, dossiers, recherche par nom. Un fichier que Forge ne lit pas, ou trop gros, se voit et dit pourquoi ; il ne se choisit pas.
- **FR-3 Niveau** : la personne choisit Standard ou Confidentiel ; rien n'est choisi d'avance.
- **FR-4 Pris** : le fichier rejoint la discussion comme un fichier temporaire : lu tout de suite, sans index, sans tâche, oublié au même délai. Docs, Sheets et Slides sont lus en Word, Excel et PowerPoint.
- **FR-5 Provenance** : la liste et les sources disent « Google Drive », la date de modification et l'heure de consultation.

### Droits

- **FR-6 Avec ses propres droits** : Forge lit avec l'autorisation de la personne, jamais celle d'un autre.
- **FR-7 Droits vérifiés à chaque lecture** : question, source, calcul et téléchargement demandent à Drive si la personne peut encore ouvrir le fichier. Un refus franc de Drive retire le fichier de la discussion. Un doute (Drive muet, connexion à refaire) n'efface rien, mais rien n'est lu : la question reste, et le motif est dit.
- **FR-8 Sortie** : ce fichier n'est pas rangé dans une base de connaissances. Le dossier Drive se branche sur une base (006), qui garde les droits Drive.

### Consulter la version à jour

- **FR-9 Un geste** : sur un fichier pris dans Drive, dans une base de données ou sur data.gouv.fr, « Relire la source » relit la même chose avec les droits d'aujourd'hui.
- **FR-10 Résultat dit** : « Rien n'a changé » ou « Nouvelle version », et l'heure de consultation. La nouvelle version prend la place de l'ancienne : deux versions ne se mélangent jamais dans un total.
- **FR-11 Inchangé** : si rien n'a changé, le fichier et les sources des réponses restent.
- **FR-12 Échec** : source en panne, table fermée, trop de lignes : l'ancienne copie reste, le motif est dit. Seul un refus franc de Drive la retire (FR-7).

## Critères d'acceptation

- **AC-1** : de la discussion, choisir un fichier, poser deux questions, obtenir un total juste ; aucun appel au service d'index, aucun vecteur, aucune tâche, aucune entrée de base (FR-2 à FR-4).
- **AC-2** : un Google Sheets est lu en entier, toutes ses feuilles (FR-4).
- **AC-3** : fichier d'un autre, supprimé, à la corbeille, raccourci, dossier, format non lu, trop gros : refus fermé, rien de gardé (FR-2, FR-6).
- **AC-4** : un partage retiré dans Drive : la question suivante est refusée, le fichier n'est plus dans la discussion, sa source, son calcul et son original ne s'ouvrent plus (FR-7).
- **AC-5** : Drive muet, connexion retirée ou à refaire, permission perdue : rien n'est lu, rien n'est effacé, la demande reste ; après reconnexion, tout reprend (FR-7).
- **AC-6** : un invité, une autre organisation, une autre personne : rien (FR-6).
- **AC-7** : relire un fichier inchangé garde le fichier et ses sources ; un fichier changé est remplacé, et le total suit (FR-9 à FR-11).
- **AC-8** : relire des données d'une base après une vente ajoutée donne le nouveau total ; un accès retiré est refusé et l'ancienne copie reste (FR-9, FR-12).
- **AC-9** : relire un fichier public (FR-9).
- **AC-10** : un nom de fichier hostile, un contenu qui donne des ordres : du texte, sans effet.
- **AC-11** : ni nom, ni identifiant Drive, ni mot cherché, ni jeton dans les journaux.
- **AC-12** : parcours complet au téléphone et au clavier, texte tapé intact (FR-1).
- **AC-13** : ranger ce fichier dans une base est refusé par le serveur et n'est pas proposé (FR-8).

## Hors périmètre

OneDrive, SharePoint, Dropbox, Box (aucun compte d'application, voir la matrice) ; ouvrir la cible d'un raccourci ; surveiller un fichier ; écrire dans Drive ; coller un lien Drive.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Une copie prise dans Drive suit-elle encore les droits Drive ?** Oui. La constitution (XI) exige les droits Drive pour un document venu de Drive, sans exception pour une discussion. Le prix : sans connexion à Drive, la discussion ne lit plus ce fichier.
- **Q2 Effacer sur refus ?** Oui, si Drive répond clairement non. Garder une copie que la personne n'a plus le droit d'ouvrir n'a pas de sens.
- **Q3 Nouvelle version à côté, ou à la place ?** À la place : sinon la même vente compterait deux fois. Les anciennes réponses restent, leurs sources disent que le document a été supprimé.
- **Q4 Quand relire ?** Quand la personne le demande. Relire à chaque question changerait un total sans le dire.
- **Q5 Le sélecteur de Google ?** Non : il charge du code de Google dans la page et demande une clé dans la console. Forge a déjà ses listes, lues par le serveur.
