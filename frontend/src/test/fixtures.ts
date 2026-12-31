/** Test data shared by several tests (Acme: Alice Owner, Bob Admin, Carole Member, Dave Guest). */
import type {
  ActiveOrganization,
  CatalogModel,
  ConfiguredAgentDetail,
  ConfiguredAgentDraft,
  ConfiguredAgentSummary,
  DriveConnection,
  DriveFile,
  DriveFilePage,
  DriveFolder,
  DriveMount,
  DriveMountList,
  Invitation,
  KnowledgeBaseSummary,
  LaunchPreview,
  Member,
  MySpending,
  Permission,
  Role,
  SpendingOverview,
  SpendingRefusal,
  UsableModels,
  WorkflowDetail,
  WorkflowSummary,
} from '../lib/api'
import { type Handler, json } from './fetch'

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

const person = ({ user_id, name, role }: Member) => ({ user_id, name, role })

export const INVITATION: Invitation = {
  id: 'inv-erin',
  email: 'erin@example.test',
  role: 'member',
  invited_by: { user_id: BOB.user_id, name: 'Bob' },
  created_at: '2026-11-20T09:00:00Z',
  expires_at: '2026-11-27T09:00:00Z',
}

// Spec 009 (FR-15): a Guest only uses the agents shared with them.
export const GUEST_PERMISSIONS: Permission[] = [
  'conversations:manage_own',
  'configured_agents:use',
  'organization:leave',
  'organization:read',
  'spending:read_own',
]
// Spec 004 (FR-65): `knowledge_bases:use` from Member up, `knowledge_bases:administer` from Admin.
// Spec 006 (FR-55): `drive:connect` from Member up.
// Spec 009: `configured_agents:create` from Member up, `:administer` from Admin.
// Spec 013: `spending:read_own` for everyone, `spending:manage` from Admin.
// Spec 018 (FR-1): `workflows:use` from Member up. Spec 020: `workflows:administer` from Admin.
// Spec 017 (FR-2): `attachments:add` from Member up.
// Spec 022: `results:export` from Member up, `results:manage_export` from Admin.
// Spec 037: `web:use` from Member up, `web:manage` from Admin.
// Spec 042: `copilot:use` from Member up, `copilot:manage` from Admin.
export const MEMBER_PERMISSIONS: Permission[] = [
  'agents:use',
  'attachments:add',
  'configured_agents:create',
  'copilot:use',
  'drive:connect',
  'knowledge_bases:use',
  'mail:connect',
  'calendar:connect',
  'mail:send',
  'results:export',
  'results:download',
  'web:use',
  'workflows:use',
  ...GUEST_PERMISSIONS,
]
export const ADMIN_PERMISSIONS: Permission[] = [
  ...MEMBER_PERMISSIONS,
  'audit:read',
  'configured_agents:administer',
  'copilot:manage',
  'knowledge_bases:administer',
  'members:manage',
  'members:read',
  'models:manage',
  'models:read',
  'mail:manage',
  'mail:manage_sending',
  'calendar:manage',
  'results:manage_export',
  'spending:manage',
  'support:read',
  'tool_servers:manage',
  'data_sources:manage',
  'web:manage',
  'workflows:administer',
]
export const OWNER_PERMISSIONS: Permission[] = [
  ...ADMIN_PERMISSIONS,
  'admins:manage',
  'organization:delete',
  'organization:rename',
  'owners:manage',
  'support:manage',
]

export const AS_ADMIN: ActiveOrganization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'admin',
  permissions: ADMIN_PERMISSIONS,
  result_export_enabled: true,
  result_files_enabled: true,
  public_data: true,
  mail_access: 'off',
  calendar_access: 'off',
  mail_sending: 'off',
  copilot_access: 'off',
  support_available: false,
  forge_home: false,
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
  description: "Modèle le plus capable d'Anthropic, pour le raisonnement et les assistants.",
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

/** « Juridique » (spec 009), Alice's, as Eve sees it: she reads « Contrats » but not « RH ». */
export const AGENT_JURIDIQUE: ConfiguredAgentSummary = {
  id: '5b1f7c2e-9d3a-4e8b-8c6d-1a2b3c4d5e6f',
  name: 'Juridique',
  description: 'Répond sur les contrats en cours et leurs avenants.',
  kind: 'rag',
  owner_name: ALICE.name,
  is_owner: false,
  readable_knowledge_bases: 1,
  total_knowledge_bases: 2,
  suggested_questions: [],
  has_draft: false,
  is_favorite: false,
}

/** The same agent for Alice, its owner: she lost her access to one of its bases (AC-20). */
export const LOST_BASE_ID = '9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a'
export const JURIDIQUE_DETAIL: ConfiguredAgentDetail = {
  id: AGENT_JURIDIQUE.id,
  kind: 'rag',
  name: AGENT_JURIDIQUE.name,
  description: AGENT_JURIDIQUE.description,
  instructions: 'Réponds en trois phrases au plus.',
  default_model_id: null,
  knowledge_bases: [
    { id: KB_CONTRATS.id, name: KB_CONTRATS.name },
    { id: LOST_BASE_ID, name: null },
  ],
  suggested_questions: [],
  version: 3,
  draft: null,
  shared_with_organization: false,
  shares: [{ user_id: DAVE.user_id, name: DAVE.name, email: DAVE.email }],
}

