# Matrice des connecteurs

La liste de ce que Forge peut utiliser, et de ce qu'il ne peut pas encore. Les noms viennent de `backend/app/applications/catalog.py` ; `backend/tests/api/test_applications.py` vérifie que chacun est ici.

**Simulé** : essayé avec un faux service, dans les tests. **Réel** : essayé avec le vrai service, à la date indiquée.

## Livrés

| Clé | Nom, éditeur | Type | Droits demandés | Opérations | Simulé | Réel | Limite, prérequis |
|---|---|---|---|---|---|---|---|
| `files` | Fichiers de votre appareil, Forge | Fonction interne | Aucun compte | Lire, calculer, copier une photo en tableau | Oui | Sans objet | 20 Mo par fichier |
| `result_files` | Word, PowerPoint, Forge | Fonction interne | Aucun compte | Télécharger un résultat | Oui | Sans objet | Permis par l'organisation |
| `public_data` | data.gouv.fr, Direction interministérielle du numérique | Serveur MCP officiel, et ses fichiers | Aucun compte ; seuls les mots tapés partent | Chercher, voir un aperçu, prendre un fichier entier | Oui | 2026-12-31 : recherche, fiche, fichier de 2 206 lignes, total juste | Fichiers de `static.data.gouv.fr`, 20 Mo ; ni territoire, ni période, ni unité dans ses réponses |
| `web` | Recherche web, Brave | Adaptateur Forge vers API | Clé de l'exploitant | Chercher et lire des pages, dans une Mission | Oui | Non | `WEB_SEARCH_API_KEY` ; activé par l'organisation |
| `google_drive` | Google Drive, Google | Adaptateur Forge vers API | Lecture des fichiers de la personne | Prendre un fichier dans une discussion et le relire ; brancher un dossier, chercher, citer | Oui | Non, pour prendre un fichier (053) | Projet Google configuré ; compte de la personne ; 20 Mo par fichier. Projet Google « En test » : connexion à refaire chaque semaine |
| `google_docs` | Google Docs et Sheets, Google | Adaptateur Forge vers API | Créer des fichiers, sans lire les autres | Envoyer un résultat | Oui | Non | Idem ; permis par l'organisation |
| `gmail` | Gmail, Google | Adaptateur Forge vers API | Lecture des courriels | Retrouver et résumer | Oui | Non | Idem ; permis par l'organisation |
| `google_calendar` | Google Agenda, Google | Adaptateur Forge vers API | Lecture de l'agenda | Consulter des événements | Oui | Non | Idem |
| `gmail_send` | Envoi avec Gmail, Google | Adaptateur Forge vers API | Envoyer en votre nom | Préparer, confirmer, envoyer | Oui | Non | Idem ; confirmation de chaque lot, ou règle activée |
| `postgresql` | PostgreSQL, base de l'organisation | Adaptateur Forge, rôle en lecture seule | Lire les tables ouvertes ; l'adresse de la personne est transmise à la base | Aperçu, filtres, résumé, prendre des lignes | Oui | Le 2026-12-31, sur un PostgreSQL 18 jetable avec TLS | Adresse permise par `DATA_SOURCE_HOSTS` ; [guide](bases-de-donnees.md) ; 20 000 lignes |
| `supabase` | Supabase, base de l'organisation | Idem, sur sa base Postgres ; aucune clé d'API | Idem | Idem | Oui | Non : il faut un projet | Idem, et le certificat du projet |
| `browser` | Votre navigateur, Forge | Extension Forge | Lire la page ouverte, au geste | Questionner une page, agir dessus | Oui | Non | Extension à installer ; permis par l'organisation |
| `tool_server` | Serveurs de l'organisation | Serveurs MCP tiers, trouvés dans le registre officiel, sur Hugging Face (062) ou par leur adresse | Ceux ouverts par l'administrateur | Outils ouverts un par un ; ressources et consignes comptées, jamais lues | Oui | Registre : voir la [revue 054](../specs/054-registre-mcp/review.md). Serveur : non | Hôte permis par `MCP_ALLOWED_HOSTS` |

## À brancher (specs 055 et 056)

Le serveur MCP officiel de chaque éditeur. Un administrateur le branche depuis « Applications », de l'une des deux façons :

- **Chacun avec son compte** : chaque personne donne son accord chez l'éditeur, et n'agit qu'avec ses propres droits.
- **Une clé partagée** : la même pour toute l'organisation, chacun agit avec ses droits. La créer en lecture seule, limitée au nécessaire.

**Simulé** : les deux façons, avec de faux éditeurs. **Réel** : aucune, il faut un compte ; le 2026-12-31, les adresses fixes et les adresses de connexion des éditeurs ont été interrogées sans compte.

