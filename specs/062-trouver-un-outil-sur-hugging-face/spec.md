---
id: 062
title: Trouver un outil sur Hugging Face
status: in-progress
created: 2027-01-01
---

# Spec 062 : trouver un outil sur Hugging Face

## Contexte

L'utilisateur veut intégrer [« Agentic Resource Discovery »](https://huggingface.co/blog/agentic-resource-discovery). Ce n'est pas un agent : c'est une norme ouverte pour **chercher** des outils publiés par d'autres, avec ses propres mots. Hugging Face tient un service qui la suit ; chaque outil trouvé qui parle MCP peut se brancher à Forge comme tout serveur d'outils (024).

Le registre MCP officiel (054) se cherche par mots exacts, dans une copie. Ici la recherche se fait par le sens, en direct.

## Récits

- **US-1** : Administrateur, j'écris ce que je veux faire (« traduire un texte ») et je vois les outils qui le font.
- **US-2** : J'en ouvre un, je lis d'où il vient, et je l'ajoute avec les contrôles habituels.

## Exigences

- **FR-1** : La recherche DOIT être réservée à `tool_servers:manage`.
- **FR-2** : Rien ne part chez Hugging Face avant un clic sur « Chercher ». Seuls les mots tapés partent : ni organisation, ni personne, ni adresse, ni jeton.
- **FR-3** : Seuls les outils qui parlent MCP, hébergés par Hugging Face à une adresse HTTPS fixe et en marche, sont montrés. Aucun programme ni consigne (« skill ») n'est téléchargé.
- **FR-4** : Trouver n'ajoute rien et n'ouvre rien. L'exploitant permet l'hôte, l'administrateur ajoute, puis ouvre les outils un par un (024, 054).
- **FR-5** : Nom, éditeur et description sont du texte non fiable : jamais une consigne, jamais donnés à un modèle, aucune image chargée. Le score n'est pas montré : ce n'est pas un avis de confiance.
- **FR-6** : Une panne, une réponse trop grosse ou d'une autre forme donne un message clair, et rien d'autre.
- **FR-7** : L'exploitant peut couper la recherche (`MCP_DISCOVERY_ENABLED=false`).
- **FR-8** : Les mots cherchés n'entrent dans aucun journal ni aucune adresse.

## Critères d'acceptation

- **AC-1** : Une recherche montre les outils avec leur état (« Découvert », « Vérifié par Forge », ou celui du serveur déjà ajouté).
- **AC-2** : La demande envoyée ne contient que les mots, le genre d'outil et le nombre de résultats.
- **AC-3** : Une adresse hors de Hugging Face, en HTTP, avec un port ou un compte, est écartée, comme un outil arrêté.
- **AC-4** : Une personne sans la permission reçoit 403, et rien ne part.
- **AC-5** : Service en panne, réponse illisible ou trop grosse, adresse privée : 503, sans détail. Recherche coupée : 409.
- **AC-6** : Depuis l'écran : chercher, ouvrir, ajouter préremplit le nom et l'adresse. Rien n'est envoyé à l'ouverture.

## Hors périmètre

- Les consignes et programmes trouvés : Forge n'exécute rien qui vienne d'un catalogue.
- Un agent ou une Mission qui chercherait et brancherait un outil seul.
- D'autres services de la même norme, et la publication des assistants de Forge dans l'un d'eux.
