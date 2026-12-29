---
id: "019"
title: Modèles de workflows prêts à copier
status: done    # draft → planned → ready → in-progress → review → done
created: 2026-12-24
owner: utilisateur
---

# Spec 019 — Modèles de workflows prêts à copier

> **Lecture.** « Qn » renvoie aux décisions de l'utilisateur et « Hn » aux hypothèses, en fin de document.
>
> **Déjà décidé, à ne pas rouvrir** : l'[ADR-0013](../../docs/adr/0013-workflows-assembles-par-blocs.md) (cinq blocs, suite simple de 2 à 6 étapes, droits de la personne qui lance, coût maximal avant chaque lancement) ; l'[ADR-0016](../../docs/adr/0016-pause-longue-et-budget-mis-de-cote.md) ; toutes les règles de la [spec 018](../018-premiers-workflows/spec.md), qui s'appliquent sans changement à une copie.
>
> **Ordre** : 018 (créer et lancer ses workflows) → 020 (les partager) → **019**. Cette spec ne décide rien sur le partage : une copie suit les règles de la [spec 020](../020-partage-workflows/spec.md).

## Contexte et objectif

Avec la 018, chacun peut assembler son propre workflow. Mais l'éditeur s'ouvre presque vide : il faut choisir les blocs, leur ordre, et écrire de bonnes consignes. Pour une personne qui débute, c'est le plus difficile.

Cette spec fournit quelques workflows déjà réglés. La personne en choisit un, en reçoit une copie, choisit ses bases, l'adapte si elle veut et l'enregistre. Elle obtient un workflow ordinaire, qui est à elle.

**Vocabulaire** : le mot « modèle » désigne déjà le modèle d'IA dans l'interface (« Modèle par défaut », choix du modèle au lancement). À l'écran, on dit donc **« exemple »** (Q1). Dans cette spec, un *exemple* est un workflow fourni par Forge ; une *copie* est le workflow qu'une personne en tire.

## Les exemples fournis

Cinq exemples sont proposés (Q2). Les trois premiers sont ceux de la 018. Leurs textes ci-dessous sont ceux que la personne reçoit et peut modifier. Aucun ne nomme une base : la dernière colonne du premier tableau dit seulement quel genre de base convient.

| N° | Exemple | But | Étapes | Documents au plus | Base qui convient |
|---|---|---|---|---|---|
| 1 | Comparer des contrats | Voir les différences entre plusieurs contrats dans un tableau | 5 | 12 | Des contrats |
| 2 | Résumer les nouveautés | Savoir ce qui a été ajouté depuis 30 jours, sans tout lire | 3 | 20 | Des procédures, des notes internes |
| 3 | Préparer une réponse à un client | Écrire une lettre appuyée sur les règles de l'entreprise | 5 | 8 | Des offres, des conditions de vente |
| 4 | Rédiger une fiche pratique | Expliquer une tâche à un collègue, étape par étape | 3 | 5 | Des procédures, des modes d'emploi |
| 5 | Préparer une réunion | Rassembler ce qui est déjà décidé et ce qui reste à trancher | 5 | 8 | Des comptes rendus, des dossiers de projet |

### 1. Comparer des contrats

| N° | Bloc | Nom de l'étape | Réglage |
|---|---|---|---|
| 1 | Demander | Que voulez-vous comparer ? | « Quel type de contrat ? » (courte, obligatoire) ; « Quels points comparer ? Par exemple : préavis, pénalités, durée. » (courte, obligatoire) |
| 2 | Chercher | Trouver les contrats | Par sujet : « contrat », plus la réponse 1 ; 12 documents |
| 3 | Faire valider | Vérifier la liste | « Retirez les contrats inutiles ou qui ne sont plus en cours. » |
| 4 | **Lire** | Lire chaque contrat | « Relève les points demandés au départ, avec les dates, durées et montants exacts. Si un point n'est pas dans le document, dis-le. » |
| 5 | **Rédiger** | Tableau des différences | « Fais un tableau : une ligne par contrat, une colonne par point demandé. Écris "non trouvé" quand un point manque. Termine par les différences les plus importantes. » |

