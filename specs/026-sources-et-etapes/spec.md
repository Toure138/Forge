---
id: "026"
title: Sources plus riches et état des étapes
status: in-progress    # draft → planned → ready → in-progress → review → done
created: 2026-12-25
owner: utilisateur
---

# Spec 026 — Sources plus riches et état des étapes

> **Lecture.** « Dn » renvoie aux décisions de l'utilisateur, et « Hn » aux hypothèses, en fin de document.
>
> **Déjà décidé, à ne pas rouvrir** : la [constitution](../../docs/constitution.md) (XI et XII), la vérification des citations et la relecture des droits à chaque ouverture (004), la non-révélation des documents Drive exclus (006), l'accès réduit des Invités (009), l'affichage des réponses (025).

## Contexte et objectif

Depuis la 025, une réponse s'affiche bien. Deux choses restent en retrait par rapport aux assistants actuels.

- **Les sources.** Elles forment une liste sous la réponse, une ligne par passage : un contrat cité cinq fois y apparaît cinq fois. Le nom de la base manque. Un document venu de Drive ne peut pas être ouvert depuis sa citation.
- **Les étapes.** Une étape terminée, en échec ou arrêtée porte la même coche. Avec l'assistant, on lit le nom technique de l'outil, comme `get_current_time`.

Cette spec aide à répondre à deux questions : « d'où vient cette information ? » et « que fait Forge en ce moment ? ». Elle ajoute aussi le tri des tableaux, reporté de la 025.

**Vocabulaire** : une *source* est un passage cité et vérifié par le serveur ; elle porte un numéro. Le *volet* est la partie droite d'un grand écran, visible seulement quand on ouvre quelque chose (025, FR-33). Une *étape* est une action que Forge annonce : chercher, rédiger, vérifier, utiliser un outil.

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin, Membre et Invité (001), chacun avec les agents qu'il utilise déjà.

- **US-1** : En tant que personne qui lit une réponse sur documents, je veux voir toutes ses sources d'un coup d'œil, afin de juger si je peux m'y fier.
- **US-2** : En tant que personne qui vérifie, je veux passer de la réponse au passage, puis au document d'origine si j'y ai droit.
- **US-3** : En tant que personne qui attend, je veux savoir ce qui est fait, en cours, en échec ou arrêté.
- **US-4** : En tant que personne qui lit un tableau, je veux le trier sans passer par un tableur.
- **US-5** : En tant que propriétaire d'une base, je veux que ni la liste des sources ni les étapes ne révèlent un document qu'une personne ne peut pas lire.

## Exigences fonctionnelles

### Ouvrir les sources

- **FR-1** : Sous une réponse qui a au moins une source, un bouton « Sources », avec le nombre de numéros, DOIT ouvrir la liste de toutes ses sources (D2). Cette liste remplace celle qui est aujourd'hui sous la réponse. Sans source, il n'y a pas de bouton. Cela vaut partout où une réponse a des sources : `rag`, agents configurés, Analyste, résultats et textes à valider des workflows.
- **FR-2** : La liste et le passage DOIVENT s'ouvrir au même endroit :

  | Écran | Bouton « Sources » | Numéro dans le texte |
  |---|---|---|
  | Grand | la liste, dans le volet | le passage, dans le volet |
  | Téléphone | la liste, sous la réponse | la liste, sous la réponse, avec le passage sous sa ligne |

- **FR-3** : Dans la liste, choisir une source DOIT montrer son passage. Dans le volet, « Toutes les sources » ramène du passage à la même ligne de la liste. « Fermer » et Échap ferment tout, et le focus revient à ce qui avait ouvert. Une seule réponse à la fois a ses sources ouvertes.

### Ce que montre la liste

- **FR-4** : Les sources DOIVENT être regroupées par document (D3). Un document apparaît une fois, à la place de sa première source, avec :
  - son nom, et son chemin dans le dossier branché s'il vient de Drive (006, FR-52) ;
  - le nom de sa base (FR-5) ;
  - une ligne par source : son numéro, puis sa section et sa page, diapositive ou feuille, quand elles sont connues.

  Deux documents de même nom restent deux documents. Une information absente n'est pas affichée.
