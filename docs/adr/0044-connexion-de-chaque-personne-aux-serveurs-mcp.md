# ADR-0044 : chaque personne se connecte aux serveurs MCP avec son compte

- **Statut** : accepté (2026-12-31, spec 056)
- **Complète** : [ADR-0020](0020-outils-de-serveurs-mcp-dans-l-assistant.md), qui ne prévoyait qu'une clé partagée

## Contexte

Huit applications demandées n'acceptent pas de clé partagée. Le protocole décrit la connexion par personne : OAuth 2.1, avec la découverte des adresses de l'éditeur ([révision 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)). Forge joindrait alors des adresses annoncées par un tiers, et garderait des jetons de personnes.

## Décision

1. **Un seul module parle OAuth aux éditeurs** (`app/tool_servers/oauth.py`), sur le client à adresse vérifiée de l'ADR-0020 : une adresse par client, IP publique épinglée, aucune redirection, réponses bornées.
2. **La découverte se fait une fois**, quand l'administrateur ajoute le serveur, et son résultat est gardé (`tool_server_logins`). Un éditeur qui change d'adresse demande un nouvel ajout, donc un nouvel examen.
3. **Hôtes de connexion** : celui du serveur, ceux écrits dans le code pour un serveur connu, ceux de `MCP_ALLOWED_HOSTS`. Permettre `mcp.slack.com` permet donc `slack.com`, pour la connexion seulement.
4. **Ordre** : l'application donnée par l'administrateur, sinon la déclaration automatique (RFC 7591), sinon le refus qui la demande. PKCE S256 est exigé dans les métadonnées. Le paramètre `resource` part à chaque fois, et `iss` est vérifié quand l'éditeur l'annonce.
5. **Les jetons sont chiffrés en base**, celui d'accès compris, avec une clé dérivée à part (`forge/tool-server-tokens/v1`), liés à l'organisation, au serveur, à la personne et à la connexion. Certains éditeurs ne donnent aucun jeton de renouvellement : le garder en mémoire, comme pour Google, obligerait à se reconnecter à chaque redémarrage.
6. **Un seul renouvellement à la fois** : un bail court en base. Un jeton de renouvellement ne sert souvent qu'une fois ; l'API et le worker en feraient deux.
7. **RLS** : une connexion n'est lisible que dans son organisation **et** par sa personne.
8. **Le catalogue des outils appartient à l'administrateur.** Un appel compare ce que la personne voit aux outils approuvés, sans rien écrire.

## Écarté

- **Jetons d'accès en mémoire seulement** : voir 5.
- **Permettre tout hôte annoncé par un serveur** : un serveur malveillant enverrait les personnes vers une fausse page de connexion.
- **CIMD** : demande un document public en HTTPS ; une installation locale n'en a pas.

## Conséquences

- Une déclaration automatique laisse une application « Forge » chez l'éditeur ; la retirer se fait chez lui.
- Certains éditeurs refusent une adresse de retour en `http://localhost`. Notion l'accepte (essai réel du 2027-01-01).
