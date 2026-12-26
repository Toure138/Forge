---
id: "022"
title: Envoyer le résultat d'un workflow vers Google Docs ou Sheets
status: review   # draft → planned → ready → in-progress → review → done
created: 2026-12-26
owner: utilisateur
---

# Spec 022 — Envoyer le résultat d'un workflow vers Google Docs ou Sheets

> **Lecture.** « Qn » renvoie aux décisions en fin de document, et « Hn » aux hypothèses.
>
> **Déjà décidé, à ne pas rouvrir** :
> - l'[ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md), sixième amendement : c'est la première écriture hors de Forge, elle exige l'accord de la personne **à chaque envoi** (D13), et la nouvelle autorisation Google demande un ADR avant le code ;
> - l'[ADR-0013](../../docs/adr/0013-workflows-assembles-par-blocs.md) : cinq blocs, aucun droit en plus ;
> - les règles des specs [006](../006-google-drive/spec.md) (Drive), [018](../018-premiers-workflows/spec.md) (résultat, droits, confidentialité, journaux), [025](../025-rendu-des-reponses/spec.md) et [027](../027-graphiques-et-schemas/spec.md) (affichage).
>
> **Décisions** : l'utilisateur a demandé le 2026-12-26 que l'agent prenne ses propres recommandations, sans s'arrêter pour les faire valider. Elles sont écrites en fin de document, avec leur raison, pour être relues plus tard.

## Contexte et objectif

Un workflow produit un résultat : une synthèse, une comparaison, un tableau. Aujourd'hui, la personne ne peut que le copier (018, FR-21). Si elle veut le retravailler, le partager avec ses collègues ou le ranger avec ses autres documents, elle doit le coller à la main dans Google Docs ou Google Sheets, et les tableaux s'y collent mal.

Cette spec ajoute deux boutons sous le résultat : « Envoyer vers Google Docs » et, quand le résultat contient un tableau, « Envoyer vers Google Sheets ». Forge crée un **nouveau** fichier dans le Google Drive de la personne, après son accord, à chaque envoi.

C'est la première fois que Forge écrit hors de lui-même. D'où trois exigences : un accord à chaque envoi, la permission Google la plus étroite possible, et aucune sortie d'un contenu confidentiel.

**Vocabulaire**
- *Résultat* : le texte final d'une exécution de workflow, tel que l'écran le montre (018, FR-20).
- *Envoi* : la création d'un fichier Google à partir d'un résultat.
- *Autorisation d'envoi* : la permission que la personne donne à Forge chez Google, limitée aux fichiers que Forge crée lui-même. Elle est distincte de la connexion Drive de la 006, qui sert à lire.
- *Base confidentielle* : une base de niveau « confidentiel » (D11).

## Utilisateurs et scénarios

Acteurs : Propriétaire, Admin et Membre de l'organisation (001). L'Invité n'a pas accès à Drive (009) et ne peut pas envoyer.

- **US-1** : En tant que personne qui a obtenu un résultat, je veux l'envoyer dans un Google Doc, afin de le retravailler et de le partager avec mes outils habituels.
- **US-2** : En tant que personne dont le résultat contient des tableaux, je veux les envoyer dans un Google Sheet, afin de trier et calculer.
- **US-3** : En tant que personne prudente, je veux savoir exactement ce qui part et où avant chaque envoi, et que Forge ne puisse toucher à aucun autre de mes fichiers.
- **US-4** : En tant que propriétaire d'une base confidentielle, je veux qu'aucun résultat tiré de ma base ne sorte de Forge.
- **US-5** : En tant qu'administrateur, je veux pouvoir couper l'envoi pour toute l'organisation, et retrouver qui a envoyé quoi, sans que le journal contienne le texte.

## Exigences fonctionnelles

### Envoyer