### 2. Résumer les nouveautés

| N° | Bloc | Nom de l'étape | Réglage |
|---|---|---|---|
| 1 | Chercher | Trouver les nouveautés | Documents récents, depuis 30 jours ; 20 documents |
| 2 | **Lire** | Lire les nouveautés | « Relève ce qui change, pour qui, et à partir de quand. » |
| 3 | **Rédiger** | Résumé du mois | « Écris trois lignes par document, le plus important d'abord. » |

Il n'a pas de question au départ. Il lit sans montrer la liste avant : l'écran de lancement le dit déjà (018, FR-10).

### 3. Préparer une réponse à un client

| N° | Bloc | Nom de l'étape | Réglage |
|---|---|---|---|
| 1 | Demander | La demande du client | « Quel est le sujet, en quelques mots ? » (courte, obligatoire) ; « Collez le message du client. » (longue, obligatoire) |
| 2 | Chercher | Trouver les règles utiles | Par sujet : « offre, conditions de vente, garantie, délai », plus la réponse 1 ; 8 documents |
| 3 | **Rédiger** | Points de la réponse | « Fais la liste des faits utiles pour répondre au client, chacun avec sa source. Signale ce que les documents ne disent pas. » |
| 4 | Faire valider | Vérifier les faits | « Contrôlez ces faits avant que la lettre soit écrite. » |
| 5 | **Rédiger** | Lettre au client | « Écris une lettre polie, d'une page au plus, à partir de ces faits seulement. Commence par une salutation, écris des paragraphes sans titre ni liste, et finis par une formule de politesse. Ne promets rien d'autre, et ne parle pas de ce que les documents ne disent pas. » |

La lettre se copie sans les numéros de source (018, FR-21). Forge ne l'envoie jamais.

### 4. Rédiger une fiche pratique

| N° | Bloc | Nom de l'étape | Réglage |
|---|---|---|---|
| 1 | Demander | Quelle fiche voulez-vous ? | « Quelle tâche faut-il expliquer ? » (courte, obligatoire) ; « Pour qui est cette fiche ? » (courte, facultative) |
| 2 | Chercher | Trouver les règles à suivre | Par sujet : « procédure, étapes à suivre », plus la réponse 1 ; 5 documents |
| 3 | **Rédiger** | Fiche pratique | « Écris une fiche d'une page : à quoi sert la tâche, ce qu'il faut préparer, les étapes numérotées, les erreurs à éviter. Signale ce que les documents ne disent pas. » |

C'est l'exemple le plus court et le moins cher : il s'appuie sur les passages trouvés, sans lire les documents en entier.

### 5. Préparer une réunion

| N° | Bloc | Nom de l'étape | Réglage |
|---|---|---|---|
| 1 | Demander | Le sujet de la réunion | « Quel est le sujet ? » (courte, obligatoire) ; « Quels points sont à l'ordre du jour ? » (longue, facultative) |
| 2 | Chercher | Trouver les documents utiles | Par sujet : « compte rendu, décision, point en suspens », plus la réponse 1 ; 8 documents |
| 3 | Faire valider | Vérifier la liste | « Retirez les documents sans rapport avec la réunion. » |
| 4 | **Lire** | Lire les documents | « Relève les décisions prises, leurs dates, les engagements de chacun et les points encore ouverts. » |
| 5 | **Rédiger** | Note de préparation | « Écris une note d'une page : le contexte, ce qui est décidé, ce qui reste à trancher, les questions à poser. » |

### Vérification contre les règles de la 018

Les blocs en gras sont payants. « V » veut dire Faire valider.

