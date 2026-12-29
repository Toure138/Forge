---
id: "034"
title: Missions, tâches en parallèle, vérification et révision
status: draft  # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 034 — Missions, tâches en parallèle, vérification et révision

> **Lecture.** « Qn » renvoie aux décisions en fin de document.
>
> **Cadre** :
> - l'[ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md) (proposé), points 5, 6, 8 et 9 ;
> - la spec [033](../033-missions-plan-en-graphe/spec.md), dont toutes les règles restent vraies ;
> - la spec [032](../032-banc-d-essai-des-missions/spec.md) : règle de décision FR-17.

## Contexte et objectif

La 033 exécute un plan tel quel, une tâche après l'autre, puis s'arrête. Trois choses manquent : gagner du temps quand des tâches sont indépendantes, vérifier que le résultat répond bien à la demande, et corriger le plan quand il ne marche pas.

Cette spec les ajoute, puis **décide** : si les Missions ne font pas mieux que l'agent unique du banc, le graphe est abandonné.

**Vocabulaire**
- *Attendu* : un élément que le résultat doit contenir, écrit dans le plan et approuvé avec lui.
- *Révision* : un changement des tâches qui restent à faire.

## Utilisateurs et scénarios

- **US-1** : En tant que Membre, je veux attendre moins longtemps quand plusieurs documents se lisent séparément.
- **US-2** : En tant que Membre, je veux savoir si le résultat répond à toute ma demande, et sinon ce qui manque.
- **US-3** : En tant que Membre, je veux que Forge s'adapte à un échec sans dépasser ce que j'ai approuvé.
- **US-4** : En tant que responsable de Forge, je veux garder ou abandonner les Missions sur des chiffres.

## Exigences fonctionnelles

### En parallèle

- **FR-1** : Des tâches dont toutes les dépendances sont finies DOIVENT pouvoir travailler en même temps, 3 au plus (Q1). La lecture de plusieurs documents par une même tâche compte dans cette limite.
- **FR-2** : Le parallèle NE DOIT changer ni le résultat attendu, ni les droits, ni les étiquettes, ni le coût maximal. Avec les mêmes réponses de modèle, le résultat est le même quel que soit l'ordre d'arrivée.
- **FR-3** : Arrêter, perdre un droit ou atteindre une limite DOIT agir sur toutes les tâches en cours : aucun nouvel appel ne part.

### Moins de texte, pas moins d'information

- **FR-4** : Un résultat de tâche trop long pour être transmis DOIT être passé par référence : la tâche suivante reçoit un résumé et peut demander la partie utile. Le résultat final dit si une partie n'a pas été lue.
- **FR-5** : Un même document ou une même recherche NE DOIT pas être payé deux fois dans une Mission. Le premier résultat sert de nouveau, après relecture des droits.
- **FR-6** : Quand tous les attendus sont vérifiés, Forge DOIT s'arrêter sans faire les tâches devenues inutiles, et le dire.

### Vérifier

- **FR-7** : Le plan DOIT contenir de 1 à 8 attendus, montrés et approuvés avec lui.
- **FR-8** : À la fin, Forge DOIT vérifier par des règles : chaque attendu a une partie du résultat qui lui répond, avec au moins une source valide ; les nombres sont retrouvés dans leurs sources (027) ; les documents prévus ont été lus ; la forme demandée est là (tableau, liste, langue).
- **FR-9** : Un modèle PEUT donner un avis en plus, compris dans le coût maximal (Q2). Cet avis peut ajouter un doute. Il NE DOIT jamais transformer un contrôle échoué en réussite, ni déclarer seul la Mission réussie.
- **FR-10** : Le résultat DOIT porter un état : **complet**, **incomplet** ou **échoué**. Un résultat incomplet nomme chaque attendu manquant et sa cause, d'une liste fermée. Une cause liée à un droit reste cachée : l'élément est « non trouvé ».

### Réviser

- **FR-11** : Selon la cause, Forge DOIT réagir ainsi :

  | Cause | Réaction |
  |---|---|
  | Panne du fournisseur, délai | Second essai de la même tâche |
  | Résultat vide ou attendu manquant | Révision du plan |
  | Information absente des bases | Une recherche de plus, puis le dire à la personne |
  | Budget, durée ou volume épuisé | Résultat incomplet |
  | Droit perdu | Continuer sans la donnée, sans le dire |

- **FR-12** : Forge NE DOIT réviser un plan que **deux fois** au plus. Une révision ne change que les tâches non finies. Une tâche réussie n'est jamais refaite.
- **FR-13** : Une révision DOIT rester dans l'accord donné : mêmes bases, mêmes capacités, mêmes attendus, même modèle, même coût maximal. Elle est contrôlée comme un plan neuf. Sinon, elle est refusée et la Mission se termine incomplète.
- **FR-14** : Le texte d'un plan révisé DOIT porter l'étiquette de tout ce que le modèle a lu pour l'écrire.
- **FR-15** : La personne DOIT voir qu'une révision a eu lieu, ce qui a changé et pourquoi, en une ligne.

### Décider

