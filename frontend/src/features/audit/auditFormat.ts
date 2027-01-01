/**
 * French wording of audit events. Keys of `details` per action (tasks.md, journal of T034):
 * `organization.created {name}` · `organization.renamed {from_name, to_name}` ·
 * `invitation.* {role}` · `member.role_changed {from_role, to_role}` · `member.removed {role}` ·
 * `member.left {role}` · rule refusals add `reason: "last_owner"` ·
 * `permission.denied {permission}` (+ `role`, or `from_role` / `to_role`).
 * Spec 003 (tasks.md, journal of phase 4): `models.rules_updated {from_allowed_model_ids,
 * from_default_model_id, to_allowed_model_ids, to_default_model_id}` (lists joined by commas) ·
 * `agent.run {model_id, provider, mode, result}` (+ `category` for a provider error, `reason` for a
 * refusal; `model_id` and `provider` null for `no_usable_model`), target `agent` = its name.
 *
 * Spec 004 (FR-66, FR-67, plan « Journaux », read in backend/app/services and app/ingestion):
 * `knowledge_base.created {name, level}` · `.renamed {from_name, to_name}` ·
 * `.level_changed {from_level, to_level}` · `.deleted {name, level, document_count}` ·
 * `.admin_access`, `.owner_designated`, `kb_member.added`, `.lost` `{user_id, role}` (or
 * `{user_id, from_role, to_role}` through a role change) · `kb_member.role_changed {user_id,
 * from_role, to_role}` · `kb_member.removed {user_id, role}` · refusals of the last base Owner add
 * `reason: "last_knowledge_base_owner"` · `knowledge_base.ownerless {user_id}` ·
 * `knowledge_base.access_denied {permission}` · `permission.denied {permission,
 * knowledge_base_id}` on a base · `knowledge_base.search {knowledge_base_ids, passages,
 * document_ids}` (no target) · `agent.run` of `rag` adds `{knowledge_base_ids, partial_access}`
 * and, once completed, `{passages, document_ids, citations_kept, citations_removed, outcome}` ·
 * spec 007 (FR-23) adds to both `{passages_sense_only, passages_words_only, passages_both}` ·
 * `models.rules_updated` adds `{from_confidential_model_ids, to_confidential_model_ids}` (empty
 * list = "") · `document.uploaded`, `.deleted` `{document_id, knowledge_base_id, media_type,
 * size_bytes}` (target: the document) · `document.upload_rejected {knowledge_base_id, reason,
 * media_type (null if not supported), size_bytes}` (target: the base) ·
 * `document.rejected_dangerous` (the same as `uploaded`, plus `reason`; no actor: the worker).
 * An entry about a document never shows anything but its id, type and size (and its base and a
 * reason of a closed list): any other detail is dropped, whatever it is.
 *
 * Spec 006 (FR-56), target: the mount. `drive_mount.created {knowledge_base_id, folder_id,
 * holder_id}` · `.deleted {knowledge_base_id, document_count}` · `.suspended {knowledge_base_id, holder_id,
 * reason}` · `.purged` (the same as `.deleted`) · `.resumed {knowledge_base_id, holder_id}` · `.taken_over {knowledge_base_id,
 * previous_holder_id, holder_id}` · `.sync_requested {knowledge_base_id}` · `.sync_completed`,
 * `.sync_delayed {knowledge_base_id}` and the counters of `SYNC_COUNTERS` and `IGNORED_COUNTERS` ·
 * `drive_document.deleted {document_id, mount_id, reason}`. Identifiers, counters and closed
 * reasons only: any other detail is dropped. What Drive did for a question (FR-57) is never shown
 * (`OPERATOR_ONLY_DETAILS`).
 *
 * Spec 009 (FR-22, AC-23), target: the agent, by id. `agent.created {agent_kind,
 * knowledge_base_ids}` · `.updated {fields}` (names of the fields, never a value) · both, refused:
 * `{reason, model_id}` · `.shared {scope, user_id?}` · `.unshared` (the same, plus `reason` when
 * the person left or changed role) · `.owner_changed {from_user_id (nullable), user_id}` ·
 * `.admin_access`, `.ownerless {user_id}` · `.deleted {by_administrator}` · `agent.run` of a
 * configured agent adds `agent_kind` · `permission.denied {permission}`, an `AgentAction`. For
 * every `agent.*` action, any other detail is dropped (`AGENT_KEYS`): no text of an agent can show.
 * Spec 015 (FR-28, FR-29): `agent.published {version, fields}` takes the place of `.updated` ·
 * `.duplicated {copy_id}` · `agent.run` adds `agent_version`, a number or `trial`.
 *
 * Spec 012 (FR-24, AC-20), target: `analyst`. `agent.run` adds `{stage, cost_micros}` and, for the
 * stage `analysis`, `limits` (names joined by commas; an unknown one is dropped) ·
 * `agent.plan_decided {decision, model_id, provider, documents_kept, documents_removed}`.
 * Spec 033 (FR-26), target: `mission`. The same, with `{capabilities, tasks, dependencies,
 * tasks_failed}` for a run and `{tasks}` for a decision. Spec 034 (FR-19) adds to a run
 * `{tasks_avoided, revisions, ending}`, and spec 035 (FR-19) `{calculation_outcome,
 * calculation_operations, calculation_rows}`.
 *
 * Spec 038 (FR-15): `agent.mode_chosen {mode, mode_by, rule, rules_version, strength, model_id,
 * model_by, provider, facts_model_id?, cost_micros?}`, plus `reason` when the model is refused;
 * target: the agent of that mode. `agent.run` adds `{automatic, models}` when Forge chose the
 * model, and `tasks_redone` for a Mission. `models.rules_updated` adds the model of each strength.
 *
 * Spec 040 (FR-21), target: `forge`. `agent.action_opened {asked_action, screen?, opened?,
 * opened_id?}`: the screen that a person opened from a discussion, never the request.
 * `agent.mode_chosen` adds `{asked_action, action_allowed}` and, from the browser, `copilot`;
 * `agent.run` of target `choice` with the stage `answers` read the answers to a workflow in a request.
 *
 * Spec 013 (FR-22, AC-19), amounts in millionths of a dollar: `spending.limits_updated
 * {from_organization_limit_micros, to_organization_limit_micros}` and the same for `member` and
 * `guest`, the changed ones only · `spending.member_limit_updated {user_id, from_limit_micros,
 * to_limit_micros}` (null: none), target: the member · a refusal adds `spending_limit` to
 * `agent.run`. For every `spending.*` action, any other detail is dropped (`SPENDING_KEYS`).
 *
 * Spec 018 (FR-35, AC-24), target: the workflow, by id. `workflow.created`, `.updated`, `.deleted`
 * `{fields?, step_count, knowledge_base_count, run_id?}` (`run_id`: the run at work when the workflow
 * was deleted) · `workflow.run {run_id, model_id, provider, blocks,
 * result, reason?, failed_step?, limits, approvals, model_calls, input_tokens, output_tokens,
 * cost_micros}`, one per launch; `result` is the status of the run, or `not_launched` for a refused
 * launch (which adds `spending_limit` if one is reached); `failed_step` counts from 0. An expired
 * run has no actor: `user_id` tells whose it was. Any other detail is dropped (`WORKFLOW_KEYS`).
 *
 * Spec 020 (FR-20, AC-19), same target. `workflow.shared {scope, user_id?}` · `.unshared` (the same,
 * plus `reason` when the person left, changed role or became the owner) · `.owner_changed
 * {from_user_id (nullable), user_id}` · `.admin_access`, `.ownerless {user_id}` · `.deleted` adds
 * `by_administrator` and no longer gives `run_id` (still shown in the old entries) · `workflow.run`
 * of a run ended because its workflow was taken back or deleted: `reason: "access_lost"`, no actor.
 *
 * Spec 021 (FR-28, AC-16): `workflow.proposed {user_id, model_id, provider, result, reason?,
 * category?, model_calls, input_tokens, output_tokens, cost_micros}`, one per request for a
 * proposal, without target; `result` is its outcome. Never the need, nor a text of the model.
 *
 * Spec 022 (FR-25, plan P7): `workflow_run.result_exported {kind, reason?, sections, tables,
 * sources, with_sources}` targets the run's workflow; any other detail is dropped
 * (`RESULT_EXPORT_KEYS`): never a title, a text, a document name nor the file. Of a Mission (spec
 * 044), it targets the agent `mission`.
 * `organization.result_export_changed {enabled}` (FR-14).
 *
 * Spec 036 (FR-16): `result.file_made {kind, reason?, sections, tables, slides, with_sources}`,
 * targeting the agent or the run's workflow; the same rule (`RESULT_FILE_KEYS`). `organization.result_files_changed {enabled}` (FR-15).
 *
 * Spec 039 (FR-16): `workflow.created`, `.updated` and `.deleted` of a method add `method: true`;
 * `agent.run` of a Mission launched from one adds `{method_id}`, and its stage `method` is the help
 * that proposes variables.
 *
 * T087: `subject` names the person an entry is about (`details.user_id`, else the target of a
 * `member` entry), like `actor`. Its name replaces their id where the id was shown; without a
 * name (or without `subject`) the id stays. Never read for an entry about a document.
 */