| Nom | Adresse | Compte de chacun | Clé partagée |
|---|---|---|---|
| Notion | `https://mcp.notion.com/mcp` | Oui | [Jeton MCP](https://developers.notion.com/guides/mcp/get-started-with-mcp), par un propriétaire de l'espace |
| Jira et Confluence | `https://mcp.atlassian.com/v2/mcp` | Oui | [Clé d'un compte de service](https://support.atlassian.com/atlassian-rovo-mcp-server/docs/configuring-authentication-via-api-token/), permise par l'administrateur Atlassian |
| Trello | `https://mcp.trello.com/v1` | Oui | Non |
| Linear | `https://mcp.linear.app/mcp/readonly` | Oui | [Clé en lecture seule](https://linear.app/docs/mcp) |
| GitLab | `https://gitlab.com/api/v4/mcp` | Oui | Non |
| Airtable | `https://mcp.airtable.com/mcp` | Oui | [Jeton d'accès personnel](https://airtable.com/developers/agents/mcp/other) |
| Zapier | `https://mcp.zapier.com/api/v1/connect` | Oui | [Jeton de connexion](https://docs.zapier.com/mcp/get-started/connect/other) |
| Slack | `https://mcp.slack.com/mcp` | [Application à déclarer](https://docs.slack.dev/ai/slack-mcp-server/) ; lecture seule demandée | Non |
| Asana | `https://mcp.asana.com/v2/mcp` | [Application à déclarer](https://developers.asana.com/docs/integrating-with-asanas-mcp-server) | Non |
| Dropbox | `https://mcp.dropbox.com/mcp` | [Application à déclarer](https://help.dropbox.com/integrations/connect-dropbox-mcp-server) ; lecture seule demandée | Non |
| Box | `https://mcp.box.com/` | [Application à déclarer](https://developer.box.com/guides/box-mcp/remote) | Non |
| HubSpot | `https://mcp.hubspot.com/` | [Application à déclarer](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/integrate-with-the-remote-hubspot-mcp-server) | Non |
| Salesforce | `https://api.salesforce.com/platform/mcp/v1/platform/sobject-reads` | [Application à déclarer](https://developer.salesforce.com/docs/platform/hosted-mcp-servers/guide/create-external-client-app.html) | Non |
| GitHub | `https://api.githubcopilot.com/mcp/` | [Application à déclarer](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app) | [Jeton d'accès personnel](https://docs.github.com/en/copilot/how-tos/copilot-in-your-ide/customize-copilot/extend-copilot-with-tools-and-context/set-up-the-github-mcp-server), plus simple |
| Make | Selon votre zone : `https://eu2.make.com/mcp/v2` | Non | [Clé MCP](https://developers.make.com/mcp-server/make-mcp-server). L'adresse avec clé n'y figure que dans un exemple |
| n8n | Celle de votre espace, finie par `/mcp-server/http` | Non | [Jeton d'accès](https://docs.n8n.io/connect/connect-to-n8n-mcp-server) |
| Odoo | Celle de votre base, finie par `/mcp` | Non | [Clé de portée « MCP »](https://www.odoo.com/documentation/20.0/applications/productivity/ai/mcp_server.html), Odoo 20 |
| Snowflake | Celle de votre serveur MCP | Non | [Jeton d'accès programmatique](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp), avec une règle réseau |

**Oui** : Forge se déclare lui-même chez l'éditeur, rien à préparer. **Application à déclarer** : l'administrateur la crée chez l'éditeur, y copie l'adresse de retour que montre le formulaire (`APP_BASE_URL`, puis `/api/tool-servers/callback`), et donne son identifiant à Forge. Un éditeur peut refuser une adresse de retour en `http://localhost`.

L'hôte de chaque serveur se permet dans `.env`. Garder seulement ceux qui servent :

```
MCP_ALLOWED_HOSTS=["mcp.notion.com","mcp.atlassian.com","mcp.trello.com","mcp.linear.app","gitlab.com","mcp.airtable.com","mcp.zapier.com","mcp.slack.com","mcp.asana.com","mcp.dropbox.com","mcp.box.com","mcp.hubspot.com","api.salesforce.com","api.githubcopilot.com"]
```

Les hôtes de connexion connus d'un éditeur (`SIGN_INS`, dans `catalog.py`) sont alors permis pour cet éditeur seulement. Un serveur trouvé ailleurs, dont la connexion est sur un autre hôte, demande que cet hôte soit permis lui aussi.

## Non livrés, visibles des administrateurs

« Compte ou licence » : rien ne peut être essayé sans. « À étudier » : ni la documentation, ni les conditions d'usage n'ont été vérifiées.

| Nom | Famille | État | Ce qu'il faut |
|---|---|---|---|
| Outlook, Microsoft Teams, OneDrive, SharePoint | Communication, fichiers | Compte ou licence | Compte professionnel, accord de l'administrateur, facturation à l'usage ; [Work IQ](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/overview). La connexion n'annonce pas PKCE, que le protocole rend obligatoire |
| BigQuery | Bases de données | Compte ou licence | Projet dans la console Google Cloud ; [serveur officiel](https://docs.cloud.google.com/bigquery/docs/use-bigquery-mcp) |
| SQL Server | Bases de données | Compte ou licence | Licence d'essai |
| MySQL, MariaDB, MongoDB | Bases de données | À étudier | Pilotes et droits de lecture seule. MongoDB a un serveur officiel, qui n'accepte pas de clé fixe |
| INSEE, Eurostat, Banque mondiale | Données publiques | À étudier | Aucun serveur officiel trouvé ; conditions d'usage des API |
| Portails ouverts de Côte d'Ivoire | Données publiques | À étudier | Adresses officielles, licences |

## Ajouter un connecteur

1. Une spec, avec la documentation de l'éditeur vérifiée : adresse, droits, conditions, limites.
2. Côté serveur : un module qui seul parle au service (adresses fixes ou permises, délai, taille, sans redirection), un faux service pour les tests, un secret chiffré côté serveur s'il en faut un, une permission par route.
3. Sa clé dans `ApplicationKey`, son état dans `services/applications.py`, ses mots dans `frontend/src/features/applications/words.ts`.
4. Sa ligne ici, et sa sortie de `PLANNED`.
5. Tests : droits, fuite entre organisations, panne, réponse hostile, journaux.
