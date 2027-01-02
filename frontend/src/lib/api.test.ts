import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiError, calls, callsTo, json, mockFetch, noContent, sse } from '../test/fetch'
import {
  DRIVE_CONNECTED,
  DRIVE_FILE,
  DRIVE_FILE_ID,
  DRIVE_FOLDER,
  DRIVE_MOUNT,
  LAUNCH_PREVIEW,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
  WORKFLOW_DETAIL,
  driveFiles,
  driveMounts,
} from '../test/fixtures'
import * as analyst from '../test/analysis'
import * as missions from '../test/mission'
import { RUN, RUN_RESULT, waitingRun } from '../test/workflowRun'
import sealedCase from './workflowFinal.case.json'
import {
  ApiError,
  uploadAttachment,
  listAttachments,
  deleteAttachment,
  downloadAttachment,
  listToolServers,
  decideToolConfirmation,
  listToolServerChoices,
  createToolServer,
  setToolServerTool,
  DRIVE_AUTHORIZE_URL,
  DRIVE_EXPORT_AUTHORIZE_URL,
  CALENDAR_AUTHORIZE_URL,
  MAIL_AUTHORIZE_URL,
  LOGIN_URL,
  type CatalogModel,
  type Citation,
  type CitationView,
  type ConfiguredAgentAdminItem,
  type ConfiguredAgentDetail,
  type ConfiguredAgentShare,
  type ConfiguredAgentSummary,
  type Document,
  type DocumentPage,
  type KnowledgeBaseAdminItem,
  type KnowledgeBaseDetail,
  type KnowledgeBaseMember,
  type KnowledgeBaseSummary,
  type ModelRef,
  type MySpending,
  type OrganizationModels,
  type ProposalFinal,
  type ProposalOptions,
  type ResultExportCheck,
  type ResultExportDone,
  type ResultExportRequest,
  type RunResponse,
  type SearchResults,
  type SpendingLimits,
  type SpendingOverview,
  type WorkflowAdminItem,
  type WorkflowFinal,
  type WorkflowInput,
  type WorkflowRun,
  type WorkflowSummary,
  addKnowledgeBaseMember,
  approveAnalysis,
  approveMission,
  getMission,
  listPreparationCosts,
  prepareMission,
  refuseMission,
  stopMission,
  toMissionEvent,
  approveWorkflowRun,
  assignConfiguredAgentOwner,
  assignWorkflowOwner,
  changeKnowledgeBaseLevel,
  changeKnowledgeBaseMemberRole,
  checkResultExport,
  createConfiguredAgent,
  createDriveMount,
  createKnowledgeBase,
  createOrganization,
  createWorkflow,
  deleteConfiguredAgent,
  deleteDocument,
  deleteDriveMount,
  deleteKnowledgeBase,
  deleteWorkflow,
  disconnectDrive,
  downloadOriginal,
  fetchPreview,
  exportResult,
  getActiveOrganization,
  getConfiguredAgent,
  getDriveConnection,
  getDriveExportConnection,
  getCalendarConnection,
  getMailConnection,
  getDriveLink,
  getKnowledgeBase,
  getMySpending,
  getOrganizationModels,
  getProposalOptions,
  getSession,
  getSpending,
  getWorkflow,
  getWorkflowRun,
  invokeAgent,
  launchWorkflow,
  leaveOrganization,
  listAuditEvents,
  listConfiguredAgentModels,
  listConfiguredAgents,
  listConfiguredAgentsForAdministration,
  listDocuments,
  listDriveFiles,
  listDriveFolders,
  listDriveMounts,
  listKnowledgeBaseMembers,
  listKnowledgeBases,
  listKnowledgeBasesForAdministration,
  listMembers,
  listMyOrganizations,
  listUsableModels,
  listWorkflowModels,
  listWorkflows,
  listWorkflowsForAdministration,
  logout,
  openCitation,
  openWorkflowSource,
  openEmailSource,
  openEventSource,
  prepareAnalysis,
  previewLaunch,
  refuseAnalysis,
  refuseWorkflowRun,
  removeDriveExportConnection,
  removeCalendarConnection,
  removeMailConnection,
  removeKnowledgeBaseMember,
  removeMember,
  renameKnowledgeBase,
  requestProposal,
  searchKnowledgeBases,
  setCsrfToken,
  setMemberSpendingLimit,
  setOnOrganizationSuspended,
  setOnUnauthenticated,
  setResultExport,
  setCalendarAccess,
  setMailAccess,
  createCopilotLink,
  cutCopilotLink,
  getCopilotActions,
  getCopilotSites,
  listCopilotLinks,
  setCopilotAccess,
  setCopilotActions,
  setCopilotSites,
  setWorkflowSharing,
  shareConfiguredAgent,
  shareWorkflow,
  startDriveAuthorization,
  startDriveExportAuthorization,
  startCalendarAuthorization,
  startMailAuthorization,
  stopAnalysis,
  stopWorkflowRun,
  streamAgent,
  streamConfiguredAgent,
  syncDriveMount,
  takeOverDriveMount,
  unshareConfiguredAgent,
  unshareWorkflow,
  updateConfiguredAgent,
  updateOrganizationModels,
  updateSpendingLimits,
  updateWorkflow,
  uploadDocument,
  toAnalysisEvent,
  toWorkflowEvent,
  deleteConfiguredAgentVersion,
  deleteTrial,
  discardConfiguredAgentDraft,
  duplicateConfiguredAgent,
  getConfiguredAgentVersion,
  listConfiguredAgentVersions,
  listTrialModels,
  publishConfiguredAgent,
  restoreConfiguredAgentVersion,
  saveConfiguredAgentDraft,
  streamTrial,
} from './api'

it('asks for the models of a conversation started by a file (spec 017)', async () => {
  const usable = { models: [], default_model_id: null }
  const rag = 'GET /api/agents/rag/models'
  const configured = 'GET /api/configured-agents/agent/models'
  const spy = mockFetch({ [rag]: json(usable), [configured]: json(usable) })

  await listUsableModels('org', 'rag', [], undefined, true)
  await listConfiguredAgentModels('org', 'agent', false)

  expect([...callsTo(spy, rag)[0].query]).toEqual([['confidential_attachment', 'true']])
  expect([...callsTo(spy, configured)[0].query]).toEqual([['confidential_attachment', 'false']])
})

it('uploads, lists, deletes and downloads conversation attachments', async () => {
  const path = '/api/conversations/thread/attachments'
  const item = { id: 'file', name: 'Report.pdf', media_type: 'pdf', size_bytes: 3,
    level: 'standard', status: 'pending', error_reason: null, page_count: null, created_at: '2026-12-29',
    reading: 'immediate', expires_at: '2027-01-05' }
  const added = { conversation: { id: 'thread', model: { id: 'test', display_name: 'Test', provider: 'anthropic' } }, attachment: item }
  const spy = mockFetch({
    [`POST ${path}`]: json(added, 201),
    [`GET ${path}`]: json({ attachments: [item], volume: { used_bytes: 3, limit_bytes: 100 } }),
    [`DELETE ${path}/file`]: noContent(),
    [`GET ${path}/file/original`]: () => new Response('PDF'),
  })
  expect(await uploadAttachment('org', { kind: 'conversation', conversationId: 'thread' },
    new File(['PDF'], 'Report.pdf'), 'standard', 'immediate')).toEqual(added)
  expect(callsTo(spy, `POST ${path}`)[0].headers.get('X-Attachment-Reading')).toBe('immediate')
  expect(callsTo(spy, `POST ${path}`)[0].headers.get('X-Attachment-Level')).toBe('standard')
  expect((await listAttachments('org', 'thread')).attachments).toEqual([item])
  expect((await downloadAttachment('org', 'thread', 'file')).size).toBe(3)
  await deleteAttachment('org', 'thread', 'file')
  expect(callsTo(spy, `DELETE ${path}/file`)).toHaveLength(1)
})

const ORG = '11111111-1111-4111-8111-111111111111'
const OPUS: ModelRef = {
  id: 'anthropic:claude-opus-5-5',
  display_name: 'Claude Opus 5.5',
  provider: 'anthropic',
}
const GEMINI: CatalogModel = {
  id: 'google_genai:gemini-3.5-flash',
  provider: 'google_genai',
  display_name: 'Gemini 3.5 Flash',
  description: 'Modèle rapide de Google.',
  capabilities: ['reasoning', 'streaming', 'tools'],
  context_window: 1_048_576,
  pricing: 'unconfirmed',
  cost: null,
  data_destination: 'google',
  status: 'available',
}
const RULES: OrganizationModels = {
  models: [{ ...GEMINI, allowed: true, is_default: true, confidential: true }],
  providers: [{ provider: 'google_genai', configured: true }],
  default_model_id: GEMINI.id,
  ranks: { fast: GEMINI.id, balanced: null, strong: null },
}
const DONE = 'event: done\ndata: {}\n\n'
const metadata = (model: unknown = OPUS, threadId = 't-1') =>
  `event: metadata\ndata: ${JSON.stringify({ thread_id: threadId, model })}\n\n`

async function collect<T>(stream: AsyncGenerator<T>): Promise<T[]> {
  const events: T[] = []
  for await (const ev of stream) events.push(ev)
  return events
}

afterEach(() => {
  setCsrfToken(null)
  setOnOrganizationSuspended(null)
  setOnUnauthenticated(null)
  vi.restoreAllMocks()
})

/** JSON with sorted keys, compact: the form the server seals (`app/core/seal.py`, `_canonical`). */
function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item !== null && typeof item === 'object' && !Array.isArray(item)
      ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : item,
  )
}

