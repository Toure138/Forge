import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { readConversation, readOlderExchanges, type ConversationView } from '../../lib/api'
import { PLAN } from '../../test/analysis'
import { HistoryConversation } from './HistoryConversation'

vi.mock('../../lib/api', () => ({ readConversation: vi.fn(), readOlderExchanges: vi.fn() }))
const view: ConversationView = {
  id: 'conv', title: 'Une discussion', agent: { kind: 'assistant', name: null },
  last_message_at: '2026-12-01T10:00:00Z', model: PLAN.model,
  knowledge_bases: null, continuation: { possible: true, reason: null },
  exchanges: [{ position: 2, question: 'Seconde question', answer: { status: 'stopped' } }],
  has_older: true,
}
beforeEach(() => {
  vi.mocked(readConversation).mockReset()
  vi.mocked(readOlderExchanges).mockReset()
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