- **FR-1** : Sous le résultat d'une exécution terminée, Forge DOIT proposer « Envoyer vers Google Docs ». Il DOIT proposer aussi « Envoyer vers Google Sheets » quand le résultat contient au moins un tableau, y compris le tableau de données d'un graphique (027).
- **FR-2** : Chaque envoi DOIT passer par une confirmation qui dit : le type de fichier, son titre, ce qu'il contiendra (nombre de sections et de tableaux, sources incluses ou non), qu'il sera créé dans le Google Drive de la personne et visible d'elle seule tant qu'elle ne le partage pas, et que Forge ne pourra plus le modifier ni le supprimer ensuite. Rien ne part sans un clic sur « Envoyer » dans cette confirmation. Aucun choix « ne plus demander » n'existe (Q1).
- **FR-3** : Le titre proposé DOIT être le nom du workflow suivi de la date. La personne PEUT le changer, dans une limite de 200 caractères. Il ne peut pas être vide.
- **FR-4** : Un envoi DOIT toujours créer un **nouveau** fichier. Forge NE DOIT jamais lire, modifier, remplacer ni supprimer un fichier existant de la personne, ni choisir un dossier, ni partager le fichier (Q2).
- **FR-5** : Une fois le fichier créé, Forge DOIT afficher un lien vers lui, que la personne seule voit. Un même résultat PEUT être envoyé plusieurs fois ; chaque envoi crée un fichier et demande sa propre confirmation.
- **FR-6** : Un double clic, ou deux onglets, NE DOIVENT pas créer deux fichiers pour une seule confirmation. Un seul envoi à la fois par résultat et par personne.

### Contenu envoyé

- **FR-7** : Le fichier DOIT contenir ce que l'écran montre à la personne au moment de l'envoi, avec la même mise en forme quand Google la permet :
  - **Docs** : titres, paragraphes, gras et italique, listes, tableaux ; le code en police à chasse fixe ; une formule sous sa forme écrite ; un graphique sous la forme de son tableau de données ; un schéma sous la forme de son texte source.
  - **Sheets** : un onglet par tableau, dans l'ordre du résultat, avec sa ligne d'en-tête. Les nombres restent des nombres quand le tableau les reconnaît comme tels (026, 027) ; le reste est du texte.
- **FR-8** : Un lien du résultat DOIT être écrit en texte, avec son adresse visible, jamais comme un lien actif : la 025 exige une confirmation avant d'ouvrir un lien venu d'un modèle, et Google ne la demanderait pas (Q3).
- **FR-9** : Les sources DOIVENT être incluses par défaut dans le Doc : les numéros dans le texte et, à la fin, une section « Sources » avec le titre de chaque document cité, sans passage ni lien vers Forge. La confirmation PEUT les retirer, comme le bouton « Copier sans les numéros » (018, FR-21). Un Sheet n'a pas de sources.
- **FR-10** : Aucun HTML, image, script ni formule de tableur venu du résultat NE DOIT passer : son texte est toujours écrit comme du texte. Une cellule qui commence par `=`, `+`, `-` ou `@` est envoyée comme du texte, jamais comme une formule (Q4).
- **FR-11** : Le résultat marqué « incomplet » (018, FR-23 et FR-24) DOIT garder cette mention en tête du fichier. Dans un Doc, « Résultat incomplet » est le premier paragraphe. Dans un Sheet, le premier onglet s'appelle « Tableau 1 (incomplet) », visible sans rien survoler, et sa première cellule porte la note « Résultat incomplet » ; la ligne d'en-tête du tableau reste en première ligne (revue m2).

### Droits et confidentialité

- **FR-12** : L'envoi DOIT relire les droits de la personne au moment de l'envoi, avec les règles de la 018 (FR-26 à FR-29) : l'exécution est toujours la sienne, elle lit toujours chaque base utilisée, et chaque document Drive cité passe encore la vérification en direct de la 006. Si l'un de ces points échoue ou reste incertain, l'envoi est refusé tout entier, avec un message général qui ne nomme ni base ni document.
- **FR-13** : Un résultat dont l'exécution a utilisé une base qui est confidentielle au moment de l'envoi NE DOIT jamais être envoyé. Les boutons restent visibles mais inactifs, avec la raison : « Ce résultat vient d'une base confidentielle : il ne peut pas sortir de Forge » (Q5).
- **FR-14** : Un Propriétaire ou un Admin DOIT pouvoir couper l'envoi vers Google pour toute l'organisation, et le rétablir. L'envoi est permis par défaut (Q6). Coupé, les boutons n'apparaissent plus, et un envoi déjà confirmé mais pas encore parti est refusé.
- **FR-15** : Un Invité NE DOIT voir aucun bouton d'envoi, et toute demande d'envoi de sa part est refusée.
- **FR-16** : Une exécution d'une autre personne ou d'une autre organisation DOIT répondre comme une exécution inexistante, y compris pour un administrateur.

