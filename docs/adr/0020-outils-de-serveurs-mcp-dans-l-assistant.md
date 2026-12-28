# ADR-0020 — Outils de serveurs MCP : un client minimal, des adresses vérifiées, une confirmation par appel d'action

**Statut** : accepté le 26 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)
**Date** : 26 décembre 2026
**Spec** : [024](../../specs/024-serveurs-mcp/spec.md)
**Amende** : [ADR-0002](0002-architecture-rag-multi-organisations.md), D13 point 4 (« les outils sont en lecture seule ») et D12 (liste fermée des outils). Répond au sixième amendement de l'ADR-0002, qui exige un ADR avant tout serveur externe.

## Contexte

La 024 donne à l'assistant de la Discussion les outils d'**un** serveur MCP distant, choisi par la personne au début de la conversation, parmi ceux qu'un administrateur a ajoutés sur un hôte permis par l'exploitant. Pour la première fois, Forge joint une adresse choisie par une organisation, envoie des paramètres écrits par un modèle et reçoit du texte d'un tiers, description des outils comprise. Certains outils **agissent** hors de Forge.

Faits vérifiés le 26 décembre 2026 dans les paquets installés (`backend/.venv`, `uv.lock`) :

- **M1.** Le SDK Python officiel, `mcp` 2.3.0, est déjà verrouillé, mais seulement comme dépendance de `langgraph-api` (groupe `dev`, par `langgraph-cli[inmem]`). Son transport HTTP repose sur `httpx2`, et non sur `httpx` qu'utilise Forge. Il ajouterait en production `httpx2`, `starlette`, `uvicorn`, `jsonschema`, `opentelemetry-api` et `pywin32`, et toute la machinerie d'un client complet (ressources, consignes, échantillonnage, questions à la personne, autorisation OAuth). `langchain-mcp-adapters` n'est ni installé ni verrouillé.
- **M2.** Le protocole connaît deux familles de révisions : celles qui commencent par la poignée de main `initialize` (`2025-03-26`, `2025-06-18`, `2025-11-25`, transport HTTP « streamable » : un POST JSON-RPC, réponse en JSON ou en flux `text/event-stream`, en-têtes `MCP-Protocol-Version` et `Mcp-Session-Id`), et la révision `2026-07-28`, sans poignée de main, une requête autonome par POST. Le SDK sonde la seconde, puis revient à la première.
- **M3.** Les indices d'un outil (`readOnlyHint`, `destructiveHint`…) sont, d'après le protocole lui-même, **non fiables** quand le serveur ne l'est pas (H1 de la spec). Un outil de la révision `2025-11-25` peut aussi porter des icônes, donc des adresses.
- **M4.** Dans `langchain` 1.5.2, chaque appel d'outil d'un message du modèle part dans sa propre tâche (`Send("tools", [tool_call])`, `agents/factory.py`) : à la reprise après une pause, seule la tâche en pause est rejouée. Un intergiciel peut fournir des outils (`AgentMiddleware.tools`) et intercepter chacun de leurs appels (`awrap_tool_call`, `ToolCallRequest` : appel, état, contexte d'exécution).
- **M5.** Dans `deepagents` 0.7.41, un sous-agent sans liste d'outils reçoit **tous** les outils passés à `create_deep_agent(tools=…)`, et le sous-agent `general-purpose` ajouté d'office aussi (`graph.py`). Les outils d'un intergiciel passé par `middleware=` ne restent qu'à l'agent principal. `PatchToolCallsMiddleware` répond « annulé » à un appel d'outil resté sans réponse quand un nouveau message arrive.
- **M6.** `httpcore` (sous `httpx`) vérifie le certificat contre le nom donné par l'extension de requête `sni_hostname`, même quand l'adresse demandée est une adresse IP.

## Décision

1. **Un client MCP minimal, écrit dans Forge, sur `httpx`** (`app/tool_servers/`), et lui seul parle aux serveurs externes. Révisions à poignée de main seulement (`2025-03-26`, `2025-06-18`, `2025-11-25`), transport HTTP « streamable » seulement. Quatre messages : `initialize`, `notifications/initialized`, `tools/list` (100 outils au plus) et `tools/call`. Forge ne déclare aucune capacité de client, n'ouvre jamais le flux d'écoute (`GET`), et toute demande du serveur reçue dans un flux (appel au modèle, question à la personne, dossiers) est ignorée, jamais satisfaite. Aucun serveur local, aucun programme lancé.
2. **Deux listes.** La liste de la plateforme est un réglage de l'exploitant (`MCP_ALLOWED_HOSTS`, noms d'hôtes exacts, vide par défaut) ; aucun écran ne la change. La liste de l'organisation (table `tool_servers`, RLS forcé) ne prend qu'une adresse HTTPS, sans identifiant ni port, dont l'hôte est sur la liste de la plateforme.
3. **Chaque connexion vérifie l'adresse, puis va à l'adresse vérifiée.** Forge résout le nom, exige que **toutes** les adresses rendues soient publiques (boucle locale, réseaux privés, lien local et métadonnées du nuage, adresses réservées, de diffusion, non routables, multidiffusion refusées ; IPv4 enveloppée dans IPv6, 6to4, Teredo et NAT64 déballées puis vérifiées), puis se connecte à la première d'entre elles, sur le port 443, avec le nom d'hôte pour l'en-tête `Host` et pour la vérification du certificat (M6). Aucune redirection n'est suivie (une réponse 3xx est un échec), aucun mandataire de l'environnement n'est utilisé, aucun cookie n'est gardé ni envoyé. Une résolution qui change entre la vérification et la connexion n'a pas d'effet : la connexion ne résout plus.
4. **Le secret d'un serveur est chiffré, en écriture seule.** Fernet, clé dérivée par HKDF-SHA256 de `DRIVE_TOKEN_ENCRYPTION_KEY` avec un libellé propre (`forge/tool-server-secret/v1`), contenu lié à l'organisation et au serveur : un chiffré copié sur une autre ligne ne s'ouvre pas. Envoyé seulement dans l'en-tête `Authorization: Bearer` des requêtes à son serveur. Changer l'adresse d'un serveur efface son secret et ferme ses outils.
5. **L'empreinte d'un outil** est le SHA-256 du JSON canonique de son nom, de sa description et de ses paramètres. La liste des outils est relue chez le serveur à chaque message. Seuls les outils ouverts dont l'empreinte est celle que l'administrateur a vue sont donnés au modèle ; un outil changé est fermé, garde ses deux versions pour l'écran d'administration, et l'audit le note une fois par changement. Les indices du serveur sont montrés, jamais crus (M3) ; les icônes ne sont jamais chargées.
6. **La confirmation est une pause du graphe, et l'accord une ligne en base.** Les outils du serveur sont fournis par un intergiciel de l'assistant (`ExternalToolsMiddleware`), qui intercepte chaque appel : limites, empreinte, puis, pour un outil d'action, `interrupt()` de LangGraph. La pause est gardée par le checkpointer de la conversation, qui garde déjà ses messages. La route écrit la demande (`tool_confirmations`, personnelle, RLS forcé, sans paramètre : seulement leur empreinte), valable une heure. Le clic la consomme en une seule mise à jour atomique, puis la route reprend le graphe avec une valeur qu'elle seule construit. Un nouveau message la rend caduque. Un seul appel d'action par message du modèle : un second reçoit un message fixe, sans partir.
7. **Les outils d'un serveur ne vont qu'à l'agent principal de l'assistant**, jamais à ses sous-agents (M5), ni aux agents `rag`, Analyste, configurés ou aux workflows.
8. **Amendements de l'ADR-0002.**
   - *D13, point 4* : dans l'assistant de la Discussion seulement, un outil d'action d'un serveur est permis ; chaque appel attend la confirmation de la personne (D13, point 2 ; constitution IV). Une conversation avec un serveur ne reçoit aucun document de Forge.
   - *D12* : la liste fermée des outils devient « les outils de Forge, plus les outils qu'un administrateur a ouverts un à un, sur un serveur permis par l'exploitant ». Toujours aucun code d'utilisateur.

