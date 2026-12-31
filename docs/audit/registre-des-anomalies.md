# Registre des anomalies de l'interface

État au 2026-12-31, spec 050. Mesures faites dans un vrai navigateur (Chromium sans fenêtre), sur une base jetable, avec des données fictives et un **faux modèle**. « Avant » est la version de `main` (`a8d0315`), « après » la branche `feat/050-accueil-et-menu`.

**Priorité** : P1 empêche d'aboutir ; P2 fait hésiter ou perdre du temps ; P3 gêne.
`F` = `frontend/src/`, `C` = `frontend/src/features/chat/`, `B` = `backend/tests/`.

## 1. Observé et corrigé

| N° | Écran, rôle, appareil | Reproduire | Observé (preuve) | Impact | Cause | Correction | Priorité | Test ou preuve |
|---|---|---|---|---|---|---|---|---|
| A1 | Discussion, tous, tous | Joindre un tableau, demander un total | « 1 fichier joint n'est pas encore prêt » ([image](question-sur-un-fichier.webp)) ; aucun calcul possible sur un fichier joint, même indexé | La demande la plus simple n'aboutit pas | Tout fichier passait par l'indexation ; le calcul n'existait que dans une Mission | Lecture immédiate (047), calcul (048) | P1 | `B/api/test_immediate_attachments.py`, `test_attachment_calculations.py` |
| A2 | Agents, membre, téléphone | Créer un agent pour ses ventes | Trois étapes, une base de connaissances exigée, instructions à rédiger ([image](creer-un-assistant.webp)) | Impossible sans base ; décourageant pour une débutante | Formulaire pensé pour un expert | Création en discutant (049) | P1 | `C/AssistantGuide.test.tsx`, `B/api/test_agent_guides.py` |
| A3 | Accueil, tous, tous | Ouvrir Forge | Un champ vide et « + » ([ordinateur](accueil-ordinateur.webp), [téléphone](accueil-telephone.webp)) | Rien n'indique ce que Forge sait faire | Aucune proposition | Deux gestes, un exemple dans le champ | P2 | `C/HomeChoices.test.tsx` |
| A4 | Champ de message, tous, téléphone | Chercher comment joindre | « + » sans nom ; « Joindre ce fichier » à confirmer après le niveau | Un geste de plus, un bouton à deviner | Bouton groupé | « Joindre » et « Outils » nommés ; le fichier part dès le niveau choisi | P2 | `C/Composer.test.tsx`, `C/Attachments.test.tsx` |
| A5 | Menu, membre, tous | Ouvrir le menu | Sept entrées, jusqu'à douze pour un administrateur, en jargon (« Chat », « Bases de connaissances ») | Choix difficile | Une entrée par fonction | Quatre entrées et « Réglages » | P2 | `F/App.test.tsx` |
| A6 | Tous | Lire l'interface | « agent » et « assistant » pour la même chose | Deux mots pour une idée | Vocabulaire du code | « assistant » partout | P2 | `F/styles.test.ts` |
| A7 | Discussion, tous | Taper, aller à « Historique », revenir | Le texte non envoyé était perdu hors du changement d'agent | Travail perdu | Mémoire liée à l'écran | Texte gardé dans la mémoire de la page | P1 | `F/App.test.tsx` |
| A8 | Discussion, tous | Poser une question | « 1,26 $ au plus » en tête de chaque réponse | Inquiète pour un coût qui est un maximum | Coût affiché partout de la même façon | Dans « Détails » ; reste visible pour une analyse et une mission | P2 | `F/lib/choice.test.ts` |
| A9 | Discussion, tous, téléphone | Joindre un fichier hors ligne | Seulement « Retirer » | Il faut choisir de nouveau le fichier et son niveau | Tout refus traité comme définitif | « Réessayer » quand le fichier n'est pas en cause | P2 | `C/Attachments.test.tsx` ; rejoué hors ligne puis en ligne |
| A10 | Discussion, tous | Demander « ce que j'ai vendu » sans fichier | « Question sur documents : choisissez les bases à lire » | Mots inconnus, et la bonne action n'est pas dite | Phrase écrite avant les fichiers joints | « Joignez un fichier ou choisissez une base, puis envoyez. » | P1 | `C/ForgeConversation.test.tsx` |
| A11 | Discussion, tous, téléphone | Ouvrir le clavier | « Envoyer » caché | Envoi impossible sans fermer le clavier | La page ne se réduisait pas | La page suit le clavier | P1 | Vérifié en réduisant la hauteur ; à confirmer sur un vrai téléphone |
| A12 | Plusieurs, tous, tactile | Toucher « En savoir plus », « Détails », une case | Cibles de 18 à 36 px | Appuis manqués | Tailles pensées pour la souris | 44 px au doigt | P3 | Balayage |
| A13 | Création d'un assistant, tous, tous | Finir une question | « Continuer » et « Continuer plus tard » côte à côte ; l'essai automatique lui-même s'est trompé | Quitter en croyant avancer | Même premier mot | « Finir plus tard » | P2 | `C/AssistantGuide.test.tsx` |
| A14 | Calcul, tous | Ouvrir le détail d'un calcul | « payé » quand le fichier dit « Payé » | Doute sur ce qui a été compté | Valeur normalisée affichée | Valeur telle qu'écrite | P3 | `B/calculation/` |
| A15 | Accueil, invité sans assistant, tous | Se connecter en invité | L'écran s'appelait encore « Chat » | Un nom qui n'est plus dans le menu | Titre oublié au changement du menu | « Nouvelle discussion » | P3 | `F/styles.test.ts` ; balayage en invité |
| A16 | Écrans de gestion, administrateur, tous | Voir la [spec 046](../../specs/046-ecrans-plus-simples/spec.md) | Constats C1 à C14, avec leurs écrans | Voir la spec | Voir la spec | Spec 046 | P2 | [revue de la 046](../../specs/046-ecrans-plus-simples/review.md) |