### Autorisation d'envoi

- **FR-17** : Au premier envoi, Forge DOIT demander à Google une autorisation limitée aux fichiers que Forge crée lui-même. Elle ne donne accès à aucun autre fichier de la personne (Q2). L'écran le dit avant d'ouvrir la page de Google.
- **FR-18** : L'autorisation DOIT venir du compte Google avec lequel la personne se connecte à Forge. Un autre compte est refusé, comme pour la 006.
- **FR-19** : L'autorisation d'envoi et la connexion Drive de la 006 DOIVENT rester indépendantes : avoir l'une ne donne pas l'autre, et retirer l'une ne retire pas l'autre (Q7).
- **FR-20** : La personne DOIT pouvoir retirer son autorisation d'envoi dans Forge. Forge la retire alors aussi chez Google. Pour le reste (compte supprimé, autorisation retirée chez Google), elle suit les règles de la connexion Drive de la 006. Les fichiers déjà créés restent dans son Drive.
- **FR-21** : L'autorisation appartient à la personne, comme la connexion Drive de la 006. Dans chaque organisation, l'envoi reste soumis à son rôle (FR-15) et au réglage de l'organisation (FR-14).
- **FR-22** : Si Google refuse l'autorisation (retirée chez Google, expirée), Forge DOIT le dire et proposer de la redonner, sans perdre le titre choisi.

### Pannes