| Règle (018) | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| De 2 à 6 étapes | 5 | 3 | 5 | 3 | 5 |
| Demander une fois au plus, en premier | oui | absent | oui | oui | oui |
| Chercher une fois, en premier ou juste après Demander | étape 2 | étape 1 | étape 2 | étape 2 | étape 2 |
| Lire une fois au plus, après Chercher, avec un V au plus entre les deux | étape 4, un V | étape 2 | absent | absent | étape 4, un V |
| V après Chercher ou Rédiger, jamais deux de suite ni en dernier | après Chercher | absent | après Rédiger | absent | après Chercher |
| Rédiger en dernier | oui | oui | oui | oui | oui |
| 1 à 5 questions ; seules les réponses courtes servent à chercher | 2 | aucune | 2 | 2 | 2 |
| 20 documents au plus | 12 | 20 | 8 | 5 | 8 |

### Coût maximal annoncé

Ce sont des **calculs**, faits avec la formule de la 018 et les prix du catalogue, pas des mesures. Le montant exact dépend du modèle d'IA et s'affiche au lancement.

| Modèle d'IA de Google | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite | 0,53 $ | 0,69 $ | 0,28 $ | 0,14 $ | 0,44 $ |
| **Gemini 3.8 Flash** | **2,07 $** | **2,74 $** | **1,06 $** | **0,53 $** | **1,73 $** |
| Gemini 4 Neon | 4,14 $ | 5 $ (plafond) | 2,12 $ | 1,06 $ | 3,47 $ |
| Gemini 4 Carbon | 5 $ (plafond) | 5 $ (plafond) | 2,83 $ | 1,42 $ | 4,62 $ |

C'est un maximum réservé, puis rendu pour ce qui n'a pas servi. Pour Gemini 3.8 Flash, le catalogue utilise le prix de 2027 ; jusqu'au 1er janvier 2027, Google facture la moitié.

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin, Membre et Invité de l'organisation (spec 001).

- **US-1** : En tant que débutant, je veux partir d'un exemple qui marche, afin de ne pas inventer les étapes et les consignes.
- **US-2** : En tant que Membre, je veux adapter ma copie sans limite, afin qu'elle corresponde à mon travail et reste à moi.
- **US-3** : En tant que personne qui choisit un exemple, je veux savoir à quoi il sert, ce qu'il demande et quelles étapes sont payantes, avant de le copier.
- **US-4** : En tant que propriétaire d'une base, je veux qu'un exemple ne donne aucun droit sur mes documents.

## Exigences fonctionnelles

### Choisir

- **FR-1** : Après « Créer », puis « Workflow », Forge DOIT proposer de partir de zéro ou d'un des exemples (Q3). Partir de zéro ouvre l'éditeur de la 018, sans changement.
- **FR-2** : Pour chaque exemple, l'écran DOIT montrer, avant toute copie : son nom, son but, le genre de base qui convient, le nom et le bloc de chaque étape, les questions posées au départ, et les étapes payantes. Il dit que le coût maximal s'affichera avant le lancement (Q4).
- **FR-3** : Toute personne qui peut créer un workflow DOIT voir les mêmes exemples, dans toutes les organisations. Les Invités NE DOIVENT pas les voir (018, FR-1).
- **FR-4** : Regarder ou choisir un exemple NE DOIT rien enregistrer, n'appeler aucun modèle d'IA et ne rien coûter.

### Copier et adapter

- **FR-5** : Choisir un exemple DOIT ouvrir l'éditeur de la 018, rempli avec le nom, la description, les étapes et les réglages de l'exemple. Aucune base ni aucun modèle par défaut n'est choisi. L'écran dit quoi faire : « Choisissez vos bases, puis adaptez les étapes si vous le souhaitez. »
- **FR-6** : Chaque exemple DOIT pouvoir être enregistré et lancé après le seul choix d'une base. Aucun autre réglage n'est laissé vide.
- **FR-7** : La personne DOIT pouvoir tout modifier dans sa copie, avant et après l'enregistrement, comme si elle l'avait écrite : nom, étapes, ordre, consignes, questions, bases, modèle.
- **FR-8** : Rien n'est enregistré avant « Créer » ou « Essayer ». Quitter sans avoir rien modifié ne demande pas de confirmation ; après une modification, l'avertissement habituel s'affiche. **Complété par la [021](../021-decrire-son-besoin/spec.md)** : une proposition non enregistrée demande toujours une confirmation.
- **FR-9** : La copie enregistrée DOIT être un workflow ordinaire, dont la personne est propriétaire. Toutes les règles de la 018 s'y appliquent : contrôle des étapes, nombre maximal de workflows, bases lisibles, accord et coût au lancement, journaux. Venir d'un exemple ne dispense d'aucun contrôle.
- **FR-10** : La copie DOIT être indépendante. Modifier ou supprimer une copie ne change ni l'exemple ni une autre copie. Changer ou retirer un exemple dans une nouvelle version de Forge ne change aucune copie. On PEUT copier plusieurs fois le même exemple.

