---
id: "031"
title: Accès de support de l'opérateur
status: in-progress  # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 031 — Accès de support de l'opérateur

> **Lecture.** « Qn » renvoie aux décisions en fin de document, et « Hn » aux hypothèses.
>
> **Déjà décidé, à ne pas rouvrir** :
> - l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md), D3, règle 3 : « L'opérateur de la plateforme ne lit pas les données des clients. […] Un accès de support se demande explicitement à l'organisation, il est limité dans le temps et journalisé » ; règle 1 : « l'admin gère, il ne lit pas » ;
> - la spec [001](../001-organisations-auth-rbac/spec.md), FR-36 : aucun rôle ni permission ne donne accès à toutes les organisations, et l'application ne contourne jamais l'isolation. Elle a reporté ce mécanisme ici ;
> - la constitution : X (isolation, test de fuite), XI (permissions, aucune élévation), et la règle « aucun contenu dans les journaux ».
>
> La suppression d'une organisation est dans la spec [030](../030-suppression-d-une-organisation/spec.md), à faire avant celle-ci.

## Contexte et objectif

Quand un client signale un problème (« mes documents ne sont plus indexés »), l'opérateur de Forge n'a aujourd'hui aucun moyen de regarder, dans l'application, ce qui se passe chez lui. Il ne lui reste que la lecture directe de la base de données : sans accord, sans limite et sans trace, et tout le contenu y est visible.

Cette spec donne un chemin honnête : l'opérateur **demande**, un Propriétaire **accepte**, l'opérateur voit pendant quelques heures une **fiche de dépannage** sans aucun contenu, et chaque consultation est inscrite au journal de l'organisation.

**Vocabulaire**
- *Opérateur* : une personne qui exploite Forge, désignée hors de l'application (FR-1).
- *Code de support* : un code propre à l'organisation, que ses Propriétaires voient et donnent à l'opérateur par le moyen de leur choix.
- *Accès de support* : l'autorisation donnée par un Propriétaire à un opérateur, pour une durée fixée.
- *Fiche de dépannage* : la liste fermée des informations visibles pendant l'accès (FR-9).

## Utilisateurs et scénarios

- **US-1** : En tant qu'opérateur, je veux voir l'état technique de l'organisation d'un client qui me demande de l'aide, afin de trouver la cause sans lire ses données.
- **US-2** : En tant que Propriétaire, je veux décider qui regarde, pourquoi et jusqu'à quand, et pouvoir arrêter l'accès à tout moment.
- **US-3** : En tant que Propriétaire ou Admin, je veux retrouver dans le journal ce que l'opérateur a consulté.
- **US-4** : En tant que membre, je veux la garantie que ni mes conversations, ni mes documents, ni leurs noms ne sont montrés à l'opérateur.

## Exigences fonctionnelles

### Qui est opérateur

- **FR-1** : Les opérateurs DOIVENT être désignés par un réglage de la plateforme, par l'adresse vérifiée de leur compte. Aucun écran et aucune fonction du serveur ne permet d'en ajouter. Par défaut, il n'y en a aucun, et rien de cette spec n'est visible (Q1).
- **FR-2** : Être opérateur NE DOIT donner, à lui seul, accès à aucune organisation, ni à la liste des organisations, ni à leur nombre. Pour toute autre personne, les fonctions de l'opérateur répondent comme inexistantes.

### Demander

- **FR-3** : Un opérateur DOIT pouvoir demander un accès en donnant le code de support, un motif de 10 à 300 caractères et une durée : 1, 24 ou 72 heures (24 par défaut, Q3).
- **FR-4** : La réponse à une demande DOIT être la même que le code existe ou non : « Demande envoyée si ce code est valide. » Un opérateur est limité à 10 demandes par heure (Q4).
- **FR-5** : Le code DOIT être impossible à deviner et ne rien révéler de l'organisation. Seuls les Propriétaires le voient, et ils PEUVENT le remplacer ; l'ancien cesse aussitôt de fonctionner.
- **FR-6** : Une demande sans réponse DOIT expirer après 7 jours. Un opérateur a au plus une demande ou un accès par organisation. Un opérateur qui est membre de l'organisation ne peut pas y demander d'accès, et un accès ouvert s'arrête s'il en devient membre : personne n'approuve sa propre demande.

### Accepter, refuser, arrêter

