---
id: "036"
title: Rapports Word et présentations PowerPoint
status: in-progress  # draft → planned → ready → in-progress → review → done
created: 2026-12-29
owner: utilisateur
---

# Spec 036 — Rapports Word et présentations PowerPoint

> **Lecture.** « Qn » renvoie aux décisions en fin de document.
>
> **Cadre** :
> - l'[ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md) (proposé) : deux capacités du registre, indépendantes de l'issue de la 034 ;
> - la spec [022](../022-envoyer-vers-google/spec.md) : ce qu'un document sorti de Forge contient (FR-7 à FR-11) ;
> - la spec [035](../035-calculs-exacts-et-excel/spec.md) : téléchargement, conservation et volume d'un fichier produit (FR-15 et FR-16).

## Contexte et objectif

Forge rend un bon texte, mais une réunion demande un rapport Word ou une présentation. Aujourd'hui, il faut copier, puis tout remettre en forme. La 022 crée un Google Doc ; elle ne sert pas à ceux qui travaillent avec Word, et ne fait pas de présentation.

**Vocabulaire**
- *Résultat* : une réponse vérifiée de Forge (Analyste, workflow, Mission).
- *Fichier* : le Word ou le PowerPoint fait à partir du résultat.

## Utilisateurs et scénarios

- **US-1** : En tant que Membre, je veux télécharger un résultat en Word, déjà mis en forme.
- **US-2** : En tant que Membre, je veux une présentation claire à partir d'une demande, sans diapositive surchargée.
- **US-3** : En tant que lecteur du fichier, je veux savoir sur quels documents il s'appuie.

## Exigences fonctionnelles

### Word

- **FR-1** : Sous un résultat terminé de l'Analyste, d'un workflow ou d'une Mission, Forge DOIT proposer « Télécharger en Word », sans appel à un modèle et sans coût (Q1).
- **FR-2** : Le fichier DOIT contenir tout ce que l'écran montre : titres en vrais styles Word, paragraphes, gras et italique, listes, tableaux avec ligne d'en-tête répétée, code, formules sous leur forme écrite. Un graphique devient un dessin net, suivi de son tableau de données (Q5).
- **FR-3** : Il DOIT se terminer par une section « Sources » : numéros et titres des documents, sans passage ni lien vers Forge. La personne peut les retirer avant le téléchargement.

### PowerPoint

- **FR-4** : Quand la demande veut une présentation, le plan de la Mission le dit, la tâche Rédiger écrit son texte sous forme de diapositives, et Forge DOIT proposer « Télécharger en PowerPoint » sous le résultat (Q6). Une diapositive a un titre, puis soit de 1 à 6 points courts, soit un tableau, soit un graphique suivi de son tableau (Q2).
- **FR-5** : La mise en place DOIT être faite par des règles, sans modèle. Rien ne déborde et rien n'est coupé en silence : un contenu trop long passe sur une diapositive de plus, avec le même titre et « (suite) ».
- **FR-6** : Une présentation DOIT avoir de 3 à 25 diapositives : une de titre, le contenu, une de sources, toujours là. Au-delà, Forge le dit et propose de réduire la demande.
- **FR-7** : Chaque diapositive DOIT porter les numéros de ses sources. Un nombre d'un graphique suit les règles de la 027 et de la 035.

### Communs

- **FR-8** : Le style DOIT être sobre et lisible : une police courante, des contrastes suffisants, aucun effet, aucune animation, aucune mention « généré par » (Q3). Texte français, anglais et arabe s'affichent dans leur sens.
- **FR-9** : Un fichier NE DOIT contenir ni macro, ni objet incorporé, ni image distante, ni lien actif, ni texte caché. Une adresse est écrite en texte. Ses propriétés ne portent ni la demande, ni un identifiant, ni une adresse électronique.
- **FR-10** : Avant de le proposer, Forge DOIT rouvrir le fichier et vérifier que chaque partie du résultat y est, une fois, dans l'ordre. Sinon, il n'est pas proposé et le texte reste disponible.
- **FR-11** : Un résultat « incomplet » DOIT le dire en tête du document ou sur la première diapositive.
- **FR-12** : La personne DOIT pouvoir changer le titre avant de télécharger, dans une limite de 200 caractères. Le nom du fichier en est tiré, sans caractère dangereux.

### Droits et journaux

- **FR-13** : Téléchargement, relecture des droits, conservation, volume et taille suivent la 035 (FR-16). Pour un résultat d'un workflow, qui ne se rouvre pas, le fichier est fait à la demande et n'est pas gardé (018, FR-34).
- **FR-14** : Un résultat venu d'une base confidentielle PEUT être téléchargé par son auteur, comme il peut déjà le copier, après une ligne qui rappelle ce niveau (Q4). Le fichier porte la mention « Confidentiel » sur chaque page.
- **FR-15** : Un Propriétaire ou un Admin DOIT pouvoir couper les téléchargements de fichiers faits d'un résultat (Word, PowerPoint et l'Excel de la 035) pour l'organisation. Ils sont permis par défaut. Les Invités ne les ont pas.
- **FR-16** : Le journal d'usage dit le genre de fichier, l'issue, le nombre de sections ou de diapositives. Aucun journal NE DOIT contenir un titre, un nom de fichier ou un contenu.
- **FR-17** : Choisir, renommer, télécharger DOIVENT être possibles au clavier. Le fichier lui-même est accessible : styles de titre, ordre de lecture, texte de remplacement des graphiques.