describe('api client', () => {
  it('adds X-CSRF-Token on unsafe methods', async () => {
    const spy = mockFetch({
      'POST /api/organizations': json({ id: ORG, name: 'Acme', role: 'owner' }, 201),
      'GET /api/organizations': json([]),
      'DELETE /api/organization/members/u1': noContent(),
    })
    setCsrfToken('csrf-1')

    await createOrganization('Acme')
    await removeMember(ORG, 'u1')
    await listMyOrganizations()

    const [create] = callsTo(spy, 'POST /api/organizations')
    expect(create.headers.get('X-CSRF-Token')).toBe('csrf-1')
    expect(create.body).toEqual({ name: 'Acme' })
    const [remove] = callsTo(spy, 'DELETE /api/organization/members/u1')
    expect(remove.headers.get('X-CSRF-Token')).toBe('csrf-1')
    const [list] = callsTo(spy, 'GET /api/organizations')
    expect(list.headers.has('X-CSRF-Token')).toBe(false)
  })

  it('adds X-Organization-Id when orgId is given', async () => {
    const spy = mockFetch({
      'GET /api/organization': json({ id: ORG, name: 'Acme', role: 'admin', permissions: [] }),
      'GET /api/organizations': json([]),
      'GET /api/organization/audit': json({ items: [], next_before_id: null }),
    })

    const active = await getActiveOrganization(ORG)
    await listMyOrganizations()
    await listAuditEvents(ORG, 42)

    expect(active.name).toBe('Acme')
    expect(callsTo(spy, 'GET /api/organization')[0].headers.get('X-Organization-Id')).toBe(ORG)
    expect(callsTo(spy, 'GET /api/organizations')[0].headers.has('X-Organization-Id')).toBe(false)
    const [audit] = callsTo(spy, 'GET /api/organization/audit')
    expect(audit.headers.get('X-Organization-Id')).toBe(ORG)
    expect(audit.query.get('before_id')).toBe('42')
  })

  it('throws ApiError with status and code', async () => {
    mockFetch({ 'POST /api/organization/leave': apiError(409, 'last_owner') })

    const error = await leaveOrganization(ORG).catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 409, code: 'last_owner' })
  })

  it('maps FastAPI validation errors and network failures to stable codes', async () => {
    mockFetch({
      'POST /api/organizations': json({ detail: [{ loc: ['body', 'name'] }] }, 422),
    })
    await expect(createOrganization('')).rejects.toMatchObject({
      status: 422,
      code: 'validation_error',
    })

    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(listMyOrganizations()).rejects.toMatchObject({ status: 0, code: 'network_error' })
  })

  it('calls onUnauthenticated on 401', async () => {
    mockFetch({ 'GET /api/auth/session': apiError(401, 'not_authenticated') })
    const onUnauthenticated = vi.fn()
    setOnUnauthenticated(onUnauthenticated)

    await expect(getSession()).rejects.toMatchObject({ status: 401 })

    expect(onUnauthenticated).toHaveBeenCalledOnce()
  })

  it('tells that the organization is suspended, by a refusal or by the end of a stream (spec 030)', async () => {
    const onSuspended = vi.fn()
    setOnOrganizationSuspended(onSuspended)
    const refusal = { code: 'organization_suspended', message: '', deletion_due_at: '2027-01-12T10:00:00Z' }
    const end = 'event: error\ndata: {"message":"","code":"organization_suspended"}\n\n'
    mockFetch({
      'GET /api/organization/members': json(refusal, 409),
      'POST /api/agents/assistant/stream': sse(metadata() + end + DONE),
    })

    await expect(listMembers(ORG)).rejects.toMatchObject({
      code: 'organization_suspended',
      deletionDueAt: '2027-01-12T10:00:00Z',
    })
    expect(onSuspended).toHaveBeenCalledOnce()

    const events = await collect(streamAgent(ORG, 'assistant', 'Salut'))
    expect(events).toContainEqual({ type: 'error', message: '', code: 'organization_suspended' })
    expect(onSuspended).toHaveBeenCalledTimes(2)
  })

  it('does not call onUnauthenticated on other errors', async () => {
    mockFetch({ 'POST /api/auth/logout': apiError(403, 'csrf_failed') })
    const onUnauthenticated = vi.fn()
    setOnUnauthenticated(onUnauthenticated)

    await expect(logout()).rejects.toMatchObject({ code: 'csrf_failed' })

    expect(onUnauthenticated).not.toHaveBeenCalled()
  })

  it('streams typed agent events in the active organization', async () => {
    const spy = mockFetch({
      'POST /api/agents/assistant/stream': sse(
        metadata() +
          'event: token\ndata: {"text":"Bon"}\n\n' +
          'event: tool\ndata: {"name":"get_current_time","status":"start"}\n\n' +
          'event: surprise\ndata: {"x":1}\n\n' +
          'event: token\ndata: not json\n\n' +
          'event: done\ndata: {}\n\n',
      ),
    })
    setCsrfToken('csrf-1')

    const events = await collect(streamAgent(ORG, 'assistant', 'Salut', { threadId: 't-0' }))

    expect(events).toEqual([
      { type: 'metadata', thread_id: 't-1', model: OPUS },
      { type: 'token', text: 'Bon' },
      { type: 'tool', name: 'get_current_time', status: 'start' },
      { type: 'done' },
    ])
    const [call] = callsTo(spy, 'POST /api/agents/assistant/stream')
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    expect(call.headers.get('X-CSRF-Token')).toBe('csrf-1')
    expect(call.body).toEqual({ message: 'Salut', thread_id: 't-0' })
  })

  it('refuses an agent stream with a JSON error before it opens', async () => {
    mockFetch({ 'POST /api/agents/assistant/stream': apiError(403, 'permission_denied') })

    const stream = streamAgent(ORG, 'assistant', 'Salut')

    await expect(stream.next()).rejects.toMatchObject({ status: 403, code: 'permission_denied' })
  })

  it('listUsableModels calls GET /api/agents/{name}/models with X-Organization-Id', async () => {
    const usable = { models: [GEMINI], default_model_id: null }
    const spy = mockFetch({ 'GET /api/agents/my%20agent/models': json(usable) })

    expect(await listUsableModels(ORG, 'my agent')).toEqual(usable)

    const [call] = callsTo(spy, 'GET /api/agents/my%20agent/models')
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
  })

  it('getOrganizationModels calls GET /api/organization/models', async () => {
    const spy = mockFetch({ 'GET /api/organization/models': json(RULES) })

    expect(await getOrganizationModels(ORG)).toEqual(RULES)

    const [call] = callsTo(spy, 'GET /api/organization/models')
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    expect(call.headers.has('X-CSRF-Token')).toBe(false)
  })

  it('updateOrganizationModels sends one PUT with CSRF and the full list', async () => {
    const spy = mockFetch({ 'PUT /api/organization/models': json(RULES) })
    setCsrfToken('csrf-1')
    const ids = [OPUS.id, GEMINI.id]

    expect(await updateOrganizationModels(ORG, ids, GEMINI.id, [GEMINI.id], RULES.ranks)).toEqual(RULES)

    const puts = callsTo(spy, 'PUT /api/organization/models')
    expect(puts).toHaveLength(1)
    expect(puts[0].headers.get('X-Organization-Id')).toBe(ORG)
    expect(puts[0].headers.get('X-CSRF-Token')).toBe('csrf-1')
    // Spec 004 (FR-53, RP8): the models permitted for confidential bases, always sent.
    expect(puts[0].body).toEqual({
      allowed_model_ids: ids,
      default_model_id: GEMINI.id,
      confidential_model_ids: [GEMINI.id],
      ranks: RULES.ranks,
    })
  })

  it('updateOrganizationModels throws the refusal code', async () => {
    mockFetch({ 'PUT /api/organization/models': apiError(409, 'model_not_available') })

    await expect(updateOrganizationModels(ORG, [GEMINI.id], GEMINI.id, [], RULES.ranks)).rejects.toMatchObject({
      status: 409,
      code: 'model_not_available',
    })
  })

  it('streamAgent sends model_id only when given', async () => {
    const spy = mockFetch({ 'POST /api/agents/assistant/stream': sse(metadata() + DONE) })

    await collect(streamAgent(ORG, 'assistant', 'Un', { modelId: GEMINI.id }))
    await collect(streamAgent(ORG, 'assistant', 'Deux', { threadId: 't-1' }))
    await collect(streamAgent(ORG, 'assistant', 'Trois'))

    expect(callsTo(spy, 'POST /api/agents/assistant/stream').map((c) => c.body)).toEqual([
      { message: 'Un', model_id: GEMINI.id },
      { message: 'Deux', thread_id: 't-1' },
      { message: 'Trois' },
    ])
  })

  it('metadata event carries the model', async () => {
    const gemini: ModelRef = {
      id: GEMINI.id,
      display_name: 'Gemini 3.5 Flash',
      provider: 'google_genai',
    }
    mockFetch({
      'POST /api/agents/assistant/stream': sse(
        metadata(gemini) +
          // Malformed metadata (no model, unknown provider, missing name): ignored, never half-read.
          'event: metadata\ndata: {"thread_id":"t-2"}\n\n' +
          metadata({ ...gemini, provider: 'mistral' }, 't-3') +
          metadata({ id: GEMINI.id, provider: 'google_genai' }, 't-4') +
          DONE,
      ),
    })

    const events = await collect(streamAgent(ORG, 'assistant', 'Salut'))

    expect(events).toEqual([{ type: 'metadata', thread_id: 't-1', model: gemini }, { type: 'done' }])
  })

  it('unknown error code is read as agent_error', async () => {
    mockFetch({
      'POST /api/agents/assistant/stream': sse(
        metadata() +
          'event: error\ndata: {"code":"model_unavailable","message":"Unavailable."}\n\n' +
          'event: error\ndata: {"code":"agent_error","message":"Assistant error."}\n\n' +
          'event: error\ndata: {"code":"quota_exceeded","message":"x"}\n\n' +
          'event: error\ndata: {"message":"no code"}\n\n' +
          DONE,
      ),
    })

    const events = await collect(streamAgent(ORG, 'assistant', 'Salut'))

    const codes = events.flatMap((e) => (e.type === 'error' ? [e.code] : []))
    expect(codes).toEqual(['model_unavailable', 'agent_error', 'agent_error', 'agent_error'])
  })

  it('LOGIN_URL is /api/auth/login', () => {
    expect(LOGIN_URL).toBe('/api/auth/login')
  })
})

// --- Spec 004: knowledge bases, documents, search, citations ---------------------------------

const KB = '22222222-2222-4222-8222-222222222222'
const KB2 = '33333333-3333-4333-8333-333333333333'
const DOC = '44444444-4444-4444-8444-444444444444'
const USER = '55555555-5555-4555-8555-555555555555'
const CONV = '66666666-6666-4666-8666-666666666666'
const MSG = '77777777-7777-4777-8777-777777777777'
const CHUNK = '88888888-8888-4888-8888-888888888888'

const SUMMARY: KnowledgeBaseSummary = {
  id: KB,
  name: 'Contrats',
  level: 'standard',
  my_role: 'owner',
  document_count: 3,
}
const DETAIL: KnowledgeBaseDetail = {
  ...SUMMARY,
  created_at: '2026-12-01T09:00:00Z',
  permissions: ['kb:manage', 'kb:read', 'kb:write'],
}
const KB_MEMBER: KnowledgeBaseMember = {
  user_id: USER,
  name: 'Eve',
  email: 'eve@acme.test',
  role: 'reader',
  added_as_admin_at: null,
}
const ADMIN_ITEM: KnowledgeBaseAdminItem = {
  id: KB,
  name: 'RH',
  level: 'confidential',
  members: [KB_MEMBER],
  document_count: 2,
  size_bytes: 2048,
  created_at: '2026-12-01T09:00:00Z',
  ownerless: false,
  drive_mounts: { count: 0, statuses: { up_to_date: 0, syncing: 0, delayed: 0, suspended: 0 } },
}
const DOCUMENT: Document = {
  id: DOC,
  name: 'Contrat été.pdf',
  media_type: 'pdf',
  size_bytes: 1234,
  status: 'pending',
  error_reason: null,
  page_count: null,
  created_at: '2026-12-01T09:00:00Z',
  indexed_at: null,
  source: 'upload',
}
const PAGE: DocumentPage = {
  items: [DOCUMENT],
  next_before: 'cursor-2',
  counts: { pending: 1, processing: 0, indexed: 2, error: 0 },
}
const CITATION: Citation = {
  n: 1,
  chunk_id: CHUNK,
  document_id: DOC,
  document_name: 'Contrat été.pdf',
  knowledge_base_id: KB,
  knowledge_base_name: 'Contrats',
  address: { location_kind: 'page', page_start: 4, page_end: 4, heading_path: ['Article 9'] },
  text: 'Le contrat peut être résilié avec un préavis de trois mois.',
  drive_path: null,
}
const HITS: SearchResults = {
  hits: [
    {
      rank: 1,
      score: 0.83,
      chunk_id: CHUNK,
      document_id: DOC,
      document_name: 'Contrat été.pdf',
      knowledge_base_id: KB,
      address: CITATION.address,
      text: CITATION.text,
      embedding_model: 'bge-m3@abc',
      drive_path: null,
    },
  ],
  drive_notice: null,
}
const CITATION_PATH = `/api/conversations/${CONV}/messages/${MSG}/citations/2`

interface RouteCase {
  key: string
  call: () => Promise<unknown>
  answer: ReturnType<typeof json>
  result: unknown
  body?: unknown
}

