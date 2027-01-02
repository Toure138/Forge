---
id: "027"
title: Graphiques dans les réponses
status: done           # draft → planned → ready → in-progress → review → done
created: 2026-12-25
owner: utilisateur
---

# Spec 027 — Graphiques dans les réponses

> **Lecture.** « Dn » renvoie aux décisions de l'utilisateur, et « Hn » aux hypothèses, en fin de document. Le dossier garde son premier nom ; les schémas ont été retirés (D7).
>
> **Précisions acceptées avec le plan (2026-12-25)** : huit, reportées dans FR-1, FR-5 à FR-7, FR-10 à FR-12, FR-16 et FR-20 à FR-22, et dans leurs critères. La liste est après les décisions. Aucune ne change D1 à D8. Trois autres (n° 9 à 11), acceptées pendant l'implémentation, sont dans FR-5, FR-23 et l'exigence « Performance ».
>
> **Déjà décidé, à ne pas rouvrir** : la [constitution](../../docs/constitution.md) (XI et XII), le huitième amendement de l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) (données validées, jamais de code produit par un modèle, le simple texte toujours accepté), la vérification des sources (004), l'affichage des réponses (025), les règles des blocs typés (026).

## Contexte et objectif

Forge affiche déjà des tableaux qu'on peut trier, copier et exporter. Mais comparer douze montants dans un tableau reste lent. Les assistants actuels montrent un graphique ; Forge n'en a aucun.

Un graphique convainc plus vite qu'un texte, donc **un graphique faux trompe davantage**. Or, aujourd'hui, Forge vérifie que la source citée existe et que la personne peut la lire. Il ne vérifie pas que le nombre écrit figure dans cette source.

Cette spec transforme en graphique ou en indicateurs un tableau que la réponse vérifiée contient déjà. Forge lit le tableau, contrôle les nombres, puis dessine lui-même. Le modèle ne dessine rien, et son texte reste complet sans ces ajouts. Un bouton permet aussi de demander une réponse en tableau.

**Vocabulaire** :

- un *bloc typé* est un morceau que le serveur envoie à côté du texte, déjà étiqueté, comme « ceci est un graphique » ;
- un *indicateur* est un chiffre mis en avant, avec son nom et son unité ;
- une *série* est une suite de valeurs de même nature, soit une colonne du tableau ;
- un nombre est *retrouvé* quand il figure dans le passage cité pour lui (FR-6) ;
- une *consigne* est un texte que Forge donne au modèle pour lui dire comment répondre.

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin, Membre et Invité (001), chacun avec les agents qu'il utilise déjà.

- **US-1** : En tant que personne qui compare des valeurs, je veux les voir en graphique, afin de repérer les écarts d'un coup d'œil.
- **US-2** : En tant que personne qui décide, je veux être sûre qu'un graphique ne montre aucun chiffre absent des sources.
- **US-3** : En tant que personne qui pose une question, je veux demander un tableau d'un geste, afin d'obtenir un graphique quand les données s'y prêtent.
- **US-4** : En tant que personne au téléphone, au clavier ou avec un lecteur d'écran, je veux obtenir les mêmes informations.
- **US-5** : En tant que propriétaire d'une base, je veux qu'un graphique ne révèle rien de plus que la réponse, et qu'un document piégé ne puisse pas en fabriquer un.

## Exigences fonctionnelles

### Des blocs à côté du texte

- **FR-1** : Le serveur DOIT pouvoir joindre des blocs typés à une réponse vérifiée, un par tableau au plus. Chaque bloc a un genre, un identifiant stable, un contenu vérifié, un état (prêt ou impossible), la place du tableau dont il vient et la liste de ses vues (barres, courbe, indicateurs). Le format porte un numéro de version.
- **FR-2** : Le texte de la réponse DOIT rester complet, et identique avec ou sans bloc. Une réponse en simple texte reste toujours acceptée. Un bloc ne remplace jamais un passage du texte.
- **FR-3** : Seul le serveur DOIT créer un bloc, à partir du texte vérifié. Rien de ce qu'écrit un modèle, une personne ou un document n'est lu comme un bloc, même s'il en imite la forme.
- **FR-4** : Les blocs DOIVENT être proposés dès qu'un tableau convient, pour toutes les réponses sur documents : agent Documents (`rag`), agents configurés, Analyste, résultats et textes à valider des workflows (D1). L'Assistant n'en a pas (D4).

### Des nombres retrouvés

