# Conventions transverses

Les règles essentielles sont dans `CLAUDE.md`, à la racine.

## Conventions transverses

- **Langue** : specs, docs et échanges en français. Code, identifiants, commentaires et messages de commit en anglais.
- **Commits** : Conventional Commits avec la référence de la spec, par exemple `feat(agents): add web search tool [spec-003]`. Un commit par tâche ou par phase. Ne commite que sur demande de l'utilisateur.
- **Branches** : `feat/NNN-slug` par spec.
- **Contrat API** : les schémas Pydantic (`backend/app/schemas/`) font foi. Les types TS (`frontend/src/lib/api.ts`) les reflètent. Toute modification de l'un impose la mise à jour de l'autre dans la même tâche.
- **Secrets** : uniquement dans `.env`, qui n'est pas versionné. Ajoute toute nouvelle variable à `.env.example`.
- **Sécurité multi-organisations** (constitution X à XII, ADR-0003) : toute route déclare une permission (`require("perm")`), jamais un test de rôle ; toute table d'organisation porte `organization_id` avec RLS forcé dans la même migration ; une ressource d'une autre organisation répond comme une ressource inexistante. Détails dans [backend/CLAUDE.md](../backend/CLAUDE.md).
- **LLM** (spec 003, ADR-0004) : un modèle se construit toujours via `app.core.llm.get_chat_model(entry, settings)`, à partir d'une entrée du catalogue (`app/core/llm/catalog.py` : Claude, Gemini, OpenAI, local Ollama). Seul `app/core/llm/` importe les paquets des fournisseurs. Ajouter un modèle = une entrée de catalogue, jamais supprimée ensuite (`retired=True`). Le modèle d'une exécution est choisi par `model_gateway.decide()` selon les règles de l'organisation. `LLM_MODEL` est l'identifiant d'une entrée du catalogue, le défaut de la plateforme (`anthropic:claude-opus-5-5`), et `LLM_EFFORT` règle l'effort des modèles Claude. Avec Claude Opus 5.5, ne passe pas `temperature`, `budget_tokens`, `thinking: disabled` ni un `tool_choice` forcé (`any` ou `tool`) : l'API les rejette en 400. Pour une sortie structurée, utilise `response_format` ou des outils en `auto`.
- **Bases de connaissances** (spec 004, ADR-0005) :
  - **Permissions de base** : une route d'une base déclare `require_kb("kb:read" | "kb:write" | "kb:manage")` (rôles de base Propriétaire de base, Éditeur, Lecteur, nommés seulement dans `app/core/authz.py`) ; une route à plusieurs bases vérifie chacune par `knowledge_bases.require_readable`. L'admin d'organisation gère sans lire : `knowledge_bases:administer` ne donne jamais la lecture d'une base dont on n'est pas membre. Une base invisible ou d'une autre organisation répond 404, identique à une base inexistante.
  - **Filtrage avant le modèle** : la recherche filtre l'appartenance aux bases **dans la requête SQL**, avant tout passage donné au modèle ; `decide()` reçoit la confidentialité calculée sur les seuls niveaux des bases lisibles ; l'agent `rag` n'a aucun outil et traite tout texte de document comme une donnée délimitée.
  - **Texte brut** : l'interface affiche réponses, passages et noms en texte React, jamais en HTML ni en image. Seules images permises : les aperçus que Forge fait lui-même (028, ADR-0023). La réponse d'un modèle est mise en forme par des composants (spec 025, ADR-0017) ; un lien n'y est ouvert qu'après confirmation, adresse entière affichée. Un graphique est dessiné par des composants, à partir des seuls nombres retrouvés dans les sources citées (spec 027) : jamais une image, ni un dessin venu d'un modèle. Aucun journal ne contient de nom de document, de passage, de question ni de réponse.
  - **Modèles locaux** : seul le service d'embeddings charge bge-m3 ; l'API et le worker n'importent jamais `torch` ni `sentence_transformers`. Les tests injectent `FakeReader` et `FakeEmbedder`. Aucun téléchargement de modèle sans l'accord de l'utilisateur.