describe('api client: knowledge bases (spec 004)', () => {
  it('one function per route: method, path, X-Organization-Id and CSRF', async () => {
    const base = `/api/knowledge-bases/${KB}`
    const cases: RouteCase[] = [
      {
        key: 'GET /api/knowledge-bases',
        call: () => listKnowledgeBases(ORG),
        answer: json([SUMMARY]),
        result: [SUMMARY],
      },
      {
        key: 'POST /api/knowledge-bases',
        call: () => createKnowledgeBase(ORG, 'Contrats', 'confidential'),
        answer: json(DETAIL, 201),
        result: DETAIL,
        body: { name: 'Contrats', level: 'confidential' },
      },
      {
        key: 'GET /api/knowledge-bases/administration',
        call: () => listKnowledgeBasesForAdministration(ORG),
        answer: json([ADMIN_ITEM]),
        result: [ADMIN_ITEM],
      },
      {
        key: 'POST /api/knowledge-bases/search',
        call: () => searchKnowledgeBases(ORG, { query: 'préavis', knowledge_base_ids: [KB, KB2] }),
        answer: json(HITS),
        result: HITS,
        body: { query: 'préavis', knowledge_base_ids: [KB, KB2] },
      },
      {
        key: `GET ${base}`,
        call: () => getKnowledgeBase(ORG, KB),
        answer: json(DETAIL),
        result: DETAIL,
      },
      {
        key: `PATCH ${base}`,
        call: () => renameKnowledgeBase(ORG, KB, 'Contrats 2026'),
        answer: json({ ...DETAIL, name: 'Contrats 2026' }),
        result: { ...DETAIL, name: 'Contrats 2026' },
        body: { name: 'Contrats 2026' },
      },
      {
        // An administrator who is not a member gets the administration view (FR-13).
        key: `PUT ${base}/level`,
        call: () => changeKnowledgeBaseLevel(ORG, KB, 'confidential'),
        answer: json(ADMIN_ITEM),
        result: ADMIN_ITEM,
        body: { level: 'confidential' },
      },
      {
        key: `DELETE ${base}`,
        call: () => deleteKnowledgeBase(ORG, KB),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `GET ${base}/members`,
        call: () => listKnowledgeBaseMembers(ORG, KB),
        answer: json([KB_MEMBER]),
        result: [KB_MEMBER],
      },
      {
        key: `POST ${base}/members`,
        call: () => addKnowledgeBaseMember(ORG, KB, 'eve@acme.test', 'reader'),
        answer: json(KB_MEMBER, 201),
        result: KB_MEMBER,
        body: { email: 'eve@acme.test', role: 'reader' },
      },
      {
        key: `PUT ${base}/members/${USER}`,
        call: () => changeKnowledgeBaseMemberRole(ORG, KB, USER, 'editor'),
        answer: json({ ...KB_MEMBER, role: 'editor' }),
        result: { ...KB_MEMBER, role: 'editor' },
        body: { role: 'editor' },
      },
      {
        key: `DELETE ${base}/members/${USER}`,
        call: () => removeKnowledgeBaseMember(ORG, KB, USER),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `GET ${base}/documents`,
        call: () => listDocuments(ORG, KB),
        answer: json(PAGE),
        result: PAGE,
      },
      {
        key: `DELETE ${base}/documents/${DOC}`,
        call: () => deleteDocument(ORG, KB, DOC),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `GET ${CITATION_PATH}`,
        call: () => openCitation(ORG, CONV, MSG, 2),
        answer: json({ status: 'available', citation: CITATION }),
        result: { status: 'available', citation: CITATION },
      },
    ]
    const spy = mockFetch(Object.fromEntries(cases.map((c) => [c.key, c.answer])))
    setCsrfToken('csrf-1')

    for (const c of cases) {
      expect(await c.call(), c.key).toEqual(c.result)
      const sent = callsTo(spy, c.key)
      expect(sent, c.key).toHaveLength(1)
      const [call] = sent
      expect(call.headers.get('X-Organization-Id'), c.key).toBe(ORG)
      if (c.key.startsWith('GET ')) expect(call.headers.has('X-CSRF-Token'), c.key).toBe(false)
      else expect(call.headers.get('X-CSRF-Token'), c.key).toBe('csrf-1')
      expect(call.body, c.key).toEqual(c.body)
      if (c.body !== undefined) {
        expect(call.headers.get('Content-Type'), c.key).toBe('application/json')
      }
      expect([...call.query.keys()], c.key).toEqual([])
    }
    expect(spy).toHaveBeenCalledTimes(cases.length)
  })

  it('listDocuments passes the cursor and the page size', async () => {
    const spy = mockFetch({ [`GET /api/knowledge-bases/${KB}/documents`]: json(PAGE) })

    await listDocuments(ORG, KB, { before: 'cursor-2', limit: 20 })

    const [call] = callsTo(spy, `GET /api/knowledge-bases/${KB}/documents`)
    expect(Object.fromEntries(call.query)).toEqual({ before: 'cursor-2', limit: '20' })
  })

  it('searchKnowledgeBases sends the query in the body only, with the limit', async () => {
    const spy = mockFetch({ 'POST /api/knowledge-bases/search': json(HITS) })

    await searchKnowledgeBases(ORG, { query: 'préavis', knowledge_base_ids: [KB], limit: 5 })

    const [call] = callsTo(spy, 'POST /api/knowledge-bases/search')
    expect(call.body).toEqual({ query: 'préavis', knowledge_base_ids: [KB], limit: 5 })
    // Never in the URL (nor in any access log).
    expect(String(spy.mock.calls[0][0])).toBe('/api/knowledge-bases/search')
  })

  it('uploadDocument sends the raw file with its headers and the abort signal', async () => {
    const key = `POST /api/knowledge-bases/${KB}/documents`
    const spy = mockFetch({ [key]: json(DOCUMENT, 201) })
    setCsrfToken('csrf-1')
    const file = new File(['%PDF-1.7 contenu'], 'Contrat été #1 & 100%.pdf', {
      type: 'application/pdf',
    })
    const controller = new AbortController()

    expect(await uploadDocument(ORG, KB, file, 3, controller.signal)).toEqual(DOCUMENT)

    const [call] = callsTo(spy, key)
    expect(call.headers.get('Content-Type')).toBe('application/octet-stream')
    expect(call.headers.get('X-File-Name')).toBe(encodeURIComponent('Contrat été #1 & 100%.pdf'))
    expect(call.headers.get('X-File-Name')).toBe(
      'Contrat%20%C3%A9t%C3%A9%20%231%20%26%20100%25.pdf',
    )
    expect(call.headers.get('X-Upload-Batch-Size')).toBe('3')
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    expect(call.headers.get('X-CSRF-Token')).toBe('csrf-1')
    expect(call.signal).toBe(controller.signal)
    // The body is the File itself: never read, re-encoded nor wrapped in a form.
    expect(spy.mock.calls[0][1]?.body).toBe(file)
    expect([...call.query.keys()]).toEqual([])
  })

  it('uploadDocument lets an abort through, not as a network error', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(
      new DOMException('The operation was aborted.', 'AbortError'),
    )
    const controller = new AbortController()
    controller.abort()

    const file = new File(['x'], 'a.txt')

    const error = await uploadDocument(ORG, KB, file, 1, controller.signal).catch((e: unknown) => e)

    expect(error).not.toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ name: 'AbortError' })
  })

  it('reads existing_document on a duplicate error, and only there', async () => {
    const key = `POST /api/knowledge-bases/${KB}/documents`
    mockFetch({
      [key]: [
        json(
          {
            code: 'duplicate_content',
            message: 'Raw server message.',
            existing_document: { id: DOC, name: 'Ancien <b>contrat</b>.pdf' },
          },
          409,
        ),
        // Sent for an attachment (spec 017, AC-5).
        json(
          { code: 'duplicate_name', message: 'x', existing_document: { id: DOC, name: 'a.pdf' } },
          409,
        ),
        // Never sent by the server on another code: not read there either.
        json(
          { code: 'storage_full', message: 'x', existing_document: { id: DOC, name: 'a.pdf' } },
          409,
        ),
        json({ code: 'duplicate_content', message: 'x', existing_document: { id: 1 } }, 409),
      ],
    })
    const file = new File(['x'], 'a.pdf')

    const duplicate = await uploadDocument(ORG, KB, file, 1).catch((e: unknown) => e)
    const sameName = await uploadDocument(ORG, KB, file, 1).catch((e: unknown) => e)
    const otherCode = await uploadDocument(ORG, KB, file, 1).catch((e: unknown) => e)
    const malformed = await uploadDocument(ORG, KB, file, 1).catch((e: unknown) => e)

    expect(duplicate).toBeInstanceOf(ApiError)
    expect(duplicate).toMatchObject({
      status: 409,
      code: 'duplicate_content',
      existingDocument: { id: DOC, name: 'Ancien <b>contrat</b>.pdf' },
    })
    expect(sameName).toMatchObject({
      code: 'duplicate_name',
      existingDocument: { id: DOC, name: 'a.pdf' },
    })
    expect(otherCode).toMatchObject({ code: 'storage_full', existingDocument: null })
    expect(malformed).toMatchObject({ code: 'duplicate_content', existingDocument: null })
  })

  it('downloadOriginal returns the original as a Blob', async () => {
    const key = `GET /api/knowledge-bases/${KB}/documents/${DOC}/original`
    const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x00, 0xff])
    const spy = mockFetch({
      [key]: () =>
        new Response(bytes, {
          status: 200,
          headers: {
            'Content-Type': 'application/octet-stream',
            'Content-Disposition': "attachment; filename*=UTF-8''Contrat%20%C3%A9t%C3%A9.pdf",
          },
        }),
    })
    setCsrfToken('csrf-1')

    const blob = await downloadOriginal(ORG, KB, DOC)

    expect(blob.size).toBe(bytes.length)
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(bytes)
    const [call] = callsTo(spy, key)
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    expect(call.headers.has('X-CSRF-Token')).toBe(false)
  })

  it('downloadOriginal throws the refusal code', async () => {
    mockFetch({
      [`GET /api/knowledge-bases/${KB}/documents/${DOC}/original`]: apiError(
        404,
        'document_not_found',
      ),
    })

    await expect(downloadOriginal(ORG, KB, DOC)).rejects.toMatchObject({
      status: 404,
      code: 'document_not_found',
    })
  })

  it('listUsableModels repeats knowledge_base_ids in the query', async () => {
    const usable = {
      models: [GEMINI],
      default_model_id: null,
      confidential_scope: true,
      not_permitted_for_confidential: [],
    }
    const spy = mockFetch({
      'GET /api/agents/rag/models': json(usable),
      'GET /api/agents/assistant/models': json(usable),
    })

    expect(await listUsableModels(ORG, 'rag', [KB, KB2])).toEqual(usable)
    await listUsableModels(ORG, 'assistant')

    const [rag] = callsTo(spy, 'GET /api/agents/rag/models')
    expect(rag.query.getAll('knowledge_base_ids')).toEqual([KB, KB2])
    expect(rag.headers.get('X-Organization-Id')).toBe(ORG)
    const [assistant] = callsTo(spy, 'GET /api/agents/assistant/models')
    expect([...assistant.query.keys()]).toEqual([])
  })

  it('openCitation returns the view: available, document_deleted, access_removed', async () => {
    const views: CitationView[] = [
      { status: 'available', citation: CITATION },
      { status: 'document_deleted', citation: null },
      { status: 'access_removed', citation: null },
    ]
    const spy = mockFetch({ [`GET ${CITATION_PATH}`]: views.map((v) => json(v)) })

    for (const view of views) expect(await openCitation(ORG, CONV, MSG, 2)).toEqual(view)

    // Rights are checked again at EVERY opening (FR-49): one request each time, never cached.
    expect(callsTo(spy, `GET ${CITATION_PATH}`)).toHaveLength(3)
  })

  it('openCitation throws 403 not_a_knowledge_base_member as ApiError, never a view', async () => {
    mockFetch({ [`GET ${CITATION_PATH}`]: apiError(403, 'not_a_knowledge_base_member') })

    const outcome = await openCitation(ORG, CONV, MSG, 2).then(
      (view) => ({ resolved: view }),
      (error: unknown) => ({ rejected: error }),
    )

    expect(outcome).not.toHaveProperty('resolved')
    expect('rejected' in outcome && outcome.rejected).toBeInstanceOf(ApiError)
    expect(outcome).toMatchObject({
      rejected: { status: 403, code: 'not_a_knowledge_base_member' },
    })
  })

  it('openCitation throws the 404 refusals', async () => {
    mockFetch({
      [`GET ${CITATION_PATH}`]: [
        apiError(404, 'conversation_not_found'),
        apiError(404, 'citation_not_found'),
      ],
    })

    await expect(openCitation(ORG, CONV, MSG, 2)).rejects.toMatchObject({
      code: 'conversation_not_found',
    })
    await expect(openCitation(ORG, CONV, MSG, 2)).rejects.toMatchObject({
      code: 'citation_not_found',
    })
  })

  it('streamAgent sends knowledge_base_ids only when given', async () => {
    const spy = mockFetch({ 'POST /api/agents/rag/stream': sse(metadata() + DONE) })

    await collect(streamAgent(ORG, 'rag', 'Préavis ?', { knowledgeBaseIds: [KB, KB2] }))
    await collect(streamAgent(ORG, 'rag', 'Et ensuite ?', { threadId: 't-1' }))

    expect(callsTo(spy, 'POST /api/agents/rag/stream').map((c) => c.body)).toEqual([
      { message: 'Préavis ?', knowledge_base_ids: [KB, KB2] },
      { message: 'Et ensuite ?', thread_id: 't-1' },
    ])
  })

  it('stopped answers: their id is announced, and the last 50 are sent back', async () => {
    const announced = (answerId: unknown) =>
      sse(
        `event: metadata\ndata: ${JSON.stringify({ thread_id: 't-1', model: OPUS, answer_id: answerId })}\n\n` +
          DONE,
      )
    const configured = 'POST /api/configured-agents/a-1/stream'
    const spy = mockFetch({
      'POST /api/agents/rag/stream': [announced(MSG), announced(12)],
      [configured]: announced(MSG),
    })
    const ids = Array.from({ length: 51 }, (_, n) => `answer-${n}`)
    const next = { threadId: 't-1', stoppedAnswerIds: ids }
    const told = { type: 'metadata', thread_id: 't-1', model: OPUS, answer_id: MSG }

    expect(await collect(streamAgent(ORG, 'rag', 'Et ensuite ?', next))).toContainEqual(told)
    expect(await collect(streamConfiguredAgent(ORG, 'a-1', 'Et ensuite ?', next))).toContainEqual(
      told,
    )
    // Malformed: left out, the conversation goes on.
    const events = await collect(streamAgent(ORG, 'rag', 'Un', { stoppedAnswerIds: [] }))
    expect(events[0]).toEqual({ type: 'metadata', thread_id: 't-1', model: OPUS })

    const sent = { message: 'Et ensuite ?', thread_id: 't-1', stopped_answer_ids: ids.slice(1) }
    const bodies = callsTo(spy, 'POST /api/agents/rag/stream').map((c) => c.body)
    expect(bodies).toEqual([sent, { message: 'Un' }])
    expect(callsTo(spy, configured)[0].body).toEqual(sent)
  })

  it('as_table : envoyé seulement si le bouton est activé (spec 027, AC-2)', async () => {
    const configured = 'POST /api/configured-agents/a-1/stream'
    const spy = mockFetch({
      'POST /api/agents/rag/stream': sse(DONE),
      [configured]: sse(DONE),
    })
    for (const options of [{ asTable: true }, { asTable: false }, {}]) {
      await collect(streamAgent(ORG, 'rag', 'Quels loyers ?', options))
      await collect(streamConfiguredAgent(ORG, 'a-1', 'Quels loyers ?', options))
    }
    const message = 'Quels loyers ?'
    for (const route of ['POST /api/agents/rag/stream', configured]) {
      expect(callsTo(spy, route).map((c) => c.body)).toEqual([
        { message, as_table: true },
        { message },
        { message },
      ])
    }
  })

  it('invokeAgent posts the run and returns the RAG result', async () => {
    const response: RunResponse = {
      thread_id: CONV,
      output: 'Trois mois [1].',
      model: OPUS,
      rag: {
        outcome: 'answered',
        citations: [CITATION],
        partial_access: null,
        message_id: MSG,
        drive_notice: null,
        searched_question: null,
        truncated: false,
        blocks: [],
      },
      incomplete: null,
    }
    const spy = mockFetch({ 'POST /api/agents/rag/invoke': json(response) })
    setCsrfToken('csrf-1')

    expect(
      await invokeAgent(ORG, 'rag', 'Préavis ?', { knowledgeBaseIds: [KB], modelId: GEMINI.id }),
    ).toEqual(response)

    const [call] = callsTo(spy, 'POST /api/agents/rag/invoke')
    expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    expect(call.headers.get('X-CSRF-Token')).toBe('csrf-1')
    expect(call.body).toEqual({
      message: 'Préavis ?',
      model_id: GEMINI.id,
      knowledge_base_ids: [KB],
    })
  })

  it('sans nom de base ni statut', async () => {
    const { ev, SOURCE } = analyst
    const { knowledge_base_name: _, ...nameless } = SOURCE
    const read = (body: string) => {
      mockFetch({ 'POST /api/agents/rag/stream': sse(body) })
      return collect(streamAgent(ORG, 'rag', 'Préavis ?', { knowledgeBaseIds: [KB] }))
    }
    const final = { text: 'Trois mois [1].', outcome: 'answered', message_id: MSG }
    const whole = { type: 'final', ...final, searched_question: null, truncated: false, blocks: [] }
    const unnamed = { ...SOURCE, knowledge_base_name: null }

    // Spec 026 (FR-14): as sent before it, then to a Guest, then to a Member.
    for (const [sent, shown] of [
      [nameless, unnamed],
      [unnamed, unnamed],
      [SOURCE, SOURCE],
    ]) {
      expect(
        await read(ev('step', { name: 'generation' }) + ev('final', { ...final, citations: [sent] })),
      ).toEqual([
        { type: 'step', step: { name: 'generation' } },
        { ...whole, citations: [shown] },
      ])
      vi.restoreAllMocks()
    }

    // FR-10: a step or a tool that came to nothing; a cause would not be read.
    const skipped = { status: 'skipped', error_class: 'x' }
    expect(
      await read(
        ev('step', { name: 'retrieval', ...skipped }) +
          ev('step', { name: 'rephrasing', ...skipped }) +
          ev('step', { name: 'reranking', ...skipped }) +
          ev('tool', { name: 'read_file', ...skipped }),
      ),
    ).toEqual([
      { type: 'step', step: { name: 'retrieval', status: 'skipped' } },
      { type: 'step', step: { name: 'rephrasing', status: 'skipped' } },
      { type: 'tool', name: 'read_file', status: 'skipped' },
    ])
  })

  describe('blocs d’une réponse (spec 027)', () => {
    const { ev, SOURCE } = analyst
    const final = { text: 'Trois mois [1].', outcome: 'answered', citations: [SOURCE] }
    const cells = [
      { row: 0, text: '1 200,50 €', value: '1200.50' },
      { row: 1, text: null, value: null },
    ]
    const block = {
      version: 1,
      id: 'table-3',
      kind: 'chart',
      state: 'ready',
      origin: 'sources',
      line: 3,
      rows: 3,
      columns: 3,
      charts: [{ views: ['curve', 'bars'], columns: [{ column: 1, sources: [1], cells }] }],
      days: [
        { row: 0, text: '2024', day: '2024-01-01' },
        { row: 1, text: '2025', day: '2025-01-01' },
      ],
      left_out: [2],
      not_found: [2],
      too_large: false,
    }
    const invalid = { state: 'invalid', line: 3 }

    /** The blocks of the same answer, wherever it comes from; `undefined` if it is lost. */
    async function read(sent: object): Promise<unknown[]> {
      const spent = { spent_usd: 1, reserved_usd: 3, may_stop_early: false }
      const text = { kind: 'text', message: '', deadline: '2026-12-25T09:12:00Z', documents: [] }
      const approval = { ...text, ...spent, ...final, ...sent }
      const waiting = { ...waitingRun(), approval }
      const result = { ...final, readings: [], limits: [], incomplete: false, truncated: false }
      mockFetch({
        'POST /api/agents/rag/stream': sse(ev('final', { ...final, message_id: MSG, ...sent })),
        [`GET /api/workflow-runs/${RUN}`]: json(waiting),
      })
      const [answer] = await collect(streamAgent(ORG, 'rag', 'Préavis ?', {}))
      const analysis = JSON.stringify({ ...result, message_id: MSG, ...sent })
      const ended = JSON.stringify({ ...result, failed_step: null, cost_usd: 1, ...sent })
      const reopened = await getWorkflowRun(ORG, RUN)
      const events = [
        answer,
        toAnalysisEvent('final', analysis),
        toWorkflowEvent('final', ended),
        toWorkflowEvent('approval', JSON.stringify(waiting)),
      ]
      vi.restoreAllMocks()
      return [
        ...events.map((event) => {
          if (event?.type === 'approval') return event.approval.blocks
          return event?.type === 'final' ? event.blocks : undefined
        }),
        reopened.approval?.blocks,
      ]
    }
    const everywhere = (blocks: unknown[]) => Array.from({ length: 5 }, () => blocks)

    it('sans blocs', async () => {
      for (const sent of [{}, { blocks: null }, { blocks: 'x' }, { blocks: {} }, { blocks: [] }]) {
        expect(await read(sent), JSON.stringify(sent)).toEqual(everywhere([]))
      }
    })

    it('un bloc est lu, sans champ en trop', async () => {
      const extra = { title: 'x', url: 'https://exemple.example' }
      expect(await read({ blocks: [{ ...block, ...extra }] })).toEqual(everywhere([block]))
      const impossible = { ...block, state: 'impossible', charts: [], days: null }
      expect(await read({ blocks: [impossible] })).toEqual(everywhere([impossible]))
    })

    it('un bloc mal formé ne fait jamais perdre la réponse', async () => {
      const [chart] = block.charts
      const [column] = chart.columns
      const withColumn = (changes: object) => ({
        charts: [{ ...chart, columns: [{ ...column, ...changes }] }],
      })
      const withCell = (changes: object) => withColumn({ cells: [{ ...cells[0], ...changes }] })
      const changes = [
        { version: 2 },
        { kind: 'diagram' },
        { state: 'late' },
        { id: 3 },
        { rows: -1 },
        { columns: '3' },
        { charts: null },
        { charts: [{ ...chart, views: ['pie'] }] },
        { charts: [{ ...chart, columns: [null] }] },
        withColumn({ sources: [0] }),
        withColumn({ column: 1.5 }),
        withCell({ text: 12 }),
        withCell({ value: 12 }),
        withCell({ value: '1e9' }),
        withCell({ value: null }),
        { days: [{ row: 0, text: '2024', day: 'hier' }] },
        { left_out: ['2'] },
        { not_found: undefined },
        { too_large: 'non' },
      ]
      const other = { ...block, id: 'table-9', line: 9 }
      for (const change of changes) {
        const sent = { blocks: [{ ...block, ...change }, other] }
        expect(await read(sent), JSON.stringify(change)).toEqual(everywhere([invalid, other]))
      }
      // Nobody knows where it goes: left out.
      for (const lost of [null, 'x', [], {}, { ...block, line: 0 }, { ...block, line: '3' }]) {
        expect(await read({ blocks: [lost, other] })).toEqual(everywhere([other]))
      }
    })

    it('une galerie après les graphiques (spec 028)', async () => {
      const image = { id: MSG, width: 320, height: 200 }
      const gallery = {
        version: 1,
        id: 'gallery',
        kind: 'gallery',
        items: [{ n: 2, image }],
        more: 1,
      }
      const charts = Array.from({ length: 11 }, (_, i) => ({ ...block, line: i + 1 }))
      expect(await read({ blocks: [...charts, { ...gallery, name: 'plan.png' }] })).toEqual(
        everywhere([...charts.slice(0, 10), gallery]),
      )
      const refused = [
        { items: [] },
        { items: Array.from({ length: 9 }, () => gallery.items[0]) },
        { items: [{ n: 0, image }] },
        { items: [{ n: 1, image: { ...image, id: '../../autre' } }] },
        { items: [{ n: 1, image: { ...image, width: 321 } }] },
        { more: -1 },
        { version: 2 },
      ]
      for (const change of refused) {
        const sent = { blocks: [block, { ...gallery, ...change }] }
        expect(await read(sent), JSON.stringify(change)).toEqual(everywhere([block]))
      }
      // Never anywhere but at the end.
      expect(await read({ blocks: [gallery, block] })).toEqual(everywhere([block]))
    })

    it('dix blocs au plus', async () => {
      const blocks = Array.from({ length: 12 }, (_, i) => ({ ...block, line: i + 1 }))
      expect(await read({ blocks })).toEqual(everywhere(blocks.slice(0, 10)))
    })
  })

  it('throws the refusals of the RAG agent before the stream opens', async () => {
    mockFetch({
      'POST /api/agents/rag/stream': [
        apiError(503, 'embedding_model_unavailable'),
        apiError(409, 'conversation_knowledge_bases_fixed'),
      ],
    })

    await expect(
      streamAgent(ORG, 'rag', 'Q', { knowledgeBaseIds: [KB] }).next(),
    ).rejects.toMatchObject({ status: 503, code: 'embedding_model_unavailable' })
    await expect(
      streamAgent(ORG, 'rag', 'Q', { threadId: 't-1', knowledgeBaseIds: [KB2] }).next(),
    ).rejects.toMatchObject({ status: 409, code: 'conversation_knowledge_bases_fixed' })
  })
})

