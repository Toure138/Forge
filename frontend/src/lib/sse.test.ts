import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch, sse } from '../test/fetch'
import {
  type CitedSource,
  type PublicOrigin,
  type StreamEvent,
  streamAgent,
  toAnalysisEvent,
  toWorkflowEvent,
} from './api'
import { parseSSE } from './sse'

describe('parseSSE', () => {
  it('parses complete events and keeps the partial tail', () => {
    const input = 'event: token\ndata: {"text":"Hi"}\n\nevent: done\ndata: {}\n\nevent: tok'
    const { messages, rest } = parseSSE(input)
    expect(messages).toEqual([
      { event: 'token', data: '{"text":"Hi"}' },
      { event: 'done', data: '{}' },
    ])
    expect(rest).toBe('event: tok')
  })

  it('handles CRLF line endings', () => {
    const { messages } = parseSSE('event: token\r\ndata: x\r\n\r\n')
    expect(messages).toEqual([{ event: 'token', data: 'x' }])
  })
})

// --- Events of the RAG agent (spec 004, plan « Événements SSE »), validated when read ---------

const ORG = '11111111-1111-4111-8111-111111111111'
const MSG = '77777777-7777-4777-8777-777777777777'
const CITATION: CitedSource = {
  n: 1,
  chunk_id: '88888888-8888-4888-8888-888888888888',
  document_id: '44444444-4444-4444-8444-444444444444',
  document_name: 'Contrat.pdf',
  knowledge_base_id: '22222222-2222-4222-8222-222222222222',
  knowledge_base_name: 'Contrats',
  address: { location_kind: 'page', page_start: 4, page_end: 5, heading_path: ['Article 9'] },
  drive_path: null,
}
const METADATA = {
  thread_id: 't-1',
  model: { id: 'ollama:qwen3:1.7b', display_name: 'Qwen3 1.7B', provider: 'ollama' },
}
/** Of a public file (spec 051). */
const ORIGIN: PublicOrigin = {
  source: 'data.gouv.fr',
  publisher: 'INSEE',
  dataset_id: null,
  file_id: null,
  dataset: 'Population des communes',
  address: 'https://www.data.gouv.fr/datasets/population',
  updated_at: null,
  license: null,
  taken_at: '2026-12-31T09:00:00Z',
}
const FINAL = {
  text: 'Trois mois [1].',
  outcome: 'answered',
  citations: [CITATION],
  message_id: MSG,
  searched_question: null,
  truncated: false,
  blocks: [],
}
/** Spec 013 (FR-11): `spending` of a refusal, of a `notice` or of an `error`. */
const SPENDING = { limit: 'organization', renews_on: '2027-01-01', free_model_available: true }

const ev = (event: string, data: unknown) =>
  `event: ${event}\ndata: ${typeof data === 'string' ? data : JSON.stringify(data)}\n\n`