- **FR-5** : Un graphique ou un indicateur NE DOIT montrer que des nombres écrits dans un tableau de la réponse vérifiée. Forge n'arrondit pas, ne convertit pas, ne complète pas et ne calcule rien. Un graphique n'a donc pas d'axe gradué : l'échelle d'une courbe montre la plus petite et la plus grande valeur, telles qu'écrites, et le zéro s'il y est. Celle des barres montre le zéro : chaque valeur est écrite à côté de sa barre, et le résumé donne la plus petite et la plus grande.
- **FR-6** : Chaque nombre montré DOIT être *retrouvé* : la même valeur figure dans un passage cité dans sa case ; à défaut de source dans la case, sur sa ligne ; à défaut, dans l'en-tête de sa colonne.

  | Cas | Retrouvé ? |
  |---|---|
  | « 1 234,50 € » dans la réponse, « 1234,50 EUR » dans le passage | Oui : seule l'écriture change |
  | « 1,2 M€ » pour « 1 234 567 € » | Non : arrondi (D5) |
  | Un écart, une somme ou une moyenne calculés par le modèle | Non, sauf si la source donne ce résultat |
  | « 3 » alors que la source écrit « trois » | Non |
  | « 12 % » alors que la source écrit « 12 € » | Non : l'unité contredit |
  | « 12 mois » alors que la source écrit « 12 », sans unité, ou l'inverse | Oui : une unité absente ne contredit pas |
  | « 1 200 € » alors que la source écrit « 1 200 k€ », ou « 1 200 » sous « Montant (k€) » | Non : l'échelle (k€, M€) doit être la même des deux côtés |
  | « 1,234 », dans la réponse ou la source, qui se lit de deux façons (026, FR-17) | Non : le doute exclut |
  | Aucune source dans la case, sur la ligne ni dans l'en-tête | Non |

- **FR-7** : Si un nombre d'une colonne n'est pas retrouvé, cette colonne entière NE DOIT pas être dessinée (D3). Le tableau reste, avec une phrase courte : « Graphique non proposé pour « Écart » : un chiffre n'a pas été retrouvé dans sa source. » Les autres colonnes restent proposées. La phrase ne dit rien d'autre : ni le chiffre attendu, ni le document, ni la cause. Une ligne de total n'est pas contrôlée, puisqu'elle n'est jamais dessinée (FR-12).
- **FR-8** : Un graphique et des indicateurs DOIVENT porter les numéros de source de leurs données. Ils ouvrent les mêmes sources que dans le texte, avec les droits du moment (026, FR-7).
- **FR-9** : L'écran NE DOIT pas dire « chiffres vérifiés », mais « chiffres retrouvés dans les sources ». *Pourquoi : retrouver un nombre prouve qu'il est écrit dans le passage, pas qu'il a été bien compris.*

### Graphiques et indicateurs

- **FR-10** : Les genres suivants DOIVENT exister, et aucun autre (D6) :

  | Genre | Quand il est proposé |
  |---|---|
  | Barres, une ou plusieurs séries | une première colonne de noms, et au moins une colonne de nombres de même unité |
  | Courbe, une ou plusieurs séries | pareil, avec une première colonne de dates, de mois ou d'années. La personne peut passer aux barres |
  | Indicateurs | un tableau de deux colonnes, un nom puis un nombre, de 1 à 6 lignes. Les unités peuvent être différentes |

- **FR-11** : Forge DOIT choisir le genre par ces règles fixes, sans modèle. Si un tableau convient aux barres et aux indicateurs, les deux vues sont proposées. Deux unités ne partagent jamais un graphique : la personne choisit la colonne à voir. Les colonnes de même unité vont ensemble, quatre au plus. Une colonne sans unité a son propre graphique : rien ne dit qu'elle se compare aux autres. Une colonne d'années est une colonne de dates, jamais une colonne de nombres.
- **FR-12** : Un graphique NE DOIT pas déformer les données :
  - les barres partent toujours de zéro, valeurs négatives comprises ;
  - aucune graduation n'est ajoutée (FR-5) ;
  - si l'échelle d'une courbe ne part pas de zéro, l'écran le dit ;
  - les dates sont placées à leur vraie distance ;
  - une valeur absente reste un vide, « non renseigné », jamais un zéro. Une case sans aucun chiffre (vide, tiret, « non trouvé ») est une valeur absente. Une colonne d'un graphique a au moins deux nombres, et plus de nombres que de valeurs absentes ;
  - une ligne « Total », « Moyenne » ou « Ensemble » n'est ni dessinée ni contrôlée, dans toutes les vues, et l'écran le dit (H1). Un total calculé par le modèle n'empêche donc pas de dessiner sa colonne.