describe('api client: Google Drive (spec 006)', () => {
  const mounts = `/api/knowledge-bases/${KB}/drive-mounts`
  const mount = `${mounts}/${DRIVE_MOUNT.id}`
  const link = { status: 'available', file_id: DRIVE_FILE_ID }

  it('one function per route of a base: method, path, X-Organization-Id and CSRF', async () => {
    const cases: RouteCase[] = [
      {
        key: `GET ${mounts}`,
        call: () => listDriveMounts(ORG, KB),
        answer: json(driveMounts(DRIVE_MOUNT)),
        result: driveMounts(DRIVE_MOUNT),
      },
      {
        key: `POST ${mounts}`,
        call: () => createDriveMount(ORG, KB, DRIVE_FOLDER.id),
        answer: json(DRIVE_MOUNT, 201),
        result: DRIVE_MOUNT,
        body: { folder_id: DRIVE_FOLDER.id },
      },
      {
        key: `DELETE ${mount}`,
        call: () => deleteDriveMount(ORG, KB, DRIVE_MOUNT.id),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `POST ${mount}/sync`,
        call: () => syncDriveMount(ORG, KB, DRIVE_MOUNT.id),
        answer: json({ status: 'requested' }, 202),
        result: { status: 'requested' },
      },
      {
        key: `POST ${mount}/takeover`,
        call: () => takeOverDriveMount(ORG, KB, DRIVE_MOUNT.id),
        answer: json(DRIVE_MOUNT),
        result: DRIVE_MOUNT,
      },
      {
        key: `GET ${mount}/files`,
        call: () => listDriveFiles(ORG, KB, DRIVE_MOUNT.id),
        answer: json(driveFiles([DRIVE_FILE])),
        result: driveFiles([DRIVE_FILE]),
      },
      {
        key: `GET /api/knowledge-bases/${KB}/documents/${DOC}/drive-link`,
        call: () => getDriveLink(ORG, KB, DOC),
        answer: json(link),
        result: link,
      },
    ]
    const spy = mockFetch(Object.fromEntries(cases.map((c) => [c.key, c.answer])))
    setCsrfToken('csrf-1')

    for (const c of cases) {
      expect(await c.call(), c.key).toEqual(c.result)
      const [call] = callsTo(spy, c.key)
      expect(call.headers.get('X-Organization-Id'), c.key).toBe(ORG)
      expect(call.headers.get('X-CSRF-Token'), c.key).toBe(c.key.startsWith('GET ') ? null : 'csrf-1')
      expect(call.body, c.key).toEqual(c.body)
      expect([...call.query.keys()], c.key).toEqual([])
    }
    expect(spy).toHaveBeenCalledTimes(cases.length)

    await listDriveFiles(ORG, KB, DRIVE_MOUNT.id, { offset: 20, limit: 20 })
    expect(Object.fromEntries(callsTo(spy, `GET ${mount}/files`)[1].query)).toEqual({
      offset: '20',
      limit: '20',
    })
  })

  it('my own connection and folders belong to no organization', async () => {
    const spy = mockFetch({
      'GET /api/drive/connection': json(DRIVE_CONNECTED),
      'POST /api/drive/authorizations': noContent(),
      'DELETE /api/drive/connection': noContent(),
      'GET /api/drive/folders': json({ folders: [DRIVE_FOLDER] }),
    })
    setCsrfToken('csrf-1')

    expect(await getDriveConnection()).toEqual(DRIVE_CONNECTED)
    expect(await startDriveAuthorization()).toBeUndefined()
    expect(await disconnectDrive()).toBeUndefined()
    expect(await listDriveFolders('my_drive')).toEqual({ folders: [DRIVE_FOLDER] })
    await listDriveFolders('folder', DRIVE_FOLDER.id)

    for (const call of spy.mock.calls.map(([, init]) => new Headers(init?.headers))) {
      expect(call.has('X-Organization-Id')).toBe(false)
    }
    for (const key of ['POST /api/drive/authorizations', 'DELETE /api/drive/connection']) {
      expect(callsTo(spy, key)[0].headers.get('X-CSRF-Token')).toBe('csrf-1')
    }
    expect(
      callsTo(spy, 'GET /api/drive/folders').map((c) => Object.fromEntries(c.query)),
    ).toEqual([{ location: 'my_drive' }, { location: 'folder', id: DRIVE_FOLDER.id }])
    // The browser navigates to this fixed address of Forge, never to one given by an answer.
    expect(DRIVE_AUTHORIZE_URL).toBe('/api/drive/authorize')
  })

  it('ApiError reads reason and retryAfterSeconds, only when well formed', async () => {
    const refusal = (body: object) => json({ message: 'Raw server message.', ...body }, 409)
    mockFetch({
      [`POST ${mount}/sync`]: [
        refusal({ code: 'drive_mount_suspended', reason: 'holder_not_editor' }),
        refusal({ code: 'drive_sync_too_soon', retry_after_seconds: 540 }),
        refusal({ code: 'drive_sync_too_soon', retry_after_seconds: '540', reason: 7 }),
        refusal({ code: 'drive_sync_too_soon', retry_after_seconds: -1 }),
      ],
    })
    const refused = () => syncDriveMount(ORG, KB, DRIVE_MOUNT.id).catch((e: unknown) => e)

    expect(await refused()).toMatchObject({
      code: 'drive_mount_suspended',
      reason: 'holder_not_editor',
      retryAfterSeconds: null,
    })
    expect(await refused()).toMatchObject({ reason: null, retryAfterSeconds: 540 })
    expect(await refused()).toMatchObject({ reason: null, retryAfterSeconds: null })
    expect(await refused()).toMatchObject({ retryAfterSeconds: null })
  })
})

