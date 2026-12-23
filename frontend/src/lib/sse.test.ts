import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch, sse } from '../test/fetch'
import { type Citation, type StreamEvent, streamAgent } from './api'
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
const CITATION: Citation = {
  n: 1,
  chunk_id: '88888888-8888-4888-8888-888888888888',
  document_id: '44444444-4444-4444-8444-444444444444',
  document_name: 'Contrat.pdf',
  knowledge_base_id: '22222222-2222-4222-8222-222222222222',
  address: { location_kind: 'page', page_start: 4, page_end: 5, heading_path: ['Article 9'] },
  text: 'Préavis de trois mois.',
  drive_path: null,
}
const METADATA = {
  thread_id: 't-1',
  model: { id: 'ollama:qwen3:1.7b', display_name: 'Qwen3 1.7B', provider: 'ollama' },
}
const FINAL = {
  text: 'Trois mois [1].',
  outcome: 'answered',
  citations: [CITATION],
  message_id: MSG,
  searched_question: null,
}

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
        ev('final', { ...FINAL, extra: true, citations: [{ ...CITATION, extra: 'x' }] }) +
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
    const slide: Citation = {
      ...CITATION,
      n: 2,
      address: { location_kind: 'slide', page_start: 3, page_end: 3, heading_path: [] },
    }
    const none: Citation = {
      ...CITATION,
      n: 3,
      address: {
        location_kind: 'none',
        page_start: null,
        page_end: null,
        heading_path: ['A', 'B'],
      },
    }
    const sheet: Citation = {
      ...CITATION,
      n: 4,
      address: { location_kind: 'sheet', page_start: 2, page_end: 2, heading_path: [] },
      drive_path: ['Contrats partagés', 'Archives'],
    }
    const empty = { citations: [], message_id: MSG, searched_question: null }
    const finals = [
      { ...FINAL, citations: [CITATION, slide, none, sheet] },
      { ...empty, text: 'Je ne trouve pas cette information.', outcome: 'not_found' },
      { ...empty, text: '', outcome: 'no_source' },
      { ...empty, text: '', outcome: 'no_documents' },
      { ...FINAL, searched_question: 'Quel est le préavis du contrat Sud ?' },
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
      // final
      ev('final', { ...FINAL, text: undefined }),
      ev('final', { ...FINAL, text: 42 }),
      ev('final', { ...FINAL, outcome: 'maybe' }),
      ev('final', { ...FINAL, message_id: undefined }),
      ev('final', { ...FINAL, message_id: 7 }),
      ev('final', { ...FINAL, searched_question: 7 }),
      ev('final', { ...FINAL, citations: undefined }),
      ev('final', { ...FINAL, citations: 'none' }),
      ev('final', { ...FINAL, citations: [null] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, n: 0 }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, n: '1' }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, text: undefined }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, document_name: null }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, chunk_id: 1 }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, document_id: undefined }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, knowledge_base_id: [] }] }),
      ev('final', { ...FINAL, citations: [{ ...CITATION, address: null }] }),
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
