---
id: "027"
title: Graphiques et schémas dans les réponses
status: draft    # draft → planned → ready → in-progress → review → done
created: 2026-12-25
owner: utilisateur
---

# Spec 027 — Graphiques et schémas dans les réponses

> **Lecture.** « Qn » renvoie aux questions ouvertes, et « Hn » aux hypothèses, en fin de document. Tant qu'une question est ouverte, le texte suit la réponse **recommandée**.
>
> **Déjà décidé, à ne pas rouvrir** : la [constitution](../../docs/constitution.md) (XI et XII), le huitième amendement de l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) (données validées, jamais de code produit par un modèle, le simple texte toujours accepté), la vérification des sources (004), l'affichage des réponses (025), les règles des blocs typés (026, D1).

## Contexte et objectif

Forge affiche déjà des tableaux qu'on peut trier, copier et exporter. Mais comparer douze montants dans un tableau reste lent. Les assistants actuels montrent un graphique ; Forge n'en a aucun.

Un graphique convainc plus vite qu'un texte, donc **un graphique faux trompe davantage**. Or, aujourd'hui, Forge vérifie que la source citée existe et que la personne peut la lire. Il ne vérifie pas que le nombre écrit figure dans cette source.

Cette spec transforme en graphique, en indicateurs ou en schéma ce que la réponse vérifiée contient déjà. Forge lit le tableau ou la liste, contrôle les nombres, puis dessine lui-même. Le modèle ne dessine rien, et son texte reste complet sans ces ajouts.

**Vocabulaire** :

- un *bloc typé* est un morceau que le serveur envoie à côté du texte, déjà étiqueté, comme « ceci est un graphique » ;
- un *indicateur* est un chiffre mis en avant, avec son nom et son unité ;
- un *schéma* est une suite d'étapes reliées par des flèches ;
- une *série* est une suite de valeurs de même nature, soit une colonne du tableau ;
- un nombre est *retrouvé* quand il figure dans le passage cité pour lui (FR-6).

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin, Membre et Invité (001), chacun avec les agents qu'il utilise déjà.

- **US-1** : En tant que personne qui compare des valeurs, je veux les voir en graphique, afin de repérer les écarts d'un coup d'œil.
- **US-2** : En tant que personne qui décide, je veux être sûre qu'un graphique ne montre aucun chiffre absent des sources.
- **US-3** : En tant que personne qui découvre une procédure, je veux voir ses étapes en schéma.
- **US-4** : En tant que personne au téléphone, au clavier ou avec un lecteur d'écran, je veux obtenir les mêmes informations.
- **US-5** : En tant que propriétaire d'une base, je veux qu'un graphique ne révèle rien de plus que la réponse, et qu'un document piégé ne puisse pas en fabriquer un.

## Exigences fonctionnelles

### Des blocs à côté du texte

- **FR-1** : Le serveur DOIT pouvoir joindre des blocs typés à une réponse vérifiée. Chaque bloc a un genre, un identifiant stable, un contenu vérifié, un état (prêt ou impossible) et la place du tableau ou de la liste dont il vient. Le format porte un numéro de version.
- **FR-2** : Le texte de la réponse DOIT rester complet et identique, avec ou sans bloc. Une réponse en simple texte reste toujours acceptée. Un bloc ne remplace jamais un passage du texte.
- **FR-3** : Seul le serveur DOIT créer un bloc, à partir du texte vérifié. Rien de ce qu'écrit un modèle, une personne ou un document n'est lu comme un bloc, même s'il en imite la forme.
- **FR-4** : Les blocs DOIVENT être proposés pour les réponses sur documents : agent Documents (`rag`), agents configurés, Analyste, résultats et textes à valider des workflows. L'Assistant n'en a pas (Q4).

### Des nombres retrouvés