async function ragEvents(body: string): Promise<StreamEvent[]> {
  mockFetch({ 'POST /api/agents/rag/stream': sse(body) })
  const events: StreamEvent[] = []
  for await (const event of streamAgent(ORG, 'rag', 'Préavis ?', { knowledgeBaseIds: ['kb'] })) {
    events.push(event)
  }
  return events
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('RAG stream events', () => {
  it('accepts a positive count of attachments not ready', async () => {
    expect(await ragEvents(ev('notice', { code: 'attachments_not_ready', count: 2 }) +
      ev('notice', { code: 'attachments_not_ready', count: 0 }) + ev('done', {})))
      .toEqual([{ type: 'notice', code: 'attachments_not_ready', count: 2 }, { type: 'done' }])
  })
  it('spec 047: how much of the files was read, only when it is not all', async () => {
    const code = 'attachments_partly_read'
    expect(await ragEvents(ev('notice', { code, read: 34, total: 210 }) +
      ev('notice', { code, read: 3, total: 3 }) + ev('notice', { code, total: 3 })))
      .toEqual([{ type: 'notice', code, read: 34, total: 210 }])
  })
  it('spec 009: the notice of a role without Drive is read', async () => {
    const reason = 'drive_not_permitted'
    expect(await ragEvents(ev('notice', { code: 'drive_excluded', reason }))).toEqual([
      { type: 'notice', code: 'drive_excluded', reason },
    ])
  })

  it('step, notice and final are read as typed events, without any extra field', async () => {
    const events = await ragEvents(
      ev('metadata', METADATA) +
        ev('notice', { code: 'partial_access', readable: 1, total: 3, extra: 'x' }) +
        ev('notice', { code: 'drive_excluded', reason: 'drive_not_connected', extra: 'x' }) +
        ev('step', { name: 'retrieval', status: 'start' }) +
        ev('step', { name: 'retrieval', status: 'end', passages: 6, documents: 2, extra: 1 }) +
        ev('step', { name: 'generation' }) +
        ev('token', { text: 'Trois mois [a1b2c3d4]' }) +
        ev('step', { name: 'verification' }) +
        ev('final', { ...FINAL, extra: true, citations: [{ ...CITATION, text: 'x' }] }) +
        ev('done', {}),
    )

    expect(events).toEqual([
      { type: 'metadata', ...METADATA },
      { type: 'notice', code: 'partial_access', readable: 1, total: 3 },
      { type: 'notice', code: 'drive_excluded', reason: 'drive_not_connected' },
      { type: 'step', step: { name: 'retrieval', status: 'start' } },
      { type: 'step', step: { name: 'retrieval', status: 'end', passages: 6, documents: 2 } },
      { type: 'step', step: { name: 'generation' } },
      { type: 'token', text: 'Trois mois [a1b2c3d4]' },
      { type: 'step', step: { name: 'verification' } },
      { type: 'final', ...FINAL },
      { type: 'done' },
    ])
  })

  it('the steps of a follow-up question and of a second search (spec 008)', async () => {
    const steps = [
      { name: 'contextualization' },
      { name: 'retrieval', status: 'start', query: 'Quel est le préavis du contrat Sud ?' },
      { name: 'rephrasing' },
    ]
    const events = await ragEvents(steps.map((s) => ev('step', s)).join('') + ev('done', {}))
    expect(events).toEqual([...steps.map((step) => ({ type: 'step', step })), { type: 'done' }])
  })

  it('final of every outcome, without citation, and citations of every address kind', async () => {
    const slide: CitedSource = {
      ...CITATION,
      n: 2,
      address: { location_kind: 'slide', page_start: 3, page_end: 3, heading_path: [] },
    }
    const none: CitedSource = {
      ...CITATION,
      n: 3,
      address: {
        location_kind: 'none',
        page_start: null,
        page_end: null,
        heading_path: ['A', 'B'],
      },
    }
    const sheet: CitedSource = {
      ...CITATION,
      n: 4,
      address: { location_kind: 'sheet', page_start: 2, page_end: 2, heading_path: [] },
      drive_path: ['Contrats partagés', 'Archives'],
    }
    const pub: CitedSource = { ...CITATION, n: 5, origin: ORIGIN }
    const empty = { ...FINAL, citations: [] }
    const finals = [
      { ...FINAL, citations: [CITATION, slide, none, sheet, pub] },
      { ...empty, text: 'Je ne trouve pas cette information.', outcome: 'not_found' },
      { ...empty, text: '', outcome: 'no_source' },
      { ...empty, text: '', outcome: 'no_documents' },
      { ...FINAL, searched_question: 'Quel est le préavis du contrat Sud ?' },
      { ...FINAL, truncated: true },
    ]

    const events = await ragEvents(finals.map((f) => ev('final', f)).join('') + ev('done', {}))

    expect(events).toEqual([...finals.map((f) => ({ type: 'final', ...f })), { type: 'done' }])
  })

  it('a malformed step, notice or final is ignored, and the stream goes on', async () => {
    const malformed = [
      // step
      ev('step', { name: 'reranking' }),
      ev('step', { status: 'start' }),
      ev('step', { name: 'retrieval' }),
      ev('step', { name: 'retrieval', status: 'running' }),
      ev('step', { name: 'retrieval', status: 'start', query: 7 }),
      ev('step', { name: 'retrieval', status: 'end' }),
      ev('step', { name: 'retrieval', status: 'end', passages: '6', documents: 2 }),
      ev('step', { name: 'retrieval', status: 'end', passages: 6 }),
      ev('step', { name: 'retrieval', status: 'end', passages: -1, documents: 0 }),
      ev('step', { name: 'retrieval', status: 'end', passages: 1.5, documents: 1 }),
      ev('step', { name: 'retrieval', status: 'end', passages: 2, documents: 3 }),
      ev('step', 'not json'),
      ev('step', '[]'),
      // notice
      ev('notice', { code: 'quota', readable: 1, total: 2 }),
      ev('notice', { code: 'drive_excluded', reason: 'drive_quota' }),
      ev('notice', { code: 'drive_excluded' }),
      ev('notice', { readable: 1, total: 2 }),
      ev('notice', { code: 'partial_access', total: 2 }),
      ev('notice', { code: 'partial_access', readable: '1', total: 2 }),
      ev('notice', { code: 'partial_access', readable: 3, total: 2 }),
      ev('notice', { code: 'partial_access', readable: -1, total: 2 }),
      ev('notice', { code: 'partial_access', readable: 0, total: 0 }),
      ev('notice', { code: 'partial_access', readable: 1.5, total: 2 }),
      ev('notice', { code: 'spending_limit_reached' }),
      ev('notice', { code: 'spending_limit_reached', spending: { ...SPENDING, limit: 'team' } }),
      ev('notice', { code: 'spending_limit_reached', spending: { ...SPENDING, renews_on: 'soon' } }),
      ev('notice', {
        code: 'spending_limit_reached',
        spending: { ...SPENDING, free_model_available: 1 },
      }),
      // final
      ev('final', { ...FINAL, text: undefined }),
      ev('final', { ...FINAL, text: 42 }),
      ev('final', { ...FINAL, outcome: 'maybe' }),
      ev('final', { ...FINAL, message_id: undefined }),
      ev('final', { ...FINAL, message_id: 7 }),
      ev('final', { ...FINAL, searched_question: 7 }),
      ev('final', { ...FINAL, truncated: 'yes' }),
      ev('final', { ...FINAL, citations: undefined }),
      ev('final', { ...FINAL, citations: 'none' }),
      ev('final', { ...FINAL, citations: [null] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, n: 0 }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, n: '1' }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, knowledge_base_name: 7 }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, document_name: null }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, chunk_id: 1 }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, document_id: undefined }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, knowledge_base_id: [] }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, address: null }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, origin: 'data.gouv.fr' }] }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, origin: { ...ORIGIN, address: 'https://ailleurs.example/' } }],
      }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, drive_path: 'Contrats' }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, drive_path: ['Contrats', 7] }] }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, address: { ...CITATION.address, location_kind: 'line' } }],
      }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, address: { ...CITATION.address, page_start: '4' } }],
      }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, address: { ...CITATION.address, page_end: null } }],
      }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, address: { ...CITATION.address, heading_path: 'Article 9' } }],
      }),
      ev('final', {
        ...FINAL,
        citations: [{ ...CITATION, address: { ...CITATION.address, heading_path: [9] } }],
      }),
      ev('final', { ...FINAL, citations: [CITATION, { ...CITATION, n: -2 }] }),
      ev('final', 'not json'),
    ]

    for (const event of malformed) {
      const events = await ragEvents(ev('step', { name: 'generation' }) + event + ev('done', {}))
      expect(events, event).toEqual([
        { type: 'step', step: { name: 'generation' } },
        { type: 'done' },
      ])
      vi.restoreAllMocks()
    }
  })

  it('a final of before spec 013 is still read, as a whole answer', async () => {
    const { truncated: _, ...before } = FINAL
    expect(await ragEvents(ev('final', before))).toEqual([{ type: 'final', ...FINAL }])
  })

  it('a run stopped by a limit or cut by its maximum length is told', async () => {
    const events = await ragEvents(
      ev('notice', { code: 'spending_limit_reached', spending: { ...SPENDING, spent_usd: 49 } }) +
        ev('notice', { code: 'answer_truncated', length: 16_000 }) +
        ev('done', {}),
    )
    expect(events).toEqual([
      {
        type: 'notice',
        code: 'spending_limit_reached',
        spending: { ...SPENDING, needed_usd: null, available_usd: null },
      },
      { type: 'notice', code: 'answer_truncated' },
      { type: 'done' },
    ])
  })

  it("the assistant's events are unchanged", async () => {
    mockFetch({
      'POST /api/agents/assistant/stream': sse(
        ev('metadata', METADATA) +
          ev('token', { text: 'Bon' }) +
          ev('tool', { name: 'get_current_time', status: 'start' }) +
          ev('tool', { name: 'get_current_time', status: 'end' }) +
          ev('error', { code: 'model_unavailable', message: 'x' }) +
          ev('done', {}),
      ),
    })
    const events: StreamEvent[] = []
    for await (const event of streamAgent(ORG, 'assistant', 'Salut')) events.push(event)

    expect(events).toEqual([
      { type: 'metadata', ...METADATA },
      { type: 'token', text: 'Bon' },
      { type: 'tool', name: 'get_current_time', status: 'start' },
      { type: 'tool', name: 'get_current_time', status: 'end' },
      { type: 'error', code: 'model_unavailable', message: 'x' },
      { type: 'done' },
    ])
  })
})

