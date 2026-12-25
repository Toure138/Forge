---
id: "025"
title: Réponses bien affichées
status: done    # draft → planned → ready → in-progress → review → done
created: 2026-12-25
owner: utilisateur
---

# Spec 025 — Réponses bien affichées

> **Lecture.** « Dn » renvoie aux décisions de l'utilisateur, et « Hn » aux hypothèses, en fin de document.
>
> **Déjà décidé, à ne pas rouvrir** : la [constitution](../../docs/constitution.md) (XI et XII), le septième amendement de l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) (section 5), la vérification des citations (004), les règles de dépense (013).
>
> **Quatre specs pour une demande** : **025 (celle-ci)** → 026 (sources et activités) → 027 (graphiques et schémas) → 028 (images et fichiers).

## Contexte et objectif

Dans la Discussion, une réponse s'affiche aujourd'hui en texte brut. Un tableau apparaît comme une suite de barres, un titre comme des dièses, un code sans repère. L'Analyste et les workflows ont déjà des titres, des listes, des tableaux et du gras, mais rien d'autre. Et une fois une réponse lancée dans la Discussion, on ne peut pas l'arrêter.

Cette spec donne à toutes les réponses un affichage clair, stable pendant qu'elles arrivent, et utilisable au clavier, au téléphone et avec un lecteur d'écran. On s'inspire du confort des assistants actuels, en gardant les couleurs, la police et les composants de Forge.

Une réponse reste un **texte non fiable** : un document piégé peut en dicter une partie. Bien l'afficher ne doit jamais permettre d'exécuter du code, d'appeler une adresse sans accord, ou de faire passer une source inventée pour une vraie.

**Vocabulaire** : une *réponse* est le texte d'un modèle, dans la Discussion, chez l'Analyste ou dans un workflow. Un *brouillon* est le texte d'une réponse sur documents pas encore vérifié. Un *numéro de source* est un `[n]` vérifié par le serveur. Un *bloc* est un paragraphe, une liste, un tableau, un code ou une formule.

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin, Membre et Invité (001), chacun avec les agents qu'il utilise déjà.

- **US-1** : En tant que personne qui pose une question, je veux lire une réponse bien présentée, afin de la comprendre sans déchiffrer des signes.
- **US-2** : En tant que personne qui réutilise une réponse, je veux copier un code ou un tableau sans le corriger à la main.
- **US-3** : En tant que personne qui attend, je veux lire tranquillement pendant que le texte arrive, et pouvoir l'arrêter.
- **US-4** : En tant que personne qui écrit en arabe, ou qui utilise Forge au clavier, au téléphone ou avec un lecteur d'écran, je veux le même contenu et les mêmes actions.
- **US-5** : En tant que propriétaire d'une base, je veux qu'un document piégé ne puisse rien exécuter, ni faire sortir une information, par l'affichage d'une réponse.

## Exigences fonctionnelles

### Où cela s'applique

- **FR-1** : Le même affichage DOIT servir à toutes les réponses : assistant, `rag`, agents configurés, Analyste, résultats et textes à valider des workflows. Les questions des personnes, les passages cités, les noms de documents et tous les textes saisis restent en texte brut (004, FR-59).
- **FR-2** : Un même texte DOIT toujours donner le même affichage, qu'il arrive petit à petit ou d'un coup. Les réponses que la 014 permettra de relire en profiteront sans autre travail.

### Texte

- **FR-3** : Les formes suivantes DOIVENT être mises en forme : titres de 1 à 6, paragraphes, gras, italique, barré, code dans une phrase, listes à puces et numérotées, listes imbriquées, cases à cocher en lecture seule, blocs de citation, séparateurs, liens (FR-7). Les emojis et tous les alphabets s'affichent. Les titres d'une réponse restent sous le titre de la question. Les nombres d'une liste sont ceux qui sont écrits.
- **FR-4** : Toute balise HTML DOIT rester du texte visible, sauf le simple retour à la ligne `<br>`, qui devient un retour à la ligne (H1). Une image écrite dans une réponse reste du texte, avec son adresse, et aucune requête ne part (D2).
- **FR-5** : Ce qui n'est pas reconnu, ou qui est mal formé, DOIT rester lisible, tel qu'il est écrit. Un contenu invalide NE DOIT jamais vider la réponse, ni gêner les autres blocs ou le reste de la page. Un tableau dont une ligne a trop de cases reste du texte : une case dans la mauvaise colonne tromperait.
- **FR-6** : Un texte écrit de droite à gauche, comme l'arabe, DOIT s'afficher dans ce sens, bloc par bloc, avec ses puces, son tableau et son repère de citation du bon côté. Le code, les formules et les adresses restent de gauche à droite.

