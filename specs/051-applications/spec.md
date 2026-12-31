---
id: "051"
title: Applications, et les données publiques de data.gouv.fr
status: ready   # draft → planned → ready → in-progress → review → done
created: 2026-12-31
owner: utilisateur
---

# Spec 051 — Applications, et les données publiques de data.gouv.fr

## Contexte et objectif

Forge sait déjà lire Google Drive, Gmail et l'agenda, chercher sur le web, appeler des serveurs MCP. Chacun se règle à un endroit différent, et rien ne dit ce qui existe ni ce qui manque. Le prompt 02 (§6, §7) demande un catalogue « Applications » et, d'abord, une source publique.

**Objectif** : une personne voit ce que Forge peut utiliser et dans quel état ; elle trouve un fichier public officiel, le lit avant de le prendre, et pose sa question dessus sans quitter la discussion.

## Utilisateurs concernés

Tous les rôles, sauf les invités : ils n'utilisent que les assistants partagés avec eux, et rien de cet écran ne leur est permis.

## Exigences

- **FR-1 Écran** : « Applications » est dans le menu, sur l'accueil (« Utiliser une application ») et dans « Outils ».
- **FR-2 Fiche** : nom, éditeur, icône, une phrase d'usage, droits demandés, état réel, une action. Aucune fiche sans effet.
- **FR-3 Recherche** : par nom ou par but (« retrouver une facture », « données publiques »), sans tenir compte des accents ni des majuscules.
- **FR-4 États** : « Prêt », « À connecter », « À reconnecter », « À activer par un administrateur », « Ne répond pas ». L'état vient du serveur. Un administrateur voit en plus où régler ce qui manque.
- **FR-5 À l'étude** : les intégrations non livrées ne se voient que des administrateurs, à part, avec le motif et ce qu'il faut pour avancer. Aucune action.
- **FR-6 Données publiques** : depuis une discussion, la personne tape des mots, voit les jeux de données (titre, producteur), ouvre un jeu (producteur, date de mise à jour, licence, lien d'origine, fichiers), voit un aperçu, puis « Utiliser ce fichier ».
- **FR-7 Fichier pris** : le fichier entier rejoint la discussion comme un fichier joint temporaire : lu tout de suite, sans index, oublié au même délai. Le texte déjà tapé reste. Un total porte donc sur toutes les lignes.
- **FR-8 Provenance** : le fichier garde son producteur, son jeu, sa date, sa licence, son lien et le jour où il a été pris. On le lit dans la liste des fichiers et dans les sources de la réponse, qui distinguent ainsi le public du privé.
- **FR-9 Rien de privé ne sort** : seuls les mots tapés dans la recherche partent, et l'écran le dit. Le champ n'est jamais rempli d'avance avec la discussion ou un document. Aucun modèle ne lance de recherche.
- **FR-10 Interrupteur** : un administrateur coupe les données publiques pour son organisation ; l'exploitant, pour toute l'installation. Elles sont permises au départ.
- **FR-11 Refus** : trop gros, format non lisible, hébergé ailleurs que chez data.gouv.fr, service en panne : le motif est dit, avec un autre chemin (le lien d'origine, « Réessayer », ou joindre le fichier soi-même). La demande reste visible.
- **FR-12 Réseau** : seules les adresses de data.gouv.fr écrites dans Forge sont appelées. L'adresse d'un fichier vient du serveur, est vérifiée, et n'est jamais donnée par l'interface.

## Critères d'acceptation

- **AC-1** : du menu, de l'accueil et d'« Outils », on atteint les applications ; chaque fiche a son état et une action qui marche (FR-1, FR-2).
- **AC-2** : l'état de chaque fiche suit la connexion, le réglage de l'organisation et le rôle ; rien n'apparaît comme prêt sans l'être (FR-4).
- **AC-3** : « facture », « donnees publiques » et « Drive » trouvent leurs fiches (FR-3).
- **AC-4** : un membre ne reçoit jamais la liste « À l'étude », même dans la réponse du serveur (FR-5).
- **AC-5** : recherche, jeu, aperçu, fichier, question, total sur toutes les lignes, au clavier, sans perdre le texte tapé (FR-6, FR-7).
- **AC-6** : la réponse cite le fichier public avec son producteur, sa date et son lien ; un fichier privé dans la même discussion n'a pas cette mention (FR-8).
- **AC-7** : ce qui part vers le service est exactement les mots tapés, ou un identifiant déjà reçu ; rien d'une discussion n'y est (FR-9).
- **AC-8** : coupées, les données publiques sont refusées par le serveur dès l'appel suivant ; un invité est refusé (FR-10).
- **AC-9** : fichier hébergé ailleurs, adresse privée, redirection, réponse trop grosse, délai dépassé, réponse illisible : refus fermé, rien de gardé (FR-11, FR-12).
- **AC-10** : un titre ou un contenu qui contient des consignes reste un texte ; il ne change ni droit, ni adresse, ni provenance.
- **AC-11** : ni mots cherchés, ni titre, ni adresse dans les journaux.

## Hors périmètre

PostgreSQL et Supabase (052) ; prendre un fichier de Google Drive sans l'indexer, « Consulter la version à jour » (053) ; registre MCP officiel (054) ; choix du jeu de données par un modèle.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Qui cherche ?** La personne, pas un modèle : ce qui sort est exactement ce qu'elle a tapé, et rien ne coûte.
- **Q2 Extrait ou fichier entier ?** Le fichier entier : un total sur 200 lignes prises sur 2 000 serait faux.
- **Q3 Niveau** : « Standard », puisque le fichier est public.
- **Q4 Permises au départ** : oui. Le service est public, sans compte, et chaque envoi est un geste de la personne.
- **Q5 Territoire, période, unité** : le serveur de data.gouv.fr ne les donne pas. Forge ne les invente pas ; le lien d'origine y mène.
