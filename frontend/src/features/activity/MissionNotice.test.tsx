import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Activity } from '../../lib/api'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { MissionNotice } from './MissionNotice'
import { useActivity } from './useActivity'

const MINE = 'GET /api/activity'
const SEEN = 'POST /api/missions/m1/seen'
const HOSTILE = '<img src="https://blocked.test/x"> Compare'
const over = (completed = true) => ({
  mission_id: 'm1',
  conversation_id: 'c1',
  request: HOSTILE,
  completed,
})
const REST = { waiting: [], runs: [], regular: [] }
const atWork = (asks: boolean): Activity => ({
  ...REST,
  running: { mission_id: 'm2', conversation_id: 'c2', request: 'Écris à Paul', asks },
  unseen: [],
})
const NONE: Activity = { ...REST, running: null, unseen: [] }

const onOpen = vi.fn()

function Shell({ enabled = true, openedId = null, moment = 0, isShown = false }: {
  enabled?: boolean
  openedId?: string | null
  moment?: number
  isShown?: boolean
}) {
  const { activity, see } = useActivity('org-acme', enabled, moment, isShown)
  return <MissionNotice activity={activity} openedId={openedId} onOpen={onOpen} onSeen={see} />
}

const show = (mine: Handler | Handler[]) => mockFetch({ [MINE]: mine, [SEEN]: noContent() })
const open = () => screen.findByRole('button', { name: 'Voir' })

afterEach(() => {
  vi.restoreAllMocks()
  onOpen.mockReset()
})

describe('mes missions hors de leur conversation (spec 059, AC-5, AC-9)', () => {
  it.each([
    [true, 'Votre mission est terminée'],
    [false, "Votre mission s'est arrêtée"],
  ])('finie sans moi (résultat : %s) : dite, ouverte, fermée', async (completed, says) => {
    const spy = show(json({ ...NONE, unseen: [over(completed)] }))
    render(<Shell />)
    await userEvent.click(await open())
    expect(onOpen).toHaveBeenCalledExactlyOnceWith('c1')
    expect(screen.getByRole('status')).toHaveTextContent(`${says} ${HOSTILE}`)
    expect(document.querySelector('img')).toBeNull()

    await userEvent.click(screen.getByRole('button', { name: 'Fermer' }))
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
    expect(callsTo(spy, SEEN)).toHaveLength(1)
  })

  it('sa conversation à l’écran : rien n’est dit, et c’est vu', async () => {
    const spy = show(json({ ...NONE, unseen: [over()] }))
    render(<Shell openedId="c1" />)
    await waitFor(() => expect(callsTo(spy, SEEN)).toHaveLength(1))
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('attend mon accord : dit ailleurs, pas dans sa conversation ; au travail : rien', async () => {
    show([json(atWork(true)), json(atWork(false))])
    const { rerender } = render(<Shell />)
    await userEvent.click(await open())
    expect(onOpen).toHaveBeenCalledExactlyOnceWith('c2')
    expect(screen.getByRole('status')).toHaveTextContent('Votre mission attend votre accord')
    expect(screen.queryByRole('button', { name: 'Fermer' })).toBeNull()
    rerender(<Shell openedId="c2" />)
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
    rerender(<Shell moment={1} />)
    await waitFor(() => expect(screen.getByRole('status')).toBeEmptyDOMElement())
  })

  it('relue souvent tant qu’elle travaille ; une panne garde ce qui est su', async () => {
    vi.useFakeTimers()
    const spy = show([json(atWork(false)), apiError(500, 'internal_error'), json(NONE)])
    render(<Shell />)
    const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
    await wait(0)
    expect(callsTo(spy, MINE)).toHaveLength(1)
    await wait(20_000)
    expect(callsTo(spy, MINE)).toHaveLength(3)
    // It no longer works: once a minute.
    await wait(50_000)
    expect(callsTo(spy, MINE)).toHaveLength(3)
    vi.useRealTimers()
  })

  it('relue dès que le panneau s’ouvre (spec 064)', async () => {
    const spy = show(json(NONE))
    const { rerender } = render(<Shell />)
    await waitFor(() => expect(callsTo(spy, MINE)).toHaveLength(1))
    rerender(<Shell isShown />)
    await waitFor(() => expect(callsTo(spy, MINE)).toHaveLength(2))
  })

  it('sans la permission, rien n’est demandé', () => {
    const spy = show(json(NONE))
    render(<Shell enabled={false} />)
    expect(callsTo(spy, MINE)).toHaveLength(0)
  })
})
