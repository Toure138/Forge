---
id: "046"
title: Des écrans plus simples à lire et à utiliser
status: done   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 046 — Des écrans plus simples à lire et à utiliser

## Contexte et objectif

Le 2026-12-31, l'utilisateur a demandé une revue de toute l'interface par quelqu'un qui l'ouvre vraiment. Les écrans ont été parcourus sur son compte (lecture seule) et sur un monde fictif, sur ordinateur et sur téléphone, en clair et en sombre.

La 016 avait donné les mêmes **couleurs** à tous les écrans, sans toucher à leur **disposition** (016, Q6). Il reste donc :

| N° | Constat | Écrans |
|---|---|---|
| C1 | Le titre est le nom de l'organisation, pas celui de l'écran | Bases, Mon Drive, Membres, Journal, Modèles, Organisation |
| C2 | Le menu dépasse la hauteur d'un écran ordinaire : les conversations récentes sont coupées, et deux barres de défilement se suivent | tous |
| C3 | Deux icônes servent chacune à deux entrées | menu |
| C4 | Le contenu commence à trois endroits différents selon l'écran | tous |
| C5 | Trois familles de boutons : pastille rouge, rectangle noir, rectangle à bordure | tous |
| C6 | Une conversation prend quatre lignes, et il faut viser « Ouvrir » | Historique |
| C7 | Formulaire de création, mes bases et gestion de toutes les bases sur une seule page | Bases |
| C8 | Dépôt, documents, dossiers, recherche, niveau et membres à la suite ; boutons du navigateur en anglais ; noms coupés au milieu d'un mot | une base |
| C9 | Un bouton « Changer le rôle » grisé sur chaque ligne ; inviter est tout en bas | Membres |
| C10 | Une ligne du journal prend jusqu'à vingt lignes de texte | Journal |
| C11 | Dix colonnes, et « Enregistrer » loin sous le tableau | Modèles |
| C12 | Les réglages se suivent sans séparation, sur toute la largeur | Organisation, Mon Drive |
| C13 | Colonnes et boutons hors de l'écran | Membres, Bases, Modèles, Journal, sur téléphone |
| C14 | « Copier » pèse autant que la réponse | discussion |

La 046 ne change **aucune règle** : ni droit, ni donnée, ni coût, ni appel au serveur.

## Utilisateurs et scénarios

- **US-1** — Alice sait toujours sur quel écran elle est, et retrouve sa conversation d'hier depuis le menu sans le faire défiler.
- **US-2** — Carole ouvre une base et voit ses documents ; la recherche et les membres sont à un geste.
- **US-3** — Alice change un rôle, invite une personne ou lit le journal sans chercher le bon bouton.
- **US-4** — Alice fait la même chose sur son téléphone.

## Exigences fonctionnelles

- **FR-1** (C1) : Le titre d'un écran DOIT être son nom dans le menu ; l'organisation est rappelée dessous.
- **FR-2** (C2, C3) : Le compte et l'organisation DOIVENT rester visibles dans le menu, dont seul le milieu défile. À la souris les entrées sont plus serrées ; au doigt elles gardent 44 px. Chaque entrée a sa propre icône.
- **FR-3** (C4) : Le contenu de tous les écrans DOIT commencer au même endroit et avoir la même largeur maximale.
- **FR-4** (C5) : Il n'existe plus que trois sortes de boutons : l'action principale (une par zone), les autres, et celles qui retirent quelque chose. Une suppression reste confirmée.
- **FR-5** (C6) : Une conversation DOIT tenir sur une ligne, s'ouvrir par son titre et être rangée par période ; renommer et supprimer sont dans un menu.
- **FR-6** (C7) : « Mes bases » DOIT s'ouvrir sur la liste. Le formulaire s'ouvre avec « Créer une base », ou de lui-même sans aucune base. La gestion de toutes les bases est une vue à part, une base par ligne, dépliée à la demande.
- **FR-7** (C8) : L'écran d'une base DOIT avoir trois vues : Documents (dépôt et dossiers Drive compris), Recherche, Membres et niveau. Passer de l'une à l'autre n'interrompt pas un dépôt et ne perd rien.
- **FR-8** (C8) : Le dépôt DOIT être en français quelle que soit la langue du navigateur. Un nom n'est coupé dans un mot que s'il ne tient pas. La colonne « Origine », qui a toujours la même valeur, disparaît.
- **FR-9** (C9) : « Changer le rôle » DOIT n'apparaître qu'après un autre choix. L'invitation est en haut de l'écran.
- **FR-10** (C10) : Une ligne du journal DOIT montrer date, auteur, action, cible et résultat ; ses détails se déplient. Un accès administrateur reste signalé sans rien déplier.
- **FR-11** (C11) : Le tableau des modèles DOIT montrer le nom, le fournisseur, l'état, le coût et les trois choix ; le reste se déplie. Un modèle retiré que personne n'autorise est masqué, et le nombre de modèles masqués est dit. « Enregistrer » reste visible.
- **FR-12** (C12) : Chaque réglage DOIT être séparé du suivant, son nom d'un côté et son choix de l'autre.
- **FR-13** (C13) : À 360 px, aucune action ni aucun texte utile NE DOIT être hors de l'écran sur les écrans Bases, Membres et Modèles.
- **FR-14** (C14) : Sous une réponse, copier DOIT être plus discret que la réponse et que ses sources.
- **FR-15** : Aucune permission, route, donnée ni consigne NE DOIT changer. Ce qui a une conséquence (coût, suppression, refus, sortie de données) reste affiché au moment de la décision. Aucune phrase d'aide n'est ajoutée.

