---
id: "030"
title: Suppression d'une organisation
status: in-progress  # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 030 — Suppression d'une organisation

> **Lecture.** « Qn » renvoie aux décisions en fin de document, et « Hn » aux hypothèses.
>
> **Déjà décidé, à ne pas rouvrir** :
> - l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md), D3 : seul un **Propriétaire** supprime l'organisation ; D1 : isolation des organisations jusque dans la base ;
> - la constitution : X (isolation, test de fuite), XI (permissions, jamais noms de rôles) ;
> - la spec [001](../001-organisations-auth-rbac/spec.md) : au moins un Propriétaire (FR-28), ressource d'une autre organisation = ressource inexistante (FR-37). Elle a reporté cette suppression ici, avec le **sort du journal d'audit** à trancher ;
> - la spec [014](../014-historique-des-conversations/spec.md) et l'[ADR-0021](../../docs/adr/0021-historique-suppression-reelle-et-expiration.md) : supprimer veut dire effacer pour de bon, pas cacher.
>
> L'accès de support, l'autre moitié de la demande, est dans la spec [031](../031-acces-de-support/spec.md) (Q12).

## Contexte et objectif

Aujourd'hui, une organisation ne peut pas être supprimée. Un client qui s'en va laisse ses documents, ses conversations et la liste de ses membres dans Forge, et le dernier Propriétaire ne peut même pas partir (001, FR-28). Avant d'ouvrir Forge à de vrais clients, il faut pouvoir tout effacer à leur demande, et pouvoir le prouver.

L'effacement est irréversible et touche tout le monde. La spec le fait donc en deux temps : un Propriétaire **programme** la suppression, l'organisation est aussitôt **suspendue**, et l'effacement a lieu 14 jours plus tard, sauf si un Propriétaire l'annule.

**Vocabulaire**
- *Programmer la suppression* : la décision d'un Propriétaire. Elle ouvre le délai et suspend l'organisation.
- *Délai* : les 14 jours entre cette décision et l'effacement (Q2).
- *Organisation suspendue* : plus personne ne l'utilise ni ne lit ses données ; rien n'est encore effacé.
- *Effacement* : la destruction de toutes les données de l'organisation, sans retour possible.
- *Trace de suppression* : le peu que la plateforme garde pour prouver l'effacement (FR-15).

## Utilisateurs et scénarios

- **US-1** : En tant que Propriétaire, je veux supprimer mon organisation et tout ce qu'elle contient, afin de ne rien laisser derrière moi.
- **US-2** : En tant que Propriétaire, je veux pouvoir annuler pendant quelques jours, afin qu'une erreur ou un compte volé ne détruise pas tout.
- **US-3** : En tant que membre, je veux savoir que l'organisation va être supprimée et à quelle date, afin de ne pas croire à une panne.
- **US-4** : En tant que personne membre de plusieurs organisations, je veux garder mon compte et mes autres organisations intacts.
- **US-5** : En tant qu'opérateur de la plateforme, je veux pouvoir prouver qu'une organisation a été effacée et à quelle date, sans rien garder de son contenu.

## Exigences fonctionnelles

### Programmer

- **FR-1** : Un Propriétaire, et lui seul, DOIT pouvoir programmer la suppression de son organisation, depuis les réglages de l'organisation. L'accord d'un seul Propriétaire suffit, même s'il y en a plusieurs (Q1). Pour les autres rôles, l'action n'est pas proposée, et une demande directe est refusée et inscrite au journal d'audit.
- **FR-2** : Avant de confirmer, la personne DOIT voir la date de l'effacement et le nombre de membres, de bases et de documents concernés, sans aucun nom de base ou de document. Elle DOIT saisir le nom exact de l'organisation ; sinon, rien ne se passe (Q3).
- **FR-3** : La confirmation DOIT dire, et rien de plus : « L'accès est coupé tout de suite pour tout le monde. Tout sera effacé le <date>. Vous pouvez annuler jusque-là. » Aucune phrase d'aide n'est ajoutée aux écrans.

### Pendant le délai