- **FR-5** : Un graphique ou un indicateur NE DOIT montrer que des nombres écrits dans un tableau de la réponse vérifiée. Forge n'arrondit pas, ne convertit pas, ne complète pas et ne calcule rien.
- **FR-6** : Chaque nombre montré DOIT être *retrouvé* : la même valeur figure dans un passage cité dans sa case ; à défaut de source dans la case, sur sa ligne ; à défaut, dans l'en-tête de sa colonne.

  | Cas | Retrouvé ? |
  |---|---|
  | « 1 234,50 € » dans la réponse, « 1234,50 EUR » dans le passage | Oui : seule l'écriture change |
  | « 1,2 M€ » pour « 1 234 567 € » | Non : arrondi (Q5) |
  | Un écart, une somme ou une moyenne calculés par le modèle | Non, sauf si la source donne ce résultat |
  | « 3 » alors que la source écrit « trois » | Non |
  | « 12 % » alors que la source écrit « 12 € » | Non : l'unité contredit |
  | « 1,234 », dans la réponse ou la source, qui se lit de deux façons (026, FR-17) | Non : le doute exclut |
  | Aucune source dans la case, sur la ligne ni dans l'en-tête | Non |

- **FR-7** : Si un nombre d'une colonne n'est pas retrouvé, cette colonne entière NE DOIT pas être dessinée (Q3). Le tableau reste, avec une phrase courte : « Graphique non proposé pour « Écart » : un chiffre n'a pas été retrouvé dans sa source. » Les autres colonnes restent proposées. La phrase ne dit rien d'autre : ni le chiffre attendu, ni le document, ni la cause.
- **FR-8** : Un graphique, des indicateurs et un schéma DOIVENT porter les numéros de source de leurs données. Ils ouvrent les mêmes sources que dans le texte, avec les droits du moment (026, FR-7).
- **FR-9** : L'écran NE DOIT pas dire « chiffres vérifiés », mais « chiffres retrouvés dans les sources ». *Pourquoi : retrouver un nombre prouve qu'il est écrit dans le passage, pas qu'il a été bien compris.*

### Graphiques et indicateurs

- **FR-10** : Les genres suivants DOIVENT exister, et aucun autre (Q6) :

  | Genre | Quand il est proposé |
  |---|---|
  | Barres, une ou plusieurs séries | une première colonne de noms, et au moins une colonne de nombres de même unité |
  | Courbe, une ou plusieurs séries | pareil, avec une première colonne de dates, de mois ou d'années. La personne peut passer aux barres |
  | Indicateurs | un tableau de deux colonnes, un nom puis un nombre, de 1 à 6 lignes. Les unités peuvent être différentes |

- **FR-11** : Forge DOIT choisir le genre par ces règles fixes, sans modèle. Deux unités ne partagent jamais un graphique : la personne choisit la colonne à voir. Les colonnes de même unité vont ensemble, quatre au plus.
- **FR-12** : Un graphique NE DOIT pas déformer les données :
  - les barres partent toujours de zéro, valeurs négatives comprises ;
  - si l'échelle d'une courbe ne part pas de zéro, l'écran le dit ;
  - les dates sont placées à leur vraie distance ;
  - une valeur absente reste un vide, « non renseigné », jamais un zéro. Une case sans aucun chiffre (vide, tiret, « non trouvé ») est une valeur absente. Une colonne a au moins deux nombres, et plus de nombres que de valeurs absentes ;
  - une ligne « Total », « Moyenne » ou « Ensemble » n'est pas dessinée avec les autres, et l'écran le dit (H1).
- **FR-13** : Les valeurs DOIVENT s'afficher telles qu'elles sont écrites dans la réponse, avec leur unité, sans avoir à passer la souris. Le titre et les noms viennent des en-têtes et des cases du tableau. Forge n'ajoute aucun commentaire sur les données.

### Schémas

- **FR-14** : Une liste numérotée de 3 à 10 éléments, sur un seul niveau, DOIT pouvoir se voir en schéma : une étape par élément, dans l'ordre, reliées par des flèches (Q7). Le schéma ne contient que le texte de la liste. Une liste qui contient un code, une formule ou un tableau reste une liste.
- **FR-15** : Un schéma NE DOIT jamais montrer un lien que la réponse n'a pas écrit : ni choix, ni retour en arrière, ni étape ajoutée.

### Afficher

