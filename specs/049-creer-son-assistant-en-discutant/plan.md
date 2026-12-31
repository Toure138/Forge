# Plan 049

Aucune dépendance nouvelle. Décision : [ADR-0039](../../docs/adr/0039-un-assistant-cree-en-discutant.md).

## Données (migration 0043, réversible)

- `agent_guides` : `(organization_id, user_id)` en clé primaire, `id`, `revision`, `turns jsonb`, `draft jsonb`, `agent_id`, `created_at`, `expires_at`. Clé étrangère vers l'appartenance (cascade) et vers `configured_agents` (cascade). RLS forcé « organisation ET personne ET non échu » ; `forge_app` : SELECT, INSERT, UPDATE, DELETE. CHECK de taille.
- `app_expire_agent_guides(timestamptz)` : `SECURITY DEFINER`, à `forge_expiry`, exécutée par le worker seul.
- Aucun changement pour les agents sans base : rien en base n'en exigeait une.

## Serveur

- `agents/guide/agent.py` : `GuideAgent.next(turns, facts, may_ask)`. Deux fiches lues, jamais exécutées : `AskOne` (question, choix, `gives` : rien, fichier ou photo) et `ProposeAssistant` (nom, description, consignes, source, questions). Après quatre questions, seule la seconde est donnée. Une réponse illisible : un second essai, puis `guide_failed`. Spec du registre `guide` : non listé, prix connu, 4 000 tokens.
- `services/agent_guides.py` : lire, écrire, revenir, créer. La création verrouille la ligne : si `agent_id` est là, elle le rend.
- Routes `/agent-guide`, toutes `configured_agents:create` : `GET`, `POST` (début : rien, une demande, ou `message_id` d'une réponse), `POST /answers`, `POST /back`, `PUT /draft`, `POST /agent`, `DELETE`. Chaque écriture porte `revision` : 409 `guide_changed` sinon. Une réponse et un début avec une demande appellent le modèle, sans connexion tenue, puis écrivent si la révision est la même.
- Niveau : celui de la discussion (`forge_scope`) quand il y en a une ; un modèle permis pour ce niveau.
- Essai : `RagRequest.guide_revision` (discussion « Forge » seulement) ; le serveur relit la fiche et donne ses consignes par la zone `<agent_instructions>` de la 009.
- Agent sans base : `ConfiguredAgentCreate`, le brouillon et `agent_scope_refusal` acceptent zéro base ; sans fichier joint, 409 `agent_needs_file`.

## Interface

- `useAssistantGuide` et `AssistantGuide` dans la discussion : la question et ses choix, puis `AssistantCard` (fiche, « Essayer », « Modifier », « Créer mon assistant »).
- `ForgeConversation` : une demande `make_agent` ouvre le guidage au lieu d'une carte ; « Fais-en un assistant » sous une réponse ; reprise sur l'écran vide.
- Éditeur et discussion d'un agent sans base : « Joignez votre fichier ».

## Conformité constitution

II et III (modèle factice), IV et XII (fiches fermées, zones échappées), V, VI (`lib/api.ts`), X (RLS et test de fuite), XI (la création reprend `configured_agents.create`, droits relus), XIII (compte habituel).