## Options écartées

| Option | Raison |
|---|---|
| Le SDK `mcp` 2.3.0 (`uv add mcp`) | `httpx2` à côté de `httpx`, six paquets de plus en production, un client complet dont Forge refuse la plupart des capacités ; la vérification des adresses serait à réécrire pour `httpx2`. Gardé comme **repli** (voir le plan) si un vrai serveur l'exige |
| `langchain-mcp-adapters` | Ni installé ni verrouillé ; fabrique des outils qui appellent directement le serveur, sans place pour l'empreinte, la confirmation et les limites ; repose sur le SDK |
| `interrupt_on` de deepagents (`HumanInTheLoopMiddleware`) | La pause vient avant les contrôles de taille et de nombre : un appel refusé par une limite serait montré ; une seule pause pour plusieurs appels ; décisions « modifier » et « répondre » à fermer |
| Un accord en base sans pause du graphe (ADR-0014) | La conversation de l'assistant vit déjà dans son checkpointer ; reprendre sans pause obligerait à reconstruire l'appel hors du graphe |
| Résoudre le nom, le vérifier, puis se connecter par le nom | Un changement de DNS entre les deux enverrait la requête à une adresse interne |
| Croire l'indice « lecture seule » du serveur | Non fiable d'après le protocole (M3) |
| Une clé de chiffrement de plus | Un réglage de plus pour l'exploitant ; un libellé HKDF propre isole déjà ce secret des jetons Google |

## Conséquences

- **Plus facile** : aucune dépendance nouvelle ; tout se prouve avec un faux serveur et une fausse résolution de noms ; un seul module à relire pour la sécurité du réseau.
- **Plus difficile** : un serveur qui ne parle que la révision `2026-07-28`, ou qui exige une connexion par personne (OAuth), n'est pas utilisable ; Forge suit lui-même les évolutions du protocole.
- **À surveiller** :
  - l'essai réel (AC-19, avec l'accord de l'utilisateur) : poignée de main, réponses en flux, en-têtes de session ;
  - les schémas de paramètres que les fournisseurs refusent : le plan limite les mots-clés acceptés ;
  - l'arrivée de serveurs qui n'acceptent plus la poignée de main : alors repli sur le SDK, avec un nouvel ADR.
