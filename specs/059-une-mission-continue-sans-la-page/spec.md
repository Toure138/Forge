---
id: "059"
title: Une mission continue sans la page
status: in-progress
created: 2027-01-01
owner: utilisateur
---

# Spec 059 — Une mission continue sans la page

## Contexte et objectif

Une mission dure de trente secondes à trente minutes. Aujourd'hui, quitter l'écran l'arrête : il faut rester devant. Le 2027-01-01, l'utilisateur demande « les missions qui continuent sans moi ».

Une mission approuvée doit aller jusqu'au bout, page fermée ou non. La personne la retrouve où elle en est, et Forge lui dit quand elle est finie.

## Utilisateurs et scénarios

- **US-1** : En tant que membre, je lance une mission, je fais autre chose dans Forge, et je suis prévenu quand elle est finie.
- **US-2** : Je ferme le navigateur ; à mon retour, le résultat est là.
- **US-3** : Je reviens pendant qu'elle travaille : je vois ses tâches, et je peux l'arrêter.
- **US-4** : Elle a besoin de mon accord pendant que je suis ailleurs dans Forge : je le vois.

## Exigences

- **FR-1** : Une mission approuvée DOIT continuer quand la page est quittée, fermée, rechargée ou coupée du réseau.
- **FR-2** : Seuls « Arrêter », la fin normale, une limite, un droit perdu, la suppression de la conversation ou l'arrêt du serveur y mettent fin. « Arrêter » DOIT couper l'appel en cours.
- **FR-3** : Rouvrir la conversation d'une mission en cours DOIT montrer ses tâches, puis son résultat, sans rien relancer ni payer de nouveau.
- **FR-4** : Une demande d'accord en attente DOIT réapparaître à l'identique. Une demande close NE DOIT PAS réapparaître, et son contenu DOIT être oublié aussitôt.
- **FR-5** : Forge DOIT prévenir, sur tout écran de l'organisation : mission finie ou arrêtée sans la personne, accord attendu. Le signal mène à la conversation. Il disparaît une fois vu, sur tous les appareils.
- **FR-6** : La conversation d'une mission en cours DOIT être repérable dans « Récentes ».
- **FR-7** : Les droits, le modèle permis et les limites DOIVENT rester relus avant chaque appel, comme quand la page est ouverte. Une personne retirée de l'organisation met fin à sa mission.
- **FR-8** : La mission d'une autre personne, administrateurs compris, DOIT répondre comme une mission inexistante.
- **FR-9** : Aucun contenu de la mission NE DOIT être écrit en base ou dans un journal de plus qu'aujourd'hui.
- **FR-10** : Un arrêt du serveur DOIT écrire la fin de chaque mission en cours et rendre ce qui était réservé.
- **FR-11** : L'écran NE DOIT PLUS dire que le quitter arrête la mission.

Cette spec modifie FR-17 de la [033](../033-missions-plan-en-graphe/spec.md) : fermer la page n'arrête plus rien.

## Critères d'acceptation

- **AC-1** : Page fermée pendant une lecture ou une rédaction : la mission finit, son résultat est dans la conversation, une seule entrée `completed` au journal.
- **AC-2** : « Arrêter », page ouverte ou fermée : aucun appel ne suit, fin `interrupted` écrite une fois.
- **AC-3** : Une page qui revient reçoit les étapes déjà faites puis la suite ; deux pages reçoivent la même chose ; les appels au modèle ne changent pas.
- **AC-4** : Une demande d'accord en attente est rendue, et la réponse est suivie ; close, elle n'est plus dans ce qui est rejoué.
- **AC-5** : Finie sans personne : signalée, puis plus après « vu ». Finie devant la personne, ou arrêtée par elle : jamais signalée.
- **AC-6** : Pour une autre personne ou une autre organisation : suivre, voir et marquer répondent 404, et rien n'apparaît dans sa liste.
- **AC-7** : Droits retirés, page fermée : aucun appel de plus au modèle.
- **AC-8** : Arrêt du serveur : fin écrite, réserve rendue.
- **AC-9** : Interface : revenir montre la mission, le bandeau mène à la conversation, « Récentes » la repère.

## Hors périmètre

- Tâches régulières (« chaque lundi ») : spec suivante.
- Message hors de Forge (courriel, téléphone, système).
- L'Analyste et les workflows : ils s'arrêtent encore avec la page.
- Reprendre une mission après un arrêt du serveur.

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| Où travaille la mission ? | Dans le serveur de Forge, comme aujourd'hui, mais plus dans la page | Aucun contenu à écrire en base ; un autre service serait un second système à lancer |
| Combien à la fois ? | Une par personne, comme aujourd'hui | Borne la dépense |
| Un accord attendu sans personne ? | Même délai : 10 minutes au plus, puis la mission fait sans | Rien ne part jamais sans accord |
| Se déconnecter l'arrête-t-il ? | Non | La personne l'a approuvée ; ses droits restent relus |