// --- Events of the Analyst (spec 012, plan « Événements SSE »): a union of their own ----------

const PLAN = {
  analysis_id: '99999999-9999-4999-8999-999999999999',
  understanding: 'Comparer le préavis de chaque contrat.',
  documents: [
    {
      document_id: '44444444-4444-4444-8444-444444444444',
      name: 'Contrat <b>Nord</b>.pdf',
      pages: 400,
      planned_pages: 210,
      partial: true,
    },
  ],
  model: { id: 'google_genai:gemini-3.8-flash', display_name: 'Gemini', provider: 'google_genai' },
  max_cost_usd: 0.71,
  limits: ['volume'],
  may_stop_early: false,
  listing_incomplete: false,
  expires_at: '2026-12-23T13:00:00Z',
}
const RESULT = {
  text: 'Trois mois [1].',
  outcome: 'answered',
  citations: [CITATION],
  message_id: MSG,
  readings: [{ document_id: CITATION.document_id, reading: 'partial' }],
  limits: ['volume', 'cost'],
  incomplete: true,
  truncated: false,
  blocks: [],
}

const read = (event: string, data: unknown) => toAnalysisEvent(event, JSON.stringify(data))

describe('Analyst stream events', () => {
  it('every event is read, without any extra field', () => {
    const [document] = PLAN.documents
    const [reading] = RESULT.readings
    expect(read('metadata', { ...METADATA, extra: 1 })).toEqual({ type: 'metadata', ...METADATA })
    expect(read('step', { step: 'write', extra: 1 })).toEqual({ type: 'step', step: 'write' })
    expect(read('step', { step: 'read', documents_read: 3, documents_total: 12 })).toEqual({
      type: 'step',
      step: 'read',
      documents_read: 3,
      documents_total: 12,
    })
    expect(
      read('plan', { ...PLAN, documents: [{ ...document, why: 'x' }], hidden_documents: 2 }),
    ).toEqual({ type: 'plan', ...PLAN })
    expect(read('final', { ...RESULT, readings: [{ ...reading, reason: 'denied' }] })).toEqual({
      type: 'final',
      ...RESULT,
    })
    expect(read('notice', { code: 'drive_may_be_missing', count: 2 })).toEqual({
      type: 'notice',
      code: 'drive_may_be_missing',
    })
    expect(read('notice', { code: 'partial_access', readable: 1, total: 3 })).toEqual({
      type: 'notice',
      code: 'partial_access',
      readable: 1,
      total: 3,
    })
    expect(read('error', { code: 'analysis_access_lost', message: 'x' })).toEqual({
      type: 'error',
      code: 'analysis_access_lost',
      message: 'x',
    })
    // Spec 013: the limit reached; an error is never ignored, even if its details are unreadable.
    const stopped = { type: 'error', code: 'spending_limit_reached', message: 'x' }
    const { type: _, ...sent } = stopped
    expect(read('error', { ...sent, spending: SPENDING })).toEqual({
      ...stopped,
      spending: { ...SPENDING, needed_usd: null, available_usd: null },
    })
    expect(read('error', { ...sent, spending: 'x' })).toEqual({ ...stopped, spending: null })
    expect(read('error', { code: 'quota' })).toEqual({
      type: 'error',
      code: 'agent_error',
      message: '',
    })
    expect(read('done', {})).toEqual({ type: 'done' })
  })

  it('a malformed event is ignored whole', () => {
    const [document] = PLAN.documents
    const documents = (fields: object) => ({ ...PLAN, documents: [{ ...document, ...fields }] })
    const malformed: [string, unknown][] = [
      ['step', { name: 'retrieval', status: 'start' }], // the shape of `rag`
      ['step', { step: 'approve' }],
      ['step', { step: 'read' }],
      ['step', { step: 'read', documents_read: 13, documents_total: 12 }],
      ['step', { step: 'read', documents_read: '3', documents_total: 12 }],
      ['plan', { ...PLAN, analysis_id: 7 }],
      ['plan', { ...PLAN, understanding: null }],
      ['plan', { ...PLAN, documents: [] }],
      ['plan', { ...PLAN, documents: [document, null] }],
      ['plan', documents({ name: undefined })],
      ['plan', documents({ planned_pages: 401 })],
      ['plan', documents({ partial: 'yes' })],
      ['plan', { ...PLAN, model: { id: 'x' } }],
      ['plan', { ...PLAN, max_cost_usd: '0.71' }],
      ['plan', { ...PLAN, max_cost_usd: -1 }],
      ['plan', { ...PLAN, limits: ['attempts'] }],
      ['plan', { ...PLAN, may_stop_early: undefined }],
      ['plan', { ...PLAN, listing_incomplete: 1 }],
      ['plan', { ...PLAN, expires_at: 'soon' }],
      ['final', { ...RESULT, text: 42 }],
      ['final', { ...RESULT, outcome: 'maybe' }],
      ['final', { ...RESULT, citations: [{ ...CITATION, n: 0 }] }],
      ['final', { ...RESULT, message_id: null }],
      ['final', { ...RESULT, readings: undefined }],
      ['final', { ...RESULT, readings: [{ document_id: 'd', reading: 'removed' }] }],
      ['final', { ...RESULT, limits: 'cost' }],
      ['final', { ...RESULT, incomplete: undefined }],
      ['final', { ...RESULT, truncated: 0 }],
      ['final', FINAL], // the shape of `rag`: never shown as a complete reading
      ['token', { text: 'draft' }], // the draft is never streamed
      ['metadata', { thread_id: 't-1' }],
      ['plan', []],
    ]
    for (const [event, data] of malformed) {
      expect(read(event, data), JSON.stringify(data)).toBeNull()
    }
    expect(toAnalysisEvent('plan', 'not json')).toBeNull()
  })

  it('the stream of `rag` ignores the events of the Analyst', async () => {
    const events = await ragEvents(
      ev('plan', PLAN) +
        ev('step', { step: 'read', documents_read: 0, documents_total: 1 }) +
        ev('notice', { code: 'drive_may_be_missing' }) +
        ev('error', { code: 'analysis_stopped', message: 'x' }) +
        ev('done', {}),
    )
    expect(events).toEqual([
      { type: 'error', code: 'agent_error', message: 'x' },
      { type: 'done' },
    ])
  })
})

