import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import {
  deleteConversation, deleteConversations, listHistory, renameConversation,
  type HistoryEntry, type HistoryPage,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { ConversationActions } from './ConversationActions'
import { HistoryPanel } from './HistoryPanel'

vi.mock('../../lib/api', () => ({
  deleteConversation: vi.fn(), deleteConversations: vi.fn(),
  listHistory: vi.fn(), renameConversation: vi.fn(),
}))

const entry: HistoryEntry = {
  id: 'one', title: 'Premier titre', agent: { kind: 'assistant', name: null },
  last_message_at: '2026-12-01T10:00:00Z',
}
const page: HistoryPage = {
  entries: [entry], next: null, retention_days: 365, deletable_count: 2,
}

beforeEach(() => {
  vi.mocked(renameConversation).mockReset()
  vi.mocked(deleteConversation).mockReset()
  vi.mocked(deleteConversations).mockReset()
  vi.mocked(listHistory).mockReset()
  vi.mocked(listHistory).mockResolvedValue(page)
  vi.mocked(renameConversation).mockResolvedValue(entry)
  vi.mocked(deleteConversation).mockResolvedValue(undefined)
  vi.mocked(deleteConversations).mockResolvedValue({ deleted: 2 })
})

const user = userEvent.setup()
const actions = () => screen.getByRole('button', { name: 'Actions sur « Premier titre »' })
/** By the menu of the conversation (spec 046, FR-5). */
const choose = async (name: string) => {
  await user.click(actions())
  await user.click(screen.getByRole('button', { name }))
}

it('renames with a 100 character limit and presents mapped API errors', async () => {
  const onDone = vi.fn().mockResolvedValue(undefined)
  render(<ConversationActions orgId="org" entry={entry} onDone={onDone} />)
  await choose('Renommer')
  const dialog = screen.getByRole('alertdialog')
  const title = within(dialog).getByRole('textbox', { name: 'Nouveau titre' })
  expect(title).toHaveFocus()
  const save = within(dialog).getByRole('button', { name: 'Enregistrer' })
  await user.clear(title)
  expect(save).toBeDisabled()
  await user.type(title, 'x'.repeat(101))
  expect(title).toHaveValue('x'.repeat(100))
  vi.mocked(renameConversation).mockRejectedValueOnce({ code: 'permission_denied' })
  await user.click(save)
  expect(await within(dialog).findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
  expect(onDone).not.toHaveBeenCalled()
  await user.click(save)
  await waitFor(() => expect(renameConversation).toHaveBeenLastCalledWith('org', 'one', 'x'.repeat(100)))
  expect(onDone).toHaveBeenCalledWith('Conversation renomm\u00e9e.')
  expect(screen.queryByRole('alertdialog')).toBeNull()
})

it('defaults to cancel and confirms individual deletion with the exact warning', async () => {
  const onDone = vi.fn().mockResolvedValue(undefined)
  render(<ConversationActions orgId="org" entry={entry} onDone={onDone} />)
  await choose('Supprimer')
  const dialog = screen.getByRole('alertdialog')
  expect(dialog).toHaveTextContent('Supprimer d\u00e9finitivement cette conversation ? Elle ne pourra pas \u00eatre r\u00e9cup\u00e9r\u00e9e.')
  const cancel = within(dialog).getByRole('button', { name: 'Annuler' })
  expect(cancel).toHaveFocus()
  await user.tab({ shift: true })
  expect(within(dialog).getByRole('button', { name: 'Supprimer' })).toHaveFocus()
  await user.tab()
  expect(cancel).toHaveFocus()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(actions()).toHaveFocus())
  await choose('Supprimer')
  await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Annuler' }))
  expect(deleteConversation).not.toHaveBeenCalled()
  await choose('Supprimer')
  await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Supprimer' }))
  await waitFor(() => expect(deleteConversation).toHaveBeenCalledWith('org', 'one'))
  expect(onDone).toHaveBeenCalledWith('Conversation supprim\u00e9e.')
})

it('confirms the count for all conversations, then gives the focus to the search field', async () => {
  vi.mocked(listHistory).mockResolvedValueOnce(page).mockResolvedValueOnce({
    entries: [], next: null, retention_days: 365, deletable_count: 0,
  })
  render(<HistoryPanel orgId="org" />)
  await screen.findByText('Premier titre')
  await user.click(screen.getByRole('button', { name: 'Tout supprimer' }))
  const dialog = screen.getByRole('alertdialog')
  expect(dialog).toHaveTextContent('2 conversations')
  await user.click(within(dialog).getByRole('button', { name: 'Supprimer' }))
  await waitFor(() => expect(deleteConversations).toHaveBeenCalledWith('org'))
  expect(await screen.findByRole('status', { name: '' })).toHaveTextContent('2 conversations supprim\u00e9es.')
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Rechercher dans les titres' })).toHaveFocus())
})
