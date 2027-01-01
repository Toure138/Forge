# Plan de la spec 057

- **P1 `app/tool_servers/portable.py`** : `portable_schema` réécrit un schéma. `$ref` locales écrites sur place (2 000 nœuds au plus, aucune boucle), `oneOf` en `anyOf`, `allOf` fusionné, `const` en `enum`, liste de types en `anyOf`, `additionalProperties: {}` en `true`. Le reste est omis. `NotPortable` sinon.
- **P2 Usages** : `catalog.usable` (acceptation et longueurs), `ExternalTools` (assistant), `mission_services` et `arguments` (missions ; `anyOf` suivi). L'empreinte reste celle du texte d'origine : aucune approbation existante ne change, aucune migration.
- **P3 Limites** : `ToolLimits.max_open_chars` ; 409 `open_tools_too_long` à l'ouverture.
- **P4 Gemini** : `langchain-google-genai` exige, sous la racine, toute propriété sans valeur par défaut. `_Gemini` (`core/llm/factory.py`) envoie les outils `ext_` dans `parameters_json_schema`, que l'API Gemini lit tel quel. Les outils de Forge ne changent pas.
- **P5 Interface** : `ToolServersPanel`, `ToolList` ; `Wish.serverId` d'« Applications » jusqu'à `useToolServerChoices`.

Droits, tables et routes : inchangés.