import type {
  AgentAction,
  AuditAction,
  AuditDetailValue,
  AuditEvent,
  AuditOutcome,
  AuditTargetType,
  KnowledgeBasePermission,
  MissionEnding,
  PauseReason,
  ModelProvider,
  ChoiceRule,
  ChosenBy,
  Permission,
  SupportEndReason,
  SupportSheetPart,
  WorkflowAction,
} from '../../lib/api'
import { AGENT_FIELD_LABELS } from '../../lib/agents'
import { MODE_LABELS as CHOICE_MODE_LABELS, STRENGTH_LABELS } from '../../lib/choice'
import { CADENCE_LABELS } from '../../lib/regularTasks'
import { ACTION_LABELS as FORGE_ACTION_LABELS, FOUND_LABELS, SCREEN_LABELS } from '../../lib/forge'
import { ANALYSIS_LIMIT_LABELS } from '../../lib/errors'
import { formatBytes, formatDate } from '../../lib/format'
import {
  KB_ROLE_LABELS,
  LEVEL_LABELS,
  MEDIA_TYPE_LABELS,
  OUTCOME_LABELS as RAG_OUTCOME_LABELS,
} from '../../lib/knowledgeBases'
import { PROVIDER_LABELS } from '../../lib/models'
import { ROLE_LABELS, isRole } from '../../lib/roles'
import { RULE_REASON_LABELS } from '../../lib/emailRules'
import { BATCH_REASON_LABELS, MAIL_SENDING_LABELS } from '../../lib/emails'
import { CAPABILITY_LABELS } from '../../lib/missions'
import { BLOCK_LABELS } from '../../lib/workflows'
import { SHEET_PART_LABELS, SUPPORT_END_LABELS } from '../support/supportWords'

export const ACTION_LABELS: Readonly<Record<AuditAction, string>> = {
  'organization.created': 'Organisation créée',
  'organization.renamed': 'Organisation renommée',
  'invitation.created': 'Invitation créée',
  'invitation.accepted': 'Invitation acceptée',
  'invitation.declined': 'Invitation refusée',
  'invitation.revoked': 'Invitation révoquée',
  'invitation.expired_on_use': 'Invitation expirée utilisée',
  'member.role_changed': 'Rôle modifié',
  'member.removed': 'Membre retiré',
  'member.left': "Départ de l'organisation",
  'permission.denied': 'Permission refusée',
  'models.rules_updated': 'Règles de modèles modifiées',
  'agent.run': "Exécution d'assistant",
  // Spec 004 (FR-66, FR-67).
  'knowledge_base.created': 'Base de connaissances créée',
  'knowledge_base.renamed': 'Base de connaissances renommée',
  'knowledge_base.level_changed': "Niveau d'une base modifié",
  'knowledge_base.deleted': 'Base de connaissances supprimée',
  'knowledge_base.admin_access': 'Accès administrateur à une base',
  'knowledge_base.owner_designated': 'Propriétaire de base désigné par un administrateur',
  'knowledge_base.ownerless': 'Base devenue sans propriétaire',
  // Written for an Owner or Admin of the organization only (a Member gets « introuvable »).
  'knowledge_base.access_denied': 'Accès refusé à une base (administrateur non membre)',
  'knowledge_base.search': 'Recherche directe dans des bases',
  'kb_member.added': 'Membre ajouté à une base',
  'kb_member.removed': "Membre retiré d'une base",
  'kb_member.role_changed': 'Rôle modifié dans une base',
  'kb_member.lost': "Adhésion à une base perdue (départ de l'organisation)",
  'document.uploaded': 'Document déposé',
  'document.upload_rejected': 'Dépôt refusé par les contrôles de sécurité',
  'document.rejected_dangerous': 'Document refusé pour contenu dangereux',
  'document.deleted': 'Document supprimé',
  // Spec 006 (FR-56).
  'drive_mount.created': 'Dossier Drive branché',
  'drive_mount.deleted': 'Dossier Drive débranché',
  'drive_mount.suspended': 'Branchement Drive suspendu',
  'drive_mount.resumed': 'Branchement Drive réactivé',
  'drive_mount.sync_completed': 'Synchronisation Drive terminée',
  'drive_mount.sync_delayed': 'Synchronisation Drive retardée',
  'drive_mount.purged': 'Branchement Drive retiré après suspension',
  'drive_mount.taken_over': 'Branchement Drive repris',
  'drive_mount.sync_requested': 'Synchronisation Drive demandée',
  'drive_document.deleted': 'Document Drive supprimé',
  // Spec 009 (FR-22).
  'agent.created': 'Assistant créé',
  'agent.updated': 'Assistant modifié',
  'agent.published': 'Assistant publié',
  'agent.duplicated': 'Assistant dupliqué',
  'agent.shared': 'Assistant partagé',
  'agent.unshared': "Partage d'un assistant retiré",
  'agent.owner_changed': "Propriétaire d'un assistant modifié",
  'agent.admin_access': "Administrateur devenu propriétaire d'un assistant",
  'agent.ownerless': 'Assistant devenu sans propriétaire',
  'agent.deleted': 'Assistant supprimé',
  // Spec 012 (FR-24).
  'agent.plan_decided': 'Plan approuvé, refusé ou abandonné',
  // Spec 063 (FR-13).
  'agent.regular_created': 'Tâche régulière créée',
  'agent.regular_paused': 'Tâche régulière mise en pause',
  'agent.regular_ended': 'Tâche régulière arrêtée',
  'agent.mode_chosen': 'Mode choisi pour une demande',
  // Spec 040 (FR-21).
  'agent.action_opened': 'Action ouverte depuis Forge',
  // Spec 013 (FR-22).
  'spending.limits_updated': 'Limites de dépense modifiées',
  'spending.member_limit_updated': "Limite de dépense d'une personne modifiée",
  // Spec 018 (FR-35).
  'workflow.created': 'Workflow créé',
  'workflow.updated': 'Workflow modifié',
  'workflow.deleted': 'Workflow supprimé',
  'workflow.run': 'Exécution de workflow',
  // Spec 020 (FR-20).
  'workflow.shared': 'Workflow partagé',
  'workflow.unshared': "Partage d'un workflow retiré",
  'workflow.owner_changed': "Propriétaire d'un workflow modifié",
  'workflow.admin_access': "Administrateur devenu propriétaire d'un workflow",
  'workflow.ownerless': 'Workflow devenu sans propriétaire',
  // Spec 021 (FR-28).
  'workflow.proposed': 'Proposition de workflow demandée',
  // Spec 022 (FR-14, FR-25).
  'workflow_run.result_exported': 'Résultat envoyé vers Google',
  'organization.result_export_changed': "Envoi vers Google modifié pour l'organisation",
  // Spec 036 (FR-15, FR-16).
  'result.file_made': "Fichier fait d'un résultat",
  'organization.result_files_changed': "Fichiers faits d'un résultat modifiés pour l'organisation",
  'organization.mail_access_changed': "Lecture des courriels modifiée pour l'organisation",
  'organization.calendar_access_changed': "Lecture de l'agenda modifiée pour l'organisation",
  'organization.mail_sending_changed': "Envoi de courriels modifié pour l'organisation",
  'mail.batch_ended': 'Envoi de courriels terminé',
  'mail.rule_activated': 'Envoi automatique activé',
  'mail.rule_suspended': 'Envoi automatique suspendu',
  'mail.rule_ended': 'Envoi automatique terminé',
  'organization.mail_rules_changed': "Envois automatiques modifiés pour l'organisation",
  'organization.copilot_access_changed': "Copilote modifié pour l'organisation",
  'organization.copilot_sites_changed': 'Sites interdits au copilote modifiés',
  'organization.copilot_actions_changed': 'Actions du copilote sur les pages modifiées',
  'copilot.acted': 'Copilote : action sur une page',
  'organization.web_changed': "Accès au web modifié pour l'organisation",
  'organization.public_data_changed': "Accès aux données publiques modifié pour l'organisation",
  'organization.deletion_scheduled': "Suppression de l'organisation programmée",
  'organization.deletion_cancelled': "Suppression de l'organisation annulée",
  // Spec 031.
  'support.requested': 'Accès de support demandé',
  'support.accepted': 'Accès de support accepté',
  'support.refused': 'Accès de support refusé',
  'support.stopped': 'Accès de support arrêté',
  'support.ended': 'Accès de support terminé',
  'support.viewed': 'Fiche consultée par le support',
  'support.code_replaced': 'Code de support remplacé',
  'tool_server.created': 'Connecteur ajouté',
  'tool_server.updated': 'Connecteur modifié',
  'tool_server.deleted': 'Connecteur supprimé',
  'tool_server.secret_replaced': 'Secret du serveur remplacé',
  'tool_server.secret_cleared': 'Secret du serveur retiré',
  'tool_server.tool_opened': 'Outil externe ouvert',
  'tool_server.tool_closed': 'Outil externe fermé',
  'tool_server.tool_kind_changed': 'Classement de l’outil modifié',
  'tool_server.tool_changed': 'Outil externe modifié, à revoir',
  // Spec 052.
  'data_source.created': 'Base de données ajoutée',
  'data_source.updated': 'Base de données modifiée',
  'data_source.reconnected': 'Connexion à une base remplacée',
  'data_source.deleted': 'Base de données retirée',
  'data_source.tables_changed': "Tables ouvertes d'une base modifiées",
  'data_source.taken': "Données d'une base jointes à une discussion",
}

/** FR-12, AC-17: an administrator who gave themselves access to a base's content. */
export const ADMIN_ACCESS_NOTE =
  "Un administrateur s'est donné lui-même accès au contenu de cette base."

/** Whether the entry is highlighted in the log (admin access to a base, FR-12). */
export function isHighlighted(event: Pick<AuditEvent, 'action'>): boolean {
  return event.action === 'knowledge_base.admin_access'
}

export const OUTCOME_LABELS: Readonly<Record<AuditOutcome, string>> = {
  success: 'Réussi',
  denied: 'Refusé',
  error: 'Erreur',
}

const TARGET_LABELS: Readonly<Record<AuditTargetType, string>> = {
  organization: 'Organisation',
  member: 'Membre',
  invitation: 'Invitation',
  agent: 'Assistant',
  // Spec 004: a base or a document, by id only (never a document name, FR-66).
  knowledge_base: 'Base de connaissances',
  document: 'Document',
  // Spec 006: a Drive mount, by id only (never a folder name).
  drive_mount: 'Dossier Drive branché',
  // Spec 018: by id only (never its name).
  workflow: 'Workflow',
  tool_server: 'Connecteur',
  data_source: 'Base de données',
}

const PERMISSION_LABELS: Readonly<
  Record<Permission | KnowledgeBasePermission | AgentAction | WorkflowAction, string>