### Contenu et sécurité

- **FR-11** : Un exemple NE DOIT contenir ni base, ni document, ni donnée d'une organisation ou d'une personne, ni modèle d'IA. Il ne contient que des textes écrits par Forge et les réglages des cinq blocs.
- **FR-12** : Un exemple NE DOIT donner aucun droit. Seules les bases que la personne peut lire lui sont proposées, et le genre de base conseillé ne dit jamais si une telle base existe.
- **FR-13** : Personne, administrateurs compris, NE DOIT pouvoir modifier, ajouter ou retirer un exemple depuis l'interface. Les exemples changent avec les versions de Forge.
- **FR-14** : Une fois copiés, les textes d'un exemple DOIVENT être traités comme ceux de n'importe quel créateur : des données délimitées, sans confiance particulière (018, FR-31).
- **FR-15** : Chaque exemple fourni DOIT respecter les règles d'enchaînement et les limites de la 018. Un exemple qui ne les respecte plus empêche la livraison de Forge ; il n'est pas découvert par la personne.

## Comportement de l'agent

Cette spec ne crée aucun agent et ne change pas l'exécution d'un workflow. Objectif, capacités, interdits et validations humaines sont ceux de la 018.

| Situation | Comportement attendu |
|---|---|
| Nominal : Carole choisit « Comparer des contrats », coche sa base « Contrats » et clique sur « Essayer ». | Sa copie est enregistrée. L'écran de lancement pose les deux questions et montre le coût maximal. Rien ne démarre sans son accord. |
| Adaptation : Eve copie « Résumer les nouveautés », passe de 30 à 7 jours et ajoute Faire valider avant Lire. | Sa copie garde ces choix. L'exemple, copié ensuite par Carole, dit toujours 30 jours, sans validation. |
| Débutant : Eve choisit « Préparer une réunion » et clique sur « Créer » sans choisir de base. | « Choisissez au moins une base. » Rien n'est enregistré ni perdu. |
| Cas limite : Eve ne peut lire aucune base. | Elle peut regarder les exemples. L'éditeur lui dit comment obtenir une base, sans en nommer aucune. |
| Cas adverse : une personne envoie une création « issue de l'exemple 3 » avec la base « RH », qu'elle ne peut pas lire, et un sixième bloc inventé. | Refus, comme pour tout workflow. L'exemple n'apporte ni droit ni exception. |

## Critères d'acceptation

Tous sont automatisables sans réseau, avec un modèle factice et des prix connus. Acme : Alice (Propriétaire), Bob (Admin), Carole et Eve (Membres), Dave (Invité). Globex : Gina (Membre). Base « Contrats » : Carole et Eve la lisent. Base « RH » : Alice seule.

