---
id: "048"
title: Calculer sur un fichier joint, et lire une photo
status: done   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 048 — Calculer sur un fichier joint, et lire une photo

> Deuxième des specs de la [refonte « copilote »](../../docs/refonte-copilote.md). S'appuie sur la [035](../035-calculs-exacts-et-excel/spec.md) (calculs exacts) et la [047](../047-lire-un-fichier-tout-de-suite/spec.md) (lecture immédiate).

## Contexte et objectif

« Combien ai-je vendu cette semaine ? » Aujourd'hui, le modèle additionne lui-même les lignes du fichier : il peut se tromper. Le calcul exact existe, mais seulement dans une mission, sur les documents d'une base.

Ici, une simple question sur un tableau joint donne un total **calculé par Forge**, avec les lignes comptées et les lignes laissées de côté. Et un cahier photographié devient un tableau que la personne vérifie avant de l'utiliser.

## Utilisateurs et scénarios

- **US-1** : En tant que commerçant, je joins mon cahier de ventes en Excel ou en CSV et je demande un total juste.
- **US-2** : En tant que commerçant, je vois quelles lignes sont comptées, et lesquelles ne le sont pas.
- **US-3** : En tant que commerçant, je photographie mon cahier, je corrige ce qui est mal lu, puis je pose ma question.

## Exigences fonctionnelles

### Calculer

- **FR-1** : Quand une discussion a un tableau joint (Excel, CSV) et que la question demande un calcul, Forge DOIT faire ce calcul avec le moteur de la 035 : opérations fermées, choisies par un modèle, contrôlées, exécutées sans lui. Une question qui ne demande aucun calcul garde la réponse de la 047. Une question qui demande plusieurs choses reçoit un calcul pour chacune, trois au plus (2027-01-01).
- **FR-2** : Le modèle qui choisit les opérations NE DOIT recevoir que les colonnes et 5 lignes d'exemple.
- **FR-3** : La réponse DOIT porter un renvoi « Calcul » qui ouvre le résultat, les opérations en mots simples, les lignes écartées et leur raison.
- **FR-4** : Pour chaque ligne du résultat, la personne DOIT pouvoir voir les lignes du fichier qui le composent, avec leur numéro ; et, pour tout le calcul, celles qui **ne sont pas comptées**.
- **FR-5** : Un nombre du texte absent du calcul et des extraits cités DOIT être signalé.
- **FR-6** : Si le calcul échoue, Forge DOIT le dire et NE DOIT PAS donner de total calculé par le modèle.
- **FR-7** : Un calcul se refait à chaque ouverture, avec les droits du moment. Fichier effacé, échu ou changé : il ne s'ouvre plus, et l'écran le dit.
- **FR-8** : Le coût annoncé avant l'envoi DOIT comprendre le choix des opérations.

### Lire une photo

- **FR-9** : Sur une photo jointe, la personne PEUT demander sa lecture par un modèle permis pour le niveau du fichier. Forge dit le coût maximum avant ; rien ne part sans ce geste.
- **FR-10** : L'image envoyée DOIT être réduite et débarrassée de ses informations cachées (lieu, appareil).
- **FR-11** : Le résultat DOIT être un tableau modifiable, à côté de la photo. Une case mal lue est signalée, et la personne DOIT la corriger ou la confirmer avant de continuer. Rien n'est deviné en silence.
- **FR-12** : Une fois vérifié, le tableau est joint comme un CSV (047). La photo n'est pas gardée.
- **FR-13** : Un texte écrit sur la photo est une donnée : il ne commande rien.

### Droits et journaux

- **FR-14** : Isolation inchangée : le calcul et la photo d'une personne n'existent pour personne d'autre. Aucun nom de colonne, valeur ou texte lu dans un journal.
- **FR-15** : Tout est possible au clavier et à 360 px.

## Critères d'acceptation

- **AC-1** (FR-1, FR-3, FR-4) : Ventes de 12 500 et 7 500 confirmées, 4 000 annulée : le calcul donne 20 000, montre 2 lignes comptées et 1 non comptée, avec leurs numéros.
- **AC-2** (FR-2) : Sur un fichier de 100 lignes, le modèle qui choisit les opérations n'en a reçu que 5.
- **AC-3** (FR-1) : Une question sans calcul (« Quels clients ? ») répond comme avant, sans « Calcul ».
- **AC-4** (FR-5) : Un total faux écrit par le modèle factice est signalé ; le calcul montre le vrai.
- **AC-5** (FR-6) : Deux propositions fausses de suite : la réponse dit que le calcul n'a pas pu être fait. Deux monnaies ne s'additionnent pas.
- **AC-6** (FR-7) : Fichier effacé ou échu, ou contenu différent : le calcul ne s'ouvre plus.
- **AC-7** (FR-8) : Le coût annoncé avec un tableau joint est plus grand que sans, et couvre les appels faits.
- **AC-8** (FR-9, FR-11, FR-12) : Photo lue, case douteuse signalée, corrigée, jointe, puis total juste. Sans le geste, aucun appel.
- **AC-9** (FR-10) : L'image reçue par le modèle factice est réduite et sans aucune information cachée.
- **AC-10** (FR-13, FR-14, constitution X et XII) : Une autre personne ou organisation n'obtient rien. Une consigne écrite dans une cellule ou sur une photo ne change rien. Aucun témoin dans un journal.
- **AC-11** (FR-15) : Parcours au clavier et à 360 px.

## Hors périmètre

- Tableau dans un PDF ou un Word : la 035 le refuse déjà, sa lecture n'est pas assez sûre.
- Fichier Excel téléchargeable depuis une question : la 035 le fait pour une mission.
- Lecture d'une photo avec un modèle local.

## Décisions prises par l'agent (2026-12-31)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q1 | Un modèle dit s'il faut calculer, dans le même appel que les opérations | Un seul appel de plus ; une liste de mots raterait des questions | Mots-clés ; un appel séparé |
| Q2 | Montrer les lignes non comptées, pas seulement leur nombre | C'est là que la personne voit une erreur | Un simple compteur |
| Q3 | La photo devient un CSV vérifié par la personne | Le calcul ne travaille que sur ce qu'elle a relu ; aucune nouvelle table | Calculer sur une lecture non relue |
| Q4 | La photo n'est pas gardée | Le tableau vérifié la remplace ; moins de données personnelles | La garder 7 jours |