> = {
  'organization:read': "voir l'organisation",
  'organization:leave': "quitter l'organisation",
  'organization:rename': "renommer l'organisation",
  'organization:delete': "supprimer l'organisation",
  'agents:use': 'utiliser les assistants',
  'members:read': 'voir les membres',
  'members:manage': 'gérer les membres',
  'admins:manage': 'gérer les Admins',
  'owners:manage': 'gérer les Propriétaires',
  'audit:read': 'consulter le journal',
  'models:read': 'voir les modèles',
  'models:manage': 'gérer les modèles',
  // Spec 004: the organization's (FR-65), then a base's (FR-5).
  'knowledge_bases:use': 'utiliser les bases de connaissances',
  'knowledge_bases:administer': 'administrer les bases de connaissances',
  // Spec 006 (FR-55).
  'drive:connect': 'connecter son Drive',
  // Spec 009.
  'configured_agents:use': 'utiliser les assistants partagés',
  'configured_agents:create': 'créer des assistants',
  'configured_agents:administer': 'administrer les assistants',
  // Spec 013.
  'spending:read_own': 'voir sa dépense',
  'spending:manage': "voir la dépense de l'organisation et gérer ses limites",
  // Spec 018.
  'workflows:use': 'créer et lancer ses workflows',
  // Spec 020.
  'workflows:administer': 'administrer les workflows',
  // Spec 022.
  'results:export': 'envoyer un résultat vers Google',
  'results:manage_export': "permettre ou couper l'envoi vers Google et les fichiers",
  'results:download': 'télécharger un résultat en fichier',
  'mail:connect': 'autoriser la lecture de ses courriels',
  'calendar:connect': 'autoriser la lecture de son agenda',
  'conversations:manage_own': 'gérer ses conversations',
  'attachments:add': 'joindre des fichiers',
  'tool_servers:manage': 'gérer les connecteurs',
  'data_sources:manage': 'gérer les bases de données',
  'mail:manage': 'gérer la lecture des courriels dans l’organisation',
  'mail:send': 'envoyer des courriels',
  'mail:manage_sending': "gérer l'envoi de courriels dans l’organisation",
  'calendar:manage': "gérer la lecture de l'agenda dans l’organisation",
  'copilot:use': 'utiliser le copilote',
  'copilot:manage': 'régler le copilote de l’organisation',
  'copilot:act': 'faire agir le copilote sur une page',
  'web:use': 'utiliser le web',
  'web:manage': "régler l'accès au web de l'organisation",
  'support:read': 'voir les accès de support ouverts',
  'support:manage': 'gérer l’accès de support',
  'kb:read': 'lire le contenu de la base',
  // Spec 006 (FR-10): mounting a Drive folder needs the same permission as an upload.
  'kb:write': 'modifier les documents et les dossiers Drive de la base',
  'kb:manage': 'gérer la base et ses membres',
  // Spec 009: an action on one agent, refused to a person who may only run it.
  'agent:run': 'interroger cet assistant',
  'agent:manage': 'modifier et partager cet assistant',
  'agent:delete': 'supprimer cet assistant',
  'agent:assign_owner': 'désigner le propriétaire de cet assistant',
  // Spec 020: the same for one workflow, refused to a person who may only launch it.
  'workflow:launch': 'lancer ce workflow',
  'workflow:manage': 'modifier et partager ce workflow',
  'workflow:delete': 'supprimer ce workflow',
  'workflow:assign_owner': 'désigner le propriétaire de ce workflow',
}

const REASON_LABELS: Readonly<Record<string, string>> = {
  organization_suspended: 'organisation en cours de suppression',
  conversation_deleted: 'conversation supprimée',
  last_owner: 'dernier Propriétaire',
  // Refusals of a run before it starts (spec 003, FR-29).
  model_not_allowed: 'modèle non autorisé',
  conversation_model_fixed: 'modèle de la conversation non modifiable',
  conversation_model_unavailable: 'modèle de la conversation plus utilisable',
  default_model_unavailable: 'modèle par défaut indisponible',
  no_usable_model: 'aucun modèle utilisable',
  // Spec 004: refusals of a RAG run (FR-46, FR-47, FR-54, FR-56, R8).
  model_not_confidential: 'modèle non permis pour les bases confidentielles',
  conversation_model_not_confidential:
    'modèle de la conversation non permis pour une base confidentielle',
  no_confidential_model: 'aucun modèle permis pour les bases confidentielles',
  embedding_model_unavailable: 'recherche dans les documents indisponible',
  conversation_knowledge_bases_fixed: 'bases de la conversation non modifiables',
  no_readable_knowledge_base: 'plus aucune base lisible dans la conversation',
  // The last base Owner (FR-7).
  last_knowledge_base_owner: 'dernier Propriétaire de base',
  // Uploads refused (FR-16, FR-66) and the worker's refusal (FR-26): never the name itself.
  invalid_file_name: 'nom de fichier refusé',
  unsupported_format: 'format non pris en charge',
  file_type_mismatch: "contenu qui ne correspond pas à l'extension",
  invalid_text_file: 'fichier texte illisible',
  file_name_control_character: 'caractère de contrôle dans le nom du fichier',
  file_name_bidi_control: "caractère d'inversion du sens d'écriture dans le nom du fichier",
  dangerous_content: 'contenu dangereux',
  // Spec 006: why a mount is suspended (FR-17), why a Drive document is deleted (FR-56).
  holder_connection_unusable: 'connexion Drive du titulaire inutilisable',
  holder_not_editor: 'titulaire sans droit de dépôt sur la base',
  holder_left_organization: "titulaire parti de l'organisation",
  holder_lost_folder_access: 'titulaire sans accès au dossier',
  unmounted: 'dossier débranché',
  removed_in_drive: 'fichier mis à la corbeille dans Drive',
  out_of_scope: 'fichier sorti du dossier ou devenu introuvable pour le titulaire',
  content_refused: 'nouvelle version refusée',
  purged: 'branchement suspendu depuis trop longtemps',
  // Spec 009: refusals of a run of a configured agent, then why a share received was removed.
  agent_default_model_unavailable: "modèle par défaut de l'assistant indisponible",
  no_readable_agent_knowledge_base: "aucune base de l'assistant accessible à la personne",
  too_many_agent_knowledge_bases: "trop de bases branchées sur l'assistant",
  left_organization: "départ de l'organisation",
  role_changed: 'changement de rôle',
  became_owner: "devenue propriétaire de l'assistant",
  // Spec 012: why an analysis was stopped, without any result.
  analysis_access_lost: 'plus aucun document du plan accessible à la personne',
  analysis_model_not_allowed: "modèle devenu interdit pour l'analyse",
  // Spec 033: a Mission that got no plan, or was stopped without any result.
  mission_not_planned: 'aucun plan possible',
  mission_access_lost: 'bases du plan devenues inaccessibles à la personne',
  mission_model_not_allowed: 'modèle devenu interdit pour la mission',
  mission_table_too_large: 'tableaux trop grands ou trop nombreux',
  mission_no_table: 'aucun tableau lisible',
  mission_not_calculable: 'calcul impossible',
  mission_no_web: "rien n'a pu être lu sur le web",
  mission_no_service: 'service refusé ou indisponible',
  mission_changed: "plan, base, modèle ou prix changés depuis l'affichage",
  // Spec 013: a run refused, or stopped between two calls.
  spending_limit_reached: 'limite de dépense atteinte',
  // Spec 042: a question of the browser copilot refused; the site itself is never journaled.
  copilot_off: 'copilote coupé',
  copilot_confidential_off: 'pages confidentielles non autorisées',
  copilot_site_forbidden: 'site interdit au copilote',
  // Spec 043.
  copilot_actions_off: 'actions du copilote coupées',
  copilot_site_not_listed: 'site où le copilote ne peut pas agir',
  copilot_actions_confidential: 'base confidentielle',
  copilot_sources_changed: 'source devenue inaccessible',
}

/** Why a launch was refused, or a run or a share ended; else one of `REASON_LABELS`. */
const WORKFLOW_REASON_LABELS: Readonly<Record<string, string>> = {
  ...REASON_LABELS,
  no_readable_knowledge_base: 'aucune base du workflow accessible à la personne',
  model_unavailable: 'modèle indisponible',
  agent_error: "erreur de l'assistant",
  // Also the end of a run whose workflow was taken back or deleted (spec 020, FR-12).
  access_lost: 'accès perdu au workflow ou à une partie des informations',
  became_owner: 'devenue propriétaire du workflow',
  member_left: "départ de l'organisation ou passage à Invité",
  mail_disabled: 'lecture des courriels coupée',
  mail_not_authorized: 'autorisation de lecture absente ou retirée',
  mail_unreachable: 'Google injoignable',
  calendar_disabled: "lecture de l'agenda coupée",
  calendar_not_authorized: "autorisation de lecture de l'agenda absente ou retirée",
  calendar_unreachable: 'Google injoignable',
  launch_changed: "workflow, bases ou coût changés depuis l'affichage",
  invalid_answers: 'réponse manquante ou trop longue',
  answers_too_long: 'réponses trop longues ensemble',
  run_in_progress: 'autre exécution ou analyse en cours',
  too_many_waiting_runs: 'trop de validations en attente',
  // Spec 021: a request refused before any call.
  too_many_workflows: 'nombre maximal de workflows atteint',
  proposal_cost_changed: "coût maximal changé depuis l'affichage",
}

const MODE_LABELS: Readonly<Record<string, string>> = {
  invoke: 'réponse complète',
  stream: 'en flux',
  confirmation: 'confirmation d’action',
}

const RESULT_LABELS: Readonly<Record<string, string>> = {
  completed: 'terminée',
  awaiting_confirmation: 'en attente de confirmation',
  provider_error: 'erreur du fournisseur',
  agent_error: "erreur de l'assistant",
  interrupted: 'interrompue',
  refused: 'refusée',
  // Spec 012: rights lost, or a model no longer permitted, during an analysis.
  stopped: 'arrêtée par la plateforme',
}