- **AC-1** (US-1, US-3, FR-1, FR-2, FR-3) : **Étant donné** Alice, Bob, Carole et Gina, **quand** chacun ouvre « Créer », puis « Workflow », **alors** il voit « Partir de zéro » et les cinq mêmes exemples, avec les éléments de FR-2 et leurs étapes payantes marquées. **Quand** Dave essaie, **alors** il ne les voit pas et la création lui est refusée.
- **AC-2** (FR-1) : **Étant donné** Carole, **quand** elle choisit de partir de zéro, **alors** l'éditeur s'ouvre comme dans la 018.
- **AC-3** (US-1, FR-5, FR-6) : **Pour chaque** exemple, **quand** Carole le choisit, **alors** l'éditeur montre toutes ses étapes et tous ses réglages, sans base ni modèle par défaut. **Quand** elle choisit « Contrats » et enregistre sans autre changement, **alors** le workflow est créé, avec exactement les étapes de l'exemple.
- **AC-4** (FR-4, FR-8) : **Étant donné** Carole, **quand** elle regarde les exemples, en choisit un puis quitte sans rien modifier, **alors** aucun workflow n'existe, aucun modèle n'est appelé, rien n'est réservé et aucune confirmation n'est demandée. **Quand** elle quitte après une modification, **alors** l'avertissement habituel s'affiche.
- **AC-5** (US-1, FR-5, FR-9) : **Étant donné** un exemple choisi, **quand** Eve enregistre sans base, **alors** c'est refusé avec « Choisissez au moins une base. » et sa saisie est intacte. **Quand** elle a déjà le nombre maximal de workflows, **alors** le refus est celui de la 018 et sa saisie est intacte.
- **AC-6** (US-2, FR-7, FR-10) : **Étant donné** deux copies du même exemple, l'une à Carole et l'autre à Eve, **quand** Eve change une consigne, déplace une étape, puis supprime sa copie, **alors** la copie de Carole et l'exemple n'ont pas changé.
- **AC-7** (FR-10) : **Étant donné** une copie enregistrée, **quand** l'exemple d'origine est modifié ou retiré de Forge, **alors** la copie s'ouvre, se modifie et se lance comme avant.
- **AC-8** (FR-11, FR-15) : **Pour chaque** exemple fourni, **quand** il est contrôlé avec les règles d'enchaînement et les limites de la 018, **alors** il est accepté. Il ne contient aucun identifiant de base, de document, de personne, d'organisation ou de modèle d'IA. Un exemple volontairement mal construit fait échouer ce contrôle.
- **AC-9** (US-4, FR-9, FR-12) : **Étant donné** Eve et un exemple choisi, **quand** elle regarde les bases proposées, **alors** « RH » n'y est pas et rien n'indique qu'elle existe. **Quand** elle envoie quand même « RH », une base de Globex ou une base inexistante, **alors** les trois réponses sont identiques et rien n'est créé.
- **AC-10** (FR-9) : **Pour chaque** exemple, **étant donné** un modèle factice qui consomme le plus possible, **quand** Carole lance sa copie et approuve ses validations, **alors** l'exécution se termine, et le coût compté ne dépasse pas le maximum annoncé.
- **AC-11** (FR-13) : **Étant donné** Alice et Bob, **quand** ils ouvrent les exemples ou la gestion de l'organisation, **alors** aucune action ne permet d'ajouter, de modifier ou de retirer un exemple.
- **AC-12** (FR-14) : **Étant donné** une copie dont les consignes n'ont pas été modifiées, **quand** elle s'exécute, **alors** ses textes atteignent le modèle dans la même zone délimitée que ceux d'un workflow écrit à la main.
- **AC-13** (US-1, FR-1, FR-2, FR-5) : **Étant donné** un clavier seul ou un écran de téléphone, **quand** une personne parcourt les exemples, en choisit un ou revient en arrière, **alors** tout est possible, et l'ouverture de l'éditeur est annoncée au lecteur d'écran.

## Exigences non fonctionnelles

- **Sécurité** : les principes X, XI et XII de la constitution s'appliquent. Cette spec n'ajoute ni droit, ni donnée d'organisation.
- **Coût** : choisir et copier sont gratuits. Le lancement suit la 018, 5 $ au plus.
- **Simplicité** : aucun mot technique. À l'écran, « modèle » reste réservé au modèle d'IA.
- **Langue** : les exemples sont en français, comme l'interface.
- **Mesure** : les faux modèles prouvent que les exemples se lancent, pas que leurs textes sont bons (Q5). L'essai réel n'ayant pas été terminé, **la qualité des textes avec un vrai modèle n'est pas mesurée**.
- **Compatibilité** : les workflows existants, l'éditeur ouvert à vide et les agents ne changent pas.
- **Taille du travail** : 6 à 8 tâches estimées, 10 au maximum.