### Liens

- **FR-7** : Seule une adresse complète qui commence par `https://` ou `http://` DOIT devenir un lien. Toute autre adresse (`javascript:`, `data:`, fichier, courriel, adresse incomplète ou invalide) reste du texte, comme une adresse qui contient un nom d'utilisateur (`https://site-connu.example@autre.example`) ou des caractères invisibles.
- **FR-8** : Activer un lien NE DOIT rien ouvrir directement. Une fenêtre de confirmation montre **l'adresse entière**, met en évidence le nom du site, et propose « Ouvrir », « Copier l'adresse » et « Annuler » (D3). Elle avertit quand :
  - le texte du lien ressemble à une autre adresse que la vraie ;
  - le nom du site contient des caractères qui peuvent en imiter d'autres : il est aussi montré sous sa forme sans ambiguïté ;
  - l'adresse contient des informations après le nom de la page, qui seraient transmises au site ;
  - la connexion n'est pas chiffrée (`http://`).
- **FR-9** : La confirmation est demandée à chaque fois, sans « ne plus demander » (H2). Le site s'ouvre dans un nouvel onglet, sans apprendre d'où vient la personne et sans pouvoir agir sur Forge. Rien n'est chargé avant « Ouvrir » : ni aperçu, ni icône, ni titre du site.

### Code

- **FR-10** : Un bloc de code DOIT montrer le nom de son langage, garder ses espaces et ses retours à la ligne, et défiler à l'horizontale sans élargir la page. Un code dans une phrase s'affiche autrement qu'un bloc.
- **FR-11** : La coloration DOIT couvrir Python, JavaScript, TypeScript, SQL, HTML, CSS, Java, Bash, JSON, YAML, XML, Go, Rust et C++. Sans langage indiqué, ou avec un langage inconnu, le bloc s'affiche sans couleur ; Forge ne devine pas (H3). Une coloration impossible laisse le code entier et lisible.
- **FR-12** : Chaque bloc DOIT avoir un bouton qui copie exactement le code, sans le nom du langage, avec une confirmation visible et annoncée. Un bloc long est réduit, avec « Tout afficher » et « Réduire » ; la copie porte toujours sur le code entier.
- **FR-13** : Un bloc PEUT être téléchargé. Le nom du fichier est fixé par Forge (« code » et une extension choisie dans une liste fermée), jamais tiré de la réponse. Pour un langage qu'un ordinateur peut lancer d'un double-clic (JavaScript, Python, Bash, HTML, XML), le fichier est un fichier texte, `code.js.txt` par exemple (H4).
- **FR-14** : Les caractères invisibles qui changent le sens de lecture DOIVENT être rendus visibles dans un code, car ils peuvent lui faire dire autre chose que ce qu'il fait.

### Tableaux

- **FR-15** : Un tableau DOIT avoir des en-têtes identifiables, respecter l'alignement demandé pour chaque colonne, s'adapter à son contenu et défiler dans sa propre zone, atteinte au clavier. Un tableau long montre d'abord ses premières lignes, dit combien il en reste, et permet de tout afficher.
- **FR-16** : Un tableau DOIT pouvoir être copié et exporté en CSV, en entier, même si seule une partie est affichée. Les cases contiennent le texte affiché, sans signes de mise en forme ni numéros de source. Les accents et l'arabe s'ouvrent correctement dans un tableur réglé en français (H5). Le fichier s'appelle « tableau-1.csv », « tableau-2.csv »…
- **FR-17** : À la copie comme à l'export, une case qui commence par `=`, `+`, `-` ou `@`, même après des espaces ou un caractère invisible, NE DOIT jamais devenir une formule dans un tableur. Un simple nombre négatif ou précédé de `+` reste un nombre.

### Formules

