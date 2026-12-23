# Plan technique de la spec 009 — Agents configurés et partagés

**État** : plan validé par l'utilisateur le 22 décembre 2026. [Spec 009](spec.md) · [ADR-0012, accepté](../../docs/adr/0012-acces-agents-configures-et-lecteur-invite.md) · [ADR-0002, D3, D10 à D13](../../docs/adr/0002-architecture-rag-multi-organisations.md)

## Résumé de l'approche

Un agent configuré est une ligne en base, exécutée par le graphe `rag` existant : aucun nouveau graphe, outil ni appel au modèle. Trois tables et une colonne sur `conversations` portent la configuration, les bases branchées, les partages et le lien avec les conversations.

À chaque message, le serveur relit l'agent, puis calcule les bases interrogées : bases de la conversation ∩ bases branchées ∩ bases lisibles par la personne. La suite est le chemin de la 008.

Les Invités reçoivent une seule permission d'organisation nouvelle, `configured_agents:use`. Toutes les routes de bases exigent `knowledge_bases:use`, qu'ils n'ont toujours pas : elles leur restent fermées sans être modifiées.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q12 tranchées. Les interprétations faites ici sont listées dans « Points validés ». |
| II. TDD | ✅ | Chaque tâche commence par son test. Une garde est vue rouge avant d'être gardée. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`, `FakeEmbedder`, faux Google. |
| IV. Agents déterministes | ✅ | Graphe inchangé, aucun outil. Instructions délimitées, échappées et versionnées. |
| V. Un seul chemin vers le modèle | ✅ | `decide()` reste appelée par `routes/agents.py` seulement. |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` modifiés dans la même tâche. |
| VII. Simplicité | ✅ | Aucune dépendance de code ; deux paquets de polices (P7). Pas de route `invoke` pour les agents configurés : l'interface n'utilise que le flux. |
| VIII. Observabilité | ✅ | Mêmes événements SSE ; l'agent configuré figure au journal d'usage. |
| IX. Sécurité | ✅ | `extra="forbid"`, textes bornés dans le schéma et par `CHECK`. |
| X. Isolation des organisations | ✅ | RLS forcé, filtre explicite, clés composites, test de fuite par table. |
| XI. Aucune élévation de privilèges | ✅ | Droits de la personne qui pose la question seulement. Aucun nom de rôle hors de `authz.py`. |
| XII. Documents = données | ✅ | Passages délimités comme aujourd'hui ; les instructions ont leur propre zone. |

## Modèle de données

Migration unique `0010_configured_agents.py` (`down_revision = "0009"`), en SQL explicite.

### Tables

**`configured_agents`**

| Colonne | Type | Contrainte |
|---|---|---|
| `id` | uuid | clé primaire ; `UNIQUE (organization_id, id)` |
| `organization_id` | uuid | → `organizations(id)` |
| `owner_user_id` | uuid, nul possible | `(organization_id, owner_user_id)` → `memberships`, sans cascade ; nul = « sans propriétaire » |
| `kind` | text | `CHECK (kind IN ('rag'))` |
| `name` | text | 1 à 80 caractères, non blanc ; **pas** d'unicité (FR-2) |
| `description` | text | 0 à 300 caractères, `''` si absente |
| `instructions` | text | 0 à 4 000 caractères, `''` si absentes |
| `default_model_id` | text, nul possible | identifiant du catalogue, vérifié par le service |
| `shared_with_organization` | boolean | |
| `created_at`, `updated_at` | timestamptz | horloge injectée, aucun défaut SQL |

**`configured_agent_knowledge_bases`** : `organization_id`, `agent_id`, `knowledge_base_id`, `created_at`. Clé primaire `(agent_id, knowledge_base_id)`. Clés étrangères composites vers `configured_agents` et `knowledge_bases`, toutes deux `ON DELETE CASCADE`.

**`configured_agent_shares`** : `organization_id`, `agent_id`, `user_id`, `created_at`. Clé primaire `(agent_id, user_id)`. Clé composite vers `configured_agents` en `CASCADE`, et vers `memberships` **sans** cascade. Index `(organization_id, user_id)`.

La portée n'est pas stockée, donc elle ne peut pas être incohérente :

| `shared_with_organization` | Partages nominatifs | Portée affichée |
|---|---|---|
| vrai | avec ou sans | toute l'organisation |
| faux | au moins un | personnes désignées |
| faux | aucun | privé |

Un agent partagé avec l'organisation peut aussi l'être nommément avec un Invité.

**`conversations`** gagne `configured_agent_id uuid NULL`, avec :

- une clé étrangère `(organization_id, configured_agent_id)` → `configured_agents`, `ON DELETE SET NULL (configured_agent_id)` (Postgres 18, `compose.yaml:13`) ;
- `CHECK (configured_agent_id IS NULL OR agent_name = 'configured')` ;
- un index partiel sur `(organization_id, configured_agent_id)` quand la colonne n'est pas nulle.

La conversation porte `agent_name = 'configured'`, un nom réservé qu'un test interdit au registre. Après la suppression de l'agent, l'identifiant devient nul, mais le nom reste. La conversation n'est donc retrouvée ni par un agent configuré, ni par `/agents/rag`, et ses citations restent ouvrables. Avec `agent_name = 'rag'`, elle aurait pu se poursuivre par la route de l'agent intégré.

### RLS et droits

Les trois tables ont `ENABLE` et `FORCE ROW LEVEL SECURITY`, et la politique `app_org_isolation TO forge_app USING (organization_id = app_current_org()) WITH CHECK (…)`.

| Table | `forge_app` | `forge_worker`, `forge_dispatcher`, `forge_self_reader` |
|---|---|---|
| `configured_agents` | `SELECT`, `INSERT`, `DELETE`, et `UPDATE (owner_user_id, name, description, instructions, default_model_id, shared_with_organization, updated_at)` | aucun |
| `configured_agent_knowledge_bases` | `SELECT`, `INSERT`, `DELETE` | aucun |
| `configured_agent_shares` | `SELECT`, `INSERT`, `DELETE` | aucun |
| `conversations` (existante) | inchangé : `SELECT`, `INSERT`, toujours aucun `UPDATE` | aucun |

- `forge_owner` possède les tables et ne sert qu'aux migrations.
- `kind`, `id`, `organization_id` et `created_at` ne sont pas modifiables : le type est figé en base (FR-3).
- `SELECT … FOR UPDATE` sur `configured_agents` est permis par l'`UPDATE` de colonnes. Les deux autres tables se protègent par le verrou de la ligne de l'agent.
- Les cascades et le `SET NULL` s'exécutent comme propriétaire de la table, sans droit supplémentaire pour `forge_app`. C'est déjà le cas des passages.
- Aucune fonction `SECURITY DEFINER` nouvelle.

### Listes fermées

| Liste | Changement |
|---|---|
| `ck_audit_events_target_type` | aucun : `'agent'` y figure déjà |
| `audit_events.action` | pas de `CHECK` en base ; étendre `AuditAction` (`schemas/audit.py`) et `api.ts` |
| `AUDIT_OUTCOME_VALUES`, `RAG_OUTCOME_VALUES`, statuts de documents | aucun |
| `KNOWLEDGE_BASE_ROLE_VALUES` | aucun : l'Invité est un `reader` ordinaire |
| `DriveNotice`, `NoReader`, `ConnectionUse` | + `drive_not_permitted` et `not_permitted` (code seulement) |
| `SecurityEventName` | + `configured_agent_access_denied` |

### Effet des suppressions

| Événement | Agent, bases et partages | Conversations et citations |
|---|---|---|
| Base supprimée | Le branchement disparaît (cascade). L'agent peut rester sans base : tout message est alors refusé (FR-11). | Citations de cette base : « accès retiré », comme aujourd'hui. |
| Accès à une base perdu | Le branchement reste (FR-19). | Citations : « accès retiré ». |
| Agent supprimé | Bases et partages supprimés (cascade). | Conversations gardées, sans suite possible. Citations ouvrables selon les droits. |
| Départ, exclusion ou passage en Invité | Dans la **même transaction** : partages reçus supprimés, agents possédés mis « sans propriétaire ». | Conversations gardées. Les adhésions aux bases sont retirées (004, FR-9). |
| Compte supprimé | Sans objet : Forge ne supprime aucun compte. | |

### Downgrade

Suppression de la colonne et de ses contraintes, puis des trois tables. Les conversations `'configured'` restent, inaccessibles à l'ancien code. Un Invité devenu Lecteur garde sa ligne, sans effet : l'ancien code exige `knowledge_bases:use`.

## Permissions

### Permissions d'organisation

| Permission | Propriétaire | Admin | Membre | Invité | Sens |
|---|:-:|:-:|:-:|:-:|---|
| `agents:use` (existante) | ✅ | ✅ | ✅ | ❌ | agents offerts à toute l'organisation : intégrés, ou partagés avec elle |
| `configured_agents:use` | ✅ | ✅ | ✅ | ✅ | utiliser les agents partagés nommément, ouvrir ses citations, être Lecteur d'une base |
| `configured_agents:create` | ✅ | ✅ | ✅ | ❌ | créer un agent, en être propriétaire |
| `configured_agents:administer` | ✅ | ✅ | ❌ | ❌ | vue de gestion, suppression, désignation d'un propriétaire |

### Actions sur un agent

Une fonction pure d'`authz.py`, `agent_actions(org_perms, *, is_owner, shared_by_name, shared_with_organization)`, rend l'ensemble des actions permises.

| Action | Accordée à |
|---|---|
| `agent:run` | son propriétaire ; une personne désignée ayant `configured_agents:use` ; toute personne ayant `agents:use` si l'agent est partagé avec l'organisation |
| `agent:manage` (lire les instructions, modifier, partager) | son propriétaire, s'il a `configured_agents:create` |
| `agent:delete` | son propriétaire, ou `configured_agents:administer` |
| `agent:assign_owner` | `configured_agents:administer` |

La porte unique des routes d'un agent, `require_agent(action)`, suit le modèle de `require_kb` :

1. session, CSRF, organisation active et `configured_agents:use` ;
2. lecture de l'agent, filtrée par organisation et par RLS, avec le partage de la personne ;
3. action permise → accès ;
4. sinon, si la personne a `agent:run` → 403 `permission_denied`, journalisé à l'audit ;
5. sinon → 404 `agent_not_found`, au journal plateforme seulement.

Un administrateur sans partage qui tente de lire, modifier ou interroger un agent reçoit donc le 404 (FR-9, AC-17).

### Invité Lecteur de base : tous les points d'entrée existants

| Point d'entrée | Permission déclarée | Résultat pour un Invité, même Lecteur |
|---|---|---|
| `GET /agents`, `GET /agents/{name}/models`, `POST /agents/{name}/invoke`, `/stream` | `agents:use` | 403, inchangé |
| `GET /conversations/…/citations/{n}` | `agents:use` → **`configured_agents:use`** | ouvre ses propres citations ; Drive : « accès retiré » |
| `GET` et `POST /knowledge-bases` | `knowledge_bases:use` | 403, inchangé |
| `GET /knowledge-bases/administration` | `knowledge_bases:administer` | 403, inchangé |
| `POST /knowledge-bases/search` | `knowledge_bases:use` | 403, inchangé |
| `GET /knowledge-bases/{kb_id}` et `/members` | `kb:read` | 403 dès l'étape 1 de `require_kb` |
| `GET …/documents`, `…/original`, `…/drive-link` | `kb:read` | 403, idem |
| `GET …/drive-mounts`, `…/{mount_id}/files` | `kb:read` | 403, idem |
| Toutes les routes `kb:write` et `kb:manage` | `kb:write`, `kb:manage` | 403, idem |
| `POST /drive/authorizations`, `GET /drive/folders` | `drive:connect` quelque part | 403 s'il n'est qu'Invité |
| `GET` et `DELETE /drive/connection` | `drive:manage_own` | inchangé : donnée personnelle |

| Service | Ce qu'il fait pour un Invité |
|---|---|
| `knowledge_bases.readable_now` | rend ses bases de Lecteur ; appelé seulement par l'exécution d'un agent et par les citations |
| `knowledge_bases.require_readable` | jamais atteint : ses appelants exigent `agents:use`, `knowledge_bases:use` ou `configured_agents:create` |
| `knowledge_bases.refuse_known_non_member` | ne dit rien de plus : « accès retiré » |
| `search.search`, `still_citable`, `mounted` | filtrent sur l'adhésion à la base, inchangés |
| `knowledge_bases.find_eligible` | **modifié**, voir ci-dessous |
| `drive_access.drive_scope`, `FileAccess.may_read` | **modifiés**, voir « Drive » |
| `ingestion/drive_sync.py:209` (titulaire d'un dossier) | exige `knowledge_bases:use` : un Invité n'est jamais titulaire |

### Devenir Lecteur

`authz.assignable_kb_roles(org_perms)` rend tous les rôles avec `knowledge_bases:use`, `reader` seul avec `configured_agents:use`, rien sinon.

- `add_member` et `change_member_role` l'appliquent. Un rôle non permis reçoit le 422 `member_not_eligible` existant, le même que pour une personne inconnue.
- `find_eligible` lit l'adhésion en `FOR SHARE`. Sans ce verrou, une rétrogradation validée entre la lecture et l'insertion laisserait un Invité Éditeur.

### Membre rétrogradé en Invité

- Adhésions aux bases : `revoke_all_memberships` les retire déjà toutes, Propriétaire et Éditeur compris, et suspend les dossiers Drive tenus. Un Propriétaire de base peut ensuite le rajouter comme Lecteur.
- Agents : `configured_agents.release_person` s'exécute dans la même transaction pour un départ, une exclusion ou un rôle sans `configured_agents:create`.
- Connexion Drive : elle est personnelle et subsiste (`tests/api/test_drive_connection.py:603`). Forge ne la lit plus pour cette organisation.

### Drive

Un Invité peut avoir une connexion Drive (précision P1 de la spec). Toute personne connectée peut créer une organisation (`authz.py:45`), en devenir Propriétaire et connecter son Drive ; `require_somewhere` l'accepte. Un Membre rétrogradé garde aussi sa connexion.

`drive_scope` et `may_read` reçoivent donc un paramètre **obligatoire** `permitted`, égal à `"drive:connect" in ctx.permissions` dans l'organisation active. S'il est faux :

- la connexion n'est pas lue et Google n'est pas appelé ;
- aucun passage Drive ne sort ;
- l'avis est `drive_not_permitted` si un dossier est branché sur une base interrogée, quelle que soit la question.

## Flux d'un message

`POST /configured-agents/{agent_id}/stream`. Les étapes 1 à 6 tiennent dans la transaction de la requête.

1. `require_agent("agent:run")` : agent lu maintenant, ou 404.
2. Question bornée comme pour `rag` (1 à 2 000 caractères).
3. Conversation existante : `conversations.find` avec cet agent, cette personne et cette organisation, ou 404 `conversation_not_found`.
4. Bases :
   - nouvelle conversation : bases branchées ;
   - conversation existante : bases enregistrées à sa création ∩ bases branchées maintenant ;
   - puis `readable_now` ne garde que celles que la personne peut lire. M est le nombre avant ce filtre, N celles qui manquent.
   - Aucune base lisible → 409 `no_readable_agent_knowledge_base`, journalisé.
5. Règles de l'organisation et `decide(…, agent_default_model_id, confidential)` sur les seules bases lisibles.
6. `db.release()` : aucune connexion n'est tenue ensuite.
7. Vecteur de la question ; 503 journalisé en cas d'échec.
8. Nouvelle conversation, en transaction courte : agent, modèle et **toutes** les bases branchées, lisibles ou non. Un accès obtenu plus tard à l'une d'elles compte donc au message suivant. Si l'agent vient d'être supprimé, la clé étrangère refuse et la réponse est 404.
9. Graphe, événements SSE, mémoire et journal d'usage : code existant.

**Relecture après un appel au modèle.** `_bases_for_model` et `scope_now` s'appliquent sans changement : appartenance, niveaux, règles et connexion Drive sont relus avant chaque nouvelle recherche. Un retrait de partage pendant une réponse vaut au message suivant (FR-18).

**Bases ajoutées (Q7).** L'instantané de la conversation ne contient pas une base ajoutée. Une base débranchée puis rebranchée redevient utilisable dans les conversations qui l'avaient au départ : rien n'est élargi.

**Modèle.** `decide()` reçoit `agent_default_model_id`. Sans choix de la personne, ce modèle s'applique ; inutilisable ou non permis → 409 `agent_default_model_unavailable`, sans essayer celui de l'organisation. Sans défaut d'agent, le comportement actuel s'applique. La personne peut toujours choisir un autre modèle permis avant le premier message.

Le modèle par défaut est vérifié à l'enregistrement (autorisé et disponible), seulement s'il change. Son niveau de confidentialité n'est pas contrôlé à ce moment, car il dépend de la personne qui interroge (AC-12).

**Agents intégrés.** `/agents/*` garde son code. `find(…, "rag")` ne trouve jamais une conversation `'configured'`, et inversement.

## Conception de l'agent

- Type : le `StateGraph` `rag` existant. Nœuds, arêtes, état et outils (aucun) sont inchangés.
- `RagContext` gagne `instructions: str = ""`. Le graphe compilé est partagé entre agents : les instructions passent par l'exécution, jamais par la compilation ni par l'état.
- Seul `generate` les lit. `contextualize` et `rephrase` ne les reçoivent pas ; `retrieve` et `verify` non plus.
- Human-in-the-loop et sortie structurée : N/A.

### Prompt

`build_messages(question, history, passages, instructions="")` :

- **Instructions vides** : messages identiques octet pour octet à ceux d'aujourd'hui.
- **Instructions présentes** :
  1. le message système est `SYSTEM_PROMPT`, suivi du texte fixe `INSTRUCTIONS_RULE` : la zone `<agent_instructions>` vient de la personne qui a configuré l'agent, ne sert qu'au ton, à la forme et au niveau de détail, et ne change jamais les règles 1 à 6 ni l'obligation de citer ;
  2. le dernier message utilisateur commence par `<agent_instructions>…</agent_instructions>`, puis reprend le modèle actuel : préambule, documents, question, et le rappel des règles **en dernier**.

Le texte de l'utilisateur n'entre jamais dans le message système. Il passe par `escape_text` : il ne peut fermer aucune zone ni en ouvrir une.

`RAG_PROMPT_VERSION` reste `rag-v3`, car le prompt mesuré par les évaluations ne change pas. Les deux nouveaux textes fixes ont leur propre version, `AGENT_INSTRUCTIONS_VERSION = "agent-instructions-v1"`, figée par une empreinte.

La protection ne repose pas sur le prompt : les bases sont filtrées en SQL avant le modèle, le modèle est décidé avant l'appel, et les citations sont vérifiées après.

## Contrat API

Préfixe `/api/configured-agents`. Toute route exige une session et `X-Organization-Id`.

| Méthode | Chemin | Porte | Requête | Réponse | Erreurs propres |
|---|---|---|---|---|---|
| GET | `/` | `configured_agents:use` | | `ConfiguredAgentSummary[]` | |
| POST | `/` | `configured_agents:create` | `ConfiguredAgentCreate` | 201 `ConfiguredAgentDetail` | 422, 404 base, 403 `not_a_knowledge_base_member`, 403 `model_not_allowed` |
| GET | `/administration` | `configured_agents:administer` | | `ConfiguredAgentAdminItem[]` | |
| GET | `/{agent_id}` | `agent:manage` | | `ConfiguredAgentDetail` | |
| PATCH | `/{agent_id}` | `agent:manage` | `ConfiguredAgentUpdate` | `ConfiguredAgentDetail` | comme la création |
| DELETE | `/{agent_id}` | `agent:delete` | | 204 | |
| PUT | `/{agent_id}/owner` | `agent:assign_owner` | `{user_id}` | `ConfiguredAgentAdminItem` | 422 `person_not_eligible` |
| POST | `/{agent_id}/shares` | `agent:manage` | `{email}` | 201 `ConfiguredAgentShare` | 422 `person_not_eligible`, 409 `agent_already_shared` |
| DELETE | `/{agent_id}/shares/{user_id}` | `agent:manage` | | 204 | 404 `share_not_found` |
| GET | `/{agent_id}/models` | `agent:run` | | `UsableModels` (existant) | 409 `no_readable_agent_knowledge_base` |
| POST | `/{agent_id}/stream` | `agent:run` | `ConfiguredRunRequest` | SSE existant | voir « Flux d'un message » |

`/administration` est déclarée avant `/{agent_id}`. Les deux routes d'exécution vivent dans `routes/agents.py`, sur un second routeur, pour que `decide()` garde un seul appelant (`tests/test_single_model_path.py`).

### Schémas (`schemas/configured_agents.py`)

Les requêtes sont en `extra="forbid"`. Les textes sont débarrassés de leurs blancs aux extrémités, et le caractère NUL est refusé (422), car Postgres ne l'accepte pas.

- `ConfiguredAgentCreate` : `kind`, `name`, `description`, `instructions`, `default_model_id`, `knowledge_base_ids` (1 à 10, distincts).
- `ConfiguredAgentUpdate` : mêmes champs **sauf `kind`**, tous facultatifs, plus `shared_with_organization`. `knowledge_base_ids` est la liste entière : une base ajoutée doit être lisible ; une base déjà branchée peut rester ou partir, même inaccessible.
- `ConfiguredAgentSummary` : `id`, `name`, `description`, `kind`, `owner_name` (nul possible), `is_owner`, `readable_knowledge_bases`, `total_knowledge_bases`.
- `ConfiguredAgentDetail` : la configuration, `knowledge_bases: [{id, name}]` avec `name` nul pour une base non accessible, `shared_with_organization`, `shares: [{user_id, name, email}]`.
- `ConfiguredAgentAdminItem` : `id`, `name`, `kind`, `owner` (nul possible), `scope`, `created_at`. Rien d'autre (FR-16).
- `ConfiguredRunRequest` : `message`, `thread_id`, `model_id`. Pas de bases : elles viennent de l'agent.

### Réponses sans fuite

- Agent inexistant, d'une autre organisation ou non partagé : même 404 `agent_not_found`.
- Personne inconnue ou d'une autre organisation : même 422 `person_not_eligible`.
- L'accès partiel donne deux nombres, sans identifiant ni nom. Il ne dépend que des bases, jamais d'un document Drive.
- Les bases inaccessibles n'apparaissent, sans nom, que pour le propriétaire de l'agent, qui en a besoin pour les débrancher.

## Frontend

| Élément | Contenu |
|---|---|
| Onglet « Agents » (`configured_agents:create`) | `features/agents/AgentsPanel` : catalogue avec recherche sur le nom et la description, listes « Mes agents » et « Partagés avec moi » (P6) ; création, modification, suppression confirmée. Tout vient de `GET /`, trié dans le navigateur avec `is_owner` : aucune route ni aucun champ en plus |
| `AgentForm` | trois étapes, « Présentation », « Bases et modèle », « Instructions », et un aperçu de la fiche (`AgentPreview`), sans appel à un modèle. Un seul envoi à la fin ; une erreur ramène à l'étape du champ concerné. Champs : nom, description, instructions avec compteur et avertissement « n'écrivez rien de secret ici », bases (`KnowledgeBasePicker`), modèle par défaut facultatif ; base « non accessible » débranchable |
| `SharingSection` | toute l'organisation, sans les Invités ; ajout par adresse ; retrait. Rappel permanent : « Partager cet agent ne donne accès à aucune de ses bases. » |
| `AdminAgentsPanel` (`configured_agents:administer`) | champs de FR-16, « sans propriétaire », désignation, suppression. Se désigner soi-même demande une confirmation qui annonce la trace au journal |
| `ChatPanel` | liste en deux groupes, « Agents partagés » et « Agents intégrés » ; les seconds exigent `agents:use` et ne sont demandés qu'avec elle |
| `ConfiguredConversation` | pas de choix de bases ; accès partiel et choix du modèle avant l'envoi ; « Vous seul pouvez lire cette conversation. » |
| Aucune base lisible | envoi désactivé et message qui invite à contacter le propriétaire nommé, ou un administrateur si l'agent n'en a pas |
| `Citations` | « Télécharger l'original » masqué sans `knowledge_bases:use` : la route refuserait |
| `DriveNoticeBanner` | nouvel avis, sans bouton de connexion |
| `MembersSection` | texte d'aide : un Invité ne peut être que Lecteur. `errors.ts:71` dit aujourd'hui qu'il ne peut pas rejoindre une base |

- `useChat` et `useUsableModels` reçoivent une cible, `{kind: 'builtin', name}` ou `{kind: 'configured', id}`, à la place du seul nom.
- Pour un agent configuré sans modèle par défaut utilisable, l'interface ne présélectionne pas l'unique modèle restant : la personne le choisit (FR-13, sans repli).
- États : chargement, vide, erreur par `messageFor(code)`, 404 au message suivant (« Cet agent n'est plus disponible »).
- Clavier complet, focus rendu après chaque dialogue, texte React seulement.

### Style (P7)

- **Portée** : menu, Discussion, « Agents » et configuration d'un agent. Les autres écrans ne sont pas réécrits. Écrits pour un fond clair, ils s'affichent sur une surface claire dans le nouveau cadre, même en thème sombre, jusqu'à la 016.
- **Couleurs et polices** : variables de thème Tailwind dans `index.css`, sans couleur en dur dans les composants refaits. Noto Sans pour l'interface, Noto Serif pour le passage cité. Les polices sont servies par Forge, jamais chargées depuis un autre site.
- **Thème** : clair ou sombre selon le réglage de l'ordinateur (`prefers-color-scheme`). Pas de bouton de choix : le garder demanderait une seconde clé `localStorage`, que `docs/frontend/securite.md` interdit.
- **Menu** : les onglets actuels passent sur le côté, avec le même motif WAI-ARIA, en orientation verticale. Permissions, garde de dépôt en cours et retour de Google ne changent pas. Sur téléphone, le menu s'ouvre par un bouton.
- **Absents** : la recherche Ctrl K de la maquette, reportée à la 016, et tout ce que P7 exclut.

## Audit et usage

Cible `agent`, identifiant = UUID. Aucun nom, description, instruction ni question.

| Action | Détails |
|---|---|
| `agent.created` | `agent_kind`, `knowledge_base_ids` |
| `agent.updated` | `fields` : noms des champs changés |
| `agent.shared`, `agent.unshared` | `scope` (`person`, `organization`), `user_id` ; `reason` si le partage est perdu par un départ, un passage en Invité ou la désignation comme propriétaire (`became_owner`, corrigé après la revue) |
| `agent.owner_changed` | `from_user_id`, `user_id` |
| `agent.admin_access` | `user_id` : un administrateur s'est désigné lui-même |
| `agent.ownerless` | `user_id` |
| `agent.deleted` | `by_administrator` |
| `agent.run` (existante) | + `agent_kind` ; la cible est l'agent configuré |
| `permission.denied` (existante) | `permission` : l'action refusée |

Les 404 vont au journal plateforme, avec des identifiants de Forge seulement. Une modification sans effet n'écrit rien.

## Verrous

Ordre commun : adhésion de la personne visée (`FOR SHARE`), puis ligne de l'agent (`FOR UPDATE`). `change_role`, `remove` et `leave` prennent l'adhésion en `FOR UPDATE`, puis touchent les agents. Un partage, une création ou une désignation concurrente d'une rétrogradation est donc sérialisé, sans interblocage.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0010_configured_agents.py` | créer | tables, RLS, droits, lien avec les conversations |
| `backend/app/db/tables.py` | modifier | miroir du schéma |
| `backend/app/core/authz.py`, `schemas/common.py` | modifier | permissions, `agent_actions`, `require_agent`, `assignable_kb_roles` |
| `backend/app/core/security_log.py`, `schemas/audit.py`, `schemas/drive.py` | modifier | listes fermées |
| `backend/app/schemas/configured_agents.py` | créer | contrat |
| `backend/app/services/configured_agents.py` | créer | création, modification, partage, gestion, départs |
| `backend/app/services/{conversations,knowledge_bases,memberships,model_gateway,drive_access}.py` | modifier | lien, éligibilité, départs, modèle par défaut, `permitted` |
| `backend/app/agents/rag/{prompts,context,graph}.py` | modifier | instructions |
| `backend/app/api/routes/configured_agents.py`, `app/main.py` | créer, modifier | gestion des agents |
| `backend/app/api/routes/{agents,conversations,documents,search}.py` | modifier | exécution, permission des citations, `permitted` |
| `frontend/src/lib/{api,errors,roles}.ts` | modifier | miroir, messages |
| `frontend/src/features/agents/*` | créer | écrans |
| `frontend/src/features/{chat,audit,knowledge-bases}/*`, `App.tsx` | modifier | chat, journal, aide, onglet |
| `docs/architecture.md`, `docs/backend/*`, `docs/frontend/*`, spec 004 (FR-6, FR-65) | modifier | documentation, renvoi à la décision Q5 |

## Stratégie de test

Nouveaux fichiers dans `backend/tests/api/` : `test_configured_agents.py` (gestion), `test_configured_agent_access.py` (matrice), `test_configured_agent_runs.py` (exécution), `test_configured_agent_guests.py`, `test_configured_agent_logs.py`. Aide de monde : `world.agent(owner, kbs, …)`.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `test_configured_agents.py::test_member_creates_private_agent_guest_refused` | API |
| AC-2 | `test_configured_agents.py::test_invalid_configuration_creates_nothing` (paramétré) | API |
| AC-3 | `test_configured_agents.py::test_unreadable_bases_answer_alike` | API |
| AC-4 | `test_configured_agent_access.py::test_scope_person_action_matrix` (paramétré) | API |
| AC-5 | `test_configured_agents.py::test_share_with_foreign_or_unknown_person` | API |
| AC-6 | `test_configured_agent_access.py::test_foreign_and_private_agents_look_missing` | API |
| AC-7 | `test_configured_agent_runs.py::test_partial_access_keeps_unreadable_base_out` | API |
| AC-8 | `test_configured_agent_runs.py::test_no_readable_base_refused_before_model` | API |
| AC-9 | `test_configured_agent_runs.py::test_hidden_drive_document_is_undetectable` | API |
| AC-10 | `tests/agents/test_rag_prompt.py::test_hostile_instructions_stay_in_their_zone` ; `test_configured_agent_runs.py::test_hostile_instructions_change_nothing` | unit, API |
| AC-11 | `test_configured_agent_runs.py::test_model_choice_then_agent_then_organization` | API |
| AC-12 | `test_configured_agent_runs.py::test_confidential_scope_follows_the_reader` | API |
| AC-13 | `test_configured_agent_runs.py::test_conversation_is_private_to_its_person` | API |
| AC-14 | `test_configured_agent_guests.py::test_guest_reader_asks_and_opens_citation` ; `Citations.test.tsx` | API, UI |
| AC-15 | `test_configured_agent_guests.py::test_guest_reader_is_refused_everywhere_else` ; `::test_guest_can_only_be_reader` | API |
| AC-16 | `test_configured_agent_guests.py::test_guest_never_gets_drive_even_connected` | API |
| AC-17 | `test_configured_agents.py::test_administrator_manages_without_reading` ; `AdminAgentsPanel.test.tsx` | API, UI |
| AC-18 | `test_configured_agent_runs.py::test_changes_apply_to_the_next_message` | API |
| AC-19 | `test_configured_agent_runs.py::test_unshared_or_deleted_agent_stops_conversation` | API |
| AC-20 | `test_configured_agents.py::test_owner_keeps_and_unplugs_inaccessible_base`, `test_departure_releases_agents_and_shares` ; `test_configured_agent_runs.py::test_owner_without_the_base_does_not_stop_others` | API |
| AC-21 | suites existantes `test_rag_agent.py`, `test_conversations.py`, inchangées ; `test_configured_agent_runs.py::test_builtin_and_configured_conversations_do_not_mix` | API |
| AC-22 | `tests/db/test_isolation.py::test_new_tables_leak[…]` ; `::test_conversation_cannot_point_at_foreign_agent` | DB |
| AC-23 | `test_configured_agent_logs.py::test_every_action_logged_without_content` | API |

**Compléments de sécurité**

- Prompt sans instructions identique : comparaison à une empreinte prise **avant** la modification.
- AC-15 parcourt toutes les routes déclarant `agents:use`, `knowledge_bases:use` ou `kb:*`, lues dans l'application : une route ajoutée plus tard est couverte d'office.
- Invité ayant connecté son Drive par une autre organisation, et Membre rétrogradé : aucun passage, aucune citation Drive, aucun appel à Google.
- Rétrogradation concurrente d'un ajout à une base, d'un partage et d'une désignation.

**Inventaires et tests existants à modifier**

| Fichier | Changement |
|---|---|
| `tests/db/test_db_roles.py` | `APP_PRIVILEGES`, `COLUMN_PRIVILEGES["forge_app"]` (vide aujourd'hui) |
| `tests/db/test_isolation.py` | trois entrées dans `NEW_TABLE_ACCESS` |
| `tests/db/test_migrations.py` | tables attendues, aller-retour de 0010 |
| `tests/test_authz.py`, `test_permission_matrix.py` | permissions de l'Invité, lignes de la matrice |
| `tests/api/test_route_protection.py` | `UNSAFE_ROUTES_REVIEWED`, routes d'agents ; `open_citation` passe à `configured_agents:use` (ligne 191) |
| `tests/route_requests.py` | échantillons des nouveaux corps, si le générateur ne suffit pas |
| `tests/api/test_kb_members.py` | lignes 153, 166 et 387 : un Invité devient éligible comme Lecteur seulement |
| `tests/services/test_drive_access.py` | paramètre `permitted` |

## Dépendances nouvelles

Backend : aucune. Frontend : `@fontsource-variable/noto-sans` et `@fontsource-variable/noto-serif`, des fichiers de police sans code, pour ne rien charger depuis un autre site (P7).

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Une route future ouverte aux Invités par erreur | Le balayage d'AC-15 lit les routes de l'application |
| Des instructions dégradent les réponses | Citations toujours vérifiées ; une réponse sans source est remplacée. La qualité n'est pas mesurée (évaluation hors périmètre, Q11) |
| Un modèle répète les instructions | Avertissement à la saisie (Q10) |
| Aucune limite de dépense, Invités compris | Accepté jusqu'à la 013 (Q11). Les instructions ajoutent jusqu'à 4 000 caractères à chaque rédaction, deux fois au plus par message |
| `routes/agents.py` grossit (1 156 lignes) | Seules deux routes minces s'y ajoutent ; la logique va dans les services |
| Changement de permission de `open_citation` | Tous les rôles qui avaient `agents:use` ont `configured_agents:use` ; l'appartenance de la conversation reste vérifiée |

## Ordre de réalisation

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Socle | migration et tests de base ; permissions et portes ; schémas et miroir TypeScript | 3 |
| 2. Gestion des agents | création et lecture ; modification et bases ; partage ; vue de gestion et désignation ; départs ; matrice d'accès | 6 |
| 3. Exécution | prompt ; modèle par défaut ; liste des modèles ; premier message ; messages suivants ; injection et non-régression | 6 |
| 4. Invités | éligibilité comme Lecteur ; Drive non permis ; citations et balayage des routes | 3 |
| 5. Journaux | audit et usage sans contenu | 1 |
| 6. Interface | client et messages ; style et menu ; Discussion ; chat ; parcours Invité ; formulaire ; partage ; gestion ; journal | 9 |
| 7. Clôture | documentation et spec 004 ; vérification complète | 2 |
| **Total** | | **30** |

À la limite de 30, sans marge. Si le découpage dépasse, la phase 4 et le parcours Invité (4 tâches) forment une spec séparée. Dans ce cas, `configured_agents:use` n'est pas donnée aux Invités d'ici là, et rien d'autre ne change.

## Points validés

Acceptés par l'utilisateur le 22 décembre 2026, et inscrits dans la spec (P1 à P5).

1. **Drive et Invités** : le blocage dépend de la permission dans l'organisation active, pas de l'absence de connexion.
2. **Portée** : un agent partagé avec l'organisation peut aussi être partagé nommément avec un Invité.
3. **Base rebranchée** : elle redevient utilisable dans les conversations qui l'avaient au départ.
4. **Nouveau propriétaire désigné** : l'ancien propriétaire, s'il est encore là, perd l'accès sauf partage.
5. **Base supprimée** : elle ne compte plus dans les « M bases » de l'agent.

## ADR créés

[ADR-0012](../../docs/adr/0012-acces-agents-configures-et-lecteur-invite.md), accepté le 22 décembre 2026.