describe('api client: spending limits (spec 013)', () => {
  it('one function per route: method, path, body, X-Organization-Id and CSRF', async () => {
    const mine: MySpending = {
      spent_usd: 3.1,
      reserved_usd: 0.4,
      limit_usd: 10,
      remaining_usd: 6.5,
      renews_on: '2027-01-01',
    }
    const limits: SpendingLimits = {
      organization_limit_usd: 50,
      member_limit_usd: 10,
      guest_limit_usd: 0,
    }
    const overview: SpendingOverview = {
      limits,
      organization_cap_usd: 100,
      current: { month: '2026-12-01', total_usd: 0, people: [], departed_usd: 0 },
      previous: { month: '2026-11-01', total_usd: 0, people: [], departed_usd: 0 },
    }
    const memberLimit = `PUT /api/organization/members/${USER}/spending-limit`
    const spy = mockFetch({
      'GET /api/organization/spending/me': json(mine),
      'GET /api/organization/spending': json(overview),
      'PUT /api/organization/spending/limits': json(overview),
      [memberLimit]: noContent(),
    })
    setCsrfToken('csrf-1')

    expect(await getMySpending(ORG)).toEqual(mine)
    expect(await getSpending(ORG)).toEqual(overview)
    expect(await updateSpendingLimits(ORG, limits)).toEqual(overview)
    // Three different things: an amount, none at all (free models only), and no particular limit.
    for (const limit of [25.5, 0, null]) await setMemberSpendingLimit(ORG, USER, limit)

    expect(callsTo(spy, 'PUT /api/organization/spending/limits')[0].body).toEqual(limits)
    expect(callsTo(spy, memberLimit).map((c) => c.body)).toEqual([
      { limit_usd: 25.5 },
      { limit_usd: 0 },
      { limit_usd: null },
    ])
    for (const call of calls(spy)) {
      expect(call.headers.get('X-Organization-Id')).toBe(ORG)
      expect(call.headers.get('X-CSRF-Token')).toBe(call.method === 'GET' ? null : 'csrf-1')
    }
  })

  it('ApiError reads spending on its own code only, when well formed', async () => {
    const spending = {
      limit: 'person',
      renews_on: '2027-01-01',
      free_model_available: false,
      needed_usd: 0.71,
      available_usd: 0.2,
    }
    const refusals = [
      { code: 'spending_limit_reached', spending: { ...spending, extra: 1 } },
      { code: 'spending_limit_reached', spending: { ...spending, needed_usd: '1' } },
      { code: 'spending_limit_reached', spending: { ...spending, available_usd: -1 } },
      // An amount left is only the person's own (FR-20).
      { code: 'spending_limit_reached', spending: { ...spending, limit: 'organization' } },
      { code: 'spending_limit_reached' },
      { code: 'agent_error', spending },
    ]
    mockFetch({
      'POST /api/agents/rag/invoke': refusals.map((body) => json({ message: 'x', ...body }, 409)),
    })

    const read: unknown[] = []
    for (const { code } of refusals) {
      const error: unknown = await invokeAgent(ORG, 'rag', 'Préavis ?').catch((e: unknown) => e)
      expect(error).toMatchObject({ code })
      read.push(error instanceof ApiError ? error.spending : 'not an ApiError')
    }
    expect(read).toEqual([spending, null, null, null, null, null])
  })

  it('ApiError reads workflow on its own code only, when well formed (spec 018)', async () => {
    const workflow = { rule: 'write_last', step_index: 4 }
    const refusals: [object, unknown][] = [
      [{ code: 'invalid_workflow', workflow: { ...workflow, extra: 1 } }, workflow],
      // The number of steps: no step to name.
      [
        { code: 'invalid_workflow', workflow: { rule: 'step_count' } },
        { rule: 'step_count', step_index: null },
      ],
      ...['mail_alone', 'mail_approval', 'calendar_alone', 'calendar_approval'].map((rule): [object, unknown] => [
        { code: 'invalid_workflow', workflow: { rule, step_index: 1 } },
        { rule, step_index: 1 },
      ]),
      [{ code: 'invalid_workflow', workflow: { ...workflow, rule: 'no_loop' } }, null],
      [{ code: 'invalid_workflow', workflow: { ...workflow, step_index: -1 } }, null],
      [{ code: 'invalid_workflow' }, null],
      [{ code: 'agent_error', workflow }, null],
    ]
    mockFetch({
      'POST /api/agents/rag/invoke': refusals.map(([body]) =>
        json({ message: 'x', ...body }, 422),
      ),
    })
    for (const [body, expected] of refusals) {
      const error: unknown = await invokeAgent(ORG, 'rag', 'x').catch((e: unknown) => e)
      expect(error, JSON.stringify(body)).toMatchObject({ workflow: expected })
    }
  })
})

describe('api client: configured agents (spec 009)', () => {
  const AGENT = '99999999-9999-4999-8999-999999999999'
  const base = `/api/configured-agents/${AGENT}`
  const MINE: ConfiguredAgentSummary = {
    id: AGENT,
    name: 'Juridique',
    description: 'Contrats en cours.',
    kind: 'rag',
    owner_name: 'Alice',
    is_owner: true,
    readable_knowledge_bases: 1,
    total_knowledge_bases: 2,
    suggested_questions: ['Quel préavis ?'],
    has_draft: true,
    is_favorite: false,
  }
  const SHARE: ConfiguredAgentShare = { user_id: USER, name: 'Eve', email: 'eve@acme.test' }
  const CONFIGURATION: ConfiguredAgentDetail = {
    id: AGENT,
    kind: 'rag',
    name: 'Juridique',
    description: '',
    instructions: 'Réponds en deux phrases.',
    default_model_id: null,
    knowledge_bases: [
      { id: KB, name: 'Contrats' },
      { id: KB2, name: null },
    ],
    suggested_questions: [],
    version: 3,
    draft: null,
    shared_with_organization: false,
    shares: [SHARE],
  }
  const STATE = { version: 3, revision: null }
  const SAVED = {
    ...STATE,
    name: 'Juridique',
    description: '',
    instructions: 'Sois bref.',
    default_model_id: null,
    knowledge_base_ids: [KB],
    suggested_questions: ['Quel préavis ?'],
  }
  const MANAGED: ConfiguredAgentAdminItem = {
    id: AGENT,
    name: 'Juridique',
    kind: 'rag',
    owner: null,
    scope: 'people',
    created_at: '2026-12-22T09:00:00Z',
  }
  const USABLE = {
    models: [GEMINI],
    default_model_id: null,
    confidential_scope: false,
    not_permitted_for_confidential: [],
  }

  it('one function per route: method, path, body, X-Organization-Id and CSRF', async () => {
    const created = { kind: 'rag' as const, name: 'Juridique', knowledge_base_ids: [KB] }
    const changes = { shared_with_organization: true }
    const cases: RouteCase[] = [
      {
        key: 'GET /api/configured-agents',
        call: () => listConfiguredAgents(ORG),
        answer: json([MINE]),
        result: [MINE],
      },
      {
        key: 'POST /api/configured-agents',
        call: () => createConfiguredAgent(ORG, created),
        answer: json(CONFIGURATION, 201),
        result: CONFIGURATION,
        body: created,
      },
      {
        key: 'GET /api/configured-agents/administration',
        call: () => listConfiguredAgentsForAdministration(ORG),
        answer: json([MANAGED]),
        result: [MANAGED],
      },
      {
        key: `GET ${base}`,
        call: () => getConfiguredAgent(ORG, AGENT),
        answer: json(CONFIGURATION),
        result: CONFIGURATION,
      },
      {
        key: `PATCH ${base}`,
        call: () => updateConfiguredAgent(ORG, AGENT, changes),
        answer: json(CONFIGURATION),
        result: CONFIGURATION,
        body: changes,
      },
      {
        key: `PUT ${base}/draft`,
        call: () => saveConfiguredAgentDraft(ORG, AGENT, SAVED),
        answer: json(CONFIGURATION),
        result: CONFIGURATION,
        body: SAVED,
      },
      {
        key: `DELETE ${base}/draft`,
        call: () => discardConfiguredAgentDraft(ORG, AGENT),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `DELETE ${base}/draft/trial`,
        call: () => deleteTrial(ORG, AGENT),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `GET ${base}/draft/models`,
        call: () => listTrialModels(ORG, AGENT),
        answer: json(USABLE),
        result: USABLE,
      },
      {
        key: `POST ${base}/publish`,
        call: () => publishConfiguredAgent(ORG, AGENT, STATE),
        answer: json(CONFIGURATION),
        result: CONFIGURATION,
        body: STATE,
      },
      {
        key: `POST ${base}/duplicate`,
        call: () => duplicateConfiguredAgent(ORG, AGENT),
        answer: json({ agent: CONFIGURATION, left_out: 1, default_model_dropped: true }, 201),
        result: { agent: CONFIGURATION, left_out: 1, default_model_dropped: true },
      },
      {
        key: `GET ${base}/versions`,
        call: () => listConfiguredAgentVersions(ORG, AGENT),
        answer: json([]),
        result: [],
      },
      {
        key: `GET ${base}/versions/2`,
        call: () => getConfiguredAgentVersion(ORG, AGENT, 2),
        answer: json({ number: 2 }),
        result: { number: 2 },
      },
      {
        key: `DELETE ${base}/versions/2`,
        call: () => deleteConfiguredAgentVersion(ORG, AGENT, 2),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `POST ${base}/versions/2/restore`,
        call: () => restoreConfiguredAgentVersion(ORG, AGENT, 2, STATE),
        answer: json({ agent: CONFIGURATION, left_out: 1 }),
        result: { agent: CONFIGURATION, left_out: 1 },
        body: STATE,
      },
      {
        key: `DELETE ${base}`,
        call: () => deleteConfiguredAgent(ORG, AGENT),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `PUT ${base}/owner`,
        call: () => assignConfiguredAgentOwner(ORG, AGENT, USER),
        answer: json(MANAGED),
        result: MANAGED,
        body: { user_id: USER },
      },
      {
        key: `POST ${base}/shares`,
        call: () => shareConfiguredAgent(ORG, AGENT, 'eve@acme.test'),
        answer: json(SHARE, 201),
        result: SHARE,
        body: { email: 'eve@acme.test' },
      },
      {
        key: `DELETE ${base}/shares/${USER}`,
        call: () => unshareConfiguredAgent(ORG, AGENT, USER),
        answer: noContent(),
        result: undefined,
      },
      {
        key: `GET ${base}/models`,
        call: () => listConfiguredAgentModels(ORG, AGENT),
        answer: json(USABLE),
        result: USABLE,
      },
    ]
    const spy = mockFetch(Object.fromEntries(cases.map((c) => [c.key, c.answer])))
    setCsrfToken('csrf-1')

    for (const c of cases) {
      expect(await c.call(), c.key).toEqual(c.result)
      const sent = callsTo(spy, c.key)
      expect(sent, c.key).toHaveLength(1)
      const [call] = sent
      expect(call.headers.get('X-Organization-Id'), c.key).toBe(ORG)
      expect(call.headers.get('X-CSRF-Token'), c.key).toBe(
        c.key.startsWith('GET ') ? null : 'csrf-1',
      )
      expect(call.body, c.key).toEqual(c.body)
      expect([...call.query.keys()], c.key).toEqual([])
    }
    expect(spy).toHaveBeenCalledTimes(cases.length)
  })

  it('streamTrial: a message to the draft (spec 015)', async () => {
    const stream = `POST ${base}/draft/stream`
    const spy = mockFetch({ [stream]: sse(metadata() + DONE) })
    const events = await collect(streamTrial(ORG, AGENT, 'Préavis ?', { modelId: GEMINI.id }))
    expect(events.at(-1)).toEqual({ type: 'done' })
    expect(callsTo(spy, stream)[0].body).toEqual({ message: 'Préavis ?', model_id: GEMINI.id })
  })

  it('streamConfiguredAgent: typed events, and never a knowledge base in the body', async () => {
    const stream = `POST ${base}/stream`
    const notice = 'event: notice\ndata: {"code":"partial_access","readable":1,"total":2}\n\n'
    const spy = mockFetch({ [stream]: sse(metadata() + notice + 'event: x\ndata: {}\n\n' + DONE) })
    setCsrfToken('csrf-1')

    expect(
      await collect(streamConfiguredAgent(ORG, AGENT, 'Préavis ?', { modelId: GEMINI.id })),
    ).toEqual([
      { type: 'metadata', thread_id: 't-1', model: OPUS },
      { type: 'notice', code: 'partial_access', readable: 1, total: 2 },
      { type: 'done' },
    ])
    // Whatever the caller gives, the bases come from the agent (the server refuses the field).
    const next = { threadId: 't-1', knowledgeBaseIds: [KB] }
    await collect(streamConfiguredAgent(ORG, AGENT, 'Et ensuite ?', next))

    const sent = callsTo(spy, stream)
    expect(sent.map((c) => c.body)).toEqual([
      { message: 'Préavis ?', model_id: GEMINI.id },
      { message: 'Et ensuite ?', thread_id: 't-1' },
    ])
    expect(sent[0].headers.get('X-Organization-Id')).toBe(ORG)
    expect(sent[0].headers.get('X-CSRF-Token')).toBe('csrf-1')
  })

  it('throws the refusals of a configured agent before the stream opens', async () => {
    mockFetch({
      [`POST ${base}/stream`]: [
        apiError(404, 'agent_not_found'),
        apiError(409, 'no_readable_agent_knowledge_base'),
      ],
    })

    await expect(streamConfiguredAgent(ORG, AGENT, 'Q').next()).rejects.toMatchObject({
      status: 404,
      code: 'agent_not_found',
    })
    await expect(streamConfiguredAgent(ORG, AGENT, 'Q').next()).rejects.toMatchObject({
      status: 409,
      code: 'no_readable_agent_knowledge_base',
    })
  })
})

