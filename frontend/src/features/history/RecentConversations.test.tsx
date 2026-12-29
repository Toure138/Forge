import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { HistoryEntry } from '../../lib/api'
import { type Handler, apiError, calls, callsTo, json, mockFetch } from '../../test/fetch'
import { RecentConversations } from './RecentConversations'
import { useRecent } from './useRecent'

const LIST = 'POST /api/conversations/list'
const HOSTILE = '<img src="https://blocked.test/x"> [clic](https://blocked.test)'
const entry = (id: string, title = `Titre ${id}`): HistoryEntry => ({
  id,
  title,
  agent: { kind: 'assistant', name: null },
  last_message_at: '2026-12-01T10:00:00Z',
})
const page = (...entries: HistoryEntry[]) =>
  json({ entries, next: null, retention_days: 365, deletable_count: entries.length })

const onOpen = vi.fn()

function Menu({ enabled = true, version = 0 }: { enabled?: boolean; version?: number }) {
  const entries = useRecent('org-acme', enabled, version)
  return <RecentConversations entries={entries} openedId="b" onOpen={onOpen} />
}

const titles = () => screen.queryAllByRole('listitem').map((item) => item.textContent)
const show = (handler: Handler | Handler[]) => mockFetch({ [LIST]: handler })

afterEach(() => {
  vi.restoreAllMocks()
  onOpen.mockReset()
})

describe('conversations récentes (spec 016, AC-6, AC-7)', () => {
  it('huit au plus ; un titre piégé reste du texte ; rien dans le navigateur', async () => {
    const before = [window.location.href, localStorage.length, sessionStorage.length]
    const spy = show(page(entry('a', HOSTILE), ...[...'bcdefghijk'].map((id) => entry(id))))
    render(<Menu />)
    await userEvent.click(await screen.findByRole('button', { name: HOSTILE }))
    expect(onOpen).toHaveBeenCalledExactlyOnceWith('a')
    expect(titles()).toHaveLength(8)
    expect(document.querySelector('img, a')).toBeNull()
    expect(screen.getByRole('button', { current: true })).toHaveTextContent('Titre b')
    expect([window.location.href, localStorage.length, sessionStorage.length]).toEqual(before)
    expect(callsTo(spy, LIST)[0].headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('se replie ; relue à chaque version ; rien en cas de panne', async () => {
    show([page(entry('a')), page(entry('n'), entry('a')), apiError(500, 'internal_error')])
    const { rerender } = render(<Menu />)
    const heading = await screen.findByRole('button', { name: 'Récentes', expanded: true })
    await userEvent.click(heading)
    expect(titles()).toEqual([])
    await userEvent.click(heading)

    rerender(<Menu version={1} />)
    expect(await screen.findByText('Titre n')).toBeVisible()
    rerender(<Menu version={2} />)
    await vi.waitFor(() => expect(screen.queryByRole('button')).toBeNull())
  })

  it('sans la permission : aucune demande', () => {
    const spy = show(page(entry('a')))
    render(<Menu enabled={false} />)
    expect(calls(spy)).toHaveLength(0)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