- **FR-7** : Un Propriétaire, et lui seul, DOIT pouvoir accepter ou refuser. Il voit l'adresse de l'opérateur, le motif, affiché en simple texte, et la durée. La durée court à partir de l'acceptation et ne peut pas être prolongée ; il faut une nouvelle demande.
- **FR-8** : Tout Propriétaire DOIT pouvoir arrêter l'accès à tout moment. L'arrêt, la fin de la durée et le retrait d'un opérateur du réglage prennent effet dès la requête suivante, page déjà ouverte comprise. Tant qu'un accès est ouvert, les Propriétaires et les Admins voient « Accès de support ouvert jusqu'au <date et heure> » sur tous les écrans de l'organisation, avec le bouton « Arrêter » pour les Propriétaires.

### Ce que voit l'opérateur

- **FR-9** : Pendant l'accès, l'opérateur DOIT voir la fiche de dépannage, limitée à cette **liste fermée** :
  - *Organisation* : son nom, sa date de création, le nombre de membres par rôle ;
  - *Réglages* : modèles permis, limites de dépense, options activées ou non ;
  - *Documents* : pour chaque base, désignée par un numéro, le nombre de documents par état et les raisons d'erreur, sous leur forme codée ;
  - *Drive* : pour chaque dossier branché, désigné par un numéro, son état, la date de la dernière synchronisation et la raison codée d'un échec ;
  - *Erreurs* : les 100 derniers échecs des 30 derniers jours : date, type d'agent, modèle, raison codée ;
  - *Dépense* : le total du mois.
- **FR-10** : L'opérateur NE DOIT jamais recevoir, même vide ou masqué : une question, une réponse, un passage, un document, une instruction, un titre, un motif de workflow, une adresse ou un secret de serveur d'outils ; le nom d'une base, d'un document, d'un agent, d'un workflow, d'un dossier ou d'un membre ; l'adresse ou l'identifiant d'une personne ; une dépense par personne ; le journal d'audit.
- **FR-11** : L'accès DOIT être en **lecture seule** : aucune modification, aucune relance, aucun appel à un modèle ni à Google (Q6). Il ne donne aucun des droits d'un membre, et ne porte que sur l'organisation qui l'a accepté.
- **FR-12** : Si l'opérateur doit voir un contenu, un membre l'invite et le partage avec lui par les moyens ordinaires, visibles de tous. Aucun raccourci n'existe.

### Traces

- **FR-13** : Le journal d'audit de l'organisation DOIT recevoir : la demande, l'acceptation, le refus, l'arrêt, la fin et **chaque consultation**, avec la partie de la fiche regardée et l'opérateur. Le motif n'y est pas recopié. Une demande avec un code inconnu n'est inscrite que dans les journaux techniques, sans le code.
- **FR-14** : Les Propriétaires DOIVENT pouvoir relire leurs 50 dernières demandes avec leur motif, leur issue et leurs dates. Tout est effacé avec l'organisation (030).
- **FR-15** : Une organisation suspendue (030) DOIT fermer tout accès ouvert et toute demande en attente ; son code ne fonctionne plus. Une annulation ne les rouvre pas ; le code refonctionne.

## Exemples

| Situation | Entrée | Comportement attendu |
|---|---|---|
| 1. Nominal | Alice donne le code d'Acme à Omar, opérateur. Il demande 24 heures : « Documents bloqués depuis lundi ». Alice accepte. | Omar voit « Base 2 : 14 documents en erreur, raison : document protégé ». Le journal d'Acme l'indique. |
| 2. Refus | Eve refuse. | Omar voit « Refusée ». Il ne voit rien d'Acme. |
| 3. Code faux | Omar saisit un code au hasard. | Même réponse qu'en 1 ; aucune organisation n'est prévenue. |
| 4. Arrêt | Alice clique sur « Arrêter » pendant qu'Omar lit la fiche. | Son clic suivant répond que l'accès est terminé. |
| 5. Curiosité | Omar, avec l'accès à Acme, demande la fiche de Globex, ou une conversation d'Acme. | Inexistante, dans les deux cas. |
| 6. Motif piégé | Le motif contient une balise et un lien. | Affiché en simple texte. |

## Critères d'acceptation