// --- Events of a workflow (spec 018, plan « Contrat API »): a union of their own --------------

describe('workflow stream events', () => {
  const readEvent = (event: string, data: unknown) => toWorkflowEvent(event, JSON.stringify(data))
  const STEPS = [
    { block: 'search', name: 'Trouver <b>les</b> contrats' },
    { block: 'approve', name: 'Vérifier la liste' },
    { block: 'read', name: 'Lire' },
    { block: 'write', name: 'Tableau' },
  ]
  const STARTED = { run_id: PLAN.analysis_id, steps: STEPS, model: PLAN.model }
  const APPROVAL = {
    kind: 'documents',
    message: 'Retirez les contrats inutiles.',
    deadline: '2026-12-25T09:12:00Z',
    documents: [{ document_id: CITATION.document_id, name: 'Contrat.pdf', pages: 12 }],
    emails: [],
    events: [],
    text: null,
    citations: [],
    spent_usd: 1,
    reserved_usd: 3,
    may_stop_early: false,
    blocks: [],
  }
  const TEXT = { ...APPROVAL, kind: 'text', documents: [], text: 'Trois mois [1].' }
  const RUN = {
    run_id: STARTED.run_id,
    workflow_id: MSG,
    status: 'waiting',
    ended_reason: null,
    steps: STEPS,
    step_index: 1,
    model: PLAN.model,
    approval: APPROVAL,
  }
  const DONE = {
    text: 'Trois mois [1].',
    outcome: 'answered',
    citations: [CITATION],
    source: 'bases',
    email_sources: [],
    event_sources: [],
    readings: [{ document_id: CITATION.document_id, name: 'Contrat.pdf', reading: 'partial' }],
    limits: ['cost'],
    incomplete: true,
    truncated: false,
    failed_step: null,
    cost_usd: 0.76,
    blocks: [],
    seal: null,
  }

  it('every event is read, without any extra field', () => {
    const extra = { hidden_documents: 2 }
    expect(readEvent('metadata', { ...STARTED, ...extra })).toEqual({ type: 'metadata', ...STARTED })
    expect(readEvent('step', { step_index: 0, block: 'search', ...extra })).toEqual({
      type: 'step',
      step_index: 0,
      block: 'search',
    })
    const reading = { step_index: 2, block: 'read', documents_read: 4, documents_total: 12 }
    expect(readEvent('step', { ...reading, ...extra })).toEqual({ type: 'step', ...reading })
    const notice = { code: 'drive_excluded', reason: 'drive_unreachable' }
    expect(readEvent('notice', { ...notice, ...extra })).toEqual({ type: 'notice', ...notice })
    const shown = { ...RUN, approval: { ...APPROVAL, ...extra }, ...extra }
    expect(readEvent('approval', shown)).toEqual({ type: 'approval', ...RUN })
    const text = { ...RUN, approval: { ...TEXT, citations: [CITATION] } }
    expect(readEvent('approval', text)).toEqual({ type: 'approval', ...text })
    // The text relies on something that can no longer be read: it is not shown (FR-28).
    const hidden = { ...RUN, approval: { ...TEXT, text: null } }
    expect(readEvent('approval', hidden)).toEqual({ type: 'approval', ...hidden })
    expect(readEvent('final', { ...DONE, ...extra })).toEqual({ type: 'final', ...DONE })
    expect(readEvent('final', { ...DONE, source: undefined, email_sources: undefined, event_sources: undefined, seal: undefined })).toEqual({ type: 'final', ...DONE })
    expect(readEvent('error', { code: 'access_lost', message: 'x', step_index: 3 })).toEqual({
      type: 'error',
      code: 'access_lost',
      message: 'x',
      step_index: 3,
    })
    // Never ignored: the run is over.
    expect(readEvent('error', { code: 'quota', step_index: 'x' })).toEqual({
      type: 'error',
      code: 'agent_error',
      message: '',
      step_index: null,
    })
    expect(readEvent('done', {})).toEqual({ type: 'done' })
  })

  it('a malformed event is ignored whole', () => {
    const approval = (fields: object) => ({ ...RUN, approval: { ...APPROVAL, ...fields } })
    const malformed: [string, unknown][] = [
      ['metadata', { ...STARTED, run_id: 1 }],
      ['metadata', { ...STARTED, steps: [{ block: 'code', name: 'x' }] }],
      ['metadata', { ...STARTED, model: null }],
      ['step', { step_index: -1, block: 'search' }],
      ['step', { step_index: 1, block: 'approve' }],
      ['step', { step_index: 2, block: 'read' }],
      ['step', { step_index: 2, block: 'read', documents_read: 13, documents_total: 12 }],
      ['step', { step: 'write' }], // the shape of the Analyst
      ['approval', { ...RUN, approval: null }],
      ['approval', { ...RUN, status: 'running' }],
      ['approval', { ...RUN, step_index: 'x' }],
      ['approval', approval({ kind: 'notes' })],
      ['approval', approval({ deadline: 'demain' })],
      ['approval', approval({ documents: [{ document_id: 'd', name: 'x', pages: 0 }] })],
      ['approval', approval({ text: 'x' })],
      ['approval', approval({ reserved_usd: '3' })],
      ['approval', approval({ may_stop_early: undefined })],
      ['approval', { ...RUN, approval: { ...TEXT, documents: APPROVAL.documents } }],
      ['approval', { ...RUN, approval: { ...TEXT, text: null, citations: [CITATION] } }],
      // Older results may omit blocks, the source, email sources and the seal.
      ...Object.keys(DONE)
        .filter((key) => !['blocks', 'source', 'email_sources', 'event_sources', 'seal'].includes(key))
        .map((key): [string, unknown] => ['final', { ...DONE, [key]: undefined }]),
      ['final', { ...DONE, source: 'unknown' }],
      ['final', { ...DONE, source: 'mail' }],
      ['final', { ...DONE, incomplete: false }],
      ['final', { ...DONE, limits: [], failed_step: 3, incomplete: false }],
      ['final', { ...DONE, limits: ['searches'] }],
      ['final', { ...DONE, citations: [{ ...CITATION, n: 0 }] }],
      ['final', { ...DONE, readings: [{ document_id: 'd', reading: 'full' }] }],
      ['final', RESULT], // the shape of the Analyst
      ['plan', PLAN],
      ['token', { text: 'draft' }],
    ]
    for (const [event, data] of malformed) {
      expect(readEvent(event, data), `${event} ${JSON.stringify(data)}`).toBeNull()
    }
    expect(toWorkflowEvent('final', 'not json')).toBeNull()
  })
})