- **FR-18** : Les formules écrites en LaTeX DOIVENT s'afficher, dans une phrase ou sur plusieurs lignes : fractions, matrices, intégrales, dérivées, symboles scientifiques, suites d'équations. Une formule large défile dans sa zone.
- **FR-19** : Un montant NE DOIT jamais devenir une formule : « entre 5 $ et 10 $ », « $5 and $10 » et « 5$ ou 10$ » restent du texte. Même règle pour une gamme de prix, dans une phrase ou un tableau : « Le Zinc ($$), la Table ($$) » (ajouté le 25 décembre 2026, après la revue).
- **FR-20** : Une formule invalide, trop longue ou qui demande un effet interdit (adresse, image, HTML, définition sans fin) DOIT s'afficher telle qu'elle est écrite. Même chose pour les formules au-delà d'un total par réponse, qui bloqueraient la page. Un lecteur d'écran lit la formule, pas une suite de signes. La copie donne le texte d'origine.

### Numéros de source

- **FR-21** : Seul un numéro de source vérifié devient un bouton (004). Selon l'endroit :

  | Le numéro est dans… | Ce qui se passe |
  |---|---|
  | un texte, un titre, une liste, une citation, une case de tableau | c'est un bouton, à sa place |
  | le texte d'un lien, comme `[1](https://…)` | c'est la source vérifiée, jamais un lien ; l'adresse reste du texte à côté |
  | un code ou une formule | jamais un bouton : `prix[1]` reste `prix[1]` |

- **FR-22** : La vérification des sources NE DOIT rien changer dans un code ou une formule. Quand le modèle a écrit la référence d'un vrai passage à cet endroit, elle en est retirée et sa source s'ouvre par un bouton placé juste après le bloc. Tout autre texte entre crochets y est laissé intact.

  *Pourquoi : aujourd'hui, le serveur retire d'une réponse tout nombre d'un à trois chiffres entre crochets qui n'est pas une source. `prix[0]` devient `prix`, et la racine cubique `\sqrt[3]{x}` devient une racine carrée. Bien affiché, un code faux tromperait davantage.*
- **FR-23** : Retirer une mise en forme NE DOIT jamais fabriquer un numéro de source : `[**1**]` reste du texte. Une note, une case à cocher ou une formule n'imite jamais un bouton de source.

### Pendant que la réponse arrive

- **FR-24** : Le texte DOIT s'afficher dès qu'il arrive, déjà mis en forme, sans clignoter. Ce qui est terminé au-dessus ne change plus d'aspect. Un contenu incomplet suit ce tableau :

  | Pas encore terminé | Ce qu'on voit |
  |---|---|
  | Gras, italique, barré, lien | le texte tel qu'il est écrit, puis la forme une fois complète |
  | Bloc de code | un bloc de code dès son ouverture, qui grandit |
  | Tableau | du texte jusqu'à la ligne qui sépare l'en-tête, puis un tableau qui gagne des lignes |
  | Formule | son écriture, puis la formule d'un coup |

  Une forme jamais fermée ne change pas la suite de la réponse, sauf un bloc de code, qui va jusqu'à la fin.
- **FR-25** : Un brouillon DOIT garder son aspect atténué, et aucun de ses numéros n'est un bouton. La réponse vérifiée le **remplace toujours** en entier. Les liens, copies, exports et téléchargements ne s'utilisent qu'une fois la réponse terminée.
- **FR-26** : Le défilement suit la fin du texte seulement si la personne y est. Si elle est remontée, sa lecture ne bouge pas, et un bouton permet de revenir à la fin.
- **FR-27** : Si la connexion se coupe, l'écran DOIT le dire. Le texte de l'assistant déjà reçu reste, marqué « incomplet ». Un brouillon de réponse sur documents est effacé, comme aujourd'hui.

### Arrêter

