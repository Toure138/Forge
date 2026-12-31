# Plan de la spec 055

- **Vérifié le 2026-12-31** : les pages des éditeurs, et chaque adresse fixe répond 401 sans clé. Aucune vraie clé n'a été utilisée.
- **Serveur** : `KEYED` dans `app/applications/catalog.py` ; `GET /applications` rend `keyed`, nul sans `tool_servers:manage`. L'état vient de `tool_servers.state.state_of` pour une adresse déjà ajoutée. Ni table, ni migration, ni appel réseau.
- **Interface** : section « À brancher avec une clé » d'`ApplicationsPanel` ; `Visit.plug` mène à `ToolServersPanel`, qui ouvre `ToolServerForm` rempli.
