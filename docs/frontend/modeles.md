# Modèles

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Modèles (specs 003 et 004)
- **Codes d'erreur des modèles**, un message chacun dans `lib/errors.ts` : `model_not_allowed`, `conversation_model_fixed`, `conversation_model_unavailable`, `default_model_unavailable`, `no_usable_model`, `model_unavailable` (seul à nommer le modèle, par `{ model }`, nom venu du `metadata`), `model_not_available` et `invalid_model_rules` (écran Modèles), et depuis la 004 `model_not_confidential`, `conversation_model_not_confidential`, `no_confidential_model`.
- **`StreamEvent` validé** : un `metadata` sans `model` valide est ignoré en entier ; un `error` sans code ou au code inconnu est lu comme `agent_error`. Depuis la 004, `step`, `notice` et `final` sont reconstruits sans champ inconnu ; un événement mal formé (une seule citation mal formée suffit) est ignoré en entier.
- **Chat** : `model_id` n'est envoyé qu'au premier message d'une conversation ; ensuite « Modèle : … · … » est affiché et le sélecteur disparaît. « Nouveau » recharge les modèles utilisables. Le serveur décide (`decide()`) : l'interface ne fait que proposer la liste qu'il renvoie.
- **Colonne confidentielle** (`ModelsPanel`) : une case « Permis pour les bases confidentielles » par modèle **autorisé du brouillon**. Permettre un modèle dont `data_destination` n'est pas `platform` ouvre d'abord un avertissement (`role="alertdialog"`, Échap pour annuler) ; rien ne change avant la confirmation. Un modèle local ajouté aux autorisés est précoché ; un modèle retiré des autorisés perd sa case et n'est jamais envoyé dans `confidential_model_ids`. Le `PUT` envoie toujours `confidential_model_ids` (le corps fait foi côté serveur).
- **Automatique** (spec 038) : `AUTOMATIC_AGENT` n'existe que dans la liste de l'écran. Rien n'est envoyé sans la réponse de `POST /choices` ; la conversation s'ouvre avec un `Opening`, et son premier message part par `Composer` (`first`). Un refus rend toujours le texte au champ.
- **Rangs** : un modèle retiré des autorisés quitte ses rangs dans le brouillon ; `ranks` est toujours envoyé.
- **Tests** : tout test qui affiche le chat avec `agents:use` simule `GET /api/agents/assistant/models`, et avec `configured_agents:use`, `GET /api/configured-agents` (sinon la garde « requête non simulée » le fait échouer). jsdom ne simule pas les flèches d'un `<select>` natif ni d'un groupe radio : on teste l'ordre de tabulation et le choix sur le contrôle focalisé.
- **Aucune image distante** (l'avatar Google n'est pas affiché).
