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
| `tool_server` | Serveurs de l'organisation | Serveurs MCP tiers, trouvés dans le registre officiel ou par leur adresse | Ceux ouverts par l'administrateur | Outils ouverts un par un ; ressources et consignes comptées, jamais lues | Oui | Registre : voir la [revue 054](../specs/054-registre-mcp/review.md). Serveur : non | Hôte permis par `MCP_ALLOWED_HOSTS` |

## Non livrés, visibles des administrateurs

« Prévu » : une spec est décidée. « Compte nécessaire » : rien ne peut être essayé sans un compte ou une licence. « À étudier » : ni la documentation, ni les conditions d'usage n'ont été vérifiées. Aucun serveur MCP officiel n'est supposé exister.

| Nom | Famille | État | Ce qu'il faut |
|---|---|---|---|
| BigQuery, Snowflake, SQL Server | Bases de données | Compte nécessaire | Compte ou licence d'essai |
| MySQL, MariaDB, MongoDB | Bases de données | À étudier | Pilotes et droits de lecture seule |
| INSEE, Eurostat, Banque mondiale | Données publiques | À étudier | Conditions d'usage des API |
| Portails ouverts de Côte d'Ivoire | Données publiques | À étudier | Adresses officielles, licences |
| OneDrive, SharePoint, Dropbox, Box | Fichiers | Compte nécessaire | Application déclarée chez l'éditeur |
| Outlook, Microsoft Teams, Slack | Communication | Compte nécessaire | Idem |
| Notion, Jira, Confluence, Linear, Trello, Asana, GitHub, GitLab | Travail collaboratif | Compte nécessaire | Idem |
| Airtable, HubSpot, Salesforce, Odoo, n8n, Make, Zapier | Gestion et automatisation | Compte nécessaire | Idem |

## Ajouter un connecteur

1. Une spec, avec la documentation de l'éditeur vérifiée : adresse, droits, conditions, limites.
2. Côté serveur : un module qui seul parle au service (adresses fixes ou permises, délai, taille, sans redirection), un faux service pour les tests, un secret chiffré côté serveur s'il en faut un, une permission par route.
3. Sa clé dans `ApplicationKey`, son état dans `services/applications.py`, ses mots dans `frontend/src/features/applications/words.ts`.
4. Sa ligne ici, et sa sortie de `PLANNED`.
5. Tests : droits, fuite entre organisations, panne, réponse hostile, journaux.