- **FR-4** : Dès la décision, l'organisation DOIT être suspendue pour tous ses membres, Propriétaires compris : toute lecture, recherche, question ou modification est refusée dès la requête suivante, avec le même message, « Cette organisation sera supprimée le <date>. ». Ce refus ne vaut que pour ses membres ; pour les autres, elle reste inexistante (001, FR-37).
- **FR-5** : Le travail en cours DOIT s'arrêter : une réponse, une analyse ou un workflow s'arrête au plus tard à son prochain enregistrement, et sa dépense reste comptée. Aucun document n'est plus lu ni indexé, aucun dossier Drive n'est plus synchronisé, et aucun appel à un modèle, à Google ou à un serveur externe ne part plus pour cette organisation.
- **FR-6** : L'organisation DOIT rester visible dans la liste des organisations de ses membres, avec la date de l'effacement. Un membre PEUT encore la quitter ; la règle du dernier Propriétaire demeure (001, FR-28).
- **FR-7** : Les invitations en attente DOIVENT être révoquées à la décision. Aucune ne peut être créée ni acceptée pendant le délai. Une annulation ne les rétablit pas.
- **FR-8** : Tout Propriétaire DOIT pouvoir annuler jusqu'à la date prévue. L'organisation retrouve alors ses membres, ses droits, ses réglages et ses données. Un travail arrêté n'est pas repris de lui-même ; un document en attente l'est, et Drive reprend à sa synchronisation suivante.
- **FR-9** : Le délai ne suspend pas les autres suppressions : une conversation dont la durée de conservation se termine est effacée comme d'habitude (014).

### Effacer

- **FR-10** : À la date prévue, l'organisation DOIT cesser d'exister pour tout le monde, même si l'effacement n'a pas encore commencé : elle disparaît des listes, ne peut plus être rétablie, et répond comme une organisation inexistante. L'effacement DOIT être terminé dans les 24 heures.
- **FR-11** : L'effacement DOIT détruire **toutes** les données de l'organisation :
  - membres, invitations, réglages, règles de modèles, limites et dépenses par personne ;
  - bases, documents, originaux, passages, index, aperçus et fichiers temporaires ;
  - branchements Drive et ce que Forge en a retenu ;
  - agents, versions, brouillons, workflows, exécutions, analyses et partages ;
  - conversations, messages, mémoire de l'assistant et fichiers joints ;
  - serveurs d'outils et leurs secrets ;
  - **journal d'audit et journal d'usage** (Q4). Cette règle remplace la 001, FR-40, pour ce seul cas.
- **FR-12** : L'effacement NE DOIT PAS toucher : les comptes et les sessions des personnes, leurs connexions Google personnelles, leurs autres organisations, leurs fichiers dans Google Drive, ni les fichiers déjà envoyés vers Google Docs ou Sheets, qui sont dans leur propre Drive.
- **FR-13** : Le total mensuel de la plateforme DOIT garder la dépense de l'organisation effacée. Supprimer puis recréer une organisation ne rouvre donc pas de budget à la plateforme (013).
- **FR-14** : Un effacement interrompu (panne, arrêt, fichier verrouillé) DOIT reprendre seul jusqu'au bout, sans rien rendre visible entre-temps. Il n'est déclaré terminé que lorsque plus aucune donnée ni aucun fichier ne reste.
- **FR-15** : La plateforme DOIT garder, pendant 365 jours, une trace de suppression : identifiant de l'organisation, identifiant du compte qui l'a décidée, dates de la décision et de la fin de l'effacement. Elle ne contient ni nom, ni adresse, ni contenu, ni nombre. Aucun écran ne la montre (Q5).

### Journal

- **FR-16** : Programmer, annuler et être refusé DOIVENT être inscrits au journal d'audit de l'organisation, avec leur auteur et leur date. Ces entrées sont lisibles après une annulation et effacées avec le reste sinon. Les journaux techniques ne contiennent que des identifiants, jamais le nom de l'organisation.

## Exemples

| Situation | Entrée | Comportement attendu |
|---|---|---|
| 1. Nominal | Alice, Propriétaire d'Acme, saisit « Acme » et confirme le 3 mars. | Tout est coupé aussitôt. Le 17 mars, tout est effacé. |
| 2. Regret | Eve, l'autre Propriétaire, annule le 10 mars. | Acme revient comme avant ; seules les invitations en attente sont perdues. |
| 3. Rôle insuffisant | Bob, Admin, envoie la demande sans passer par l'écran. | Refus, inscrit au journal d'audit. |
| 4. Mauvais nom | Alice saisit « acme ». | Rien ne se passe ; le bouton reste inactif et le serveur refuse aussi. |
| 5. Deux organisations | Carole est membre d'Acme et de Globex. | Elle voit Acme avec sa date, et continue dans Globex. |
| 6. Pendant une réponse | L'assistant répond à Carole au moment de la décision. | La réponse s'arrête ; sa dépense est comptée. |
| 7. Panne | Le serveur s'arrête au milieu de l'effacement. | L'effacement reprend au redémarrage ; Acme n'est jamais revue. |