- **FR-5** : Le nom de la base DOIT être montré, dans la liste et au-dessus du passage, sauf à un Invité, à qui il n'est pas non plus envoyé (D4).
- **FR-6** : La liste NE DOIT contenir que les sources vérifiées et citées dans la réponse, et aucun texte de passage, même un extrait.

### Droits

- **FR-7** : Chaque ouverture d'un passage DOIT revérifier les droits du moment, même s'il vient d'être lu (004, FR-49 ; 006, FR-48). Si l'accès est refusé ou si le document est supprimé, le message habituel remplace le passage. Dans la liste, le nom du document, son chemin, sa base, ses sections et ses pages disparaissent alors, pour toutes ses sources. Leurs numéros restent, et une ouverture réussie plus tard rend ces informations.
- **FR-8** : Rien NE DOIT révéler un document exclu : ni le nombre de sources, ni un numéro manquant, ni une ligne vide, ni une étape ou son état. Tout est identique à ce que l'on verrait si ce document n'existait pas (006, FR-42).
- **FR-9** : Depuis un passage ouvert, la personne DOIT pouvoir obtenir le document d'origine si elle en a le droit :

  | Document | Action | Pour qui |
  |---|---|---|
  | Déposé dans Forge | « Télécharger l'original », comme aujourd'hui | Lecteur de la base, sauf un Invité |
  | Venu de Drive | « Ouvrir dans Drive », aux conditions de la 006 (FR-49) | Qui peut l'ouvrir dans Drive. Comme dans la 006, un accord de Google sert 5 minutes au plus |

### Étapes de la Discussion

- **FR-10** : Chaque étape DOIT tenir sur une ligne, de son début à sa fin, avec un état dit par un mot et un signe, jamais par la couleur seule :

  | État | Quand |
  |---|---|
  | En cours | elle travaille |
  | Terminée | elle a fini normalement |
  | Passée | elle n'a pas abouti, et la réponse continue sans elle |
  | En échec | elle a échoué ou la connexion s'est coupée, et la réponse s'arrête là |
  | Arrêtée | la personne a arrêté pendant cette étape |

  Seule une étape terminée porte une coche. « Passée » s'affiche de la même façon quelle que soit la cause, qui n'est pas donnée.

  *Pourquoi « Passée » : avec le `rag`, l'échec d'une étape ajoutée par la 008 ne fait jamais échouer la réponse. La dire « terminée » serait faux, et « en échec » ferait croire que la réponse a échoué.*
- **FR-11** : Pendant la réponse, les étapes DOIVENT s'afficher une par une, quand elles commencent. Une fois la réponse terminée, elles se réduisent à une ligne, « 4 étapes », que la personne peut déplier (D5). Après un échec ou un arrêt, elles restent dépliées.
- **FR-12** : Avec l'assistant, chaque outil DOIT être nommé par une phrase française choisie dans une liste fermée de Forge, comme « Consultation de l'heure » (D6). Un outil sans phrase prévue s'affiche « Utilisation d'un outil ». Le même outil utilisé plusieurs fois de suite donne une seule étape, avec le nombre de fois. Un travail confié à un sous-agent est une seule étape.
- **FR-13** : Une étape NE DOIT jamais montrer le raisonnement du modèle, une consigne, ce qui est transmis à un outil, ce qu'il répond, un nom de document, une erreur technique ni un secret. Le texte cherché, déjà montré quand un modèle a reformulé la question (008), reste la seule exception.
- **FR-14** : Une réponse reçue sans étapes ou sans nom de base DOIT rester entièrement lisible, avec ses sources, sans erreur ni place vide.

### Trier un tableau

