# Connecteur Drive

Détail des conventions du backend. Les règles essentielles sont dans `backend/CLAUDE.md`.

## Connecteur Drive (spec 006, ADR-0007)
- **Hôtes de Google** : nommés seulement sous `app/drive/` et dans `app/auth/google.py` (`tests/test_single_model_path.py::test_only_the_drive_package_calls_google_hosts`). Tout passe par `GoogleOnlyTransport`.
- **Tables personnelles** : `drive_connections` et `drive_authorization_requests` n'ont pas d'`organization_id` ; RLS forcé sur `app_current_user()`. Troisième catégorie du test `test_every_table_is_global_or_org_protected`, avec les tables globales et celles d'organisation. Aucune requête d'organisation ne les joint.
- **Jetons** : jeton de rafraîchissement chiffré, jetons d'accès en mémoire du processus seulement. Jamais dans un journal, une réponse ni une exception.
- **Lire un document Drive** : `drive_access.readable_passages` (une question) ou `FileAccess.may_read` (un fichier). `search.search` sans `DriveReader` ne rend **aucun** passage Drive : c'est le défaut voulu. Les connexions à la base sont rendues avant tout appel à Google.
- **Analyste** (*012*) : `services/document_access.py` réunit la liste, la recherche et la lecture d'une personne ; il passe toujours par `drive_access`. Bornes : 200 fichiers et 20 s pour préparer, 1 fichier et 5 s avant chaque lecture, 20 fichiers et 10 s avant puis après la rédaction. Un doute exclut. L'avis `drive_may_be_missing` dépend de la seule présence d'un dossier branché, jamais d'un document exclu.
- **Worker** : tâches de contenu d'abord, puis un branchement. Toute écriture d'une synchronisation passe par `_Lease.write()`, qui abandonne si le bail a changé. Les droits du titulaire sont relus avant chaque téléchargement. Un refus sur un fichier (404, ou 403 dont la raison est dans la liste fermée de `client.py`) n'est pas une panne ; tout autre 403 (quota, réglage de Google, raison absente ou inconnue) en est une : retardée, jamais une suspension. Un contenu que Google ne donne pas reste l'erreur de ce fichier.
- **Journaux** : jamais de nom, de chemin, d'adresse ni de jeton. Les six champs `drive_*` du journal d'usage sont pour l'opérateur : `audit.OPERATOR_ONLY_DETAILS` les retire de `GET /organization/audit`.
- **Tests** : fixture `drive_world` (le `kb_world` plus Frank, un faux Drive et des dossiers de référence), `world.connect_drive(person)`, `world.mount(kb, folder, by)`, `world.sync()` ; `tests/fakes/google.py` et `tests/fakes/drive.py` (`fail(...)` simule une panne, `requests` garde tout ce que Google reçoit) ; corpus fictif `tests/corpus/drive/`.

## Envoi d'un résultat vers Google (spec 022, ADR-0018)
- **Autorisation à part** : `drive_export_connections` (personnelle, RLS forcé sur `app_current_user()`, aucun droit pour `forge_worker`), portée `drive.file` seulement. Elle ne se mélange jamais avec `drive_connections` : la charge chiffrée porte son but, un chiffré de l'une ne s'ouvre pas dans l'autre. En base, le statut est `connected` ; l'API dit `active`.
- **Seulement des créations** : `app/drive/export.py` crée un Doc (HTML écrit par Forge, converti par Drive) ou un Sheet (valeurs, jamais `formulaValue`). Aucune lecture, mise à jour, suppression, partage ni dossier. Aucun nouvel essai automatique.
- **Ordre** : tous les refus (sceau, exécution, réglage, confidentialité, droits relus, autorisation, envoi en cours) avant tout appel à Google, transaction validée et relâchée avant l'appel.
- **Journaux** : `result_exports` et l'entrée `workflow_run.result_exported` ne gardent ni titre, ni contenu, ni identifiant ou lien du fichier, ni nom de document.
