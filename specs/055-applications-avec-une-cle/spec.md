---
id: "055"
title: Brancher une application avec une clé
status: done
created: 2026-12-31
owner: utilisateur
---

# Spec 055 — Brancher une application avec une clé

## Contexte et objectif

« À l'étude » range 32 applications, sans rien à y faire. L'utilisateur les veut. Or onze d'entre elles publient un serveur MCP officiel qui accepte une clé, ce que Forge sait déjà brancher (spec 024). Un administrateur ne peut pas le deviner : il lui faudrait chercher l'adresse, la page de la clé et l'hôte à permettre.

**Objectif** : depuis « Applications », un administrateur branche GitHub ou Notion en collant une clé.

## Exigences

- **FR-1 Liste relue** : pour chaque application, son adresse officielle et la page de l'éditeur qui explique la clé, vérifiées à une date écrite. Elle est dans le code, jamais dans un catalogue extérieur.
- **FR-2 Adresse** : fixe, ou propre à l'organisation (Make, n8n, Odoo, Snowflake). Dans ce cas, un exemple de forme est montré, et rien n'est deviné.
- **FR-3 État réel** : l'état de chaque fiche est celui de la spec 054. « Connecté » exige un essai réussi.
- **FR-4 Brancher** : ouvre le formulaire des serveurs avec le nom et l'adresse. Le niveau n'est jamais choisi d'avance. La clé est obligatoire.
- **FR-5 Rien de plus n'est permis** : l'hôte reste le choix de l'exploitant (ADR-0020). S'il manque, la fiche le nomme. Tous les outils arrivent fermés.
- **FR-6 Une clé partagée se dit** : le formulaire dit que chacun agit avec les droits de cette clé.
- **FR-7 Administrateurs seulement** : la liste demande `tool_servers:manage`.
- **FR-8 Le reste est dit juste** : « À l'étude » distingue ce qui demande une connexion personnelle, que Forge ne sait pas encore faire.

## Critères d'acceptation

- **AC-1** : la liste donne l'état de chaque application, selon l'hôte permis et le serveur déjà ajouté (FR-1, FR-3).
- **AC-2** : un Membre ne la reçoit pas ; l'état d'une autre organisation n'y paraît pas (FR-7).
- **AC-3** : « Brancher » ouvre le formulaire rempli ; sans clé ni niveau, rien ne part (FR-4, FR-6).
- **AC-4** : hôte non permis : il est nommé, sans bouton (FR-5).
- **AC-5** : adresse propre : champ vide, exemple visible (FR-2).
- **AC-6** : chaque adresse fixe est acceptée par le contrôle des adresses, et chaque application est dans `docs/connecteurs.md` (FR-1, FR-8).

## Hors périmètre

La connexion de chaque personne avec son compte (OAuth), qui ouvrira Slack, Trello, Asana, HubSpot, Salesforce, Dropbox, Box, BigQuery et Microsoft 365 : spec 056.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Permettre d'office ces hôtes ?** Non. Une clé collée par erreur ferait sortir des données ; l'exploitant décide. Une ligne toute prête est donnée dans la documentation.
- **Q2 Linear** : l'adresse en lecture seule. Qui veut écrire ajoute l'autre à la main.
- **Q3 GitLab** : pas dans la liste. Sa documentation accepte une clé, sans dire comment l'envoyer.