- **Connecteur Drive** (spec 006, ADR-0007) :
  - **Un seul paquet** : seul `backend/app/drive/` parle à Google Drive, à Gmail et à Google Agenda (la connexion à Forge reste dans `app/auth/google.py`). Aucun appel à Google pendant une transaction.
  - **Intersection** : un document Drive exige les droits sur la base **et** les droits Drive : filtre dans la requête SQL, puis vérification en direct avec le jeton de **la personne qui lit**, jamais celui du titulaire du dossier. Refus, erreur, retard ou doute excluent. Tout nouveau chemin de lecture passe par `app/services/drive_access.py`.
  - **Non-révélation** : rien ne dit à une personne qu'un document est exclu pour elle, et aucune vue d'organisation (journal compris) ne montre la connexion Drive de quelqu'un.
  - **Envoi vers Google** (spec 022, ADR-0018) : seulement `drive.file`, seulement des créations de fichiers (ni lecture, ni mise à jour, ni suppression, ni partage), après une confirmation à chaque envoi. Le résultat envoyé est celui que Forge a scellé ; tout ce qui vient de lui est écrit comme du texte (ni HTML, ni lien actif, ni formule). Jamais un résultat d'une base confidentielle.
  - **Lecture Gmail** (spec 023, ADR-0019) : autorisation personnelle `gmail.readonly` dédiée, jamais combinée aux autres autorisations. Le workflow choisit Gmail ou des bases. Faire valider la liste puis Lire sont obligatoires ; seuls les courriels approuvés sont lus avec les droits de la personne qui lance. Chaque courriel reste une donnée délimitée ; aucun lien, image ni pièce jointe n'est chargé. Aucun contenu, adresse, mot recherché, identifiant Gmail ou référence chiffrée dans un journal. Les références nécessaires à l'attente ou à la réouverture sont chiffrées et liées à leur personne et leur exécution.
  - **Lecture de l'agenda** (spec 029, ADR-0032) : autorisation `calendar.events.owned.readonly` à part, agenda principal seulement, deux appels permis (`events.list`, `events.get`). Mêmes règles que pour Gmail : liste validée, puis lecture des seuls événements gardés ; un événement privé est décoché d'office. Aucun titre, lieu, participant ni mot recherché dans un journal.
  - **Envoi de courriels** (spec 041, ADR-0034) : autorisation `gmail.send` à part, un seul appel permis (`messages.send`), jamais répété. Rien ne part sans le clic sur le lot affiché, sauf selon une règle que la personne a essayée puis activée (spec 045, ADR-0035), coupée par défaut. L'activer dans la console Google et faire le premier envoi réel appartiennent à l'utilisateur.
  - **Vrai Google** : les tests utilisent le faux Google et le faux Drive. Aucun test `live` Drive sans l'accord de l'utilisateur pour ce lancement ; Claude ne fait aucune action dans la console Google, ni sur les comptes, ni dans `.env`.
- **Serveurs MCP externes** (spec 024, ADR-0020) : seul `app/tool_servers/` établit ces connexions, vers une IP publique vérifiée, avec contrôle du nom TLS et sans redirection. Aucun appel réseau pendant une transaction. Un serveur est choisi au départ de la Discussion de l'assistant ; les outils approuvés restent dans son agent principal. Toute action exige une confirmation personnelle à usage unique. L'adresse complète, les secrets, les paramètres et les réponses ne sont jamais journalisés. Les tests emploient un faux serveur et une fausse résolution.
- **Registre MCP** (spec 054, ADR-0043) : seul `app/registry/` lit le registre officiel, et seulement dans le worker. Ses textes sont écrits par des inconnus : affichés en texte, jamais donnés à un modèle ni écrits dans un journal. Tout nouvel usage d'un serveur demande `server.is_on`, pas seulement `host_allowed`.
- **Analyste** (spec 012, ADR-0014) :
  - **Accord** : aucun document n'est lu en entier sans l'accord de la personne, écrit en base et à usage unique. Un modèle, un document ou un réglage ne le remplace jamais.
  - **Parties** : tout appel à un modèle passe par `Meter.call` et toute lecture par `DocumentAccess`, avec les droits de la personne qui lance. Une partie refuse d'elle-même : les workflows (ADR-0013) les réutilisent.
  - **Limites** : fixées par le serveur ; les réglages `ANALYST_*` ne peuvent que les baisser. Le coût maximal affiché n'est jamais dépassé.
  - **Honnêteté du résultat** : un résultat incomplet le dit. Un document « non lu » l'est sans raison, pour ne rien révéler des droits.
