---
id: "056"
title: Se connecter à une application avec son compte
status: done
created: 2026-12-31
owner: utilisateur
---

# Spec 056 — Se connecter à une application avec son compte

## Contexte et objectif

Avec la spec 055, une clé partagée branche onze applications, et chacun agit avec les droits de cette clé. Slack, Trello, Asana, HubSpot, Salesforce, Dropbox, Box et GitLab n'acceptent pas cela : chaque personne doit se connecter avec son compte. C'est aussi plus sûr pour Notion, Linear ou GitHub, car chacun n'y voit que ce qu'il a le droit de voir.

**Objectif** : une personne appuie sur « Connecter », donne son accord chez l'éditeur, et l'assistant agit avec ses droits à elle.

## Exigences

- **FR-1 Choix de l'administrateur** : en ajoutant un serveur, il choisit « Chacun avec son compte » ou « Une clé partagée ». Le premier est proposé quand l'application l'accepte.
- **FR-2 Rien à déclarer quand c'est possible** : Forge se déclare seul chez l'éditeur qui le permet. Sinon, l'écran demande l'identifiant et le secret d'une application créée chez l'éditeur, et donne l'adresse de retour à y copier.
- **FR-3 Connexion** : dans une fenêtre à part, depuis « Applications » et depuis « Serveurs MCP ». L'accord sert une seule fois, pour cette personne, cette session et ce serveur, pendant dix minutes.
- **FR-4 Chacun chez soi** : une connexion sert à sa personne seulement, dans son organisation. Personne d'autre, administrateur compris, ne la voit ni ne l'emploie.
- **FR-5 Jetons** : chiffrés, jamais montrés, jamais dans un journal ni envoyés ailleurs que chez l'éditeur. Renouvelés sans rien demander tant que l'éditeur l'accepte.
- **FR-6 État réel** : « À connecter », « Prêt », « À reconnecter ». Un refus de l'éditeur rend la connexion « À reconnecter ».
- **FR-7 Sans connexion** : l'assistant ne part pas avec ce serveur ; l'écran le dit et propose « Connecter ». Une mission ne l'emploie pas.
- **FR-8 Se déconnecter** : à tout moment. Forge efface d'abord, puis demande à l'éditeur d'annuler l'accord.
- **FR-9 Hôtes** : Forge n'envoie rien, et n'envoie personne, vers un hôte qui n'est ni celui du serveur, ni un hôte de connexion relu dans le code, ni permis par l'exploitant.
- **FR-10 Outils** : inchangés. Fermés par défaut, ouverts un à un, une confirmation par action. Une personne dont le compte offre moins d'outils ne ferme rien pour les autres.
- **FR-11 Fin** : la connexion disparaît avec le départ de la personne, le retrait du serveur ou la fermeture de l'organisation.
- **FR-12 Liste** : Slack, Trello, Asana, HubSpot, Salesforce, Dropbox, Box et GitLab quittent « À l'étude ». GitHub, Notion, Jira et Confluence, Linear, Airtable et Zapier offrent les deux façons.

## Critères d'acceptation

- **AC-1** : l'éditeur accepte les déclarations : le serveur s'ajoute sans identifiant ; il les refuse : l'écran demande l'identifiant et montre l'adresse de retour (FR-1, FR-2).
- **AC-2** : après l'accord, l'état devient « Prêt » et un appel part avec le jeton de la personne (FR-3, FR-6).
- **AC-3** : une réponse forgée, rejouée, trop tardive, d'une autre session ou d'un autre éditeur ne connecte personne (FR-3).
- **AC-4** : la connexion d'une personne ne sert ni à une autre, ni dans une autre organisation, ni par la base de données (FR-4).
- **AC-5** : aucun jeton, secret ni code dans une réponse, une erreur ou un journal ; un chiffré copié sur une autre ligne ne s'ouvre pas (FR-5).
- **AC-6** : un jeton expiré se renouvelle, une seule fois même si deux demandes arrivent ensemble ; refusé, la connexion est « À reconnecter » (FR-5, FR-6).
- **AC-7** : sans connexion, une nouvelle discussion est refusée, une ancienne le dit, une mission n'emploie pas le serveur (FR-7).
- **AC-8** : se déconnecter efface, même si l'éditeur ne répond pas (FR-8).
- **AC-9** : une adresse annoncée vers un autre hôte, une adresse privée ou une redirection est refusée (FR-9).
- **AC-10** : les outils vus par une personne ne changent pas ceux des autres (FR-10).
- **AC-11** : quitter l'organisation ou retirer le serveur efface les connexions (FR-11).
- **AC-12** : l'écran, à 390 px et sur ordinateur : choix, adresse de retour, « Connecter », « Se déconnecter », états (FR-1, FR-3, FR-6, FR-12).

## Hors périmètre

- **Microsoft 365** : l'éditeur n'annonce pas la protection (PKCE) que le protocole rend obligatoire, et l'usage est payant. Reste « À l'étude ».
- **BigQuery** : il faut un projet dans la console Google, donc l'accord de l'utilisateur. Reste « À l'étude ».
- Choisir les droits un à un ; le document d'identité publié en ligne (CIMD), qui demande un Forge accessible depuis internet.

## Décisions prises (l'utilisateur a suspendu les portes de validation)

- **Q1 Où est l'adresse de retour ?** Tirée de `APP_BASE_URL`, déjà obligatoire. Aucune variable de plus.
- **Q2 Droits demandés** : ceux que le serveur réclame ; pour Slack et Dropbox, seulement la lecture, écrite dans le code. L'administrateur les voit.
- **Q3 Changer l'adresse d'un tel serveur** : refusé. On en ajoute un autre : un accord ne passe jamais d'une adresse à une autre.
- **Q4 Le document vérifié** : chaque éditeur a été interrogé le 2026-12-31, sans compte, sur ses adresses de connexion.