## Comportement de l'agent

Créer un fichier n'appelle aucun modèle. Pour une présentation, seule la tâche Rédiger en appelle un, avec une consigne de forme écrite par Forge.

| Situation | Entrée | Comportement attendu |
|---|---|---|
| Nominal | « Fais une présentation de 10 diapositives sur nos contrats » | Plan, accord, 10 à 12 diapositives, sources à la fin |
| Trop long | Un tableau de 40 lignes | Réparti sur plusieurs diapositives |
| Rapport | Résultat de l'Analyste, « Télécharger en Word » | Fichier immédiat, gratuit |
| Texte piégé | Le résultat contient `<script>` ou une image distante | Écrit en texte ou retiré, jamais actif |

## Critères d'acceptation

- **AC-1** (US-1, FR-1, FR-2, FR-3) : **Étant donné** un résultat avec chaque genre de contenu, **quand** Carole le télécharge en Word, **alors** le fichier rouvert contient tout, avec de vrais styles, et aucun modèle n'a été appelé. Sans sources si elle les retire.
- **AC-2** (US-2, FR-4, FR-5, FR-6) : **Étant donné** des textes courts, longs et un tableau de 40 lignes, **alors** aucune diapositive ne déborde, aucun mot n'est perdu, et 26 diapositives sont refusées avec une explication.
- **AC-3** (US-3, FR-7) : Chaque diapositive porte ses sources ; un nombre non retrouvé n'est pas dessiné.
- **AC-4** (FR-8) : Le même contenu en français, en anglais et en arabe s'affiche dans le bon sens, sans caractère remplacé.
- **AC-5** (FR-9, constitution XII) : **Pour chaque** contenu piégé (macro, objet, image distante, lien, texte caché), le fichier ne contient rien d'actif et ses propriétés ne révèlent rien.
- **AC-6** (FR-10, FR-11, FR-12) : Un fichier auquel il manque une partie n'est pas proposé. « Incomplet » est visible en tête. Un titre plein de caractères interdits donne un nom de fichier sûr.
- **AC-7** (FR-13, FR-14, constitution X et XI) : Personne d'autre que Carole n'obtient son fichier. Un droit perdu le refuse. Un résultat confidentiel porte sa mention sur chaque page.
- **AC-8** (FR-15) : Coupé par Bob, le téléchargement disparaît et toute demande est refusée. Dave ne l'a jamais.
- **AC-9** (FR-16) : Aucun témoin de titre ou de contenu n'apparaît dans un journal.
- **AC-10** (FR-17) : Parcours au clavier possible ; le fichier a ses styles de titre et ses textes de remplacement.

## Exigences non fonctionnelles

- **Rapidité** : un fichier de 30 pages ou de 25 diapositives en moins de 10 secondes.
- **Compatibilité** : s'ouvre dans Word, PowerPoint, LibreOffice et Google. À vérifier à la main une fois, avant la clôture.
- **Taille** : 26 tâches au plus.
- **Dépendances** : aucune nouvelle attendue ; à confirmer au plan.

## Hors périmètre

- Le modèle de document de l'organisation (logo, couleurs) : une suite naturelle.
- Images créées par un modèle, animations, notes de l'orateur.
- Modifier un Word ou un PowerPoint existant.
- PDF : Word et PowerPoint l'exportent déjà.
- Google Slides.

## Décisions prises par l'agent (2026-12-29)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Le Word sert tous les résultats, pas seulement les Missions | Utile tout de suite, même si les Missions sont abandonnées | Le réserver aux Missions |
| Q2 | Le modèle écrit le texte, le code place | Aucun débordement, toujours vérifiable | Un modèle qui dessine les diapositives |
| Q3 | Un seul style sobre | Simple et lisible ; le modèle de l'organisation viendra ensuite | Plusieurs thèmes |
| Q4 | Un résultat confidentiel se télécharge | Son auteur peut déjà le copier ; l'interdire ne protégerait rien. L'envoi vers Google, lui, reste interdit (022, FR-13) | Interdire |
| Q5 (2026-12-30) | Barres en formes simples et courbe en image, tous les mots en vrai texte | Aucune police à livrer, l'arabe s'écrit bien, et un lecteur d'écran lit les valeurs. Un graphique natif d'Office contient un classeur incorporé, que FR-9 interdit | Une image entière ; un graphique natif |
| Q6 (2026-12-30) | Un bouton sous le résultat, pas une tâche du plan | Comme l'Excel de la 035 : gratuit, refait à la demande, rien à conserver ni à effacer | Une tâche « Créer une présentation » et un fichier gardé |
