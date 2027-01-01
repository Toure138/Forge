# Plan de la spec 058

- **P1 Mission** : `search.list_documents` (sans lecteur Drive, donc fichiers déposés seulement, filtrés en SQL par l'appartenance à la base) donne les noms à la route ; `Preparing.files` ; zone `<files>` dans `prepare_messages`, coupée pour tenir dans `PREPARE_BYTES` après le plan précédent. Invites `v6`, `web-v3`, `services-v3`.
- **P2 Questions** : `_prepare` garde les questions refusées par `already_asked` et les rend s'il n'obtient aucun plan.
- **P3 Renvoyer** : `TryAgain` (interface), sous l'erreur. `useChat.dropLast` et `useMission.dropLast` retirent l'échange raté. Une conversation dont le modèle est fixe repart à neuf avec l'autre modèle et les mêmes bases ou la même application ; avec des fichiers joints, seul « Réessayer » est offert. « Forge » garde sa discussion : le modèle y est propre à chaque message.
- **P4 Mots et appels** : `ExternalCall`, `ToolServerPicker`, `lib/forge.ts`, `lib/knowledgeBases.ts`.
- **P5 Application nommée** : `NamedApplication`, avec `listToolServerChoices` ; comparaison sans accents ni casse, sur des mots entiers.

Tables, droits et routes : inchangés.
