import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { type HistoryPage, listHistory } from '../../lib/api'
import { HistoryPanel } from './HistoryPanel'

vi.mock('../../lib/api', () => ({
  listHistory: vi.fn(), deleteConversation: vi.fn(), deleteConversations: vi.fn(), renameConversation: vi.fn(),
}))

const first: HistoryPage = {
  entries: [{
    id: 'one',
    title: '<img src="https://blocked.test/private">',
    agent: { kind: 'configured', name: null },
    last_message_at: '2026-12-01T10:00:00Z',
  }],
  next: { last_message_at: '2026-12-01T10:00:00Z', id: 'one' },
  retention_days: 365,
  deletable_count: 2,
}

beforeEach(() => {
  vi.mocked(listHistory).mockReset()
  vi.mocked(listHistory).mockResolvedValue(first)
})

it('shows private titles as text, the retention period and the next page', async () => {
  const user = userEvent.setup()
  render(<HistoryPanel orgId="org-acme" />)
  const title = await screen.findByText('<img src="https://blocked.test/private">')
  expect(title).toBeInTheDocument()
  expect(document.querySelector('img')).toBeNull()
  expect(screen.getByText(/Assistant non accessible/)).toBeInTheDocument()
  expect(screen.getByText(/365 jours/)).toBeInTheDocument()
  vi.mocked(listHistory).mockResolvedValueOnce({
    ...first,
    entries: [{
      id: 'two',
      title: 'Second title',
      agent: { kind: 'assistant', name: null },
      last_message_at: '2026-11-30T10:00:00Z',
    }],
    next: null,
  })
  await user.click(screen.getByRole('button', { name: 'Afficher plus' }))
  expect(await screen.findByText('Second title')).toBeInTheDocument()
  expect(screen.getByText('<img src="https://blocked.test/private">')).toBeInTheDocument()
  expect(vi.mocked(listHistory)).toHaveBeenLastCalledWith(
    'org-acme', '', first.next, expect.any(AbortSignal),
  )
  expect(screen.queryByRole('button', { name: 'Afficher plus' })).toBeNull()
  // The button is gone: the reading goes on from the first new conversation.
  await waitFor(() => expect(screen.getByText('Second title').closest('li')).toHaveFocus())
})

it('gives the focus to the search field when the last conversation is deleted', async () => {
  const user = userEvent.setup()
  render(<HistoryPanel orgId="org-acme" />)
  await user.click(await screen.findByRole('button', { name: /^Actions sur/ }))
  await user.click(screen.getByRole('button', { name: 'Supprimer' }))
  vi.mocked(listHistory).mockResolvedValue({ ...first, entries: [], next: null, deletable_count: 0 })
  await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Supprimer' }))
  expect(await screen.findByText('Conversation supprimée.')).toBeInTheDocument()
  await waitFor(() =>
    expect(screen.getByRole('textbox', { name: 'Rechercher dans les titres' })).toHaveFocus())
  expect(screen.queryByRole('group', { name: 'Conversations' })).toBeNull()
})

it('sends search terms in the list request body and offers a retry', async () => {
  const user = userEvent.setup()
  render(<HistoryPanel orgId="org-acme" />)
  await screen.findByText(/Assistant non accessible/)
  vi.mocked(listHistory).mockRejectedValueOnce(new Error('temporary'))
  await user.type(screen.getByRole('textbox', { name: 'Rechercher dans les titres' }), 'budget')
  await user.click(screen.getByRole('button', { name: 'Rechercher' }))
  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(vi.mocked(listHistory)).toHaveBeenLastCalledWith(
    'org-acme', 'budget', null, expect.any(AbortSignal),
  )
  await user.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Réessayer' }))
  expect(await screen.findByText(/Assistant non accessible/)).toBeInTheDocument()
})

it('opens a listed conversation', async () => {
  const user = userEvent.setup()
  const onOpen = vi.fn()
  render(<HistoryPanel orgId="org-acme" onOpen={onOpen} />)
  await screen.findByText(/Assistant non accessible/)
  await user.click(screen.getByRole('button', { name: first.entries[0].title }))
  expect(onOpen).toHaveBeenCalledWith('one')
})
