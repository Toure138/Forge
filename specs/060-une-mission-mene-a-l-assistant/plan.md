# Plan de la spec 060

- **Backend** : `PrepareMission.assistant`. Vrai, `checked` rend « impossible » avec `MissionPlan.assistant`, quoi que le modèle ait écrit d'autre. `MissionView.assistant`. Consignes de préparation en nouvelle version, et celles qui en dérivent.
- **Interface** : `MissionView.assistant` dans `api.ts`. `ToMake` sous la demande. Hors de « Forge », la demande passe par `createDraftMemory` (`askMaking`), comme les fichiers d'« Applications » ; `ForgeConversation` la prend une fois la création en cours relue.
- **Sécurité** : le champ n'est qu'un oui/non. La demande est celle de la personne, jamais un texte du modèle. Le serveur garde la permission `configured_agents:create`.
- **ADR** : aucun.