describe('api client: the Analyst (spec 012)', () => {
  const { ANALYSIS, APPROVE, PLAN, PREPARE, REFUSE, RESULT, STOP } = analyst

  it('one function per route: path, body, X-Organization-Id and CSRF', async () => {
    const spy = mockFetch({
      [PREPARE]: analyst.planned(),
      [APPROVE]: analyst.analyzed(),
      [REFUSE]: noContent(),
      [STOP]: noContent(),
    })
    setCsrfToken('csrf-1')

    const start = { modelId: PLAN.model.id, knowledgeBaseIds: ['kb-1'] }
    expect(await collect(prepareAnalysis(ORG, 'Compare', start))).toContainEqual({
      type: 'plan',
      ...PLAN,
    })
    await collect(prepareAnalysis(ORG, 'Et les pénalités ?', { threadId: 't-1' }))
    const events = await collect(approveAnalysis(ORG, ANALYSIS, ['doc-nord', 'doc-sud']))
    expect(events).toContainEqual({
      type: 'step',
      step: 'read',
      documents_read: 1,
      documents_total: 2,
    })
    expect(events).toContainEqual({ type: 'final', ...RESULT })
    await refuseAnalysis(ORG, ANALYSIS)
    await stopAnalysis(ORG, ANALYSIS)

    const bodies: [string, unknown[]][] = [
      [
        PREPARE,
        [
          { message: 'Compare', model_id: PLAN.model.id, knowledge_base_ids: ['kb-1'] },
          { message: 'Et les pénalités ?', thread_id: 't-1' },
        ],
      ],
      [APPROVE, [{ document_ids: ['doc-nord', 'doc-sud'] }]],
      [REFUSE, [undefined]],
      [STOP, [undefined]],
    ]
    for (const [route, expected] of bodies) {
      const sent = callsTo(spy, route)
      expect(sent.map((c) => c.body), route).toEqual(expected)
      for (const call of sent) {
        expect(call.headers.get('X-Organization-Id'), route).toBe(ORG)
        expect(call.headers.get('X-CSRF-Token'), route).toBe('csrf-1')
      }
    }
  })

  it('throws the refusal of an approval before the stream opens', async () => {
    mockFetch({ [APPROVE]: apiError(409, 'analysis_already_running') })
    await expect(approveAnalysis(ORG, ANALYSIS, ['doc-nord']).next()).rejects.toMatchObject({
      status: 409,
      code: 'analysis_already_running',
    })
  })
})

describe('api client: the Missions (spec 033)', () => {
  const { APPROVE, COSTS, FINAL, GET, MISSION, PENDING, PREPARE, REFUSE, STOP } = missions

  it('one function per route: path, body, X-Organization-Id and CSRF', async () => {
    const spy = mockFetch({
      [PREPARE]: missions.prepared(),
      [APPROVE]: missions.done(),
      [COSTS]: json([{ model_id: 'm', max_cost_usd: 0.02, automatic: false }]),
      [GET]: json(PENDING),
      [REFUSE]: noContent(),
      [STOP]: noContent(),
    })
    setCsrfToken('csrf-1')

    const start = { modelId: 'm', knowledgeBaseIds: ['kb-1'] }
    const events = await collect(prepareMission(ORG, 'Compare', start))
    expect(events).toContainEqual({ type: 'mission', mission: PENDING })
    // While preparing, no task is at work.
    expect(events).toContainEqual({
      type: 'step',
      task: null,
      redone: false,
      state: 'running',
      documents_read: null,
      documents_total: null,
    })
    expect(await collect(approveMission(ORG, MISSION, 'empreinte-1'))).toContainEqual({
      type: 'final',
      ...FINAL,
    })
    expect(await listPreparationCosts(ORG)).toEqual([
      { model_id: 'm', max_cost_usd: 0.02, automatic: false },
    ])
    expect(await getMission(ORG, MISSION)).toEqual(PENDING)
    await refuseMission(ORG, MISSION)
    await stopMission(ORG, MISSION)

    expect(callsTo(spy, PREPARE)[0].body).toEqual({
      message: 'Compare',
      model_id: 'm',
      knowledge_base_ids: ['kb-1'],
    })
    expect(callsTo(spy, APPROVE)[0].body).toEqual({ offer: 'empreinte-1' })
    for (const route of [PREPARE, APPROVE, REFUSE, STOP]) {
      const [call] = callsTo(spy, route)
      expect(call.headers.get('X-Organization-Id'), route).toBe(ORG)
      expect(call.headers.get('X-CSRF-Token'), route).toBe('csrf-1')
    }
  })

  it('ignores a malformed event whole, and keeps only the known problems', () => {
    const read = (event: string, data: object) => toMissionEvent(event, JSON.stringify(data))
    const [first, ...others] = PENDING.tasks
    for (const bad of [
      { ...PENDING, status: 'approved' },
      { ...PENDING, offer: { ...PENDING.offer, max_cost_usd: '1' } },
      { ...PENDING, offer: undefined },
      { ...PENDING, tasks: [{ ...first, after: [1] }, ...others] },
      { ...PENDING, tasks: [{ ...first, capability: 'send' }, ...others] },
      { ...PENDING, questions: [1] },
      { ...PENDING, expected_items: [{ text: 'Un tableau', form: 'html' }] },
      { ...PENDING, findings: [{ item: 0, cause: 'secret' }] },
      { ...PENDING, ending: 'perfect' },
    ]) {
      expect(read('mission', bad)).toBeNull()
    }
    const revision = { items: [0], causes: ['not_found'], added: ['search', 'write'] }
    expect(read('revision', revision)).toEqual({ type: 'revision', ...revision })
    expect(read('revision', { ...revision, added: [] })).toBeNull()
    expect(read('revision', { ...revision, causes: ['x'] })).toBeNull()
    expect(read('final', { ...FINAL, ending: undefined })).toBeNull()
    expect(read('final', { ...FINAL, states: undefined })).toBeNull()
    expect(read('final', { ...FINAL, limits: ['searches'] })).toBeNull()
    expect(read('step', { task: 0, state: 'maybe' })).toBeNull()
    expect(read('error', { code: 'unknown', problems: ['cycle', 'x'] })).toEqual({
      type: 'error',
      code: 'agent_error',
      problems: ['cycle'],
    })
  })
})

