# Plan de la spec 056

Décision : [ADR-0044](../../docs/adr/0044-connexion-de-chaque-personne-aux-serveurs-mcp.md).

## P1 Base (migration 0049)

- `tool_servers.sign_in` : `shared` (défaut) ou `person` ; avec `person`, pas de `secret_ciphertext`.
- `tool_server_logins` (organisation, serveur) : `issuer`, `resource`, adresses d'accord, de jeton et d'annulation, `scopes`, `client_id`, `client_secret_ciphertext`, `auth_method`, `says_issuer`. RLS d'organisation. `forge_app` : SELECT, INSERT.
- `tool_server_connections` (organisation, serveur, personne) : `connection_id`, `tokens_ciphertext`, `status`, `lease_until`, dates. RLS d'organisation **et** de personne. Clés étrangères vers `tool_servers` et `memberships`, en cascade. `forge_app` : SELECT, INSERT, UPDATE, DELETE.
- `tool_server_authorizations` : empreinte du témoin, personne, session, organisation, serveur, `state`, vérificateur, dates. RLS d'organisation et de personne ; le témoin dit l'organisation, que le retour de l'éditeur ne donne pas. `forge_app` : SELECT, INSERT, DELETE.
- Aucun droit pour les autres rôles.

## P2 `app/tool_servers/oauth.py`

`discover`, `register`, `consent_url`, `exchange`, `refresh`, `revoke`. `network.py` : le client épinglé accepte GET sur demande. Erreurs fermées. `LOGIN_HOSTS` et droits en lecture dans `app/applications/catalog.py`.

## P3 `app/services/tool_connections.py`

Demande en cours (comme `drive_connections`), connexion, jeton valable (bail de 30 s, comparaison avant écriture), déconnexion. Ses propres chiffreurs dans `secrets.py`.

## P4 `ToolServers`

`create` : découverte puis déclaration, sans lire les outils. `refresh` : avec le compte de l'administrateur. `external_run` : jeton de la personne, aucune écriture du catalogue. `for_run`, `list_choices` : `sign_in` et l'état de ma connexion.

## P5 API

| Route | Permission | Réponse |
|---|---|---|
| `POST /tool-servers` : `sign_in`, `client_id`, `client_secret` | `tool_servers:manage` | 409 `tool_server_app_needed` |
| `POST /tool-servers/{id}/authorizations` | `agents:use` | 204 et témoin |
| `GET /tool-servers/authorize` | connecté | 302 vers l'éditeur |
| `GET /tool-servers/callback` | connecté | 302 `?tool_server=<résultat>` |
| `DELETE /tool-servers/{id}/connection` | `agents:use` | 204 |

`GET /tool-servers` et `GET /applications` disent l'état de ma connexion. `ExternalToolsNotice` : raison `not_connected`.

## P6 Interface

Formulaire (choix, identifiant, adresse de retour), carte de serveur, carte d'« Applications », choix du serveur dans une discussion. La fenêtre d'autorisation et son attente existent (`useGoogleAuthorization`).

## P7 Tests

`tests/fakes/oauth_provider.py`, un faux éditeur. Fichiers de sécurité dans `SECURITY`. Parcours `compte` de la démonstration.
