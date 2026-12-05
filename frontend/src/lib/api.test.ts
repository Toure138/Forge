import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiError, callsTo, json, mockFetch, noContent, sse } from '../test/fetch'
import {
  ApiError,
  LOGIN_URL,
  type CatalogModel,
  type ModelRef,
  type OrganizationModels,
  type StreamEvent,
  createOrganization,
  getActiveOrganization,
  getOrganizationModels,
  getSession,
  leaveOrganization,
  listAuditEvents,
  listMyOrganizations,
  listUsableModels,
  logout,
  removeMember,
  setCsrfToken,
  setOnUnauthenticated,
  streamAgent,
  updateOrganizationModels,
} from './api'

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
}
const DONE = 'event: done\ndata: {}\n\n'
const metadata = (model: unknown = OPUS, threadId = 't-1') =>
  `event: metadata\ndata: ${JSON.stringify({ thread_id: threadId, model })}\n\n`

async function collect(stream: AsyncGenerator<StreamEvent>): Promise<StreamEvent[]> {
  const events: StreamEvent[] = []
  for await (const ev of stream) events.push(ev)
  return events
}

afterEach(() => {
  setCsrfToken(null)
  setOnUnauthenticated(null)
  vi.restoreAllMocks()
})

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

    expect(await updateOrganizationModels(ORG, ids, GEMINI.id, [GEMINI.id])).toEqual(RULES)

    const puts = callsTo(spy, 'PUT /api/organization/models')
    expect(puts).toHaveLength(1)
    expect(puts[0].headers.get('X-Organization-Id')).toBe(ORG)
    expect(puts[0].headers.get('X-CSRF-Token')).toBe('csrf-1')
    // Spec 004 (FR-53, RP8): the models permitted for confidential bases, always sent.
    expect(puts[0].body).toEqual({
      allowed_model_ids: ids,
      default_model_id: GEMINI.id,
      confidential_model_ids: [GEMINI.id],
    })
  })

  it('updateOrganizationModels throws the refusal code', async () => {
    mockFetch({ 'PUT /api/organization/models': apiError(409, 'model_not_available') })

    await expect(updateOrganizationModels(ORG, [GEMINI.id], GEMINI.id, [])).rejects.toMatchObject({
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
          'event: error\ndata: {"code":"agent_error","message":"Agent error."}\n\n' +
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