- **Affichage des réponses** (spec 025, ADR-0017) :
  - **Codes et formules** : un numéro de source n'y est jamais ajouté ni lu. Le serveur (`rag/zones.py`) et l'interface (`answer/zones.ts`) les trouvent avec la même règle, prouvée par les mêmes cas (`zones.cases.json`).
  - **Arrêter** : ferme le flux. Une réponse arrêtée ne sert jamais à la suite de la conversation, même si le serveur l'avait déjà enregistrée. Un appel coupé compte toute sa réserve.
- **Dépenses** (spec 013, ADR-0015) :
  - **Jamais de modèle nu** : un agent ne reçoit qu'un `MeteredModel`, avec le compte de la personne qui demande (jamais celui du propriétaire de l'agent). Un modèle payant sans prix ou sans compte n'est pas construit.
  - **Réserver avant, régler après** : le coût maximal est compté avant l'appel, le coût réel ensuite. Dans le doute, toute la réserve reste comptée.
  - **Droits d'abord** : le budget est le dernier contrôle, pour qu'une ressource inaccessible réponde pareil, limite atteinte ou non. Un refus ne donne aucun montant de l'organisation ni de la plateforme.
  - **Longueur** : 16 000 tokens de sortie au plus par appel pour tous les agents (`AgentSpec.max_output_tokens`, obligatoire). Une réponse coupée le dit.
- **Workflows** (specs 018 et 020, ADR-0013 et ADR-0016) :
  - **Accord** : rien ne démarre sans l'accord de la personne sur ce qui est affiché, coût maximal compris. Un accord ne sert qu'une fois ; ni un modèle, ni un document, ni une consigne, ni une réponse ne le remplace.
  - **Droits** : un workflow n'en donne aucun. Bases, Drive et modèle sont relus à chaque étape avec les droits de la personne qui lance. Son budget aussi est le sien.
  - **Partage** (020) : qui a reçu un workflow n'en voit ni les consignes, ni le nom d'une base qu'il ne lit pas. Le propriétaire n'apprend jamais qui l'a lancé. Une exécution terminée par une perte d'accès répond comme une exécution inexistante, sans dire la cause.
  - **Rien n'est gardé** : réponses et texte en attente sont effacés à la fin, et après 24 heures au plus. Si le serveur s'arrête pendant une étape, le worker les efface et journalise la fin. Le journal ne connaît que des blocs, des numéros d'étape et des nombres.
  - **Une nouvelle étape** est un bloc fourni par Forge, jamais du code d'utilisateur, et refuse d'elle-même ce que la personne ne peut pas lire.
- **Recherche hybride** (spec 007, ADR-0008) : le sens et les mots exacts partent du même ensemble de passages admissibles. Les accès Drive des fichiers candidats sont vérifiés avec la connexion de la personne avant la fusion finale. La question est passée comme texte paramétré. Le rattrapage de la migration 0008 tourne par lots dans le worker, après le contenu et Drive. Son état est réservé à l'opérateur via la commande `search_backfill status`.
- **Évaluations du RAG** (spec 005, ADR-0006) : un outil de test (`backend/tests/evaluations/`), jamais une fonction de la plateforme (aucune route, table, écran ni dépendance).
  - **Niveaux** : le niveau 1 (faux modèles, sans réseau) tourne dans `check.ps1`. Les niveaux 2 (vrais lecteur et bge-m3) et 3 (vrais modèles de conversation, payant) ne sont **jamais** lancés par `pytest`, par `check.ps1` ni de la propre initiative de l'agent ; ils tournent sur la base dédiée `forge_eval`, jamais sur `forge`.
  - **Accord** : `plan` affiche l'annonce (questions, modèles, durée, mémoire, coût, plafond) et un code de confirmation. **L'agent ne fournit jamais lui-même ce code** : il montre l'annonce entière et attend que l'utilisateur transmette le code dans son propre message, campagne par campagne. Une clé de fournisseur configurée ne vaut jamais accord.
  - **Poste** : au moins 4 Gio libres avant une indexation réelle ; aucun modèle Ollama chargé pendant l'indexation ; plafond de 5 $ par campagne, sauf plafond fixé par l'utilisateur.
  - **Rapports** : le résumé (sans aucun texte de passage, de question ni de réponse) est versionné dans `backend/tests/evaluations/reports/` ; le détail reste dans `data/evaluations/`, jamais versionné.