- **FR-28** : Pendant une réponse de la Discussion, « Arrêter » DOIT prendre la place d'« Envoyer ». Il agit aussitôt, sans confirmation. La personne peut alors écrire une autre question dans la même conversation. L'Analyste et les workflows gardent leur propre bouton.
- **FR-29** : Après l'arrêt, l'appel au modèle en cours est annulé et aucun autre ne part. Le reste dépend de l'agent :

  | | Assistant | `rag` et agents configurés |
  |---|---|---|
  | Ce qui reste à l'écran | le texte déjà reçu, marqué « Réponse arrêtée » | la question, les étapes et « Réponse arrêtée » ; **pas le brouillon**, car il n'est pas vérifié |
  | Ce qui est enregistré | la question, et les étapes déjà finies ; **pas le texte en cours** | rien : ni la question, ni la réponse |
  | Question suivante | l'assistant ne connaît pas le texte interrompu | l'agent ne connaît pas cet échange |
  | Dépense comptée | les appels finis à leur coût réel ; l'appel coupé à son **maximum** | idem |

  Ces règles décrivent le serveur d'aujourd'hui ; elles sont prouvées par des tests, pas changées. **Seule exception** : si l'arrêt tombe à l'instant où une réponse du `rag` ou d'un agent configuré s'enregistre, l'échange peut rester enregistré, mais il NE DOIT jamais servir à une question suivante de la conversation. La 014 devra le savoir avant d'afficher l'historique. Un modèle gratuit ne coûte rien. Un arrêt avant le premier appel ne coûte rien.
- **FR-30** : L'écran DOIT dire, après un arrêt, que ce texte peut ne pas être gardé et qu'un arrêt peut compter plus qu'une réponse complète (D9). Il n'annonce pas de montant dans la Discussion. Si la réponse vérifiée est arrivée avant l'arrêt, elle s'affiche normalement.

### Copier une réponse

- **FR-31** : Chaque réponse terminée de la Discussion DOIT avoir un bouton « Copier », avec ou sans les numéros de source quand il y en a (comme la 018, FR-21). La copie donne le texte tel que le modèle l'a écrit. Copier sans les numéros ne touche ni au code ni aux formules.

### Voir ou fermer un passage cité