/** The same agent, with a draft that differs from its version 3 by `changes` (spec 015). */
export function withDraft(changes: Partial<ConfiguredAgentDraft> = {}): ConfiguredAgentDetail {
  const { name, description, instructions, default_model_id, knowledge_bases, suggested_questions } =
    JURIDIQUE_DETAIL
  const content = { name, description, instructions, default_model_id, knowledge_bases, suggested_questions }
  const saved = { revision: 'c0ffee00-0000-4000-8000-000000000001', updated_at: '2026-12-29T09:00:00Z' }
  return { ...JURIDIQUE_DETAIL, draft: { ...content, ...saved, ...changes } }
}

// --- Workflows (spec 018) ------------------------------------------------------------------------

/** Example A of the spec, Carole's: she can no longer read one of its two bases. */
export const WORKFLOW_DETAIL: WorkflowDetail = {
  id: '8e4cafb1-2a6d-4b1e-9f90-4d5e6f708192',
  name: 'Comparer des contrats',
  description: 'Préavis, pénalités et durée, contrat par contrat.',
  waiting_runs: [],
  default_model_id: null,
  knowledge_bases: [
    { id: KB_CONTRATS.id, name: KB_CONTRATS.name },
    { id: LOST_BASE_ID, name: null },
  ],
  steps: [
    {
      block: 'ask',
      name: 'Que voulez-vous comparer ?',
      questions: [
        { text: 'Type de contrat', kind: 'short', required: true },
        { text: 'Points à comparer', kind: 'long', required: false },
      ],
    },
    {
      block: 'search',
      name: 'Trouver les contrats',
      mode: 'topic',
      text: 'contrat',
      question_indexes: [0],
      recent_days: 30,
      max_documents: 12,
    },
    { block: 'approve', name: 'Vérifier la liste', message: 'Retirez les contrats inutiles.' },
    { block: 'read', name: 'Lire chaque contrat', instructions: 'Relève le préavis et la durée.' },
    { block: 'write', name: 'Tableau des différences', instructions: 'Une ligne par contrat.' },
  ],
  shared_with_organization: false,
  shares: [],
}
export const WORKFLOW: WorkflowSummary = {
  id: WORKFLOW_DETAIL.id,
  name: WORKFLOW_DETAIL.name,
  description: WORKFLOW_DETAIL.description,
  is_owner: true,
  owner_name: 'Carole',
  steps: WORKFLOW_DETAIL.steps.map(({ block, name }) => ({ block, name })),
  questions: [
    { text: 'Type de contrat', kind: 'short', required: true },
    { text: 'Points à comparer', kind: 'long', required: false },
  ],
  readable_knowledge_bases: 1,
  total_knowledge_bases: 2,
  source: 'bases',
  waiting_runs: [],
  scope: 'private',
  method: null,
}

/** The same workflow, as Eve receives it from Carole (spec 020): never its scope. */
export const RECEIVED_WORKFLOW: WorkflowSummary = { ...WORKFLOW, is_owner: false, scope: null }

/** A model of known price: the others are never offered for a workflow. */
export const PRICED_GEMINI: CatalogModel = {
  ...GEMINI_MODEL,
  id: 'google_genai:gemini-3.8-flash',
  display_name: 'Gemini 3.8 Flash',
  pricing: 'per_token',
  cost: { input_usd_per_mtok: 1.5, output_usd_per_mtok: 9 },
}

/** What Carole is shown before she launches `WORKFLOW_DETAIL`. */
export const LAUNCH_PREVIEW: LaunchPreview = {
  workflow_id: WORKFLOW_DETAIL.id,
  name: WORKFLOW_DETAIL.name,
  steps: WORKFLOW_DETAIL.steps.map(({ block, name }) => ({ block, name })),
  questions: [
    { text: 'Type de contrat', kind: 'short', required: true },
    { text: 'Points à comparer', kind: 'long', required: false },
  ],
  knowledge_bases: [{ id: KB_CONTRATS.id, name: KB_CONTRATS.name }],
  total_knowledge_bases: 2,
  mail: null,
  calendar: null,
  max_documents: 12,
  model: {
    id: PRICED_GEMINI.id,
    display_name: PRICED_GEMINI.display_name,
    provider: PRICED_GEMINI.provider,
  },
  max_cost_usd: 2.074321,
  reads_without_approval: false,
  drive_notice: null,
  fingerprint: 'a'.repeat(64),
}

// --- Spending (spec 013) -----------------------------------------------------------------------