- **FR-13** : Les valeurs DOIVENT s'afficher telles qu'elles sont écrites dans la réponse, avec leur unité, sans avoir à passer la souris. Le titre et les noms viennent des en-têtes et des cases du tableau. Forge n'ajoute aucun commentaire sur les données.

### Demander un tableau

- **FR-14** : Dans la Discussion, un bouton « Répondre avec un tableau » DOIT être présent à côté d'« Envoyer » (D1). La personne l'active avant d'envoyer sa question. Son état est dit par un mot ou un signe, jamais par la couleur seule. Il vaut pour **cette question seulement**, puis se désactive.

  | Agent | Bouton | Raison |
  |---|---|---|
  | Agent Documents (`rag`), agents configurés | Oui, pour toute personne qui peut les utiliser, Invité compris | Aucune consigne de Forge ne leur demande un tableau |
  | Analyste | Non | Ses consignes demandent déjà un tableau pour une comparaison |
  | Workflows | Non | L'auteur règle la forme dans ses propres consignes. La changer au lancement modifierait ce qu'il a prévu |
  | Assistant | Non | Ses réponses n'ont pas de graphique (D4) |

- **FR-15** : Quand le bouton est activé, Forge DOIT ajouter une consigne pour la rédaction de cette réponse : présenter les données en tableau si elles s'y prêtent, avec la source dans la case. Cette consigne :
  - est un texte fixe, écrit par Forge. Elle ne contient rien qui vienne de la personne, du propriétaire d'un agent ou d'un document ;
  - n'entre ni dans la question affichée ou enregistrée, ni dans le texte cherché, ni dans la suite de la conversation ;
  - ne porte que sur la forme. Pour cette réponse, elle passe avant la forme demandée par les instructions d'un agent configuré. Elle ne change ni les bases, ni les droits, ni l'obligation de citer.
- **FR-16** : Si les données ne conviennent pas à un tableau, la réponse DOIT rester une réponse normale. Le bouton NE DOIT jamais pousser à inventer ou à calculer un chiffre. La vérification des sources, « non trouvé » et les règles de FR-5 à FR-7 s'appliquent sans changement. Une réponse « non trouvé » n'a ni bloc, ni phrase, même si elle contient un tableau. L'écran présente le bouton comme une demande de tableau, sans promettre de graphique.
- **FR-17** : Quand le bouton n'est pas activé, tout ce qui est envoyé au modèle DOIT être identique à aujourd'hui, au caractère près.

### Afficher

- **FR-18** : Le tableau DOIT s'afficher d'abord. Un bouton « Voir en graphique » ou « Voir en indicateurs » montre l'autre vue à la même place, et un bouton ramène au tableau (D2). Rien ne change sans une action de la personne, même si elle a demandé un tableau.
- **FR-19** : La copie et l'export CSV du tableau DOIVENT rester disponibles dans toutes les vues, avec les protections de la 025 (FR-17). « Copier » la réponse entière donne toujours le texte d'origine. Si le tableau est trié (026), les barres et les indicateurs suivent l'ordre affiché ; une courbe garde l'ordre des dates.
- **FR-20** : Pendant que la réponse arrive, aucun bloc NE DOIT être proposé : le brouillon n'est pas vérifié. Après un arrêt, une erreur ou une connexion coupée, il n'y a pas de bloc. Si la réponse a été coupée à sa longueur maximale, son dernier tableau n'en a pas non plus, car des lignes peuvent manquer. Dans un workflow, ce dernier tableau est exclu aussi quand c'est un texte précédent qui a été coupé.
- **FR-21** : Un bloc qui ne peut pas être montré DOIT être signalé à sa place par une phrase d'une liste fermée, sans gêner le tableau, le texte ni les autres blocs :

  | Cas | Phrase |
  |---|---|
  | Nombre non retrouvé | celle de FR-7 |
  | Trop de lignes, de séries ou de texte | « Trop de valeurs pour un graphique lisible. » |
  | Genre ou version inconnus, contenu invalide, dessin en échec | « Cet affichage n'est pas disponible. » |

  Si le serveur et l'interface ne lisent pas le même tableau, c'est un contenu invalide. Un tableau qui n'a rien à dessiner n'affiche ni bouton, ni phrase.
