import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { readConversation, readOlderExchanges, streamConfiguredAgent, type ConversationView } from '../../lib/api'
import { PLAN } from '../../test/analysis'
import { HistoryConversation } from './HistoryConversation'

vi.mock('../../lib/api', () => ({
  readConversation: vi.fn(), readOlderExchanges: vi.fn(), streamConfiguredAgent: vi.fn(),
}))
const view: ConversationView = {
  id: 'conv', title: 'Une discussion', agent: { kind: 'assistant', name: null },
  last_message_at: '2026-12-01T10:00:00Z', model: PLAN.model,
  configured_agent_id: null, knowledge_bases: null, continuation: { possible: true, reason: null },
  exchanges: [{ position: 2, question: 'Seconde question', answer: { status: 'stopped' } }],
  has_older: true,
}
beforeEach(() => {
  vi.mocked(readConversation).mockReset()
  vi.mocked(readOlderExchanges).mockReset()
  vi.mocked(streamConfiguredAgent).mockReset()
  vi.mocked(readConversation).mockResolvedValue(view)
  vi.mocked(readOlderExchanges).mockResolvedValue({
    exchanges: [{ position: 1, question: 'Premi\u00e8re question', answer: { status: 'none' } }],
    has_older: false,
  })
})
it('opens and paginates a conversation', async () => {
  const user = userEvent.setup()
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  expect(await screen.findByText('Seconde question')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Messages plus anciens' }))
  expect(await screen.findByText('Premi\u00e8re question')).toBeInTheDocument()
  expect(readOlderExchanges).toHaveBeenCalledWith('org', 'conv', 2)
})
it('handles a missing conversation without exposing server details', async () => {
  vi.mocked(readConversation).mockRejectedValueOnce({ code: 'conversation_not_found', message: 'private' })
  const user = userEvent.setup()
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Cette conversation est introuvable')
  expect(screen.queryByText('private')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'R\u00e9essayer' }))
  await waitFor(() => expect(readConversation).toHaveBeenCalledTimes(2))
  expect(await screen.findByText('Seconde question')).toBeInTheDocument()
})

it('keeps sending closed when the fixed model is unavailable', async () => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, continuation: { possible: false, reason: 'model_unavailable' },
  })
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  expect(await screen.findByText(
    "Cette conversation peut \u00eatre relue, mais plus poursuivie : son mod\u00e8le n'est plus disponible.",
  )).toHaveAttribute('role', 'status')
  expect(screen.queryByRole('textbox', { name: 'Message' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Nouvelle conversation' })).toBeInTheDocument()
})

it('sends from a configured agent using the stored agent id', async () => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, agent: { kind: 'configured', name: 'Juridique' }, configured_agent_id: 'agent-1',
  })
  vi.mocked(streamConfiguredAgent).mockImplementation(async function* () {})
  const user = userEvent.setup()
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  const field = await screen.findByRole('textbox', { name: 'Message' })
  await user.type(field, 'Bonjour{Enter}')
  await waitFor(() => expect(streamConfiguredAgent).toHaveBeenCalledWith(
    'org', 'agent-1', 'Bonjour', expect.objectContaining({ threadId: 'conv' }), expect.any(AbortSignal),
  ))
})

it('does not send when a configured agent has no available id', async () => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, agent: { kind: 'configured', name: null }, configured_agent_id: null,
  })
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  expect(await screen.findByText(/cet agent n'est plus accessible/)).toBeInTheDocument()
  expect(screen.queryByRole('textbox', { name: 'Message' })).toBeNull()
})
