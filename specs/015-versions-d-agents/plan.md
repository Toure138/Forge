# Plan technique : spec 015 — Versions, brouillon, duplication et questions suggérées

## Résumé de l'approche

La ligne `configured_agents` et ses bases restent **la version publiée** : listes, droits et messages la lisent comme aujourd'hui, en une instruction (H2 vérifiée : `run_configuration`). Deux tables s'ajoutent : les versions gardées et le brouillon. L'essai est une conversation rattachée au brouillon par une clé en cascade : supprimer le brouillon supprime l'essai, dans la même instruction et sans droit de plus.

## Conformité constitution

- **VII (simplicité)** : aucune dépendance ; aucun lecteur de l'agent publié ne change de requête.
- **X (isolation)** : `organization_id`, RLS forcée, politique et droits dans la migration 0024 ; tests de fuite.
- **XI (privilèges)** : aucune permission nouvelle. Toutes les actions passent par `require_agent("agent:manage")` . Bases relues avec les droits du moment.
- **XII (non fiable)** : une question suggérée n'entre ni dans `RunConfiguration`, ni dans un graphe ; texte React.
- **ADR** : ADR-0024 (la version publiée reste la ligne de l'agent ; l'essai suit son brouillon).

## Données (migration `0024_agent_versions`)

- `configured_agents` : `version integer NOT NULL DEFAULT 1 CHECK (>= 1)`, `suggested_questions text[] NOT NULL DEFAULT '{}'` (`CHECK` : 4 au plus, aucune nulle, 600 caractères en tout ; le schéma vérifie chacune). `UPDATE` de ces deux colonnes à `forge_app`.
- `configured_agent_versions` : clé (`agent_id`, `number`), le contenu, `knowledge_base_ids uuid[]` **sans clé étrangère** (une base supprimée reste reconnaissable), `changed_fields text[]`, `published_at` ; cascade depuis l'agent. Droits : `SELECT, INSERT, DELETE` (une version ne se modifie jamais).
- `configured_agent_drafts` : clé `agent_id`, unique (`organization_id`, `agent_id`), le contenu, `revision uuid`, `updated_at` ; cascade depuis l'agent. Droits : `SELECT, INSERT, UPDATE` du contenu, `DELETE`.
- `conversations.trial_agent_id uuid` : clé (`organization_id`, `trial_agent_id`) vers `configured_agent_drafts` en `ON DELETE CASCADE` ; unique ; `CHECK` : `agent_name = 'configured'` et `configured_agent_id` nul. Un essai n'est donc **jamais trouvé** comme conversation de l'agent. `forge_app` ne peut pas la modifier.
- `app_expire_conversations` redéfinie, même signature : plus les essais de 24 heures ou plus ; `SELECT (trial_agent_id)` à `forge_expiry`.
- Reprise : version 1 de chaque agent existant (`NO FORCE` le temps de la copie, comme 0021).
- Descente : essais supprimés, colonnes et tables retirées, fonction de 0022.

## Contrat API (`schemas/configured_agents.py` ↔ `lib/api.ts`)

| Route | Droit | Effet |
|---|---|---|
| `PATCH /configured-agents/{id}` | `agent:manage` | **Partage avec l'organisation seulement**, aussitôt ; tout autre champ : 422 |
| `PUT …/{id}/draft` | `agent:manage` | Enregistre le contenu entier ; `{version, revision}` = l'état ouvert ; efface l'essai |
| `DELETE …/{id}/draft` | `agent:manage` | Abandonne |
| `POST …/{id}/publish` | `agent:manage` | Publie `{version, revision}` |
| `GET …/{id}/draft/models`, `POST …/{id}/draft/stream`, `DELETE …/{id}/draft/trial` | `agent:manage` | Modèles de l'essai, message d'essai, « Recommencer » |
| `GET …/{id}/versions`, `GET` et `DELETE …/{id}/versions/{n}`, `POST …/{id}/versions/{n}/restore` | `agent:manage` | Liste, lecture seule, suppression, retour au brouillon |
| `POST …/{id}/duplicate` | `agent:manage` (qui exige déjà `configured_agents:create`) | Copie, 201 |