/** Spec 018: how a run of a workflow ended, or a launch that did not take place. */
const WORKFLOW_RESULT_LABELS: Readonly<Record<string, string>> = {
  completed: 'terminée',
  empty: 'aucun document trouvé',
  refused: 'refusée à une validation',
  stopped: 'arrêtée',
  expired: 'validation expirée',
  failed: 'en échec',
  interrupted: 'interrompue',
  not_launched: 'lancement refusé',
}

/** Spec 021 (FR-28): the outcome of a request for a proposal. */
const PROPOSAL_RESULT_LABELS: Readonly<Record<string, string>> = {
  proposal: 'proposition',
  precisions: 'précisions demandées',
  impossible: 'impossible',
  rejected: 'réponse du modèle rejetée',
  stopped: 'arrêtée',
  failed: 'en panne',
  refused: 'refusée',
}

/** Spec 012: the two runs of an analysis, or of a Mission (spec 033), and what the person decided between them. */
const STAGE_LABELS: Readonly<Record<string, string>> = {
  preparation: 'préparation du plan',
  analysis: 'analyse',
  mission: 'mission',
  method: 'variables proposées pour une méthode',
  answers: 'réponses reprises de la demande',
}
const DECISION_LABELS: Readonly<Record<string, string>> = {
  approved: 'approuvé',
  refused: 'refusé',
  abandoned: 'abandonné',
}

/** Spec 013: the limit that a refused run reached. */
const SPENDING_LIMIT_LABELS: Readonly<Record<string, string>> = {
  person: 'celle de la personne',
  organization: "celle de l'organisation",
  platform: 'celle de la plateforme',
}

/** Spec 013: the limits of an organization, in this order. */
const LIMIT_CHANGES: Readonly<Record<string, string>> = {
  organization_limit_micros: "Limite de l'organisation",
  member_limit_micros: "Limite d'un Membre",
  guest_limit_micros: "Limite d'un Invité",
  limit_micros: 'Limite particulière',
}

/** The only details shown for a spending action; anything else is dropped (FR-22). */
const SPENDING_KEYS: ReadonlySet<string> = new Set([
  'user_id',
  ...Object.keys(LIMIT_CHANGES).flatMap((key) => [`from_${key}`, `to_${key}`]),
])

/** Categories of a provider error (`app/core/llm/errors.py`). */
const CATEGORY_LABELS: Readonly<Record<string, string>> = {
  authentication: 'authentification',
  permission: 'permission',
  invalid_request: 'requête refusée',
  not_found: 'modèle introuvable',
  rate_limit: 'limite de débit',
  provider_error: 'erreur du fournisseur',
  connection: 'connexion',
  timeout: 'délai dépassé',
  context_overflow: 'contexte trop long',
  refusal: 'refus du modèle',
}

/**
 * Ids joined by commas (`AUDIT_ID_SEPARATOR` of the backend), shown separated by « , »; an empty
 * list is the empty string (« aucun »).
 */
function idList(value: AuditDetailValue): string {
  if (value === '') return 'aucun'
  return typeof value === 'string' ? value.split(',').join(', ') : text(value)
}

/** A failure of the sheet of the support (spec 031): a code of the log, or itself. */
export function failureLabel(code: string): string {
  return lookup(CATEGORY_LABELS, lookup(REASON_LABELS, code))
}

function isProvider(value: AuditDetailValue): value is ModelProvider {
  return typeof value === 'string' && Object.hasOwn(PROVIDER_LABELS, value)
}

function text(value: AuditDetailValue): string {
  if (value === null) return '—'
  if (typeof value === 'boolean') return value ? 'oui' : 'non'
  return String(value)
}

function role(value: AuditDetailValue): string {
  return typeof value === 'string' && isRole(value) ? ROLE_LABELS[value] : text(value)
}

/** The actions about a base and its members: their roles are a base's roles (FR-5). */
function isKnowledgeBaseAction(action: AuditAction): boolean {
  return action.startsWith('knowledge_base.') || action.startsWith('kb_member.')
}

/** The actions about a document (FR-66): its id, type and size only. */
function isDocumentAction(action: AuditAction): boolean {
  return action.startsWith('document.')
}

/** The only details shown for a document action; anything else is dropped (FR-66). */
const DOCUMENT_KEYS: ReadonlySet<string> = new Set([
  'document_id',
  'knowledge_base_id',
  'media_type',
  'size_bytes',
  'reason',
])

/**
 * Never shown, whoever reads the log (spec 006, FR-42, FR-54): they would tell who connected their
 * Drive, or that documents were left out. The server already removes them.
 */
const OPERATOR_ONLY_DETAILS = [
  'drive_passages',
  'drive_prefiltered',
  'drive_excluded_live',
  'drive_checks',
  'drive_checks_ms',
  'drive_connection',
] as const

/**
 * The passages of a usage entry by origin (spec 007, FR-23, decision QP3), in this order: the
 * closed keys of `search.origin_counts` (backend).
 */
const ORIGIN_COUNTERS: Readonly<Record<string, string>> = {
  passages_sense_only: 'Passages trouvés par le sens seul',
  passages_words_only: 'Passages trouvés par les mots exacts seuls',
  passages_both: 'Passages trouvés par les deux',
}

/** The actions about a Drive mount or one of its files (spec 006, FR-56). */
function isDriveAction(action: AuditAction): boolean {
  return action.startsWith('drive_')
}

/** Actions with the counters of a synchronization, whole or interrupted. */
const SYNC_ACTIONS: ReadonlySet<string> = new Set([
  'drive_mount.sync_completed',
  'drive_mount.sync_delayed',
])

/** What a synchronization did (spec 006, FR-56), in this order. */
const SYNC_COUNTERS: Readonly<Record<string, string>> = {
  added: 'ajoutés',
  modified: 'modifiés',
  moved: 'renommés ou déplacés',
  shares_updated: 'partages mis à jour',
  deleted: 'supprimés',
  in_error: 'en erreur',
}

/** The files of the folder that are ignored, by reason (FR-25). */
const IGNORED_COUNTERS: Readonly<Record<string, string>> = {
  ignored_unsupported_format: 'format non pris en charge',
  ignored_file_type_mismatch: "contenu qui ne correspond pas à l'extension",
  ignored_file_too_large: 'fichier trop volumineux',
  ignored_export_failed: 'export impossible',
}

/** The only details shown for a Drive action; anything else is dropped (FR-56). */
const DRIVE_KEYS: ReadonlySet<string> = new Set([
  'knowledge_base_id',
  'mount_id',
  'document_id',
  'folder_id',
  'previous_holder_id',
  'holder_id',
  'document_count',
  'reason',
  ...Object.keys(SYNC_COUNTERS),
  ...Object.keys(IGNORED_COUNTERS),
])

/** The actions about an agent, its runs included (spec 003, FR-29; spec 009, FR-22). */
function isAgentAction(action: AuditAction): boolean {
  return action.startsWith('agent.')
}

/** What a RAG run used (spec 008, FR-12), in this order; null: not told by the provider. */
const CONSUMPTION: Readonly<Record<string, string>> = {
  model_calls: 'Appels au modèle',
  input_tokens: 'Tokens en entrée',
  output_tokens: 'Tokens en sortie',
  second_search: 'Seconde recherche',
  // Spec 042 (FR-24): asked from a browser, and whether a page came with the question.
  copilot: 'Copilote du navigateur',
  page: 'Page partagée',
}