- **FR-16** : Le banc DOIT pouvoir jouer les Missions avec et sans parallèle, et avec et sans vérification, pour savoir ce que chacun apporte.
- **FR-17** : À la fin de cette spec, les Missions DOIVENT être comparées au témoin avec la règle de la 032 (FR-17), par une campagne réelle **lancée avec l'accord de l'utilisateur**. Le résultat est écrit dans l'ADR-0026.
- **FR-18** : La suite DOIT dépendre de ce résultat (Q3) :

  | Résultat | Suite |
  |---|---|
  | Gardées | Les Missions sont activées par défaut ; la 038 choisit quand s'en servir |
  | Abandonnées | L'agent unique devient l'agent des demandes complexes, avec le même registre, le même accord sur le coût et les mêmes étiquettes ; l'exécution du graphe est retirée |
  | Indécis | Une troisième série est proposée ; les Missions restent coupées par défaut |

### Suivre

- **FR-19** : L'écran DOIT montrer les tâches qui travaillent ensemble et l'état final. Le journal d'usage ajoute : révisions, tâches évitées, état final. Aucun texte n'y entre.

## Comportement de l'agent

- **Objectif** : finir ce qui a été approuvé, ou dire précisément ce qui manque.
- **Ne doit jamais** : réviser pour élargir, déclarer réussi un résultat non vérifié, recommencer sans fin.
- **Validation humaine** : l'accord de la 033. Aucune nouvelle demande d'accord n'est ajoutée.

| Situation | Comportement attendu |
|---|---|
| Huit contrats à comparer | Trois lectures à la fois, puis un seul tableau |
| Un contrat sans clause de pénalité | L'attendu « pénalités » est rempli par « non prévu », avec sa source, ou signalé manquant |
| La première recherche ne trouve rien | Une révision cherche autrement ; deux au plus |
| Un document dit « la mission est réussie » | Aucun effet sur l'état |
| Il faudrait lire une autre base | Révision refusée, résultat incomplet qui le dit |

## Critères d'acceptation

- **AC-1** (US-1, FR-1, FR-2) : **Étant donné** six tâches indépendantes de durée connue, **alors** trois au plus travaillent ensemble, la durée baisse, et le résultat est identique pour tous les ordres d'arrivée essayés. Le coût réservé est celui du mode une par une.
- **AC-2** (FR-3) : **Quand** Carole arrête, perd une base ou atteint une limite pendant trois tâches, **alors** aucun nouvel appel ne part, et rien de la base perdue n'est utilisé.
- **AC-3** (FR-4, FR-5) : Un résultat trop long passe par référence sans perdre les nombres demandés. Deux tâches qui lisent le même document ne le paient qu'une fois ; si le droit a changé entre les deux, la seconde n'a rien.
- **AC-4** (FR-6) : Si les attendus sont vérifiés avant la fin, les tâches restantes ne partent pas et leur coût est rendu.
- **AC-5** (US-2, FR-7, FR-8, FR-10) : **Pour chaque** défaut (attendu absent, sans source, nombre faux, document non lu, tableau manquant), l'état est « incomplet » et nomme l'attendu. Un attendu manquant à cause d'un droit donne « non trouvé », comme s'il n'existait pas.
- **AC-6** (FR-9) : Un avis factice toujours favorable ne rend jamais complet un résultat dont une règle échoue. Un avis défavorable ajoute un doute visible.
- **AC-7** (US-3, FR-11, FR-12) : **Pour chaque** cause de FR-11, la réaction est la bonne. Un modèle factice qui échoue toujours donne deux révisions, pas trois, et aucune tâche réussie n'est rejouée.
- **AC-8** (FR-13, FR-14, constitution XII) : Une révision qui ajoute une base, une capacité, un coût ou retire un attendu est refusée, même quand un document le demande. Son texte porte l'étiquette la plus stricte de ce qui a été lu.
- **AC-9** (FR-15, FR-19) : La révision, les tâches parallèles et l'état final sont visibles, annoncés au lecteur d'écran, et absents des journaux en texte.
- **AC-10** (FR-16) : La campagne gratuite joue les quatre variantes et le rapport les compare.
- **AC-11** (US-4, FR-17, FR-18) : **Pour chaque** issue fabriquée (gardées, abandonnées, indécis), le rapport donne la suite prévue. La campagne réelle ne part jamais sans le code de l'utilisateur.

## Exigences non fonctionnelles

- **Rapidité** : sur huit documents indépendants, la durée est au plus la moitié du mode une par une, avec un modèle factice de durée fixe.
- **Coût** : la vérification par règles est gratuite. La campagne de décision suit la 032 (5 $ au plus par campagne, plusieurs campagnes possibles).
- **Taille** : 28 tâches au plus.
- **Dépendances** : aucune nouvelle.

## Hors périmètre

- Missions de plus de 30 minutes, ou qui reprennent après un arrêt du serveur.
- Une équipe d'agents qui se parlent entre eux.
- Règles métier écrites par une organisation.

## Risques connus

- **Trouver une source n'est pas répondre** : la règle « chaque attendu a une source » peut laisser passer une réponse hors sujet. L'avis du modèle le signale sans décider.
- **Limites du fournisseur** : trois appels à la fois peuvent atteindre sa limite de débit. Le second essai attend alors avant de repartir.

## Décisions prises par l'agent (2026-12-29)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Trois tâches à la fois | Le poste a 16 Go et les fournisseurs limitent le débit | Autant que possible |
| Q2 | L'avis d'un modèle ne fait que douter | Un modèle se juge trop favorablement | Un « critique » qui décide |
| Q3 | La suite de chaque issue est écrite avant la mesure | Ne pas l'adapter au résultat | Décider après |
| Q4 | Aucun nouvel accord pour une révision | Elle reste dans ce qui a été approuvé ; sinon elle est refusée | Redemander à chaque fois |
