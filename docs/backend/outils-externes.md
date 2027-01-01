# Outils de serveurs MCP externes (spec 024)

[ADR-0020](../adr/0020-outils-de-serveurs-mcp-dans-l-assistant.md) · [Plan détaillé](../../specs/024-serveurs-mcp/plan.md). Les règles ci-dessous décrivent l'architecture cible de la spec en cours.

## Réseau et client

- Seul `app/tool_servers/` communique avec les serveurs. Vérifier l'adresse HTTPS, sans identifiant ni port, et l'hôte exact dans `MCP_ALLOWED_HOSTS`. Tous les résultats DNS doivent être publics ; refuser les adresses locales, privées, de transition et de métadonnées. Épingler l'adresse publique pour toute la session. Le nom vérifié reste dans `Host` et `sni_hostname` et les certificats sont vérifiés.
- Ignorer les mandataires de l'environnement, les redirections, les cookies et les requêtes initiées par le serveur. Libérer la transaction avant le réseau. Limiter la réponse à 2 Mio et appliquer les délais de P3.
- Le client minimal utilise `initialize`, `notifications/initialized`, `tools/list` (100 outils au plus) et `tools/call`. Seules les révisions à poignée de main prévues par l'ADR sont acceptées. Aucune capacité client ni ressource distante : si le serveur annonce des ressources ou des consignes, elles sont comptées, page par page, et jamais lues (spec 054). Les erreurs sont des codes fermés, sans texte du serveur ni adresse.

## Catalogue et autorisations

- `tool_servers` et `tool_server_tools` ont un RLS d'organisation forcé. Seuls les détenteurs de `tool_servers:manage` administrent la liste. Une empreinte SHA-256 couvre le nom, la description et le schéma canonique des paramètres. Les outils non utilisables restent visibles avec leur raison. L'indice de lecture seule du serveur ne détermine aucun droit.
- **Paramètres** (spec 057) : `portable.portable_schema` réécrit ce que le serveur annonce en une forme que tous les fournisseurs lisent ; c'est elle que reçoivent l'assistant et les missions. Le texte d'origine reste celui qu'on montre et dont on prend l'empreinte. Gemini reçoit les outils `ext_` dans `parameters_json_schema` (`core/llm/factory.py`). Les outils ouverts tiennent ensemble dans `max_open_chars`.
- Ouvrir un outil exige l'empreinte vue par l'administrateur. Une modification ferme l'outil au prochain contrôle, conserve l'ancienne version et déclenche un audit unique. L'adresse modifiée efface le secret et ferme les outils. Les secrets sont chiffrés avec la clé Fernet, liés à leur organisation et à leur serveur ; seul `secret_set` est rendu.
- Un choix de serveur est figé dans une conversation d'assistant. Un serveur confidentiel implique un modèle confidentiel autorisé. Aucun document Forge, outil de sous-agent ou outil externe d'un autre agent. Le résultat textuel est borné et échappé comme donnée ; aucun média, ressource ou lien chargé.

## Chacun avec son compte (spec 056, [ADR-0044](../adr/0044-connexion-de-chaque-personne-aux-serveurs-mcp.md))

- `oauth.py` découvre, déclare, échange, renouvelle et annule, par le même client épinglé, sans redirection. Une adresse annoncée n'est suivie que sur un hôte permis : celui du serveur, ceux de `MCP_ALLOWED_HOSTS`, et ceux de `SIGN_INS` pour cet éditeur. PKCE S256 est obligatoire, `iss` est vérifié s'il est annoncé, `resource` est toujours envoyé.
- Une demande d'accord sert une fois, dix minutes, dans la même session, pour la même personne. Le cookie nomme l'organisation, car les deux adresses du navigateur n'ont pas `X-Organization-Id`.
- Les jetons sont chiffrés, liés à leur ligne, et ne sortent jamais de `ToolConnections`. Un renouvellement prend un bail, et seulement pour les jetons qui ont été lus : un jeton de renouvellement ne sert qu'une fois. Un refus passe la connexion à « À reconnecter ».
- La liste d'outils approuvée vient d'un administrateur. Ce que voit une autre personne ne l'écrit jamais.

## Confirmation et reprise

- Chaque outil d'action attend un `interrupt` et une ligne personnelle `tool_confirmations`. Les paramètres sont complets, en texte, avec le nom de l'outil, le serveur, son hôte et l'échéance. Le clic est lié à l'identifiant d'appel, à l'empreinte et au condensat des arguments. Il est consommé sous verrou avant tout appel. Revoir les droits, la version, le modèle et la dépense à la reprise.
- Refus, retrait, expiration, changement d'outil, renouvellement de la demande ou clic concurrent bloquent tout appel caduc. N'envoyer qu'une fois ; ni retry, ni reprise automatique d'un appel déjà parti.
- Audit : identifiants, hôte, niveau, noms d'outils, classements, compteurs et issues fermées seulement ; aucun secret, URL complète, paramètre ni résultat. Les éléments nécessaires à l'interruption vivent dans le checkpointer protégé de la conversation.

## Tests

Le faux serveur et la fausse résolution servent les scénarios. Aucun test `live` ni modification de `.env` sans accord de l'utilisateur.