## Historique personnel (014, ADR-0021)

L'auteur seul lit et administre ses conversations dans l'organisation active. La relecture
revérifie les droits actuels de chaque document, y compris Drive. La suppression est réelle :
les messages, les analyses, la mémoire du checkpointer et les confirmations MCP suivent la
conversation par cascade. Aucun titre, mot cherché, question, réponse, nom de document ou
paramètre d'outil dans un journal. Les recherches de titres passent en corps JSON. Aucun modèle
pour calculer un titre ou relire la mémoire.

## Fichiers joints (017, ADR-0022)

- **Lire `documents` ou `chunks` hors d'une base** : la requête verrait aussi les fichiers joints de la personne courante. Elle joint donc une base, ou dit dans un commentaire pourquoi elle peut les voir. Le worker, lui, voit ceux de toute l'organisation.
- **Un passage peut ne pas avoir de vecteur** (047, ADR-0037) : c'est celui d'un fichier `reading = 'immediate'`. Une tâche de fond qui refait des vecteurs ou des aperçus filtre `reading = 'indexed'`. Dans un test, l'horloge de l'application doit être à l'heure de la base, sinon le fichier est déjà échu.
- **Chercher** : seulement par `search.AttachedTo`, avec la conversation en cours. La recherche directe, l'Analyste et les workflows ne la donnent jamais.
- **Image donnée à un modèle** (048) : toujours refaite par `ImmediateReading.photo`, jamais les octets reçus. `input_bytes` la compte pour `IMAGE_TOKENS`, quelle que soit sa taille en octets. Un agent qui en envoie demande la capacité `vision`.
- **Assistant en préparation** (049) : le modèle ne reçoit que les réponses de la personne et le fait qu'un fichier est joint, jamais son nom ni son contenu. Il ne nomme aucune base. Le niveau de la discussion suit la fiche jusque dans son essai.
- **Fichier public** (051) : `documents.origin` vient de Forge seul, jamais de l'interface. Une nouvelle source publique passe par un module à elle, avec ses adresses écrites dans le code, et une ligne dans [connecteurs.md](connecteurs.md).
- **Base de l'organisation** (052) : un nom de table ou de colonne vient de `data_source_tables`, jamais de la demande ; une valeur est toujours un paramètre. Aucune connexion à la base de Forge n'est tenue pendant qu'une base extérieure répond, et les droits sont relus dans la transaction qui joint le fichier. Le mot de passe a sa propre clé dérivée et ne sort dans aucune réponse ; il ne suit jamais un changement d'adresse.
- **Fichier pris dans Drive** (053) : tout nouveau chemin qui lit un fichier joint appelle `drive_files.require_open`, ou `search.AttachedTo` sans `drive_checked`, qui les laisse de côté. Ni aperçu, ni rangement dans une base. Pour relire, l'origine gardée par Forge suffit : la demande ne porte aucun identifiant de source.
- **Administration** : aucun nom, nombre, taille ni date d'un fichier joint dans un écran, un journal d'audit ou une entrée d'usage. Seul le volume total de l'organisation en tient compte.
- **Modèle** : le niveau est choisi par la personne, jamais proposé. Un fichier confidentiel que le modèle de la conversation ne peut pas lire est refusé avant d'être gardé.

## Aperçus (028, ADR-0023)