describe('api client: workflows (spec 018)', () => {
  const RUN = '99999999-9999-4999-8999-999999999999'
  const workflow = `/api/workflows/${WORKFLOW.id}`
  const run = `/api/workflow-runs/${RUN}`
  const { model, steps } = LAUNCH_PREVIEW
  const INPUT: WorkflowInput = {
    name: WORKFLOW.name,
    description: '',
    default_model_id: null,
    knowledge_base_ids: [KB],
    steps: WORKFLOW_DETAIL.steps,
  }
  const LAUNCH = {
    model_id: model.id,
    fingerprint: LAUNCH_PREVIEW.fingerprint,
    answers: ['nettoyage', ''],
  }
  const WAITING: WorkflowRun = {
    run_id: RUN,
    workflow_id: WORKFLOW.id,
    status: 'waiting',
    ended_reason: null,
    steps,
    step_index: 2,
    model,
    approval: {
      kind: 'documents',
      emails: [],
      events: [],
      message: 'Retirez les contrats inutiles.',
      deadline: '2026-12-25T08:12:00Z',
      documents: [{ document_id: 'doc-nord', name: 'Contrat Nord.pdf', pages: 12 }],
      text: null,
      citations: [],
      spent_usd: 0,
      reserved_usd: 2.07,
      may_stop_early: false,
      blocks: [],
    },
  }
  const FINAL: WorkflowFinal = {
    text: 'Trois mois [1].',
    outcome: 'answered',
    source: 'bases',
    email_sources: [],
    event_sources: [],
    citations: [analyst.SOURCE],
    readings: [{ document_id: 'doc-nord', name: 'Contrat Nord.pdf', reading: 'full' }],
    limits: [],
    incomplete: false,
    truncated: false,
    failed_step: null,
    cost_usd: 0.76,
    blocks: [],
    seal: 'c2NlYXUtZGUtdGVzdA',
  }
  const { ev } = analyst
  const STARTED = ev('metadata', { run_id: RUN, steps, model })

  it('one function per route: path, body, X-Organization-Id and CSRF', async () => {
    // Spec 020: shared with me by someone who left; the scope is told to the owner only.
    const received: WorkflowSummary = {
      ...WORKFLOW,
      is_owner: false,
      owner_name: null,
      scope: null,
    }
    const share: ConfiguredAgentShare = { user_id: USER, name: 'Eve', email: 'eve@acme.test' }
    const managed: WorkflowAdminItem = {
      id: WORKFLOW.id,
      name: WORKFLOW.name,
      owner: null, // they left
      scope: 'people',
      created_at: '2026-12-25T08:12:00Z',
      is_method: false,
    }
    // The default of the workflow is not permitted to me: it is not named.
    const usable = { ...USABLE_DEFAULT_ONLY, default_model_id: null }
    const spy = mockFetch({
      'GET /api/workflows': json([WORKFLOW, received]),
      'GET /api/workflows/administration': json([managed]),
      'POST /api/workflows': json(WORKFLOW_DETAIL, 201),
      [`GET ${workflow}`]: json(WORKFLOW_DETAIL),
      [`PUT ${workflow}`]: json(WORKFLOW_DETAIL),
      [`DELETE ${workflow}`]: noContent(),
      [`PUT ${workflow}/owner`]: json(managed),
      [`PUT ${workflow}/sharing`]: noContent(),
      [`POST ${workflow}/shares`]: json(share, 201),
      [`DELETE ${workflow}/shares/${USER}`]: noContent(),
      [`GET ${workflow}/launch`]: json(LAUNCH_PREVIEW),
      [`GET ${workflow}/models`]: json(usable),
      [`POST ${workflow}/runs`]: sse(
        STARTED + ev('step', { step_index: 1, block: 'search' }) + ev('approval', WAITING) + DONE,
      ),
      [`GET ${run}`]: json(WAITING),
      [`POST ${run}/approve`]: sse(
        STARTED +
          ev('step', { step_index: 3, block: 'read', documents_read: 1, documents_total: 1 }) +
          ev('final', FINAL) +
          DONE,
      ),
      [`POST ${run}/refuse`]: noContent(),
      [`POST ${run}/stop`]: noContent(),
      [`GET ${run}/sources/1`]: json({ status: 'access_removed', citation: null }),
    })
    setCsrfToken('csrf-1')

    expect(await listWorkflows(ORG)).toEqual([WORKFLOW, received])
    expect(await createWorkflow(ORG, INPUT)).toEqual(WORKFLOW_DETAIL)
    expect(await listWorkflowsForAdministration(ORG)).toEqual([managed])
    expect(await getWorkflow(ORG, WORKFLOW.id)).toEqual(WORKFLOW_DETAIL)
    expect(await updateWorkflow(ORG, WORKFLOW.id, INPUT)).toEqual(WORKFLOW_DETAIL)
    await deleteWorkflow(ORG, WORKFLOW.id)
    expect(await assignWorkflowOwner(ORG, WORKFLOW.id, USER)).toEqual(managed)
    await setWorkflowSharing(ORG, WORKFLOW.id, true)
    expect(await shareWorkflow(ORG, WORKFLOW.id, share.email)).toEqual(share)
    await unshareWorkflow(ORG, WORKFLOW.id, USER)
    expect(await previewLaunch(ORG, WORKFLOW.id)).toEqual(LAUNCH_PREVIEW)
    await previewLaunch(ORG, WORKFLOW.id, model.id)
    expect(await listWorkflowModels(ORG, WORKFLOW.id)).toEqual(usable)
    expect(await collect(launchWorkflow(ORG, WORKFLOW.id, LAUNCH))).toEqual([
      { type: 'metadata', run_id: RUN, steps, model },
      { type: 'step', step_index: 1, block: 'search' },
      { type: 'approval', ...WAITING },
      { type: 'done' },
    ])
    expect(await getWorkflowRun(ORG, RUN)).toEqual(WAITING)
    const approval = { step_index: 2, document_ids: ['doc-nord'] }
    const events = await collect(approveWorkflowRun(ORG, RUN, approval))
    expect(events[1]).toMatchObject({ type: 'step', documents_read: 1, documents_total: 1 })
    expect(events[2]).toEqual({ type: 'final', ...FINAL })
    await refuseWorkflowRun(ORG, RUN)
    await stopWorkflowRun(ORG, RUN)
    expect(await openWorkflowSource(ORG, RUN, 1)).toMatchObject({ status: 'access_removed' })

    const launches = callsTo(spy, `GET ${workflow}/launch`)
    expect(launches.map((c) => c.query.get('model_id'))).toEqual([null, model.id])
    const bodies: [string, unknown][] = [
      ['POST /api/workflows', INPUT],
      [`PUT ${workflow}`, INPUT],
      [`DELETE ${workflow}`, undefined],
      [`PUT ${workflow}/owner`, { user_id: USER }],
      [`PUT ${workflow}/sharing`, { shared_with_organization: true }],
      [`POST ${workflow}/shares`, { email: share.email }],
      [`DELETE ${workflow}/shares/${USER}`, undefined],
      [`POST ${workflow}/runs`, LAUNCH],
      [`POST ${run}/approve`, approval],
      [`POST ${run}/refuse`, undefined],
      [`POST ${run}/stop`, undefined],
    ]
    for (const [route, body] of bodies) {
      const sent = callsTo(spy, route)
      expect(sent.map((c) => c.body), route).toEqual([body])
      expect(sent[0].headers.get('X-CSRF-Token'), route).toBe('csrf-1')
    }
    expect(calls(spy).every((c) => c.headers.get('X-Organization-Id') === ORG)).toBe(true)
  })

  it('throws the refusal of a launch before the stream opens', async () => {
    mockFetch({ [`POST ${workflow}/runs`]: apiError(409, 'launch_changed') })
    await expect(launchWorkflow(ORG, WORKFLOW.id, LAUNCH).next()).rejects.toMatchObject({
      status: 409,
      code: 'launch_changed',
    })
  })

  it('ignores a malformed result or wait whole, and never an error', async () => {
    mockFetch({
      [`POST ${workflow}/runs`]: sse(
        ev('final', { ...FINAL, limits: ['cost'] }) + // a limit, but not « incomplete »
          ev('approval', { ...WAITING, status: 'running' }) +
          ev('step', { step_index: 3, block: 'read' }) +
          ev('error', { code: 'unheard_of', step_index: 3 }),
      ),
    })
    expect(await collect(launchWorkflow(ORG, WORKFLOW.id, LAUNCH))).toEqual([
      { type: 'error', message: '', code: 'agent_error', step_index: 3 },
    ])
  })
})

describe('api client: workflow proposals (spec 021)', () => {
  const PROPOSALS = 'POST /api/workflow-proposals'
  const { model } = LAUNCH_PREVIEW
  const { ev } = analyst
  const REQUEST = { need: 'Comparer nos contrats.', model_id: model.id, max_cost_usd: 0.34 }
  const { name, description, steps } = WORKFLOW_DETAIL
  const PROPOSAL = {
    outcome: 'proposal',
    name,
    description,
    steps,
    // « Faire valider » was added by Forge.
    why: steps.map(({ block }) => (block === 'approve' ? null : 'Pour <b>comparer</b>.')),
    suited_base: 'des contrats',
    to_check: ['Douze documents au plus.'],
    not_done: ['Envoyer un courriel.'],
  } satisfies ProposalFinal

  it('proposition : chaque issue, événement inconnu ignoré', async () => {
    const options: ProposalOptions = {
      models: [{ model, max_cost_usd: 0.34 }],
      default_model_id: null,
    }
    const outcomes: ProposalFinal[] = [
      PROPOSAL,
      { outcome: 'precisions', precisions: ['Quels documents faut-il lire ?'] },
      { outcome: 'impossible', reason: 'Forge ne réserve pas de train.' },
    ]
    const spy = mockFetch({
      'GET /api/workflow-proposals/options': json(options),
      [PROPOSALS]: outcomes.map((outcome) =>
        sse(
          ev('metadata', { model }) +
            ev('token', { text: 'x' }) +
            ev('final', { ...outcome, knowledge_base_ids: [KB] }) +
            DONE,
        ),
      ),
    })
    setCsrfToken('csrf-1')

    expect(await getProposalOptions(ORG)).toEqual(options)
    for (const outcome of outcomes) {
      expect(await collect(requestProposal(ORG, REQUEST))).toEqual([
        { type: 'metadata', model },
        { type: 'final', ...outcome },
        { type: 'done' },
      ])
    }
    expect(callsTo(spy, PROPOSALS)[0].body).toEqual(REQUEST)
    expect(callsTo(spy, PROPOSALS)[0].headers.get('X-CSRF-Token')).toBe('csrf-1')
    expect(calls(spy).every((c) => c.headers.get('X-Organization-Id') === ORG)).toBe(true)
  })

  it('proposition mal formée : ignorée en entier ; une erreur ne l’est jamais', async () => {
    const [ask, search, ...rest] = steps
    const malformed: unknown[] = [
      { ...PROPOSAL, outcome: 'other' },
      { ...PROPOSAL, steps: [ask, { ...search, recent_days: 60 }, ...rest] },
      { ...PROPOSAL, steps: [ask, { ...search, block: 'mail' }, ...rest] },
      { ...PROPOSAL, steps: [ask, { ...search, mode: 'mail' }, ...rest] },
      { ...PROPOSAL, steps: [{ ...ask, questions: [{ text: 'Type ?' }] }, search, ...rest] },
      { ...PROPOSAL, why: PROPOSAL.why.slice(1) },
      { ...PROPOSAL, to_check: null },
      { outcome: 'precisions', precisions: [] },
      { outcome: 'impossible' },
    ]
    mockFetch({
      [PROPOSALS]: [
        sse(
          malformed.map((final) => ev('final', final)).join('') +
            ev('error', { code: 'proposal_rejected', message: 'Raw.' }) +
            ev('error', { code: 'unheard_of' }),
        ),
        apiError(409, 'proposal_cost_changed'),
      ],
    })
    expect(await collect(requestProposal(ORG, REQUEST))).toEqual([
      { type: 'error', code: 'proposal_rejected', message: 'Raw.' },
      { type: 'error', code: 'agent_error', message: '' },
    ])
    await expect(requestProposal(ORG, REQUEST).next()).rejects.toMatchObject({
      code: 'proposal_cost_changed',
    })
  })
})

// Spec 022 (plan « Contrat API »).
describe('api client: sending a result to Google (spec 022)', () => {
  const run = `/api/workflow-runs/${RUN}`

  it('envoi : requête et réponse', async () => {
    const sending: ResultExportRequest = {
      kind: 'spreadsheet',
      title: 'Tableau des différences — 26 décembre 2026',
      with_sources: false,
      confirmation_id: '7a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d',
      result: RUN_RESULT,
    }
    const done: ResultExportDone = {
      url: 'https://docs.google.com/spreadsheets/d/1AbC/edit',
      kind: 'spreadsheet',
    }
    const check: ResultExportCheck = {
      allowed: false,
      reason: 'result_confidential',
      authorized: true,
    }
    const organization = { id: ORG, name: 'Acme', role: 'admin', permissions: [] }
    const spy = mockFetch({
      [`GET ${run}/exports/check`]: json(check),
      [`POST ${run}/exports`]: json(done, 201),
      'PUT /api/organization/result-export': json({ ...organization, result_export_enabled: false }),
    })
    setCsrfToken('csrf-1')

    expect(await checkResultExport(ORG, RUN)).toEqual(check)
    expect(await exportResult(ORG, RUN, sending)).toEqual(done)
    expect(await setResultExport(ORG, false)).toMatchObject({ result_export_enabled: false })

    // The result goes back whole, with its seal; nothing else is added.
    expect(callsTo(spy, `POST ${run}/exports`)[0].body).toEqual(sending)
    expect(sending.result.seal).not.toBeNull()
    expect(callsTo(spy, 'PUT /api/organization/result-export')[0].body).toEqual({
      enabled: false,
    })
    for (const call of calls(spy)) {
      expect(call.headers.get('X-Organization-Id')).toBe(ORG)
      expect(call.headers.get('X-CSRF-Token')).toBe(call.method === 'GET' ? null : 'csrf-1')
    }
  })

  it('un résultat complet revient à l’identique, tel que le serveur l’a scellé (revue m5)', () => {
    // `workflowFinal.case.json`: a complete `final` exactly as Forge writes it (pytest checks it,
    // `tests/test_seal.py`). The page sends back what it rebuilt: one field lost or added, and the
    // seal no longer matches (`result_not_recognized`).
    const event = toWorkflowEvent('final', JSON.stringify(sealedCase))
    if (event?.type !== 'final') throw new Error('a final was expected')
    const { type: _, ...rebuilt } = event
    expect(rebuilt).toStrictEqual(sealedCase)
    expect(canonical(rebuilt)).toBe(canonical(sealedCase))
  })

  it("le sceau du résultat est gardé tel quel, et vaut null s'il manque", () => {
    const final = toWorkflowEvent('final', JSON.stringify(RUN_RESULT))
    expect(final).toMatchObject({ type: 'final', seal: RUN_RESULT.seal })
    const { seal: _, ...unsealed } = RUN_RESULT
    expect(toWorkflowEvent('final', JSON.stringify(unsealed))).toMatchObject({ seal: null })
    expect(toWorkflowEvent('final', JSON.stringify({ ...RUN_RESULT, seal: 7 }))).toMatchObject({
      seal: null,
    })
  })

  it("mon autorisation d'envoi n'appartient à aucune organisation", async () => {
    const spy = mockFetch({
      'GET /api/drive/export-connection': json({
        status: 'active',
        google_email: 'carole@example.com',
      }),
      'POST /api/drive/export-authorizations': noContent(),
      'DELETE /api/drive/export-connection': noContent(),
    })
    setCsrfToken('csrf-1')

    expect(await getDriveExportConnection()).toEqual({
      status: 'active',
      google_email: 'carole@example.com',
    })
    expect(await startDriveExportAuthorization()).toBeUndefined()
    expect(await removeDriveExportConnection()).toBeUndefined()
    for (const call of calls(spy)) {
      expect(call.headers.get('X-Organization-Id')).toBeNull()
      expect(call.headers.get('X-CSRF-Token')).toBe(call.method === 'GET' ? null : 'csrf-1')
    }
    expect(DRIVE_EXPORT_AUTHORIZE_URL).toBe('/api/drive/export-authorize')
  })
})


