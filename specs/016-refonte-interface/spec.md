---
id: "016"
title: Une interface plus simple, d'un même style partout
status: in-progress   # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 016 — Une interface plus simple, d'un même style partout

## Contexte et objectif

L'utilisateur a comparé Forge à un autre outil, captures à l'appui, et demandé la même simplicité : une question, un champ, et le reste à la demande. Il a aussi dit que les phrases d'explication partout l'ennuient.

Aujourd'hui :

- une nouvelle discussion montre d'emblée le choix des bases, du modèle, un bouton pour joindre, un autre pour les tableaux ;
- il faut comprendre la notion d'agent avant de poser une question sur ses documents ;
- retrouver une conversation demande de passer par l'écran « Historique » ;
- huit écrans gardent l'ancien style, toujours clairs, même quand l'ordinateur est en thème sombre.

La 016 ne change **aucune règle** : ni droit, ni coût, ni appel au modèle. Tout se passe dans l'interface.

## Utilisateurs et scénarios

- **US-1** — Carole ouvre Forge : une question, un champ. Elle écrit et envoie.
- **US-2** — Carole veut chercher dans ses contrats. Elle active « + », puis « Mes bases ». Forge passe à l'agent « Documents » sans perdre ce qu'elle a écrit.
- **US-3** — Carole écrit « @jur » : Forge propose l'agent « Juridique ». Elle valide au clavier et continue sa phrase.
- **US-4** — Carole reprend la conversation d'hier depuis le menu, en un geste.
- **US-5** — Alice administre les membres le soir, en thème sombre, comme partout ailleurs.
- **US-6** — Dave, Invité, ne voit toujours que ce qui lui est permis.

## Exigences fonctionnelles

### L'accueil et le champ de message

- **FR-1** : Une conversation vide DOIT montrer une question courte, le champ de message au milieu de l'écran, et une seule ligne pour le modèle. Aucune phrase d'aide n'est affichée ; la description écrite par le propriétaire d'un agent partagé l'est.
- **FR-2** : Dès le premier message, le champ DOIT passer en bas de l'écran, sans perdre ni le focus ni ce qui est tapé.
- **FR-3** : Un bouton « Ajouter » (signe « + ») DOIT ouvrir, à la demande, tout ce qui complète une question : joindre un fichier, choisir ses bases, choisir un serveur externe, répondre avec un tableau. Seul ce que la personne peut faire avec l'agent en cours y figure ; sans rien à y mettre, le bouton n'existe pas.
- **FR-4** : Ce qui est choisi DOIT rester visible quand « Ajouter » est fermé : bases, serveur externe, tableau. Les conséquences restent affichées comme aujourd'hui (niveau d'un fichier, données envoyées à un serveur, modèle non permis, refus).
- **FR-5** : Pour un agent qui exige des bases, « Ajouter » DOIT être ouvert au départ.
- **FR-6** : Le champ DOIT accepter plusieurs lignes : Entrée envoie, Maj + Entrée va à la ligne. Il grandit jusqu'à une limite, puis défile. Une saisie en cours de composition (accents, langues d'Asie) n'envoie jamais.

### Changer d'agent sans y penser

- **FR-7** : Avec l'assistant, « Ajouter » DOIT proposer « Mes bases » et « Joindre un fichier » si la personne peut utiliser l'agent « Documents » : l'activer passe à cet agent, avec le texte déjà écrit et les fichiers choisis.
- **FR-8** : « @ » au début d'un mot DOIT proposer les agents de la liste, filtrés par ce qui suit, sans tenir compte des accents ni des majuscules. Flèches, Entrée ou Tab pour choisir, Échap pour fermer. Le choix retire « @… » du texte et change d'agent.
- **FR-9** : Changer d'agent, de quelque façon que ce soit, DOIT garder le texte non envoyé. Comme aujourd'hui, une conversation commencée ne change pas d'agent : une nouvelle s'ouvre.
- **FR-10** : Une adresse de courriel ou un « @ » au milieu d'un mot NE DOIT rien proposer.

### Les conversations récentes

- **FR-11** : Le menu DOIT montrer les 8 dernières conversations de la personne dans l'organisation active, par leur titre, sous un titre qui replie la liste. Sans conversation ou en cas de panne, rien n'est montré.
- **FR-12** : En activer une DOIT l'ouvrir ; elle est signalée comme ouverte. La demande de confirmation existante (dépôt en cours, travail non enregistré) s'applique aussi.
- **FR-13** : La liste DOIT suivre ce que la personne fait : conversation commencée, renommée, supprimée.
- **FR-14** : Un titre NE DOIT aller ni dans l'adresse, ni dans la mémoire du navigateur, ni dans un journal.

### Un seul style