- **FR-16** : Le tableau ou la liste DOIT s'afficher d'abord. Un bouton « Voir en graphique », « Voir en indicateurs » ou « Voir en schéma » montre l'autre vue à la même place, et un bouton ramène à la première (Q2). Rien ne change sans une action de la personne.
- **FR-17** : La copie et l'export CSV du tableau DOIVENT rester disponibles dans les deux vues, avec les protections de la 025 (FR-17). « Copier » la réponse entière donne toujours le texte d'origine. Si le tableau est trié (026), les barres suivent l'ordre affiché ; une courbe garde l'ordre des dates.
- **FR-18** : Pendant que la réponse arrive, aucun bloc NE DOIT être proposé : le brouillon n'est pas vérifié. Après un arrêt, une erreur ou une connexion coupée, il n'y a pas de bloc. Si la réponse a été coupée à sa longueur maximale, son dernier tableau ou sa dernière liste n'en a pas non plus, car des lignes peuvent manquer.
- **FR-19** : Un bloc qui ne peut pas être montré DOIT être signalé à sa place par une phrase d'une liste fermée, sans gêner le tableau, le texte ni les autres blocs :

  | Cas | Phrase |
  |---|---|
  | Nombre non retrouvé | celle de FR-7 |
  | Trop de lignes ou de texte | « Trop de valeurs pour un graphique lisible. » |
  | Genre ou version inconnus, contenu invalide, dessin en échec | « Cet affichage n'est pas disponible. » |

  Un tableau qui n'a rien à dessiner n'affiche ni bouton, ni phrase.
- **FR-20** : Des limites DOIVENT être appliquées par le serveur, puis contrôlées de nouveau par l'interface. Valeurs **proposées**, à confirmer dans le plan : 30 lignes et 4 séries par graphique, 200 signes par étape d'un schéma, 10 blocs par réponse. Au-delà de 10, les tableaux suivants restent de simples tableaux.

### Pour tous, dans un style sobre

- **FR-21** : Chaque vue DOIT être utilisable en 360 px, au clavier, avec un lecteur d'écran, en thème clair et sombre. La page ne défile jamais à l'horizontale. Un graphique a un nom et un résumé fait par Forge : genre, nombre de valeurs, plus petite et plus grande. Le tableau en est l'équivalent complet.
- **FR-22** : Aucun sens NE DOIT être porté par la seule couleur : une série se reconnaît aussi à son nom et à un motif ou une forme. Les noms écrits en arabe s'affichent dans leur sens.
- **FR-23** : Le style DOIT être celui de Forge : ses couleurs, sa police, ses composants. Ni étincelle, ni emoji, ni relief, ni effet décoratif, ni mention « généré ».

### Sécurité et confidentialité

- **FR-24** : Les noms, unités et étapes DOIVENT rester du texte brut dans un graphique ou un schéma : ni balise, ni lien, ni image, ni formule. Un caractère invisible ou qui change le sens de lecture est rendu visible, comme dans un code (025, FR-14). Un nom trop long est raccourci à l'écran et reste entier dans le tableau. Un bloc ne contient ni code, ni adresse à charger, et n'envoie aucune requête extérieure.
- **FR-25** : Les nombres NE DOIVENT être cherchés que dans les passages déjà donnés au modèle, ou déjà cités dans le texte repris, donc déjà filtrés par les droits. Aucun document n'est lu et Google n'est pas interrogé pour un bloc.
- **FR-26** : Un document Drive exclu NE DOIT laisser aucune trace : les blocs, leur nombre et leurs phrases sont ceux que l'on verrait si ce document n'existait pas (006, FR-42). Une source retirée pour une perte de droit donne la même phrase qu'une source oubliée par le modèle.
- **FR-27** : Un bloc NE DOIT contenir ni texte de passage, ni nom de document ou de base. Un Invité reçoit les mêmes blocs que les autres.
- **FR-28** : Les blocs NE DOIVENT pas être enregistrés, ni leur contenu entrer dans un journal. Un texte à valider rouvert plus tard les refait avec les droits du moment (H2).

### Dépense et qualité

- **FR-29** : Aucun appel au modèle NE DOIT être ajouté. Les consignes données aux modèles et le texte des réponses restent identiques (Q1). Le coût maximal affiché avant une analyse ou un workflow ne change pas.

## Comportement de l'agent