- **FR-23** : Si Google refuse ou ne répond pas, Forge DOIT dire que l'envoi n'a pas abouti et laisser la personne réessayer. Forge NE DOIT jamais réessayer seul (Q8).
- **FR-24** : Quand Forge ne sait pas si le fichier a été créé (coupure après l'envoi de la demande), le message DOIT le dire : « Le fichier a peut-être été créé : vérifiez votre Google Drive avant de réessayer. »

### Journaux

- **FR-25** : Le journal d'usage DOIT recevoir chaque envoi et chaque refus : personne, workflow, type de fichier (Docs ou Sheets), issue, nombre de sections, de tableaux et de sources, avec ou sans sources. Le journal d'audit DOIT recevoir le changement du réglage d'organisation. Comme la connexion Drive de la 006, l'autorisation d'envoi d'une personne n'apparaît dans aucune vue de l'organisation, journal compris : seuls ses envois y figurent.
- **FR-26** : Aucun journal, message d'erreur ni enregistrement NE DOIT contenir le titre, le contenu, l'identifiant ni le lien du fichier, un nom de document, ni un jeton. Les jetons de l'autorisation sont conservés chiffrés, comme ceux de la 006.

## Comportement de l'agent

Aucun agent ni modèle d'IA n'intervient : l'envoi est fait par Forge, sans appel payant.

## Critères d'acceptation

Les tests utilisent un faux Google. Personnes et organisations fictives : Carole (Membre d'Acme), Dave (Invité d'Acme), Alice (Admin d'Acme), Globex (autre organisation).

### Envoyer

- **AC-1** (US-1, FR-1, FR-2, FR-3, FR-5) : **Étant donné** une exécution terminée de Carole dont le résultat a des titres, une liste et un tableau, **quand** elle choisit Google Docs et confirme avec le titre proposé, **alors** un seul Doc est créé avec ce titre et ce contenu, et un lien vers lui s'affiche. **Quand** elle ferme la confirmation sans envoyer, **alors** aucun appel à Google n'a lieu.
- **AC-2** (US-2, FR-1, FR-7) : **Étant donné** un résultat avec deux tableaux, dont l'un vient d'un graphique, **quand** Carole l'envoie vers Sheets, **alors** le fichier a deux onglets, dans l'ordre, avec leurs en-têtes, et les nombres reconnus sont des nombres. **Étant donné** un résultat sans tableau, **alors** le bouton Sheets n'existe pas et une demande Sheets est refusée.
- **AC-3** (FR-4, FR-17) : **Étant donné** chaque envoi des tests, **alors** le faux Google n'a reçu que des créations de fichiers : aucune lecture, modification, suppression, partage ni choix de dossier. L'autorisation demandée est limitée aux fichiers créés par Forge.
- **AC-4** (FR-6) : **Étant donné** deux demandes d'envoi simultanées pour une même confirmation, **alors** un seul fichier est créé.
- **AC-5** (FR-7, FR-8, FR-10, FR-11) : **Étant donné** un résultat « incomplet » qui contient un lien, du code, une formule, un schéma et une cellule `=HYPERLINK("…")`, **quand** il est envoyé, **alors** la mention « incomplet » est en tête, le lien est du texte avec son adresse, le code est en chasse fixe, la formule et le schéma sont leur texte, la cellule est du texte, et rien n'est du HTML ni une image.
- **AC-6** (FR-9) : **Étant donné** un résultat avec trois sources, **quand** il est envoyé vers Docs, **alors** les numéros et la section « Sources » avec les trois titres y figurent. **Quand** la confirmation retire les sources, **alors** ni numéro ni section n'y figurent.

### Droits et confidentialité

- **AC-7** (FR-12) : **Étant donné** une exécution de Carole, **quand** elle a perdu l'accès à une base utilisée, ou qu'un document Drive cité ne passe plus la vérification en direct, ou que cette vérification échoue, **alors** l'envoi est refusé avec le même message général, sans appel de création à Google, et le message ne nomme ni base ni document.
- **AC-8** (US-4, FR-13) : **Étant donné** une exécution dont une base est confidentielle au moment de l'envoi, y compris devenue confidentielle après le lancement, **alors** les boutons sont inactifs avec la raison, et une demande d'envoi directe est refusée sans appel à Google.
- **AC-9** (US-5, FR-14) : **Étant donné** Alice qui coupe l'envoi pour Acme, **alors** Carole ne voit plus les boutons et sa demande est refusée ; Globex n'est pas touchée. **Étant donné** Carole, Membre, **quand** elle tente de changer ce réglage, **alors** c'est refusé. Le réglage par défaut permet l'envoi.
- **AC-10** (FR-15, FR-16) : **Étant donné** Dave, Invité, **alors** il ne voit aucun bouton et sa demande est refusée. **Étant donné** Alice, Admin, ou une personne de Globex, **quand** elle demande l'envoi de l'exécution de Carole, **alors** la réponse est celle d'une exécution inexistante.

### Autorisation

- **AC-11** (FR-17, FR-18, FR-22) : **Étant donné** Carole sans autorisation d'envoi, **quand** elle confirme un envoi, **alors** Forge l'invite à autoriser, puis l'envoi reprend avec le titre choisi. **Étant donné** un autre compte Google, ou une autorisation qui ne couvre pas la création de fichiers, **alors** elle est refusée et retirée chez Google. **Étant donné** une autorisation retirée chez Google, **alors** Forge propose de la redonner.
- **AC-12** (FR-19, FR-20, FR-21) : **Étant donné** Carole avec une connexion Drive et une autorisation d'envoi, **quand** elle retire l'une, **alors** l'autre reste. **Quand** elle retire l'autorisation d'envoi, **alors** elle est retirée chez Google. **Étant donné** Carole, aussi Membre de Globex où l'envoi est coupé, **alors** son autorisation ne lui permet pas d'envoyer depuis Globex.

### Pannes et journaux

- **AC-13** (FR-23, FR-24) : **Étant donné** Google qui refuse, **alors** le message invite à réessayer et un seul appel a eu lieu. **Étant donné** une coupure après l'envoi de la demande, **alors** le message dit que le fichier a peut-être été créé.
- **AC-14** (FR-25, FR-26) : **Étant donné** un titre, un contenu et des noms de documents reconnaissables, **pour chaque** issue (créé, refusé, panne), **alors** l'entrée attendue est au journal, et ni ces textes, ni l'identifiant ou le lien du fichier, ni un jeton n'apparaissent dans un journal, une erreur ou la base de données (jetons chiffrés). L'entrée d'Acme n'est pas visible depuis Globex.
- **AC-15** (FR-2) : **Étant donné** un clavier seul ou un écran de téléphone, **quand** une personne ouvre la confirmation, change le titre, envoie et ouvre le lien, **alors** tout est possible, et la fin ou l'échec de l'envoi sont annoncés au lecteur d'écran.

### Vrai Google

- **AC-16** (live) : **Étant donné** un compte Google de test et un résultat fictif, **quand** il est envoyé une fois vers Docs et une fois vers Sheets, **alors** les deux fichiers s'ouvrent dans Google avec le contenu attendu. **Ce test demande l'accord de l'utilisateur pour ce lancement, et un compte de test** : il ne conditionne pas la clôture de la spec (Q9).

## Exigences non fonctionnelles

- **Sécurité** : les principes X, XI et XII de la constitution s'appliquent. La permission Google demandée est la plus étroite qui permette de créer un fichier.
- **Coût** : aucun appel à un modèle. Un envoi fait quelques appels à Google, gratuits dans les limites d'usage habituelles.
- **Durée** : l'envoi d'un résultat de taille maximale (018) se termine en moins de 20 secondes, ou s'arrête avec le message de panne.
- **Simplicité** : aucun mot technique à l'écran (« jeton », « API », « OAuth » sont interdits).
- **Compatibilité** : les boutons de copie de la 018, la connexion Drive de la 006 et l'affichage du résultat ne changent pas.

## Hors périmètre

- Envoyer une réponse de la Discussion ou de l'Agent Analyste : ces réponses ne sont pas conservées avant la spec 014 (historique).
- Un sixième bloc « Envoyer » dans un workflow : l'envoi resterait sans personne pour l'accepter (ADR-0013).
- Google Slides, Microsoft Word ou Excel, un fichier à télécharger.
- Modifier ou compléter un fichier existant, choisir un dossier, partager le fichier.
- Envoyer par courriel (spec 023 en lecture seule ; l'envoi de courriels n'est pas prévu).
- Garder une liste des fichiers envoyés dans Forge.

## Hypothèses

- **H1** : le résultat n'est pas conservé par Forge une fois l'exécution finie (018, FR-34 et H9). L'envoi part donc du résultat que l'écran a reçu. Forge DOIT pouvoir reconnaître que ce résultat est bien celui de cette exécution, envoyé à cette personne, sans en conserver le texte : un résultat modifié ou venu d'ailleurs est refusé.
- **H2** : Google permet de créer un Doc ou un Sheet avec une autorisation limitée aux fichiers créés par l'application, sans vérification lourde de l'application par Google.
- **H3** : les tableaux du résultat sont écrits en Markdown dans son texte (025, 026), et les graphiques sont des blocs typés (027). Forge sait relire les uns et les autres sans modèle d'IA.

## Décisions prises par l'agent (2026-12-26)

L'utilisateur a accepté d'avance les recommandations de l'agent, le 2026-12-26 : « accepte toutes tes recommandations, ne jamais stopper pour que je valide ». Aucune question ne reste ouverte. Chaque décision peut être revue plus tard.

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Une confirmation à chaque envoi, sans « ne plus demander » | D13 exige l'accord à chaque envoi ; une case à cocher deviendrait un réflexe | Confirmer une fois par personne, ou un réglage par workflow |
| Q2 | Toujours un nouveau fichier, avec une permission Google limitée aux fichiers créés par Forge | Forge ne peut alors abîmer ni lire aucun autre fichier, et cette permission est la moins sensible pour Google | Compléter un fichier existant (permission sur tout le Drive) |
| Q3 | Les liens en texte, avec leur adresse | Google ouvrirait un lien venu d'un modèle sans la confirmation de la 025 | Liens actifs |
| Q4 | Aucune formule de tableur, même venue du résultat | Une formule venue d'un document piégé pourrait appeler une adresse externe à l'ouverture | Garder les formules |
| Q5 | Jamais d'envoi d'un résultat tiré d'une base confidentielle | Le fichier sortirait chez Google, hors des règles de modèle de D11 | Un accord renforcé, ou un réglage par base |
| Q6 | Un réglage d'organisation, envoi permis par défaut | L'administrateur garde la main sur la sortie des données, sans gêner les autres organisations | Interdit par défaut, ou aucun réglage |
| Q7 | Une autorisation d'envoi séparée de la connexion Drive | Celle de la 006 est en lecture seule et sert à la recherche ; les mélanger élargirait l'une ou l'autre | Élargir la connexion Drive |
| Q8 | Aucun nouvel essai automatique | Un essai après une coupure pourrait créer deux fichiers | Un nouvel essai automatique |
| Q9 | L'essai avec le vrai Google ne conditionne pas la clôture | Il demande un compte de test et un accord de l'utilisateur ; le faux Google prouve le reste | Bloquer la clôture jusqu'à cet essai |