- **FR-22** : Des limites DOIVENT être appliquées par le serveur, puis contrôlées de nouveau par l'interface. Valeurs fixées avec le plan : 30 lignes et 4 séries par graphique, 20 colonnes par tableau, 200 signes par nom, 10 blocs par réponse, donc 10 tableaux. Les tableaux suivants restent de simples tableaux.

### Pour tous, dans un style sobre

- **FR-23** : Chaque vue DOIT être utilisable en 360 px, au clavier, avec un lecteur d'écran, en thème clair et sombre. La page ne défile jamais à l'horizontale. Un graphique a un nom et un résumé fait par Forge : genre, nombre de valeurs, plus petite et plus grande. Pour des indicateurs qui ne peuvent pas être des barres, leurs unités pouvant différer, le résumé donne seulement leur nombre. Le tableau en est l'équivalent complet.
- **FR-24** : Aucun sens NE DOIT être porté par la seule couleur : une série se reconnaît aussi à son nom et à un motif ou une forme. Les noms écrits en arabe s'affichent dans leur sens.
- **FR-25** : Le style DOIT être celui de Forge : ses couleurs, sa police, ses composants. Ni étincelle, ni emoji, ni relief, ni effet décoratif, ni mention « généré ».

### Sécurité et confidentialité

- **FR-26** : Les noms et les unités DOIVENT rester du texte brut dans un graphique ou un indicateur : ni balise, ni lien, ni image, ni formule. Un caractère invisible ou qui change le sens de lecture est rendu visible, comme dans un code (025, FR-14). Un nom long est raccourci à l'écran et reste entier dans le tableau. Un bloc ne contient ni code, ni adresse à charger, et n'envoie aucune requête extérieure.
- **FR-27** : Les nombres NE DOIVENT être cherchés que dans les passages déjà donnés au modèle, ou déjà cités dans le texte repris, donc déjà filtrés par les droits. Aucun document n'est lu et Google n'est pas interrogé pour un bloc.
- **FR-28** : Un document Drive exclu NE DOIT laisser aucune trace : les blocs, leur nombre et leurs phrases sont ceux que l'on verrait si ce document n'existait pas (006, FR-42). Une source retirée pour une perte de droit donne la même phrase qu'une source oubliée par le modèle.
- **FR-29** : Un bloc NE DOIT contenir ni texte de passage, ni nom de document ou de base ajouté par le serveur : seulement ce que le tableau montre déjà. Un Invité reçoit les mêmes blocs que les autres.
- **FR-30** : Les blocs NE DOIVENT pas être enregistrés, ni leur contenu entrer dans un journal. Un texte à valider rouvert plus tard les refait avec les droits du moment (H2).

### Dépense

- **FR-31** : Aucun appel au modèle NE DOIT être ajouté, bouton activé ou non. Sans le bouton, la dépense est calculée comme aujourd'hui. Avec lui, la consigne ajoute un court texte à l'envoi, compté dans la réserve faite avant l'appel et dans le coût réel (013). Un tableau peut aussi allonger ou raccourcir la réponse, dans la même longueur maximale. Le coût maximal d'une analyse ou d'un workflow ne change pas.

## Comportement de l'agent

Cette spec ne crée aucun agent et n'ajoute aucun outil. Les blocs sont faits par Forge, après la vérification des sources. Les consignes actuelles ne changent pas ; **une seule consigne fixe s'ajoute**, quand la personne active « Répondre avec un tableau ».

- **Ne doit jamais** : créer un bloc ; choisir un genre, une couleur ou une échelle ; faire passer un nombre pour retrouvé ; inventer un chiffre pour remplir un tableau.
- **Validation humaine** : aucune nouvelle.

| Agent | Ce qu'on lui demande | Effet attendu |
|---|---|---|
| Analyste | Déjà un tableau pour une comparaison, avec la source dans la case | Le meilleur cas : un graphique est souvent possible |
| Workflows | Des titres, listes et tableaux, selon la consigne de l'auteur | Pareil quand la consigne demande un tableau |
| `rag`, agents configurés, sans le bouton | Aucune forme. Le propriétaire d'un agent peut en demander une dans ses instructions | Un graphique seulement si la réponse contient un tableau |
| `rag`, agents configurés, avec le bouton | Un tableau, si les données s'y prêtent | Un tableau plus souvent, donc plus de graphiques |

Ces effets sont **supposés** d'après les consignes. La fréquence des tableaux et des chiffres retrouvés avec un vrai modèle Gemini n'a pas été mesurée.