it('appel externe, confirmation et avis', async () => {
  const args = [{ name: 'text', value: 'complete value' }]
  const call = { call_id: 'call-1', tool: 'search', kind: 'read', arguments: args }
  const confirmation = { confirmation_id: 'confirm-1', server: { name: 'Tools', host: 'tools.example.com' }, tool: 'create', description: 'Create a ticket', arguments: args, expires_at: '2027-01-01T10:00:00Z' }
  const notice = { code: 'external_tools_unavailable', reason: 'removed' }
  const body = ev('external_call', { ...call, status: 'sent' }) + ev('external_call', { ...call, status: 'ended', outcome: 'succeeded' }) + ev('external_call', { ...call, status: 'ended', outcome: 'unknown' }) + ev('confirmation', confirmation) + ev('notice', notice)
  mockFetch({ 'POST /api/agents/assistant/stream': sse(body) })
  const events: StreamEvent[] = []
  for await (const event of streamAgent(ORG, 'assistant', 'Hello', { toolServerId: 'mcp-1' })) events.push(event)
  expect(events).toEqual([
    { type: 'external_call', ...call, status: 'sent' },
    { type: 'external_call', ...call, status: 'ended', outcome: 'succeeded' },
    { type: 'confirmation', ...confirmation },
    { type: 'notice', ...notice },
  ])
})

it('recognizes a deleted conversation in the assistant and analyst streams', async () => {
  mockFetch({ 'POST /api/agents/assistant/stream': sse('event: error\ndata: {"code":"conversation_deleted","message":"x"}\n\n') })
  const events = []
  for await (const event of streamAgent('org', 'assistant', 'question', {})) events.push(event)
  expect(events).toEqual([{type:'error', code:'conversation_deleted', message:'x'}])
  expect(toAnalysisEvent('error', JSON.stringify({code:'conversation_deleted', message:'x'}))).toEqual({type:'error', code:'conversation_deleted', message:'x'})
})