## Critères d'acceptation

- **AC-1** (FR-1) : pour chaque écran, le titre de niveau 1 est le nom de l'entrée du menu.
- **AC-2** (FR-2) : chaque entrée du menu a une icône différente ; le compte est hors de la zone qui défile.
- **AC-3** (FR-5) : activer le titre ouvre la conversation ; « Renommer » et « Supprimer » s'atteignent au clavier et rendent le focus ; les périodes sont justes autour de minuit.
- **AC-4** (FR-6) : la liste s'affiche sans formulaire ; « Créer une base » l'ouvre et lui donne le focus ; sans base, il est déjà là ; sans la permission de gestion, aucune vue « Gestion ».
- **AC-5** (FR-7) : pendant un dépôt, changer de vue n'annule rien, et quitter la base demande toujours confirmation.
- **AC-6** (FR-9) : aucun bouton « Changer le rôle » avant un autre choix.
- **AC-7** (FR-10) : les détails sont fermés, complets une fois ouverts ; un accès administrateur se voit fermé.
- **AC-8** (FR-11) : un modèle retiré et non autorisé est masqué puis montré à la demande ; autorisé, il est toujours montré.
- **AC-9** (FR-3, FR-4, FR-12, FR-13, FR-14) : parcours au navigateur de tous les écrans, à 360 px et 1 440 px, dans les deux thèmes ; aucun débordement horizontal de la page.
- **AC-10** (FR-15) : aucun fichier du backend ne change ; les tests de permissions de l'interface restent verts.

## Exigences non fonctionnelles

- **Sécurité** : noms, titres et adresses restent du texte React.
- **Accessibilité** : clavier complet, focus rendu, contrastes de la 016.

## Hors périmètre

- Renommer « Mon Drive », qui contient aussi les courriels et l'agenda : ce nom est repris dans de nombreux messages.
- Les éditeurs d'agents, de workflows et de méthodes, l'extension du navigateur.
- De nouvelles fonctions : tableau de bord, recherche globale, choix du thème.

## Décisions prises par l'agent (2026-12-31)

L'utilisateur a accepté d'avance les recommandations (2026-12-26, renouvelé le 2026-12-29).

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Garder les douze entrées du menu, plus serrées | Rien à réapprendre ; tout tient sur un écran ordinaire | Un écran « Réglages » unique |
| Q2 | Les vues d'une base restent montées, seulement cachées | Un dépôt en cours et un texte tapé survivent | Démonter la vue quittée |
| Q3 | Garder de vrais tableaux | Un lecteur d'écran y lit les colonnes | Des cartes partout |
| Q4 | Déplier avec `<details>`, comme « En savoir plus » | Clavier et lecteur d'écran sans code | Un panneau latéral |
| Q5 | L'extrait du journal n'est pas résumé | Un résumé choisirait ce qui compte dans un journal d'audit | Une phrase par action |