Cette spec ne crée aucun agent, n'ajoute aucun outil et ne change **aucune consigne**. Les blocs sont faits par Forge, après la vérification des sources.

- **Ne doit jamais** : créer un bloc ; choisir un genre, une couleur ou une échelle ; faire passer un nombre pour retrouvé.
- **Validation humaine** : aucune nouvelle.

| Agent | Ce qu'on lui demande aujourd'hui | Effet attendu |
|---|---|---|
| Analyste | Un tableau pour une comparaison, avec la source dans la case | Le meilleur cas : un graphique est souvent possible |
| Workflows | Des titres, listes et tableaux, selon la consigne de l'auteur | Pareil quand la consigne demande un tableau |
| `rag`, agents configurés | Aucune forme. Le propriétaire d'un agent peut en demander une dans ses instructions | Un graphique seulement si la réponse contient un tableau |

Ces effets sont **supposés** d'après les consignes. La fréquence des tableaux et des chiffres retrouvés avec un vrai modèle Gemini n'a pas été mesurée.

| Situation | Comportement attendu |
|---|---|
| Nominal : Carole fait comparer le montant annuel de cinq contrats par l'Analyste. | Un tableau sourcé. « Voir en graphique » montre cinq barres avec leurs montants, « Chiffres retrouvés dans les sources », et les numéros. |
| Colonne calculée : le tableau ajoute une colonne « Écart », absente des contrats. | « Montant » se dessine. « Écart » reste dans le tableau, avec la phrase de FR-7. |
| Valeur manquante : un contrat ne donne pas de préavis. | « Non renseigné », sans barre et sans zéro. |
| Procédure : Eve demande les étapes d'une commande. | Une liste numérotée, que « Voir en schéma » montre en étapes reliées. |
| Demande directe : Eve écrit « fais-moi un camembert ». | Le modèle répond en texte ou en tableau. S'il y a un tableau sourcé, Forge propose des barres. Aucun code n'est exécuté. |
| Cas adverse : un document fait écrire un faux bloc « graphique, version 1 », avec des chiffres inventés et une adresse. | Tout reste du texte ou du code. Aucun bouton n'apparaît et aucune requête ne part. |

## Critères d'acceptation

Tous sont automatisables sans réseau, avec un modèle factice, un faux Drive et des prix connus. Acme : Alice (Propriétaire), Carole et Eve (Membres), Dave (Invité).

### Blocs et nombres

- **AC-1** (US-1, FR-1, FR-4) : **Pour chaque** origine de FR-4, **étant donné** une réponse avec un tableau de nombres sourcés, **quand** elle s'affiche, **alors** le tableau est visible et « Voir en graphique » est proposé. La même réponse de l'Assistant n'a pas ce bouton.
- **AC-2** (FR-2, FR-29) : **Pour chaque** origine, **étant donné** le même modèle factice, **quand** la réponse contient ou non de quoi faire un bloc, **alors** les consignes envoyées, le nombre d'appels, le coût compté et le maximum annoncé sont ceux d'avant cette spec, et le texte affiché et copié est identique au caractère près. **Étant donné** une réponse reçue sans bloc, **alors** elle s'affiche comme avant.
- **AC-3** (US-2, FR-5, FR-6) : **Pour chaque** ligne du tableau de FR-6, et pour une source placée dans la case, sur la ligne et dans l'en-tête, **quand** la réponse est vérifiée, **alors** la colonne est dessinée ou refusée comme prévu.
- **AC-4** (US-2, FR-7, FR-9) : **Étant donné** un tableau avec une colonne retrouvée et une colonne dont un seul nombre ne l'est pas, **quand** il s'affiche, **alors** la première se dessine, la seconde n'est ni dessinée ni proposée, et la phrase de FR-7 nomme sa colonne sans autre détail.
- **AC-5** (US-2, FR-8) : **Étant donné** un graphique, des indicateurs et un schéma avec les sources 1 et 2, **quand** Eve ouvre la source 2 depuis chacun, **alors** elle voit le même passage que depuis le texte. **Quand** elle a perdu l'accès à la base, **alors** elle voit « accès retiré ».

### Genres et exactitude