describe('api client: courriels (spec 023)', () => {
  it('courriels : autorisation personnelle, réglage, liste et source', async () => {
    const email = { email_id: RUN, sender: 'a@example.test', subject: '<b>Bonjour</b>', date: '2026-12-26T12:00:00Z' }
    const connection = { status: 'active', google_email: 'a@example.test', can_connect: true, available: true }
    const launch = { ...LAUNCH_PREVIEW, knowledge_bases: [], total_knowledge_bases: 0,
      mail: { days: 7, words: '', question_indexes: [], max_emails: LAUNCH_PREVIEW.max_documents,
        level: 'standard', authorization: 'active' } }
    const source = { status: 'available', source: { sender: email.sender, subject: email.subject, date: email.date, text: 'Passage' } }
    const spy = mockFetch({
      'GET /api/drive/mail-connection': json(connection),
      'POST /api/drive/mail-authorizations': noContent(),
      'DELETE /api/drive/mail-connection': noContent(),
      'PUT /api/organization/mail-access': json({ mail_access: 'standard' }),
      [`GET /api/workflows/${WORKFLOW.id}/launch`]: json(launch),
      [`GET /api/workflow-runs/${RUN}/email-sources/1`]: json(source),
    })
    setCsrfToken('csrf-1')
    expect(await getMailConnection()).toEqual(connection)
    await startMailAuthorization()
    await removeMailConnection()
    expect(MAIL_AUTHORIZE_URL).toBe('/api/drive/mail-authorize')
    expect(await setMailAccess(ORG, 'standard')).toMatchObject({ mail_access: 'standard' })
    expect(callsTo(spy, 'PUT /api/organization/mail-access')[0].body).toEqual({ mode: 'standard' })
    expect(await previewLaunch(ORG, WORKFLOW.id)).toEqual(launch)
    expect(await openEmailSource(ORG, RUN, 1)).toEqual(source)
    const run = waitingRun()
    const approval = { ...run.approval!, kind: 'emails', documents: [], emails: [email] }
    expect(toWorkflowEvent('approval', JSON.stringify({ ...run, approval }))).toMatchObject({ approval })
    expect(toWorkflowEvent('approval', JSON.stringify({ ...run, approval: { ...approval, text: 'x' } }))).toBeNull()
    const final = { ...RUN_RESULT, source: 'mail', citations: [], email_sources: [{ ...email, n: 1 }] }
    expect(toWorkflowEvent('final', JSON.stringify(final))).toMatchObject(final)
    expect(toWorkflowEvent('final', JSON.stringify({ ...final, citations: RUN_RESULT.citations }))).toBeNull()
    expect(toWorkflowEvent('error', JSON.stringify({ code: 'mail_not_authorized', message: '', step_index: 0 }))).toMatchObject({ code: 'mail_not_authorized' })
  })

  it('agenda : autorisation personnelle, réglage, liste et source (spec 029)', async () => {
    const event = { event_id: RUN, title: '<b>Point</b>', private: true, start_date: '2027-01-04', start_time: '10:00', end_date: '2027-01-04', end_time: '11:00' }
    const connection = { status: 'active', google_email: 'a@example.test', can_connect: true, available: true }
    const { event_id: _, private: __, ...shown } = event
    const source = { status: 'available', source: { ...shown, text: 'Passage' } }
    const spy = mockFetch({
      'GET /api/drive/calendar-connection': json(connection),
      'POST /api/drive/calendar-authorizations': noContent(),
      'DELETE /api/drive/calendar-connection': noContent(),
      'PUT /api/organization/calendar-access': json({ calendar_access: 'standard' }),
      [`GET /api/workflow-runs/${RUN}/event-sources/1`]: json(source),
    })
    setCsrfToken('csrf-1')
    expect(await getCalendarConnection()).toEqual(connection)
    await startCalendarAuthorization()
    await removeCalendarConnection()
    expect(CALENDAR_AUTHORIZE_URL).toBe('/api/drive/calendar-authorize')
    expect(await setCalendarAccess(ORG, 'standard')).toMatchObject({ calendar_access: 'standard' })
    expect(callsTo(spy, 'PUT /api/organization/calendar-access')[0].body).toEqual({ mode: 'standard' })
    expect(await openEventSource(ORG, RUN, 1)).toEqual(source)
    const run = waitingRun()
    const approval = { ...run.approval!, kind: 'events', documents: [], events: [event] }
    const told = (events: object[]) => toWorkflowEvent('approval', JSON.stringify({ ...run, approval: { ...approval, events } }))
    expect(told([event])).toMatchObject({ approval })
    // A private event is never kept without a word; a wrong date shows nothing at all.
    for (const wrong of [{ private: undefined }, { start_date: '4 janvier' }, { end_time: '11h' }]) {
      expect(told([{ ...event, ...wrong }])).toBeNull()
    }
    const final = { ...RUN_RESULT, source: 'calendar', citations: [], event_sources: [{ ...event, n: 1 }] }
    expect(toWorkflowEvent('final', JSON.stringify(final))).toMatchObject(final)
    expect(toWorkflowEvent('final', JSON.stringify({ ...final, source: 'bases' }))).toBeNull()
  })
})


it('serveurs : administration, choix', async () => {
  const server = { id: 'mcp-1', name: 'Tools', host: 'tools.example.com', level: 'standard', tools: [] }
  const admin = { ...server, url: 'https://tools.example.com/mcp', secret_set: false, host_allowed: true }
  const setting = { open: true, kind: 'read' as const, fingerprint: 'a'.repeat(64) }
  const spy = mockFetch({
    'GET /api/tool-servers/manage': json({ available: true, allowed_hosts: [server.host], max_servers: 10, servers: [admin] }),
    'GET /api/tool-servers': json({ available: true, servers: [server] }),
    'POST /api/tool-servers': json(admin),
    'PUT /api/tool-servers/mcp-1/tools/search': json(admin),
  })
  setCsrfToken('csrf-1')
  expect((await listToolServers(ORG)).servers).toEqual([admin])
  expect((await listToolServerChoices(ORG)).servers).toEqual([server])
  await createToolServer(ORG, { name: server.name, url: admin.url, level: 'standard' })
  await setToolServerTool(ORG, server.id, 'search', setting)
  expect(callsTo(spy, 'PUT /api/tool-servers/mcp-1/tools/search')[0].body).toEqual(setting)
})


it('confirmation MCP', async () => {
  const spy = mockFetch({ 'POST /api/tool-confirmations/confirm-1': sse('event: done\ndata: {}\n\n') })
  setCsrfToken('csrf-1')
  const events = []
  for await (const event of decideToolConfirmation(ORG, 'confirm-1', 'approve')) events.push(event)
  expect(events).toEqual([{ type: 'done' }])
  expect(callsTo(spy, 'POST /api/tool-confirmations/confirm-1')[0].body).toEqual({ decision: 'approve' })
})

it('history: list search is sent in the body, read, rename and delete', async () => {
  const api = await import('./api')
  const spy = mockFetch({
    'POST /api/conversations/list': json({entries: [], next: null, retention_days: 365, deletable_count: 0}),
    'GET /api/conversations/conversation': json({id: 'conversation'}),
    'GET /api/conversations/conversation/exchanges': json({exchanges: [], has_older: false}),
    'PUT /api/conversations/conversation/title': json({id: 'conversation'}),
    'DELETE /api/conversations/conversation': noContent(),
    'DELETE /api/conversations': json({deleted: 1}),
  })
  await api.listConversations('org', {words: 'private search', after: null})
  await api.readConversation('org', 'conversation')
  await api.readOlderExchanges('org', 'conversation', 3)
  await api.renameConversation('org', 'conversation', 'New title')
  await api.deleteConversation('org', 'conversation')
  expect(await api.deleteConversations('org')).toEqual({deleted: 1})
  const [list] = callsTo(spy, 'POST /api/conversations/list')
  expect(list.query.toString()).toBe('')
  expect(list.body).toEqual({words: 'private search', after: null})
  expect(callsTo(spy, 'GET /api/conversations/conversation/exchanges')[0].query.get('before')).toBe('3')
  expect(callsTo(spy, 'PUT /api/conversations/conversation/title')[0].body).toEqual({title: 'New title'})
})

describe('api client: previews (spec 028)', () => {
  const jpeg = (type = 'image/jpeg') =>
    new Response(new Uint8Array([0xff, 0xd8, 0xff]), { headers: { 'Content-Type': type } })

  it('aperçu : adresse fixe et identifiant seul, sans copie', async () => {
    const spy = mockFetch({ [`GET /api/previews/${DOC}`]: () => jpeg() })
    const blob = await fetchPreview(ORG, DOC)
    expect(blob.size).toBe(3)
    const [url, init] = spy.mock.calls[0]
    expect(url).toBe(`/api/previews/${DOC}`)
    expect(init?.cache).toBe('no-store')
    expect(new Headers(init?.headers).get('X-Organization-Id')).toBe(ORG)
  })

  it('identifiant en forme d’adresse : aucune requête ; autre type : refusé', async () => {
    const spy = mockFetch({ [`GET /api/previews/${DOC}`]: () => jpeg('text/html') })
    for (const forged of ['https://a.example/x.jpg', `../documents/${DOC}`, `${DOC}/..`, '']) {
      await expect(fetchPreview(ORG, forged)).rejects.toMatchObject({ code: 'preview_not_found' })
    }
    expect(spy).not.toHaveBeenCalled()
    await expect(fetchPreview(ORG, DOC)).rejects.toMatchObject({ code: 'preview_not_found' })
  })
})

describe('api client: copilote (spec 042)', () => {
  it('copilote : mes navigateurs, le réglage et les sites', async () => {
    const link = { id: RUN, name: 'Chrome', created_at: '2026-12-29T12:00:00Z', last_used_at: '2026-12-29T12:00:00Z', may_act: true }
    const code = { id: RUN, code: 'c'.repeat(43), expires_at: '2026-12-29T12:02:00Z' }
    const spy = mockFetch({
      'GET /api/copilot/links': json([link]),
      'POST /api/copilot/links': json(code, 201),
      [`DELETE /api/copilot/links/${RUN}`]: noContent(),
      'PUT /api/organization/copilot': json({ copilot_access: 'standard' }),
      'GET /api/organization/copilot/sites': json({ sites: ['paie.example'] }),
      'PUT /api/organization/copilot/sites': json({ sites: ['rh.example'] }),
      'GET /api/organization/copilot/actions': json({ enabled: false, sites: [] }),
      'PUT /api/organization/copilot/actions': json({ enabled: true, sites: ['crm.example'] }),
    })
    setCsrfToken('csrf-1')
    expect(await listCopilotLinks()).toEqual([link])
    expect(await createCopilotLink('Chrome', 'x'.repeat(43), true)).toEqual(code)
    expect(callsTo(spy, 'POST /api/copilot/links')[0].body).toEqual({ name: 'Chrome', challenge: 'x'.repeat(43), may_act: true })
    await cutCopilotLink(RUN)
    expect(await setCopilotAccess(ORG, 'standard')).toMatchObject({ copilot_access: 'standard' })
    expect(callsTo(spy, 'PUT /api/organization/copilot')[0].body).toEqual({ access: 'standard' })
    expect(await getCopilotSites(ORG)).toEqual(['paie.example'])
    expect(await setCopilotSites(ORG, ['https://rh.example/x'])).toEqual(['rh.example'])
    expect(callsTo(spy, 'PUT /api/organization/copilot/sites')[0].body).toEqual({ sites: ['https://rh.example/x'] })
    expect(await getCopilotActions(ORG)).toEqual({ enabled: false, sites: [] })
    const acting = { enabled: true, sites: ['crm.example'] }
    expect(await setCopilotActions(ORG, acting)).toEqual(acting)
    expect(callsTo(spy, 'PUT /api/organization/copilot/actions')[0].body).toEqual(acting)
  })
})