## Critères d'acceptation

Les tests utilisent des modèles factices, un faux Google, un faux serveur d'outils et une horloge factice. Personnes : Alice et Eve (Propriétaires d'Acme), Bob (Admin), Carole (Membre d'Acme et de Globex), Dave (Invité), Gina (Propriétaire de Globex).

- **AC-1** (US-1, FR-1, FR-16) : **Étant donné** Acme, **quand** Alice programme la suppression, **alors** elle est acceptée sans l'accord d'Eve et inscrite au journal. **Quand** Bob, Carole ou Dave la demande, **alors** c'est refusé et inscrit, et l'écran ne la leur propose pas. **Quand** Gina la demande, **alors** la réponse est celle d'une organisation inexistante.
- **AC-2** (FR-2, FR-3) : **Quand** Alice ouvre la confirmation, **alors** elle voit la date et les trois nombres, sans aucun nom de base ni de document, y compris d'une base qu'elle ne lit pas. **Quand** elle saisit un autre nom, une casse différente ou rien, **alors** l'écran et le serveur refusent, et rien ne change.
- **AC-3** (US-3, FR-4) : **Étant donné** Acme suspendue, **pour chaque** fonction du serveur qui lit ou modifie une organisation, sauf voir la suppression, l'annuler et quitter, **quand** Alice, Bob, Carole ou Dave l'appelle, **alors** elle est refusée avec le message daté et ne renvoie aucune donnée. Une fonction nouvelle oubliée fait échouer ce test.
- **AC-4** (FR-5) : **Étant donné** une réponse, une analyse et un workflow en cours, un document en attente et un dossier Drive à synchroniser, **quand** Alice programme la suppression, **alors** les trois s'arrêtent, leur dépense est comptée, et aucun appel au modèle factice, au faux Google ni au faux serveur d'outils ne part après l'arrêt.
- **AC-5** (US-4, FR-6) : **Étant donné** Acme suspendue, **quand** Carole ouvre Forge, **alors** Acme est listée avec sa date et Globex fonctionne comme avant. Carole peut quitter Acme ; un Propriétaire seul ne le peut pas.
- **AC-6** (FR-7) : **Étant donné** une invitation en attente, **quand** la suppression est programmée, **alors** elle ne peut plus être acceptée, aucune autre ne peut être créée, et l'annulation ne la rétablit pas.
- **AC-7** (US-2, FR-8) : **Étant donné** Acme suspendue depuis 13 jours, **quand** Eve annule, **alors** membres, rôles, réglages, bases, conversations et agents sont identiques à avant, le document en attente est indexé, et une question obtient une réponse. Bob, Carole et Dave ne peuvent pas annuler.
- **AC-8** (FR-10) : **Étant donné** la date atteinte et l'effacement pas encore commencé, **quand** Eve annule ou que Carole liste ses organisations, **alors** Acme est inexistante. **Quand** une annulation et le début de l'effacement arrivent ensemble, **alors** un seul gagne : Acme est entière, ou effacée.
- **AC-9** (US-1, FR-11) : **Étant donné** Acme avec au moins une donnée de **chaque** sorte et des textes témoins, **quand** l'effacement est terminé, **alors** une lecture sans filtre de toutes les données de Forge ne trouve plus rien d'Acme ni aucun témoin, et aucun fichier d'Acme ne reste sur le disque. Une nouvelle sorte de donnée oubliée fait échouer ce test.
- **AC-10** (US-4, FR-12, FR-13) : **Étant donné** le même effacement, **alors** les données de Globex sont identiques à avant, les comptes, sessions et connexions Google personnelles restent, aucune demande de suppression n'est envoyée à Google, et le total mensuel de la plateforme n'a pas baissé.
- **AC-11** (FR-14) : **Pour chaque** interruption (arrêt entre deux étapes, fichier verrouillé, base de données indisponible), **quand** le travail reprend, **alors** l'effacement se termine, sans jamais rendre Acme visible ni se déclarer terminé trop tôt.
- **AC-12** (US-5, FR-15, FR-16) : **Étant donné** l'effacement terminé, **alors** la trace contient exactement les quatre champs prévus, aucune fonction du serveur ne la renvoie, et elle disparaît après 365 jours. Aucun journal ne contient le nom d'Acme.
- **AC-13** (FR-9) : **Étant donné** une conversation dont la conservation se termine pendant le délai, **quand** ce jour passe, **alors** elle est effacée, et une annulation ne la ramène pas.
- **AC-14** (FR-3, FR-6) : **Étant donné** un clavier seul ou un écran de téléphone, **quand** Alice programme puis annule, **alors** tout est possible, et le résultat est annoncé au lecteur d'écran.

## Exigences non fonctionnelles

- **Sécurité** : l'effacement traverse toutes les données d'une organisation. Le plan dira avec quels droits, les plus étroits possible, et un ADR le notera, comme le sort du journal d'audit. Les tests de droits, de fuite et d'effacement rejoignent la suite de sécurité.
- **Coût** : aucun appel à un modèle.
- **Durée** : la décision prend effet en moins de 2 secondes ; l'effacement ne ralentit pas les autres organisations.
- **Simplicité** : aucun mot technique à l'écran, aucune dépendance nouvelle sans justification.

## Hors périmètre

- **Exporter** les données avant la suppression (Q6). Les originaux se téléchargent un par un, comme aujourd'hui, avant de programmer.
- **Effacer sans délai**, ou choisir la durée du délai (Q2).
- **Prévenir par courriel** : Forge n'en envoie pas (Q7).
- Supprimer son **compte** personnel (Q8).
- L'effacement dans les **sauvegardes** : à régler avec le déploiement (H2).
- La suppression d'une organisation **par l'opérateur**, y compris une organisation abandonnée (Q9).
- **Retirer à Google** les autorisations personnelles (006, 022, 023) : chacun le fait déjà lui-même.

## Hypothèses

- **H1** : le processus de fond reste allumé, comme pour la 014. S'il est arrêté, l'effacement attend son retour ; l'organisation reste inexistante pour tous.
- **H2** : Forge n'a pas encore de sauvegardes. La spec de déploiement devra dire combien de temps elles gardent une organisation effacée.

## Risques connus

- **Un Propriétaire malveillant ou un compte volé** coupe toute l'organisation d'un geste. Le délai permet à un autre Propriétaire d'annuler. S'il n'y en a pas d'autre, personne ne le peut : avoir deux Propriétaires est le conseil à donner aux clients.
- **Un Propriétaire absent** peut ne pas voir la décision pendant 14 jours, faute de courriel.
- **Dispute** : deux Propriétaires peuvent programmer et annuler tour à tour. Le journal le montre ; Forge ne tranche pas.

## Décisions prises par l'agent (2026-12-29)

L'utilisateur a accepté d'avance les recommandations de l'agent. Aucune question ne reste ouverte ; chaque décision peut être revue avant le plan.

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Un seul Propriétaire suffit | L'ADR-0002 donne ce droit à chaque Propriétaire ; exiger tous les accords bloquerait si l'un est injoignable | Accord de tous les Propriétaires, ou de deux |
| Q2 | Délai fixe de 14 jours, organisation suspendue tout de suite | Assez long pour voir une erreur, assez court pour tenir la promesse d'effacer ; une organisation encore active recevrait des données condamnées | Effacement immédiat ; 30 jours ; organisation utilisable pendant le délai |
| Q3 | Saisir le nom exact | Empêche le clic par erreur, sans dépendre de Google | Simple bouton « Confirmer » ; nouvelle connexion exigée |
| Q4 | Le journal d'audit est effacé avec le reste | Il contient l'activité de personnes ; le garder contredirait « tout effacer » | Garder le journal un an ; le garder sans les noms |
| Q5 | Trace minimale de quatre champs, 365 jours | Il faut pouvoir prouver l'effacement et savoir qui l'a décidé | Aucune trace ; garder le nom de l'organisation |
| Q6 | Pas d'export | C'est une fonction entière, utile aussi sans suppression ; elle mérite sa spec | Archive de tous les documents avant l'effacement |
| Q7 | Aucun courriel | Forge n'a aucun envoi ; en ajouter un demanderait un service de plus | Prévenir tous les membres |
| Q8 | Les comptes restent | Un compte peut servir dans d'autres organisations | Supprimer les comptes sans autre organisation |
| Q9 | L'opérateur ne supprime rien | Il n'a aucun accès implicite (001, FR-36) | Un droit de suppression pour l'opérateur |
| Q10 | Les membres voient la date | Sinon, la coupure ressemble à une panne | L'organisation disparaît sans explication |
| Q11 | Le total de la plateforme garde la dépense | L'argent a été dépensé ; le plafond protège l'opérateur | Déduire la dépense effacée |
| Q12 | Deux specs, 030 puis 031 | Les deux fonctions sont indépendantes et dépasseraient ensemble 30 tâches | Une seule spec |