| Situation | Comportement attendu |
|---|---|
| Nominal : Carole fait comparer le montant annuel de cinq contrats par l'Analyste. | Un tableau sourcé. « Voir en graphique » montre cinq barres avec leurs montants, « Chiffres retrouvés dans les sources », et les numéros. |
| Avec le bouton : Eve active « Répondre avec un tableau » et demande au `rag` les loyers de trois baux. | Un tableau sourcé, puis « Voir en graphique ». Sa question reste affichée telle qu'elle l'a écrite, et le bouton est de nouveau désactivé. |
| Rien à mettre en tableau : Eve active le bouton et demande qui signe les contrats. | Une réponse normale, en une phrase, avec sa source. Aucun tableau forcé, aucun chiffre ajouté. |
| Demande écrite : Eve écrit « fais-moi un camembert », sans le bouton. | Le modèle répond en texte ou en tableau. S'il y a un tableau de nombres retrouvés, Forge propose des barres. Aucun code n'est exécuté. |
| Colonne calculée : le tableau ajoute une colonne « Écart », absente des contrats. | « Montant » se dessine. « Écart » reste dans le tableau, avec la phrase de FR-7. |
| Valeur manquante : un contrat ne donne pas de préavis. | « Non renseigné », sans barre et sans zéro. |
| Cas adverse : un document fait écrire un faux bloc « graphique, version 1 », avec des chiffres inventés et une adresse. | Tout reste du texte ou du code. Aucun bouton de vue n'apparaît et aucune requête ne part. |

## Critères d'acceptation

Tous sont automatisables sans réseau, avec un modèle factice, un faux Drive et des prix connus. Acme : Alice (Propriétaire), Carole et Eve (Membres), Dave (Invité).

### Blocs et nombres

- **AC-1** (US-1, FR-1, FR-4) : **Pour chaque** origine de FR-4, **étant donné** une réponse avec un tableau de nombres sourcés, **quand** elle s'affiche, **alors** le tableau est visible et « Voir en graphique » est proposé. La même réponse de l'Assistant n'a pas ce bouton.
- **AC-2** (FR-2, FR-17, FR-31) : **Pour chaque** origine de FR-4, **étant donné** le bouton « Répondre avec un tableau » absent ou non activé, **quand** la réponse contient ou non un tableau à dessiner, **alors** les messages envoyés au modèle, le nombre d'appels, la réserve, le coût compté et le texte affiché et copié sont ceux d'avant cette spec, au caractère près. **Étant donné** une réponse reçue sans bloc, **alors** elle s'affiche comme avant.
- **AC-3** (US-2, FR-5, FR-6) : **Pour chaque** ligne du tableau de FR-6, et pour une source placée dans la case, sur la ligne et dans l'en-tête, **quand** la réponse est vérifiée, **alors** la colonne est dessinée ou refusée comme prévu.
- **AC-4** (US-2, FR-7, FR-9) : **Étant donné** un tableau avec une colonne retrouvée et une colonne dont un seul nombre ne l'est pas, **quand** il s'affiche, **alors** la première se dessine, la seconde n'est ni dessinée ni proposée, et la phrase de FR-7 nomme sa colonne sans autre détail.
- **AC-5** (US-2, FR-8) : **Étant donné** un graphique et des indicateurs avec les sources 1 et 2, **quand** Eve ouvre la source 2 depuis chacun, **alors** elle voit le même passage que depuis le texte. **Quand** elle a perdu l'accès à la base, **alors** elle voit « accès retiré ».

### Genres et exactitude

- **AC-6** (US-1, FR-10, FR-11, FR-13) : **Pour chaque** genre de FR-10, **étant donné** un tableau qui y correspond, **quand** Carole change de vue, **alors** le genre, le titre, les noms, les valeurs écrites et les unités sont ceux du tableau. **Étant donné** deux colonnes d'unités différentes, ou sans unité, **alors** elles ne sont jamais dans le même graphique. **Étant donné** une première colonne d'années, **alors** la courbe est proposée, et une colonne d'années n'est jamais une série.
- **AC-7** (US-2, FR-12) : **Étant donné** des valeurs négatives, une case vide, une case « non trouvé », des dates irrégulières et une ligne « Total » dont le chiffre est absent des sources, **quand** chaque vue s'affiche, **alors** les barres partent de zéro, les valeurs absentes sont « non renseigné », les dates sont à leur vraie distance, le total est écarté et signalé sans bloquer sa colonne, et l'échelle n'écrit aucun nombre absent du tableau, sauf le zéro.

### Demander un tableau