## Hors périmètre

| Sujet | Où, ou pourquoi |
|---|---|
| Partage d'une copie, workflow partagé présenté comme exemple | Spec 020, puis à décider après usage |
| Exemples propres à une organisation, écrits par un administrateur | Il faudrait des droits, une gestion et une isolation de plus. Le partage (020) couvre l'essentiel du besoin |
| Dupliquer un de ses workflows, ou celui d'un collègue | Reporté, sans date (015, Q14 : agents seulement) |
| Prévenir une personne qu'un exemple a changé, mettre à jour sa copie | Contraire à l'indépendance (FR-10) ; versions reportées, sans date (015, Q14) |
| Exemples pour les agents simples | Autre besoin, non demandé |
| Documents ou base de démonstration | Chacun utilise ses bases ; la base de démonstration serait une donnée de plus à gérer |
| Exemple « liste de toutes les échéances » | Chercher peut manquer un document (018). Une échéance oubliée coûterait cher, et le tableau semblerait complet |
| Nouveau bloc, condition, boucle, lancement programmé | ADR-0013 |
| Import, export, exemples trouvés sur internet | Contenu non vérifié ; non prévu |
| Recherche et catégories dans les exemples | Inutile pour cinq exemples |

## Hypothèses

| N° | Hypothèse | Origine |
|---|---|---|
| H1 | La 018 est livrée avant cette spec, avec ses blocs, ses limites et son éditeur | Feuille de route |
| H2 | Une copie est privée au départ, puis se partage comme tout autre workflow. Les administrateurs en voient les cinq informations de la vue de gestion | 020, FR-1 et FR-14 |
| H3 | La personne qui reçoit un workflow partagé n'apprend pas qu'il vient d'un exemple, puisque Forge ne le retient pas (H5) | H5 ; rien dans la 020 ne l'indique |
| H4 | L'onglet « Agents » garde « Créer », puis « Workflow » | Vérifié dans le code de la 020 |
| H5 | Forge ne retient pas de quel exemple vient une copie, ni dans le workflow, ni dans les journaux. On ne saura donc pas quels exemples servent le plus | Copie indépendante ; le plus simple |
| H6 | Deux workflows d'une personne peuvent porter le même nom. La copie garde le nom de l'exemple, que la personne peut changer | La 018 ne l'interdit pas ; même règle que la 009 (FR-2) |
| H7 | Sans modèle par défaut dans la copie, celui de l'organisation est proposé au lancement | 018, FR-13 |

## Décisions de l'utilisateur (2026-12-25)

Les cinq recommandations sont acceptées. Il ne reste aucune question ouverte.

| N° | Sujet | Décision |
|---|---|---|
| Q1 | Mot affiché | **« Exemple »** : à l'écran, « modèle » reste réservé au modèle d'IA |
| Q2 | Exemples fournis | **Les cinq de cette spec** |
| Q3 | Emplacement | **Après « Créer », puis « Workflow »** : « Partir de zéro » en premier, puis les exemples. **Remplacé par la [021](../021-decrire-son-besoin/spec.md)** : « Décrire votre besoin » vient en premier |
| Q4 | Montant à côté d'un exemple | **Aucun** : les étapes payantes sont marquées, et l'écran dit que le coût maximal s'affiche avant le lancement |
| Q5 | Essai avec un vrai modèle | **Une fois par exemple, avec Gemini 3.8 Flash**, sur quelques documents fictifs courts, avant de clore la spec. Environ 1 $ estimé, 8,14 $ au maximum (calculs). **Un nouvel accord de l'utilisateur est demandé juste avant l'essai** : cette décision ne le remplace pas. **Changé le 2026-12-25** : l'utilisateur valide la spec sans la fin de l'essai, arrêté deux fois par des pannes de Google, puisqu'un workflow peut utiliser un autre modèle. Seule la lettre a été obtenue en entier, avec l'ancienne consigne |
