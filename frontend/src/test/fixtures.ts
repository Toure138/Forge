/** Test data shared by several tests (Acme: Alice Owner, Bob Admin, Carole Member, Dave Guest). */
import type {
  ActiveOrganization,
  CatalogModel,
  Invitation,
  KnowledgeBaseSummary,
  Member,
  Permission,
  Role,
  UsableModels,
} from '../lib/api'

const member = (name: string, role: Member['role']): Member => ({
  user_id: `u-${name.toLowerCase()}`,
  name,
  email: `${name.toLowerCase()}@acme.test`,
  picture_url: null,
  role,
  joined_at: '2026-11-01T09:00:00Z',
})

export const ALICE = member('Alice', 'owner')
export const BOB = member('Bob', 'admin')
export const CAROLE = member('Carole', 'member')
export const DAVE = member('Dave', 'guest')
export const MEMBERS = [ALICE, BOB, CAROLE, DAVE]

export const INVITATION: Invitation = {
  id: 'inv-erin',
  email: 'erin@example.test',
  role: 'member',
  invited_by: { user_id: BOB.user_id, name: 'Bob' },
  created_at: '2026-11-20T09:00:00Z',
  expires_at: '2026-11-27T09:00:00Z',
}

export const GUEST_PERMISSIONS: Permission[] = ['organization:leave', 'organization:read']
// Spec 004 (FR-65): `knowledge_bases:use` from Member up, `knowledge_bases:administer` from Admin.
export const MEMBER_PERMISSIONS: Permission[] = [
  'agents:use',
  'knowledge_bases:use',
  ...GUEST_PERMISSIONS,
]
export const ADMIN_PERMISSIONS: Permission[] = [
  ...MEMBER_PERMISSIONS,
  'audit:read',
  'knowledge_bases:administer',
  'members:manage',
  'members:read',
  'models:manage',
  'models:read',
]
export const OWNER_PERMISSIONS: Permission[] = [
  ...ADMIN_PERMISSIONS,
  'admins:manage',
  'organization:rename',
  'owners:manage',
]

export const AS_ADMIN: ActiveOrganization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'admin',
  permissions: ADMIN_PERMISSIONS,
}
export const AS_OWNER: ActiveOrganization = {
  ...AS_ADMIN,
  role: 'owner',
  permissions: OWNER_PERMISSIONS,
}
/** Carole's view of Acme (Member). */
export const AS_MEMBER: ActiveOrganization = {
  ...AS_ADMIN,
  role: 'member',
  permissions: MEMBER_PERMISSIONS,
}

export const PERMISSIONS_OF: Readonly<Record<Role, Permission[]>> = {
  owner: OWNER_PERMISSIONS,
  admin: ADMIN_PERMISSIONS,
  member: MEMBER_PERMISSIONS,
  guest: GUEST_PERMISSIONS,
}

/** Catalog entries as `GET /api/agents/{name}/models` returns them (spec 003). */
export const OPUS_MODEL: CatalogModel = {
  id: 'anthropic:claude-opus-5-5',
  provider: 'anthropic',
  display_name: 'Claude Opus 5.5',
  description: "Modèle le plus capable d'Anthropic, pour le raisonnement et les agents.",
  capabilities: ['reasoning', 'streaming', 'tools'],
  context_window: 1_000_000,
  pricing: 'per_token',
  cost: { input_usd_per_mtok: 4, output_usd_per_mtok: 20 },
  data_destination: 'anthropic',
  status: 'available',
}
export const GEMINI_MODEL: CatalogModel = {
  ...OPUS_MODEL,
  id: 'google_genai:gemini-3.5-flash',
  provider: 'google_genai',
  display_name: 'Gemini 3.5 Flash',
  description: "Modèle rapide de Google, avec réflexion et appels d'outils.",
  context_window: 1_048_576,
  pricing: 'unconfirmed', // not confirmed on the official pricing page yet (review M1)
  cost: null,
  data_destination: 'google',
}
/** Acme's initial state (FR-9): the platform default only. */
export const USABLE_DEFAULT_ONLY: UsableModels = {
  models: [OPUS_MODEL],
  default_model_id: OPUS_MODEL.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}
/** The local model (spec 004): the only one Acme permits for confidential bases (AC-84). */
export const QWEN_MODEL: CatalogModel = {
  ...OPUS_MODEL,
  id: 'ollama:qwen3:1.7b',
  provider: 'ollama',
  display_name: 'Qwen3 1.7B (local)',
  description: 'Modèle local, exécuté sur la plateforme.',
  capabilities: ['streaming'],
  context_window: 32_768,
  pricing: 'platform',
  cost: null,
  data_destination: 'platform',
}

/** Alice's bases in Acme (spec 004): « RH » is confidential, « Contrats » standard. */
export const KB_RH: KnowledgeBaseSummary = {
  id: '3d0c5b8e-1f2a-4c6d-8e9f-0a1b2c3d4e5f',
  name: 'RH',
  level: 'confidential',
  my_role: 'owner',
  document_count: 4,
}
export const KB_CONTRATS: KnowledgeBaseSummary = {
  id: '7a6b5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c2d',
  name: 'Contrats',
  level: 'standard',
  my_role: 'reader',
  document_count: 12,
}