/** The only details shown for an agent action; anything else is dropped (spec 009, AC-23). */
/** Spec 033 (FR-26): what a Mission was made of, numbers only. */
const TASK_COUNTERS: Readonly<Record<string, string>> = {
  tasks: 'Tâches',
  dependencies: 'Dépendances',
  tasks_failed: 'Tâches non faites ou échouées',
  tasks_avoided: 'Tâches évitées',
  revisions: 'Révisions du plan',
  tasks_redone: 'Tâches refaites avec un modèle plus fort',
}
/** Spec 038 (FR-15): who chose the mode, and the model. */
const CHOSEN_BY_LABELS: Readonly<Record<ChosenBy, string>> = {
  automatic: 'automatique',
  person: 'la personne',
}
const RULE_LABELS: Readonly<Record<ChoiceRule, string>> = {
  person: 'choix de la personne',
  no_document: 'aucun document',
  one_answer: 'une réponse précise',
  several_documents: 'plusieurs documents ensemble',
  several_steps: 'plusieurs étapes',
  unclear: 'demande peu claire',
  mission_not_offered: 'plusieurs étapes, sans Mission proposée',
  mission_waiting: 'mission en attente',
  regular: 'à refaire à des dates régulières',
  fallback: 'demande non lue',
}
/** Why Forge, or the person, paused a regular task (spec 063). */
const PAUSE_SENTENCES_OF_JOURNAL: Readonly<Record<PauseReason, string>> = {
  person: 'Raison : la personne',
  unread: 'Raison : résultats jamais ouverts',
  bases: 'Raison : base non accessible',
  rights: 'Raison : droits changés',
  model: 'Raison : modèle non permis',
  changed: 'Raison : base, modèle ou prix changé',
}
const ENDING_LABELS: Readonly<Record<MissionEnding, string>> = {
  complete: 'complet',
  incomplete: 'incomplet',
  failed: 'sans réponse',
}
const CALCULATION_LABELS: Readonly<Record<string, string>> = {
  done: 'fait',
  table_too_large: 'tableaux trop grands ou trop nombreux',
  no_table: 'aucun tableau lisible',
  not_calculable: 'impossible',
}
const OPERATION_LABELS: Readonly<Record<string, string>> = {
  filter: 'garder des lignes',
  select: 'choisir des colonnes',
  sort: 'trier',
  join: 'rapprocher',
  group: 'regrouper',
  add_column: 'ajouter une colonne',
  compare: 'comparer',
  dedupe: 'enlever les doublons',
}
const ROW_LABELS: Readonly<Record<string, string>> = {
  '<100': 'moins de 100',
  '<1000': 'moins de 1 000',
  '<10000': 'moins de 10 000',
  '<=50000': '10 000 ou plus',
}
/** Spec 037 (FR-18): what left for the web, numbers only. */
const WEB_COUNTERS: Readonly<Record<string, string>> = {
  web_searches: 'Recherches sur le web',
  web_pages: 'Pages web lues',
  web_agreements: 'Accords demandés',
  web_refused: 'Envois non faits',
}
/** Spec 044 (FR-16): the mail, the calendar and the external tool of a Mission, numbers only. */
const SERVICE_COUNTERS: Readonly<Record<string, string>> = {
  services_found: 'Courriels et événements trouvés',
  services_kept: 'Courriels et événements lus',
  services_calls: "Appels d'outils externes",
  services_failed: 'Appels échoués',
  services_agreements: 'Accords demandés pour ces services',
  services_refused: 'Services refusés ou sans réponse',
}
/** Spec 043 (FR-21): a proposal, then what was done, numbers only. */
const HANDS_COUNTERS: Readonly<Record<string, string>> = {
  proposed: 'Gestes proposés',
  by_hand: 'Laissés à la personne',
  flagged: 'À vérifier',
}
const ACTED_COUNTS: Readonly<Record<string, string>> = {
  filled: 'Champs remplis',
  chosen: 'Choix faits',
  checked: 'Cases changées',
  clicked: 'Clics',
  confirmed: 'Confirmés à part',
  refused: 'Refusés',
  uncertain: 'Incertains',
}
const ACTED_ENDINGS: Readonly<Record<string, string>> = {
  done: 'terminé',
  stopped: 'arrêté',
  changed: 'la page a changé',
  declined: 'refusé par la personne',
}
const AGENT_KEYS: ReadonlySet<string> = new Set([
  ...Object.keys(HANDS_COUNTERS),
  'agent_kind',
  // Spec 015: a publication, a copy, and the version that answered.
  'version',
  'copy_id',
  'agent_version',
  'fields',
  'scope',
  'from_user_id',
  'user_id',
  'by_administrator',
  // A run and its usage (`run_details`, `rag_run_details` of the backend).
  'model_id',
  'provider',
  'mode',
  'copilot',
  'page',
  'result',
  'category',
  'reason',
  'knowledge_base_ids',
  'partial_access',
  'passages',
  ...Object.keys(ORIGIN_COUNTERS),
  'document_ids',
  'citations_kept',
  'citations_removed',
  'outcome',
  ...Object.keys(CONSUMPTION),
  // The Analyst (spec 012).
  'stage',
  'decision',
  'cadence',
  'documents_kept',
  'documents_removed',
  // The Missions (spec 033).
  'capabilities',
  ...Object.keys(TASK_COUNTERS),
  'ending',
  'calculation_outcome',
  'calculation_operations',
  'calculation_rows',
  ...Object.keys(WEB_COUNTERS),
  ...Object.keys(SERVICE_COUNTERS),
  'limits',
  'cost_micros',
  'spending_limit',
  // The automatic choice (spec 038).
  'mode_by',
  'model_by',
  'rule',
  'rules_version',
  'strength',
  'facts_model_id',
  'automatic',
  'models',
  // Launched from a method (spec 039).
  'method_id',
  // What a discussion with « Forge » opens (spec 040).
  'asked_action',
  'action_allowed',
  'screen',
  'opened',
  'opened_id',
])

/** The actions about a workflow and its runs (spec 018, FR-35). */
function isWorkflowAction(action: AuditAction): boolean {
  return action.startsWith('workflow.')
}

/** The only details shown for a workflow; anything else is dropped (spec 018, AC-24; 020, AC-19). */
const WORKFLOW_KEYS: ReadonlySet<string> = new Set([
  'fields',
  'method', // spec 039
  'step_count',
  'knowledge_base_count',
  'source',
  'emails_found',
  'emails_kept',
  'emails_read',
  'emails_partial',
  'emails_unread',
  // Spec 020 (FR-20): the shares and the owner.
  'scope',
  'from_user_id',
  'by_administrator',
  'user_id',
  'run_id',
  'model_id',
  'provider',
  'blocks',
  'result',
  'reason',
  'category',
  'failed_step',
  'limits',
  'approvals',
  'model_calls',
  'input_tokens',
  'output_tokens',
  'cost_micros',
  'spending_limit',
])

/**
 * Spec 022 (FR-25, plan P7): a sending to Google, by the run's workflow. Its kind, why it was
 * refused or failed, and numbers only: never a title, a text, a document nor the file.
 */
const RESULT_EXPORT_KEYS: ReadonlySet<string> = new Set([
  'kind',
  'reason',
  'sections',
  'tables',
  'sources',
  'with_sources',
])
/** Spec 036 (FR-16): a file made from a result. Never its title, its name, nor a text. */
const RESULT_FILE_KEYS: ReadonlySet<string> = new Set([
  'kind',
  'reason',
  'sections',
  'tables',
  'slides',
  'with_sources',
])
const EXPORT_KIND_LABELS: Readonly<Record<string, string>> = {
  word: 'Word',
  slides: 'PowerPoint',
  excel: 'Excel',
  document: 'Google Docs',
  spreadsheet: 'Google Sheets',
}
const EXPORT_COUNTERS: Readonly<Record<string, string>> = {
  sections: 'Sections',
  tables: 'Tableaux',
  slides: 'Diapositives',
  sources: 'Sources',
}
const EXPORT_REASON_LABELS: Readonly<Record<string, string>> = {
  workflow_run_not_found: 'exécution introuvable',
  result_not_recognized: 'résultat non reconnu',
  result_export_disabled: "envoi coupé dans l'organisation",
  result_has_no_table: 'aucun tableau',
  result_confidential: 'résultat tiré d’une base confidentielle',
  result_access_lost: 'accès perdu',
  export_not_authorized: 'autorisation d’envoi absente',
  export_reconnect_required: 'autorisation d’envoi à renouveler',
  result_export_in_progress: 'envoi déjà en cours',
  result_too_large: 'résultat trop volumineux',
  export_refused: 'refusé par Google',
  export_unreachable: 'Google injoignable',
  export_uncertain: 'fichier peut-être créé',
  result_files_disabled: "fichiers coupés dans l'organisation",
  result_not_a_presentation: "le résultat n'est pas une présentation",
  presentation_too_long: 'trop de diapositives',
  result_file_failed: 'fichier non fait',
}

const AGENT_KIND_LABELS: Readonly<Record<string, string>> = { rag: 'assistant sur documents' }

const SCOPE_LABELS: Readonly<Record<string, string>> = {
  person: 'une personne',
  organization: "toute l'organisation",
}

/** The fields that a change of an agent or of a workflow may name, never with their value. */
const FIELD_LABELS: Readonly<Record<string, string>> = {
  ...AGENT_FIELD_LABELS,
  steps: 'étapes',
  method: 'textes de la méthode',
}

/** Names joined by commas (fields, limits), in French; an unknown one is dropped. */
function knownNames(value: AuditDetailValue, labels: Readonly<Record<string, string>>): string {
  const names = typeof value === 'string' ? value.split(',') : []
  const known = names.filter((name) => Object.hasOwn(labels, name))
  return known.map((name) => labels[name]).join(', ')
}

const DOLLARS = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 4 })

/** An amount in millionths of a dollar (spec 012). */
function cost(value: AuditDetailValue): string {
  return typeof value === 'number' ? `${DOLLARS.format(value / 1_000_000)} $` : text(value)
}

/** The closed list of details of an entry (document, Drive, agent, spending, workflow); null: all of them. */
/** Spec 041 (FR-22): numbers and closed words, never an address, a subject nor a text. */
const SENDING_LIMITS: Readonly<Record<string, string>> = {
  batch_limit: 'Messages par envoi',
  person_limit: 'Par personne et par jour',
  organization_limit: "Pour l'organisation et par jour",
}
const SENDING_SETTING_KEYS = new Set(['before', 'after', ...Object.keys(SENDING_LIMITS)])
const EMAIL_COUNTS: Readonly<Record<string, string>> = {
  prepared: 'Préparés',
  set_aside: 'Mis de côté',
  removed: 'Retirés',
  sent: 'Envoyés',
  refused: 'Refusés',
  uncertain: 'Incertains',
  not_sent: 'Non envoyés',
}
const EMAIL_BATCH_KEYS = new Set([...Object.keys(EMAIL_COUNTS), 'reason', 'user_id', 'by_rule'])
const RULE_COUNTS: Readonly<Record<string, string>> = {
  per_sending: 'Messages par envoi',
  per_day: 'Messages par jour',
  every_days: 'Jours entre deux messages à une adresse',
  days: 'Durée en jours',
  sent: 'Envoyés',
}
const RULE_KEYS = new Set([...Object.keys(RULE_COUNTS), 'reason', 'user_id'])

function shownKeys(action: AuditAction): ReadonlySet<string> | null {
  if (isDocumentAction(action)) return DOCUMENT_KEYS
  if (isAgentAction(action)) return AGENT_KEYS
  if (action.startsWith('spending.')) return SPENDING_KEYS
  if (isWorkflowAction(action)) return WORKFLOW_KEYS
  if (action === 'workflow_run.result_exported') return RESULT_EXPORT_KEYS
  if (action === 'result.file_made') return RESULT_FILE_KEYS
  if (action.startsWith('organization.') && action.endsWith('_access_changed')) {
    return new Set(['before', 'after'])
  }
  if (action === 'organization.mail_sending_changed') return SENDING_SETTING_KEYS
  if (action === 'mail.batch_ended') return EMAIL_BATCH_KEYS
  if (action.startsWith('mail.rule_')) return RULE_KEYS
  if (action === 'organization.mail_rules_changed') return new Set(['allowed'])
  if (action === 'organization.copilot_sites_changed') return new Set(['added', 'removed'])
  if (action === 'organization.copilot_actions_changed') {
    return new Set(['before', 'after', 'added', 'removed'])
  }
  if (action === 'copilot.acted') return new Set([...Object.keys(ACTED_COUNTS), 'undone', 'ending'])
  if (action === 'organization.web_changed') {
    return new Set(['enabled', 'only_listed', 'added', 'removed'])
  }
  if (action === 'organization.public_data_changed') return new Set(['enabled'])
  if (action === 'organization.deletion_scheduled') return new Set(['due_at', 'invitations'])
  if (action === 'organization.deletion_cancelled') return new Set()
  if (action.startsWith('support.')) return new Set(['hours', 'part', 'reason', 'user_id'])
  if (action.startsWith('data_source.')) return new Set(['kind', 'level', 'audience', 'renamed', 'people', 'other_database', 'opened', 'closed', 'tables', 'table_id', 'rows', 'summary'])
  if (action.startsWith('tool_server.')) return new Set(['name', 'host', 'level', 'name_before', 'name_after', 'host_before', 'host_after', 'level_before', 'level_after', 'address_changed', 'disabled', 'sign_in', 'tool', 'kind_before', 'kind_after'])
  return isDriveAction(action) ? DRIVE_KEYS : null
}

