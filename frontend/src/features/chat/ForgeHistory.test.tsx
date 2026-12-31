import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type ConversationView, type HistoryExchange, setCsrfToken } from '../../lib/api'
import { PLAN, ev } from '../../test/analysis'
import { callsTo, json, mockFetch, sse } from '../../test/fetch'
import { KB_CONTRATS, OPUS_MODEL } from '../../test/fixtures'
import { HistoryConversation } from './HistoryConversation'

const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const MODEL = PLAN.model
const exchange = (position: number, more: Partial<HistoryExchange>): HistoryExchange => ({
  position,
  question: `Demande ${position}`,
  answer: { status: 'none' },
  page_site: null,
  ...more,
})
const SHOWN = {
  status: 'shown' as const,
  citations: [],
  message_id: '99999999-9999-4999-8999-999999999999',
  blocks: [],
  limits: [],
  page_sources: [],
  calculations: [],
  web: null,
  outside: null,
}
const VIEW: ConversationView = {
  id: THREAD,
  title: 'Une discussion',
  agent: { kind: 'forge', name: null },
  last_message_at: '2026-12-01T10:00:00Z',
  model: MODEL,
  automatic: true,
  configured_agent_id: null,
  knowledge_bases: { names: ['Contrats'], readable: 1, total: 1, ids: [KB_CONTRATS.id] },
  confidential: false,
  continuation: { possible: true, reason: null },
  has_older: false,
  exchanges: [
    exchange(1, {
      mode: 'direct',
      model: MODEL,
      answer: { ...SHOWN, text: 'Bonjour à vous', outcome: 'unsourced' as const },
    }),
    exchange(2, { mode: 'agent', agent: { id: null, name: null } }),
    exchange(3, { mode: 'agent', agent: { id: 'a-1', name: '<b>Juridique</b>' } }),
    exchange(4, { mode: 'action', action: { kind: 'open_screen', screen: 'spending' } }),
    exchange(5, { mode: 'action', action: { kind: 'launch', screen: null } }),
  ],
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

it('chaque message garde son mode, et la discussion reprend où elle était (AC-2)', async () => {
  const spy = mockFetch({
    [`GET /api/conversations/${THREAD}`]: json(VIEW),
    'GET /api/agents': json(
      ['analyst', 'assistant', 'mission', 'rag'].map((name) => ({ name, description: name })),
    ),
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    [`GET /api/conversations/${THREAD}/attachments`]: json({
      attachments: [],
      max_files: 10,
    }),
    'GET /api/agents/rag/models': json({
      models: [OPUS_MODEL],
      default_model_id: OPUS_MODEL.id,
      confidential_scope: false,
      not_permitted_for_confidential: [],
    }),
    'POST /api/choices': json({
      mode: 'direct',
      agent: 'assistant',
      rule: 'no_document',
      mode_by: 'automatic',
      model: MODEL,
      model_by: 'automatic',
      max_cost_usd: 0.01,
      cost_of: 'call',
      suggested: null,
      needs_bases: false,
      action: null,
    }),
    'POST /api/agents/assistant/stream': sse(
      ev('metadata', { thread_id: THREAD, model: MODEL }) + ev('token', { text: 'Suite' }) + ev('done'),
    ),
  })
  render(
    <HistoryConversation orgId="org-acme" conversationId={THREAD} canDownload canAttach onNew={vi.fn()} />,
  )
  await screen.findByText('Demande 1')
  const line = (question: string) =>
    [...document.querySelectorAll('p')]
      .map((one) => one.textContent)
      .filter((text) => text.startsWith(question))
  expect(line('Réponse directe')).toHaveLength(1)
  expect(line('Assistant partagé')).toEqual(['Assistant partagé', 'Assistant partagé : <b>Juridique</b>'])
  expect(line('Action ouverte')).toEqual([
    'Action ouverte : Dépenses',
    'Action ouverte : Lancer un workflow',
  ])
  expect(screen.queryByText(/^Modèle :/)).toBeNull()
  // It promised none.
  expect(screen.getByText('Bonjour à vous')).toBeInTheDocument()
  expect(screen.queryByText('Sans source')).toBeNull()

  await screen.findByText('Bases : Contrats')
  await userEvent.type(screen.getByLabelText('Message'), 'Et ensuite ?{Enter}')
  expect(await screen.findByText('Suite')).toBeInTheDocument()
  expect(callsTo(spy, 'POST /api/choices')[0].body).toEqual({
    message: 'Et ensuite ?',
    forge: true,
    thread_id: THREAD,
  })
  await waitFor(() =>
    expect(callsTo(spy, 'POST /api/agents/assistant/stream')[0].body).toMatchObject({
      thread_id: THREAD,
      forge: true,
    }),
  )
  expect(screen.getByText('Demande 1')).toBeInTheDocument()
})