- `ConfiguredAgentDetail` gagne `version`, `suggested_questions` et `draft` (ou nul). `ConfiguredAgentSummary` gagne `suggested_questions` et `has_draft` (vrai pour le propriétaire seulement). `ConfiguredAgentCreate` accepte `suggested_questions`. `ConfiguredAgentAdminItem` ne change pas.
- Refus : 409 `draft_changed`, `nothing_to_publish`, `version_published`, `no_knowledge_base_left` ; 404 `draft_not_found`, `version_not_found`. Le refus de la porte vient avant : il est le même avec ou sans brouillon.
- Audit : `agent.published` (`version`, `fields`), `agent.duplicated` (`copy_id`) ; `agent.updated` reste lisible pour les anciennes entrées. `agent.run` porte `agent_version` : un numéro, ou `trial`.

## Services

- `services/agent_drafts.py` (nouveau) : enregistrer, abandonner, publier, revenir, versions, dupliquer. `services/configured_agents.py` garde la porte, la lecture, la création, le partage et les départs. Verrous inchangés : adhésion, agent `FOR UPDATE`, puis brouillon, puis essai.
- **Enregistrer** : une base ajoutée (ni publiée, ni déjà au brouillon) doit être lisible. Le modèle n'est vérifié qu'à la publication : son refus est audité, un enregistrement ne l'est jamais. Sans brouillon et sans différence : rien n'est écrit. `revision` neuve à chaque enregistrement : jamais deux fois la même, même après un abandon.
- **Publier** : bases supprimées retirées ; au moins une ; les ajoutées lisibles ; modèle vérifié **même inchangé** (FR-8) ; mise à jour de l'agent, version suivante, brouillon supprimé, 20 versions gardées, une seule transaction.
- **Deux publications simultanées** : le verrou de l'agent les met l'une après l'autre ; la seconde voit `version` changée.
- `assign_owner` et `release_person` suppriment le brouillon ; la cascade emporte l'essai d'une autre personne (les clés étrangères passent outre la RLS).

## Essai

- `run_configuration(..., draft=True)` lit le brouillon et sa `revision`. `RunAgent.trial` change la clé de la conversation. Un premier message supprime l'essai précédent, tient le brouillon (`FOR KEY SHARE`, même `revision`, sinon 409 `draft_changed`) puis crée la conversation.
- `conversations.visible()` exclut les essais : historique, fichiers, exports et courriels répondent 404. Seules l'ouverture d'une citation et les aperçus d'images acceptent un essai (`readable()`).
- Suite d'un essai effacé : `conversation_not_found`, ou fin « conversation supprimée » de la 014 pour une réponse en cours.

## Frontend

- `AgentForm` : « Enregistrer » enregistre le brouillon ; « Publier » et le menu « Autres actions » (Essayer, Versions, Dupliquer, Abandonner) l'accompagnent. Étape « Questions » dans « Présentation ». État : « Brouillon non publié ».
- `AgentTrial.tsx` : `ConversationLayout` sur la cible `trial` de `useChat`, sans fichier, export ni courriel. `AgentVersions.tsx` : liste et lecture seule.
- `SuggestedQuestions.tsx` : boutons au début d'une conversation, d'un essai et dans l'aperçu ; un clic remplit le champ par `Composer` et lui donne le focus.
- Aucune phrase d'aide de plus que celles imposées par la spec (FR-11, FR-17).

## Risques

- Les tests de la 009 qui modifiaient par `PATCH` passent par un assistant de test « enregistrer puis publier ».
- La cascade depuis `configured_agent_drafts` traverse la RLS de l'auteur : prouvé par un test (Alice désigne, l'essai de Carole disparaît).