function kbRole(value: AuditDetailValue): string {
  return lookup(KB_ROLE_LABELS, value)
}

function mediaType(value: AuditDetailValue): string {
  // `null`: the announced type is not a supported one (refused upload).
  return value === null ? 'non reconnu' : lookup(MEDIA_TYPE_LABELS, value)
}

function size(value: AuditDetailValue): string {
  return typeof value === 'number' ? formatBytes(value) : text(value)
}

function lookup(labels: Readonly<Record<string, string>>, value: AuditDetailValue): string {
  return typeof value === 'string' && Object.hasOwn(labels, value) ? labels[value] : text(value)
}

/**
 * The author: a person's name; the platform for an entry written by the worker (no actor:
 * `document.rejected_dangerous`, an expired `workflow.run`); « Inconnu » for an account that no
 * longer exists.
 */
export function actorLabel(event: Pick<AuditEvent, 'action' | 'actor'>): string {
  if (event.actor.name !== null) return event.actor.name
  const byWorker = event.action === 'document.rejected_dangerous' || event.action === 'workflow.run'
  if (event.actor.user_id === null && byWorker) {
    return 'Plateforme (contrôle automatique)'
  }
  return 'Inconnu'
}

/**
 * The name of the person `userId` designates in `event` (T087), or null: only when the server
 * named them through `subject`, for this very id, and never for an entry about a document.
 */
function subjectName(
  event: Pick<AuditEvent, 'action' | 'subject'>,
  userId: AuditDetailValue | undefined,
): string | null {
  const subject = event.subject ?? null
  if (subject === null || isDocumentAction(event.action)) return null
  return typeof userId === 'string' && subject.user_id === userId ? subject.name : null
}

const UUID_PATTERN = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** The agents of Forge, as the other screens name them. An unknown one keeps its key. */
const BUILT_IN: Readonly<Record<string, string>> = {
  rag: 'Documents',
  analyst: 'Analyste',
  mission: 'Mission',
  photo: 'Photo en tableau',
  forge: 'Forge',
  choice: 'Forge',
  guide: 'Création guidée',
  hands: 'Copilote',
  variables: 'Méthode',
  workflow: 'Workflow',
}

/**
 * "Membre 1a2b3c4d": the type, and the start of the id (the full id is in the title); a member
 * named by `subject` shows their name instead (T087).
 */
export function targetLabel(event: AuditEvent): string {
  if (event.target_type === null) return '—'
  const type = TARGET_LABELS[event.target_type]
  if (event.target_type === 'organization' || event.target_id === null) return type
  if (event.target_type === 'member') {
    const name = subjectName(event, event.target_id)
    if (name !== null) return `${type} ${name}`
  }
  // A built-in agent is named (`assistant`); a configured one has an id (spec 009).
  if (event.target_type === 'agent' && !UUID_PATTERN.test(event.target_id)) {
    if (event.target_id === 'assistant') return type
    return `${type} ${BUILT_IN[event.target_id] ?? event.target_id}`
  }
  return `${type} ${event.target_id.slice(0, 8)}`
}

export type AuditEntry = Pick<
  AuditEvent,
  'action' | 'target_type' | 'target_id' | 'details' | 'subject'
>

/**
 * The details of `event` as short French phrases, known keys first, in a stable order. The roles
 * of a base action are a base's roles; an id equal to the target is not repeated. A document
 * action shows only its document's id, type and size, its base and its reason (FR-66); a Drive
 * action, only `DRIVE_KEYS`; an agent action, only `AGENT_KEYS`; a spending one, `SPENDING_KEYS`; a
 * workflow one, `WORKFLOW_KEYS`.
 */
