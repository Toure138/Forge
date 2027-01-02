---
id: "052"
title: Bases de données de l'organisation, PostgreSQL et Supabase en lecture seule
status: done
created: 2026-12-31
owner: utilisateur
---

# Spec 052 — Bases de données de l'organisation, PostgreSQL et Supabase en lecture seule

## Contexte et objectif

Les ventes d'une entreprise sont souvent dans une base de données, pas dans un fichier. Le prompt 02 (§6, §7) demande PostgreSQL et Supabase juste après la source publique : choisir des données autorisées, poser une question, vérifier le calcul, sans SQL libre et sans contourner les droits de la base.

**Objectif** : un administrateur branche une base une fois ; ensuite une personne choisit une table, une période, et pose sa question dans la discussion.

## Utilisateurs concernés

- Propriétaire et administrateurs : brancher, ouvrir des tables, dire à qui.
- Membres : utiliser ce qui leur est ouvert. Les invités n'ont rien de cet écran.

## Exigences

### Brancher

- **FR-1 Connexion** : nom, type (PostgreSQL ou Supabase), adresse, port, base, utilisateur, mot de passe, certificat d'autorité si besoin, niveau (Standard ou Confidentiel, jamais choisi d'avance). Le formulaire est un écran de réglages, jamais la discussion.
- **FR-2 Essai réel** : rien n'est enregistré avant que Forge se soit connecté et ait vérifié le rôle. Un échec dit sa cause et garde la saisie, sauf le mot de passe.
- **FR-3 Lecture seule** : un rôle qui peut écrire dans une table, ou qui a un privilège d'administration (superutilisateur, contournement des règles par ligne, création de rôles ou de bases, réplication, écriture de fichiers), est refusé. Forge ouvre en plus chaque lecture dans une transaction en lecture seule.
- **FR-4 Adresses** : seules les adresses permises par l'exploitant sont appelées. Une adresse privée doit l'être expressément. La liaison est chiffrée et le certificat vérifié, sauf sur la machine elle-même.
- **FR-5 Secret** : le mot de passe est chiffré, n'est jamais rendu ni journalisé. Changer l'adresse, la base ou l'utilisateur le redemande.
- **FR-6 Tables ouvertes** : au départ, aucune. L'administrateur choisit les tables et les vues, leurs colonnes, un nom lisible. Il voit celles que la base filtre ligne par ligne selon la personne.
- **FR-7 À qui** : aux administrateurs (au départ), à tous les membres, ou à des personnes choisies.

### Utiliser

- **FR-8 Choisir** : dans « Outils » et « Applications », la personne voit les bases qui lui sont ouvertes, choisit une table, voit ses premières lignes et le nombre de lignes.
- **FR-9 Filtrer** : par période (« Cette semaine », « Ce mois », « Mois dernier », « Cette année », ou deux dates) et par valeur.
- **FR-10 Résumer** : compter, additionner, faire une moyenne, un minimum ou un maximum, par colonne ou par jour, semaine, mois, année. La base fait le calcul sur toutes les lignes. Le nombre de lignes, et de lignes sans valeur, accompagne chaque résultat.
- **FR-11 Prendre** : « Utiliser ces données » joint le résultat à la discussion comme un fichier temporaire, au niveau de la connexion, sans index, oublié au même délai. Le texte déjà tapé reste.
- **FR-12 Pas de résultat tronqué** : au-delà de la limite de lignes, rien n'est pris. Forge dit combien il y en a au moins, et propose de filtrer ou de résumer.
- **FR-13 Provenance** : le fichier et la source de la réponse disent la base, la table, les filtres, le nombre de lignes et l'heure de lecture.

### Droits et sécurité