Les tests utilisent des modèles factices et une horloge factice. Personnes : Alice et Eve (Propriétaires d'Acme), Bob (Admin), Carole (Membre), Dave (Invité), Gina (Propriétaire de Globex), Omar (opérateur, membre d'aucune des deux).

- **AC-1** (FR-1, FR-2) : **Étant donné** la configuration par défaut, **alors** personne n'est opérateur. **Étant donné** Omar désigné, sans accès, **pour chaque** fonction du serveur liée à une organisation, **quand** il l'appelle, **alors** Acme et Globex sont inexistantes, et rien ne lui dit combien d'organisations existent. **Quand** Alice appelle une fonction de l'opérateur, **alors** elle est inexistante.
- **AC-2** (FR-3, FR-4, FR-5) : **Quand** Omar demande avec un bon code, un code faux et un ancien code remplacé, **alors** les trois réponses sont identiques, et seule la première crée une demande. Un motif trop court ou une autre durée est refusé. La onzième demande en une heure est refusée.
- **AC-3** (FR-5) : **Quand** Alice ouvre les réglages, **alors** elle voit le code et peut le remplacer. **Quand** Bob, Carole ou Dave le demande, **alors** c'est refusé.
- **AC-4** (US-2, FR-7) : **Étant donné** une demande, **quand** Bob, Carole, Dave ou Gina l'accepte ou la refuse, **alors** rien ne change. **Quand** Alice l'accepte, **alors** Omar voit la fiche d'Acme, et la durée part de cet instant.
- **AC-5** (FR-6) : **Étant donné** une demande de 7 jours, **alors** elle ne peut plus être acceptée. Une deuxième demande pour Acme est refusée tant que la première est ouverte. **Quand** Omar est membre d'Acme, **alors** sa demande est refusée ; **quand** il le devient, **alors** son accès s'arrête.
- **AC-6** (US-2, FR-8) : **Pour chaque** fin (arrêt par Eve, durée écoulée, Omar retiré du réglage), **alors** la requête suivante d'Omar ne renvoie rien d'Acme. Pendant l'accès, Alice et Bob voient le bandeau, seule Alice a « Arrêter », et Carole et Dave ne voient rien.
- **AC-7** (US-1, FR-9) : **Étant donné** des documents en erreur, un dossier Drive en échec et une panne de modèle, **quand** Omar ouvre la fiche, **alors** il trouve chaque raison, avec des nombres exacts.
- **AC-8** (US-4, FR-10) : **Étant donné** des textes témoins dans **chaque** champ libre d'Acme et chaque nom, **quand** Omar ouvre toutes les parties de la fiche, **alors** les réponses du serveur ne contiennent que les champs de FR-9, aucun témoin sauf le nom de l'organisation, et aucun identifiant de personne. Un champ ajouté sans être prévu fait échouer ce test.
- **AC-9** (FR-11, FR-12) : **Étant donné** l'accès ouvert, **quand** Omar appelle chaque fonction ordinaire d'Acme, en lecture ou en écriture, **alors** Acme est inexistante pour lui. **Quand** il vise la fiche de Globex, **alors** elle est inexistante. Une lecture sans filtre faite pendant l'accès à Acme ne lit aucune donnée de Globex (test de fuite). **Quand** Bob invite Omar comme Invité et qu'il accepte, **alors** son accès de support s'arrête, et il n'a que les droits ordinaires d'un Invité.
- **AC-10** (US-3, FR-13, FR-14) : **Étant donné** une demande acceptée, trois consultations et un arrêt, **alors** Bob trouve ces six événements au journal, sans le motif, et Alice relit la demande avec son motif. Un code faux ne laisse aucune trace chez une organisation, et le code saisi n'est dans aucun journal.
- **AC-11** (FR-15) : **Étant donné** un accès ouvert et une demande d'un autre opérateur en attente, **quand** Alice programme la suppression d'Acme, **alors** les deux se ferment et le code ne fonctionne plus ; **quand** Eve annule, **alors** seul le code refonctionne. Après l'effacement, aucune demande ne reste.
- **AC-12** (FR-7) : **Étant donné** un motif avec une balise, une image distante et une consigne, **quand** Alice le lit, **alors** il s'affiche en texte et rien n'est chargé.
- **AC-13** (FR-8) : **Étant donné** un clavier seul ou un écran de téléphone, **quand** Omar demande et Alice accepte puis arrête, **alors** tout est possible, et chaque changement est annoncé au lecteur d'écran.