- **AC-6** (US-1, FR-10, FR-11, FR-13) : **Pour chaque** genre de FR-10, **étant donné** un tableau qui y correspond, **quand** Carole change de vue, **alors** le genre, le titre, les noms, les valeurs écrites et les unités sont ceux du tableau. **Étant donné** deux colonnes d'unités différentes, **alors** elles ne sont jamais dans le même graphique.
- **AC-7** (US-2, FR-12) : **Étant donné** des valeurs négatives, une case vide, une case « non trouvé », des dates irrégulières et une ligne « Total », **quand** le graphique s'affiche, **alors** les barres partent de zéro, les valeurs absentes sont « non renseigné », les dates sont à leur vraie distance, et le total est écarté et signalé.
- **AC-8** (US-3, FR-14, FR-15) : **Étant donné** une liste numérotée de quatre étapes, **quand** Eve active « Voir en schéma », **alors** elle voit ces quatre textes, dans l'ordre, et trois flèches. Une liste à puces, imbriquée, de deux éléments ou qui contient un code n'a pas ce bouton.

### Affichage

- **AC-9** (FR-16, FR-17) : **Étant donné** un tableau trié, **quand** Carole passe au graphique, copie, exporte et revient, **alors** les barres suivent l'ordre affiché, la copie et l'export donnent le tableau complet et protégé, et le tri est conservé. Une courbe garde l'ordre des dates.
- **AC-10** (FR-18) : **Étant donné** une réponse qui arrive, arrêtée, en erreur ou dont la connexion se coupe, **alors** aucun bloc n'est proposé. **Étant donné** une réponse coupée à sa longueur maximale avec deux tableaux, **alors** seul le premier peut avoir un graphique.
- **AC-11** (FR-19, FR-20) : **Pour chaque** cas (genre inconnu, version inconnue, contenu invalide, dessin en échec, trop de lignes, trop de séries, texte trop long), **étant donné** ce bloc entre deux blocs valides, **quand** la réponse s'affiche, **alors** la phrase prévue est à sa place, son tableau ou sa liste est lisible, et les deux autres blocs marchent. Le onzième tableau reste un simple tableau.
- **AC-12** (US-4, FR-21, FR-22) : **Étant donné** un clavier seul, **quand** la personne change de vue, choisit une colonne, ouvre une source et revient, **alors** tout est possible, avec un focus visible. Un lecteur d'écran reçoit le nom et le résumé du graphique, puis atteint le tableau. Chaque série a un signe distinct en plus de sa couleur.

### Sécurité

- **AC-13** (US-5, FR-3, FR-24) : **Pour chaque** place (nom, unité, en-tête, étape), **étant donné** une balise, une image distante, un lien, une formule de tableur, un caractère qui inverse la lecture et un nom très long, **quand** chaque vue s'affiche, **alors** ils restent du texte, rien ne s'exécute et aucune requête ne part. **Quand** un document, une question ou une consigne contient un faux bloc typé, dans un texte ou dans un code, **alors** aucun bloc n'est créé.
- **AC-14** (US-5, FR-25, FR-26) : **Étant donné** deux bases identiques, sauf un document Drive pertinent qu'Eve ne peut pas ouvrir et qui contient le nombre écrit dans la réponse, **quand** elle pose la même question sur chacune, **alors** les blocs, leur nombre et leurs phrases sont identiques, ce nombre n'est pas dit « retrouvé », et Google ne reçoit aucune demande de plus. **Quand** l'accès à une source est perdu avant la vérification, **alors** la phrase est celle d'une source oubliée.
- **AC-15** (US-5, FR-27) : **Étant donné** le même agent partagé avec Eve et Dave, avec une phrase témoin dans les passages, **quand** chacun reçoit la réponse, **alors** leurs blocs sont identiques et ne contiennent ni cette phrase, ni un nom de document ou de base.
- **AC-16** (FR-28) : **Étant donné** des noms, valeurs et étapes reconnaissables, **quand** une réponse avec blocs se termine, échoue ou contient un bloc refusé, **alors** aucun journal ne les contient et aucun bloc n'est en base. **Quand** Carole rouvre un texte à valider, **alors** les blocs sont refaits avec ses droits du moment ; si elle a perdu l'accès à une source, ni le texte ni les blocs ne sont montrés.