- **FR-14 Relus à chaque appel** : organisation, rôle, base, table, colonnes. Un retrait vaut dès l'appel suivant. Une copie déjà prise reste à la personne jusqu'à son échéance, comme un fichier téléchargé.
- **FR-15 Identité** : Forge transmet à la base l'adresse vérifiée de la personne, pour ses propres règles par ligne.
- **FR-16 Aucun SQL libre** : ni la personne, ni un modèle n'écrit de requête. Les noms viennent de la liste ouverte, les valeurs sont des paramètres.
- **FR-17 Bornes** : temps, lignes, volume, nombre de lectures en même temps.
- **FR-18 Journal** : connexion créée, changée, supprimée ; tables ouvertes ; données prises, avec un identifiant et un nombre de lignes. Jamais une valeur, un filtre, une adresse, un nom de table ni un mot de passe.

## Critères d'acceptation

- **AC-1** : un rôle en lecture seule est accepté ; un rôle qui écrit ou un rôle privilégié est refusé, et rien n'est enregistré (FR-2, FR-3).
- **AC-2** : une écriture échoue, même si une vue essaie d'en faire une (FR-3).
- **AC-3** : une adresse non permise, privée sans accord, ou un certificat faux sont refusés avant l'envoi du mot de passe (FR-4).
- **AC-4** : le mot de passe n'est ni dans une réponse, ni dans un journal, ni lisible en base ; l'adresse ne change pas sans lui (FR-5).
- **AC-5** : une table ou une colonne non ouverte est refusée comme inexistante, y compris par son nom exact (FR-6, FR-16).
- **AC-6** : administrateurs seuls, tous les membres, personnes choisies : chacun ne voit que ce qui lui est ouvert ; un invité et une autre organisation ne voient rien ; le retrait vaut à l'appel suivant (FR-7, FR-14).
- **AC-7** : deux ventes confirmées de 12 500 et 7 500, une annulée de 4 000 : filtrées et résumées, elles donnent 20 000 sur 2 lignes (FR-9, FR-10).
- **AC-8** : « cette semaine » suit le fuseau de la personne, bornes comprises (FR-9).
- **AC-9** : trop de lignes : rien n'est joint, et le résumé reste possible (FR-12).
- **AC-10** : le fichier joint se questionne deux fois, son total est juste, sa provenance est dite, à côté d'un fichier privé et d'un fichier public (FR-11, FR-13).
- **AC-11** : deux personnes d'une même organisation reçoivent des lignes différentes quand la base a une règle par ligne (FR-15).
- **AC-12** : base arrêtée, délai dépassé, table changée : la cause est dite, la demande reste, « Réessayer » marche (FR-17).
- **AC-13** : valeurs de filtre, noms de colonnes et contenus hostiles restent des données : aucune requête modifiée, aucune formule dans le fichier (FR-16).
- **AC-14** : rien d'interdit dans les journaux (FR-18).
- **AC-15** : le parcours complet au téléphone et au clavier (FR-8 à FR-11).

## Hors périmètre

Relire la même table en un geste (053) ; un assistant qui interroge seul la base, dans la suite de la passerelle MCP (054) ; écrire dans une base ; MySQL et les autres.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Qui interroge la base ?** La personne, par des choix, pas un modèle : `rag` lit des documents privés et n'a aucun outil. Le modèle ne reçoit que le résultat joint.
- **Q2 Supabase : clé d'API ou rôle ?** Un rôle Postgres dédié. Ni clé `service_role`, ni jeton de compte ; les règles par ligne s'appliquent. Le serveur MCP de Supabase agit avec les droits du développeur, et sa documentation demande de ne pas le donner aux utilisateurs finaux.
- **Q3 Connexion non chiffrée ?** Non, sauf sur la machine elle-même.
- **Q4 Limite de lignes** : 20 000 pour un détail. Au-delà, le résumé dans la base est plus sûr et plus lisible.
- **Q5 Les copies après un retrait** : gardées jusqu'à leur échéance de 7 jours.

> **Note du 2027-01-02** : l'adresse complète de la base se colle d'un coup dans le formulaire ; dans une discussion, Forge propose les tables branchées quand une question en a besoin. Le mot de passe ne se demande toujours jamais dans la discussion.