- **FR-15** : Tous les écrans DOIVENT suivre le thème de l'ordinateur, clair ou sombre, avec les couleurs communes : Bases, Mon Drive, Membres, Journal, Modèles, Organisation, connexion, sans organisation.
- **FR-16** : Aucune couleur NE DOIT être écrite en dur dans un écran.
- **FR-17** : Chaque texte garde un contraste d'au moins 4,5:1 dans les deux thèmes, et chaque contour utile de 3:1.

### Transverse

- **FR-18** : Aucune permission, route, donnée ni consigne d'agent NE DOIT changer. Ce qui est masqué aujourd'hui le reste.
- **FR-19** : Tout DOIT rester possible au clavier et avec un lecteur d'écran, à 360 px comme à 1 280 px, sans défilement horizontal de la page.

## Critères d'acceptation

- **AC-1** (FR-1, FR-2) : **Étant donné** une nouvelle discussion avec l'assistant, **alors** l'écran montre une question, le champ et le modèle, sans choix de base ni phrase d'aide. **Quand** Carole envoie, **alors** le champ garde le focus et passe sous les messages.
- **AC-2** (FR-3, FR-4, FR-5) : **Pour chaque** agent (assistant, « Documents », Analyste, agent partagé) et chaque personne (Carole, Dave), « Ajouter » contient exactement ce qui est permis, ou n'existe pas. Fermé, les bases, le serveur et le tableau choisis restent lisibles.
- **AC-3** (FR-6) : Entrée envoie ; Maj + Entrée ajoute une ligne ; Entrée pendant une composition n'envoie pas.
- **AC-4** (FR-7, FR-9) : **Étant donné** « Que dit le contrat » écrit à l'assistant, **quand** Carole active « Mes bases », **alors** l'agent est « Documents », le texte est là et les bases sont à choisir. **Quand** elle joint un fichier depuis l'assistant, **alors** il attend son niveau dans « Documents ».
- **AC-5** (FR-8, FR-9, FR-10) : « @juri » puis Entrée choisit « Juridique », sans envoyer, et le reste du texte est gardé. Échap ferme. « carole@acme.test » ne propose rien. Un agent absent de la liste n'est jamais proposé.
- **AC-6** (FR-11, FR-12, FR-13) : le menu montre au plus 8 titres ; en activer un ouvre la conversation ; commencer, renommer ou supprimer une conversation met la liste à jour ; pendant un dépôt, la confirmation est demandée ; un titre piégé reste du texte.
- **AC-7** (FR-11, FR-14) : Dave voit les siennes ; sans la permission de l'historique, aucune demande n'est faite ; rien n'est écrit dans la mémoire du navigateur ni dans l'adresse.
- **AC-8** (FR-15, FR-16) : un test échoue si une couleur est écrite en dur, ou si un écran force un thème clair.
- **AC-9** (FR-17, FR-19) : parcours au navigateur de chaque écran, aux deux largeurs et dans les deux thèmes ; contrastes calculés pour les couleurs communes ; clavier seul.
- **AC-10** (FR-18) : aucun fichier du backend ne change ; les tests de permissions de l'interface restent verts.

## Exigences non fonctionnelles

- **Sécurité** : un titre, un nom d'agent et un nom de base restent du texte. Le serveur reste la seule autorité.
- **Rapidité** : une seule demande de plus à l'ouverture (les conversations récentes), qui ne retarde rien.

## Hors périmètre

- **La page du document autour du passage**, prévue ici par l'ADR-0002 : la 028 montre déjà la page d'un PDF ou l'image à côté du passage. Reportée, à décider après usage.
- Un écran d'accueil par organisation, des questions suggérées (015), un choix de thème dans Forge.
- La recherche web et la création d'images : d'autres specs.

## Décisions prises par l'agent (2026-12-29)

Aucune question ouverte : l'utilisateur a accepté d'avance les recommandations.

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | « Ajouter » s'ouvre dans la page, sous le champ, et non par-dessus | Rien n'est caché derrière, même à 360 px ; un seul geste | Une fenêtre ; un menu à niveaux |
| Q2 | L'assistant reste l'agent de départ | C'est celui qui répond sans rien choisir | Se souvenir du dernier agent |
| Q3 | Choisir une base ou un fichier fait passer à « Documents » | La personne pense à ses documents, pas aux agents | Donner les bases à l'assistant : autre agent, autres droits, autre coût |
| Q4 | 8 conversations, sans date | Les retrouver ; « Historique » garde la recherche et le reste | Toute la liste dans le menu |
| Q5 | Le repli de la liste n'est pas retenu d'une visite à l'autre | Une seule clé est autorisée dans la mémoire du navigateur | Une clé de plus |
| Q6 | Les anciens écrans changent de couleurs, pas de disposition | L'effet attendu est un style commun ; refaire chaque écran dépasserait 30 tâches | Tout redessiner |