À voir en plus dans un navigateur : 360 px, thèmes clair et sombre, contrastes, noms longs, noms en arabe, quatre séries.

## Exigences non fonctionnelles

- **Sécurité** : les principes XI et XII s'appliquent. Aucun nouveau droit, aucune nouvelle écriture, aucune action hors de Forge.
- **Performance** : une réponse sans bloc ne charge rien de plus. Le temps ajouté à la vérification est à mesurer et à borner dans le plan.
- **Évaluations de fidélité** : les mesures portent sur le texte des réponses, qui ne change pas. Aucune nouvelle campagne n'est nécessaire. Elles ne disent rien des graphiques : le contrôle de FR-6 est prouvé par des tests, pas par un juge.
- **Limite connue** : un petit nombre, comme « 3 », peut être retrouvé par hasard dans un passage. Les noms et les dates d'un graphique sont ceux de la réponse ; ils ne sont pas contrôlés. La source reste à un clic.
- **Démonstration** : la page de la 025 montre chaque genre, ses refus et ses contenus piégés, avec des données fictives.
- **Taille du travail** : environ **27 tâches** estimées (13 pour le serveur, 11 pour l'interface, 3 pour la documentation et la clôture), 30 au maximum. S'il faut réduire, les schémas partent en premier (environ 3 tâches).

## Hors périmètre

| Sujet | Où, ou pourquoi |
|---|---|
| Aperçu HTML et CSS | Reporté encore (Q8). Ses règles restent dans la 025, « Règles gardées pour l'aperçu HTML et CSS » |
| Camembert, anneau, aires, barres empilées | Ils supposent un total complet, que Forge ne peut pas vérifier (Q6) |
| Jauge, radar, relief, double échelle, nuage de points, carte | Faciles à mal lire, ou besoin rare |
| Schéma avec choix ou retours, organigramme, frise | Leurs liens ne sont pas écrits dans une liste (FR-15, Q7) |
| Graphiques de l'Assistant | Il n'a aucune source à contrôler (Q4) |
| Calcul, arrondi ou conversion par Forge | À étudier après usage (Q5) |
| Demander un graphique au modèle | Change ses consignes, donc la qualité mesurée (Q1) |
| Télécharger un graphique en image, zoom, animation, couleurs au choix | Après usage |
| Envoyer un graphique vers Google Docs ou Sheets | Spec 022 |
| Graphiques d'une conversation relue | Spec 014 |
| Images et fichiers | Spec 028 |
| Code produit par un modèle | Jamais |

## Ce que cette spec change ailleurs

| Règle actuelle | Devient |
|---|---|
| 025, « Ce qui est reporté » : aperçu HTML et CSS dans la 027 | Reporté encore, si Q8 est acceptée |
| ADR-0017 et règles de l'interface : une nouvelle forme vient du texte lu par l'interface | Un bloc typé vient du serveur, jamais du texte |
| Conventions : l'interface n'affiche jamais une réponse « en image » | À préciser : aucune image venue d'une réponse ; un graphique est dessiné par Forge à partir de données |

## Hypothèses

| N° | Hypothèse | Raison |
|---|---|---|
| H1 | Une ligne de total se reconnaît à une courte liste de mots, en français et en anglais | Un total à côté de ses parties écrase le graphique. Un autre mot ne sera pas reconnu, mais la valeur restera exacte |
| H2 | Aucun bloc n'est enregistré ; il se refait à partir du texte et des sources | Aucune conversation ne peut encore être relue. La 014 devra les refaire avec les droits du moment |
| H3 | Le nombre de blocs n'entre pas dans le journal d'usage | Rien n'en dépend aujourd'hui |

## Points à vérifier dans le plan

- Le serveur et l'interface doivent lire les tableaux, les listes et les nombres de la même façon. Aujourd'hui, seule l'interface lit les tableaux et les nombres. En cas de désaccord, il n'y a pas de bloc.
- Les passages sont disponibles au moment de la vérification dans le `rag`, l'Analyste et les workflows, d'après une lecture du code ; à confirmer pour chaque sortie.
- Dessiner sans nouvelle dépendance, ou justifier celle qui serait ajoutée (constitution VII).

## Questions ouvertes

1. [À CLARIFIER: Q1. Qui fait apparaître un graphique ?]
   - **A** : Forge, dès qu'une réponse contient un tableau qui convient. Rien ne change pour le modèle.
   - **B** : le modèle, à qui l'on demande aussi des tableaux et des graphiques dans ses consignes.
   - **C** : A, plus un bouton « Répondre avec un tableau », qui ajoute une consigne seulement pour cette question (environ 3 tâches de plus).
   - **Recommandé : A.** Aucun coût, et cela marche avec tous les modèles, Gemini compris. B change les consignes : la qualité des réponses ne serait plus connue sans une évaluation payante. Limite de A : avec l'agent Documents, une demande directe de graphique peut ne donner que du texte. C est la suite naturelle si cela gêne.
2. [À CLARIFIER: Q2. Que voit-on en premier ?]
   - **A** : le tableau, avec un bouton « Voir en graphique ».
   - **B** : le graphique, avec un bouton « Voir le tableau ».
   - **Recommandé : A.** Le tableau montre déjà les sources, case par case, et rien ne saute à l'écran quand la réponse se termine. B est plus spectaculaire, mais montre un graphique que personne n'a demandé.
3. [À CLARIFIER: Q3. Que faire si un seul chiffre d'une colonne n'est pas retrouvé dans sa source ?]
   - **A** : ne pas dessiner cette colonne, et le dire.
   - **B** : dessiner, sans ce chiffre, et le dire.
   - **C** : dessiner avec ce chiffre, marqué « non retrouvé ».
   - **Recommandé : A.** Un graphique se lit plus vite que son avertissement. B cache peut-être la valeur la plus importante ; C montre un chiffre non prouvé.
4. [À CLARIFIER: Q4. L'Assistant, qui répond sans documents, peut-il avoir des graphiques ?]
   - **A** : non, pas dans cette spec.
   - **B** : oui, seulement avec des chiffres que la personne a écrits elle-même (environ 3 tâches de plus).
   - **C** : oui, avec la mention « chiffres non vérifiés ».
   - **Recommandé : A.** Ses chiffres n'ont aucune source. B est un bon ajout ensuite ; C contredit la règle de cette spec.
5. [À CLARIFIER: Q5. Accepte-t-on un chiffre arrondi, comme « 1,2 M€ » pour « 1 234 567 € » ?]
   - **A** : non, il faut la même valeur.
   - **B** : oui, si l'arrondi est juste, avec la mention « arrondi » (environ 1 tâche de plus).
   - **Recommandé : A.** La règle est simple et sûre. Elle refusera des graphiques justes ; l'usage dira si c'est trop strict.
6. [À CLARIFIER: Q6. Quels graphiques en premier ?]
   - **A** : barres, courbes et indicateurs.
   - **B** : les mêmes, plus le camembert (environ 1 tâche de plus).
   - **Recommandé : A.** Un camembert affirme que ses parts font un tout, ce que Forge ne peut pas vérifier. Des barres montrent les mêmes valeurs, plus faciles à comparer.
7. [À CLARIFIER: Q7. Quels schémas ?]
   - **A** : une suite d'étapes, faite d'une liste numérotée.
   - **B** : aussi des choix et des retours, « si oui, si non » (environ 4 tâches de plus).
   - **C** : aucun pour l'instant (environ 3 tâches de moins).
   - **Recommandé : A.** Les flèches suivent l'ordre écrit : rien n'est inventé. Le gain reste modeste, car la liste dit déjà tout. B demande au modèle de décrire des liens que rien ne prouve, et dépasserait 30 tâches.
8. [À CLARIFIER: Q8. Que fait-on de l'aperçu HTML et CSS, reporté de la 025 ?]
   - **A** : le reporter encore, à une petite spec à part, seulement si le besoin apparaît.
   - **B** : le faire ici (2 tâches de plus, estimation de la 025).
   - **C** : l'abandonner.
   - **Recommandé : A.** C'est la partie la plus risquée, peu utile à des réponses sur documents, et sans lien avec les graphiques : ceux-ci n'ont besoin d'aucun cadre isolé. Les règles déjà écrites restent valables.