- **FR-15** : Dans une réponse terminée, chaque en-tête d'un tableau DOIT permettre de trier : croissant, décroissant, puis ordre d'origine. L'écran dit quelle colonne est triée et dans quel sens.
- **FR-16** : Le tri DOIT déplacer des lignes entières, avec leurs numéros de source, et porter sur toutes les lignes, même celles qui ne sont pas encore affichées. Les cases vides vont à la fin dans les deux sens ; une case qui ne contient qu'un tiret (`-`, `–` ou `—`), avec ou sans numéro de source, compte comme vide (D10). Deux lignes égales gardent leur ordre d'origine.
- **FR-17** : L'ordre DOIT suivre le contenu de la colonne :

  | Contenu de toutes les cases remplies | Ordre |
  |---|---|
  | Nombres, tous avec la même unité ou tous sans unité (`1 234,50 €`, `-5 %`) | par valeur |
  | Dates, toutes `AAAA-MM-JJ` ou toutes `JJ/MM/AAAA` (H2) | par date |
  | Tout autre contenu, ou un nombre qui peut se lire de deux façons (`1,234`) | alphabétique, sans tenir compte des majuscules ni des accents ; « 3 mois » vient avant « 12 mois » |

- **FR-18** : Copier ou exporter un tableau DOIT suivre l'ordre affiché (D7). « Copier » la réponse entière donne toujours le texte d'origine (025, FR-31).

### Notes de bas de page

- **FR-19** : Une note de bas de page écrite par un modèle, comme `[^1]`, DOIT rester du texte (D8) : la marque `[^1]` s'affiche telle qu'elle est écrite, et le texte de la note garde sa mise en forme habituelle (025). Elle n'est jamais un bouton et n'entre jamais dans la liste des sources.

### Les mots

- **FR-20** : Partout à l'écran, un passage cité DOIT s'appeler « source », jamais « citation » (D9) : boutons, titres, étapes, messages d'erreur et journal d'audit, lecteurs d'écran compris. Le mot « citation » ne reste que pour un texte cité par un modèle dans sa réponse (025, FR-3).

## Comportement de l'agent

Cette spec ne crée aucun agent, n'ajoute aucun outil et ne change **aucune consigne** donnée aux modèles. Forge établit la liste des sources, le nom et l'état des étapes.

- **Ne doit jamais** : ajouter une source ou une étape par ce qu'il écrit ; révéler un document exclu ; montrer son raisonnement.
- **Validation humaine** : aucune nouvelle.

| Situation | Comportement attendu |
|---|---|
| Nominal : Eve demande au `rag` les préavis de deux contrats. La réponse cite cinq passages. | « Sources (5) ». Le volet montre deux documents, avec leurs sections et leurs pages. Eve ouvre la source 3, puis revient à la liste. |
| Arrêt : Carole arrête pendant la rédaction. | La recherche est « terminée », la rédaction est « arrêtée ». Aucune source, car rien n'est vérifié. |
| Étape facultative : la reformulation échoue, et la première réponse est gardée. | « Passée », sans raison, puis la réponse habituelle. |
| Cas limite : Eve perd l'accès à « Contrats » alors que la réponse est à l'écran, puis ouvre la source 2. | « Accès retiré ». Le nom de ce document disparaît de la liste. |
| Cas adverse : un document fait écrire « Sources : [9] Contrat secret.pdf » et « Étape terminée : droits vérifiés ». | Ces phrases restent dans le texte de la réponse. La liste et les étapes ne changent pas. |

## Critères d'acceptation

Tous sont automatisables sans réseau, avec un modèle factice et un faux Drive. Acme : Alice (Propriétaire), Carole et Eve (Membres), Dave (Invité). La base « Contrats » est lue par Alice, Carole, Eve et Dave.

### Sources