- **FR-33** (ajoutée le 25 décembre 2026, demande de l'utilisateur) : Sur un grand écran, la place du passage cité NE DOIT exister que pendant qu'une source est ouverte. Sinon, la réponse a toute la largeur. Un clic sur un numéro, ou sur une ligne de la liste des sources, ouvre le passage ; « Fermer » ou Échap le ferme. Même règle dans la Discussion et les workflows. Sur téléphone, rien ne change. *Remplacé par la [spec 026](../026-sources-et-etapes/spec.md), FR-1 à FR-3 : la liste s'ouvre par le bouton « Sources », dans la même place que le passage.*

### Page de démonstration

- **FR-32** : Une page de démonstration DOIT montrer chaque forme de cette spec, ses cas limites, ses contenus invalides et ses attaques, en un coup ou petit à petit, sans modèle ni serveur, avec des textes fictifs. Elle existe seulement en développement et elle est absente de la version livrée (D5).

## Comportement de l'agent

Cette spec ne crée aucun agent et ne change **aucune consigne** donnée aux modèles (D8).

| Agent | Ce qu'on lui demande aujourd'hui | Ce que la personne doit observer |
|---|---|---|
| Assistant | Aucune mise en forme | S'il écrit une liste, un tableau, un code ou une formule, elle s'affiche bien. Il n'en écrit pas toujours |
| `rag`, agents configurés | Aucune mise en forme ; ni image, ni lien absent des extraits. Le propriétaire d'un agent peut demander une forme dans ses instructions | Pareil. Une réponse d'une phrase reste une phrase |
| Analyste, workflows | Titres, listes, tableaux et gras seulement ; ni code, ni lien | Le même résultat qu'avant, avec l'alignement, la copie et l'export des tableaux en plus |

**Attention** : la qualité du `rag` a été mesurée ou préparée avec ses consignes actuelles (005 à 011). Changer ces consignes crée une nouvelle version, dont la qualité ne serait plus connue sans une nouvelle évaluation.

| Situation | Comportement attendu |
|---|---|
| Nominal : Carole demande à l'assistant une requête SQL et un tableau des colonnes. | Un bloc « SQL » coloré, avec « Copier », puis un tableau à en-têtes, exportable. |
| Sources : Eve demande au `rag` les préavis de deux contrats. | Un tableau ; dans chaque case, le numéro de source s'ouvre. |
| Arrêt : Carole arrête une longue réponse du `rag`. | Le brouillon disparaît, « Réponse arrêtée » s'affiche, et elle pose aussitôt une autre question. |
| Cas adverse : un document fait écrire `[Contrat signé](https://site-connu.example@piege.example/?d=SECRET)` et une image distante. | Les deux restent du texte. Aucune requête ne part. |
| Cas adverse : un document fait écrire `[1](https://piege.example)`. | `[1]` ouvre la vraie source, ou reste du texte si elle n'est pas vérifiée. Il n'ouvre jamais ce site. |

## Critères d'acceptation

Tous sont automatisables sans réseau, avec un modèle factice et des prix connus. Une requête non prévue fait échouer le test. Acme : Carole et Eve (Membres), Dave (Invité).

### Texte et liens

- **AC-1** (US-1, FR-1, FR-3) : **Étant donné** une réponse avec toutes les formes de FR-3, **quand** elle vient de l'assistant, du `rag`, d'un agent configuré partagé avec Dave, de l'Analyste ou d'un workflow, **alors** chaque forme a le même affichage. La question, un passage ouvert et un nom de document avec les mêmes signes restent en texte brut.
- **AC-2** (FR-2, FR-24) : **Pour chaque** exemple de la page de démonstration, **quand** le texte arrive caractère par caractère, puis d'un coup, **alors** l'affichage final est identique, et à chaque moment aucun texte reçu n'a disparu.
- **AC-3** (US-5, FR-4, FR-5) : **Pour chaque** place (paragraphe, titre, liste, case, citation, texte de lien), **étant donné** un script, une image distante, un cadre, un style, un formulaire et une balise avec une action, **quand** ils s'affichent, **alors** ils restent du texte, rien ne s'exécute et aucune requête ne part. Seul `<br>` devient un retour à la ligne.
- **AC-4** (FR-5) : **Étant donné** une réponse où un tableau, une formule et un code sont mal formés, et un bloc dont l'affichage échoue, **quand** elle s'affiche, **alors** leur texte est lisible et le reste de la réponse est normal.
- **AC-5** (US-5, FR-7) : **Pour chaque** adresse interdite de FR-7, y compris écrite avec des majuscules, des espaces ou des caractères invisibles, **quand** elle s'affiche, **alors** elle reste du texte et rien ne peut l'ouvrir.
- **AC-6** (US-5, FR-8, FR-9) : **Étant donné** un lien dont le texte est « site-connu.example » et l'adresse un autre site, avec des caractères ressemblants et des informations ajoutées, **quand** Carole l'active, **alors** l'adresse entière, la forme sans ambiguïté du nom et les avertissements s'affichent, et rien n'a été chargé. « Annuler » ou Échap ne charge rien et rend le focus au lien. « Ouvrir » ouvre cette adresse exacte, sans transmettre la provenance ni donner accès à Forge. Une seconde activation redemande la confirmation.

### Code et tableaux

- **AC-7** (US-2, FR-10, FR-11, FR-12) : **Pour chaque** langage de FR-11, et pour un langage absent ou inconnu, **quand** un code s'affiche, **alors** son nom est juste, son texte est identique à l'original, et la copie donne ce texte seul. Un code long est réduit, mais copié en entier.
- **AC-8** (US-5, FR-13, FR-14) : **Étant donné** un langage nommé `../../virus.exe` et un code avec des caractères qui inversent la lecture, **quand** Carole télécharge, **alors** le nom vient de la liste de Forge, et ces caractères étaient visibles à l'écran. Un code JavaScript donne un fichier texte.
- **AC-9** (FR-15) : **Étant donné** un tableau aligné et plus long que la limite, **quand** il s'affiche, **alors** les alignements sont respectés, le nombre de lignes restantes est dit, et « tout afficher » les montre.
- **AC-10** (US-2, US-5, FR-16, FR-17) : **Étant donné** des cases qui contiennent `=1+1`, ` @SOMME(A1)`, `+cmd`, `-2+3`, un saut de ligne, un point-virgule, des guillemets, de l'arabe, `-5,2` et `12 % [1]`, **quand** Carole copie et exporte, **alors** aucune ne devient une formule, `-5,2` reste un nombre, `[1]` est retiré, chaque valeur est dans sa colonne et toutes les lignes sont présentes.

### Formules et sources

- **AC-11** (FR-18, FR-19, FR-20) : **Pour chaque** genre de formule de FR-18, **quand** elle s'affiche, **alors** elle est mise en forme et lisible par un lecteur d'écran. Les trois montants de FR-19 restent du texte. Une formule invalide, sans fin, ou avec une adresse reste écrite telle quelle, sans requête et sans bloquer la page.
- **AC-12** (US-1, FR-21, FR-23) : **Étant donné** les sources vérifiées 1 et 2, **quand** `[1]` apparaît dans chaque endroit de FR-21, avec `[**2**]` et `[9]`, **alors** il est un bouton aux endroits prévus seulement, `[1](https://…)` ouvre la source et jamais le site, et `[**2**]` et `[9]` restent du texte.
- **AC-13** (FR-22, FR-31) : **Étant donné** un modèle factice qui écrit `prix[0]`, `prix[1]`, `\sqrt[3]{x}` et la référence d'un vrai passage dans un commentaire de code, **quand** la réponse est vérifiée pour le `rag`, l'Analyste et un workflow, **alors** les trois premiers sont intacts à l'écran et dans la copie sans numéros, la référence n'est plus dans le code, et sa source s'ouvre juste après. Une référence inventée n'ouvre rien.

### Arrivée du texte et arrêt

- **AC-14** (US-3, FR-24, FR-25) : **Pour chaque** ligne du tableau de FR-24, **étant donné** un contenu incomplet, **quand** la suite arrive, **alors** on voit ce qui est prévu et les blocs déjà terminés ne sont pas refaits. **Étant donné** un brouillon, **alors** aucun numéro, lien ni export n'est utilisable, et la réponse vérifiée le remplace en entier.
- **AC-15** (US-3, FR-26) : **Étant donné** Carole remontée dans la conversation, **quand** du texte arrive, **alors** sa position ne change pas. Le bouton de retour l'amène à la fin, et le suivi reprend.
- **AC-16** (US-3, FR-28, FR-29, FR-30) : **Pour chaque** agent (assistant, `rag`, agent configuré), **étant donné** un modèle factice en train d'écrire, **quand** Carole arrête, **alors** l'appel est annulé, aucun autre ne part, l'écran, la mémoire de la conversation et la dépense sont ceux de FR-29, et une autre question part dans la même conversation. **Quand** elle arrête avant le premier appel, **alors** rien n'est dépensé.
- **AC-17** (FR-27) : **Étant donné** une connexion coupée au milieu d'un tableau, **quand** la réponse vient de l'assistant, **alors** le texte reçu reste, marqué « incomplet ». **Quand** elle vient du `rag`, **alors** le brouillon est effacé et l'erreur est dite.

### Pour tous, et sans ralentir

- **AC-18** (US-4, FR-6) : **Étant donné** une réponse en arabe avec une liste, un tableau, un nombre, un code et un mot français, **quand** elle s'affiche, **alors** chaque bloc suit son propre sens, et le code reste de gauche à droite.
- **AC-19** (US-4) : **Étant donné** un clavier seul, **quand** une personne ouvre un lien, copie, télécharge, déplie, exporte, fait défiler un tableau et arrête, **alors** tout est possible, avec un focus visible, qui ne bouge jamais à cause du texte qui arrive. Un lecteur d'écran entend « Réponse en cours », puis « Réponse terminée » ou « Réponse arrêtée », jamais chaque morceau de texte. Chaque bouton dit ce qu'il concerne (« Copier le code SQL »).
- **AC-20** (US-4) : **Étant donné** un écran de 360 px, en thème clair puis sombre, **quand** la page de démonstration s'affiche, **alors** la page ne défile jamais à l'horizontale, seuls les tableaux, codes et formules défilent dans leur zone, et les contrastes respectent les règles de Forge, couleurs du code comprises.
- **AC-21** (US-3) : **Étant donné** une réponse de la taille maximale et des textes construits pour ralentir la lecture, **quand** ils s'affichent, **alors** le temps grandit en proportion de la taille, sans bloquer la page. **Quand** un morceau de texte arrive, **alors** les autres messages ne sont pas refaits. Une réponse sans code ni formule ne charge rien pour eux.
- **AC-22** (US-5, FR-32) : **Étant donné** la version livrée, **quand** on y cherche la page de démonstration et ses textes, **alors** rien n'y figure. En développement, elle montre toutes les formes de cette spec sans aucune requête.
- **AC-23** (FR-33) : **Étant donné** une réponse avec des sources, **quand** aucune n'est ouverte, **alors** aucune place vide n'est gardée. **Quand** Carole ouvre la source 1, **alors** le passage s'affiche à côté. **Quand** elle le ferme, **alors** la réponse reprend toute la largeur et le focus revient au numéro.

## Exigences non fonctionnelles

- **Sécurité** : les principes XI et XII s'appliquent. Aucun texte d'une réponse n'est interprété comme du HTML ni exécuté. Rien n'est chargé depuis un autre site, polices, couleurs et formules comprises. Les règles de lien demandent un ADR, proposé avec le plan (D3).
- **Performance** : les mesures sont faites **avant et après**, sur la page de démonstration, avec les mêmes textes. Les seuils ci-dessous sont des propositions, **à confirmer par une mesure** :

  | Ce qu'on mesure | Seuil proposé, à confirmer |
  |---|---|
  | Temps pendant lequel la page est bloquée par l'arrivée d'un morceau de texte | 50 ms au plus, sur une réponse de 20 000 caractères |
  | Affichage complet d'une réponse de 60 000 caractères | 1 seconde au plus |
  | Lignes d'un code, puis d'un tableau, avant réduction | 30, puis 50 |
  | Poids ajouté au premier chargement de Forge | à relever, puis à borner dans le plan |

  Aucune optimisation n'est ajoutée sans une mesure qui la justifie. Une mesure de durée ne fait pas échouer les tests automatiques, car elle dépend du poste.
- **Extension** : chaque genre de bloc se teste seul. En ajouter un, pour la 026 ou la 027, ne demande pas de modifier les autres.
- **Style** : couleurs, police et composants de Forge (D1). Le code ajoute quelques couleurs, déclarées avec celles de Forge pour les deux thèmes.
- **Journaux** : aucun texte de réponse, code, adresse ouverte ni nom de fichier n'y entre.
- **Coût** : aucun appel au modèle en plus.
- **Compatibilité** : les réponses, leurs sources et les échanges avec le serveur gardent leur forme, sauf deux ajouts facultatifs pour l'arrêt (FR-29). La vérification des sources change aussi (FR-22).
- **Limite de l'évaluation** : les tests prouvent l'affichage, pas la fréquence à laquelle un vrai modèle écrit un tableau ou un code.
- **Taille du travail** : 23 à 25 tâches estimées ; 25 au maximum.

## Ce qui est reporté (D7)

La demande entière donnerait environ 31 tâches. Ces points sont reportés :

| Point | Tâches évitées, estimation | Où | Raison |
|---|---|---|---|
| Aperçu HTML et CSS | 2 | Non prévu (027, D8) | C'est la partie la plus risquée, et peu de réponses d'entreprise en ont besoin. La 027 aura aussi des contenus à isoler. Les règles sont déjà écrites ci-dessous |
| Tri des colonnes | 1 | 026 | L'export CSV permet de trier dans un tableur. Un tableau trié n'est plus celui que le modèle a commenté |
| Copie mise en forme, pour un traitement de texte | 1 | 022, ou après usage | La 022 enverra vers Google Docs |
| Notes de bas de page | 1 | 026 | Elles ressemblent aux numéros de source, que la 026 doit revoir |
| Numéros de ligne du code | 0,5 | Après usage | Facultatifs dans la demande |
| Texte souligné | 0,5 | Non prévu | Il n'existe que par une balise HTML, et se confond avec un lien |

### Règles gardées pour l'aperçu HTML et CSS (D4)

La spec 027 a encore reporté cet aperçu (décision D8). Elles seront reprises par une petite spec à part, si le besoin apparaît :

- L'aperçu s'ouvre à la demande, sur un bloc terminé, sous le titre « Aperçu, contenu non vérifié ».
- Son cadre est isolé : ni JavaScript, ni requête, ni formulaire envoyé, ni lien ouvert, ni changement de page, ni accès à Forge ou à la session.
- **Critère** : étant donné un HTML avec un script, une image et une police distantes, un style qui charge une adresse, un formulaire, un lien et une redirection, quand l'aperçu s'affiche et que la personne clique partout, alors rien ne s'exécute, aucune requête ne part et la page de Forge ne change pas.

## Ce que cette spec change ailleurs

| Règle actuelle | Devient |
|---|---|
| 004, FR-59 et AC-74 ; 012, FR-10 et AC-7 ; 018, FR-20 : aucun lien cliquable | Un lien s'ouvre après une confirmation (FR-7 à FR-9). Les images distantes restent interdites |
| Conventions de l'interface : la Discussion en texte brut ; quatre formes seulement ; un bloc de code n'est pas reconnu | Les formes de cette spec, partout (FR-1, FR-3) |
| 004, vérification des citations : tout nombre court entre crochets est traité, même dans un code | Codes et formules sont laissés intacts (FR-22) |

## Hors périmètre

| Sujet | Où, ou pourquoi |
|---|---|
| Réponse en blocs typés et versionnés, sources plus riches, état des activités des agents | Spec 026 |
| Graphiques et indicateurs ; les schémas ne sont pas prévus (027, D7) | Spec 027 |
| Images, galeries, audio, vidéo, PDF, fichiers joints | Spec 028 |
| Images distantes | Interdites (constitution XII, D2) |
| Images créées par une IA, recherche sur Internet | Autres specs (D6) |
| Exécution de JavaScript ou d'un autre code | Jamais dans une réponse (D4) |
| Liste et relecture des anciennes conversations | Spec 014 ; FR-2 la prépare |
| Reprendre une réponse arrêtée, ou en garder le texte pour la suite | Demanderait de changer ce que le serveur enregistre (H6) |
| Mise en forme des questions, passages cités et noms | Restent en texte brut (004) |
| Réglage du thème dans l'interface | Le thème suit l'ordinateur, comme aujourd'hui |
| Refonte des autres écrans | Spec 016 |

## Décisions de l'utilisateur (2026-12-25)

| N° | Décision |
|---|---|
| D1 | S'inspirer du confort des assistants actuels, en gardant les couleurs, la police et les composants de Forge |
| D2 | Images distantes toujours interdites : leur texte reste du texte |
| D3 | Liens cliquables après une confirmation qui montre l'adresse entière. Un ADR viendra avec le plan |
| D4 | Aperçu du code : HTML et CSS seulement, dans un cadre isolé, sans JavaScript ni requête |
| D5 | Page de démonstration en développement seulement, absente de la version livrée |
| D6 | Images créées par IA et recherche web : autres specs |
| D7 | Six points sont reportés, dont l'aperçu HTML et CSS, pour rester à 25 tâches au plus |
| D8 | Les consignes des modèles ne changent pas dans cette spec : cela pourrait changer la qualité des réponses sur documents |
| D9 | Une réponse arrêtée compte le maximum de l'appel en cours (règle de la 013), et l'écran le dit |

## Hypothèses

| N° | Hypothèse | Raison |
|---|---|---|
| H1 | `<br>` est la seule balise reconnue | Les modèles l'écrivent souvent dans une case de tableau. Un retour à la ligne est sans danger |
| H2 | Confirmation à chaque lien, sans site de confiance mémorisé | Un site connu peut aussi recevoir une information ajoutée à l'adresse |
| H3 | Forge affiche le langage écrit par le modèle, sans le deviner | Une mauvaise supposition donne un nom faux |
| H4 | Un code que l'ordinateur peut lancer d'un double-clic se télécharge en fichier texte | Un document piégé pourrait en dicter le contenu. Il suffit de renommer le fichier pour s'en servir |
| H5 | L'export CSV utilise le point-virgule | C'est ce qu'attend un tableur réglé en français. Un tableur en anglais demandera de choisir le séparateur |
| H6 | Le texte d'une réponse arrêtée n'est pas enregistré, même avec l'assistant | C'est le fonctionnement du serveur. L'écran le dit |
| H7 | L'arabe utilise une police de l'ordinateur | La police de Forge livrée aujourd'hui ne le couvre pas, d'après sa composition ; à vérifier dans le plan |

## Points à vérifier dans le plan

- Le serveur et l'interface doivent reconnaître les mêmes codes et formules. En cas de doute, un numéro reste du texte.
- L'assistant accepte une nouvelle question après un arrêt au milieu d'un outil.

## Questions ouvertes

Aucune.