## Exigences non fonctionnelles

- **Sécurité** : l'accord est vérifié à **chaque** requête, dans le serveur et dans la base de données. Un ADR notera comment, puisque la 001 (FR-36) interdit tout contournement de l'isolation. Les tests de droits, de fuite et de journaux rejoignent la suite de sécurité.
- **Coût** : aucun appel à un modèle.
- **Durée** : la fiche s'ouvre en moins de 2 secondes pour 10 000 documents.
- **Simplicité** : écrans sans phrase d'aide, aucun mot technique du côté du Propriétaire.

## Hors périmètre

- **Lire un contenu** ou agir à la place d'un membre (« se connecter en tant que ») (Q5).
- **Réparer** depuis la fiche : relancer un document, changer un réglage (Q6).
- **Prévenir par courriel** le Propriétaire d'une demande : Forge n'en envoie pas ; l'opérateur le prévient lui-même.
- Un **tableau de bord** de la plateforme, ou la liste des organisations.
- Un accès **sans accord** en cas d'urgence (Q7).
- Une messagerie de support ou des tickets.

## Hypothèses

- **H1** : la 030 est faite avant ; la suspension et l'effacement existent.
- **H2** : les raisons d'erreur sont déjà enregistrées sous forme codée, sans contenu. Le plan le vérifiera pour chaque partie de la fiche.

## Risques connus

- **Accès direct aux serveurs** : cette spec ne peut pas empêcher la personne qui administre les machines de lire la base de données. Elle lui évite d'en avoir besoin. Limiter et tracer cet accès-là relève du déploiement ; il ne faut pas promettre plus aux clients.
- **Fiche insuffisante** : certaines pannes demanderont un contenu. Le client le partagera par un moyen ordinaire (FR-12).
- **Compte d'opérateur volé** : il ne donne rien sans l'accord d'un Propriétaire, puis seulement une fiche sans contenu.
- **Petite organisation** : avec deux membres, un échec à une heure précise peut désigner quelqu'un. Le Propriétaire le sait en acceptant.

## Décisions prises par l'agent (2026-12-29)

L'utilisateur a accepté d'avance les recommandations de l'agent. Aucune question ne reste ouverte ; chaque décision peut être revue avant le plan.

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Opérateurs désignés par un réglage de la plateforme, aucun par défaut | Un écran pour créer des opérateurs serait la cible idéale d'une attaque | Un rôle « super-admin » donné dans l'application |
| Q2 | L'opérateur demande avec un code, un Propriétaire accepte | C'est la règle de l'ADR-0002 ; le code évite de montrer la liste des clients | Le Propriétaire ouvre seul ; l'opérateur cherche par nom |
| Q3 | 1, 24 ou 72 heures, sans prolongation | Couvre un dépannage, week-end compris ; prolonger rendrait l'accès permanent | Durée libre ; 7 jours |
| Q4 | Même réponse pour un code faux, 10 demandes par heure | Sinon, un code juste se reconnaîtrait à la réponse | Dire « code inconnu » |
| Q5 | Aucun contenu, jamais, même avec accord | Un Propriétaire ne lit pas lui-même les bases des autres : il ne peut pas en donner la lecture | Une option « autoriser la lecture des documents » |
| Q6 | Lecture seule | Une action de l'opérateur chez un client demanderait ses propres règles et validations | Relancer un document en erreur |
| Q7 | Aucun accès d'urgence sans accord | L'exception deviendrait le chemin habituel | Un accès « bris de glace » journalisé |
| Q8 | Propriétaire seul pour accepter ; Admin informé | C'est une décision de gouvernance, comme la suppression | Les Admins acceptent aussi |
| Q9 | Chaque consultation journalisée | Le client doit pouvoir vérifier, pas seulement croire | Journaliser seulement l'ouverture |

## Précisions du plan (2026-12-29)

- La **durée** d'un échec n'est enregistrée nulle part : elle ne figure pas dans la fiche (H2).
- FR-4 et FR-6 : une demande avec un code faux, ou chez une organisation où elle est impossible (membre, demande déjà ouverte, organisation suspendue), apparaît « En attente » dans la liste de l'opérateur, puis expire. Sinon, la liste dirait ce que la réponse cache. Une deuxième demande avec le **même code saisi**, juste ou faux, est refusée ouvertement.
