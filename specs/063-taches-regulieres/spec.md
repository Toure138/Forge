---
id: "063"
title: Des tâches régulières, créées par une simple phrase
status: ready
created: 2027-01-01
owner: utilisateur
---

# Spec 063 — Des tâches régulières, créées par une simple phrase

## Contexte et objectif

Une mission réussie se refait souvent à l'identique : le point des ventes du lundi, le résumé du mois. Aujourd'hui, il faut la redemander chaque fois. Le 2027-01-01, l'utilisateur dit oui aux « tâches régulières ».

On écrit « chaque lundi, fais-moi le point des ventes » ; Forge montre le plan et l'horaire ; on accepte une fois ; le travail se refait seul.

## Utilisateurs et scénarios

- **US-1** : J'écris ma demande avec son rythme. Je relis le plan et l'horaire, je lance : elle se fait maintenant, puis à chaque date.
- **US-2** : Une mission m'a plu : je demande à la refaire régulièrement.
- **US-3** : J'écris « arrête le point du lundi » : je vois mes tâches régulières et je l'arrête.
- **US-4** : Je change le jour ou l'heure.
- **US-5** : Mon ordinateur était éteint à l'heure dite : la tâche se fait au retour, une seule fois.

## Exigences

- **FR-1** : Une demande qui doit se refaire à des dates régulières DOIT mener à un plan de mission, avec l'horaire compris. Une question **sur** ce qui est régulier (« combien payons-nous chaque mois ? ») NE DOIT PAS en créer.
- **FR-2** : Rythmes : chaque jour, du lundi au vendredi, chaque semaine, chaque mois ; une heure ; le fuseau de la personne. L'horaire DOIT être modifiable avant l'accord et après.
- **FR-3** : Rien ne se répète sans un accord explicite, donné sur le plan, ses bases, son modèle, son coût maximal **par fois** et son horaire.
- **FR-4** : Chaque fois DOIT suivre ce plan-là. Aucun modèle ne choisit un autre plan, une autre base ni un autre horaire.
- **FR-5** : Une tâche régulière NE DOIT rien faire sortir de Forge : ni web, ni courriels, ni agenda, ni outil externe, ni envoi. Un plan qui en a besoin ne peut pas être répété, et l'écran le dit.
- **FR-6** : Chaque fois DOIT relire les droits, les bases, le modèle permis et les limites de dépense, comme pour une mission lancée à la main. Si une base manque, si un niveau de confidentialité, un modèle ou un fournisseur a changé, ou si le coût maximal dépasse celui accepté, la tâche se met **en pause** sans rien lire ni dépenser.
- **FR-7** : Une limite de dépense atteinte fait passer la date, sans pause. Une autre mission au travail fait attendre.
- **FR-8** : Cinq résultats de suite jamais ouverts mettent la tâche en pause : Forge ne dépense pas pour personne.
- **FR-9** : Une date passée serveur éteint DOIT être rattrapée une fois, jamais plus.
- **FR-10** : Le résultat DOIT arriver dans la discussion d'origine, ou une nouvelle si elle n'existe plus, et être signalé comme toute mission finie sans la personne (059).
- **FR-11** : On DOIT pouvoir arrêter une tâche à tout moment, en deux clics au plus après une phrase. L'arrêter laisse la mission en cours et les résultats.
- **FR-12** : Une tâche régulière n'est vue que de sa personne. Pour toute autre, administrateurs compris, elle répond comme inexistante. Elle disparaît avec son appartenance à l'organisation.
- **FR-13** : Le journal note la création, la pause et l'arrêt : identifiants et mots fermés, jamais la demande.
- **FR-14** : Dix tâches régulières au plus par personne et par organisation.

## Critères d'acceptation

- **AC-1** : « Chaque lundi, fais-moi le point des ventes » → mission, horaire proposé « chaque lundi à 8 h ». « Combien payons-nous de loyer chaque mois ? » → réponse, aucun horaire.
- **AC-2** : Accord avec horaire : la mission part, la tâche existe, sa prochaine date est juste, changement d'heure compris.
- **AC-3** : À l'heure dite, sans page ouverte : la mission se fait, le résultat est dans la discussion, signalé, la date suivante est fixée.
- **AC-4** : Deux serveurs ou deux passages : une seule exécution par date. Trois dates manquées : une seule exécution.
- **AC-5** : Base retirée, niveau changé, modèle interdit, coût plus haut : pause avec sa raison, aucun appel au modèle.
- **AC-6** : Limite de dépense : date suivante, tâche active. Autre mission en cours : réessai. Cinq résultats non ouverts : pause.
- **AC-7** : Plan avec web, courriel, agenda ou outil : 409, rien n'est créé.
- **AC-8** : Autre personne, autre organisation, administrateur : 404 et listes vides. Personne partie : plus de tâche, plus d'exécution.
- **AC-9** : Interface : horaire modifiable sur le plan, « Refaire régulièrement » sous un résultat, liste avec pause, changement d'horaire et arrêt.
- **AC-10** : « arrête le point du lundi » montre la liste, sans rien arrêter tout seul.

## Hors périmètre

- Lire ses courriels ou son agenda chaque matin : chaque lecture demande un accord devant l'écran (023, 044).
- Un message hors de Forge quand c'est prêt.
- Partager une tâche régulière ; les workflows et l'Analyste.

## Questions tranchées par l'agent

| Question | Choix | Raison |
| --- | --- | --- |
| Que refait-on ? | Le plan accepté, pas la phrase | La personne sait ce qui tournera sans elle |
| Faire une première fois ? | Oui, tout de suite | Elle voit le résultat avant de compter dessus |
| Arrêter par la phrase seule ? | La phrase montre la liste, un clic arrête | Un modèle qui se trompe de tâche l'arrêterait en silence |
| Date de fin obligatoire ? | Non ; pause après cinq résultats non ouverts | Plus simple, et protège aussi la dépense |