/** Carole's account in December: a message is being answered. */
export const MY_SPENDING: MySpending = {
  spent_usd: 3.101234,
  reserved_usd: 0.42,
  limit_usd: 10,
  remaining_usd: 6.478766,
  renews_on: '2027-01-01',
}
/** What Alice and Bob see. Dave has a particular limit; someone who spent has left. */
export const SPENDING: SpendingOverview = {
  limits: { organization_limit_usd: 50, member_limit_usd: 10, guest_limit_usd: 2 },
  organization_cap_usd: 100,
  current: {
    month: '2026-12-01',
    total_usd: 9.221235,
    people: [
      { ...person(ALICE), spent_usd: 0, limit: { limit_usd: 10, particular: false } },
      { ...person(BOB), spent_usd: 0.000001, limit: { limit_usd: 10, particular: false } },
      { ...person(CAROLE), spent_usd: 3.521234, limit: { limit_usd: 10, particular: false } },
      { ...person(DAVE), spent_usd: 4.5, limit: { limit_usd: 5, particular: true } },
    ],
    departed_usd: 1.2,
  },
  previous: {
    month: '2026-11-01',
    total_usd: 7.25,
    people: [
      { ...person(ALICE), spent_usd: 6, limit: null },
      { ...person(BOB), spent_usd: 0, limit: null },
      { ...person(CAROLE), spent_usd: 1.25, limit: null },
      { ...person(DAVE), spent_usd: 0, limit: null },
    ],
    departed_usd: 0,
  },
}
/** A message refused by Eve's own limit, without any free model for her. */
export const MY_LIMIT_REACHED: SpendingRefusal = {
  limit: 'person',
  renews_on: '2027-02-01',
  free_model_available: false,
  needed_usd: null,
  available_usd: null,
}

/** The answer to a message or an approval that a limit refuses: nothing was created. */
export const refusedByLimit = (spending: SpendingRefusal = MY_LIMIT_REACHED): Handler =>
  json({ code: 'spending_limit_reached', message: 'Raw server message.', spending }, 409)

// --- Google Drive (spec 006) -------------------------------------------------------------------

/** Carole's connection: the address is the one of her own Google account. */
export const DRIVE_CONNECTED: DriveConnection = {
  state: 'connected',
  email: CAROLE.email,
  can_connect: true,
  drive_available: true,
}
export const DRIVE_TO_RENEW: DriveConnection = { ...DRIVE_CONNECTED, state: 'reconnect_required' }
export const DRIVE_NOT_CONNECTED: DriveConnection = {
  ...DRIVE_CONNECTED,
  state: 'not_connected',
  email: null,
}
/** Dave, Guest everywhere: may not connect a Drive (AC-5, AC-61). */
export const DRIVE_GUEST: DriveConnection = { ...DRIVE_NOT_CONNECTED, can_connect: false }

/** What anyone who can write in a Drive folder may choose as a name (AC-64, FR-63). */
export const HOSTILE_NAME =
  '<script>alert(1)</script> ![x](https://attaquant.example/vol.png) <img src="https://attaquant.example/i.png"> <a href="https://attaquant.example">clic</a>'

/** « Contrats partagés », mounted by Carole on « Contrats » and up to date. */
export const DRIVE_MOUNT: DriveMount = {
  id: 'b1d2c3e4-5f60-4a7b-8c9d-0e1f2a3b4c5d',
  folder_name: 'Contrats partagés',
  holder: { user_id: CAROLE.user_id, name: CAROLE.name },
  status: 'up_to_date',
  suspension_reason: null,
  purge_on: null,
  last_success_at: '2026-12-16T02:14:00Z',
  retry_at: null,
  limit_reached: null,
  counts: { indexed: 4, pending: 0, error: 0, ignored: {} },
  created_at: '2026-12-15T10:00:00Z',
}
/** « Notes Eve », suspended: its holder's connection can no longer be used (FR-17). */
export const DRIVE_MOUNT_SUSPENDED: DriveMount = {
  ...DRIVE_MOUNT,
  id: 'c2e3d4f5-6071-4b8c-9d0e-1f2a3b4c5d6e',
  folder_name: 'Notes Eve',
  holder: { user_id: 'u-eve', name: 'Eve' },
  status: 'suspended',
  suspension_reason: 'holder_connection_unusable',
  purge_on: '2027-01-15',
}
export const driveMounts = (...mounts: DriveMount[]): DriveMountList => ({
  mounts,
  max_mounts: 10,
})

export const DRIVE_FILE: DriveFile = {
  item_id: 'd3f4e506-7182-4c9d-8e1f-2a3b4c5d6e7f',
  document_id: 'e4051617-8293-4dae-9f20-3b4c5d6e7f80',
  name: 'Contrat-cadre.pdf',
  path: ['Contrats partagés'],
  status: 'indexed',
  error_reason: null,
  skip_reason: null,
}
export const driveFiles = (
  files: DriveFile[],
  more: Partial<Omit<DriveFilePage, 'files'>> = {},
): DriveFilePage => ({ files, next_offset: null, drive_notice: null, ...more })

/** An identifier with the shape of Drive's (`DriveId`). */
export const DRIVE_FILE_ID = '1AbC_dEf-GhIjKlMnOpQrStUv'
export const DRIVE_FOLDER: DriveFolder = {
  id: '1FolderContratsPartages',
  name: 'Contrats partagés',
  kind: 'folder',
}
export const SHARED_DRIVE: DriveFolder = {
  id: '0AServiceJuridique9PVA',
  name: 'Service juridique',
  kind: 'shared_drive',
}