- **Lire `document_previews`** : seulement après `previews.viewable` ou le contrôle de `preview_serving`. Voir un aperçu exige le droit de télécharger l'original, relu à chaque image.
- **Nouvel endroit qui montre une image** : il lui faut une spec. `test_preview_leaks.py` garde la liste fermée des endroits.
- **Ce qui sort de l'API** : un identifiant et une taille, jamais une adresse ni un nom. L'interface construit la seule adresse.
- **Nouveau format** : il passe par le processus isolé et sort en JPEG. Jamais l'original dans une page, jamais de SVG ni d'animation.
- **Journaux** : `previews_made` et `previews_none`, avec un motif d'une liste fermée. Aucune entrée d'audit pour une image vue.

## Versions d'agents (015, ADR-0024)

- **Lire un agent** : `configured_agents` est la version publiée. Un brouillon ne sert que dans un essai de son propriétaire.
- **Lire une conversation** : `conversations.visible()`, qui ignore les essais. `readable()` les accepte ; réservé à une citation et à son image.
- **Questions suggérées** : jamais dans `RunConfiguration`, une consigne ou un contexte. Un clic les copie dans le champ, sans envoyer.
- **Mots de l'interface** : brouillon, publier, version, essai.

## Copilote du navigateur (042, ADR-0027)

- **Identité** : seuls `require_copilot` et `require_linked` lisent `Authorization`. Une nouvelle route du copilote rejoint `COPILOT_ROUTES` (tests) ; aucune autre route n'accepte un lien.
- **Page = donnée** : le texte d'une page passe par `RagContext.page`, échappé. Il n'atteint jamais l'étape de recherche, une table ni un journal. On garde le site et le niveau, rien d'autre.
- **Lecture** : une seule fois, au geste, jamais en arrière-plan, même quand Chrome garde l'accès à l'onglet.
- **Droits de l'extension** : `activeTab`, `scripting`, `sidePanel`, `storage` et le site de Forge. Toute permission de plus demande un ADR.
- **Sites interdits** : `copilot_sites.py` et `siteLevels.ts` donnent le même résultat ; le serveur décide.
- **Agir (043, ADR-0036)** : le serveur ne renvoie que des numéros, des gestes fermés et des valeurs. L'interdit et l'accord se décident dans `rules.ts`, jamais au serveur ni par un modèle ; une règle ne se retire pas sans ADR. Toute règle ou tout geste nouveau a son cas dans `rules.test.ts` ou `runHands.mjs`.

## Suppression d'une organisation (030, ADR-0025)

- Toute route d'organisation est refusée pendant la suspension, sans rien écrire : `authz` le fait avant la permission. Une route qui doit rester ouverte entre dans la liste fermée de `authz`, avec sa raison.
- Tout travail long (réponse, analyse, workflow, tâche du worker) appelle `organizations.require_open` là où il vérifie déjà qu'il est vivant, donc avant chaque appel à un modèle, à Google ou à un serveur externe. Il laisse passer `OrganizationSuspended` : jamais de `except` large autour.
- Rien n'est notifié par courriel, et aucun journal n'écrit le nom de l'organisation.
- Interface : un 409 `organization_suspended`, ou une fin de flux avec ce code, recharge la liste des organisations (`setOnOrganizationSuspended`). Aucun écran ne le gère lui-même.

## Accès de support (031, ADR-0028)

- L'opérateur est désigné par `SUPPORT_OPERATORS`, jamais par une table ni par un rôle d'organisation. Il n'est membre de rien, et aucune route d'organisation ne s'ouvre à lui.
- La fiche est une liste fermée : des nombres, des dates, des valeurs d'une liste, et le nom de l'organisation. Jamais un contenu, un nom de base, de document ou de personne. Une partie de plus demande une spec.
- Un code faux, remplacé ou refusé ne se distingue pas d'un bon. `support_code_unknown` va dans le journal technique, sans le code.
- Le motif est un texte de quelqu'un d'autre : affiché tel quel, en texte.
- Interface : `supportWords.ts` porte les mots communs aux trois écrans et au journal. Le bandeau est relu chaque minute, seulement avec `support_available` et `support:read`.
