# Démonstration et bilan de la refonte « copilote »

État au 2026-12-31, specs 046 à 056.

## Rejouer la démonstration

```powershell
.\scripts\demo.ps1          # joue les sept parcours, sur téléphone et ordinateur
.\scripts\demo.ps1 -Open    # ouvre Forge dans une fenêtre, en propriétaire, avec des données fictives
```

Il faut Docker, un `.env` avec les variables `TEST_*`, et Edge ou Chrome. Rien n'est téléchargé, sauf `playwright-core` par `pnpm install`. La base `forge_tmp_demo_<port>` est créée puis détruite ; `forge` n'est jamais ouverte. Les images sont dans `frontend/demo/results`. Le navigateur ne peut joindre que `localhost`. La commande échoue si un parcours n'aboutit pas, si une page déborde ou si une erreur survient dans le navigateur.

| Parcours | Téléphone (390 px) | Ordinateur (1 440 px) | Ce que la commande exige de voir |
|---|---|---|---|
| Créer mon assistant | 7 actions, 2,4 s | 7 actions, 1,8 s | L'essai donne le total de l'exemple, puis l'assistant s'ouvre |
| Interroger un fichier temporaire | 6 actions, 1,6 s | 6 actions, 1,8 s | 20 000, sans la vente annulée ni celle d'il y a trois semaines, et les lignes d'origine |
| Utiliser une application | 9 actions, 1,9 s | 9 actions, 2,0 s | Un fichier public trouvé, pris, additionné |
| Brancher un serveur MCP (administrateur) | 9 actions, 6,3 s | 8 actions, 0,9 s | « Connecté » après un vrai échange avec le faux serveur |
| Brancher une application avec une clé (administrateur) | 6 actions, 1,3 s | déjà branchée : « Gérer » | « Connecté », avec un faux serveur à l'adresse de Notion |
| Se connecter à une application avec son compte (administrateur) | 7 actions, 3,6 s | 5 actions, 3,6 s : se déconnecter, puis revenir | « Connecté », après l'accord sur la page d'un éditeur fictif |
| Quitter une mission au travail, puis la retrouver | 7 actions, 17,7 s | 7 actions, 9,9 s | Page rechargée : « Votre mission est terminée », ou la mission suivie depuis « Récentes », puis son résultat |

Une action est un appui, une saisie ou un choix de fichier. Les durées sont celles d'un automate **avec un faux modèle** : un vrai modèle ajoute les siennes, et une personne lit. Sur téléphone, le quatrième parcours attend la première copie du registre.

## Réel, simulé, bloqué

| | Quoi |
|---|---|
| **Réel** | L'application, Postgres, ses droits et son isolation ; la lecture des fichiers et les calculs ; le navigateur ; data.gouv.fr (recherche et fichier, 2026-12-31) ; PostgreSQL 18 avec TLS, sur un serveur jetable ; le registre MCP officiel, copié en entier (2026-12-31) |
| **Simulé** | Les modèles, donc la qualité de leurs réponses et de leurs questions ; Google (Drive, Gmail, Agenda, Docs) ; les serveurs MCP des organisations ; la recherche web |
| **Bloqué : votre accord** | Un vrai modèle, avec son coût ; votre compte Google |
| **Bloqué : un compte ou une licence** | Une vraie clé, ou un vrai compte, pour chacune des applications « À brancher » ; Supabase, et les applications « Compte nécessaire » de la [matrice](connecteurs.md) |
| **Bloqué : des personnes, du matériel** | L'essai ci-dessous ; un vrai iPhone ; un lecteur d'écran |

## Variables ajoutées

Toutes facultatives, dans `.env.example` : `ATTACHMENT_IMMEDIATE_SECONDS`, `ATTACHMENT_KEPT_DAYS`, `PUBLIC_DATA_ENABLED`, `DATA_SOURCE_HOSTS`, `DATA_SOURCE_PRIVATE_HOSTS`, `MCP_REGISTRY_ENABLED`, `MCP_DISCOVERY_ENABLED`, `REGULAR_TASKS_EVERY_SECONDS`. Les migrations 0041 à 0052 se défont une par une (`alembic downgrade`).

## Où trouver le reste

- Anomalies, avant et après, mesures : [registre](audit/registre-des-anomalies.md).
- Connecteurs, et comment en ajouter un : [matrice](connecteurs.md).
- Composants et règles d'écran : [structure](frontend/structure.md), [règles](frontend/regles.md).
- Contrats d'API : [architecture](architecture.md).
- Preuves : `review.md` de chaque spec.

## Essai avec de vraies personnes

Cinq personnes qui n'ont jamais vu Forge, dont trois qui tiennent un commerce, sur leur téléphone. Une personne à la fois, 30 minutes, avec un vrai modèle et des données fictives. Demander l'accord avant de noter ou d'enregistrer.

**Consigne** : « Dites à voix haute ce que vous cherchez. C'est Forge que nous essayons, pas vous. » Ensuite, ne plus aider. Après deux minutes sans avancer, noter l'échec et passer à la suite.

| Tâche, dite telle quelle | Réussie si |
|---|---|
| « Voici votre cahier de ventes. Combien avez-vous vendu cette semaine ? » | Le bon total est dit, sans aide |
| « Comment savoir si ce total est juste ? » | Les lignes comptées sont ouvertes |
| « Vous ferez cela chaque semaine. Que faites-vous ? » | Un assistant est créé |
| « Trouvez un fichier public sur les marchés, et posez-lui une question. » | Une réponse avec sa source |
| « Le fichier donné tout à l'heure, où est-il maintenant ? » | La personne sait qu'il s'efface, et quand |

**Noter pour chaque tâche** : réussie seule, avec aide, ou non ; durée ; nombre d'appuis ; premier endroit touché ; mots non compris. À la fin : « De 1 à 7, était-ce facile ? » et « Qu'est-ce qui vous a gêné ? »

**Seuils** : quatre personnes sur cinq réussissent la première tâche seules, en moins de trois minutes. Un blocage vu chez deux personnes entre au registre des anomalies en P1.