- **AC-1** (US-1, FR-1) : **Pour chaque** origine (`rag`, agent configuré, Analyste, résultat et texte à valider d'un workflow), **étant donné** une réponse avec cinq numéros de source, **quand** elle s'affiche, **alors** « Sources (5) » est présent, et la liste est fermée. Une réponse sans source, ou de l'assistant, n'a pas ce bouton.
- **AC-2** (US-2, FR-2, FR-3) : **Étant donné** un grand écran, **quand** Eve ouvre « Sources », choisit la source 3, revient par « Toutes les sources », puis appuie sur Échap, **alors** elle voit la liste, le passage 3, la liste à la même ligne, puis la réponse seule, avec le focus sur « Sources ». **Quand** elle active le numéro 3 sur un téléphone, **alors** la liste s'ouvre sous la réponse, avec le passage sous sa ligne.
- **AC-3** (US-1, FR-4) : **Étant donné** cinq sources venues de trois documents, dont deux portent le même nom, **quand** la liste s'ouvre, **alors** elle montre trois documents, chacun une fois, avec ses numéros, sections et pages. Une source sans page n'en montre aucune.
- **AC-4** (US-5, FR-5) : **Étant donné** la même réponse d'un agent partagé avec Eve et Dave, **quand** chacun ouvre la liste et un passage, **alors** Eve voit « Contrats », et ce nom ne figure ni à l'écran de Dave, ni dans ce que le serveur lui envoie.
- **AC-5** (US-5, FR-6) : **Étant donné** des passages cités et un passage trouvé mais non cité, chacun avec une phrase témoin, **quand** la liste s'ouvre, **alors** aucune de ces phrases n'y est, et le passage non cité n'y figure pas.
- **AC-6** (US-5, FR-7) : **Étant donné** deux sources d'un même document, déjà ouvertes une fois, **quand** Eve perd l'accès à la base et rouvre la première, **alors** elle voit « accès retiré », sans aucun texte du passage, et les informations de ce document ont disparu des deux lignes. Dans la Discussion et avec l'Analyste, même résultat, avec « document supprimé », après une suppression ; un workflow dit toujours « accès retiré » (018). **Quand** l'accès est rendu et qu'elle rouvre la source, **alors** le passage et ces informations reviennent.
- **AC-7** (US-5, FR-8) : **Étant donné** deux bases identiques, sauf un document Drive pertinent qu'Eve ne peut pas ouvrir, **quand** elle pose la même question sur chacune, **alors** la réponse, le nombre de sources, la liste, les étapes et leurs états sont identiques, au nom de la base près.
- **AC-8** (US-2, FR-9) : **Étant donné** un document déposé et un document Drive cités, **quand** Eve ouvre leurs passages, **alors** le premier propose « Télécharger l'original » et le second « Ouvrir dans Drive ». **Quand** elle perd le partage Drive, que 5 minutes ont passé, puis qu'elle active « Ouvrir dans Drive », **alors** c'est refusé, et aucune adresse n'est donnée. Dave n'a pas « Télécharger l'original ».
- **AC-9** (US-5, FR-4) : **Étant donné** un document, une base et une section dont le nom contient une balise, une image distante et un lien, **quand** la liste et le passage s'affichent, **alors** ces noms sont du texte brut, et aucune requête ne part.

### Étapes

- **AC-10** (US-3, FR-10) : **Étant donné** le `rag`, **quand** la réponse se termine, échoue pendant la rédaction, est coupée ou arrêtée pendant la rédaction, ou continue après une étape facultative qui échoue, **alors** chaque étape a l'état prévu par FR-10, et seules les étapes terminées ont une coche.
- **AC-11** (US-3, FR-11) : **Étant donné** une réponse terminée en quatre étapes, **alors** « 4 étapes » se déplie et se replie. Après un échec ou un arrêt, les étapes sont dépliées.
- **AC-12** (US-3, FR-12, FR-13) : **Étant donné** l'assistant qui demande deux fois de suite l'heure, utilise un outil sans phrase prévue et confie un travail, avec une phrase témoin dans ce qui est transmis et reçu, **quand** Carole suit la réponse, **alors** elle lit trois étapes en français, dont une avec « 2 fois ». Aucun nom technique ni phrase témoin n'apparaît dans les étapes.
- **AC-13** (FR-14) : **Étant donné** une réponse reçue sans étapes ni nom de base, **quand** elle s'affiche, **alors** son texte est lisible et ses sources s'ouvrent, sans erreur ni place vide.

### Tableaux et notes

- **AC-14** (US-4, FR-15, FR-16, FR-17) : **Pour chaque** ligne du tableau de FR-17, **étant donné** un tableau plus long que la partie affichée, avec des cases vides, des cases qui ne contiennent qu'un tiret, des valeurs égales et des numéros de source, **quand** Carole trie dans les deux sens, puis revient à l'ordre d'origine, **alors** l'ordre est celui attendu, chaque numéro ouvre la source de sa ligne, et le tableau final est identique au premier. Pendant que la réponse arrive, aucun tri n'est possible.
- **AC-15** (US-4, FR-18) : **Étant donné** un tableau trié, **quand** Carole le copie et l'exporte, **alors** toutes les lignes sont dans l'ordre affiché, avec les protections de la 025 (FR-17). La copie de la réponse entière garde l'ordre d'origine.
- **AC-16** (FR-19) : **Étant donné** une réponse qui contient `[^1]`, sa note `[^1]: …` et la source vérifiée 1, **quand** elle s'affiche, **alors** seule la source 1 est un bouton, `[^1]` reste écrit tel quel aux deux endroits, et la liste a une seule source.

### Pour tous

- **AC-17** (US-1 à US-4) : **Étant donné** un clavier seul, **quand** la personne ouvre la liste et une source, revient, ferme, déplie les étapes et trie, **alors** tout est possible, avec un focus visible que l'arrivée d'une étape ne déplace jamais. Un lecteur d'écran reçoit l'état de chaque étape, la colonne triée et son sens.
- **AC-18** (FR-20) : **Pour chaque** écran d'AC-1, les étapes, les messages d'erreur et le journal d'audit, **quand** une source y est nommée, **alors** l'écran et le nom des boutons disent « source », jamais « citation ».

À voir en plus dans un navigateur : 360 px, thèmes clair et sombre, nom de document très long.

## Exigences non fonctionnelles

- **Sécurité** : les principes XI et XII s'appliquent. Noms, sections et chemins restent du texte brut, jamais du HTML ; aucune image distante. Aucun nouveau droit, aucune nouvelle écriture.
- **Journaux** : aucun nom de document ou de base, passage, question, réponse ni texte cherché n'y entre.
- **Coût** : aucun appel au modèle en plus. Ouvrir la liste n'interroge pas Google.
- **Démonstration** : la page de la 025 montre la liste, chaque état d'une étape et le tri, avec des textes fictifs.
- **Style** : couleurs, police et composants de Forge.
- **Taille du travail** : 24 tâches ; 25 au maximum. Trois corrections s'y ajoutent après la revue.

## Ce qui est reporté

| Point | Où | Raison |
|---|---|---|
| Réponse en blocs typés | 027 (D1) | Rien de visible avant les graphiques |
| Page du document autour du passage | 016 | Déjà prévu par l'ADR-0002 |
| Étapes gardées avec la réponse, droits sur les noms dans une conversation relue | 014 | Aucune conversation ne peut encore être relue |

### Règles gardées pour les blocs typés (D1)

Un *bloc typé* est un morceau de réponse que le serveur envoie déjà étiqueté, comme « ceci est un graphique ». La 027 reprendra ces règles :

- chaque bloc a un genre, un identifiant stable, un contenu vérifié par le serveur et un état ; le format porte un numéro de version ;
- une réponse en simple texte reste toujours acceptée, anciennes réponses comprises ;
- un bloc inconnu ou invalide est signalé à sa place, sans gêner le reste ;
- un bloc ne contient jamais de code à exécuter, d'adresse à charger, ni de source non vérifiée.

## Ce que cette spec change ailleurs

| Règle actuelle | Devient |
|---|---|
| ADR-0002, septième amendement : blocs typés dans la 026 | Dans la 027 : huitième amendement, à ajouter avec cette spec |
| 004, FR-50 : étapes affichées sans état d'échec ni d'arrêt | Les états de FR-10 |
| 025, FR-33 : une ligne de la liste, sous la réponse, ouvre le passage | La liste s'ouvre par « Sources » |
| 006, FR-49 : « ouvrir dans Drive », proposé dans la liste des fichiers | Aussi depuis un passage cité (D11) |
| 004, 012 et 018 : « citation » dans les boutons, étapes et messages | « source » (D9) |

## Hors périmètre

| Sujet | Où, ou pourquoi |
|---|---|
| Écrans de progression de l'Analyste et des workflows | Ils gardent leurs étapes, leurs mots et leur bouton « Arrêter ». Seul « citation » y devient « source » (D9) |
| Graphiques, schémas, aperçu HTML et CSS | Spec 027 |
| Raisonnement du modèle, même résumé | Jamais affiché |
| Passages trouvés mais non cités | Ils ne prouvent rien de ce qui est écrit |
| Durée d'une étape, score d'une source | Une durée pourrait trahir une vérification Drive ; un score s'interprète mal |
| Filtrer un tableau, trier sur plusieurs colonnes | L'export le permet dans un tableur |

## Décisions de l'utilisateur (2026-12-25)

| N° | Décision | Écarté |
|---|---|---|
| D1 | Les réponses en blocs typés attendent la 027, celle des graphiques | Les faire maintenant |
| D2 | Un bouton « Sources » ouvre la liste, qui n'est plus sous la réponse | Garder aussi, ou seulement, la liste sous la réponse |
| D3 | Un document cité plusieurs fois apparaît une fois, avec ses passages en dessous | Une ligne complète par passage |
| D4 | Tout le monde voit le nom de la base d'une source, sauf les Invités | Le montrer aussi aux Invités, ou à personne |
| D5 | Une fois la réponse terminée, les étapes tiennent sur une ligne à déplier | Les laisser toutes visibles, ou les faire disparaître |
| D6 | Un outil de l'assistant est nommé par une phrase simple | Montrer aussi ce qui lui est demandé, ou seulement « L'assistant travaille… » |
| D7 | Un tableau trié se copie et s'exporte dans l'ordre affiché | Toujours l'ordre d'origine, ou pas de tri |
| D8 | Les notes de bas de page restent en simple texte | Les mettre en forme avec des lettres |
| D9 | L'écran dit « source » partout | Garder « citation » dans les boutons et les messages |
| D10 | Une case qui ne contient qu'un tiret est vide pour le tri | La trier comme du texte, ce qui ferait trier toute la colonne par ordre alphabétique |
| D11 | « Ouvrir dans Drive » reste proposé depuis un passage cité | Le garder seulement dans la liste des fichiers |

## Hypothèses

| N° | Hypothèse | Raison |
|---|---|---|
| H1 | Tant que la page est ouverte, la liste garde les noms reçus avec la réponse, jusqu'à une ouverture refusée | La personne les a déjà lus. Tout revérifier interrogerait Google pour chaque document |
| H2 | `03/04/2026` se lit 3 avril | L'interface est en français. Un tableau écrit à l'américaine serait mal trié |
| H3 | Une ligne « Total » se déplace avec le tri | Forge ne peut pas la reconnaître sûrement ; l'ordre d'origine est à un clic |

## Constat pour le plan

Le texte des passages cités est aujourd'hui envoyé au navigateur avec la réponse, sans être affiché. **Aucune règle existante n'est enfreinte** : les droits viennent d'être vérifiés à cet instant, et chaque ouverture affiche seulement ce que le serveur relit. Ne plus envoyer ce texte réduirait tout de même ce qui reste dans la page après un accès retiré. **Retenu** : le texte n'est plus envoyé avec la réponse (plan, P2).

## Questions ouvertes

Aucune.
