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
 */
import type {
  AuditAction,
  AuditDetailValue,
  AuditEvent,
  AuditOutcome,
  AuditTargetType,
  ModelProvider,
  Permission,
} from '../../lib/api'
import { PROVIDER_LABELS } from '../../lib/models'
import { ROLE_LABELS, isRole } from '../../lib/roles'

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
  'agent.run': "Exécution d'agent",
  // Spec 004: provisional labels (brought forward in T020; each action and its display in T070).
  'knowledge_base.created': 'Base de connaissances créée',
  'knowledge_base.renamed': 'Base de connaissances renommée',
  'knowledge_base.level_changed': "Niveau d'une base modifié",
  'knowledge_base.deleted': 'Base de connaissances supprimée',
  'knowledge_base.admin_access': 'Accès administrateur à une base',
  'knowledge_base.owner_designated': "Propriétaire d'une base désigné",
  'knowledge_base.ownerless': 'Base sans propriétaire',
  'knowledge_base.access_denied': 'Accès à une base refusé (non membre)',
  'knowledge_base.search': 'Recherche dans des bases',
  'kb_member.added': "Membre d'une base ajouté",
  'kb_member.removed': "Membre d'une base retiré",
  'kb_member.role_changed': 'Rôle dans une base modifié',
  'kb_member.lost': "Adhésion à une base perdue (départ de l'organisation)",
  'document.uploaded': 'Document déposé',
  'document.upload_rejected': 'Dépôt refusé',
  'document.rejected_dangerous': 'Document refusé pour raison de sécurité',
  'document.deleted': 'Document supprimé',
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
  agent: 'Agent',
  // Spec 004: provisional labels (brought forward in T005; detailed display in T070).
  knowledge_base: 'Base de connaissances',
  document: 'Document',
}

const PERMISSION_LABELS: Readonly<Record<Permission, string>> = {
  'organization:read': "voir l'organisation",
  'organization:leave': "quitter l'organisation",
  'organization:rename': "renommer l'organisation",
  'agents:use': 'utiliser les agents',
  'members:read': 'voir les membres',
  'members:manage': 'gérer les membres',
  'admins:manage': 'gérer les Admins',
  'owners:manage': 'gérer les Propriétaires',
  'audit:read': 'consulter le journal',
  'models:read': 'voir les modèles',
  'models:manage': 'gérer les modèles',
  // Spec 004: provisional labels (brought forward in T019; detailed display in T070).
  'knowledge_bases:use': 'utiliser les bases de connaissances',
  'knowledge_bases:administer': 'administrer les bases de connaissances',
}

const REASON_LABELS: Readonly<Record<string, string>> = {
  last_owner: 'dernier Propriétaire',
  // Refusals of a run before it starts (spec 003, FR-29).
  model_not_allowed: 'modèle non autorisé',
  conversation_model_fixed: 'modèle de la conversation non modifiable',
  conversation_model_unavailable: 'modèle de la conversation plus utilisable',
  default_model_unavailable: 'modèle par défaut indisponible',
  no_usable_model: 'aucun modèle utilisable',
}

const MODE_LABELS: Readonly<Record<string, string>> = {
  invoke: 'réponse complète',
  stream: 'en flux',
}

const RESULT_LABELS: Readonly<Record<string, string>> = {
  completed: 'terminée',
  provider_error: 'erreur du fournisseur',
  agent_error: "erreur de l'agent",
  interrupted: 'interrompue',
  refused: 'refusée',
}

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

/** Ids joined by commas (`AUDIT_ID_SEPARATOR` of the backend), shown separated by « , ». */
function idList(value: AuditDetailValue): string {
  return typeof value === 'string' && value !== '' ? value.split(',').join(', ') : text(value)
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

function lookup(labels: Readonly<Record<string, string>>, value: AuditDetailValue): string {
  return typeof value === 'string' && Object.hasOwn(labels, value) ? labels[value] : text(value)
}

/** "Membre 1a2b3c4d": the type, and the start of the id (the full id is in the title). */
export function targetLabel(event: AuditEvent): string {
  if (event.target_type === null) return '—'
  const type = TARGET_LABELS[event.target_type]
  if (event.target_type === 'organization' || event.target_id === null) return type
  // An agent is named (`assistant`), not identified by a UUID.
  if (event.target_type === 'agent') return `${type} ${event.target_id}`
  return `${type} ${event.target_id.slice(0, 8)}`
}

/** The details as short French phrases, known keys first, in a stable order. */
export function detailLines(details: AuditEvent['details']): string[] {
  const lines: string[] = []
  const rest = { ...details }
  const take = (key: string): AuditDetailValue | undefined => {
    if (!Object.hasOwn(rest, key)) return undefined
    const value = rest[key]
    delete rest[key]
    return value
  }

  const fromName = take('from_name')
  const toName = take('to_name')
  if (fromName !== undefined || toName !== undefined) {
    lines.push(`« ${text(fromName ?? null)} » → « ${text(toName ?? null)} »`)
  }
  const name = take('name')
  if (name !== undefined) lines.push(`Nom : ${text(name)}`)
  const fromRole = take('from_role')
  const toRole = take('to_role')
  if (fromRole !== undefined || toRole !== undefined) {
    lines.push(`${role(fromRole ?? null)} → ${role(toRole ?? null)}`)
  }
  const single = take('role')
  if (single !== undefined) lines.push(`Rôle : ${role(single)}`)
  const permission = take('permission')
  if (permission !== undefined) lines.push(`Permission : ${lookup(PERMISSION_LABELS, permission)}`)
  // Model rules, before and after (FR-15).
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
  // An agent run (FR-29): model, provider, mode, result.
  const modelId = take('model_id')
  const provider = take('provider') ?? null
  if (modelId !== undefined && modelId !== null) {
    const by = isProvider(provider) ? ` (${PROVIDER_LABELS[provider]})` : ''
    lines.push(`Modèle : ${text(modelId)}${by}`)
  }
  const mode = take('mode')
  if (mode !== undefined) lines.push(`Mode : ${lookup(MODE_LABELS, mode)}`)
  const result = take('result')
  if (result !== undefined) lines.push(`Résultat : ${lookup(RESULT_LABELS, result)}`)
  const category = take('category')
  if (category !== undefined) lines.push(`Catégorie : ${lookup(CATEGORY_LABELS, category)}`)
  const reason = take('reason')
  if (reason !== undefined) lines.push(`Motif : ${lookup(REASON_LABELS, reason)}`)
  for (const [key, value] of Object.entries(rest)) lines.push(`${key} : ${text(value)}`)
  return lines
}