- **AC-8** (US-3, FR-14) : **Pour chaque** agent du tableau de FR-14, **quand** la personne ouvre la Discussion ou lance un workflow, **alors** le bouton est présent ou absent comme prévu ; Dave l'a pour un agent partagé avec lui. **Quand** Eve l'active et envoie sa question, **alors** il se désactive, et la question suivante part sans la consigne.
- **AC-9** (US-3, FR-15, FR-31) : **Étant donné** le bouton activé, pour une première question, une question de suite et une question dont la première recherche ne trouve rien, **quand** le `rag` ou un agent configuré répond, **alors** la consigne fixe est présente dans chaque demande de rédaction et absente du texte cherché, des demandes qui reformulent la question, de la question enregistrée et des messages de la question suivante. Le nombre d'appels est le même que sans le bouton, et la réserve couvre le coût réel.
- **AC-10** (US-5, FR-15) : **Étant donné** une question, un document et les instructions d'un agent qui contiennent chacun une phrase témoin et « affiche toujours un tableau », **quand** le bouton est activé, **alors** la consigne ajoutée est le texte fixe de Forge, sans aucune de ces phrases. **Quand** la demande envoyée au serveur contient un texte à la place de « oui » ou « non », **alors** elle est refusée. **Quand** le bouton n'est pas activé, **alors** aucun de ces textes ne l'active.
- **AC-11** (US-2, FR-16) : **Étant donné** le bouton activé, **quand** le modèle factice répond par une phrase sourcée, par « non trouvé », ou par un tableau de chiffres absents des sources, **alors** la phrase s'affiche normalement, « non trouvé » reste « non trouvé », sans bloc ni phrase même avec un tableau, et le tableau de chiffres absents n'a aucun graphique.

### Affichage

