import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { openAdd } from '../../test/composer'
import { listAttachments, readConversation, readOlderExchanges, streamConfiguredAgent, type ConversationView } from '../../lib/api'
import { PLAN } from '../../test/analysis'
import { attachment, listed } from '../../test/attachments'
import { HistoryConversation } from './HistoryConversation'

vi.mock('../../lib/api', async (original) => ({
  ...(await original<typeof import('../../lib/api')>()),
  readConversation: vi.fn(), readOlderExchanges: vi.fn(), streamConfiguredAgent: vi.fn(),
  listAttachments: vi.fn(),
}))
const view: ConversationView = {
  id: 'conv', title: 'Une discussion', agent: { kind: 'assistant', name: null },
  last_message_at: '2026-12-01T10:00:00Z', model: PLAN.model, automatic: false,
  configured_agent_id: null, knowledge_bases: null, continuation: { possible: true, reason: null },
  exchanges: [{ position: 2, question: 'Seconde question', answer: { status: 'stopped' }, page_site: null }],
  has_older: true,
}
beforeEach(() => {
  vi.mocked(readConversation).mockReset()
  vi.mocked(readOlderExchanges).mockReset()
  vi.mocked(streamConfiguredAgent).mockReset()
  vi.mocked(listAttachments).mockReset()
  vi.mocked(listAttachments).mockResolvedValue(listed(attachment()))
  vi.mocked(readConversation).mockResolvedValue(view)
  vi.mocked(readOlderExchanges).mockResolvedValue({
    exchanges: [{ position: 1, question: 'Premi\u00e8re question', answer: { status: 'none' }, page_site: null }],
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

it('reads a conversation about the pages of a browser, which does not go on', async () => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, agent: { kind: 'rag', name: null }, continuation: { possible: false, reason: 'page_only' },
    knowledge_bases: { names: [], readable: 0, total: 0 },
  })
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload={false} onNew={vi.fn()} />)
  expect(await screen.findByText(
    "Cette conversation peut être relue, mais plus poursuivie : ses pages n'ont pas été gardées.",
  )).toHaveAttribute('role', 'status')
  expect(screen.queryByRole('textbox', { name: 'Message' })).toBeNull()
  expect(screen.queryByText(/Aucune base/)).toBeNull()
  expect(listAttachments).not.toHaveBeenCalled()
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

// Spec 017 (FR-12, FR-21, FR-26).
it.each([
  ['poursuivie', { possible: true, reason: null }, true, true],
  ['poursuivie par un Invité', { possible: true, reason: null }, false, false],
  ['close', { possible: false, reason: 'model_unavailable' }, true, false],
] as const)('rouverte, %s : ses fichiers, et de quoi en joindre ou non', async (_, continuation, canAttach, offered) => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, agent: { kind: 'rag', name: null }, continuation,
  })
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload canAttach={canAttach} onNew={vi.fn()} />)
  expect(await screen.findByRole('list', { name: 'Fichiers joints' })).toHaveTextContent('Offre.pdf')
  expect(screen.getByRole('button', { name: 'Supprimer Offre.pdf' })).toBeInTheDocument()
  if (offered) await openAdd()
  expect(screen.queryAllByLabelText('Joindre un fichier')).toHaveLength(offered ? 1 : 0)
  expect(screen.queryAllByRole('button', { name: 'Ajouter' })).toHaveLength(offered ? 1 : 0)
  expect(listAttachments).toHaveBeenCalledExactlyOnceWith('org', 'conv')
})

it("rien à lire ni à joindre avec l'assistant", async () => {
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload canAttach onNew={vi.fn()} />)
  await screen.findByText('Seconde question')
  expect(screen.queryByRole('button', { name: 'Ajouter' })).toBeNull()
  expect(listAttachments).not.toHaveBeenCalled()
})

it.each([
  [{ names: [], readable: 0, total: 0 }, 'Aucune base : seuls vos fichiers joints sont lus.'],
  [{ names: ['Contrats', 'RH'], readable: 2, total: 2 }, 'Bases accessibles : Contrats, RH.'],
  [{ names: ['Contrats'], readable: 1, total: 2 }, 'Bases accessibles : Contrats. 1 non accessible.'],
  [{ names: [], readable: 0, total: 3 }, 'Bases accessibles : aucune. 3 non accessibles.'],
])('names the agent as the chat does, and its bases: %j', async (knowledge_bases, said) => {
  vi.mocked(readConversation).mockResolvedValueOnce({
    ...view, agent: { kind: 'rag', name: null }, knowledge_bases,
  })
  render(<HistoryConversation orgId="org" conversationId="conv" canDownload onNew={vi.fn()} />)
  expect(await screen.findByText('Agent : Documents')).toBeInTheDocument()
  expect(screen.getByText(said)).toBeInTheDocument()
  // « Nouveau » is already there while the conversation goes on.
  expect(screen.queryByRole('button', { name: 'Nouvelle conversation' })).toBeNull()
})