export function detailLines(event: AuditEntry): string[] {
  const lines: string[] = []
  const keys = shownKeys(event.action)
  const rest = Object.fromEntries(
    Object.entries(event.details).filter(([key]) => keys === null || keys.has(key)),
  )
  const take = (key: string): AuditDetailValue | undefined => {
    if (!Object.hasOwn(rest, key)) return undefined
    const value = rest[key]
    delete rest[key]
    return value
  }
  if (
    event.action === 'organization.mail_access_changed' ||
    event.action === 'organization.calendar_access_changed'
  ) {
    const labels: Readonly<Record<string, string>> = {
      off: 'coupée',
      standard: 'permise',
      confidential: 'confidentielle',
    }
    const label = (value: AuditDetailValue | undefined) =>
      typeof value === 'string' && Object.hasOwn(labels, value) ? labels[value] : 'inconnu'
    const what =
      event.action === 'organization.mail_access_changed' ? 'des courriels' : "de l'agenda"
    return [`Lecture ${what} : ${label(take('before'))} → ${label(take('after'))}`]
  }
  if (event.action === 'organization.mail_sending_changed') {
    const label = (value: AuditDetailValue | undefined) => lookup(MAIL_SENDING_LABELS, value ?? null)
    const limits = Object.entries(SENDING_LIMITS).flatMap(([key, name]) => {
      const value = take(key)
      return typeof value === 'number' ? [`${name} : ${value}`] : []
    })
    return [`Envoi : ${label(take('before'))} → ${label(take('after'))}`, ...limits]
  }
  if (event.action === 'mail.batch_ended') {
    for (const [key, name] of Object.entries(EMAIL_COUNTS)) {
      const value = take(key)
      if (typeof value === 'number' && value > 0) lines.push(`${name} : ${value}`)
    }
    const reason = take('reason')
    if (typeof reason === 'string') lines.push(`Fin : ${lookup(BATCH_REASON_LABELS, reason)}`)
    if (take('by_rule') === true) lines.push('Sans clic, selon une règle')
    return lines
  }
  if (event.action.startsWith('mail.rule_')) {
    for (const [key, name] of Object.entries(RULE_COUNTS)) {
      const value = take(key)
      if (typeof value === 'number') lines.push(`${name} : ${value}`)
    }
    const reason = take('reason')
    if (typeof reason === 'string') lines.push(`Raison : ${lookup(RULE_REASON_LABELS, reason)}`)
    return lines
  }
  if (event.action === 'organization.mail_rules_changed') {
    return [take('allowed') === true ? 'Envois automatiques permis' : 'Envois automatiques coupés']
  }
  if (event.action === 'organization.copilot_access_changed') {
    const labels: Readonly<Record<string, string>> = {
      off: 'coupé',
      standard: 'pages standard',
      confidential: 'pages confidentielles aussi',
    }
    const label = (value: AuditDetailValue | undefined) =>
      typeof value === 'string' && Object.hasOwn(labels, value) ? labels[value] : 'inconnu'
    return [`Copilote : ${label(take('before'))} → ${label(take('after'))}`]
  }
  if (event.action === 'organization.copilot_sites_changed') {
    const count = (value: AuditDetailValue | undefined) => (typeof value === 'number' ? value : 'inconnu')
    return [`Sites ajoutés : ${count(take('added'))} ; retirés : ${count(take('removed'))}`]
  }
  if (event.action === 'organization.copilot_actions_changed') {
    const count = (value: AuditDetailValue | undefined) => (typeof value === 'number' ? value : 'inconnu')
    const state = (value: AuditDetailValue | undefined) => (value === true ? 'permis' : 'coupé')
    return [
      `Agir : ${state(take('before'))} → ${state(take('after'))}`,
      `Sites ajoutés : ${count(take('added'))} ; retirés : ${count(take('removed'))}`,
    ]
  }
  if (event.action === 'copilot.acted') {
    for (const [key, name] of Object.entries(ACTED_COUNTS)) {
      const value = take(key)
      if (typeof value === 'number' && value > 0) lines.push(`${name} : ${value}`)
    }
    if (take('undone') === true) lines.push('Anciennes valeurs remises')
    const ending = take('ending')
    if (typeof ending === 'string') lines.push(`Fin : ${lookup(ACTED_ENDINGS, ending)}`)
    return lines
  }
  if (event.action === 'organization.web_changed') {
    const count = (value: AuditDetailValue | undefined) => (typeof value === 'number' ? value : 'inconnu')
    return [
      `Web : ${take('enabled') === true ? 'permis' : 'coupé'}`,
      `Liste : ${take('only_listed') === true ? 'seuls sites permis' : 'sites interdits'}`,
      `Sites ajoutés : ${count(take('added'))} ; retirés : ${count(take('removed'))}`,
    ]
  }
  if (event.action === 'organization.public_data_changed') {
    return [`Données publiques : ${take('enabled') === true ? 'permises' : 'coupées'}`]
  }
  if (event.action === 'organization.deletion_scheduled') {
    const dueAt = take('due_at')
    const invitations = take('invitations')
    if (typeof dueAt === 'string' && !Number.isNaN(Date.parse(dueAt))) {
      lines.push(`Effacement prévu le ${formatDate(dueAt)}`)
    }
    if (typeof invitations === 'number') lines.push(`Invitations annulées : ${invitations}`)
    return lines
  }
  if (event.action.startsWith('data_source.')) {
    const said = (key: string, label: string, words: Readonly<Record<string, string>>) => {
      const value = take(key)
      if (typeof value === 'string' && Object.hasOwn(words, value)) lines.push(`${label} : ${words[value]}`)
    }
    const counted = (key: string, label: string) => {
      const value = take(key)
      if (typeof value === 'number') lines.push(`${label} : ${value}`)
    }
    said('kind', 'Genre', { postgresql: 'PostgreSQL', supabase: 'Supabase' })
    said('level', 'Niveau', LEVEL_LABELS)
    said('audience', 'Ouverte', { admins: 'aux administrateurs', members: 'à tous les membres', chosen: 'à des personnes choisies' })
    if (take('renamed') === true) lines.push('Nom modifié')
    if (event.details.audience === 'chosen') counted('people', 'Personnes')
    if (take('other_database') === true) lines.push('Autre base : tables fermées')
    counted('opened', 'Tables ouvertes')
    counted('closed', 'Tables fermées')
    counted('tables', 'Tables au total')
    counted('rows', 'Lignes')
    if (event.action === 'data_source.taken') lines.push(take('summary') === true ? 'Résumé' : 'Détail')
    return lines
  }
  if (event.action.startsWith('support.')) {
    const [hours, part, reason] = [take('hours'), take('part'), take('reason')]
    if (typeof hours === 'number') lines.push(`Durée : ${hours} h`)
    if (typeof part === 'string' && Object.hasOwn(SHEET_PART_LABELS, part)) {
      lines.push(`Partie : ${SHEET_PART_LABELS[part as SupportSheetPart]}`)
    }
    if (typeof reason === 'string' && Object.hasOwn(SUPPORT_END_LABELS, reason)) {
      lines.push(`Raison : ${SUPPORT_END_LABELS[reason as SupportEndReason]}`)
    }
    return lines
  }
  if (isWorkflowAction(event.action)) {
    const source = take('source')
    if (source === 'mail' || source === 'calendar' || source === 'bases') {
      lines.push(`Source : ${{ mail: 'courriels', calendar: 'agenda', bases: 'bases' }[source]}`)
    }
    // The counts of an agenda have the names of those of the mail (spec 029, plan P8).
    const items = source === 'calendar' ? 'Événements' : 'Courriels'
    const itemCounts = {
      emails_found: 'trouvés',
      emails_kept: 'gardés',
      emails_read: 'lus',
      emails_partial: 'lus en partie',
      emails_unread: 'non lus',
    }
    for (const [key, label] of Object.entries(itemCounts)) {
      const count = take(key)
      if (typeof count === 'number') lines.push(`${items} ${label} : ${count}`)
    }
  }
  const isTarget = (type: AuditTargetType, value: AuditDetailValue | undefined) =>
    event.target_type === type && value === event.target_id
  const baseRoles = isKnowledgeBaseAction(event.action)
  const roleOf = baseRoles ? kbRole : role
  const roleWord = baseRoles ? 'Rôle dans la base' : 'Rôle'
  const ofWorkflow = isWorkflowAction(event.action)

  const fromName = take('from_name')
  const toName = take('to_name')
  if (fromName !== undefined || toName !== undefined) {
    lines.push(`« ${text(fromName ?? null)} » → « ${text(toName ?? null)} »`)
  }
  const name = take('name')
  if (name !== undefined) lines.push(`Nom : ${text(name)}`)
  // The level of a base (FR-55), before and after (AC-16).
  const fromLevel = take('from_level')
  const toLevel = take('to_level')
  if (fromLevel !== undefined || toLevel !== undefined) {
    const before = lookup(LEVEL_LABELS, fromLevel ?? null)
    lines.push(`Niveau : ${before} → ${lookup(LEVEL_LABELS, toLevel ?? null)}`)
  }
  const level = take('level')
  if (level !== undefined) lines.push(`Niveau : ${lookup(LEVEL_LABELS, level)}`)
  // An agent (spec 009, FR-22): its type, the fields changed, its owner before the change.
  const agentKind = take('agent_kind')
  if (agentKind !== undefined) lines.push(`Type d'assistant : ${lookup(AGENT_KIND_LABELS, agentKind)}`)
  const version = take('version') ?? take('agent_version')
  if (version !== undefined) {
    lines.push(`Version : ${version === 'trial' ? 'essai du brouillon' : text(version)}`)
  }
  const copyId = take('copy_id')
  if (copyId !== undefined) lines.push(`Copie : ${text(copyId)}`)
  const fields = take('fields')
  if (fields !== undefined) {
    lines.push(`Champs modifiés : ${knownNames(fields, FIELD_LABELS) || 'aucun'}`)
  }
  // A workflow (spec 018, FR-35): its size; then its run, by id. A method (spec 039) is one.
  if (take('method') === true) lines.push('Méthode')
  const methodId = take('method_id')
  if (methodId !== undefined) lines.push(`Méthode : ${text(methodId)}`)
  const stepCount = take('step_count')
  if (stepCount !== undefined) lines.push(`Nombre d'étapes : ${text(stepCount)}`)
  const baseCount = take('knowledge_base_count')
  if (baseCount !== undefined) lines.push(`Nombre de bases : ${text(baseCount)}`)
  const runId = take('run_id')
  if (runId !== undefined) lines.push(`Exécution : ${text(runId)}`)
  const previousOwner = take('from_user_id')
  if (previousOwner !== undefined) {
    lines.push(`Ancien propriétaire : ${previousOwner === null ? 'aucun' : text(previousOwner)}`)
  }
  // The person concerned: named by `subject` (T087), else by id.
  const userId = take('user_id')
  if (userId !== undefined) {
    const designated = ['agent.owner_changed', 'workflow.owner_changed'].includes(event.action)
    const who = designated ? 'Nouveau propriétaire' : 'Personne concernée'
    lines.push(`${who} : ${subjectName(event, userId) ?? text(userId)}`)
  }
  const scope = take('scope')
  if (scope !== undefined) lines.push(`Portée : ${lookup(SCOPE_LABELS, scope)}`)
  const byAdministrator = take('by_administrator')
  if (byAdministrator !== undefined) {
    lines.push(`Supprimé par un administrateur : ${text(byAdministrator)}`)
  }
  const fromRole = take('from_role')
  const toRole = take('to_role')
  if (fromRole !== undefined || toRole !== undefined) {
    const change = `${roleOf(fromRole ?? null)} → ${roleOf(toRole ?? null)}`
    lines.push(baseRoles ? `${roleWord} : ${change}` : change)
  }
  const single = take('role')
  if (single !== undefined) lines.push(`${roleWord} : ${roleOf(single)}`)
  const permission = take('permission')
  if (permission !== undefined) lines.push(`Permission : ${lookup(PERMISSION_LABELS, permission)}`)
  // Model rules, before and after (FR-15; spec 004, AC-67).
  const fromAllowed = take('from_allowed_model_ids')
  const toAllowed = take('to_allowed_model_ids')
  if (fromAllowed !== undefined || toAllowed !== undefined) {
    lines.push(`Modèles autorisés : ${idList(fromAllowed ?? null)} → ${idList(toAllowed ?? null)}`)
  }
  const fromDefault = take('from_default_model_id')
  const toDefault = take('to_default_model_id')
  if (fromDefault !== undefined || toDefault !== undefined) {
    lines.push(`Modèle par défaut : ${text(fromDefault ?? null)} → ${text(toDefault ?? null)}`)
  }
  const fromConfidential = take('from_confidential_model_ids')
  const toConfidential = take('to_confidential_model_ids')
  if (fromConfidential !== undefined || toConfidential !== undefined) {
    const before = idList(fromConfidential ?? null)
    const after = idList(toConfidential ?? null)
    lines.push(`Modèles permis pour les bases confidentielles : ${before} → ${after}`)
  }
  for (const [strength, label] of Object.entries(STRENGTH_LABELS)) {
    const before = take(`from_${strength}_model_id`) ?? null
    const after = take(`to_${strength}_model_id`) ?? null
    if (before === after) continue
    const name = (value: AuditDetailValue) => (value === null ? 'par défaut' : text(value))
    lines.push(`Modèle « ${label} » : ${name(before)} → ${name(after)}`)
  }
  // The Analyst (spec 012): which of its two runs, or what became of its plan.
  const stage = take('stage')
  if (stage !== undefined) lines.push(`Étape : ${lookup(STAGE_LABELS, stage)}`)
  // A regular task (spec 063, FR-13): its rhythm, or why it is paused.
  const cadence = take('cadence')
  if (cadence !== undefined) lines.push(`Rythme : ${lookup(CADENCE_LABELS, cadence)}`)
  if (event.action === 'agent.regular_paused') {
    const why = take('reason')
    if (why !== undefined) lines.push(lookup(PAUSE_SENTENCES_OF_JOURNAL, why))
  }
  const decision = take('decision')
  if (decision !== undefined) lines.push(`Décision : ${lookup(DECISION_LABELS, decision)}`)
  // An agent run (FR-29): model, provider, mode, result.
  const modelId = take('model_id')
  const provider = take('provider') ?? null
  if (modelId !== undefined && modelId !== null) {
    const by = isProvider(provider) ? ` (${PROVIDER_LABELS[provider]})` : ''
    lines.push(`Modèle : ${text(modelId)}${by}`)
  }
  const mode = take('mode')
  if (mode !== undefined) {
    const labels = event.action === 'agent.mode_chosen' ? CHOICE_MODE_LABELS : MODE_LABELS
    lines.push(`Mode : ${lookup(labels, mode)}`)
  }
  const rule = take('rule')
  if (rule !== undefined) lines.push(`Règle : ${lookup(RULE_LABELS, rule)}`)
  const rulesVersion = take('rules_version')
  if (rulesVersion !== undefined) lines.push(`Version des règles : ${text(rulesVersion)}`)
  const strength = take('strength')
  if (strength !== undefined) lines.push(`Force : ${lookup(STRENGTH_LABELS, strength)}`)
  const modeBy = take('mode_by')
  if (modeBy !== undefined) lines.push(`Mode choisi par : ${lookup(CHOSEN_BY_LABELS, modeBy)}`)
  const modelBy = take('model_by')
  if (modelBy !== undefined) lines.push(`Modèle choisi par : ${lookup(CHOSEN_BY_LABELS, modelBy)}`)
  const action = take('asked_action')
  if (action !== undefined) lines.push(`Action : ${lookup(FORGE_ACTION_LABELS, action)}`)
  const allowed = take('action_allowed')
  if (allowed !== undefined) lines.push(`Action permise : ${text(allowed)}`)
  const openedScreen = take('screen')
  if (openedScreen !== undefined) lines.push(`Écran : ${lookup(SCREEN_LABELS, openedScreen)}`)
  const opened = take('opened')
  const openedId = take('opened_id')
  if (opened !== undefined) {
    lines.push(`Ouvert : ${lookup(FOUND_LABELS, opened)} ${text(openedId ?? null)}`)
  }
  const factsModel = take('facts_model_id')
  if (factsModel !== undefined) lines.push(`Demande lue par : ${text(factsModel)}`)
  const automatic = take('automatic')
  if (automatic !== undefined) lines.push(`Modèle choisi par Forge : ${text(automatic)}`)
  const models = take('models')
  if (models !== undefined) lines.push(`Modèles : ${idList(models)}`)
  const result = take('result')
  if (result !== undefined) {
    const ofRun = ofWorkflow ? WORKFLOW_RESULT_LABELS : RESULT_LABELS
    const labels = event.action === 'workflow.proposed' ? PROPOSAL_RESULT_LABELS : ofRun
    lines.push(`Résultat : ${lookup(labels, result)}`)
  }
  const blocks = take('blocks')
  if (blocks !== undefined) lines.push(`Blocs : ${knownNames(blocks, BLOCK_LABELS)}`)
  const failedStep = take('failed_step')
  if (typeof failedStep === 'number') lines.push(`Étape en échec : ${failedStep + 1}`)
  const approvals = take('approvals')
  if (approvals !== undefined) lines.push(`Validations accordées : ${text(approvals)}`)
  const category = take('category')
  if (category !== undefined) lines.push(`Catégorie : ${lookup(CATEGORY_LABELS, category)}`)
  // Usage of the bases (FR-67, AC-81): a RAG run or a direct search; ids and counts only.
  const bases = take('knowledge_base_ids')
  if (bases !== undefined) lines.push(`Bases : ${idList(bases)}`)
  const partialAccess = take('partial_access')
  if (partialAccess !== undefined) lines.push(`Accès partiel : ${text(partialAccess)}`)
  const passages = take('passages')
  if (passages !== undefined) lines.push(`Passages : ${text(passages)}`)
  // Spec 007 (FR-23): the passages given, by the ranking that found them (numbers only).
  for (const [key, label] of Object.entries(ORIGIN_COUNTERS)) {
    const count = take(key)
    if (count !== undefined) lines.push(`${label} : ${text(count)}`)
  }
  const planKept = take('documents_kept')
  if (planKept !== undefined) lines.push(`Documents gardés : ${text(planKept)}`)
  const planRemoved = take('documents_removed')
  if (planRemoved !== undefined) lines.push(`Documents retirés : ${text(planRemoved)}`)
  const capabilities = take('capabilities')
  if (capabilities !== undefined) {
    lines.push(`Actions : ${knownNames(capabilities, { ...BLOCK_LABELS, ...CAPABILITY_LABELS })}`)
  }
  for (const [key, label] of Object.entries(TASK_COUNTERS)) {
    const count = take(key)
    if (count !== undefined) lines.push(`${label} : ${text(count)}`)
  }
  const ending = take('ending')
  if (ending !== undefined) lines.push(`État final : ${lookup(ENDING_LABELS, ending)}`)
  const calculated = take('calculation_outcome')
  if (calculated !== undefined) lines.push(`Calcul : ${lookup(CALCULATION_LABELS, calculated)}`)
  const operations = take('calculation_operations')
  if (operations !== undefined) {
    lines.push(`Opérations : ${knownNames(operations, OPERATION_LABELS)}`)
  }
  const rowsRead = take('calculation_rows')
  if (rowsRead !== undefined) lines.push(`Lignes lues : ${lookup(ROW_LABELS, rowsRead)}`)
  for (const [key, label] of Object.entries({
    ...WEB_COUNTERS,
    ...SERVICE_COUNTERS,
    ...HANDS_COUNTERS,
  })) {
    const count = take(key)
    if (count !== undefined) lines.push(`${label} : ${text(count)}`)
  }
  const limits = take('limits')
  if (limits !== undefined) {
    lines.push(`Limites atteintes : ${knownNames(limits, ANALYSIS_LIMIT_LABELS) || 'aucune'}`)
  }
  const documents = take('document_ids')
  if (documents !== undefined) lines.push(`Documents : ${idList(documents)}`)
  const kept = take('citations_kept')
  if (kept !== undefined) lines.push(`Sources gardées : ${text(kept)}`)
  const removed = take('citations_removed')
  if (removed !== undefined) lines.push(`Sources retirées : ${text(removed)}`)
  const outcome = take('outcome')
  if (outcome !== undefined) lines.push(`Issue : ${lookup(RAG_OUTCOME_LABELS, outcome)}`)
  for (const [key, label] of Object.entries(CONSUMPTION)) {
    const used = take(key)
    if (used !== undefined) lines.push(`${label} : ${text(used)}`)
  }
  const spent = take('cost_micros')
  if (spent !== undefined) lines.push(`Coût : ${cost(spent)}`)
  // Spec 013: the limits, before and after; the one that a run reached.
  for (const [key, label] of Object.entries(LIMIT_CHANGES)) {
    const before = take(`from_${key}`)
    const after = take(`to_${key}`)
    if (before === undefined && after === undefined) continue
    const amount = (value = null as AuditDetailValue) => (value === null ? 'aucune' : cost(value))
    lines.push(`${label} : ${amount(before)} → ${amount(after)}`)
  }
  const reached = take('spending_limit')
  if (reached !== undefined) {
    lines.push(`Limite de dépense atteinte : ${lookup(SPENDING_LIMIT_LABELS, reached)}`)
  }
  // What Drive did for a question (spec 006, FR-57): for the operator of the platform only.
  for (const key of OPERATOR_ONLY_DETAILS) take(key)
  // A document (FR-66): its id (the target, else a line), type and size; then its base.
  const documentId = take('document_id')
  if (documentId !== undefined && !isTarget('document', documentId)) {
    lines.push(`Document : ${text(documentId)}`)
  }
  const media = take('media_type')
  if (media !== undefined) lines.push(`Type : ${mediaType(media)}`)
  const bytes = take('size_bytes')
  if (bytes !== undefined) lines.push(`Taille : ${size(bytes)}`)
  const base = take('knowledge_base_id')
  if (base !== undefined && !isTarget('knowledge_base', base)) lines.push(`Base : ${text(base)}`)
  // A Drive mount: its holder, before and after a takeover, and its folder, by id.
  const previousHolder = take('previous_holder_id')
  const holder = take('holder_id')
  if (holder !== undefined) {
    const before = previousHolder === undefined ? '' : `${text(previousHolder)} → `
    lines.push(`Titulaire : ${before}${text(holder)}`)
  }
  const folder = take('folder_id')
  if (folder !== undefined) lines.push(`Dossier : ${text(folder)}`)
  const mount = take('mount_id')
  if (mount !== undefined && !isTarget('drive_mount', mount)) {
    lines.push(`Branchement : ${text(mount)}`)
  }
  const documentCount = take('document_count')
  if (documentCount !== undefined) {
    const deletedWith = isDriveAction(event.action) ? 'le branchement' : 'la base'
    lines.push(`Documents supprimés avec ${deletedWith} : ${text(documentCount)}`)
  }
  if (SYNC_ACTIONS.has(event.action)) {
    const counted = (labels: Readonly<Record<string, string>>) =>
      Object.entries(labels).flatMap(([key, label]) => {
        const count = take(key)
        return count === undefined || count === 0 ? [] : [[text(count), label] as const]
      })
    const changes = counted(SYNC_COUNTERS).map(([count, label]) => `${count} ${label}`)
    lines.push(`Fichiers : ${changes.join(', ') || 'aucun changement'}`)
    const ignored = counted(IGNORED_COUNTERS).map(([count, label]) => `${count} (${label})`)
    if (ignored.length > 0) lines.push(`Fichiers ignorés : ${ignored.join(', ')}`)
  }
  // A sending to Google (spec 022): the kind of file and what it held; the setting changed.
  const exportKind = take('kind')
  if (exportKind !== undefined) lines.push(`Fichier : ${lookup(EXPORT_KIND_LABELS, exportKind)}`)
  for (const [key, label] of Object.entries(EXPORT_COUNTERS)) {
    const count = take(key)
    if (count !== undefined) lines.push(`${label} : ${text(count)}`)
  }
  const withSources = take('with_sources')
  if (withSources !== undefined) lines.push(`Avec les sources : ${withSources ? 'oui' : 'non'}`)
  const enabled = take('enabled')
  if (enabled !== undefined) {
    const ofFiles = event.action === 'organization.result_files_changed'
    const what = ofFiles ? 'Fichiers' : 'Envoi vers Google'
    lines.push(`${what} : ${enabled ? 'permis' : ofFiles ? 'coupés' : 'coupé'}`)
  }
  const reason = take('reason')
  if (reason !== undefined) {
    const ofExport =
      event.action === 'workflow_run.result_exported' || event.action === 'result.file_made'
    const labels = ofExport ? EXPORT_REASON_LABELS : ofWorkflow ? WORKFLOW_REASON_LABELS : REASON_LABELS
    lines.push(`Motif : ${lookup(labels, reason)}`)
  }
  for (const [key, value] of Object.entries(rest)) lines.push(`${key} : ${text(value)}`)
  return lines
}