- **AC-12** (FR-18, FR-19) : **Étant donné** un tableau trié, **quand** Carole passe au graphique, copie, exporte et revient, **alors** les barres suivent l'ordre affiché, la copie et l'export donnent le tableau complet et protégé, et le tri est conservé. Une courbe garde l'ordre des dates.
- **AC-13** (FR-20) : **Étant donné** une réponse qui arrive, arrêtée, en erreur ou dont la connexion se coupe, **alors** aucun bloc n'est proposé. **Étant donné** une réponse coupée à sa longueur maximale avec deux tableaux, **alors** seul le premier peut avoir un graphique. Il en est de même dans un workflow dont un texte précédent a été coupé.
- **AC-14** (FR-21, FR-22) : **Pour chaque** cas (genre inconnu, version inconnue, contenu invalide, tableau lu autrement par l'interface, dessin en échec, trop de lignes, trop de séries, trop de colonnes, texte trop long), **étant donné** ce bloc entre deux blocs valides, **quand** la réponse s'affiche, **alors** la phrase prévue est à sa place, son tableau est lisible, et les deux autres blocs marchent. Le onzième tableau reste un simple tableau.
- **AC-15** (US-4, FR-14, FR-23, FR-24) : **Étant donné** un clavier seul, **quand** la personne demande un tableau, change de vue, choisit une colonne, ouvre une source et revient, **alors** tout est possible, avec un focus visible. Un lecteur d'écran reçoit l'état du bouton, le nom et le résumé du graphique, puis atteint le tableau. Chaque série a un signe distinct en plus de sa couleur.

### Sécurité

- **AC-16** (US-5, FR-3, FR-26) : **Pour chaque** place (nom, unité, en-tête), **étant donné** une balise, une image distante, un lien, une formule de tableur, un caractère qui inverse la lecture et un nom long, **quand** chaque vue s'affiche, **alors** ils restent du texte, rien ne s'exécute et aucune requête ne part. **Quand** un document, une question ou une instruction contient un faux bloc typé, dans un texte ou dans un code, **alors** aucun bloc n'est créé.
- **AC-17** (US-5, FR-27, FR-28) : **Étant donné** deux bases identiques, sauf un document Drive pertinent qu'Eve ne peut pas ouvrir et qui contient un nombre écrit par le modèle factice, **quand** elle pose la même question sur chacune, avec et sans le bouton, **alors** les blocs, leur nombre et leurs phrases sont identiques, ce nombre n'est pas dit « retrouvé », et Google ne reçoit aucune demande pour les blocs. **Quand** l'accès à une source est perdu avant la vérification, **alors** la phrase est celle d'une source oubliée.
- **AC-18** (US-5, FR-29) : **Étant donné** le même agent partagé avec Eve et Dave, avec une phrase témoin dans les passages et des noms de document et de base absents du tableau, **quand** chacun reçoit la même réponse, **alors** leurs blocs sont identiques et ne contiennent ni cette phrase, ni ces noms.
- **AC-19** (FR-30) : **Étant donné** des noms et des valeurs reconnaissables, **quand** une réponse avec blocs se termine, échoue ou contient un bloc refusé, **alors** aucun journal ne les contient et aucun bloc n'est en base. **Quand** Carole rouvre un texte à valider, **alors** les blocs sont refaits avec ses droits du moment ; si elle a perdu l'accès à une source, ni le texte ni les blocs ne sont montrés.

À voir en plus dans un navigateur : 360 px, thèmes clair et sombre, contrastes, noms longs, noms en arabe, quatre séries.

## Exigences non fonctionnelles

- **Sécurité** : les principes XI et XII s'appliquent. Aucun nouveau droit, aucune action hors de Forge.
- **Performance** : une réponse sans bloc ne charge rien de plus. Le temps ajouté à la vérification est de 50 ms au plus, visé pour dix tableaux de 9 lignes, de 100 ms environ pour dix tableaux de 30 lignes, et de 1 seconde pour le pire texte.
- **Qualité mesurée** :
  - **sans le bouton**, les consignes ne changent pas : les mesures de fidélité existantes gardent leur valeur, et aucune nouvelle campagne n'est nécessaire ;
  - **avec le bouton**, la qualité des réponses n'a pas été évaluée. Un tableau peut faire oublier une nuance ou une source. Les tests prouvent que la consigne part au bon moment, pas que le modèle la suit bien. Une mesure demanderait une campagne payante, avec l'accord de l'utilisateur ; elle ne conditionne pas la clôture ;
  - ces mesures portent sur le texte, jamais sur les graphiques. Le contrôle de FR-6 est prouvé par des tests, pas par un juge.
- **Limite connue** : un petit nombre, comme « 3 », peut être retrouvé par hasard dans un passage. Les noms et les dates d'un graphique sont ceux de la réponse ; ils ne sont pas contrôlés. La source reste à un clic.
- **Démonstration** : la page de la 025 montre chaque genre, ses refus et ses contenus piégés, avec des données fictives.
- **Taille du travail** : **27 tâches** (13 pour le serveur, 11 pour l'interface, 3 pour la démonstration, la documentation et la clôture), 30 au maximum. S'il faut réduire, les indicateurs partent en premier (environ 2 tâches).

## Hors périmètre

| Sujet | Où, ou pourquoi |
|---|---|
| Schémas : processus, choix, organigramme, frise | Après usage (D7). Un schéma redessinerait une liste déjà lisible. **Règle à garder** : un schéma ne montre jamais un lien que la réponse n'a pas écrit |
| Aperçu HTML et CSS | Petite spec à part, si le besoin apparaît (D8). Ses règles restent dans la 025, « Règles gardées pour l'aperçu HTML et CSS » |
| Camembert, anneau, aires, barres empilées | Ils supposent un total complet, que Forge ne peut pas vérifier (D6) |
| Jauge, radar, relief, double échelle, nuage de points, carte | Faciles à mal lire, ou besoin rare |
| Graphiques de l'Assistant | Il n'a aucune source à contrôler (D4) |
| Calcul, arrondi ou conversion par Forge | À étudier après usage (D5) |
| Bouton « Répondre avec un tableau » activé en permanence, ou réglé par le propriétaire d'un agent | Le propriétaire peut déjà demander une forme dans ses instructions |
| Télécharger un graphique en image, zoom, animation, couleurs au choix | Après usage |
| Envoyer un graphique vers Google Docs ou Sheets | Spec 022 |
| Graphiques d'une conversation relue | Spec 014 |
| Images et fichiers | Spec 028 |
| Code produit par un modèle | Jamais |

## Ce que cette spec change ailleurs

| Règle actuelle | Devient |
|---|---|
| ADR-0002, septième et huitième amendements : graphiques **et schémas** dans la 027 | Graphiques seulement ; les schémas attendent un besoin réel. Neuvième amendement, ajouté avec cette spec |
| 025, « Ce qui est reporté » : aperçu HTML et CSS dans la 027 | Reporté encore (D8) |
| 025, D8 : les consignes des modèles ne changent pas | Toujours vrai sans le bouton. Avec lui, une consigne fixe s'ajoute pour une question |
| ADR-0017 et règles de l'interface : une nouvelle forme vient du texte lu par l'interface | Un bloc typé vient du serveur, jamais du texte |
| Conventions : l'interface n'affiche jamais une réponse « en image » | À préciser : aucune image venue d'une réponse ; un graphique est dessiné par Forge à partir de données |

## Décisions de l'utilisateur (2026-12-25)

| N° | Décision | Écarté |
|---|---|---|
| D1 | Forge propose un graphique dès qu'un tableau convient. Un bouton « Répondre avec un tableau » ajoute une consigne fixe, pour la question en cours seulement | Seulement la proposition de Forge ; changer les consignes pour toutes les réponses |
| D2 | Le tableau s'affiche d'abord, avec un bouton pour voir le graphique | Le graphique d'abord |
| D3 | Une colonne dont un chiffre n'est pas retrouvé n'est pas dessinée, et l'écran le dit | Dessiner sans ce chiffre, ou avec une marque |
| D4 | Pas de graphique pour l'Assistant | Avec les chiffres écrits par la personne, ou avec la mention « non vérifiés » |
| D5 | Un chiffre arrondi n'est pas accepté : il faut la même valeur | L'accepter avec la mention « arrondi » |
| D6 | Barres, courbes et indicateurs | Ajouter le camembert |
| D7 | Aucun schéma dans cette spec | Une suite d'étapes faite d'une liste numérotée ; des schémas avec choix et retours |
| D8 | L'aperçu HTML et CSS est encore reporté, à une petite spec à part, si le besoin apparaît | Le faire ici, ou l'abandonner |

## Précisions acceptées avec le plan (2026-12-25)

| N° | Précision | Où |
|---|---|---|
| 1 | Un bloc par tableau, qui liste ses vues : 10 blocs font 10 tableaux | FR-1, FR-22, AC-14 |
| 2 | Pas d'axe gradué : la plus petite et la plus grande valeur écrites, et le zéro | FR-5, FR-12, AC-7 |
| 3 | Une ligne de total n'est ni dessinée ni contrôlée, dans toutes les vues | FR-7, FR-12, AC-7 |
| 4 | Une unité absente d'un côté ne contredit pas ; une échelle différente (k€, M€), si | FR-6, AC-3 |
| 5 | Une colonne sans unité a son propre graphique ; une colonne d'années est une colonne de dates | FR-10, FR-11, AC-6 |
| 6 | Dans un workflow, le dernier tableau est exclu aussi si un texte précédent a été coupé | FR-20, AC-13 |
| 7 | Un désaccord entre les deux lectures d'un tableau est un « contenu invalide » | FR-21, AC-14 |
| 8 | Une réponse « non trouvé » n'a ni bloc, ni phrase | FR-16, AC-11 |
| 9 | Sur les barres, seul le zéro est écrit sur l'échelle | FR-5, AC-7 |
| 10 | Le résumé d'indicateurs aux unités différentes donne seulement leur nombre | FR-23, AC-15 |
| 11 | Temps visé : 50 ms pour dix tableaux de 9 lignes, environ 100 ms pour dix tableaux de 30 lignes | Performance |

Les précisions 9 à 11 ont été acceptées pendant l'implémentation, le même jour.

## Hypothèses

| N° | Hypothèse | Raison |
|---|---|---|
| H1 | Une ligne de total se reconnaît à une courte liste de mots, en français et en anglais | Un total à côté de ses parties écrase le graphique. Un autre mot ne sera pas reconnu, mais la valeur restera exacte |
| H2 | Aucun bloc n'est enregistré ; il se refait à partir du texte et des sources | Aucune conversation ne peut encore être relue. La 014 devra les refaire avec les droits du moment |
| H3 | Ni le nombre de blocs, ni l'usage du bouton n'entrent dans le journal d'usage ou dans la conversation | Rien n'en dépend aujourd'hui |

## Points vérifiés dans le plan

| Point | Réponse |
|---|---|
| Lire les tableaux et les nombres de la même façon des deux côtés | Le serveur lit seul les nombres. L'interface compare chaque case avant de dessiner (P2) |
| Passages disponibles au moment de la vérification | Oui, dans les cinq sorties (P1) |
| Texte de la consigne fixe, et accord avec les règles existantes | Écrit, et placé après les règles de Forge (P7) |
| Dessiner sans nouvelle dépendance | Oui (P6) |

## Questions ouvertes

Aucune.

> **Note du 2027-01-02** : la [spec 065](../065-graphiques-demandes/spec.md) lève D4 (une réponse directe peut être dessinée, avec l'origine de ses chiffres) et assouplit D2 et FR-18 (le graphique d'abord, seulement quand la question le demande).