## 2. Observé et accepté

| N° | Observé | Pourquoi |
|---|---|---|
| B1 | Session expirée : le texte tapé est perdu à la reconnexion | Il n'est jamais écrit dans le navigateur (règle de sécurité) |
| B2 | Modèles : cases de 24 px au doigt | Tableau dense, réservé à l'administrateur, sans chevauchement |
| B3 | Journal : « détails » fait 40 px de haut | Réservé à l'administrateur |
| B4 | Aucun bouton de dictée dans la plupart des navigateurs | Chrome demande de télécharger le français ; Edge ne sait pas le faire sur l'appareil. Forge n'envoie pas la voix à un tiers. Le micro du clavier du téléphone marche |

## 3. Signalé par l'utilisateur

| N° | Signalé | État |
|---|---|---|
| S1 | « beaucoup à faire sur l'interface » | Specs 046 à 050 |
| S2 | Les phrases d'aide partout gênent | Retirées ; aucune nouvelle |
| S3 | Le compte de développement avait une base de données en retard sur le code | Constaté : la version 0039 au lieu de 0040. Relancer `.\scripts\dev.ps1` après la fusion |

## 4. Hypothèses, non vérifiées

| N° | Hypothèse | Pour la vérifier |
|---|---|---|
| H1 | Un vrai modèle comprend « cette semaine » et le dit quand le fichier n'a pas de date. Le faux modèle ne filtre pas la semaine | Essai avec un vrai modèle : accord de l'utilisateur |
| H2 | Une débutante comprend les deux gestes de l'accueil sans aide | Essai avec de vraies personnes |
| H3 | Le clavier d'un vrai iPhone laisse « Envoyer » visible | Téléphone réel ; le réglage utilisé est propre à Chrome et Firefox |
| H4 | Un lecteur d'écran lit bien le parcours entier | Noms et focus testés ; aucun essai avec NVDA ou VoiceOver |

## 5. Ce qui a été parcouru

| Vérifié | Comment |
|---|---|
| Largeurs 360, 390, 768, 1 280, 1 440 px, et 640 × 400 (équivalent de 200 %) | tous les écrans du rôle (5 à 14), thèmes clair et sombre répartis, comptes propriétaire, administrateur, membre et invité : aucun débordement, aucun élément coupé, contrastes conformes, un seul titre principal |
| États | Vide, chargement, erreur, refus, hors ligne, session expirée, réponse arrêtée, texte très long, serveur éteint au départ |
| Clavier | Création d'un assistant entière avec Tab et Entrée |

**Non parcouru** : la connexion Google réelle, Google Drive, Gmail et Agenda réels, le copilote dans un vrai Chrome (un compte ou un accord est nécessaire) ; un téléphone réel ; Safari.

## 6. Deux compositions de l'accueil

| | A : gestes et champ ensemble, au centre (gardée) | B : champ en bas de l'écran |
|---|---|---|
| Premier geste, ordinateur et téléphone | 432 px et 331 px du haut | Identique |
| Du geste au champ, ordinateur | 78 px | 350 px |
| Clavier ouvert, téléphone | Identique | Identique |

A est gardée : l'œil et la souris restent au même endroit, et le téléphone n'y perd rien.

## 7. Avant et après

Même personne, même fichier, téléphone de 360 px.

| Parcours | Avant | Après |
|---|---|---|
| « Je veux savoir ce que j'ai vendu cette semaine », avec son fichier | 6 gestes, **aucun total** | 5 gestes, total et lignes comptées |
| Garder ce travail en assistant | Impossible depuis la réponse | « Fais-en un assistant », puis « Créer » |
| Créer un assistant | 8 gestes, 92 caractères tapés, 4 écrans, une base exigée | 6 gestes, rien à taper, 1 écran, aucune base |
| Commencer, depuis l'accueil | Ouvrir le menu, puis « Agents » | 1 geste |

Un geste est un appui ou un choix de fichier.

**Délais** : le parcours du fichier prend 2,9 s de bout en bout après, dont environ 1 s d'attentes de l'essai. C'est le délai de Forge **sans** celui d'un vrai modèle, qui s'y ajoute. Avant, le worker d'indexation n'était pas lancé pendant la mesure : le délai d'indexation n'est donc pas chiffré. Même indexé, le fichier n'aurait pas pu être additionné.

![Accueil sur ordinateur, avant et après](accueil-ordinateur.webp)

![Accueil sur téléphone, avant et après](accueil-telephone.webp)

![Question sur un fichier, avant et après](question-sur-un-fichier.webp)

![Créer un assistant, avant et après](creer-un-assistant.webp)
